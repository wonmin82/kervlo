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
