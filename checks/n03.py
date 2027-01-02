"""Generate the editor schema from literal declarations and check N03 source contracts.

No imports, evaluation or execution of the product. With --schema, emit JSON
to stdout for redirection. Without arguments compare the committed artifact.
"""

import ast
from copy import deepcopy
import json
from pathlib import Path
import re
import shlex
import sys
import tomllib


def check(condition, reason):
    if not condition:
        raise SystemExit(reason)


def tree(name):
    return ast.parse(Path(f"lib/{name}.py").read_bytes(), feature_version=(3, 9 if name == "kervlo" else 11))


def literal(module, name):
    node, = (item for item in tree(module).body if isinstance(item, ast.Assign)
             and ast.unparse(item.targets[0]) == name)
    return ast.literal_eval(node.value)


tables, patterns, enums, adapters = (literal("recipe_fields", key)
                                    for key in ("TABLES", "PATTERNS", "ENUMS", "ADAPTER_FIELDS"))
contracts = literal("test_contracts", "CONTRACTS")
enums["fixture"] = list(contracts)


def reference(kind):
    if kind.endswith("[]"):
        return {"type": "array", "items": reference(kind[:-2]), "uniqueItems": True}
    return {"$ref": "#/$defs/" + kind}


def table(fields, *, append=False):
    properties = {key.rstrip("!"): reference(kind) for key, kind in fields.items()}
    result = {"type": "object", "additionalProperties": False, "properties": properties}
    required = [key[:-1] for key in fields if key.endswith("!")]
    if required:
        result["required"] = required
    if append:
        for key, kind in fields.items():
            if kind.endswith("[]"):
                properties["append_" + key] = reference(kind)
                result.setdefault("allOf", []).append({"not": {"required": [key, "append_" + key]}})
    return result


def case_variants():
    tools = literal("test_contracts", "TOOLS")
    expected = literal("test_contracts", "EXPECTED")
    groups = {}
    for fixture, (_, _, level, probe, _) in contracts.items():
        policy = (level, probe, tools.get(fixture, ()), expected.get(fixture))
        groups.setdefault(policy, []).append(fixture)
    for (minimum, probe, required, stdout), fixtures in groups.items():
        fields = {"fixture": {"enum": fixtures}, "probe": {"const": probe}, "tools": {"const": list(required)}}
        if minimum == "acceptance":
            fields["level"] = {"const": minimum}
        if stdout is None:
            fields["expect"] = False
        else:
            fields["expect"] = {"properties": {"stdout": {"const": stdout}}}
        yield {"properties": fields, "required": ["tools"] if required else []}


def schema():
    definitions = {
        "string": {"type": "string"}, "boolean": {"type": "boolean"},
        "true": {"type": "boolean", "const": True}, "false": {"type": "boolean", "const": False},
        "version1": {"type": "integer", "const": 1}, "zero": {"type": "integer", "const": 0},
    }
    for key, values in enums.items():
        definitions[key] = {"type": "string", "enum": values}
    for key, pattern in patterns.items():
        definitions[key] = {"type": "string", "pattern": "^" + pattern + "$"}
    for key, fields in tables.items():
        if key != "recipe":
            definitions[key] = table(fields)
    definitions["source"]["not"] = {
        "required": ["kind", "patches"],
        "properties": {"kind": {"const": "file"}, "patches": {"minItems": 1}},
    }
    definitions["expect"]["minProperties"] = 1
    definitions["case"]["oneOf"] = list(case_variants())
    for name in ("dependencies", "exports", "llvm", "configure"):
        definitions["child_" + name] = table(tables[name], append=True)
    definitions["mac_options"] = table({**tables["llvm"], "use_system_debugserver!": "true"}, append=True)
    root = table(tables["recipe"])
    # Keep build and platform tied to the same adapter in each alternative.
    root["properties"].update(build={}, platform={})
    root["oneOf"] = []
    for adapter, (generator, profiles, settings) in adapters.items():
        fields = {"system!": "string", "profile" + ("!" if "default" not in profiles else ""): "string", **settings}
        if generator:
            fields["generator" + ("!" if generator == "ninja" else "")] = generator
        build = table(fields)
        build["properties"]["system"] = {"const": "cmake" if adapter == "llvm" else adapter}
        build["properties"]["profile"] = {"type": "string", "enum": profiles}
        child = {k: "child_" + v if "child_" + v in definitions else v for k, v in settings.items()}
        definitions[adapter + "_child"] = table(child)
        common = {"build": adapter + "_child", "dependencies": "child_dependencies",
                  "exports": "child_exports", "append_tests": "case[]"}
        definitions[adapter + "_arch"] = table(common)
        values = {**common, "arm64": adapter + "_arch", "x86_64": adapter + "_arch"}
        definitions[adapter + "_os"] = table(values)
        platform = table({"linux": adapter + "_os", "macos": adapter + "_os"})
        if adapter == "llvm":
            definitions["mac_build"] = table({**child, "options": "mac_options"})
            platform["properties"]["macos"] = table({**values, "build!": "mac_build"})
            definitions["mac_build"]["required"] = ["options"]
            platform["required"] = ["macos"]
        branch = {"properties": {"build": build, "platform": platform}}
        if adapter == "llvm":
            branch["required"] = ["platform"]
        root["oneOf"].append(branch)
    root["if"] = {"properties": {"package": {"required": ["disabled"]}}}
    root["else"] = {"properties": {"source": {"required": ["sha256"]}}}
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **root, "$defs": definitions}


