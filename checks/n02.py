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
    value, = (n.value for n in tree.body if isinstance(n, ast.Assign)
              and any(isinstance(v, ast.Name) and v.id == name for v in n.targets))
    return value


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


def stages(engine, smoke):
    steps = binding(engine, "LLVM_STAGES").elts
    check(len(steps) == 3, "three LLVM stages required")
    fields = ("name", "output", "final", "toolchain", "source", "private_prefix")
    expected = []
    paths = set()
    previous = "host"
    for index, step in enumerate(steps):
        check(ast.unparse(step.func) == "BuildStage", "unsupported stage")
        check(len(step.args) <= len(fields), "unexpected stage argument")
        values = dict(zip(fields, step.args))
        for key in step.keywords:
            check(key.arg in fields and key.arg not in values, "ambiguous stage declaration")
            values[key.arg] = key.value
        tool = values.pop("toolchain", None)
        if tool and isinstance(tool, ast.Call) and ast.unparse(tool.func) == "StageToolchain":
            check(len(tool.args) + len(tool.keywords) == 1 and all(k.arg == "stage" for k in tool.keywords),
                  "invalid toolchain reference")
            provider = ast.literal_eval(tool.args[0] if tool.args else tool.keywords[0].value)
        else:
            check(tool is None or ast.literal_eval(tool) is None, "unknown toolchain")
            provider = "host"
        stage = {k: ast.literal_eval(v) for k, v in values.items()}
        name, final = stage["name"], stage["final"]
        check(name == f"stage-{index + 1}" and provider == previous and stage["source"] == "llvm"
              and final is (index == 2) and bool(stage.get("private_prefix")) != final, "LLVM stage chain")
        for path in filter(None, (stage["output"], stage.get("private_prefix"))):
            check(path not in paths and re.fullmatch("[a-z][a-z0-9-]*", path), "unsafe stage directory")
            paths.add(path)
        expected.append(dict(name=name, destination="final" if final else "private", toolchain=provider))
        previous = name
    check([{k.arg: ast.literal_eval(k.value) for k in step.keywords} for step in binding(smoke, "STAGES").elts]
          == expected, "smoke and build stages disagree")
    check(contains(function(engine, "validate_stages"), "stage.final is (index == len(stages) - 1)")
          and contains(function(engine, "create_plan"), "LLVM_STAGES"), "final stage publication")


