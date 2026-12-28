"""Source-only checks for the Bash integration window. Never import the product."""

import ast
from pathlib import Path
import re
import subprocess


def check(condition, reason):
    if not condition:
        raise SystemExit(reason)


def body(module, function):
    source = Path("lib", module + ".py").read_bytes()
    tree = ast.parse(source, feature_version=(3, 9))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function)
    return ast.get_source_segment(source.decode(), node)


def ordered(module, function, *tokens):
    text = body(module, function)
    offset = 0
    for token in tokens:
        offset = text.index(token, offset) + len(token)
    print(f"{module}.{function}: {' -> '.join(tokens)}")


matrix = Path("docs/n01-baseline.md").read_text()
recipes = sorted(Path("packages").glob("*.sh"))
counts = [len(recipes), 0, 0, 0, 0]
names = {path.stem for path in recipes}
for path in recipes:
    source = path.read_text()
    row = next(line for line in matrix.splitlines() if line.startswith(f"| [{path.stem}]("))
    columns = [v.strip() for v in row.split("|")]
    for i, (field, column) in enumerate((("bin", 6), ("build", 4), ("runtime", 5), ("patch", 7)), 1):
        match = re.search(r"^" + field + r"=\(([^)]*)\)", source, re.M)
        values = match[1].split() if match else []
        check((" ".join(values) or "–") == columns[column], f"{path}: baseline differs for {field}")
        counts[i] += int(bool(values)) if field == "bin" else len(values)
        if field in ("build", "runtime"):
            check(set(values) <= names - {path.stem}, f"{path}: unknown dependency")
        if field == "patch":
            version = re.search(r"^version=(.+)$", source, re.M)[1]
            for value in values:
                check(Path("patches", path.stem, version, value).is_file(), f"missing {value}")
    check(re.search(r"^sha256=[a-f0-9]{64}$", source, re.M), f"invalid pin in {path}")
check(counts == [26, 10, 17, 30, 2], f"baseline changed: {counts}")
print("catalog", counts)

ordered("store", "initialize_store", "flock(", "flag(MARKER", '"lock"', "flag(GENERATION", "complete()")
ordered("store", "locked", "self.structure()", "os.open(", "flock(", "self.structure()", "yield True")
ordered("store", "_read_installation", 'entry["schema"] == 2', 'identity["schema"] == 4', "identity_hash(")
ordered("kervlo", "main", "store_snapshot(", "remove_installations(", "install_packages(")
ordered("kervlo", "plan_build", "openssl_directory()", "BuildIdentity.capture(")
ordered("kervlo", "update_packages", "plan_roots(", "resolve(", "preflight(", "execute(", "apply_selection(")
ordered("kervlo", "requirements", "providers(", "paths[tool] = system_tool(")
ordered("engine", "providers", "previous[0] == provider", "dependencies.host", "dependencies.build")
ordered("kervlo", "build", "for step in plan.stages", "detect_resources(", "parallelism(", "run_stage(",
        "completed[step.name]", "inspect_build(", "self.store.publish(")
ordered("kervlo", "run_stage", "self.check_inputs()", "before_command(", "spawn(")
ordered("adapters", "before_command", 'command.operation == "Configure"', "check_openssl_directory(")
ordered("adapters", "check_openssl_directory", "openssl_directory()", '["openssldir"]')
ordered("build_diagnostics", "capture", "self.save(", "print_diagnostic_error(", "raise")
ordered("source", "engine_digests", "lstat()", "S_ISLNK", "collect(child)", "sorted(files.items())")
ordered("build_test", "source_inputs", "engine_digests(")
ordered("kervlo", "check_inputs", "engine_digests(", "digest(path)")
for function in ("plan", "validate_stages", "create_plan", "resolve_options"):
    tree = ast.parse(body("engine", function))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            check(ast.unparse(node.func).split(".")[-1] not in
                  {"open", "stat", "exists", "resolve", "run", "Popen", "eval", "exec", "system"},
                  f"unexpected planning side effect in {function}")

tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "bin", "lib", "fixtures"]).split(b"\0")
for raw in filter(None, tracked):
    path = Path(raw.decode())
    check(path.is_file() and not path.is_symlink(), f"unsafe tracked engine path {path}")
print("tracked engine files", len(tracked) - 1)

# Validate imports by inspecting declarations, without evaluating any module.
modules = {p.stem: ast.parse(p.read_bytes(), feature_version=(3, 9)) for p in Path("lib").glob("*.py")}
for name, module in modules.items():
    for node in ast.walk(module):
        if isinstance(node, ast.ImportFrom) and node.module in modules:
            declared = {v.id for v in ast.walk(modules[node.module])
                        if isinstance(v, ast.Name) and isinstance(v.ctx, ast.Store)}
            declared.update(n.name for n in modules[node.module].body if isinstance(n, (ast.FunctionDef, ast.ClassDef)))
            for alias in node.names:
                check(alias.name in declared, f"{name}: missing {node.module}.{alias.name}")
