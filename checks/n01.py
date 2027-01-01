"""Source-only checks for the integrated TOML catalog. Never import the product."""

import ast
from copy import deepcopy
from pathlib import Path
import re
import subprocess
import tomllib


def check(condition, reason):
    if not condition:
        raise SystemExit(reason)


def body(module, function):
    source = Path("lib", module + ".py").read_bytes()
    tree = ast.parse(source, feature_version=(3, 11))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == function)
    return ast.get_source_segment(source.decode(), node)


def ordered(module, function, *tokens):
    text = body(module, function)
    offset = 0
    for token in tokens:
        offset = text.index(token, offset) + len(token)
    print(f"{module}.{function}: {' -> '.join(tokens)}")


matrix = Path("docs/n01-baseline.md").read_text()
recipes = sorted(Path("packages").glob("*.toml"))
counts = [len(recipes), 0, 0, 0, 0]
names = {path.stem for path in recipes}
for path in recipes:
    check(not path.is_symlink() and path.is_file(), f"unsafe recipe: {path}")
    data = tomllib.loads(path.read_bytes().decode("utf-8"))
    source = data["source"]
    row = next(line for line in matrix.splitlines() if line.startswith(f"| [{path.stem}]("))
    columns = [v.strip() for v in row.split("|")]
    for i, (field, column) in enumerate((("bin", 6), ("build", 4), ("runtime", 5), ("patch", 7)), 1):
        if field == "bin":
            values = data.get("exports", {}).get("bin", [])
            if path.stem == "llvm":
                check(values[-1:] == ["lldb"], "missing common LLDB addition")
                values = values[:-1]  # Platform-specific tails checked by N05.
        elif field == "patch":
            values = source.get("patches", [])
        else:
            values = data.get("dependencies", {}).get(field, [])
        check((" ".join(values) or "–") == columns[column], f"{path}: baseline differs for {field}")
        counts[i] += int(bool(values)) if field == "bin" else len(values)
        if field in ("build", "runtime"):
            check(set(values) <= names - {path.stem}, f"{path}: unknown dependency")
        if field == "patch":
            version = data["package"]["version"]
            for value in values:
                check(Path("patches", path.stem, version, value).is_file(), f"missing {value}")
    check(re.fullmatch(r"[a-f0-9]{64}", source["sha256"]), f"invalid pin in {path}")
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
ordered("test_install", "snapshot", "index.source_inputs(", "engine_digests(")
ordered("kervlo", "check_inputs", "engine_digests(", "self.recipes.index.recheck(")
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
modules = {p.stem: ast.parse(p.read_bytes(), feature_version=(3, 11)) for p in Path("lib").glob("*.py")}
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
    return ast.dump(ast.parse(text, mode="eval", feature_version=(3, 11)).body)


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

requires("host_tools.verify_external", 'abi == spec["abi"]')
sequence("host_tools.verify_external", "check_fingerprint", "check_fingerprint", "check_fingerprint",
         "check_fingerprint", "embedding_abi")
abi = function("host_tools.embedding_abi")
check(contains(abi, 'os.path.samefile(sys.executable, spec["file"]["resolved"])') and
      contains(function("host_tools.read_configuration"), "literal_abi(data, version)")
      and contains(function("host_tools.literal_abi"), "ast.parse(data)")
      and not any(calls(node, fn) for node in (abi, function("host_tools.literal_abi"),
                   function("host_tools.live_configuration"), function("host_tools.read_configuration"))
                  for fn in ("exec", "eval", "probe")),
      "pinned Python aliases and static metadata")
print("R04 pinned ABI and verified aliases")

digest = function("test_verdicts.execution_digest")
versions, filter_options, initial, extension, result = digest.body
check(contains(versions, "type(version) is int and version in (1, 2)") and
      ast.dump(filter_options) == ast.dump(ast.parse(
          'if version == 2:\n'
          '    require(type(options["diagnostics"]) is bool, "invalid diagnostics option")\n'
          '    options = {key: value for key, value in options.items() if key != "diagnostics"}').body[0]),
      "only version 2 excludes diagnostic presentation")
check(contains(initial, '{"source": source, "names": names, "plan": planned, "exclusions": exclusions, '
                        '"options": options}') and initial.targets[0].id == "inputs"
      and isinstance(extension, ast.If) and expression("tests is not None") == ast.dump(extension.test)
      and not extension.orelse and len(extension.body) == 1
      and ast.dump(extension.body[0]) == ast.dump(ast.parse('inputs["selection"] = tests').body[0])
      and isinstance(result, ast.Return) and ast.dump(result.value) == expression("identity_hash(inputs)"),
      "ordinary execution must hash just the original five fields")
check(len(calls(function("dev_engine.run_engine"), "execution_digest")[0].args) == 5,
      "ordinary dev build must use the default fingerprint")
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
requires("kervlo.requirements", 'plan.recipe.profile != "llvm-bootstrap" or (plan.stages == LLVM_STAGES)')
check(contains(function("adapters.commands"), '("CXX_COMPILER", "CXX")'), "missing CMake C++ binding")
requires("kervlo.run_stage", "plan.stages == LLVM_STAGES")
print("R08 compiler names and registered LLVM execution guard")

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
requires("kervlo.check_inputs", 'checked_tool_digest(Path(selected), tool_cache) == checksum')
sequence("host_tools.checked_tool_digest", "host_file", "os.open", "os.fstat", "check_host_permissions",
         "cache.get", "stream_digest", "host_file", "os.fstat", "resolved.lstat")
requires("host_tools.checked_tool_digest", "key(os.fstat(fd)) == expected", "key(resolved.lstat()) == expected")
check(any(isinstance(n, ast.If) and ast.dump(n.test) == expression("actual is None")
          and contains(n, "stream_digest(stream)") for n in ast.walk(function("host_tools.checked_tool_digest"))),
      "hash only a cache miss")
print("R10 digest reuse and per-reference validation")


def statements(node, *expected):
    """Match adjacent statements in the same block, including their exact argument expressions."""
    pattern = [ast.dump(ast.parse(item, feature_version=(3, 11)).body[0]) for item in expected]
    for section in ast.walk(node):
        for _, block in ast.iter_fields(section):
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                actual = [ast.dump(item) for item in block]
                if any(actual[i:i + len(pattern)] == pattern for i in range(len(actual))):
                    return True
    return False


def branch(node, condition):
    found = [n for n in ast.walk(node) if isinstance(n, ast.If) and ast.dump(n.test) == expression(condition)]
    check(len(found) == 1, f"missing or ambiguous guard: {condition}")
    return found[0]


# A cache can be absent. Pin that decision and include it in the same guard as the store.
structure = function("store.structure")
check(contains(structure, "self.check_root(self.root, self.snapshot)") and
      contains(branch(structure, "self.cache is not None"), "self.check_root(self.cache, self.cache_state)"),
      "missing independent cache snapshot")
requires("store.check_root", "lookup(root.parent) is None", "lookup(root) is None",
         'marker_stamp(marker(root, "cache", fd=fd)) == stamp')
check(contains(function("store.cache_snapshot"), 'marker(root, "cache", fd=fd)')
      and not calls(function("store.cache_snapshot"), "generation"), "cache ownership marker")
sequence("store.prepare_cache", "self.guard_write", "cache_snapshot", "self.guard_write")
sequence("removal.cleanup_plan", "store.structure", "store.cache.iterdir")
removal = function("removal.execute_removal")
approval = branch(removal, "bulk and not args.yes and not confirm_removal(operation)")
check(any(isinstance(n, ast.Return) for n in approval.body)
      and any(isinstance(t, ast.Try) and t.lineno > approval.end_lineno
              and contains(t.body[0], "store.guard_write()") and calls(t, "store.activate")
              and calls(t, "release_history") for t in removal.body), "guard all approval paths before mutation")
clear = function("removal.clear_cleanup_targets")
check(statements(clear, "store.guard_write()", "if role is None:\n    path.unlink()\n"
                 "else:\n    purge(store, path, role, expected)"), "guard both kinds of cleanup")
print("R11 cache snapshots, approval and cleanup")

# Distinguish the success path from exception handlers. The boundary branch must never try recovery.
publish = function("store.publish")
primary = next(n for n in ast.walk(publish) if isinstance(n, ast.Try)
               and any(contains(stmt, "image.rename(prefix)") for stmt in n.body))