editor = schema()
if sys.argv[1:] == ["--schema"]:
    print(json.dumps(editor, indent=2))
    raise SystemExit(0)

committed = json.loads(Path("schemas/recipe-v1.schema.json").read_bytes())
check(committed == editor, "editor schema drift")
check(tuple(enums["probe"]) == literal("test_contracts", "PROBES")
      and tuple(enums["level"]) == literal("test_contracts", "LEVELS"), "probe or level drift")


def accepts(value, spec):
    """Structural subset used by these checks. Use exact TOML integer types."""
    if spec is False:
        return False
    if "$ref" in spec:
        return accepts(value, editor["$defs"][spec["$ref"].split("/")[-1]])
    if "type" in spec and type(value) is not {
        "object": dict, "array": list, "boolean": bool, "integer": int, "string": str,
    }[spec["type"]]:
        return False
    if "enum" in spec and value not in spec["enum"] or "const" in spec and value != spec["const"]:
        return False
    if "pattern" in spec and not re.fullmatch(spec["pattern"], value):
        return False
    if isinstance(value, dict):
        fields = spec.get("properties", {})
        if not set(spec.get("required", [])) <= value.keys() or len(value) < spec.get("minProperties", 0):
            return False
        if not spec.get("additionalProperties", True) and value.keys() - fields.keys():
            return False
        if not all(accepts(v, fields[k]) for k, v in value.items() if k in fields):
            return False
    if isinstance(value, list) and len(value) < spec.get("minItems", 0):
        return False
    if isinstance(value, list) and "items" in spec:
        if any(not accepts(v, spec["items"]) or v in value[:i] for i, v in enumerate(value)):
            return False
    if "oneOf" in spec and sum(accepts(value, x) for x in spec["oneOf"]) != 1:
        return False
    if "if" in spec and not accepts(value, spec["if"]) and not accepts(value, spec["else"]):
        return False
    return ("not" not in spec or not accepts(value, spec["not"])) and all(
        accepts(value, child) for child in spec.get("allOf", ()))


catalog = {}
registered = {row[0] for row in contracts.values()}
check(registered == literal("engine", "TOML_PROFILES").keys(), "test and build registrations disagree")
check(set(Path("packages").iterdir()) == {Path("packages", name + ".toml") for name in registered},
      "unexpected or missing package files")
for path in sorted(Path("packages").glob("*.toml")):
    check(path.is_file() and not path.is_symlink(), f"unsafe recipe: {path}")
    catalog[path.stem] = tomllib.loads(path.read_bytes().decode("utf-8"))
    check(accepts(catalog[path.stem], editor), f"invalid declaration: {path}")

single = deepcopy(catalog["repo"])
single["source"]["patches"] = []
check(accepts(single, editor), "empty file patch list")
single["source"]["patches"].append("valid.patch")
check(not accepts(single, editor), "patches on single-file inputs")

examples = {p.stem: tomllib.loads(p.read_text()) for p in Path("checks/examples").glob("*.toml")}
check({"libssh2", "tmux", "llvm"} <= examples.keys(), "missing design examples")
for package, data in examples.items():
    check(accepts(data, editor), f"valid example rejected: {package}")
    for case in data["tests"]:
        check(contracts[case["fixture"]][:4] == (package, case["id"], case["level"], case["probe"]),
              f"{package}: wrong registered contract")

for malformed in ("schema = 1\nschema = 1", "[build]\n[build]"):
    try:
        tomllib.loads(malformed)
    except tomllib.TOMLDecodeError:
        continue
    raise SystemExit("parser accepted duplicate declaration")

