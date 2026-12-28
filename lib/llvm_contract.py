"""Fixed install-tree contract for LLVM 23.1.7, independent of any build plan."""

COMMANDS = (
    "clang", "clang++", "clangd", "clang-format", "clang-tidy",
    "llvm-ar", "llvm-nm", "llvm-objdump", "llvm-readelf", "llvm-strip",
    "llvm-symbolizer", "lld", "ld.lld", "ld64.lld", "lld-link", "wasm-ld",
    "llvm-config", "llvm-cov", "llvm-profdata", "llvm-as", "llvm-dis",
    "llvm-dwarfdump", "llvm-size", "llvm-objcopy", "opt", "llc", "lldb",
)
LIBCXX_CONFIG = """-stdlib=libc++
-nostdinc++
-isystem<CFGDIR>/../../include/kervlo-cxx/v1
-L<CFGDIR>/../../lib/kervlo-cxx
-Wl,-rpath,<CFGDIR>/../../lib/kervlo-cxx
"""


def llvm_commands(system):
    return COMMANDS + (("lldb-server",) if system == "Linux" else ()) + ("kervlo-clang-libc++",)


def libcxx_launcher(prefix):
    return (f'#!/bin/sh\nexec "{prefix}/bin/clang++" '
            f'--config="{prefix}/share/kervlo/libcxx.cfg" "$@"\n')
