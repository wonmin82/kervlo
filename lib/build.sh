#!/bin/bash
# Fail a recipe on the first failed build step. Recipe functions are dispatched directly.
set -e

command=$1
name=$2
case $name in
    ''|*[!a-z0-9-]*) exit 2 ;;
esac
lib=$(CDPATH='' cd -P -- "${BASH_SOURCE[0]%/*}" && pwd -P)
version=
url=
adapter=
upstream=
tag_pattern=
sha256=
build=()
runtime=()
external=()
optional_interpreters=()
host=()
bin=()
man=()
helpers=()
wrappers=()
patch=()
extra=()
configure_args=()
make_args=()
cmake_args=()
meson_args=()
# shellcheck source=/dev/null
source "$lib/../packages/$name.sh"

emit() {
    local key=$1 item
    shift
    for item in "$@"; do
        printf '%s\0%s\0' "$key" "$item"
    done
}

if [[ $command == describe ]]; then
    emit features "${configure_args[@]}" "${cmake_args[@]}" "${meson_args[@]}"
    emit version "$version"
    emit url "$url"
    emit adapter "$adapter"
    emit upstream "$upstream"
    emit tag_pattern "$tag_pattern"
    [[ -z ${native-} ]] || emit native "$native"
    [[ -z ${provenance-} ]] || emit provenance "$provenance"
    [[ -z ${python_min-} ]] || emit python_min "$python_min"
    [[ -z ${perl_min-} ]] || emit perl_min "$perl_min"
    if [[ -n ${disabled-} ]]; then
        emit disabled "$disabled"
    else
        emit sha256 "$sha256"
    fi
    emit build "${build[@]}"
    emit runtime "${runtime[@]}"
    emit external "${external[@]}"
    emit optional_interpreters "${optional_interpreters[@]}"
    emit host "${host[@]}"
    emit bin "${bin[@]}"
    emit man "${man[@]}"
    emit helpers "${helpers[@]}"
    emit wrappers "${wrappers[@]}"
    emit patch "${patch[@]}"
    emit extra "${extra[@]}"
    exit 0
fi

if [[ $command != build || -n ${disabled-} || $name == llvm ]]; then
    printf '%s\n' "kervlo: unsupported build request for $name" >&2
    exit 1
fi

diagnostic_step=0
operation=setup
operation_path=$PWD
worker_exit() {
    local status=$?
    if (( status != 0 )); then
        printf 'kervlo: %s operation=%s path=%s exit=%s\n' "$name" "$operation" "$operation_path" "$status" >&2 || :
    fi
    exit "$status"
}
trap worker_exit EXIT
build_checkpoint() {
    operation=$1
    operation_path=${2:-$PWD}
    if [[ ${KERVLO_BUILD_CHECKPOINT-} == 1 ]]; then
        diagnostic_step=$((diagnostic_step + 1))
        "$KERVLO_PYTHON" -E -s -S -B "$lib/build_diagnostics.py" "$diagnostic_step" "$1" "${2-}" ||
            printf '%s\n' 'kervlo: worker diagnostic checkpoint unavailable' >&2
    fi
    return 0
}

make_build() {
    build_checkpoint build "$PWD"
    make -j "$KERVLO_JOBS" "${make_args[@]}"
}

make_install() {
    build_checkpoint install "$PWD"
    make "${make_args[@]}" "DESTDIR=$KERVLO_DESTDIR" install
}

cmake_configure() {
    local src=$1 out=$2 prefix=$3
    shift 3
    local install_rpath="$prefix/lib${KERVLO_INSTALL_RPATH#"$KERVLO_PREFIX/lib"}"
    local args=(
        -DCMAKE_BUILD_TYPE=Release
        "-DCMAKE_INSTALL_PREFIX=$prefix"
        -DCMAKE_INSTALL_LIBDIR=lib
        "-DCMAKE_C_COMPILER=$CC" "-DCMAKE_CXX_COMPILER=$CXX"
        "-DCMAKE_LINKER=$LD" "-DCMAKE_AR=$AR" "-DCMAKE_RANLIB=$RANLIB" "-DCMAKE_NM=$NM"
        "-DCMAKE_PREFIX_PATH=$KERVLO_CMAKE_PREFIXES"
        -DCMAKE_FIND_NO_INSTALL_PREFIX=ON
        -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF
        -DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF
        -DCMAKE_EXPORT_NO_PACKAGE_REGISTRY=ON
        -DCMAKE_FIND_USE_CMAKE_ENVIRONMENT_PATH=OFF
        -DCMAKE_FIND_USE_SYSTEM_ENVIRONMENT_PATH=OFF
        "-DCMAKE_INSTALL_RPATH=$install_rpath" -DCMAKE_INSTALL_RPATH_USE_LINK_PATH=OFF
        '-DCMAKE_SYSTEM_IGNORE_PREFIX_PATH=/usr/local;/opt/homebrew;/opt/local'
        "-DPKG_CONFIG_EXECUTABLE=$PKG_CONFIG"
        -DPKG_CONFIG_USE_CMAKE_PREFIX_PATH=OFF
        -DFETCHCONTENT_FULLY_DISCONNECTED=ON
    )
    if [[ -n ${KERVLO_HOST_MAKE-} ]]; then
        args+=("-DCMAKE_MAKE_PROGRAM=$KERVLO_HOST_MAKE")
    fi
    if [[ $KERVLO_OS == Darwin ]]; then
        args+=("-DCMAKE_OSX_SYSROOT=$SDKROOT" "-DCMAKE_OSX_ARCHITECTURES=$KERVLO_ARCH")
    fi
    build_checkpoint configure "$out"
    "$KERVLO_DEP_CMAKE/bin/cmake" -S "$src" -B "$out" "${args[@]}" "$@"
}

cmake_build() {
    build_checkpoint build "$1"
    "$KERVLO_DEP_CMAKE/bin/cmake" --build "$1" --parallel "$KERVLO_JOBS"
}

cmake_install() {
    build_checkpoint install "$1"
    DESTDIR=$KERVLO_DESTDIR "$KERVLO_DEP_CMAKE/bin/cmake" --install "$1"
}

if [[ $adapter != script ]]; then
    cd -- "$KERVLO_SOURCE"
fi

if declare -F recipe_prepare >/dev/null; then
    build_checkpoint prepare "$PWD"
    recipe_prepare
fi

case $adapter in
    make)
        make_build
        make_install
        ;;
    autotools)
        build_checkpoint configure "$PWD"
        ./configure "--prefix=$KERVLO_PREFIX" "--libdir=$KERVLO_PREFIX/lib" "${configure_args[@]}"
        make_build
        make_install
        ;;
    cmake)
        cmake_configure "$KERVLO_SOURCE" "$KERVLO_WORK/build" "$KERVLO_PREFIX" "${cmake_args[@]}"
        cmake_build "$KERVLO_WORK/build"
        cmake_install "$KERVLO_WORK/build"
        ;;
    bootstrap|custom|script)
        build_checkpoint recipe "$PWD"
        recipe_build
        ;;
    *) exit 2 ;;
esac

if declare -F recipe_finish >/dev/null; then
    build_checkpoint finish "$PWD"
    recipe_finish
fi