check([ast.unparse(h.type) for h in primary.handlers] == ["StoreBoundary", "BaseException"],
      "publication boundary must precede general recovery")
rejection, recovery = primary.handlers
check(isinstance(rejection.body[-1], ast.Raise) and not calls(rejection, "os.fchmod")
      and not calls(rejection, "prefix.rename"), "boundary must stop publication")
normal = ast.Module(body=primary.body, type_ignores=[])
check(statements(normal, "check_target(image, fd)", "os.fchmod(fd, MOVABLE_ROOT)")
      and statements(normal, "check_target(image, fd, prefix)", "image.rename(prefix)")
      and statements(normal, "self._read_installation(prefix, build, verify=True)", "check_target(prefix, fd)",
                     "os.fchmod(fd, SEALED_ROOT)"), "guard publication before move and after inventory")
requires("store.check_target", "same_entry(directory(path), os.fstat(fd))", "lookup(destination) is None")
check(contains(function("store.check_target").body[0], "self.guard_write()")
      and statements(recovery, "check_target(prefix, fd, image)", "os.fchmod(fd, MOVABLE_ROOT)",
                     "check_target(prefix, fd, image)", "prefix.rename(image)")
      and statements(recovery, "raise original from violation"), "guard recovery and retain original status")
check(statements(function("kervlo.install"), "self.store.guard_write()", "directory(prefix.parent, True, private=True)")
      and contains(branch(function("store.scratch"), "not self.rejected"), "purge(self, path, role, expected)")
      and contains(function("build_diagnostics.capture"), "not isinstance(error.__cause__, StoreBoundary)"),
      "reject writes and evidence collection after boundary loss")
print("R12 guarded publication, recovery and exception handling")

requires("host_tools.embedding_abi", "stdlib in resolved.parents", "len(candidates) == 1")
requires("host_tools.read_configuration", "expected == (info.st_dev, info.st_ino)", "len(data) <= 1024 * 1024")
requires("host_tools.literal_abi", "len(statements) == 1", "isinstance(node, ast.Assign)",
         "len(node.targets) == 1", 'node.targets[0].id == "build_time_vars"', "isinstance(node.value, ast.Dict)",
         "isinstance(key, ast.Constant)", "isinstance(key.value, str)", "key.value not in fields",
         "isinstance(value, ast.Constant)", 'fields.get("VERSION") == version', "isinstance(abi, str)")
literal = function("host_tools.literal_abi")
check(any(isinstance(loop, ast.For) and contains(loop.iter, "zip(node.value.keys, node.value.values)")
          and any(contains(guard, "key.value not in fields") and guard.lineno < loop.body[-1].lineno
                  for guard in calls(loop, "require"))
          and ast.dump(loop.body[-1]) == ast.dump(ast.parse("fields[key.value] = value.value").body[0])
          for loop in ast.walk(literal)), "validate keys before mapping insertion")
print("R13 one literal configuration and unique ABI evidence")

keys = function("engine.autotools_key")
check(contains(keys, 'value.partition("=")[0]')
      and statements(branch(keys, 'name.startswith("--without-")'), 'return "--with-" + name[len("--without-"):]')
      and statements(branch(keys, 'name.startswith("--disable-")'), 'return "--enable-" + name[len("--disable-"):]'),
      "normalize negative options and values")
requires("engine.validate_argument", "key not in PREFIX_OPTIONS")
check(contains(branch(function("engine.validate_argument"), 'system == "autotools"'), "autotools_key(value)")
      and statements(function("engine.validate_arguments"), "flag = validate_argument(recipe.system, arg)")
      and contains(function("engine.validate_arguments"), "seen.add(flag)"), "deduplicate logical keys")
print("R14 negative prefix reservation and feature conflicts")

plan = function("test_contracts.test_plan")
check(statements(modules["test_contracts"], 'LEVELS = ("functional", "acceptance")')
      and contains(plan, 'groups[case["level"]].append((package, key, freeze(case), fixture, permissions))')
      and statements(plan, "cases = tuple(case for name in LEVELS for case in groups[name])",
                     "tools = tuple(dict.fromkeys(tool for _, _, _, fixture, _ in cases for tool in fixture.tools))",
                     "return TestPlan(tuple(targets), level, cases, tools, tuple(exclusions))"),
      "cases and tools must share the same stable order")
check(not calls(plan, "sorted") and contains(plan, 'exclusions.append((package, key, "acceptance only"))')
      and any(isinstance(n, ast.ListComp) and contains(n.generators[0].iter, "self.cases")
              and contains(n.elt, "(g.scope, g.target, g.granted, g.expires)")
              for n in ast.walk(function("test_contracts.selection")))
      and len(calls(function("dev_engine.run_engine"), "request.selection")) == 1
      and contains(function("dev_engine.run_engine"), "json.loads(json_line(request.selection()))")
      and ast.unparse(calls(function("dev_engine.run_engine"), "execution_digest")[1].args[-1]) == "selection",
      "ordered case permissions must reach the extended digest")
runner = function("dev_engine.run_engine")
check(statements(runner, "selection = json.loads(json_line(request.selection()))",
                 "execution_fingerprint = execution_digest(source_fingerprint, args.names, planned_builds,"
                 " exclusions, options, selection)")
      and statements(runner, 'initial["tests"] = selection')
      and statements(function("test_runner.selection"),
                     'denials[f"{pkg}/{key}"] = dict(reason=loss["reason"], phase=loss["phase"], '
                     'policy=loss["policy"], initial=dict(loss["initial"]), current=dict(loss["current"]))')
      and statements(function("test_verdicts.verify_plan"), "verify_identity(run, report)")
      and statements(function("test_verdicts.verify_identity"), "digest = saved_digest(run, report)")
      and contains(function("test_verdicts.history_level"), "saved_digest(run, report)")
      and statements(function("test_verdicts.saved_digest"),
                     'return execution_digest(run["source_fingerprint"], run["requested_names"], '
                     'run["planned_builds"], run["policy_exclusions"], run["options"], '
                     'run.get("tests"), version=version)'),
      "PR #28 R01: use one stable selection for hashing, persistence and review")
print("R15 functional phase, acceptance phase and first-use tool order")

for name in ("guard_write", "structure", "check_root", "generation", "marker"):
    check(not any(calls(function("store." + name), f) for f in
                  ("os.listdir", "store_snapshot", "cache_snapshot", "initialize_store")),
          f"initialization work in per-write check: {name}")
check(contains(function("store.store_snapshot"), "os.listdir(fd)")
      and contains(branch(function("store.check_root"), "root not in self._roots"),
                   "self._scope.enter_context(opened_directory(root, expected=named))")
      and contains(function("store.locked"), "scope.callback(os.close, fd)")
      and contains(function("store.locked"), "contextlib.ExitStack()")
      and contains(function("store.generation"), 'marker(root, "store", fd=fd)')
      and contains(function("store.generation"), "stream.read(64) == FORMAT")
      and contains(function("store.marker"), "stream.read(64)"), "scoped descriptors and fresh marker reads")
scratch = function("store.scratch_contents")
requires("store.scratch_contents", "names == planned.keys()")
for change in ("os.fchmod(fd, MOVABLE_ROOT)", "os.rmdir(name, dir_fd=fd)", "os.unlink(name, dir_fd=fd)"):
    check(statements(scratch, "store.guard_write()", change), f"unguarded scratch mutation: {change}")
check(contains(scratch, "os.listdir(fd)") and contains(function("store.guard_write"), "self.structure()"),
      "retain payload enumeration and per-write checks")
print("R16 scoped roots without repeated initialization scans")

# Compare the definition against the reviewed argv, then trace the same value to both consumers.
validation = function("engine.validate_arguments")
commands = function("adapters.commands")
check(statements(modules["engine"], '''PROFILE_OPTIONS = MappingProxyType({"ncurses": (
    ("--with-pkg-config-libdir", Path("lib/pkgconfig")),
    ("--with-default-terminfo-dir", "/usr/share/terminfo"),
    ("--with-terminfo-dirs", "/usr/share/terminfo:/lib/terminfo:/etc/terminfo"))})'''),
      "ncurses option ownership, values or order changed")
check(statements(validation, "generated = PROFILE_OPTIONS.get(recipe.profile, ())",
                 "reserved = {key for key, _ in generated}") and statements(validation, "return generated")
      and contains(branch(validation, "reserved and isinstance(arg, str)"), "autotools_key(arg) not in reserved"),
      "profile options must reserve both spellings")
