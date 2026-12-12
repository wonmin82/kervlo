# shellcheck shell=bash
# shellcheck disable=SC2034
version=5.5.1
url=https://www.lua.org/ftp/lua-5.5.1.tar.gz
sha256=1c4b4068d67061f2a2231ad2b5422e77acea1487ea9890f6320af614f4373dce
provenance=https://www.lua.org/ftp/
upstream=https://www.lua.org/ftp/
tag_pattern='lua-([0-9]+\.[0-9]+\.[0-9]+)\.tar\.gz"'
adapter=custom
host=(make)

recipe_build() {
    local target=linux
    [[ $KERVLO_OS != Darwin ]] || target=macosx
    local api=${version%.*}
    local modules="$KERVLO_PREFIX/share/lua/$api"
    local path_flag="-DLUA_PATH_DEFAULT='\"$modules/?.lua;$modules/?/init.lua\"'"
    local cpath_flag="-DLUA_CPATH_DEFAULT='\"$KERVLO_PREFIX/lib/lua/$api/?.so\"'"
    make -j "$KERVLO_JOBS" "$target" "CC=$CC" "AR=$AR rcu" "RANLIB=$RANLIB" \
        "MYCFLAGS=$CFLAGS -fPIC $path_flag $cpath_flag" "MYLDFLAGS=$LDFLAGS"
    make "INSTALL_TOP=$KERVLO_IMAGE" install
}
