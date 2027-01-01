"""Generate the editor schema from literal declarations and check N03 source contracts.

No imports, evaluation or execution of the product. With --schema, emit JSON
to stdout for redirection. Without arguments compare the committed artifact.
"""

import ast
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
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
check(len(contracts) == 65 and len({row[:2] for row in contracts.values()}) == 65
      and len({row[0] for row in contracts.values()}) == 26
      and Counter(row[2] for row in contracts.values()) == {"functional": 27, "acceptance": 38}
      and Counter(row[3] for row in contracts.values()) == {
          "consumer": 22, "cli": 13, "project": 12, "terminal": 5, "transfer": 11, "debugger": 2},
      "case registration differs from section 9")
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
for path in sorted(Path("packages").glob("*.toml")):
    check(path.is_file() and not path.is_symlink(), f"unsafe recipe: {path}")
    catalog[path.stem] = tomllib.loads(path.read_bytes().decode("utf-8"))
    check(accepts(catalog[path.stem], editor), f"invalid declaration: {path}")
check(set(catalog) == {row[0] for row in contracts.values()}, "catalog and test registry disagree")

# PR #26 R16. Read the public names independently from the committed alternatives.
build_schemas = [branch["properties"]["build"] for branch in committed["oneOf"]]
systems = Counter(spec["properties"]["system"]["const"] for spec in build_schemas)
check(adapters.keys() - systems.keys() == {"llvm"} and systems.keys() <= adapters.keys()
      and systems["cmake"] == 2, "R16: public systems and internal adapters disagree")
for name, adapter in (("git", "make"), ("expat", "cmake"), ("llvm", "llvm")):
    build = catalog[name]["build"]
    matches = [spec for spec in build_schemas if accepts(build, spec)]
    check(len(matches) == 1 and matches[0]["properties"]["profile"]["enum"] == adapters[adapter][1],
          f"R16: wrong build branch for {name}")

# Vary only the build table on copies. The AST checks below establish first-error order.
for extra in ({}, {"generator": "ninja"}):
    invalid = deepcopy(catalog["git"])
    invalid["build"].update(system="llvm", **extra)
    check(not accepts(invalid, committed), "R16: exposed internal LLVM system")
for wrong in (1, True, [], {}, "", "unregistered"):
    invalid = deepcopy(catalog["git"])
    invalid["build"]["system"] = wrong
    check(not accepts(invalid, committed), "R16: invalid ordinary system accepted")
for name, key, replacement in (("git", "system", {}), ("git", "system", {"systme": "make"}),
                               ("git", "system", {"system": "make", "generatr": "ninja"}),
                               ("llvm", "system", {}), ("llvm", "system", {"system": "llvm"}),
                               ("llvm", "generator", {}), ("llvm", "generator", {"generator": "make"})):
    invalid = deepcopy(catalog[name])
    del invalid["build"][key]
    invalid["build"].update(replacement)
    check(not accepts(invalid, committed), f"R16: invalid {name} build fields accepted")

single = deepcopy(catalog["repo"])
single["source"]["patches"] = []
check(accepts(single, editor), "empty file patch list")
single["source"]["patches"].append("valid.patch")
check(not accepts(single, editor), "patches on single-file inputs")

examples = {p.stem: tomllib.loads(p.read_text()) for p in Path("checks/examples").glob("*.toml")}
check(set(examples) == {"libssh2", "tmux", "llvm"}, "missing design examples")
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
base["package"]["disabled"] = "검토 보류"
check(accepts(base, editor), "disabled entry can await a primary hash")
base["source"]["sha256"] = "invalid"
check(not accepts(base, editor), "supplied hash must be valid on disabled entries")

llvm = examples["llvm"]
for system, count in (("macos", 28), ("linux", 29)):
    commands = llvm["exports"]["bin"] + llvm["platform"][system]["exports"]["append_bin"]
    check(len(set(commands)) == count and commands[-1] == "kervlo-clang-libc++"
          and ("lldb-server" in commands) == (system == "linux"), "LLVM example exports")

