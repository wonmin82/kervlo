# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.12.0
url=https://github.com/JuliaStrings/utf8proc/releases/download/v2.12.0/utf8proc-2.12.0.tar.gz
sha256=a393fbef160835fb315bc3e91ba8d86f7a73a7cec9e6198b6c60b848b498bfeb
provenance=https://api.github.com/repos/JuliaStrings/utf8proc/releases/assets/587659533
upstream=https://api.github.com/repos/JuliaStrings/utf8proc/releases/latest
tag_pattern='^v([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=cmake
build=(cmake)
cmake_args=(-DBUILD_SHARED_LIBS=ON -DUTF8PROC_ENABLE_TESTING=OFF)