base = deepcopy(examples["libssh2"])
base["platform"] = {"linux": {"exports": {"append_bin": ["foo"]}}}
check(accepts(base, editor), "append without inherited exports must be legal")
del base["source"]["sha256"]
check(not accepts(base, editor), "enabled source needs a hash")
base["package"]["disabled"] = "pending review"
check(accepts(base, editor), "disabled entry can await a primary hash")
base["source"]["sha256"] = "invalid"
check(not accepts(base, editor), "supplied hash must be valid on disabled entries")

llvm = examples["llvm"]
sample = next(i for i, case in enumerate(llvm["tests"]) if case["fixture"] == "clang-add")
acceptance = next(i for i, case in enumerate(llvm["tests"]) if case["level"] == "acceptance")
controls = [
    (["platform"], {}), (["platform", "macos"], {}), (["platform", "macos", "build"], {}),
    (["tests", sample, "expect", "stdout"], "roundtrip-ok\n"), (["tests", sample, "tools"], ["ninja"]),
    (["tests", acceptance, "level"], "functional"), (["tests", sample, "probe"], "cli"),
    (["schema"], True), (["schema"], 1.0), (["schema"], 2), (["package", "version"], 23),
    (["tests", sample, "expect", "exit_code"], 0.0), (["tests", sample, "expect", "exit_code"], False),
    (["tests", sample, "level"], "skip"), (["tests", sample, "fixture"], "../test"),
    (["tests", sample, "run"], "command"), (["build", "system"], "custom"),
    (["build", "options", "use_system_debugserver"], True),
    (["platform", "macos", "build", "options", "use_system_debugserver"], False),
    (["platform", "linux", "tests"], []), (["platform", "linux", "exports", "bin"], []),
    (["build", "defines"], {"CMAKE_TOOLCHAIN_FILE": "a"}), (["build", "env"], {"PATH": "b"}),
]
for path, bad in controls:
    copy = deepcopy(llvm)
    table_value = copy
    for key in path[:-1]:
        table_value = table_value[key]
    table_value[path[-1]] = bad
    check(not accepts(copy, editor), f"missed invalid declaration: {path}")


meson = {"fixture": "meson-ninja", "level": "acceptance", "probe": "project", "id": "build"}
case_schema = editor["$defs"]["case"]
check(accepts(dict(meson, tools=["ninja"]), case_schema) and not accepts(meson, case_schema)
      and not accepts(dict(meson, tools=[]), case_schema)
      and not accepts(dict(examples["tmux"]["tests"][0], expect={"exit_code": 0}), case_schema),
      "fixture-specific tool and expectation policies")



def isolated(options):
    return all(re.fullmatch("-[EsSB]+", word) for word in options) and set("".join(options)) >= set("EsSB")