controls = [
    (["platform"], {}), (["platform", "macos"], {}), (["platform", "macos", "build"], {}),
    (["tests", 0, "expect", "stdout"], "roundtrip-ok\n"), (["tests", 0, "tools"], ["ninja"]),
    (["tests", 7, "level"], "functional"), (["tests", 0, "probe"], "cli"),
    (["schema"], True), (["schema"], 1.0), (["schema"], 2), (["package", "version"], 23),
    (["tests", 0, "expect", "exit_code"], 0.0), (["tests", 0, "expect", "exit_code"], False),
    (["tests", 0, "level"], "skip"), (["tests", 0, "fixture"], "../test"),
    (["tests", 0, "run"], "command"), (["build", "system"], "custom"),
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


def includes(module, method, *expressions):
    function, = (node for node in ast.walk(tree(module)) if isinstance(node, ast.FunctionDef) and node.name == method)
    parts = {ast.dump(n) for n in ast.walk(function)}
    for expression in expressions:
        check(ast.dump(ast.parse(expression, mode="eval").body) in parts, f"{method}: missing {expression}")


entry = tree("kervlo")
check(ast.unparse(entry.body[1]) == "import sys" and isinstance(entry.body[2], ast.If)
      and "sys.version_info[:2] < (3, 11)" in ast.unparse(entry.body[2].test)
      and "sys.exit(" in ast.unparse(entry.body[2]) and "KERVLO_PYTHON" in ast.unparse(entry.body[2]),
      "version gate must precede all new imports")
check('"$python" -E -s -S -B "$directory/../lib/kervlo.py"' in Path("bin/kervlo").read_text()
      and 'sys.executable, "-E", "-s", "-S", "-B", str(root / "lib/kervlo.py")'
      in Path("lib/dev_engine.py").read_text(), "isolated CLI or child command changed")
includes("recipe", "structure", "type(value) is int", "type(value) is bool", "key[7:] not in value")
includes("recipe", "decode", 'tomllib.loads(raw.decode("utf-8"))', 'reason.strip() not in ("", "available")',
         'unicodedata.category(c) in ("Cc", "Zl", "Zp")', "pattern.groups == 1")
includes("recipe", "merge", "destination.setdefault(key[7:], []).extend(deepcopy(value))")
includes("recipe", "arguments", 'DependencyPrefix(value["dependency"])')
includes("planner", "read_input", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK",
         "os.path.samestat(before, opened)", "before.st_ctime_ns == final.st_ctime_ns")
includes("planner", "raw_recipe", 'names == [name + ".toml"]')
includes("planner", "load", "decode(raw, self.registry)", "sha256(raw).hexdigest()")
includes("planner", "visit", 'declaration["dependency_locations"][field][i]',
         'case.get("tools", ())', 'name in active', 'direct and validate')
includes("planner", "visit", "DEPENDENCY_VERSIONS.get(name, {})",
         'dependency in pins and nodes[dependency].recipe.declaration["version"] != pins[dependency]')
includes("planner", "visit", 'field == "build" and f"bin/{dependency}" not in artifacts(nodes[dependency])["required"]',
         'f"{where}: {location} requires a provider of bin/{dependency}"')
private = literal("planner", "PRIVATE_OUTPUTS")
check(all(f"bin/{name}" in private[name] for name in ("pkgconf", "meson"))
      and "bin/zlib" not in private["zlib"], "R12 private command providers")
includes("recipe", "effective_plan", 'rust.intersection(deps["host"])',
         'require(native, "dependencies.host: Rust tools require native inspection")',
         'require(rust.issubset(deps["host"]), "dependencies.host: Cargo and rustc must be paired")')
visit, = (node for node in ast.walk(tree("planner")) if isinstance(node, ast.FunctionDef) and node.name == "visit")
check(not any(isinstance(node, ast.Constant) and node.value in ("git", "libcurl", "8.24.0")
              for node in ast.walk(visit)), "R11 package-specific visitor branch")
check(literal("recipe", "DEPENDENCY_VERSIONS")["git"]["libcurl"] == "8.24.0", "R11 dependency version policy")
includes("planner", "add", 'data["build"] + data["runtime"]')
includes("planner", "resolve", "ordered(roots)", "ordered(tools)", "name in active", "name in completed")
includes("planner", "describe", '{"if_directory": "/etc/pki/tls", "otherwise": "/etc/ssl"}')
includes("kervlo", "main", 'write_stdout(offline(ROOT, args).encode("utf-8"))')
includes("test_contracts", "require_cases", "key not in actual", "declared.get(key) == (fixture, level)")
inputs = literal("recipe", "INPUTS")
check(set(inputs["git"]["host"]) == {"cargo", "rustc", "perl"}
      and "libcurl" in inputs["git"]["runtime"] and inputs["git"]["external"] == ("perl",)
      and all(inputs[k]["external"] == ("python",) for k in ("meson", "repo"))
      and inputs["vim"]["external"] == ("python-embed",) and inputs["cppcheck"]["runtime"] == ("pcre2",),
      "R01 profile requirements")
includes("recipe", "effective_plan", "validate_inputs(name, config)", "name in deps[role]",
         "positions[role][deps[role].index(name)]")
includes("recipe", "validate_inputs", "item in deps[role]", "minimum >= (5, 26, 0)", "minimum >= floor",
         "PYTHON_FLOORS.get(name, (3, 9))")
includes("recipe", "mc_helper", '"kervlo-mc-wrapper-path" in config["exports"]["helpers"]')
includes("recipe", "git_manuals", 'require(config["exports"]["man"], "exports.man: Git manuals required")',
         'require(config["source"].get("extra"), "source.extra[0]: Git manuals require an auxiliary archive")')
includes("recipe", "effective_plan", "validate_registered(name, config, system)")
includes("recipe", "validate_registered", "validator(config, system)", "VALIDATORS.get(name)",
         "build.get(field) == expected.get(field)", 'patch in config["source"].get("patches", ())',
         'config["requirements"].get("optional_interpreters", []) == PRIVATE_SCRIPTS.get(name, [])')
validators, = (n.value for n in tree("recipe").body if isinstance(n, ast.Assign)
               and ast.unparse(n.targets[0]) == "VALIDATORS")
check({k.value: v.id for k, v in zip(validators.keys, validators.values, strict=True)}
      == dict(git="git_manuals", mc="mc_helper", cppcheck="cppcheck_wrapper",
              llvm="llvm_settings", glib="glib_settings"), "missing profile validation")
for function in tree("recipe").body:
    if isinstance(function, ast.FunctionDef) and function.name in ("effective_plan", "validate_inputs", "validate_registered"):
        for node in ast.walk(function):
            if isinstance(node, ast.Compare) and ast.unparse(node.left) == "name":
                check(not any(isinstance(item, ast.Constant) and item.value in catalog for item in ast.walk(node)),
                      "package-name branch in common planning")
cases, = (n for n in tree("test_contracts").body if isinstance(n, ast.FunctionDef) and n.name == "require_cases")
loops = [n for n in cases.body if isinstance(n, ast.For)]
check("actual[key] = location" in ast.unparse(loops[0]) and "validate_case" not in ast.unparse(loops[0])
      and "validate_case(package, case, registry)" in ast.unparse(loops[1]), "R02 duplicate ids first")
includes("recipe", "structure", "key not in seen", "positions[i]", "seen.get(key)")
includes("recipe", "compose", "array_sources((('', data), *layers))")
includes("planner", "recheck", "Catalog(self.root, example=self.registry is EXAMPLE, candidate=self.candidate)",
         "current.source_inputs(selected) == self.source_inputs(selected)")
includes("planner", "source_inputs", "sha256(self.raw_recipe(name)).hexdigest()")
check("self.load(name)[1]" not in Path("lib/planner.py").read_text(), "R04 unrelated patch reads")
for path in ("lib/recipe.py", "lib/planner.py", "checks/toml_versions.py"):
    source = Path(path).read_text()
    check(not any(pattern in source for pattern in ("ascii(key)", "ascii(entries", "entry!r", "error=str(error)")),
          "R05 untrusted diagnostic content")
includes("planner", "__init__", "EXAMPLE if example else FIXTURES")
includes("recipe", "effective_plan", 'require_cases(name, config["tests"], locations, "disabled" in package, registry)')
includes("planner", "offline", 'extra in ("", "X86", "AArch64")',
         'resolve(catalog, target, args.names, extra_target=extra)')
includes("planner", "describe", "options.update(node.options)", "artifacts(node)")
includes("recipe", "decode", '"use_system_debugserver" in data.get("platform", {}).get("macos", {}).get("build", {}).get("options", {})')
includes("planner", "artifact_contract", 'optional.append("bin/llvm-lit")', '"lib/clang/23/include/omp.h"',
         'f"lib/libomp.{suffix}"', 'PRIVATE_OUTPUTS.get(name, ())')
includes("planner", "artifact_contract", '"share/kervlo/libcxx.cfg"', 'f"lib/kervlo-cxx/libc++.{suffix}"',
         'f"lib/clang/23/lib/linux/clang_rt.{obj}-{machine}.o"', '("crtbegin", "crtend")',
         'f"bin/{machine}-unknown-linux-gnu.cfg"', 'machine == "x86_64"', '"bin/x86_64-pc-linux-gnu.cfg"')
includes("recipe", "validate_inputs", 'validate_outputs(name, config["build"])')
includes("recipe", "validate_outputs", "OUTPUT_DEFINES.get(name, {}).items()", "defines.get(option) is expected",
         '"shared" not in disabled', '"shared" not in configure.get("without", ())', '"static" not in disabled')
includes("recipe", "validate_outputs", "REQUIRED_FEATURES.get(name)",
         'feature in configure.get("enable", ()) and feature not in disabled')
features = literal("recipe", "REQUIRED_FEATURES")
for name, feature in (("pcre2", "jit"), ("mc", "vfs-sftp"), ("tmux", "utf8proc")):
    check(features.get(name) == feature, f"R15 missing required {name} feature")
    options = catalog[name]["build"]["configure"]
    check(feature in options["enable"] and feature not in options.get("disable", []),
          f"R15 {name} feature baseline")
includes("recipe", "validate_outputs", "REQUIRED_WITH.get(name, ())",
         'option in configure.get("with", {}) and option not in configure.get("without", ())')
selectors = literal("recipe", "REQUIRED_WITH")
check(set(selectors["libssh2"]) == set(examples["libssh2"]["build"]["configure"]["with"])
      and set(selectors["wget"]) == {"ssl", "libssl-prefix"}
      and set(selectors["mc"]) == {"screen", "search-engine"}, "R15 required provider selectors")
for key, kind in (("ssl", "openssl"), ("crypto", "openssl"), ("libssl-prefix", "sslref"),
                  ("libz-prefix", "zref"), ("libz", "true")):
    check(tables["with"][key] == kind, f"R15 untyped {key}")
check(tables["sslref"] == {"dependency!": "openssl"} and tables["zref"] == {"dependency!": "zlib"},
      "R15 prefix provider identity")
outputs = literal("recipe", "OUTPUT_DEFINES")
check(outputs["cppcheck"].get("HAVE_RULES") is True and outputs["cppcheck"].get("BUILD_CLI") is True,
      "R15 Cppcheck case prerequisites")
check(outputs["expat"]["EXPAT_SHARED_LIBS"] is True and outputs["utf8proc"]["BUILD_SHARED_LIBS"] is True
      and outputs["zstd"]["ZSTD_BUILD_STATIC"] is True and outputs["zstd"]["ZSTD_BUILD_SHARED"] is False,
      "R10 conflicting artifact flags")
for module in ("planner", "recipe"):
    for node in ast.walk(tree(module)):
        if isinstance(node, ast.Call):
            check(ast.unparse(node.func).split(".")[-1] not in {
                "run", "Popen", "exec", "eval", "system", "Store", "catalog", "current_plan", "metadata",
                "write_text", "write_bytes", "mkdir", "host_platform", "openssl_directory",
            }, f"unexpected side effect in {module}")

includes("planner", "artifacts", 'artifact_contract(node.recipe.name, node.recipe.declaration, node.platform["os"], node.platform["arch"], node.recipe.profile == "llvm-bootstrap")')

# Issue #25 R05 and R06. Check the private inventory and diagnostic operands.
check(literal("planner", "PRIVATE_OUTPUTS")["gettext"] == ("bin/gettext", "bin/ngettext"),
      "#25 R05: missing private translation tool")
includes("planner", "artifact_contract", "required.extend(PRIVATE_OUTPUTS.get(name, ()))")
includes("audit", "artifacts", 'contract["required"] + contract["optional"]',
         "checked(target, stat.S_ISREG)", 'relative.startswith("bin/") and not relative.endswith(".cfg")',
         "info.st_mode & 0o100 and os.access(path, os.X_OK)")
includes("recipe", "structure", 'structure(item, kind[:-2], f"{location}[{i}]", tables, enums)',
         'structure(item, sub, f"{location}.{key}", tables, enums, origins)')
unknown = ast.parse('''
for key in value:
    if key.endswith("!") or (key not in allowed and key + "!" not in allowed):
        field = key if re.fullmatch(r"[A-Za-z0-9_-]{1,32}", key) else ascii(key[:32])
        suffix = "..." if len(key) > 32 else ""
        raise ValueError(f"{location}.{field}{suffix}: unknown field")
''').body[0]
functions = {node.name: node for node in tree("recipe").body if isinstance(node, ast.FunctionDef)}
check(ast.dump(functions["check_keys"].body[0]) == ast.dump(unknown),
      "#25 R06: report a bounded escaped key without its value")
includes("recipe", "structure", "check_keys(value, allowed, location)")


# PR #26 R11. Require both closed key checks on the straight path to selection.
def early_keys(node):
    path = [ast.dump(stmt) for stmt in node.body]
    expected = ast.parse('''
build = data.get("build")
require(type(build) is dict, "build: table required")
common = {key for name in ADAPTER_FIELDS for key in fields(name, registry)[0]["build"]}
check_keys(build, common, "recipe.build")
if build.get("profile") == "llvm-bootstrap":
    adapter = "llvm"
else:
    require("system" in build, "recipe.build.system: required field missing")
    adapter = build["system"]
    require(type(adapter) is str, "recipe.build.system: string required")
    require(adapter in ADAPTER_FIELDS and public_system(adapter) == adapter,
            "recipe.build.system: unsupported adapter")
structure(data, "recipe", "recipe", *fields(adapter, registry))
''').body
    top = ast.dump(ast.parse('check_keys(data, TABLES["recipe"], "recipe")').body[0])
    return (isinstance(node.body[0], ast.Try) and path[1:2] == [top]
            and path[4:4 + len(expected)] == list(map(ast.dump, expected)))


decode = functions["decode"]
check(early_keys(decode), "R11: root and union before adapter selection, exact schema afterwards")
for offset, statement in enumerate(decode.body):
    if not (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
            and ast.unparse(statement.value.func) == "check_keys"):
        continue
    late = deepcopy(decode)
    late.body.append(late.body.pop(offset))
    check(not early_keys(late), "R11: accepted a late typo check")
# R15 and R16. Mutate the actual selector and the schema call without running the decoder.
selector = next(i for i, stmt in enumerate(decode.body) if isinstance(stmt, ast.If)
                and ast.unparse(stmt.test) == "build.get('profile') == 'llvm-bootstrap'")
for change in ("merged", "early lookup", "disclosure", "lost profile", "open schema",
               "registration only", "unregistered name", "late diagnostic"):
    modified = deepcopy(decode)
    branch = modified.body[selector]
    ordinary = branch.orelse
    if change == "merged":
        for index in (0, 2):
            ordinary[index].value.args[1] = ordinary[3].value.args[1]
    elif change == "early lookup":
        ordinary[2], ordinary[3] = ordinary[3], ordinary[2]
    elif change == "disclosure":
        ordinary[3].value.args[1] = ast.parse('f"unsupported {adapter}"', mode="eval").body
    elif change == "lost profile":
        branch.test = ast.Constant(False)
    elif change == "open schema":
        del modified.body[selector + 1]
    elif change == "late diagnostic":
        modified.body.insert(selector + 2, ordinary.pop())
    else:
        guard = ordinary[3].value
        guard.args[0] = guard.args[0].values[0 if change == "registration only" else 1]
    check(not early_keys(modified), f"R15/R16: accepted {change}")


# A rejected schema alone cannot prove which error precedes the generator check.
def public_names(mapping, fields):
    expected = ast.parse('def public_system(adapter): return "cmake" if adapter == "llvm" else adapter').body[0]
    result = ast.parse('return tables, {**ENUMS, "profile": profiles, "system": [public_system(adapter)], '
                       '"fixture": registry}').body[0]
    return (ast.dump(mapping) == ast.dump(expected) and ast.dump(fields.body[-1]) == ast.dump(result)
            and sum(isinstance(n, ast.Return) for n in ast.walk(fields)) == 1)


mapping, fields = functions["public_system"], functions["fields"]
check(public_names(mapping, fields), "R16: selection and field definitions must share the public name")
exposed = deepcopy(mapping)
exposed.body[0].value = ast.Name(id="adapter", ctx=ast.Load())
check(not public_names(exposed, fields), "R16: accepted internal names as public systems")
disconnected = deepcopy(fields)
system_list, = (node for node in ast.walk(disconnected.body[-1]) if isinstance(node, ast.List))
system_list.elts[0] = ast.Name(id="adapter", ctx=ast.Load())
check(not public_names(mapping, disconnected), "R16: fields bypassed the public mapping")
includes("recipe", "fields", '{"system!": "system", "profile" + ("!" if "default" not in profiles else ""): "profile", **settings}')
includes("recipe", "fields", "ADAPTER_FIELDS[adapter]", 'generator == "ninja"')
includes("recipe", "structure", 'key[:-1] in value')
table, = (node for node in ast.walk(functions["structure"]) if isinstance(node, ast.If)
          and ast.unparse(node.test) == "kind in tables")
block = [ast.unparse(node) for node in table.body]
check(block.index("check_keys(value, allowed, location)") < next(
    i for i, node in enumerate(table.body) if isinstance(node, ast.For) and ast.unparse(node.iter) == "allowed"),
    "R11: unknown nested keys must precede missing required fields")

print(f"N03: editor schema, {len(catalog)} recipes, {len(contracts)} contracts, {len(examples)} examples, "
      f"{len(controls)} LLVM controls, public system and diagnostic checks passed")

includes("kervlo", "error", 'not message.isprintable()', '"RUN_ID=" in message',
         'safe(redact(message))', 'self.format_usage()', 'self.exit(2)')
parser, = (node for node in entry.body if isinstance(node, ast.ClassDef) and node.name == "CommandParser")
check([ast.unparse(base) for base in parser.bases] == ["argparse.ArgumentParser"] and
      any(isinstance(node, ast.FunctionDef) and node.name == "error" for node in parser.body),
      "argument diagnostics must cover inherited subparsers")
# Only inherited execution flags may register abbreviated spellings.
includes("kervlo", "arguments", '("--jobs", "--link-jobs", "--diagnostics")',
         'execution.add_argument("-j", "--jobs", metavar="N", type=job_count, action=ExecutionOption)',
         'execution.add_argument("--link-jobs", metavar="N", type=job_count, action=ExecutionOption)',
         'sub.add_argument("-y", "--yes", action="store_true")')
for node in ast.walk(entry):
    if isinstance(node, ast.Call) and ast.unparse(node.func) in ("actions.add_parser", "operations.add_parser"):
        check(any(k.arg == "allow_abbrev" and isinstance(k.value, ast.Constant) and k.value.value is False
                  for k in node.keywords), "developer options require exact spelling by default")