check(statements(function("engine.plan"), "validate_arguments(recipe)")
      and statements(commands, "generated = validate_arguments(recipe)")
      and calls(commands, "validate_arguments")[0].lineno < min(n.lineno for n in ast.walk(commands)
                                                               if isinstance(n, (ast.Yield, ast.YieldFrom))),
      "validate before planning and command emission")
autotools = ast.Module(body=branch(commands, 'recipe.system == "autotools"').body, type_ignores=[])
check(statements(autotools, 'args += tuple(f"{key}={paths.prefix / value if isinstance(value, Path) else value}" '
                 'for key, value in generated)')
      and len(calls(autotools, "Command")) == 1
      and ast.unparse(calls(autotools, "Command")[0].args[2].elts[-1]) == "*args",
      "materialize the ordered profile argv once using the logical prefix")
check(statements(branch(commands, 'recipe.profile == "openssl"'),
                 'host = context.identity.record()["host"]',
                 'cert = host["openssldir"] if host["os"] == "Linux" else "/etc/ssl"')
      and contains(configure[0], 'OPENSSL_TARGETS[host["os"], host["arch"]]')
      and statements(branch(function("kervlo.plan_build"), 'plan.host_rule == "linux-certificate-directory"'),
                     'build_host = {**build_host, "openssldir": openssl_directory()}')
      and contains(branch(function("engine.plan"), 'platform["os"] == "Linux"'),
                   '{"openssl": "linux-certificate-directory", "llvm-bootstrap": "linux-gcc"}.get(recipe.profile, "")')
      and statements(branch(function("planner.describe"), 'node.host_rule == "linux-certificate-directory"'),
                     'options["openssldir_rule"] = {"if_directory": "/etc/pki/tls", "otherwise": "/etc/ssl"}'),
      "OpenSSL must use the identified host and the same rule as offline planning")
certificate = function("host_tools.openssl_directory")
check(statements(certificate, 'preferred = Path("/etc/pki/tls")')
      and statements(certificate, 'info = preferred.stat()')
      and statements(branch(certificate, "stat.S_ISDIR(info.st_mode)"),
                     "host_directory(preferred)", "return str(preferred)")
      and statements(certificate, 'fallback = Path("/etc/ssl")', "host_directory(fallback)", "return str(fallback)"),
      "OpenSSL preferred and fallback directories")
print("R17 shared profile option ownership and rendering")

# Follow the preflight anchor through primary and extra sources, including exceptional exits.
prepare = function("store.prepare_cache")
check(contains(prepare, 'root / "downloads"') and contains(prepare, "self.download_boundary(path)")
      and statements(prepare, "fd = self._scope.enter_context(opened_directory(path, parent_fd=self._roots[root], "
                     "expected=initial))", "self._downloads = (fd, initial)")
      and statements(function("store.locked"), "self._downloads = None"),
      "pin one scoped downloads directory")
requires("store.structure", "same_entry(pinned, named)", "same_entry(named, os.fstat(downloads_fd))")
check(contains(branch(structure, "self._downloads is not None"), 'directory(self.cache / "downloads", private=True)')
      and contains(function("kervlo.install"), '[archive(self.store, url, sha, f"{build[0]}.source[{index}]") '
                   'for index, (url, sha) in enumerate(identity["source"])]'),
      "recheck the named directory and acquire every source through the store")
archive = function("source.archive")
check(isinstance(archive.body[0], ast.With)
      and contains(archive.body[0].items[0], "store.download(checksum)")
      and contains(branch(archive, "stream is not None"),
                   'transfer(url, stream, f"download {field}", "--max-time", "3600")')
      and len(calls(archive, "transfer")) == 1 and not calls(archive, "subprocess.run")
      and not calls(archive, "os.rename") and not calls(archive, "os.unlink"), "unguarded acquisition path")


def only(nodes, reason):
    found = list(nodes)
    check(len(found) == 1, reason)
    return found[0]


def assigned(node, reason):
    check(isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name), reason)
    return node.targets[0].id


def matches_block(nodes, *lines):
    expected = ast.parse("\n".join(lines), feature_version=(3, 11)).body
    return len(nodes) == len(expected) and all(ast.dump(a) == ast.dump(b) for a, b in zip(nodes, expected))


def executable_body(node):
    return node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body


def check_verification(node):
    label = "Store.verify_download: "
    check(not node.decorator_list and len(node.args.args) == 5 and not node.args.posonlyargs,
          label + "expected receiver, path, stream, file state and checksum")
    receiver, path, stream, expected, pin = [arg.arg for arg in node.args.args]
    body = executable_body(node)
    check(not any(isinstance(n, ast.Return) for stmt in body[:-1] for n in ast.walk(stmt)),
          label + "return before successful verification")
    check(len(body) == 6, label + "expected six executable statements")
    before, rewind, hashed, stable, mismatch, success = body
    initial, actual, verified = [assigned(n, label + "expected simple file and digest bindings")
                                 for n in (before, hashed, stable)]
    check(len({receiver, path, stream, expected, pin, initial, actual, verified}) == 8,
          label + "overlapping input and result bindings")
    check(ast.dump(before.value) == expression(f"{receiver}.check_download({path}, {stream}, {expected})")
          and matches_block([rewind], f"{stream}.seek(0)")
          and ast.dump(hashed.value) == expression(f"stream_digest({stream})")
          and ast.dump(stable.value) == expression(
              f"{receiver}.check_download({path}, {stream}, {initial}, stable=True)"),
          label + "expected stable file checks around the open-stream digest")
    check(isinstance(mismatch, ast.If) and ast.dump(mismatch.test) == expression(f"{actual} != {pin}"),
          label + "expected digest inequality against the supplied checksum")
    check(len(mismatch.body) == 2 and not mismatch.orelse, label + "expected two mismatch exits")
    cached, fresh = mismatch.body
    check(isinstance(cached, ast.If) and ast.dump(cached.test) == expression(f"{path}.name == {pin}")
          and not cached.orelse and len(cached.body) == 1, label + "expected cache mismatch branch")
    for rejection in (cached.body[0], fresh):
        check(isinstance(rejection, ast.Raise) and isinstance(rejection.exc, ast.Call)
              and ast.dump(rejection.exc.func) == expression("ValueError"),
              label + "both mismatch paths must raise ValueError")
    check(matches_block([success], f"return {verified}"), label + "expected verified file state as sole return")


def check_stream(node):
    label = "download_stream: "
    check([arg.arg for arg in node.args.args] == ["handle", "path", "mode"]
          and len(node.decorator_list) == 1 and ast.dump(node.decorator_list[0]) == expression("contextlib.contextmanager"),
          label + "expected a plain context manager for handle, path and mode")
    body = executable_body(node)
    check(len(body) == 2 and isinstance(body[1], ast.Try), label + "expected guarded stream lifetime")
    setup, scope = body
    original = assigned(setup, label + "expected primary error binding")
    check(ast.dump(setup.value) == expression("None") and len(scope.body) == 1
          and isinstance(scope.body[0], ast.With) and len(scope.body[0].items) == 1,
          label + "expected a single open stream")
    opened = scope.body[0]
    item = opened.items[0]
    check(ast.dump(item.context_expr) == expression("os.fdopen(handle, mode, buffering=0, closefd=False)")
          and isinstance(item.optional_vars, ast.Name)
          and matches_block(opened.body, f"yield {item.optional_vars.id}"), label + "yield the opened handle directly")
    handler = only(scope.handlers, label + "expected one primary error handler")
    check(isinstance(handler.type, ast.Name) and handler.type.id == "BaseException" and handler.name
          and matches_block(handler.body, f"{original} = {handler.name}", "raise")
          and not scope.orelse and not any(isinstance(n, ast.Return) for n in ast.walk(scope)),
          label + "propagate the primary verification exception")
    close = only(scope.finalbody, label + "expected descriptor cleanup")
    check(isinstance(close, ast.Try) and matches_block(close.body, "os.close(handle)")
          and not close.finalbody and not close.orelse and len(close.handlers) == 1
          and statements(close.handlers[0], f"if {original} is None:\n    raise"),
          label + "close the descriptor without suppressing verification")


