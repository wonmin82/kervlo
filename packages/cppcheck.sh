# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.23.0
url=https://github.com/cppcheck-opensource/cppcheck/archive/refs/tags/2.23.0.tar.gz
upstream=https://api.github.com/repos/cppcheck-opensource/cppcheck/releases/latest
tag_pattern='^([0-9]+\.[0-9]+\.[0-9]+)$'
disabled='No authoritative upstream source archive SHA-256 was published for 2.23.0.'
adapter=cmake
build=(cmake@4.5.1 pkgconf@3.0.11)
runtime=(pcre2@10.49)
cmake_args=(-DHAVE_RULES=ON -DBUILD_CLI=ON -DBUILD_GUI=OFF -DBUILD_TESTS=OFF
            -DBUILD_MANPAGE=OFF -DUSE_BUNDLED_TINYXML2=ON)
bin=(cppcheck)
