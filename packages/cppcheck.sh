# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.22.0
url=https://github.com/cppcheck-opensource/cppcheck/archive/refs/tags/2.22.0.tar.gz
sha256=d74945deb2d50393430e07596b766f8a779512c7f60dac2a30ea64e059ece57b
upstream=https://api.github.com/repos/cppcheck-opensource/cppcheck/releases/latest
tag_pattern='^([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=cmake
build=(cmake@4.5.1)
cmake_args=(-DHAVE_RULES=OFF -DBUILD_CLI=ON -DBUILD_GUI=OFF -DBUILD_TESTS=OFF
            -DBUILD_MANPAGE=OFF -DUSE_BUNDLED_TINYXML2=ON)
bin=(cppcheck)

recipe_prepare() {
    cmake_args+=("-DPython3_EXECUTABLE=$KERVLO_PYTHON")
}