def check_hit(node):
    label = "Store.download: "
    hit = only((stmt for stmt in node.body if isinstance(stmt, ast.If)
                and ast.dump(stmt.test) == expression("lookup(target, fd) is not None")),
               label + "expected one direct cache hit branch")
    check(len(hit.body) == 4 and not hit.orelse, label + "expected cache open, verification, yield and return")
    opening, reading, result, end = hit.body
    check(isinstance(opening, ast.With) and len(opening.items) == 1
          and ast.dump(opening.items[0].context_expr) == expression("self.download_boundary(target)")
          and opening.items[0].optional_vars is None and len(opening.body) == 2,
          label + "expected a guarded cache open")
    expected, handle = [assigned(n, label + "expected cache state and handle bindings") for n in opening.body]
    check(matches_block(opening.body, f"{expected} = checked(target, stat.S_ISREG, private=True, fd=fd)",
                        f"{handle} = os.open(target.name, os.O_RDONLY | flags, dir_fd=fd)"),
          label + "open only the checked cache target for reading")
    check(isinstance(reading, ast.With) and len(reading.items) == 1,
          label + "cache verification requires exactly one context")
    item = reading.items[0]
    check(ast.dump(item.context_expr) == expression(f'download_stream({handle}, target, "rb")')
          and isinstance(item.optional_vars, ast.Name), label + "bind the exact read-only download_stream")
    stream = item.optional_vars.id
    check(len({expected, handle, stream, "target", "checksum", "self", "fd", "flags"}) == 8
          and matches_block(reading.body, f"self.verify_download(target, {stream}, {expected}, checksum)"),
          label + "verify the bound cache stream with the original pin")
    check(matches_block([result, end], "yield target, None", "return"),
          label + "yield the verified cache target once and stop")


download = function("store.download")
verify = function("store.verify_download")
scoped_stream = function("store.download_stream")
check_verification(verify)
check_stream(scoped_stream)
check_hit(download)
check(statements(download, "self.guard_write()",
                 "handle = os.open(temporary.name, os.O_RDWR | os.O_CREAT | os.O_EXCL | flags, 0o600, dir_fd=fd)")
      and contains(download, "os.O_NOFOLLOW | os.O_NONBLOCK")
      and contains(function("store.download_stream"), "os.close(handle)"), "exclusive scoped temporary file")
requires("store.check_download", "same_entry(expected, current)", "same_entry(current, named)",
         "current.st_size == expected.st_size", "current.st_mtime_ns == expected.st_mtime_ns",
         "current.st_ctime_ns == expected.st_ctime_ns")
check(contains(function("store.check_download"), "self.download_boundary(path)")
      and contains(function("store.check_download"), "entry_policy(path, os.fstat(stream.fileno()), "
                   "stat.S_ISREG, private=True)") and contains(function("store.download_boundary"), "self.guard_write()")
      and statements(function("store.download_boundary"), "self.reject()", "raise"),
      "descriptor and current entry must share the write boundary")


def check_publication(node):
    label = "Store.download: "
    publication = only((n for n in node.body if isinstance(n, ast.With) and calls(n, "os.link")),
                       label + "expected one direct publication scope")
    check(len(publication.items) == 2 and len(publication.body) == 3 and publication is node.body[-1],
          label + "expected stream, cancellation stack and separate finalization")
    stream_item, stack_item = publication.items
    check(ast.dump(stream_item.context_expr) == expression('download_stream(handle, temporary, "r+b")')
          and ast.dump(stack_item.context_expr) == expression("contextlib.ExitStack()")
          and isinstance(stream_item.optional_vars, ast.Name) and isinstance(stack_item.optional_vars, ast.Name),
          label + "expected transfer stream and publication stack bindings")
    stream, stack = stream_item.optional_vars.id, stack_item.optional_vars.id
    anchor, transfer, finish = publication.body
    check(isinstance(anchor, ast.With) and len(anchor.items) == 1
          and ast.dump(anchor.items[0].context_expr) == expression("self.download_boundary(temporary)")
          and matches_block(anchor.body, "initial = os.fstat(handle)"), label + "anchor the exclusive temporary file")
    check(isinstance(transfer, ast.Try) and not transfer.finalbody and not transfer.orelse
          and len(transfer.body) == 6 and len(transfer.handlers) == 2,
          label + "expected verification and link before separate finalization")
    receipt = assigned(transfer.body[2], label + "bind the verified file state")
    check(len({stream, stack, receipt, "initial", "temporary", "checksum", "target", "fd", "self"}) == 9
          and matches_block(transfer.body, f"self.check_download(temporary, {stream}, initial)",
                            f"yield target, {stream}",
                            f"{receipt} = self.verify_download(temporary, {stream}, initial, checksum)",
                            f"{stack}.enter_context(defer_download_interrupts())",
                            f"self.check_download(temporary, {stream}, {receipt}, stable=True)",
                            "os.link(temporary.name, target.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)")
          and len(calls(node, "os.link")) == 1 and len(calls(node, "self.verify_download")) == 2
          and len(calls(node, f"{stack}.enter_context")) == 1,
          label + "require the transferred stream and checksum before the sole link")
    rejected, failed = transfer.handlers
    check(isinstance(rejected.type, ast.Name) and rejected.type.id == "StoreBoundary"
          and not calls(rejected, "os.unlink") and matches_block(rejected.body[-1:], "raise")
          and isinstance(failed.type, ast.Name) and failed.type.id == "BaseException"
          and statements(failed, f"self.check_download(temporary, {stream}, initial)", "os.unlink(temporary.name, dir_fd=fd)")
          and statements(failed, "raise original from violation") and matches_block(failed.body[-1:], "raise")
          and len(calls(node, "os.unlink")) == 1, label + "preserve rejection, cleanup identity and primary exception")
    check(isinstance(finish, ast.Try) and not finish.finalbody and not finish.orelse
          and matches_block(finish.body, f"self.finish_download(temporary, target, {stream}, {receipt})")
          and len(calls(node, "self.finish_download")) == 1 and finish.handlers
          and all(matches_block(h.body[-1:], "raise") for h in finish.handlers),
          label + "finish once within deferred cancellation outside failure cleanup")


check_publication(download)
requires("store.finish_download", "same_entry(verified, current)", "current.st_nlink == 2",
         "named.st_nlink == 2", "same_entry(current, named)")
sequence("store.finish_download", "self.download_boundary", "os.fstat", "lookup", "os.unlink", "self.check_download")
check(contains(function("store.finish_download"), "(target, temporary)")
      and len(calls(download, "os.unlink")) == 1 and contains(build, "digest(path) == expected"),
      "limit finalization to the checked pair and retain pre-build hashing")
print("R18 anchored downloads, no-clobber publication and failure cleanup")

argument = function("engine.validate_argument")
variables = branch(argument, 'system in ("cmake", "meson")')
requires("engine.validate_argument", "re.fullmatch(switches[system], value)")
check(calls(argument, "re.fullmatch")[0].lineno < variables.lineno
      and statements(variables, 'return value.partition("=")[0]')
      and statements(validation, "flag = validate_argument(recipe.system, arg)")
      and contains(validation, "flag not in seen") and contains(validation, "seen.add(flag)"),
      "validate the grammar then compare case-preserving option keys")
check(statements(commands, 'args = tuple(f"{v[0]}={resolve(context, v[1])}" if isinstance(v, tuple) else v '
                 'for v in recipe.arguments)'), "retain declared argv order and values")
for system in ("cmake", "meson"):
    configure = calls(branch(commands, f'recipe.system == "{system}"'), "Command")[0]
    check(contains(configure.args[0], '"configure"') and ast.unparse(configure.args[2].elts[-1]) == "*args",
          f"{system} must emit the original argument elements")
print("R19 CMake and Meson variable keys and original argv")


# Inspect the lifetime of the deferred signal handlers, not just the order of calls.
defer = function("store.defer_download_interrupts")
request = function("store.request")
restore = only((n for n in defer.body if isinstance(n, ast.With)),
               "defer_download_interrupts: expected one restoration scope")
signals = only((n for n in restore.body if isinstance(n, ast.For)),
               "defer_download_interrupts: expected one signal loop")
