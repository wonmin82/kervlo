# shellcheck shell=bash
# shellcheck disable=SC2034
version=4.5.1
url=https://github.com/Kitware/CMake/releases/download/v4.5.1/cmake-4.5.1.tar.gz
sha256=a79bf33cbe05686fdf79c2bbbcfe5e8e62ad16d3d540fa737cbedfeed41fb69e
provenance=https://github.com/Kitware/CMake/releases/download/v4.5.1/cmake-4.5.1-SHA-256.txt
upstream=https://api.github.com/repos/Kitware/CMake/releases/latest
tag_pattern='^v([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=bootstrap
host=(make)
runtime=(openssl)
bin=(cmake ctest cpack)

recipe_build() {
    local options=(
        -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DBUILD_CursesDialog=OFF
        -DCMAKE_USE_OPENSSL=ON "-DOPENSSL_ROOT_DIR=$KERVLO_DEP_OPENSSL"
        -DOPENSSL_USE_STATIC_LIBS=ON -DCURL_CA_FALLBACK=ON
        -DCMAKE_DISABLE_FIND_PACKAGE_Libidn2=TRUE
        '-DCMAKE_SYSTEM_IGNORE_PREFIX_PATH=/usr/local;/opt/homebrew;/opt/local'
        -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF -DCMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY=OFF
        -DCMAKE_FIND_USE_CMAKE_ENVIRONMENT_PATH=OFF -DFETCHCONTENT_FULLY_DISCONNECTED=ON
    )
    if [[ $KERVLO_OS == Darwin ]]; then
        options+=("-DCMAKE_OSX_SYSROOT=$SDKROOT" "-DCMAKE_OSX_ARCHITECTURES=$KERVLO_ARCH")
    fi
    ./bootstrap "--prefix=$KERVLO_PREFIX" "--parallel=$KERVLO_JOBS" -- "${options[@]}"
    make_build
    make_install
}
