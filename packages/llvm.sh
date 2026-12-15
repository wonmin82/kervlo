# shellcheck shell=bash
# shellcheck disable=SC2034
version=23.1.7
url=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.7/llvm-project-23.1.7.src.tar.xz
sha256=dad1251bcc0b96000c6dc68097b571b7de9794cb77c30c0adbd35d297de6923c
provenance=https://api.github.com/repos/llvm/llvm-project/releases/assets/819417139
upstream=https://api.github.com/repos/llvm/llvm-project/releases/latest
tag_pattern='^llvmorg-([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=custom
build=(cmake ninja)
runtime=(zlib zstd)
bin=(clang clang++ clangd clang-format clang-tidy llvm-ar llvm-nm llvm-objdump llvm-readelf
     llvm-strip llvm-symbolizer lld ld.lld ld64.lld lld-link wasm-ld
     llvm-config llvm-cov llvm-profdata llvm-as llvm-dis llvm-dwarfdump llvm-size llvm-objcopy opt llc)
if [[ ${KERVLO_OS-} == Linux ]]; then
    bin+=(lldb lldb-server)
fi

write_native_gcc_config() {
    local bin_dir=$1 target
    local config_targets=("$KERVLO_LLVM_GCC_TARGET")
    if [[ $KERVLO_LLVM_GCC_TARGET == x86_64-unknown-linux-gnu ]]; then
        config_targets+=(x86_64-pc-linux-gnu)
    fi
    mkdir -p "$bin_dir"
    if [[ ! -d $bin_dir || -L $bin_dir ]]; then
        printf 'Unsafe Clang configuration directory: %s\n' "$bin_dir" >&2
        return 1
    fi
    # Limit the default to these native glibc target spellings.
    for target in "${config_targets[@]}"; do
        (set -o noclobber; printf '%s\n' "--gcc-install-dir=$KERVLO_LLVM_GCC_INSTALL_DIR" \
            > "$bin_dir/$target.cfg")
    done
}