check(len(restore.items) == 1 and ast.dump(restore.items[0].context_expr) == expression("contextlib.ExitStack()")
      and isinstance(restore.items[0].optional_vars, ast.Name) and restore.items[0].optional_vars.id == "restore"
      and ast.dump(signals.iter) == expression("(signal.SIGINT, signal.SIGTERM)")
      and matches_block(signals.body, "restore.callback(signal.signal, signum, signal.getsignal(signum))",
                        "signal.signal(signum, request)")
      and matches_block(request.body, "nonlocal pending", "pending = True")
      and matches_block(restore.body[-1:], "yield")
      and defer.body[-1] is branch(defer, "pending")
      and statements(defer.body[-1], "raise KeyboardInterrupt"),
      "defer_download_interrupts: restore before successful cancellation delivery")
print("R20 deferred publication cancellation and restoration")

paths = next(n for n in modules["dev_engine"].body if isinstance(n, ast.ClassDef) and n.name == "TestStorePaths")
observe_paths = next(n for n in paths.body if isinstance(n, ast.FunctionDef) and n.name == "validate")
grace = branch(observe_paths, "active and root not in self.markers")
check(statements(paths, "self.markers = {}")
      and statements(grace, 'flag = lookup(root / (GENERATION if role == "store" else MARKER))')
      and isinstance(branch(grace, "flag is None or flag.st_size == 0").body[0], ast.Continue)
      and statements(observe_paths, 'snapshot = store_snapshot(parent) if role == "store" else cache_snapshot(root)')
      and statements(observe_paths, "stamp = snapshot[2]")
      and any(contains(c.args[0], "stamp is not None and self.markers.setdefault(root, stamp) == stamp")
              for c in calls(observe_paths, "require"))
      and contains(observe_paths, "snapshot[:2] == (self.directories[parent], self.directories[root])")
      and not any(isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store) and contains(n, "self.markers")
                  for n in ast.walk(paths)), "pin both marker snapshots at first observation")
child = function("dev_engine.install_child")
spawn_scope = next(n for n in child.body if isinstance(n, ast.With))
spawn_index = next(i for i, n in enumerate(spawn_scope.body) if calls(n, "subprocess.Popen"))
attempt = function("dev_engine.attempt")
runner = function("dev_engine.run_engine")
check(statements(spawn_scope, "stop.command.install_entered = True", "validate()", "stop.check()")
      and contains(spawn_scope.body[spawn_index - 2], "validate()")
      and contains(spawn_scope.body[spawn_index - 1], "stop.check()")
      and contains(branch(child, "now >= next_validation"), "validate(active=normal_exit is None)")
      and contains(attempt, "storage.validate(active=active)")
      and ast.unparse(calls(attempt, "install_child")[0].args[5]) == "check_paths"
      and contains(branch(attempt, 'result["child_started"]'), "(check_paths, compare)")
      and len(calls(runner, "TestStorePaths")) == 1
      and ast.unparse(calls(runner, "attempt")[0].args[7]) == "storage"
      and isinstance(branch(runner, "runner_error or stop.signal is not None").body[0], ast.Break),
      "reuse a single run baseline through pre-spawn, polling and completion")
print("R21 isolated marker continuity and child gate")

doctor = function("kervlo.doctor")
cached_plan = function("planner.effective")
check(statements(cached_plan, "key = name, target, extra_target")
      and contains(branch(cached_plan, "key in self.errors"), "self.errors[key]")
      and statements(branch(cached_plan, "key not in self.plans"),
                     "self.plans[key] = effective_plan(name, data, target, digest, patches, extra_target, self.registry)")
      and statements(cached_plan, "self.errors[key] = str(error)", "raise")
      and statements(cached_plan, "return self.plans[key]")
      and len(calls(modules["planner"], "effective_plan")) == 1
      and contains(function("planner.resolve"), "catalog.effective(name, target, extra_target)")
      and statements(doctor, "index = Catalog(ROOT)")
      and statements(doctor, "graph = catalog(host, [root], index=index)", "root_graphs[root] = graph",
                     "package_plans.update((name, graph.plans[name]) for name in graph)")
      and contains(doctor, 'fail("invalid dependency plan", [root])')
      and contains(doctor, "selected.update(graph)")
      and statements(doctor, "package_plans = {name: recipes.plans[name] for name in selected}")
      and contains(doctor, "groups.setdefault(plan.policy, []).append(name)")
      and contains(doctor, '[name for name, plan in package_plans.items() if plan.host_rule == "linux-gcc"]')
      and statements(doctor, "plan = package_plans[item_name]",
                     "_, rust = requirements(item_name, item, host, plan=plan)",
                     "adapter = plan.recipe.profile or plan.recipe.system")
      and contains(doctor, 'fail(f"build prerequisite of {item_name}", needing(item_name))')
      and contains(doctor, "[root for root, graph in root_graphs.items() if item_name in graph]"),
      "doctor must reuse the selected plans and attribute failures to affected roots")
print("R22 doctor plan reuse and registered profile distinction")

https = function("source.https")
parse = next(n for n in https.body if isinstance(n, ast.Try))
errors = [n for n in ast.walk(https) if isinstance(n, ast.Raise)]
reasons = [n.value for n in ast.walk(https) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "reason"]
check(statements(parse, "parts = urlsplit(url)", "host = parts.hostname", "port = parts.port")
      and len(parse.handlers) == 1 and ast.unparse(parse.handlers[0].type) == "ValueError"
      and parse.handlers[0].name is None and not any(isinstance(n, ast.Raise) for n in ast.walk(parse))
      and all(isinstance(v, ast.Constant) and isinstance(v.value, str) for v in reasons) and len(reasons) >= 3
      and len(errors) == 2 and isinstance(https.body[-1], ast.Raise)
      and all(e.cause is None and isinstance(e.exc, ast.Call) and ast.unparse(e.exc.func) == "ValueError"
              and isinstance(e.exc.args[0], ast.JoinedStr) and len(e.exc.args) == 1
              and all(ast.unparse(v.value) in ("field", "reason") for v in ast.walk(e.exc)
                      if isinstance(v, ast.FormattedValue)) for e in errors)
      and contains(parse, "parts.username is not None") and contains(parse, "port not in (443, None)")
      and contains(parse, 'parts.scheme != "https"') and statements(parse, "return url"),
      "URL rejection must use safe labels and fixed reasons outside parser errors")
recipe_reader = function("recipe.decode")
check(contains(recipe_reader, '("url", "provenance")')
      and contains(recipe_reader, 'https(source[key], f"source.{key}")')
      and contains(recipe_reader, 'https(data["update"]["url"], "update.url")')
      and contains(recipe_reader, 'https(extra["url"], f"source.extra[{index}].url")')
      and statements(function("store.validate_identity"), 'field = f"{name}.source[{index}]"')
      and contains(function("store.validate_identity"), "https(source[0], field)")
      and contains(function("source.curl"), "https(url)"), "use field labels for recipe and record URL errors")
print("R23 URL parser errors and field-only validation diagnostics")

pair = function("store.finish_download")
pair_check = only((n for n in ast.walk(pair) if isinstance(n, ast.For)),
                  "Store.finish_download: expected one pair check")
check(ast.dump(pair_check.iter) == expression("(target, temporary)") and contains(pair_check, "lookup(path, fd)")
      and contains(pair_check, "named.st_nlink == 2") and contains(pair_check, "same_entry(current, named)")
      and statements(pair, "os.unlink(temporary.name, dir_fd=fd)")
      and contains(pair.body[-1], "self.check_download(target, stream, verified)")
      and contains(branch(function("store.entry_policy"), "kind is stat.S_ISREG"), "info.st_nlink == 1"),
      "the exact verified pair must return to a single final link")
# Match the declared suffix width and alphabet to the cleanup pattern without evaluating a generator.
part_call = only(calls(download, "target.with_name"), "Store.download: expected one temporary name")
part = only(part_call.args, "Store.download: expected one name argument")
cleanup = branch(function("removal.cleanup_plan"), "not managed")
managed = only((n for n in ast.walk(function("removal.cleanup_plan")) if isinstance(n, ast.Assign)
                and len(n.targets) == 1 and ast.unparse(n.targets[0]) == "managed" and calls(n, "matches")),
               "removal.cleanup_plan: expected download recognition rule")
