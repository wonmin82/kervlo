"""Offline source review of the LLVM integration. Never import product code."""

import ast
import re
from pathlib import Path


def check(ok, label):
    if not ok:
        raise SystemExit(label)


def syntax(source):
    return ast.parse(source, feature_version=(3, 11))


def structure(node):
    return ast.dump(node, include_attributes=False)


def function(tree, name):
    found = [n for group in [tree, *(v for v in tree.body if isinstance(v, ast.ClassDef))]
             for n in group.body if isinstance(n, ast.FunctionDef) and n.name == name]
    check(len(found) == 1, f"expected one definition of {name}")
    return found[0]


def binding(tree, name):
    return next(n.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(v, ast.Name) and v.id == name for v in n.targets))


def contains(tree, expr):
    expected = structure(syntax(expr).body[0].value)
    return any(structure(n) == expected for n in ast.walk(tree) if isinstance(n, ast.expr))


def calls(node, name):
    return sorted((n.lineno, n.col_offset) for n in ast.walk(node) if isinstance(n, ast.Call) and ast.unparse(n.func) == name)


def ordered(tree, name, *steps):
    method = function(tree, name)
    previous = (0, 0)
    for step in steps:
        line = next((i for i in calls(method, step) if i > previous), None)
        check(line is not None, f"{name}: missing or misplaced {step}")
        previous = line


def section(tree, name, condition):
    test = structure(syntax(condition).body[0].value)
    matches = [n for n in ast.walk(function(tree, name)) if isinstance(n, ast.If) and structure(n.test) == test]
    check(len(matches) == 1, f"{name}: expected branch {condition}")
    return matches[0]