recipe_build() {
    # ExternalProject launches nested CMake builds. Reserve one parent
    # Ninja slot for each serial nested build instead of spawning a second pool.
    export CMAKE_BUILD_PARALLEL_LEVEL=1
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
        "-DCLANG_DEFAULT_CXX_STDLIB=$stdlib" "-DCLANG_DEFAULT_LINKER=$LD"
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
    local projects='clang;clang-tools-extra;lld;polly'
    if [[ $KERVLO_OS == Linux ]]; then
        projects="$projects;lldb"
    fi
    local full=(
        "-DLLVM_ENABLE_PROJECTS=$projects"
        '-DLLVM_ENABLE_RUNTIMES=compiler-rt;libunwind;libcxxabi;libcxx;openmp'
        -DLLVM_POLLY_LINK_INTO_TOOLS=ON
        -DLIBCXX_INCLUDE_TESTS=OFF -DLIBCXXABI_INCLUDE_TESTS=OFF -DLIBUNWIND_INCLUDE_TESTS=OFF
        -DLIBCXXABI_USE_LLVM_UNWINDER=ON
        -DLIBCXX_INSTALL_INCLUDE_DIR=include/kervlo-cxx/v1
        -DLIBCXX_INSTALL_INCLUDE_TARGET_DIR=include/kervlo-cxx/v1
        -DLIBCXX_INSTALL_LIBRARY_DIR=lib/kervlo-cxx
        -DLIBCXXABI_INSTALL_LIBRARY_DIR=lib/kervlo-cxx
        -DLIBUNWIND_INSTALL_LIBRARY_DIR=lib/kervlo-cxx
        -DLIBCXX_USE_COMPILER_RT=ON -DLIBCXXABI_USE_COMPILER_RT=ON -DLIBUNWIND_USE_COMPILER_RT=ON
    )
    if [[ $KERVLO_OS == Linux ]]; then
        full+=(-DLLDB_ENABLE_SWIG=OFF -DLLDB_ENABLE_PYTHON=OFF -DLLDB_ENABLE_LUA=OFF
               -DLLDB_ENABLE_LIBEDIT=OFF -DLLDB_ENABLE_CURSES=OFF -DLLDB_ENABLE_LZMA=OFF
               -DLLDB_ENABLE_LIBXML2=OFF -DLLDB_ENABLE_TREESITTER=OFF -DLLDB_ENABLE_PROTOCOL_SERVERS=OFF)
    fi
    local first="$KERVLO_WORK/bootstrap-1" second="$KERVLO_WORK/bootstrap-2"
    local out1="$KERVLO_WORK/stage-1" out2="$KERVLO_WORK/stage-2" out3="$KERVLO_WORK/stage-3"
    if [[ $KERVLO_OS == Linux ]]; then
        : "${KERVLO_LLVM_GCC_INSTALL_DIR:?missing validated LLVM GCC installation}"
        : "${KERVLO_LLVM_GCC_TARGET:?missing native LLVM GCC target}"
        baseline+=("-DLLVM_DEFAULT_TARGET_TRIPLE=$KERVLO_LLVM_GCC_TARGET")
        # ExternalProject invokes Clang from each build tree for runtimes and builtins.
        write_native_gcc_config "$out1/bin"
        write_native_gcc_config "$out2/bin"
        write_native_gcc_config "$out3/bin"
    fi
    local runtime_linker="-DCMAKE_LINKER=$LD;-DCMAKE_SHARED_LINKER_FLAGS=-fuse-ld=$LD;-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=$LD"
    # Clang searches its own lib directory when linking with -fopenmp=libomp.
    local openmp="-DOPENMP_INSTALL_LIBDIR=lib;-DLIBOMP_ENABLE_SHARED=ON;-DOPENMP_ENABLE_LIBOMPTARGET=OFF;-DLIBOMP_OMPT_SUPPORT=OFF"
    cmake_configure "$KERVLO_SOURCE/llvm" "$out1" "$first" "${baseline[@]}" \
        '-DLLVM_ENABLE_PROJECTS=clang;lld' -DLLVM_ENABLE_RUNTIMES=compiler-rt \
        "-DRUNTIMES_CMAKE_ARGS=-DCMAKE_LINKER=$LD" \
        -DCOMPILER_RT_BUILD_SANITIZERS=OFF -DCOMPILER_RT_BUILD_XRAY=OFF \
        -DCOMPILER_RT_BUILD_LIBFUZZER=OFF
    cmake_build "$out1"
    "$KERVLO_DEP_CMAKE/bin/cmake" --install "$out1"
    if [[ $KERVLO_OS == Linux ]]; then
        write_native_gcc_config "$first/bin"
    fi

    CC="$first/bin/clang" CXX="$first/bin/clang++" \
        LDFLAGS="$LDFLAGS -fuse-ld=$LD" \
        cmake_configure "$KERVLO_SOURCE/llvm" "$out2" "$second" "${baseline[@]}" "${full[@]}" \
        "-DRUNTIMES_CMAKE_ARGS=$runtime_linker;$openmp;-DCMAKE_INSTALL_RPATH=$second/lib/kervlo-cxx"
    cmake_build "$out2"
    "$KERVLO_DEP_CMAKE/bin/cmake" --install "$out2"
    if [[ $KERVLO_OS == Linux ]]; then
        write_native_gcc_config "$second/bin"
    fi

    CC="$second/bin/clang" CXX="$second/bin/clang++" \
        LDFLAGS="$LDFLAGS -fuse-ld=$LD" \
        cmake_configure "$KERVLO_SOURCE/llvm" "$out3" "$KERVLO_PREFIX" "${baseline[@]}" "${full[@]}" \
        -DLLVM_INSTALL_UTILS=ON \
        "-DRUNTIMES_CMAKE_ARGS=$runtime_linker;$openmp;-DCMAKE_INSTALL_RPATH=$KERVLO_PREFIX/lib/kervlo-cxx"
    cmake_build "$out3"
    cmake_install "$out3"
    if [[ $KERVLO_OS == Linux ]]; then
        write_native_gcc_config "$KERVLO_IMAGE/bin"
    fi

    local omp_library=libomp.so
    [[ $KERVLO_OS != Darwin ]] || omp_library=libomp.dylib
    if [[ ! -f $KERVLO_IMAGE/lib/$omp_library || ! -f $KERVLO_IMAGE/lib/clang/${version%%.*}/include/omp.h ]]; then
        printf '%s\n' 'LLVM staging is missing the expected OpenMP library or Clang resource header.' >&2
        return 1
    fi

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