check(isinstance(part, ast.BinOp) and isinstance(part.op, ast.Add)
      and isinstance(part.left, ast.Constant) and part.left.value == ".part-"
      and isinstance(part.right, ast.Subscript) and isinstance(part.right.slice, ast.Slice)
      and part.right.slice.lower is None and part.right.slice.step is None
      and isinstance(part.right.value, ast.Attribute) and part.right.value.attr == "hex"
      and isinstance(part.right.slice.upper, ast.Constant) and part.right.slice.upper.value == 8
      and ast.dump(managed.value) == expression(r'matches(ID, item.name) or re.fullmatch(r"\.part-[a-z0-9_]{8}", item.name)')
      and statements(cleanup, "preserved.append(item)", "continue"),
      "Store.download: temporary names must match cleanup policy")
print("R24 open-stream checksum rejection, publication gates and cleanup names")


execute = function("kervlo.execute")
pending_loop = next(n for n in execute.body if isinstance(n, ast.For))
install_try = next(n for n in pending_loop.body if isinstance(n, ast.Try))
check(statements(function("kervlo.common"), "self.current = None", "self.outcome = None", "self.step(phase, None)")
      and statements(pending_loop, 'self.progress.common("input_revalidation")', "self.check_inputs()",
                     "self.progress.current = build", 'self.progress.step("build_start", build)')
      and calls(execute, "self.check_inputs")[0].lineno < calls(execute, "print")[0].lineno < install_try.lineno
      and not calls(install_try, "self.check_inputs") and calls(install_try, "self.install")
      and calls(install_try.handlers[0], "self.installation_state")
      and statements(function("kervlo.update_packages"), "builder.execute(pending, prepared)",
                     'progress.common("input_revalidation")', "builder.check_inputs()",
                     'progress.common("store_revalidation")', "store.structure()", 'progress.stage = "activation"'),
      "R28 request checks must precede build attribution and activation")
reset_context = branch(function("build_diagnostics.step"), "build != self.build or build is None")
save = function("build_diagnostics.save")
check(statements(reset_context, "self.environment = None", "self.last_command = None", "self.identity = {}", "self.audit_info = None",
                 "self.search_roots = ()", "self.warnings = []")
      and contains(save, "None if isinstance(error, CommonError) else self.build")
      and contains(save, "self.phase") and not calls(inputs, "self.progress.common"),
      "R28 discard previous build evidence only at context changes")
print("R28 request-wide input and store revalidation phases")


public_paths = function("store.public_paths")
public_check = function("store.public_snapshot")
attempts = [n for n in ast.walk(public_paths) if isinstance(n, (ast.For, ast.While))]
check(len(attempts) == 1 and isinstance(attempts[0], ast.For) and ast.dump(attempts[0].iter) == expression("range(3)")
      and len(calls(attempts[0], "store_snapshot")) == 2 and not any(isinstance(n, ast.Try)
          for n in ast.walk(public_paths))
      and statements(attempts[0], "stable = public_snapshot(home, snapshot)",
                     'final = store_snapshot(home / ".local")', "check_public_generation(snapshot, final[1], final[2])")
      and statements(branch(attempts[0], "stable and snapshot == final"), "return paths")
      and isinstance(public_paths.body[-1], ast.Raise), "R29 share one bounded retry loop for path changes")
same_root = branch(function("store.check_public_generation"),
                   "previous is not None and root_id is not None and previous[:2] == root_id[:2]")
check(contains(same_root, 'require(snapshot[2] == stamp, "store markers changed during shellenv")')
      and contains(public_check, "contextlib.ExitStack()")
      and contains(public_check, "check_public_generation(snapshot, observed_entry(os.fstat(root_fd)), "
                   "generation(root, root_fd))")
      and any(isinstance(n, ast.ExceptHandler) and contains(n.type, "StoreBoundary")
              and isinstance(n.body[0], ast.Raise) for n in ast.walk(public_check))
      and contains(branch(function("kervlo.main"), 'command == "shellenv"'),
                   'write_stdout(shellenv(mode_safe_home()).encode("ascii"))'),
      "R29 reject changed markers on the same inode before shell output")
print("R29 bounded shellenv retries and immediate marker rejection")

transport = function("source.transfer")
launch = next(n for n in transport.body if isinstance(n, ast.Try))
metadata = function("source.metadata")
check(contains(function("kervlo.check_updates"), 'metadata(package["upstream"], name)')
      and statements(metadata, 'transfer(url, output, f"metadata {name}.upstream", "--max-time", "40", '
                     '"--max-filesize", "1048576")', "output.seek(0)", "data = output.read(1048577)")
      and not calls(metadata, "subprocess.run") and contains(metadata, 'data.decode("utf-8")')
      and statements(transport, "command = curl(url, *limits)")
      and len(calls(transport, "subprocess.run")) == 1
      and statements(launch, "status = subprocess.run(command, stdout=output, stderr=subprocess.DEVNULL, "
                     "check=False).returncode")
      and statements(function("source.curl"), 'return ["curl", "-q", "--fail", "--silent", "--show-error", '
                     '"--location", "--proto", "=https", "--proto-redir", "=https", "--tlsv1.2", '
                     '"--max-redirs", "5", "--connect-timeout", "20", *args, "--", https(url)]'),
      "R26 transfer limits, original argv and isolated curl stderr")
check(len(launch.handlers) == 1 and ast.dump(launch.handlers[0].type) ==
      expression("(OSError, ValueError, subprocess.SubprocessError)")
      and len(launch.handlers[0].body) == 1 and isinstance(launch.handlers[0].body[0], ast.Pass)
      and launch.orelse[0] is branch(transport, "status")
      and statements(launch.orelse[0], 'raise subprocess.CalledProcessError(status, f"curl {operation}")')
      and statements(transport, 'raise OSError(f"could not run curl for {operation}")')
      and isinstance(transport.body[-1], ast.Raise)
      and contains(function("kervlo.report_failure"), "error.returncode")
      and contains(save, 'getattr(error, "returncode", 130 if interrupted else 1)'),
      "R26 safe failure identifiers, detached launch errors and actual curl status")
print("R26 shared transport and safe failure reporting")

identity_type = next(n for n in modules["engine"].body if isinstance(n, ast.ClassDef) and n.name == "BuildIdentity")
capture = function("engine.capture")
check(contains(identity_type.decorator_list[0], "dataclass(frozen=True)")
      and statements(capture, 'host = value["host"]',
                     'tools = tuple((name, host["tools"][name], checksum) for name, checksum in '
                     'host.get("tool_digests", {}).items())',
                     'return cls((value["name"], value["version"], identity_hash(value)), json.dumps(value).encode(), '
                     'value["recipe"], tuple(value["patches"].items()), tools)')
      and statements(function("engine.record"), "return json.loads(self.payload)")
      and statements(function("kervlo.plan_build"), "self.plan[name] = BuildIdentity.capture(identity)"),
      "R30 derive immutable pins and independent records from the same identity")
check(not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("record", "loads")
              for n in ast.walk(inputs))
      and [ast.unparse(n.iter) for n in ast.walk(inputs) if isinstance(n, ast.For)] ==
      ["self.plan.values()", "value.tool_digests"]
      and statements(inputs, "self.recipes.index.recheck()")
      and statements(inputs, "_, digest_pin, patches = self.recipes.index.load(value.build[0])")
      and any(contains(call.args[0], "digest_pin == value.recipe_digest and tuple(patches.items()) == value.patch_digests")
              for call in calls(inputs, "require"))
      and contains(function("planner.recheck"), "current.entries == self.entries")
      and contains(function("planner.recheck"), "current.read(relative) == raw")
      and contains(function("planner.load"), "sha256(raw).hexdigest()")
      and contains(function("planner.load"), "sha256(self.read(relative)).hexdigest()")
      and contains(function("planner.read_input"), "path.resolve(strict=True) == path")
      and contains(function("kervlo.plan_build"), 'package["digest"]')
      and statements(function("kervlo.plan_build"), 'patches = dict(package["patch_digests"])')
      and contains(build, "patch_path(ROOT, build[0], build[1], patch)")
      and contains(inputs, "self.engine == engine_digests(ROOT)")
      and any(isinstance(n, ast.For) and ast.dump(n.iter) == expression('identity["patches"].items()')
              and contains(n, "digest(path) == expected") for n in ast.walk(build))
      and len(calls(build, "self.check_inputs")) == 2
      and statements(branch(function("kervlo.update_packages"), "public(exports)"),
                     "changes[name] = planned.build", "declarations.append((name, exports))")
      and len(calls(function("kervlo.update_packages"), "planned.record")) == 1,
      "R30 check every live input against captured expectations and share each root export read")
print("R30 immutable planned pins and live input checks")