def install_argv(attempt, parents):
    check(attempt.args, "missing install argv")
    arg = attempt.args[0]
    if not isinstance(arg, ast.Name):
        return arg

    # Only an assignment in an enclosing block establishes argv on every path.
    prior = []
    child = attempt
    while not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
        check(child in parents, "install attempt outside a function")
        parent = parents[child]
        for _, block in ast.iter_fields(parent):
            if isinstance(block, list) and child in block and isinstance(child, ast.stmt):
                prior[:0] = block[:block.index(child)]
        child = parent
    definitions = [s for s in prior if isinstance(s, (ast.Assign, ast.AnnAssign))
                   and any(isinstance(t, ast.Name) and t.id == arg.id
                           for t in (s.targets if isinstance(s, ast.Assign) else [s.target]))]
    check(definitions, "no unconditional install argv")
    definition = definitions[-1]
    check(not isinstance(definition, ast.Assign) or len(definition.targets) == 1, "aliased install argv")

    # Reads and trailing arguments cannot replace the interpreter, options or script.
    # Reject escapes as well as edits, including those in a conditional block.
    start = definition.end_lineno, definition.end_col_offset
    end = attempt.end_lineno, attempt.end_col_offset
    for n in ast.walk(child):
        if n is arg or not hasattr(n, "lineno") or not start <= (n.lineno, n.col_offset) < end:
            continue
        if isinstance(n, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            check(n.name != arg.id, "install argv rebound")
        if isinstance(n, ast.MatchMapping):
            check(n.rest != arg.id, "install argv rebound")
        if isinstance(n, ast.alias):
            check((n.asname or n.name.split(".")[0]) != arg.id, "install argv rebound")
        if not isinstance(n, ast.Name) or n.id != arg.id:
            continue
        use = parents[n]
        read = (isinstance(use, ast.Subscript) and isinstance(use.ctx, ast.Load)
                or isinstance(use, ast.Call) and ast.unparse(use.func) in ("len", "tuple", "list", "repr")
                or isinstance(use, ast.Attribute) and use.attr in ("append", "extend", "count", "index", "copy")
                or isinstance(use, (ast.Compare, ast.FormattedValue)))
        check(isinstance(n.ctx, ast.Load) and read, "install argv modified or escaped before attempt")
    return definition.value


def check_launchers(shell, engine):
    commands = [shlex.split(line, comments=True) for line in shell.replace("\\\n", " ").splitlines()
                if line.lstrip().startswith("exec ")]
    check(len(commands) == 1, "ambiguous CLI launch")
    command, = commands
    check(command[:3] == ["exec", "/usr/bin/env", "-i"] and command[-1] == "$@"
          and command[-2].endswith("/../lib/kervlo.py"), "CLI entrypoint")
    display = [word for word in command if word.startswith(("KERVLO_TERMINAL=", "KERVLO_PLAIN="))]
    check(len(display) == 2 and all(re.fullmatch(r"KERVLO_[A-Z]+=\$[a-z]+", word) for word in display)
          and not any(re.search(r"\b(?:TERM|CI|NO_COLOR|COLUMNS)\b", word) for word in command),
          "launcher must pass only normalized presentation flags")
    options = command[:-2]
    start = len(options)
    while start and options[start - 1].startswith("-"):
        start -= 1
    check(start and options[start - 1].startswith("$") and isolated(options[start:]), "CLI isolation")
    # Follow each install attempt to its argv, including the auxiliary tool path.
    parents = {child: n for n in ast.walk(engine) for child in ast.iter_child_nodes(n)}
    attempts = [n for n in ast.walk(engine) if isinstance(n, ast.Call) and ast.unparse(n.func) == "attempt"]
    phases = {kw.value.value for call in attempts for kw in call.keywords
              if kw.arg == "receipt_phase" and isinstance(kw.value, ast.Constant)}
    check({"primary_receipt", "auxiliary_receipt"} <= phases, "missing primary or auxiliary install launcher")
    for attempt in attempts:
        command = install_argv(attempt, parents)
        check(isinstance(command, (ast.List, ast.Tuple)) and command.elts
              and ast.unparse(command.elts[0]) == "sys.executable", "child interpreter")
        options = []
        for arg in command.elts[1:]:
            if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str) or not arg.value.startswith("-"):
                break
            options.append(arg.value)
        check(isolated(options) and len(command.elts) > len(options) + 1, "child isolation")
        outer = attempt
        while parents[outer] is not engine:
            outer = parents[outer]
        check(isinstance(outer, ast.FunctionDef) and outer.args.args, "unknown install root")
        root = outer.args.args[0].arg
        script = command.elts[len(options) + 1]
        check(ast.unparse(script) in (f"str({root} / 'lib/kervlo.py')", f"str({root} / 'lib' / 'kervlo.py')"),
              "child entrypoint")


def check_minimum(entry):
    imported = False
    for node in entry.body:
        if isinstance(node, ast.Import) and all(alias.name == "sys" and not alias.asname for alias in node.names):
            imported = True
            continue
        if any(isinstance(n, (ast.Import, ast.ImportFrom)) for n in ast.walk(node)):
            break
        if isinstance(node, ast.If):
            terms = node.test.values if isinstance(node.test, ast.BoolOp) and isinstance(node.test.op, ast.Or) else [node.test]
            conditions = {ast.unparse(term) for term in terms}
            if imported and {"sys.version_info[0] != 3", "sys.version_info[:2] < (3, 11)"} <= conditions:
                for statement in node.body:
                    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
                        call = statement.value
                        if ast.unparse(call.func) == "sys.exit" and call.args and ast.literal_eval(call.args[0]):
                            return
    raise SystemExit("Python 3.11 gate must precede application imports")


entry = tree("kervlo")
check_minimum(entry)
check_launchers(Path("bin/kervlo").read_text(), tree("dev_engine"))

# Keep the decoder closed at both the outer table and nested schema boundaries.
def calls(module, method):
    owner, = (n for n in ast.walk(tree(module)) if isinstance(n, ast.FunctionDef) and n.name == method)
    return [n for n in ast.walk(owner) if isinstance(n, ast.Call)]


decode = calls("recipe", "decode")
closed = [n for n in decode if ast.unparse(n.func) == "check_keys"]
check(any(ast.unparse(n.args[1]) == "TABLES['recipe']" for n in closed)
      and any(isinstance(n.args[1], ast.Name) for n in closed), "closed recipe and build tables")
