# shellcheck shell=bash
# shellcheck disable=SC2034
version=23.1.7
url=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.7/llvm-project-23.1.7.src.tar.xz
sha256=dad1251bcc0b96000c6dc68097b571b7de9794cb77c30c0adbd35d297de6923c
upstream=https://api.github.com/repos/llvm/llvm-project/releases/latest
tag_pattern='^llvmorg-([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=custom
build=(cmake@4.5.1 ninja@1.13.2)
runtime=(zlib@1.4 zstd@1.6.0)
bin=(clang clang++ clangd clang-format clang-tidy llvm-ar llvm-nm llvm-objdump llvm-readelf
     llvm-strip llvm-symbolizer lld ld.lld ld64.lld lld-link wasm-ld)

recipe_build() {
    local targets=X86
    [[ $KERVLO_ARCH != arm64 ]] || targets=AArch64
    if [[ -n $KERVLO_LLVM_EXTRA_TARGET ]]; then
        targets="$targets;$KERVLO_LLVM_EXTRA_TARGET"
    fi

    local stdlib=libstdc++ sdk=
    if [[ $KERVLO_OS == Darwin ]]; then
        stdlib=libc++
        sdk=$SDKROOT
    fi
    local baseline=(
        -G Ninja "-DCMAKE_MAKE_PROGRAM=$KERVLO_DEP_NINJA/bin/ninja"
        "-DLLVM_TARGETS_TO_BUILD=$targets"
        "-DLLVM_PARALLEL_COMPILE_JOBS=$KERVLO_JOBS" "-DLLVM_PARALLEL_LINK_JOBS=$KERVLO_LINK_JOBS"
        "-DPython3_EXECUTABLE=$KERVLO_PYTHON" "-DDEFAULT_SYSROOT=$sdk"
        "-DCLANG_DEFAULT_CXX_STDLIB=$stdlib" '-DCLANG_DEFAULT_LINKER=/usr/bin/ld'
        -DLLVM_ENABLE_PER_TARGET_RUNTIME_DIR=OFF
        -DLLVM_ENABLE_ZLIB=FORCE_ON -DLLVM_ENABLE_ZSTD=FORCE_ON
        "-DZLIB_ROOT=$KERVLO_DEP_ZLIB" "-Dzstd_DIR=$KERVLO_DEP_ZSTD/lib/cmake/zstd"
        -DLLVM_ENABLE_LIBXML2=OFF -DLLVM_ENABLE_LIBEDIT=OFF -DLLVM_ENABLE_TERMINFO=OFF
        -DLLVM_ENABLE_CURL=OFF -DLLVM_ENABLE_LIBPFM=OFF -DLLVM_ENABLE_Z3_SOLVER=OFF
        -DLLVM_ENABLE_ASSERTIONS=OFF -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF
        -DLLVM_INCLUDE_EXAMPLES=OFF -DLLVM_INCLUDE_DOCS=OFF -DLLVM_ENABLE_BINDINGS=OFF
        -DLLVM_ENABLE_LTO=OFF -DCOMPILER_RT_INCLUDE_TESTS=OFF
        -DLLVM_BUILD_LLVM_DYLIB=OFF -DLLVM_LINK_LLVM_DYLIB=OFF
    )
    local full=(
        '-DLLVM_ENABLE_PROJECTS=clang;clang-tools-extra;lld'
        '-DLLVM_ENABLE_RUNTIMES=compiler-rt;libunwind;libcxxabi;libcxx'
        -DLIBCXX_INCLUDE_TESTS=OFF -DLIBCXXABI_INCLUDE_TESTS=OFF -DLIBUNWIND_INCLUDE_TESTS=OFF
        -DLIBCXXABI_USE_LLVM_UNWINDER=ON
        -DLIBCXX_INSTALL_INCLUDE_DIR=include/kervlo-cxx/v1
        -DLIBCXX_INSTALL_INCLUDE_TARGET_DIR=include/kervlo-cxx/v1
        -DLIBCXX_INSTALL_LIBRARY_DIR=lib/kervlo-cxx
        -DLIBCXXABI_INSTALL_LIBRARY_DIR=lib/kervlo-cxx
        -DLIBUNWIND_INSTALL_LIBRARY_DIR=lib/kervlo-cxx
        -DLIBCXX_USE_COMPILER_RT=ON -DLIBCXXABI_USE_COMPILER_RT=ON -DLIBUNWIND_USE_COMPILER_RT=ON
    )
    local first="$KERVLO_WORK/bootstrap-1" second="$KERVLO_WORK/bootstrap-2"
    local out1="$KERVLO_WORK/stage-1" out2="$KERVLO_WORK/stage-2" out3="$KERVLO_WORK/stage-3"
    cmake_configure "$KERVLO_SOURCE/llvm" "$out1" "$first" "${baseline[@]}" \
        '-DLLVM_ENABLE_PROJECTS=clang;lld' -DLLVM_ENABLE_RUNTIMES=compiler-rt \
        -DCOMPILER_RT_BUILD_SANITIZERS=OFF -DCOMPILER_RT_BUILD_XRAY=OFF \
        -DCOMPILER_RT_BUILD_LIBFUZZER=OFF
    cmake_build "$out1"
    "$KERVLO_DEP_CMAKE/bin/cmake" --install "$out1"

    CC="$first/bin/clang" CXX="$first/bin/clang++" \
        LDFLAGS="$LDFLAGS -fuse-ld=$LD" \
        cmake_configure "$KERVLO_SOURCE/llvm" "$out2" "$second" "${baseline[@]}" "${full[@]}" \
        "-DRUNTIMES_CMAKE_ARGS=-DCMAKE_INSTALL_RPATH=$second/lib/kervlo-cxx"
    cmake_build "$out2"
    "$KERVLO_DEP_CMAKE/bin/cmake" --install "$out2"

    CC="$second/bin/clang" CXX="$second/bin/clang++" \
        LDFLAGS="$LDFLAGS -fuse-ld=$LD" \
        cmake_configure "$KERVLO_SOURCE/llvm" "$out3" "$KERVLO_PREFIX" "${baseline[@]}" "${full[@]}" \
        "-DRUNTIMES_CMAKE_ARGS=-DCMAKE_INSTALL_RPATH=$KERVLO_PREFIX/lib/kervlo-cxx"
    cmake_build "$out3"
    cmake_install "$out3"

    mkdir -p "$KERVLO_IMAGE/share/kervlo"
    cat > "$KERVLO_IMAGE/share/kervlo/libcxx.cfg" <<'CONFIG'
-stdlib=libc++
-nostdinc++
-isystem<CFGDIR>/../../include/kervlo-cxx/v1
-L<CFGDIR>/../../lib/kervlo-cxx
-Wl,-rpath,<CFGDIR>/../../lib/kervlo-cxx
CONFIG
    # A separate driver preserves the ordinary driver's host C++ header and ABI defaults.
    cat > "$KERVLO_IMAGE/bin/kervlo-clang-libc++" <<CONFIG
#!/bin/sh
exec "$KERVLO_PREFIX/bin/clang++" --config="$KERVLO_PREFIX/share/kervlo/libcxx.cfg" "\$@"
CONFIG
    chmod 755 "$KERVLO_IMAGE/bin/kervlo-clang-libc++"
}
bin+=(kervlo-clang-libc++)