print("local imports checked", len(modules))


# Inspect concrete operands, guards and call sites. No product expression is evaluated.
def function(name):
    module, method = name.split(".")
    found = [n for n in ast.walk(modules[module]) if isinstance(n, ast.FunctionDef) and n.name == method]
    check(len(found) == 1, f"ambiguous or missing function {name}")
    return found[0]


def expression(text):
    return ast.dump(ast.parse(text, mode="eval", feature_version=(3, 9)).body)


def contains(node, text):
    expected = expression(text)
    return any(ast.dump(n) == expected for n in ast.walk(node) if isinstance(n, ast.expr))


def calls(node, name):
    return sorted((n for n in ast.walk(node) if isinstance(n, ast.Call) and ast.unparse(n.func) == name),
                  key=lambda n: (n.lineno, n.col_offset))


def requires(name, *conditions):
    guards = [call.args[0] for call in calls(function(name), "require")]
    for condition in conditions:
        check(any(contains(g, condition) for g in guards), f"{name}: missing guard operand {condition}")


def sequence(name, *sites):
    node = function(name)
    position = (0, 0)
    for site in sites:
        match = next((c for c in calls(node, site) if (c.lineno, c.col_offset) > position), None)
        check(match, f"{name}: expected call to {site} after {position}")
        position = (match.lineno, match.col_offset)


requires("store.check_root", "observed_entry(parent) == parent_id", "observed_entry(named) == root_id",
         "generation(root, fd) == stamp", "same_entry(named, os.fstat(fd))")
requires("store.structure", "current.st_nlink == 1",
         "same_entry(expected, current)", "same_entry(current, named)", "initial == entries")
sequence("store.locked", "os.open", "fcntl.flock", "self.structure")
sequence("store.structure", "self.check_root", "os.fstat", "checked", "same_entry")
sequence("removal.execute_removal", "confirm_removal", "store.guard_write", "store.activate", "release_history",
         "store.guard_write", "store.record", "store.stage_removal", "clear_cleanup_targets")
sequence("store.stage_removal", "self.guard_write", "os.fchmod", "self.guard_write", "prefix.rename")
sequence("store.activate", "self.guard_write", "path.rename", "self.guard_write", "os.replace")
sequence("removal.release_history", "store.guard_write", "path.rename")
sequence("removal.clear_cleanup_targets", "store.guard_write", "path.unlink", "purge")
sequence("store.purge", "store.guard_write", "os.unlink", "store.guard_write", "os.rmdir")
print("R01 held descriptor and removal boundaries")

build = function("kervlo.build")
sequence("kervlo.build", "inspect_build", "self.check_inputs", "self.check_development_inputs",
         "check_openssl_directory", "write_data", "check_openssl_directory", "self.store.publish")
requires("adapters.check_openssl_directory", 'openssl_directory() == host["openssldir"]')
check(contains(function("adapters.check_openssl_directory"), 'plan.host_rule == "linux-certificate-directory"'),
      "certificate selection must be profile-specific")
configure = [c for c in calls(function("adapters.commands"), "Command")
             if isinstance(c.args[0], ast.Constant) and c.args[0].value == "Configure"]
check(len(configure) == 1 and sum(contains(v, 'f"--openssldir={cert}"') for v in configure[0].args[2].elts) == 1,
      "Configure needs one pinned certificate argument")
print("R02 Configure and publication gates")

sequence("kervlo.preflight", "requirements", "self.check_development_inputs", "self.store.prepare_cache")
sequence("kervlo.run_stage", "self.check_inputs", "self.check_development_inputs", "before_command", "spawn")
sequence("kervlo.check_development_inputs", "check_gcc_inputs", "check_fingerprint", "verify_external")
requires("kervlo.check_development_inputs", 'item["sha256"] == host["python_embed"][key]')
gcc = function("gcc_tools.check_gcc_inputs")
check(any(isinstance(n, ast.For) and contains(n.iter, 'installation["inputs"].items()')
          and contains(n, 'development_input(item["path"], name, executable=name in FRONTENDS)')
          for n in ast.walk(gcc)), "recheck every GCC pin")
requires("gcc_tools.check_gcc_inputs", "current == item")
print("R03 development pins and preflight")

requires("host_tools.verify_external", 'embedding_abi(spec) == spec["abi"]')
sequence("host_tools.verify_external", "check_fingerprint", "check_fingerprint", "check_fingerprint",
         "check_fingerprint", "embedding_abi")