def review(sources):
    trees = {key: syntax(data) for key, data in sources.items()}
    engine, cli, audit = (trees[key] for key in ("engine", "kervlo", "audit"))
    llvm, contract, apple = (trees[key] for key in ("llvm_profile", "llvm_contract", "apple_server"))
    stages = syntax("""(
        BuildStage("stage-1", "stage-1", False, source="llvm", private_prefix="bootstrap-1"),
        BuildStage("stage-2", "stage-2", False, StageToolchain("stage-1"), "llvm", "bootstrap-2"),
        BuildStage("stage-3", "stage-3", True, StageToolchain("stage-2"), "llvm"),
    )""").body[0].value
    check(structure(binding(engine, "LLVM_STAGES")) == structure(stages), "stage order")
    smoke = trees["dev_smoke"]
    for index, step in enumerate(binding(smoke, "STAGES").elts):
        stage = stages.elts[index]
        expected = dict(name=stage.args[0].value, destination="final" if stage.args[2].value else "private",
                        toolchain=stage.args[3].args[0].value if index else "host")
        check({key.arg: ast.literal_eval(key.value) for key in step.keywords} == expected, "smoke stage order")
    check(len(binding(smoke, "STAGES").elts) == len(stages.elts)
          and contains(function(smoke, "minimum_plan_bytes"), 'llvm.update(profile="llvm-bootstrap", stages=STAGES)'),
          "smoke stage bound")
    check(contains(function(engine, "create_plan"), 'validate_llvm(recipe, inputs["os"])')
          and contains(function(engine, "plan"), 'recipe.system == "cmake"')
          and contains(function(cli, "run_stage"), "commands(context)")
          and not any(isinstance(n, ast.Attribute) and n.attr == "worker"
                      for n in ast.walk(cli))
          and not any(isinstance(n, ast.Name) and n.id in ("WORKERS", "worker")
                      for n in ast.walk(engine))
          and contains(function(cli, "run_stage"), "plan.stages == LLVM_STAGES"),
          "registered plan")
    ordered(cli, "build", "self.environment", "parallelism", "self.run_stage", "inventory",
            "self.store.export_targets", "inspect_build", "self.store.publish")
    ordered(cli, "run_stage", "driver_configs", "self.check_development_inputs", "driver_configs",
            "self.check_server", "spawn", "finish_stage")
    check(contains(function(llvm, "finish_stage"), "driver_configs(context, paths.image)")
          and contains(function(llvm, "driver_configs"), 'targets.append("x86_64-pc-linux-gnu")')
          and contains(function(llvm, "write_new"), 'path.open("x", encoding="utf-8")'), "exclusive driver configs")
    gcc = function(trees["gcc_tools"], "gcc_development")
    check(contains(gcc, 'probe(cc, "-dumpfullversion") == release')
          and contains(gcc, 'probe(cxx, "-dumpmachine") == probe(cc, "-dumpmachine") == target')
          and contains(gcc, '("crt1.o", "Scrt1.o", "crti.o", "crtn.o")') and calls(gcc, "cxx_headers"),
          "GCC identity")
    commands = function(trees["adapters"], "commands")
    check(contains(commands, 'managed("ninja")') and contains(commands, 'managed("cmake")')
          and contains(commands, '(cmake, "--build", out, "--parallel", jobs)')
          and contains(commands, 'cmake_arguments(context)') and contains(cli, '''f" -fuse-ld={env['LD']}"''')
          and contains(cli, 'str(settings.nested_jobs)'), "tools and pools")
    check(ast.literal_eval(binding(llvm, "PROJECTS")) == ("clang", "clang-tools-extra", "lld", "polly", "lldb")
          and ast.literal_eval(binding(llvm, "RUNTIMES")) == ("compiler-rt", "libunwind", "libcxxabi", "libcxx", "openmp")
          and ast.literal_eval(binding(llvm, "LLDB_DISABLED")) ==
          ("SWIG", "PYTHON", "LUA", "LIBEDIT", "CURSES", "LZMA", "LIBXML2", "TREESITTER", "PROTOCOL_SERVERS"),
          "full projects and scripting")
    args = function(llvm, "cmake_arguments")
    first = section(llvm, "cmake_arguments", "context.stage.toolchain is None")
    check(isinstance(first.body[0], ast.Return) and contains(first, '"-DLLVM_ENABLE_PROJECTS=clang;lld"')
          and contains(first, '"-DLLVM_ENABLE_RUNTIMES=compiler-rt"')
          and all(contains(first, f'"-DCOMPILER_RT_BUILD_{key}=OFF"') for key in ("SANITIZERS", "XRAY", "LIBFUZZER"))
          and not any(isinstance(n, ast.Constant) and "LLDB" in str(n.value) and n.lineno <= first.end_lineno
                      for n in ast.walk(args)), "minimal stage")
    for guard, option in (("context.stage.final", "-DLLVM_INSTALL_UTILS=ON"),
                          ('options.get("use_system_debugserver")', "-DLLDB_USE_SYSTEM_DEBUGSERVER=ON")):
        branch = section(llvm, "cmake_arguments", guard)
        check(branch.lineno > first.end_lineno and contains(branch, repr(option))
              and sum(isinstance(n, ast.Constant) and n.value == option for n in ast.walk(args)) == 1, option)
    check(contains(args, 'f"-DLLDB_ENABLE_{feature}=OFF"') and contains(args, 'f"-DLLVM_PARALLEL_LINK_JOBS={context.resources.link_jobs}"')
          and contains(args, 'f"-DLLVM_PARALLEL_COMPILE_JOBS={context.resources.jobs}"')
          and contains(args, 'f"-DRUNTIMES_CMAKE_ARGS=-DCMAKE_LINKER={linker}"')
          and contains(args, 'baseline + full + (runtime,)'), "full stage flags")
    base = ast.literal_eval(binding(contract, "COMMANDS"))
    matrix = Path("docs/n01-baseline.md").read_text()
    row = next(line for line in matrix.splitlines() if line.startswith("| [llvm]("))
    check(base == (*row.split("|")[6].split(), "lldb") and len(base) == len(set(base)) == 27
          and contains(contract, 'COMMANDS + (("lldb-server",) if system == "Linux" else ()) + ("kervlo-clang-libc++",)')
          and contains(function(llvm, "validate_llvm"), 'data.get("bin") == llvm_commands(system)')
          and contains(function(audit, "llvm_outputs"), 'tuple(exports["bin"]) == llvm_commands(self.os)'),
          "ordered export contract")
    ordered(apple, "select_server", "selection", "candidate", "probe", "probe", "checked_tool_digest",
            "selection", "candidate")
    check(contains(apple, '''probe("/usr/bin/codesign", "--verify", "--strict", "--all-architectures",
          '-R=anchor apple and identifier "com.apple.debugserver"', str(path))''')
          and contains(apple, "arch in slices")
          and contains(apple, "inside(resolved, root)") and contains(apple, "inside(sdk, developer)"),
          "Apple provenance")
    check(contains(apple, 'candidate_path(developer.parent, "SharedFrameworks" / suffix)')
          and contains(apple, 'candidate_path(developer, "Library/PrivateFrameworks" / suffix)')
          and sources["apple_server"].index('"SharedFrameworks"') < sources["apple_server"].index('"Library/PrivateFrameworks"'),
          "Apple precedence")
    # PR #26 R08. Every dequeued symlink passes the raw target to the
    # candidate policy before expanding it, including links inside links.
    host = trees["host_tools"]
    walker = function(host, "resolve_host_path")
    links = section(host, "resolve_host_path", "stat.S_ISLNK(info.st_mode)")
    hook = section(host, "resolve_host_path", "check_link is not None")
    path = function(apple, "candidate_path")
    policy = function(path, "check_link")
    check(any(isinstance(loop, ast.While) and links in loop.body for loop in walker.body)
          and hook in links.body and not hook.orelse
          and structure(hook.body[0]) == structure(syntax("check_link(entry, target)").body[0])
          and calls(links, "os.readlink")[0] < calls(links, "check_link")[0] < calls(links, "remaining.extendleft")[0]
          and contains(links, "Path(os.readlink(entry))")
          and contains(policy, 'boundary(inside(entry.parent, root), "search root replaced")')
          and contains(policy, 'boundary(not target.is_absolute() and ".." not in target.parts, "unsafe link target")')
          and contains(path, "host_file(path, executable=True, observe=observe, check_link=check_link)")
          and contains(path, "host_directory(path, observe=observe, check_link=check_link)")
          and all(contains(function(host, f), "resolve_host_path(path, observe=observe, check_link=check_link)")
                  for f in ("host_file", "host_directory")), "Apple link hops")
    # R14. Only observed operations promote these errors to fixed trust failures.
    outer, = (n for n in function(host, "host_file").body if isinstance(n, ast.Try))
    for owner, operation, kind, reason in (
            (links, "target = Path(os.readlink(entry))", "OSError", "observed host alias changed"),
            (outer, "info = resolved.lstat()", "FileNotFoundError", "host file disappeared after resolution")):
        expected = syntax(f"""
try:
    {operation}
except {kind} as error:
    if observe is not None:
        reason = "{reason}"
        raise HostPathError(reason, reason) from error
    raise
""").body[0]
        check(any(structure(item) == structure(expected) for item in owner.body), "observed host path failure")
    check(contains(path, 'boundary(current == stamp, "search component replaced")')
          and contains(path, "seen.setdefault(entry, stamp) == stamp")
          and contains(function(apple, "select_server"), "candidate(developer, sdk) == (provider, chosen, path, walk)")
          and not any(isinstance(n, ast.Try) for n in ast.walk(function(apple, "candidate"))),
          "Apple search integrity")
    # R13. Directory entries can change the parent times and size. Only
    # the immediate parent of a missing regular leaf gets that exception.
    absent = function(apple, "confirm_absence")
    expected = syntax("""
for entry, stamp in previous.walk:
    try:
        info = entry.lstat()
    except FileNotFoundError as error:
        _, _, mode, _, _ = stamp[0]
        if entry == previous.path and stat.S_ISREG(mode):
            return
        raise HostPathError("Apple search component missing", "search component disappeared") from error
    if entry == previous.path.parent and stat.S_ISDIR(info.st_mode):
        boundary(trust(info) == stamp[0], "server parent replaced")
    else:
        boundary(identity(info) == stamp, "previous search component changed")
boundary(False, "previous server still present after search miss")
""")
    statements = absent.body[1:] if ast.get_docstring(absent) is not None else absent.body
    check(list(map(structure, statements)) == list(map(structure, expected.body))
          and structure(function(apple, "trust").body[0]) == structure(syntax(
              "return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid").body[0])
          and structure(function(apple, "identity").body[0]) == structure(syntax(
              "return trust(info), info.st_ctime_ns, info.st_mtime_ns, info.st_size").body[0]),
          "prior server walk")
    roots = function(apple, "server_roots")
    check(contains(roots, "pinned.get(entry) == stamp")
          and contains(roots, "host_directory(developer, observe=observe)")
          and contains(roots, "host_directory(sdk, observe=observe)")
          and contains(roots, "expected is None or anchors == expected")
          and calls(walker, "observe")[0] < calls(walker, "os.readlink")[0], "pinned developer and SDK")
    ordered(cli, "preflight", "requirements", "select_server", "self.store.prepare_cache")
    check(calls(function(cli, "doctor"), "select_server") and not any(
          calls(function(cli, f), "select_server") or calls(function(cli, f), "self.check_server")
          for f in ("plan_build", "resolve", "verify_builds", "apply_selection")), "server scope")
    check(contains(function(audit, "audit_policy"), 'key == ("llvm", "23.1.7", "Linux", "x86_64")')
          and contains(function(audit, "audit_policy"), '(package, version, host["os"], host["arch"])')
          and not calls(audit, "BUILD_DIR.fullmatch") and "llvm_profile" not in sources["audit"], "exact audit key")
    crt = binding(audit, "LLVM_I386_CRT")
    shared = binding(audit, "LLVM_I386_SHARED")
    check(contains(audit, 'Path("lib/clang/23/lib/linux")')
          and contains(crt, '("clang_rt.crtbegin-i386.o", "clang_rt.crtend-i386.o")')
          and [n.right.value for n in shared.keys] == [f"libclang_rt.{name}-i386.so"
              for name in ("asan", "ubsan_standalone", "ubsan_minimal", "scudo_standalone")]
          and [ast.unparse(n) for n in shared.values] == [
              "I386_SANITIZER_ABI | {'libm.so.6'}", "I386_SANITIZER_ABI | {'libm.so.6'}", "I386_C_ABI",
              "I386_C_ABI | {'libpthread.so.0', 'libdl.so.2', 'libm.so.6'}"], "six exact exceptions")
    ordered(audit, "inspect_files", "check_readelf", "walk", "private.check", "check_i386_shared_runtime",
            "check_i386_crt", "self.elf")
    check(contains(audit, "(info.st_dev, info.st_ino) not in public") and contains(audit, "relative in crt_paths")
          and contains(audit, "shared_paths.get(relative)") and contains(audit, "same_file(file.lstat())")
          and contains(audit, '("-t", "-S", "-L", "--dyn-syms")'), "i386 scope")
    check(contains(audit, '("lib/clang/23/include/omp.h", "include/kervlo-cxx/v1/vector")')
          and contains(audit, 'path == image / header and not path.stat().st_mode & 0o111')
          and contains(audit, 'artifact(f"lib/kervlo-cxx/{runtime}", "library")')
          and contains(audit, 'artifact(f"lib/{library}", "library")')
          and contains(audit, 'self.binary_types.get(path) == kind') and contains(audit, 'file.name.casefold() != "debugserver"')
          and contains(audit, "block[-self.overlap:]"), "mandatory artifacts")
    private = next(n for n in audit.body if isinstance(n, ast.ClassDef) and n.name == "PrivatePrefixes")
    init = function(private, "__init__")
    check(sum(isinstance(n, ast.Attribute) and n.attr == "root" and isinstance(n.ctx, ast.Store)
              for n in ast.walk(init)) == 1 and contains(init, 'os.fsencode(work_root) + b"/work-"')
          and contains(init, r'rb"[^/\0]{1,255}"') and contains(private, "match.end() == len(block)"),
          "same private roots")
    aliases = ast.literal_eval(binding(contract, "ALIASES"))
    check(aliases == {"clang++": "clang", "llvm-readelf": "llvm-readobj", "llvm-strip": "llvm-objcopy",
                      **dict.fromkeys(("ld.lld", "ld64.lld", "lld-link", "wasm-ld"), "lld")}
          and contains(audit, 'target.parent == image / "bin"')
          and contains(audit, 'ALIASES.get(command, command)') and contains(audit, 're.escape(name)'),
          "driver targets")
    setting = ast.literal_eval(binding(audit, "LIT_SETTING"))
    example = 'set(LLVM_DEFAULT_EXTERNAL_LIT "${LLVM_INSTALL_PREFIX}/bin/llvm-lit")'
    overrides = ('set( # other value\n LLVM_DEFAULT_EXTERNAL_LIT "/other/lit")',
                 'set([=[LLVM_DEFAULT_EXTERNAL_LIT]=] "/other/lit")')
    check(contains(function(audit, "check_lit"), 'source.count("LLVM_DEFAULT_EXTERNAL_LIT") == 1')
          and all((example + "\n" + extra).count("LLVM_DEFAULT_EXTERNAL_LIT") == 2 for extra in overrides),
          "alternate lit assignments")
    check(len(re.findall(setting, example)) == 1
          and len(re.findall(setting, example + '\nset(\n LLVM_DEFAULT_EXTERNAL_LIT "/other/lit")')) == 2
          and contains(audit, 're.finditer(LIT_SETTING, source)') and contains(audit, 'check_lit(config, self.prefix)'),
          "multiline override")
    check(contains(audit, 'omp.parent == image / "lib"') and contains(audit, 're.fullmatch(pattern, omp.name)'),
          "OpenMP provider")
    check(contains(audit, 'check_libcxx(image, self.os, artifact)')
          and contains(audit, 'resolved == provider')
          and contains(audit, '("libc++abi", "libunwind")') and contains(audit, 'selected.parent == root'),
          "libc++ linker")
    check(contains(audit, 'artifact(f"lib/kervlo-cxx/{linker.name}", "linker")'), "linker subject")
    check(contains(audit, "len(settings) == 1") and contains(audit, "re.escape(value)")
          and any(isinstance(n, ast.Constant) and n.value == r'\1\s*\)' for n in ast.walk(audit)), "full lit path")
    check(contains(audit, 'columns.index("filetype")') and contains(audit, 'len(types) == 1')
          and contains(audit, 'types[0] == "EXECUTE"'), "Mach type column")
    check(contains(gcc, "frontend.parent in frontend_dirs")
          and contains(trees["gcc_tools"], r'stream.read(4) == b"\x7fELF"')
          and contains(trees["gcc_tools"], 'path.name == name'), "GCC ELF inputs")
    check(contains(commands, 'managed("ninja") if ninja else env["KERVLO_HOST_MAKE"]')
          and contains(commands, 'f"-DCMAKE_MAKE_PROGRAM={program}"')
          and any(isinstance(n, ast.Assign) and ast.unparse(n) ==
                  "env['CMAKE_BUILD_PARALLEL_LEVEL'] = str(settings.nested_jobs)" for n in ast.walk(cli)), "Ninja binding")
    ordered(cli, "verify_builds", "store.record", "inspect_build", "verified.add", "VerifiedBuild")
    for name in ("build", "verify_builds"):
        node = function(cli, name)
        invocation = next(n for n in ast.walk(node) if isinstance(n, ast.Call) and ast.unparse(n.func) == "Audit")
        check({k.arg: ast.unparse(k.value) for k in invocation.keywords if k.arg in ("package", "version")}
              == {"package": "build[0]", "version": "build[1]"}, "audit record inputs")