# Exercise the same inspectors against private AST copies. Only an exact check failure counts.
def expect_rejection(inspect, changed, reason):
    try:
        inspect(changed)
    except SystemExit as error:
        check(error.code == reason, f"unexpected checker rejection for {reason}: {error.code}")
    else:
        check(False, f"checker accepted invalid input: {reason}")


documented = deepcopy(verify)
documented.body = [ast.Expr(value=ast.Constant(value="Verify the supplied pin.")), *executable_body(documented)]
check_verification(documented)
changed = deepcopy(download)
cached = branch(changed, "lookup(target, fd) is not None")
cached.body[1].items.append(ast.withitem(context_expr=ast.parse("contextlib.suppress(ValueError)", mode="eval").body))
expect_rejection(check_hit, changed, "Store.download: cache verification requires exactly one context")
changed = deepcopy(download)
cached = branch(changed, "lookup(target, fd) is not None")
item = cached.body[1].items[0]
item.context_expr = ast.Call(func=ast.Name(id="wrapper", ctx=ast.Load()), args=[item.context_expr], keywords=[])
expect_rejection(check_hit, changed, "Store.download: bind the exact read-only download_stream")
changed = deepcopy(download)
cached = branch(changed, "lookup(target, fd) is not None")
cached.body[1].items[0].optional_vars.id += "_other"
expect_rejection(check_hit, changed, "Store.download: verify the bound cache stream with the original pin")
changed = deepcopy(scoped_stream)
executable_body(changed)[1].handlers[0].body[-1] = ast.Pass()
expect_rejection(check_stream, changed, "download_stream: propagate the primary verification exception")
changed = deepcopy(download)
publication = only((n for n in changed.body if isinstance(n, ast.With) and calls(n, "os.link")),
                   "Store.download: missing transfer contrast")
publication.body[1].body[2].value = ast.Constant(value=None)
expect_rejection(check_publication, changed, "Store.download: require the transferred stream and checksum before the sole link")
print("R25 single cache context, bound stream and exception propagation")

changed = deepcopy(verify)
changed.body.insert(0, ast.Return(value=None))
expect_rejection(check_verification, changed, "Store.verify_download: return before successful verification")
plain = deepcopy(verify)
plain.body = executable_body(plain)
for index, replacement, reason in (
        (4, ast.Pass(), "expected digest inequality against the supplied checksum"),
        (2, ast.Pass(), "expected simple file and digest bindings"),
        (1, ast.Pass(), "expected stable file checks around the open-stream digest")):
    for source in (plain, documented):
        changed = deepcopy(source)
        offset = int(ast.get_docstring(changed, clean=False) is not None)
        changed.body[offset + index] = replacement
        expect_rejection(check_verification, changed, "Store.verify_download: " + reason)
for cached_case in (True, False):
    changed = deepcopy(verify)
    exits = executable_body(changed)[4].body
    if cached_case:
        exits[0].body[0] = ast.Pass()
    else:
        exits[1] = ast.Pass()
    expect_rejection(check_verification, changed, "Store.verify_download: both mismatch paths must raise ValueError")
for extra in (ast.Pass(), ast.Expr(value=ast.Constant(value="not a docstring"))):
    changed = deepcopy(documented)
    changed.body.insert(1, extra)
    expect_rejection(check_verification, changed, "Store.verify_download: expected six executable statements")
print("R27 leading documentation accepted and malformed verification rejected with specific reasons")


# LIBPL can be a versioned config directory below LIBDIR (mise) or its
# sibling (multiarch). Follow the two distinct pins without executing Vim.
provider = function("host_tools.python_library")
check(statements(provider, 'libdir = Path(sysconfig.get_config_var("LIBDIR") or "")')
      and contains(provider, "libdir / name") and contains(provider, '("LDLIBRARY", "INSTSONAME")')
      and contains(provider, "host_file(candidate)"), "locate and verify the interpreter's shared library")
requires("kervlo.python_embedding", "library is not None", "config_dir.is_absolute()",
         '(config_dir / "Makefile").is_file()', "include.is_file()", "platform_include.is_file()",
         r're.fullmatch(re.escape(abi) + r"(?:\.[0-9]+)*", soname)')
sequence("kervlo.python_embedding", "python_library", "host_file", "inspector.elf_library", "digest")
check(statements(function("kervlo.python_embedding"), 'config_dir = Path(sysconfig.get_config_var("LIBPL") or "")'),
      "locate the Makefile independently of the shared object")
linux_embed = branch(function("kervlo.python_embedding"), 'host["os"] == "Linux"')
check(contains(linux_embed, 'sysconfig.get_config_var("INSTSONAME") or library.name')
      and contains(linux_embed, "inspector.elf_library(library, soname)")
      and contains(function("audit.elf_library"), "self.elf_arch(file, info)"),
      "Vim embedding requires a native shared library for the selected ABI")
check(contains(function("kervlo.environment"),
               'env.update(KERVLO_PYTHON_LIBRARY=embed["library"], KERVLO_PYTHON_CONFIG=embed["config"])'),
      "preserve both CPython pins")


def check_vim_link(node):
    linux = branch(node, 'context.plan.platform["os"] == "Linux"')
    check(statements(node, 'library = env["KERVLO_PYTHON_LIBRARY"]')
          and contains(node, '("vi_cv_dll_name_python3", library)')
          and matches_block(linux.body, 'configure_only += (("vi_cv_path_python3_plibs", library),)')
          and contains(node.body[-1], "configure_only")
          and contains(node, '"--enable-python3interp=dynamic"') and contains(node, '"--enable-fail-if-missing"')
          and contains(node, '''f"--with-python3-config-dir={env['KERVLO_PYTHON_CONFIG']}"''')
          and not any(isinstance(n, ast.Constant) and n.value in ("LDFLAGS", "LD_LIBRARY_PATH", "LIBRARY_PATH")
                      for n in ast.walk(node)), "Vim must link and load the same pinned library")
    check(matches_block(linux.orelse, 'if context.plan.platform["os"] == "Darwin":',
                        '    args += ("--with-mac-arch=current",)'),
          "retain the native Darwin framework probe")


vim = function("build_profiles.vim_options")
check_vim_link(vim)
commands = function("adapters.commands")
check(statements(commands, "args, make_env, configure_only = vim_options(context)")
      and [call.args[0].value for call in calls(commands, "Command")
           if contains(call, "configure_only")] == ["configure"]
      and contains(commands, "make_env + configure_only"), "scope the link input to configure")
for wrong_input in ('env["KERVLO_PYTHON_CONFIG"]', '"-lpython3.15"',
                    '"/opt/mise/installs/python/3.15.3/lib/libpython3.15.so"', '""'):
    changed = deepcopy(vim)
    binding = only((n for n in changed.body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "library"),
                   "single Vim library pin")
    binding.value = ast.parse(wrong_input, mode="eval").body
    expect_rejection(check_vim_link, changed, "Vim must link and load the same pinned library")
print("Vim: distinct config and shared library inputs, Linux configure scope and 4 invalid link inputs")

# The pinned Vim Makefile embeds this command in generated C for :version.
# Match the producer as bytes, including real recipe tabs and line endings.
display = function("build_profiles.vim_version_flags")
expected_line = (b"""\t-@echo 'char_u *all_cflags = (char_u *)"$(CC) -c -I$(srcdir) $(ALL_CFLAGS)";' """
                 b"| $(QUOTESED) >>  $@")
check(any(isinstance(n, ast.Constant) and n.value == expected_line for n in ast.walk(display)),
      "pinned Vim all_cflags recipe drift")
requires("build_profiles.vim_version_flags", "makefile.is_relative_to(paths.work)",
         "makefile.resolve(strict=True) == makefile", "len(rules) == len(matches) == 1",
         "start < index", 'lines[index] == line + b"\\n"', 'item.startswith(b"\\t")',
         'context.environment["CFLAGS"].split().count(os.fsdecode(mapping)) == 1')
check(contains(display, 'artifact(makefile, edit=True)')
      and contains(display, 'lines[index].replace(b"$(ALL_CFLAGS)", b"$(filter-out " + mapping + b",$(ALL_CFLAGS))")')
      and contains(display, 'b"-ffile-prefix-map=" + work + b"=."')
      and contains(function("kervlo.environment"), 'f"-ffile-prefix-map={workspace}=."'),
      "filter only the exact workspace word from the displayed flags")