def exceptions(audit):
    policy = function(audit, "audit_policy")
    result, = (n.value for n in ast.walk(policy) if isinstance(n, ast.Return))
    predicate = result.args[1]
    key = predicate.left if isinstance(predicate, ast.Compare) else None
    if isinstance(key, ast.Name):
        alias = key.id
        key, = (s.value for s in policy.body if isinstance(s, ast.Assign) and s.lineno < result.lineno
                and any(isinstance(t, ast.Name) and t.id == alias for t in s.targets))
    package, version, host = (a.arg for a in policy.args.args)
    check(ast.unparse(result.func) == "AuditPolicy" and isinstance(predicate, ast.Compare)
          and len(predicate.ops) == 1 and isinstance(predicate.ops[0], ast.Eq)
          and ast.literal_eval(predicate.comparators[0]) == ("llvm", "23.1.7", "Linux", "x86_64")
          and ast.unparse(key) == f"({package}, {version}, {host}['os'], {host}['arch'])", "exact audit key")
    check(any(isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "self.policy"
              and ast.unparse(n.value) == "audit_policy(package, version, host)" for n in ast.walk(audit)),
          "audit must use the recorded package and platform")
    check(ast.unparse(binding(audit, "LLVM_I386_ROOT")) == "Path('lib/clang/23/lib/linux')", "i386 root")
    crt = binding(audit, "LLVM_I386_CRT")
    gen, = crt.args
    loop, = gen.generators
    check(ast.unparse(crt.func) == "frozenset" and ast.unparse(gen.elt) == "LLVM_I386_ROOT / " + loop.target.id
          and not loop.ifs and set(ast.literal_eval(loop.iter)) == {"clang_rt.crtbegin-i386.o", "clang_rt.crtend-i386.o"},
          "i386 CRT allowlist")
    shared = binding(audit, "LLVM_I386_SHARED")
    c = {"libc.so.6", "libgcc_s.so.1", "ld-linux.so.2"}
    sanitizer = c | {"libdl.so.2", "librt.so.1", "libpthread.so.0", "libstdc++.so.6"}

    def libraries(node):
        if isinstance(node, ast.Name):
            return libraries(binding(audit, node.id))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return libraries(node.left) | libraries(node.right)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "frozenset":
            return set(ast.literal_eval(node.args[0]))
        return set(ast.literal_eval(node))

    allowed = {"asan": sanitizer | {"libm.so.6"}, "ubsan_standalone": sanitizer | {"libm.so.6"},
               "ubsan_minimal": c, "scudo_standalone": c | {"libpthread.so.0", "libdl.so.2", "libm.so.6"}}
    actual = {}
    for key, value in zip(shared.keys, shared.values, strict=True):
        check(isinstance(key.op, ast.Div) and ast.unparse(key.left) == "LLVM_I386_ROOT", "i386 runtime root")
        actual[ast.literal_eval(key.right)] = libraries(value)
    check(len(shared.keys) == len(actual) and actual == {f"libclang_rt.{name}-i386.so": abi for name, abi in allowed.items()}, "i386 runtime allowlist")
    inspect = function(audit, "inspect_files")
    guard = section(audit, "inspect_files", "self.policy.i386")
    for target, selector, validator in (("target_crt", "relative in crt_paths", "check_i386_crt"),
                                        ("target_shared", "shared_paths.get(relative)", "check_i386_shared_runtime")):
        branch = section(audit, "inspect_files", target)
        check(any(isinstance(n, ast.Assign) and any(ast.unparse(t) == target for t in n.targets)
                  and ast.unparse(n.value) == selector for n in ast.walk(inspect))
              and any(calls(stmt, validator) for stmt in branch.body), "unrestricted i386 selection")
    check(contains(inspect, "confined(file, image) == file") and contains(inspect, "(info.st_dev, info.st_ino) not in public")
          and calls(section(audit, "inspect_files", r'magic == b"\x7fELF" and not target_shared'), "self.elf"),
          "ordinary ELF or exported target bypass")
    uses = [n for n in ast.walk(function(audit, "inspect_files")) if isinstance(n, ast.Name)
            and n.id in ("LLVM_I386_CRT", "LLVM_I386_SHARED")]
    check(contains(guard, "(LLVM_I386_CRT, LLVM_I386_SHARED)") and not guard.orelse
          and all(n in ast.walk(guard) for n in uses), "i386 audit scope")


