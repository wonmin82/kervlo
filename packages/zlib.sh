# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.4
url=https://github.com/madler/zlib/releases/download/v1.4/zlib-1.4.tar.xz
sha256=4f11c512053d7bab8d9e9b89bde3575add3e4c50a383b42ef6cb837035fc5a7c
provenance=https://api.github.com/repos/madler/zlib/releases/assets/712419912
upstream=https://api.github.com/repos/madler/zlib/releases/latest
tag_pattern='^v([0-9]+\.[0-9.]+)$'
adapter=custom
host=(make)

recipe_build() {
    CFLAGS="$CFLAGS -fPIC" ./configure --static "--prefix=$KERVLO_PREFIX" "--libdir=$KERVLO_PREFIX/lib"
    make_build
    make_install
}
