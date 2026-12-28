"""The fixed LLVM bootstrap contract and its stage-local operations."""

import os
import stat

from llvm_contract import LIBCXX_CONFIG, libcxx_launcher, llvm_commands
from store import checked, directory, require


PROJECTS = ("clang", "clang-tools-extra", "lld", "polly", "lldb")
RUNTIMES = ("compiler-rt", "libunwind", "libcxxabi", "libcxx", "openmp")
DISABLED = ("assertions", "tests", "examples", "benchmarks", "lto")
LLDB_DISABLED = ("SWIG", "PYTHON", "LUA", "LIBEDIT", "CURSES", "LZMA", "LIBXML2",
                 "TREESITTER", "PROTOCOL_SERVERS")


def fixed_options(system):
    options = dict.fromkeys(DISABLED, False)
    options.update(projects=PROJECTS, runtimes=RUNTIMES)
    if system == "Darwin":
        options["use_system_debugserver"] = True
    return options


def validate_llvm(recipe, system):
    data = recipe.declaration
    expected = fixed_options(system)
    options = data.get("options", {})
    require(data.get("version") == "23.1.7" and data.get("source_dir") == "llvm"
            and not recipe.arguments and "defines" not in data and "env" not in data
            and options == expected and all(type(options[k]) is type(v) for k, v in expected.items()),
            "llvm-bootstrap requires the reviewed projects, runtimes and platform settings")
    require(data.get("bin") == llvm_commands(system) and not any(data.get(k) for k in ("man", "helpers", "wrappers")),
            "llvm-bootstrap exports do not match the server policy")
    require(data["build"] == ("cmake", "ninja") and data["runtime"] == ("zlib", "zstd"),
            "llvm-bootstrap needs managed CMake, Ninja, zlib and zstd in order")