def review(sources):
    trees = {key: syntax(data) for key, data in sources.items()}
    engine, cli, audit = (trees[key] for key in ("engine", "kervlo", "audit"))
    llvm, contract, apple = (trees[key] for key in ("llvm_profile", "llvm_contract", "apple_server"))
    stages(engine, trees["dev_smoke"])
    exceptions(audit)
    check(calls(function(engine, "create_plan"), "validate_llvm")
          and calls(function(cli, "run_stage"), "commands")
          and contains(function(cli, "run_stage"), "plan.stages == LLVM_STAGES"), "registered plan")
    build = function(cli, "build")
    loop, = (n for n in build.body if isinstance(n, ast.For) and isinstance(n.iter, ast.Attribute)
             and n.iter.attr == "stages")
    step = ast.unparse(loop.target)
    check(contains(loop, f"completed[{step}.toolchain.stage]")
          and contains(loop, f"prefix if {step}.final else work / {step}.private_prefix")
          and contains(loop, f"dest if {step}.final else location")
          and contains(loop, f"image if {step}.final else logical")
          and any(isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == f"completed[{step}.name]"
                  and ast.unparse(n.value) == "paths.image" and n.lineno > calls(loop, "self.run_stage")[0][0]
                  for n in loop.body)
          and all(line > loop.end_lineno for line, _ in calls(build, "self.store.publish")),
          "use the preceding stage and publish only the final image")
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
          and calls(commands, "cmake_arguments"), "managed build tools")
    check(ast.literal_eval(binding(llvm, "PROJECTS")) == ("clang", "clang-tools-extra", "lld", "polly", "lldb")
          and ast.literal_eval(binding(llvm, "RUNTIMES")) == ("compiler-rt", "libunwind", "libcxxabi", "libcxx", "openmp")
          and ast.literal_eval(binding(llvm, "LLDB_DISABLED")) ==
          ("SWIG", "PYTHON", "LUA", "LIBEDIT", "CURSES", "LZMA", "LIBXML2", "TREESITTER", "PROTOCOL_SERVERS"),
          "full projects and scripting")
    args = function(llvm, "cmake_arguments")
    first = section(llvm, "cmake_arguments", "context.stage.toolchain is None")
    check(any(isinstance(n, ast.Return) for n in first.body) and contains(first, '"-DLLVM_ENABLE_PROJECTS=clang;lld"')
          and contains(first, '"-DLLVM_ENABLE_RUNTIMES=compiler-rt"')
          and all(contains(first, f'"-DCOMPILER_RT_BUILD_{key}=OFF"') for key in ("SANITIZERS", "XRAY", "LIBFUZZER"))
          and not any(isinstance(n, ast.Constant) and "LLDB" in str(n.value) and n.lineno <= first.end_lineno
                      for n in ast.walk(args)), "minimal stage")
    for guard, option in (("context.stage.final", "-DLLVM_INSTALL_UTILS=ON"),
                          ('options.get("use_system_debugserver")', "-DLLDB_USE_SYSTEM_DEBUGSERVER=ON")):
        branch = section(llvm, "cmake_arguments", guard)
        sites = [n for n in ast.walk(args) if isinstance(n, ast.Constant) and n.value == option]
        check(sites and all(any(n in ast.walk(stmt) for stmt in branch.body) for n in sites), option)
    flags = {n.value for n in ast.walk(args) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    check({"-DLLVM_PARALLEL_LINK_JOBS=", "-DLLVM_PARALLEL_COMPILE_JOBS=", "-DLLDB_ENABLE_",
           "-DRUNTIMES_CMAKE_ARGS=-DCMAKE_LINKER=", "-DLLVM_ENABLE_ZLIB=FORCE_ON",
           "-DLLVM_ENABLE_ZSTD=FORCE_ON", "-DLLVM_ENABLE_PROJECTS=", "-DLLVM_ENABLE_RUNTIMES=",
           "-DLLVM_POLLY_LINK_INTO_TOOLS=ON", "X86", "AArch64"} <= flags
          and any(isinstance(n, ast.comprehension) and ast.unparse(n.iter) == "LLDB_DISABLED"
                  for n in ast.walk(args)), "LLVM projects, parallelism and runtime options")
    base = ast.literal_eval(binding(contract, "COMMANDS"))
    check(len(set(base)) == len(base) and set(base) == set("""
          clang clang++ clangd clang-format clang-tidy llvm-ar llvm-nm llvm-objdump llvm-readelf llvm-strip
          llvm-symbolizer lld ld.lld ld64.lld lld-link wasm-ld llvm-config llvm-cov llvm-profdata llvm-as
          llvm-dis llvm-dwarfdump llvm-size llvm-objcopy opt llc lldb
          """.split()) and contains(contract, '("lldb-server",) if system == "Linux" else ()')
          and contains(contract, '"kervlo-clang-libc++"')
          and contains(function(llvm, "validate_llvm"), 'data.get("bin") == llvm_commands(system)')
          and contains(function(audit, "llvm_outputs"), 'tuple(exports["bin"]) == llvm_commands(self.os)'),
          "platform export contract")
    ordered(apple, "select_server", "selection", "candidate", "probe", "probe", "checked_tool_digest",
            "selection", "candidate")
    check(contains(function(apple, "select_server"), '''probe("/usr/bin/codesign", "--verify", "--strict", "--all-architectures",
          '-R=anchor apple and identifier "com.apple.debugserver"', str(path))''')
          and contains(function(apple, "select_server"), "arch in slices")
          and contains(function(apple, "select_server"), 'native["arch"]')
          and contains(function(apple, "select_server"), 'native["os"] == "Darwin"')
          and contains(apple, 'probe("/usr/bin/lipo", "-archs", str(path))')
          and contains(apple, "inside(resolved, root)") and contains(apple, "inside(sdk, developer)"),
          "Apple provenance")
    candidate = function(apple, "candidate")
    check(contains(candidate, 'candidate_path(developer.parent, "SharedFrameworks" / suffix)')
          and contains(apple, 'candidate_path(developer, "Library/PrivateFrameworks" / suffix)')
          and any(isinstance(n, ast.If) and contains(n, '"SharedFrameworks"')
                  and any(isinstance(r, ast.Return) for r in ast.walk(n)) for n in candidate.body),
          "Apple precedence")
    host = trees["host_tools"]
    walker = function(host, "resolve_host_path")
    links = section(host, "resolve_host_path", "stat.S_ISLNK(info.st_mode)")
    hook = section(host, "resolve_host_path", "check_link is not None")
    path = function(apple, "candidate_path")
    policy = function(path, "check_link")
    check(any(isinstance(loop, ast.While) and links in loop.body for loop in walker.body)
          and hook in links.body and not hook.orelse
          and contains(hook, "check_link(entry, target)")
          and calls(links, "os.readlink")[0] < calls(links, "check_link")[0] < calls(links, "remaining.extendleft")[0]
          and contains(links, "Path(os.readlink(entry))")
          and contains(policy, 'inside(entry.parent, root)')
          and contains(policy, 'not target.is_absolute() and ".." not in target.parts')
          and contains(path, "host_file(path, executable=True, observe=observe, check_link=check_link)")
          and contains(path, "host_directory(path, observe=observe, check_link=check_link)")
          and contains(function(host, "host_file"),
                       "resolve_host_path(path, observe=observe, check_link=check_link, check_path=check_path)")
          and contains(function(host, "host_directory"),
                       "resolve_host_path(path, observe=observe, check_link=check_link)"), "Apple link hops")
    for owner, operation in ((links, "os.readlink"), (function(host, "host_file"), "resolved.lstat")):
        check(any(isinstance(n, ast.Try) and any(calls(s, operation) for s in n.body)
                  and any(calls(h, "HostPathError") for h in n.handlers) for n in ast.walk(owner)),
              "observed host path failure")
    check(contains(path, 'current == stamp')
          and contains(path, "seen.setdefault(entry, stamp) == stamp")
          and contains(function(apple, "select_server"), "candidate(developer, sdk) == (provider, chosen, path, walk)")
          and not any(isinstance(n, ast.Try) for n in ast.walk(function(apple, "candidate"))),
          "Apple search integrity")
    absent = function(apple, "confirm_absence")
    check(contains(absent, "entry == previous.path and stat.S_ISREG(mode)")
          and contains(absent, "trust(info) == stamp[0]") and contains(absent, "identity(info) == stamp")
          and calls(absent, "HostPathError"), "previous server walk")
    for method, fields in (("trust", {"st_dev", "st_ino", "st_mode", "st_uid", "st_gid"}),
                           ("identity", {"st_ctime_ns", "st_mtime_ns", "st_size"})):
        check(fields <= {n.attr for n in ast.walk(function(apple, method)) if isinstance(n, ast.Attribute)},
              "server identity")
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
    ordered(audit, "inspect_files", "check_readelf", "walk", "private.check", "check_i386_shared_runtime",
            "check_i386_crt", "self.elf")
    check(contains(audit, "same_file(file.lstat())")
          and contains(audit, '("-t", "-S", "-L", "--dyn-syms")'), "i386 scope")
    check(contains(audit, '("lib/clang/23/include/omp.h", "include/kervlo-cxx/v1/vector")')
          and contains(audit, 'path == image / header and not path.stat().st_mode & 0o111')
          and contains(audit, 'artifact(f"lib/kervlo-cxx/{runtime}", "library")')
          and contains(audit, 'artifact(f"lib/{library}", "library")')
          and contains(audit, 'self.binary_types.get(path) == kind') and contains(audit, 'file.name.casefold() != "debugserver"')
          and contains(audit, "block[-self.overlap:]"), "mandatory artifacts")
    private = next(n for n in audit.body if isinstance(n, ast.ClassDef) and n.name == "PrivatePrefixes")
    init = function(private, "__init__")
    check(contains(init, 'os.fsencode(work_root) + b"/work-"')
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
    check(contains(function(audit, "check_lit"), 'source.count("LLVM_DEFAULT_EXTERNAL_LIT") == 1'),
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
    check(contains(commands, 'f"-DCMAKE_MAKE_PROGRAM={program}"')
          and contains(cli, '"CMAKE_BUILD_PARALLEL_LEVEL"'), "Ninja binding")
    ordered(cli, "verify_builds", "store.record", "inspect_build", "verified.add", "VerifiedBuild")
    for name in ("build", "verify_builds"):
        node = function(cli, name)
        invocation = next(n for n in ast.walk(node) if isinstance(n, ast.Call) and ast.unparse(n.func) == "Audit")
        check({k.arg: ast.unparse(k.value) for k in invocation.keywords if k.arg in ("package", "version")}
              == {"package": "build[0]", "version": "build[1]"}, "audit record inputs")


sources = {key: Path("lib", key + ".py").read_text() for key in
           ("llvm_contract", "llvm_profile", "apple_server", "engine", "adapters", "audit", "gcc_tools", "kervlo", "host_tools", "dev_smoke")}
review(sources)
print("N02 LLVM stages, exports, platform trust and audit boundaries passed")