sources = {key: Path("lib", key + ".py").read_text() for key in
           ("llvm_contract", "llvm_profile", "apple_server", "engine", "adapters", "audit", "gcc_tools", "kervlo", "host_tools", "dev_smoke")}
review(sources)
controls = (
    ("dev_smoke", 'toolchain="stage-2"', 'toolchain="stage-1"', "smoke stage order"),
    ("dev_smoke", 'llvm.update(profile="llvm-bootstrap", stages=STAGES)',
     'llvm.update(profile="llvm-bootstrap", stages=[])', "smoke stage bound"),
    ("apple_server", "entry == previous.path and stat.S_ISREG(mode)", "True", "prior server walk"),
    ("apple_server", "trust(info) == stamp[0]", "identity(info) == stamp", "prior server walk"),
    ("apple_server", "identity(info) == stamp,", "True,", "prior server walk"),
    ("apple_server", "pinned.get(entry) == stamp", "True", "pinned developer and SDK"),
    ("host_tools", 'reason = "observed host alias changed"', 'reason = str(error)', "observed host path failure"),
    ("host_tools", 'reason = "host file disappeared after resolution"',
     'reason = "observed host alias changed"', "observed host path failure"),
    ("host_tools", "check_link(entry, target)", "pass", "Apple link hops"),
    ("apple_server", "not target.is_absolute()", "True", "Apple link hops"),
    ("apple_server", '".." not in target.parts', "True", "Apple link hops"),
    ("apple_server", "current == stamp", "True", "Apple search integrity"),
    ("audit", 'source.count("LLVM_DEFAULT_EXTERNAL_LIT") == 1', "True", "alternate lit assignments"),
    ("audit", 'artifact(f"lib/kervlo-cxx/{linker.name}", "linker")', 'confined(linker, image)', "linker subject"),
    ("audit", "re.finditer(LIT_SETTING, source)", "re.finditer(LIT_SETTING, source.splitlines()[0])", "multiline override"),
    ("audit", 'omp.parent == image / "lib"', 'omp.parent == image / "lib/kervlo-cxx"', "OpenMP provider"),
    ("audit", 'resolved == provider', 'True', "libc++ linker"),
    ("audit", 'os.fsencode(work_root)', 'os.fsencode(workspace)', "same private roots"),
    ("llvm_contract", '"clang++": "clang"', '"clang++": "opt"', "driver targets"),
    ("audit", 'len(settings) == 1', 'len(settings) >= 1', "full lit path"),
    ("audit", 'include/kervlo-cxx/v1/vector', 'include/vector', "mandatory artifacts"),
    ("gcc_tools", 'frontend.parent in frontend_dirs', 'True', "GCC ELF inputs"),
    ("adapters", '-DCMAKE_MAKE_PROGRAM={program}', '-DCMAKE_MAKE_PROGRAM=/usr/bin/ninja', "Ninja binding"),
    ("audit", 'types[0] == "EXECUTE"', '"EXECUTE" in header', "Mach type column"),
    ("engine", 'StageToolchain("stage-2")', 'StageToolchain("stage-3")', "stage order"),
    ("llvm_profile", "x86_64-pc-linux-gnu", "i386-pc-linux-gnu", "exclusive driver configs"),
    ("llvm_profile", '"SWIG", "PYTHON"', '"SWIG", "PERL"', "full projects and scripting"),
    ("llvm_profile", "-DLLVM_ENABLE_PROJECTS=clang;lld", "-DLLVM_ENABLE_PROJECTS=clang;lld;lldb", "minimal stage"),
    ("llvm_profile", "-DLLDB_USE_SYSTEM_DEBUGSERVER=ON", "-DLLDB_USE_SYSTEM_DEBUGSERVER=OFF", "-DLLDB_USE_SYSTEM_DEBUGSERVER=ON"),
    ("llvm_contract", '("lldb-server",)', '("debugserver",)', "ordered export contract"),
    ("apple_server", "anchor apple and", "anchor trusted and", "Apple provenance"),
    ("audit", '"23.1.7", "Linux", "x86_64"', '"23.1.8", "Linux", "x86_64"', "exact audit key"),
    ("audit", "libclang_rt.ubsan_minimal-i386.so", "libclang_rt.ubsan_minimal-*.so", "six exact exceptions"),
    ("audit", "lib/clang/23/include/omp.h", "lib/clang/23/include/other.h", "mandatory artifacts"),
    ("kervlo", "version=build[1], optional=identity[", "version=build[0], optional=identity[", "audit record inputs"),
)
for key, old, new, reason in controls:
    check(sources[key].count(old) == 1, f"ambiguous mutation: {old}")
    try:
        review({**sources, key: sources[key].replace(old, new)})
    except SystemExit as error:
        check(error.code == reason, f"wrong rejection for {old}: {error.code}")
    else:
        raise SystemExit(f"missed mutation: {old}")
print(f"N02 source contracts passed, {len(controls)} specific mutations rejected")
