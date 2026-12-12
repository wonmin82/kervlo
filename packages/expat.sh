# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.11.0
url=https://github.com/libexpat/libexpat/releases/download/R_2_11_0/expat-2.11.0.tar.xz
sha256=61e7614b602201c28a189dafee78f5bceaee192bbde46a930752ff09cf5542fa
provenance=https://api.github.com/repos/libexpat/libexpat/releases/assets/783995361
upstream=https://api.github.com/repos/libexpat/libexpat/releases/latest
tag_pattern='^R_([0-9]+_[0-9]+_[0-9]+)$'
adapter=cmake
build=(cmake)
cmake_args=(-DEXPAT_BUILD_TOOLS=OFF -DEXPAT_BUILD_TESTS=OFF -DEXPAT_BUILD_EXAMPLES=OFF
            -DEXPAT_BUILD_DOCS=OFF -DEXPAT_SHARED_LIBS=ON)
