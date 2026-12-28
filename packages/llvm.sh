# shellcheck shell=bash
# shellcheck disable=SC2034
version=23.1.7
url=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.7/llvm-project-23.1.7.src.tar.xz
sha256=dad1251bcc0b96000c6dc68097b571b7de9794cb77c30c0adbd35d297de6923c
provenance=https://api.github.com/repos/llvm/llvm-project/releases/assets/819417139
upstream=https://api.github.com/repos/llvm/llvm-project/releases/latest
tag_pattern='^llvmorg-([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=cmake
build=(cmake ninja)
runtime=(zlib zstd)
bin=(clang clang++ clangd clang-format clang-tidy llvm-ar llvm-nm llvm-objdump llvm-readelf
     llvm-strip llvm-symbolizer lld ld.lld ld64.lld lld-link wasm-ld
     llvm-config llvm-cov llvm-profdata llvm-as llvm-dis llvm-dwarfdump llvm-size llvm-objcopy opt llc)
bin+=(lldb)
if [[ ${KERVLO_OS-} == Linux ]]; then
    bin+=(lldb-server)
fi
bin+=(kervlo-clang-libc++)