hook = branch(function("adapters.before_command"), 'context.plan.recipe.profile == "vim" and command.operation == "configure"')
check(matches_block(hook.body, "vim_version_flags(context)"), "prepare the generator before any regeneration")
print("Vim: exact workspace word, pinned producer and configure-only hook")

def check_display_rewrite(tree):
    check(contains(tree, "len(rules) == len(matches) == 1")
          and contains(tree, "start < index")
          and contains(tree, 'lines[index].replace(b"$(ALL_CFLAGS)", b"$(filter-out " + mapping + b",$(ALL_CFLAGS))")')
          and contains(tree, 'b"-ffile-prefix-map=" + work + b"=."'), "unsafe Vim display rewrite")


for original, substitute in (
        ("len(rules) == len(matches) == 1", "True"),
        ("start < index", "True"),
        ('b"-ffile-prefix-map=" + work + b"=."', 'b"-ffile-prefix-map=%"'),
        ('b"$(filter-out " + mapping + b",$(ALL_CFLAGS))"', 'b""')):
    changed = deepcopy(display)
    old = only((n for n in ast.walk(changed) if ast.dump(n) == expression(original)), "single Vim rewrite operand")
    for parent in ast.walk(changed):
        for field, value in ast.iter_fields(parent):
            if value is old:
                setattr(parent, field, ast.parse(substitute, mode="eval").body)
            elif isinstance(value, list) and old in value:
                value[value.index(old)] = ast.parse(substitute, mode="eval").body
    expect_rejection(check_display_rewrite, changed, "unsafe Vim display rewrite")
print("Vim: reject four ambiguous, unscoped or destructive display mutations")

# Issue #25 R02. Only install/upgrade carries the earlier verification cache.
selection = function("kervlo.apply_selection")
refresh = branch(selection, "requested is not None")
check(statements(selection,
                 "scope = changes.values() if result == selected else result.values()",
                 "verify_builds(store, scope, host, verified, diagnostics=diagnostics, failure=failure)",
                 """if requested is not None:
    failure.common("runtime_revalidation")
    roots = requested if result == selected else result.values()
    for build, record in store.dependencies(roots).items():
        identity = record["identity"]
        failure.step("runtime_revalidation", build, identity)
        external = identity["external"]
        if "python-embed" in external:
            require(build in configurations, "missing planned CPython configuration")
        verify_external(external, host, expected_config=configurations.get(build))""")
      and refresh.end_lineno < calls(selection, "store.activate")[0].lineno
      and contains(function("kervlo.update_packages"),
                   "apply_selection(store, host, active, selected, changes, verified=builder.verified, "
                   "requested=root_builds, configurations=configurations, diagnostics=args.diagnostics, failure=progress)"),
      "#25 R02: recheck exact runtime pins after cached audits and before profile decisions")

# PR #26 R10. Pin the selected source before the first build, even for
# previously active packages retained in the resulting profile.
def configuration_contract(update, verify):
    check(statements(update, 'result = {**selected, **changes}',
                     'scope = root_builds if result == selected else result.values()',
                     'configurations = builder.plan_configurations(scope)',
                     'prepared = builder.preflight(pending, declarations)', 'builder.execute(pending, prepared)')
          and statements(verify, '''if kind == "python-embed":
    abi, source = embedding_abi(spec, inspect_source=expected_config is not None)
    require(abi == spec["abi"], "pinned CPython embedding SOABI mismatch")
    if expected_config is not None:
        require(source == expected_config, "CPython configuration source changed since planning")'''),
          "R10: missing request configuration comparison")


update, verify = function("kervlo.update_packages"), function("host_tools.verify_external")
configuration_contract(update, verify)
for tree, old in ((update, "builder.plan_configurations(scope)"), (verify, "source == expected_config")):
    changed = deepcopy(tree)
    node, = (n for n in ast.walk(changed) if ast.dump(n) == expression(old))
    for parent in ast.walk(changed):
        for field, value in ast.iter_fields(parent):
            if value is node:
                setattr(parent, field, ast.Constant(True))
            elif isinstance(value, list) and node in value:
                value[value.index(node)] = ast.Constant(True)
    expect_rejection(lambda copy: configuration_contract(copy, verify) if tree is update
                     else configuration_contract(update, copy), changed, "R10: missing request configuration comparison")

capture = function("kervlo.plan_configurations")
live = function("host_tools.live_configuration")
reader = function("host_tools.read_configuration")
check(contains(capture, "self.store.dependencies(roots, known=known)")
      and statements(capture, "abi, source = embedding_abi(spec, inspect_source=True)",
                     'require(abi == spec["abi"] and source is not None, "unverified planned CPython configuration")',
                     "configurations[build] = source")
      and statements(abi, 'abi = sysconfig.get_config_var("SOABI")',
                     "source = live_configuration(spec, marker, abi) if inspect_source else None", "return abi, source")
      and contains(live, "sys.modules.get(name)") and not calls(live, "stdlib.iterdir")
      and contains(live, "read_configuration(path, resolved, (info.st_dev, info.st_ino), version)")
      and contains(live, "_imp.extension_suffixes()")
      and contains(abi, "read_configuration(resolved, resolved, expected, version)")
      and contains(reader, "sha256(data).digest()") and contains(reader, "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK"),
      "R10: distinguish live, embedded and single physical foreign configuration sources")
requires("host_tools.live_configuration", "stdlib in resolved.parents", "disk_abi == abi", 'f".{abi}.so" in suffixes')
requires("host_tools.read_configuration", "host_file(path) == resolved", "os.path.samestat(info, current)",
         "info.st_ctime_ns == current.st_ctime_ns")
print("R10: request-scoped CPython configuration sources and final comparison")

# PR #30. Trace the compiled bytes into the engine snapshot and both digest checks.
loader = function("kervlo.get_code")
check(statements(loader, "data = self.get_data(self.path)",
                 'LOADED["lib/" + Path(self.path).name] = hashlib.sha256(data).hexdigest()',
                 "return self.source_to_code(data, self.path)")
      and statements(function("kervlo.find_spec"), "spec.loader = EngineLoader(fullname, spec.origin)")
      and calls(modules["kervlo"], "sys.meta_path.insert")[0].lineno <
      next(n.lineno for n in modules["kervlo"].body if isinstance(n, ast.ImportFrom) and n.module == "source"),
      "load developer modules from measured bytes before importing the reader")
requires("dev_engine.run_engine", 'inputs["engine"] == args.engine', 'args.engine.get(name) == stamp')
sequence("kervlo.main", "engine_digests", "doctor", "Policy.load", "prepare", "run_engine")
sequence("dev_engine.run_engine", "request.selection", "standard_plan", "new_run", "verify_plan", "attempt")
sequence("dev_records.review", "self.compare", "self.validate", "report_local")
sequence("dev_records.commit", "self.compare", "validate_result", "self.stop.check", "publish_once")
sequence("dev_engine.publication_authority", "authorize", "min", "policy.now")
sequence("dev_records.before_completion", "self.publication_authority", "signal.sigpending", "self.stop.check")
sequence("dev_candidate.extract", "archive.open", "blob", "target.flush", "os.fchmod", "os.link", "self.check_source")
requires("dev_records.check_text", "before.st_size == left <= 16 << 20", "after.st_ctime_ns == before.st_ctime_ns")
sequence("dev_runs.legacy_pair", "legacy_identity", "check_run_binding")
check(contains(modules["kervlo"], 'sys.argv[1:2] == ["dev"] or (sys.argv[1:2] == ["install"] and "KERVLO_DEV_SOCKET" in os.environ)')
      and contains(function("kervlo.install_packages"), "child_channel(ROOT, child_target, progress, LOADED)"),
      "developer parent and installation child must use the same source loader")
requires("test_install.check_loaded_engine", "loaded and all(engine.get(name) == stamp for name, stamp in loaded.items())")
sequence("dev_engine.run_engine", "check_planning", "verify_plan", "command_state.raw_writer")
check(contains(modules["kervlo"], 'EngineLoader(__name__, __file__).exec_module(sys.modules[__name__])')
      and contains(function("kervlo.main"), '"lib/kervlo.py" in LOADED')
      and contains(function("test_install.check_loaded_engine"), '"lib/kervlo.py" in loaded'),
      "both developer dispatchers must bind their own compiled source")
print("PR #30 measured imports, preflight and final authority continuity")