def cmake_arguments(context):
    env = context.environment
    darwin = context.plan.platform["os"] == "Darwin"
    targets = "X86" if context.plan.platform["arch"] == "x86_64" else "AArch64"
    if extra := context.plan.options["extra_target"]:
        targets += ";" + extra
    linker = env["LD"]
    stdlib = "libc++" if darwin else "libstdc++"
    baseline = (
        f"-DLLVM_TARGETS_TO_BUILD={targets}",
        f"-DLLVM_PARALLEL_COMPILE_JOBS={context.resources.jobs}",
        f"-DLLVM_PARALLEL_LINK_JOBS={context.resources.link_jobs}",
        f"-DPython3_EXECUTABLE={env['KERVLO_PYTHON']}", f"-DDEFAULT_SYSROOT={env.get('SDKROOT', '')}",
        f"-DCLANG_DEFAULT_CXX_STDLIB={stdlib}", f"-DCLANG_DEFAULT_LINKER={linker}",
        "-DLLVM_ENABLE_PER_TARGET_RUNTIME_DIR=OFF",
        "-DLLVM_ENABLE_ZLIB=FORCE_ON", "-DLLVM_ENABLE_ZSTD=FORCE_ON",
        f"-DZLIB_ROOT={context.dependencies['zlib']}", f"-Dzstd_DIR={context.dependencies['zstd']}/lib/cmake/zstd",
        "-DLLVM_ENABLE_LIBXML2=OFF", "-DLLVM_ENABLE_LIBEDIT=OFF", "-DLLVM_ENABLE_TERMINFO=OFF",
        "-DLLVM_ENABLE_CURL=OFF", "-DLLVM_ENABLE_LIBPFM=OFF", "-DLLVM_ENABLE_Z3_SOLVER=OFF",
        "-DLLVM_ENABLE_ASSERTIONS=OFF", "-DLLVM_INCLUDE_TESTS=OFF", "-DLLVM_INCLUDE_BENCHMARKS=OFF",
        "-DLLVM_INCLUDE_EXAMPLES=OFF", "-DLLVM_INCLUDE_DOCS=OFF", "-DLLVM_ENABLE_BINDINGS=OFF",
        "-DLLVM_ENABLE_LTO=OFF", "-DCOMPILER_RT_INCLUDE_TESTS=OFF",
        "-DLLVM_BUILD_LLVM_DYLIB=OFF", "-DLLVM_LINK_LLVM_DYLIB=OFF",
    )
    if not darwin:
        baseline += (f"-DLLVM_DEFAULT_TARGET_TRIPLE={env['KERVLO_LLVM_GCC_TARGET']}",)
    runtime = f"-DRUNTIMES_CMAKE_ARGS=-DCMAKE_LINKER={linker}"
    if context.stage.toolchain is None:
        return baseline + (
            "-DLLVM_ENABLE_PROJECTS=clang;lld", "-DLLVM_ENABLE_RUNTIMES=compiler-rt", runtime,
            "-DCOMPILER_RT_BUILD_SANITIZERS=OFF", "-DCOMPILER_RT_BUILD_XRAY=OFF",
            "-DCOMPILER_RT_BUILD_LIBFUZZER=OFF",
        )
    options = context.plan.recipe.declaration["options"]
    full = (
        "-DLLVM_ENABLE_PROJECTS=" + ";".join(options["projects"]),
        "-DLLVM_ENABLE_RUNTIMES=" + ";".join(options["runtimes"]),
        "-DLLVM_POLLY_LINK_INTO_TOOLS=ON",
        "-DLIBCXX_INCLUDE_TESTS=OFF", "-DLIBCXXABI_INCLUDE_TESTS=OFF", "-DLIBUNWIND_INCLUDE_TESTS=OFF",
        "-DLIBCXXABI_USE_LLVM_UNWINDER=ON",
        "-DLIBCXX_INSTALL_INCLUDE_DIR=include/kervlo-cxx/v1",
        "-DLIBCXX_INSTALL_INCLUDE_TARGET_DIR=include/kervlo-cxx/v1",
        "-DLIBCXX_INSTALL_LIBRARY_DIR=lib/kervlo-cxx",
        "-DLIBCXXABI_INSTALL_LIBRARY_DIR=lib/kervlo-cxx",
        "-DLIBUNWIND_INSTALL_LIBRARY_DIR=lib/kervlo-cxx",
        "-DLIBCXX_USE_COMPILER_RT=ON", "-DLIBCXXABI_USE_COMPILER_RT=ON", "-DLIBUNWIND_USE_COMPILER_RT=ON",
        *(f"-DLLDB_ENABLE_{feature}=OFF" for feature in LLDB_DISABLED),
    )
    if options.get("use_system_debugserver"):
        full += ("-DLLDB_USE_SYSTEM_DEBUGSERVER=ON",)
    if context.stage.final:
        full += ("-DLLVM_INSTALL_UTILS=ON",)
    runtime += (f";-DCMAKE_SHARED_LINKER_FLAGS=-fuse-ld={linker};-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld={linker}"
                ";-DOPENMP_INSTALL_LIBDIR=lib;-DLIBOMP_ENABLE_SHARED=ON;-DOPENMP_ENABLE_LIBOMPTARGET=OFF"
                f";-DLIBOMP_OMPT_SUPPORT=OFF;-DCMAKE_INSTALL_RPATH={context.paths.prefix}/lib/kervlo-cxx")
    return baseline + full + (runtime,)


def write_new(root, relative, text, *, executable=False):
    """Write only in real directories of the current stage. Never replace existing entries."""
    directory(root)
    require(root.resolve(strict=True) == root, f"redirected LLVM output: {root}")
    path = root / relative
    parent = root
    for part in path.relative_to(root).parts[:-1]:
        parent /= part
        directory(parent, create=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)
        if executable:
            os.fchmod(stream.fileno(), 0o755)
    checked(path, stat.S_ISREG)


def driver_configs(context, root, *, verify=False):
    if context.plan.platform["os"] != "Linux":
        return
    gcc = context.identity.record()["host"]["gcc_installation"]
    targets = [gcc["driver_target"]]
    if targets[0] == "x86_64-unknown-linux-gnu":
        targets.append("x86_64-pc-linux-gnu")
    text = f"--gcc-install-dir={gcc['directory']}\n"
    for target in targets:
        relative = f"bin/{target}.cfg"
        if verify:
            path = root / relative
            require(path.resolve(strict=True) == path, f"redirected Clang configuration: {path}")
            checked(path, stat.S_ISREG)
            require(path.read_bytes() == text.encode(), f"changed Clang configuration: {path}")
        else:
            write_new(root, relative, text)


def finish_stage(context):
    paths = context.paths
    driver_configs(context, paths.image)
    if context.stage.final:
        write_new(paths.image, "share/kervlo/libcxx.cfg", LIBCXX_CONFIG)
        write_new(paths.image, "bin/kervlo-clang-libc++", libcxx_launcher(paths.prefix), executable=True)
