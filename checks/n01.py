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


def statements(node, *expected):
    """Match adjacent statements in the same block, including their exact argument expressions."""
    pattern = [ast.dump(ast.parse(item, feature_version=(3, 9)).body[0]) for item in expected]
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

requires("host_tools.embedding_abi", "stdlib in resolved.parents", "len(candidates) == 1",
         "expected == (info.st_dev, info.st_ino)", "len(data) <= 1024 * 1024")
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
      and contains(digest, "tests.selection()"), "ordered case permissions must reach the extended digest")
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
autotools = branch(commands, 'recipe.system == "autotools"')
check(statements(autotools, 'args += tuple(f"{key}={paths.prefix / value if isinstance(value, Path) else value}" '
                 'for key, value in generated)')
      and len(calls(autotools, "Command")) == 1
      and ast.unparse(calls(autotools, "Command")[0].args[2].elts[-1]) == "*args",
      "materialize the ordered profile argv once using the logical prefix")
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
      and contains(function("kervlo.install"), '[archive(self.store, url, sha) for url, sha in identity["source"]]'),
      "recheck the named directory and acquire every source through the store")
archive = function("source.archive")
check(isinstance(archive.body[0], ast.With)
      and contains(archive.body[0].items[0], "store.download(checksum)")
      and contains(branch(archive, "stream is not None"),
                   'subprocess.run(curl(url, "--max-time", "3600"), stdout=stream, check=True)')
      and not calls(archive, "os.rename") and not calls(archive, "os.unlink"), "unguarded acquisition path")
download = function("store.download")
hit = branch(download, "lookup(target, fd) is not None")
check(contains(hit, 'checked(target, stat.S_ISREG, private=True, fd=fd)')
      and contains(hit, "self.verify_download(target, stream, expected, checksum)")
      and not calls(hit, "os.unlink") and isinstance(hit.body[-1], ast.Return), "verify and preserve cache hits")
check(statements(download, "self.guard_write()",
                 "handle = os.open(temporary.name, os.O_RDWR | os.O_CREAT | os.O_EXCL | flags, 0o600, dir_fd=fd)")
      and contains(download, 'target.with_name(".part-" + uuid.uuid4().hex[:8])')
      and contains(download, "os.O_NOFOLLOW | os.O_NONBLOCK")
      and contains(function("store.download_stream"), "os.close(handle)"), "exclusive scoped temporary file")
sequence("store.verify_download", "self.check_download", "stream.seek", "stream_digest", "self.check_download")
requires("store.check_download", "same_entry(expected, current)", "same_entry(current, named)",
         "current.st_size == expected.st_size", "current.st_mtime_ns == expected.st_mtime_ns",
         "current.st_ctime_ns == expected.st_ctime_ns")
check(contains(function("store.check_download"), "self.download_boundary(path)")
      and contains(function("store.check_download"), "entry_policy(path, os.fstat(stream.fileno()), "
                   "stat.S_ISREG, private=True)") and contains(function("store.download_boundary"), "self.guard_write()")
      and statements(function("store.download_boundary"), "self.reject()", "raise"),
      "descriptor and current entry must share the write boundary")
transfer = next(n for n in ast.walk(download) if isinstance(n, ast.Try) and calls(n, "os.link"))
check(statements(transfer, "verified = self.verify_download(temporary, stream, initial, checksum)",
                 "self.check_download(temporary, stream, verified, stable=True)",
                 "os.link(temporary.name, target.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)")
      and not transfer.finalbody and not calls(transfer, "self.finish_download")
      and calls(download, "self.finish_download")[0].lineno > transfer.end_lineno,
      "publish without replacement and never repeat failure cleanup on success")
check([ast.unparse(h.type) for h in transfer.handlers] == ["StoreBoundary", "BaseException"]
      and not calls(transfer.handlers[0], "os.unlink") and isinstance(transfer.handlers[0].body[-1], ast.Raise)
      and statements(transfer.handlers[1], "self.check_download(temporary, stream, initial)",
                     "os.unlink(temporary.name, dir_fd=fd)")
      and statements(transfer.handlers[1], "raise original from violation"),
      "preserve rejection, cleanup identity and primary exception")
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