abi = function("host_tools.embedding_abi")
check(contains(abi, 'os.path.samefile(sys.executable, spec["file"]["resolved"])') and
      contains(abi, "literal_abi(data, version)") and contains(function("host_tools.literal_abi"), "ast.parse(data)")
      and not any(calls(node, fn) for node in (abi, function("host_tools.literal_abi"))
                  for fn in ("exec", "eval", "probe")),
      "pinned Python aliases and static metadata")
print("R04 pinned ABI and verified aliases")

digest = function("build_test.execution_digest")
initial, extension, result = digest.body
check(contains(initial, '{"source": source, "names": names, "plan": planned, "exclusions": exclusions, '
                        '"options": options}') and initial.targets[0].id == "inputs"
      and isinstance(extension, ast.If) and expression("tests is not None") == ast.dump(extension.test)
      and not extension.orelse and len(extension.body) == 1
      and ast.dump(extension.body[0]) == ast.dump(ast.parse('inputs["selection"] = tests.selection()').body[0])
      and isinstance(result, ast.Return) and ast.dump(result.value) == expression("identity_hash(inputs)"),
      "ordinary execution must hash just the original five fields")
check(len(calls(function("build_test.run_build_test"), "execution_digest")[0].args) == 5,
      "ordinary build-test must use the default fingerprint")
print("R05 default and extended digest payloads")

check(contains(function("test_contracts.selection"), "(g.scope, g.target, g.granted, g.expires)"),
      "fingerprint initial scope decisions")
intersect = function("test_contracts.intersect_permissions")
requires("test_contracts.intersect_permissions", "case_id not in blocked", "len(initial) == len(fixture.scopes)",
         "grant.target == latest.target", "grant.granted", "latest.granted", "remaining > 0")
for operand in ("current.get((package, key, scope))", "min(grant.expires, latest.expires)",
                "min(remaining, expires - now)", "Authorization(scope, grant.target, expires, True)"):
    check(contains(intersect, operand), f"permission intersection missing {operand}")
sequence("test_contracts.intersect_permissions", "blocked.add", "current.get", "min", "min", "require",
         "blocked.remove")
sequence("test_contracts.bind", "intersect_permissions", "cls")
print("R06 scope intersection, expiry and blocking")

sequence("source.engine_digests", "stat.S_ISLNK", "path.name.endswith", "valid_input_path", "digest")
requires("store.validate_identity", "valid_input_path(key)")
check(contains(function("source.valid_input_path"), 're.fullmatch(r"[A-Za-z0-9_+.-]+", part)') and
      contains(function("source.valid_input_path"), 'part not in (".", "..")'), "unsafe input grammar")
print("R07 shared input grammar")

check(contains(build, '(("CC", "clang"), ("CXX", "clang++"))')
      and contains(build, "confined(invocation, previous)") and contains(build, "checked(target, stat.S_ISREG)")
      and contains(build, "os.access(invocation, os.X_OK)") and any(
          isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "compilers[key.lower()]"
          and ast.dump(n.value) == expression("str(invocation)") for n in ast.walk(build)),
      "stage driver invocation must survive validation")
requires("kervlo.requirements", 'plan.recipe.profile != "llvm-bootstrap" or plan.worker')
check(contains(function("adapters.commands"), '("CXX_COMPILER", "CXX")'), "missing CMake C++ binding")
print("R08 compiler names and LLVM worker guard")

sequence("engine.plan", "validate_arguments", "Profile.create_plan")
sequence("adapters.commands", "validate_arguments", "resolve")
requires("engine.validate_arguments", "flag in PREFIX_OPTIONS", "ref.name == PREFIX_OPTIONS[flag]",
         "type(ref) is DependencyPrefix", 'ref.path == ""', "ref.tool is False",
         'ref.name in recipe.declaration["runtime"]', "flag not in seen")
check(contains(modules["engine"], '{"--with-libssl-prefix": "openssl", "--with-libz-prefix": "zlib"}')
      and contains(function("adapters.commands"), 'f"{v[0]}={resolve(context, v[1])}"'),
      "prefix flag bindings and argv")
print("R09 direct runtime roots")

inputs = function("kervlo.check_inputs")
check(ast.dump(inputs.body[0]) == ast.dump(ast.parse("tool_cache = {}").body[0]), "cache must be per check")
requires("kervlo.check_inputs", 'checked_tool_digest(Path(host["tools"][tool]), tool_cache) == checksum')
sequence("host_tools.checked_tool_digest", "host_file", "os.open", "os.fstat", "check_host_permissions",
         "cache.get", "stream_digest", "host_file", "os.fstat", "resolved.lstat")
requires("host_tools.checked_tool_digest", "key(os.fstat(fd)) == expected", "key(resolved.lstat()) == expected")
check(any(isinstance(n, ast.If) and ast.dump(n.test) == expression("actual is None")
          and contains(n, "stream_digest(stream)") for n in ast.walk(function("host_tools.checked_tool_digest"))),
      "hash only a cache miss")
print("R10 digest reuse and per-reference validation")
