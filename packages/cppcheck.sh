# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.23.0
url=https://github.com/cppcheck-opensource/cppcheck/archive/refs/tags/2.23.0.tar.gz
sha256=ea25fe22db2b8570f8a08b38ffd1d669ef08428a84e64a22089e5a9c5a1d17b6
provenance=https://github.com/Homebrew/homebrew-core/blob/aa2ee1a881976cdc0ee37ffe728b0e283a9359b4/Formula/c/cppcheck.rb
upstream=https://api.github.com/repos/cppcheck-opensource/cppcheck/releases/latest
tag_pattern='^([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=cmake
build=(cmake)
runtime=(pcre2)
cmake_args=(-DHAVE_RULES=ON -DBUILD_CLI=ON -DBUILD_GUI=OFF -DBUILD_TESTS=OFF
            -DBUILD_MANPAGE=OFF -DUSE_BUNDLED_TINYXML2=ON)
bin=(cppcheck)
if [[ ${KERVLO_OS-} == Darwin ]]; then
    wrappers=(cppcheck)
fi

recipe_prepare() {
    local extension=so
    [[ $KERVLO_OS != Darwin ]] || extension=dylib
    cmake_args+=("-DPython3_EXECUTABLE=$KERVLO_PYTHON"
                 "-DPCRE_INCLUDE=$KERVLO_DEP_PCRE2/include"
                 "-DPCRE_LIBRARY=$KERVLO_DEP_PCRE2/lib/libpcre2-8.$extension")
}
