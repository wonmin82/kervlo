# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.6.0
url=https://github.com/meta/zstd/releases/download/v1.6.0/zstd-1.6.0.tar.gz
sha256=2ba599ae2a257976278e7e71e998433a387bfd18aa7b78678229fd5d84f5e9b8
provenance=https://api.github.com/repos/meta/zstd/releases/assets/784897316
upstream=https://api.github.com/repos/meta/zstd/releases/latest
tag_pattern='^v([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=custom
host=(make)
build=(cmake)

recipe_build() {
    cmake_configure "$KERVLO_SOURCE/build/cmake" "$KERVLO_WORK/build" "$KERVLO_PREFIX" \
        -DZSTD_BUILD_SHARED=OFF -DZSTD_BUILD_STATIC=ON -DZSTD_BUILD_PROGRAMS=OFF \
        -DZSTD_BUILD_TESTS=OFF -DCMAKE_POSITION_INDEPENDENT_CODE=ON
    cmake_build "$KERVLO_WORK/build"
    cmake_install "$KERVLO_WORK/build"
}