keys, = (n for n in tree("recipe").body if isinstance(n, ast.FunctionDef) and n.name == "check_keys")
check(any(isinstance(n, ast.If) and any(isinstance(s, ast.Raise) for s in n.body)
          and any(isinstance(c, ast.Compare) and isinstance(c.ops[0], ast.NotIn) for c in ast.walk(n.test))
          and any(isinstance(c, ast.Constant) and c.value == "!" for c in ast.walk(n.test))
          for n in ast.walk(keys)), "reject unregistered keys and required-key markers")
check({"tomllib.loads", "structure", "public_system", "https", "re.compile"} <=
      {ast.unparse(n.func) for n in decode}, "recipe decoding")
structure = calls("recipe", "structure")
check({"check_keys", "structure", "re.fullmatch"} <= {ast.unparse(n.func) for n in structure},
      "recursive field validation")
checks = [n.args[0] for n in structure if ast.unparse(n.func) == "check"]
types = {ast.unparse(n.comparators[0]) for condition in checks for n in ast.walk(condition)
         if isinstance(n, ast.Compare) and isinstance(n.ops[0], ast.Is) and isinstance(n.left, ast.Call)
         and ast.unparse(n.left.func) == "type"}
check({"dict", "list", "str", "int", "bool"} <= types, "exact TOML types")
check(any(isinstance(n, ast.Compare) and isinstance(n.ops[0], ast.In) and isinstance(n.left, ast.Subscript)
          and isinstance(n.left.slice, ast.Slice) and ast.unparse(n.left.slice) == ":-1" for n in checks),
      "required fields")
check(literal("recipe", "DEPENDENCY_VERSIONS")["git"]["libcurl"] == "8.24.0"
      and "libcurl" in catalog["git"]["dependencies"]["runtime"]
      and catalog["libcurl"]["package"]["version"] == "8.24.0", "Git requires libcurl 8.24.0")
visit, = (n for n in ast.walk(tree("planner")) if isinstance(n, ast.FunctionDef) and n.name == "visit")
check(any(ast.unparse(n.func) == "DEPENDENCY_VERSIONS.get" for n in calls("planner", "visit"))
      and any(isinstance(n, ast.If) and any(isinstance(c, ast.Compare) and isinstance(c.ops[0], ast.NotEq)
              and isinstance(c.left, ast.Subscript) and ast.unparse(c.left.slice) == "'version'"
              for c in ast.walk(n.test)) and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
              and c.func.attr == "append" for stmt in n.body for c in ast.walk(stmt)) for n in ast.walk(visit)),
      "planner must reject mismatched dependency versions")

selectors = literal("recipe", "REQUIRED_WITH")
check(set(selectors["libssh2"]) == set(examples["libssh2"]["build"]["configure"]["with"])
      and set(selectors["wget"]) == {"ssl", "libssl-prefix"}
      and set(selectors["mc"]) == {"screen", "search-engine"}, "required provider selectors")
for key, kind in (("ssl", "openssl"), ("crypto", "openssl"), ("libssl-prefix", "sslref"),
                  ("libz-prefix", "zref"), ("libz", "true")):
    check(tables["with"][key] == kind, f"untyped {key}")
check(tables["sslref"] == {"dependency!": "openssl"} and tables["zref"] == {"dependency!": "zlib"},
      "prefix provider identity")
outputs = literal("recipe", "OUTPUT_DEFINES")
check(outputs["cppcheck"].get("HAVE_RULES") is True and outputs["cppcheck"].get("BUILD_CLI") is True,
      "Cppcheck case prerequisites")
check(outputs["expat"]["EXPAT_SHARED_LIBS"] is True and outputs["utf8proc"]["BUILD_SHARED_LIBS"] is True
      and outputs["zstd"]["ZSTD_BUILD_STATIC"] is True and outputs["zstd"]["ZSTD_BUILD_SHARED"] is False,
      "conflicting artifact flags")
for module in ("planner", "recipe"):
    for node in ast.walk(tree(module)):
        if isinstance(node, ast.Call):
            check(ast.unparse(node.func).split(".")[-1] not in {
                "run", "Popen", "exec", "eval", "system", "Store", "catalog", "current_plan", "metadata",
                "write_text", "write_bytes", "mkdir", "host_platform", "openssl_directory",
            }, f"unexpected side effect in {module}")

print("N03 editor schema, recipe registration and isolated launchers passed")
