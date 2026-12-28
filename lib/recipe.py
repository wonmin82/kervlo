"""TOML 1.0 declarations, closed structural checks and platform composition."""

from copy import deepcopy
import re
import tomllib
import unicodedata

from engine import DependencyPrefix, Recipe, plan, providers, reserved_commands, shared_tools
from recipe_fields import ADAPTER_FIELDS, ENUMS, PATTERNS, TABLES
from source import https
from store import claim_exports, export_destinations, exports, optional_interpreters, require
from test_contracts import FIXTURES, require_cases


SYSTEMS = {"macos": "Darwin", "linux": "Linux"}
ARCHES = ("arm64", "x86_64")
TARGETS = tuple((system, arch) for system in SYSTEMS for arch in ARCHES)


def fields(adapter):
    """Allow only adapter-specific common and child fields."""
    generator, profiles, settings = ADAPTER_FIELDS[adapter]
    build = {"system!": "system", "profile" + ("!" if "default" not in profiles else ""): "profile", **settings}
    if generator:
        build["generator" + ("!" if generator == "ninja" else "")] = generator
    tables = {**TABLES, "build": build, "platform": {os: os for os in SYSTEMS}}
    child = {"dependencies": "child_dependencies", "exports": "child_exports", "append_tests": "case[]"}
    for name in ("dependencies", "exports", "llvm", "configure"):
        values = tables[name]
        tables["child_" + name] = {**values, **{"append_" + k: v for k, v in values.items() if v.endswith("[]")}}
    child_settings = {k: "child_" + v if "child_" + v in tables else v for k, v in settings.items()}
    tables["arch"] = {**child, "build": "child_build"}
    tables["child_build"] = child_settings
    for os in SYSTEMS:
        tables[os] = {**tables["arch"], **{arch: "arch" for arch in ARCHES}}
    if adapter == "llvm":
        tables["macos"]["build"] = "mac_build"
        tables["mac_build"] = {**child_settings, "options": "mac_options"}
        tables["mac_options"] = {**tables["child_llvm"], "use_system_debugserver!": "true"}
    return tables, {**ENUMS, "profile": profiles, "system": ["cmake" if adapter == "llvm" else adapter],
                    "fixture": FIXTURES}


def structure(value, kind, location, tables, enums):
    def check(valid, reason):
        require(valid, f"{location}: {reason}")

    if kind.endswith("[]"):
        check(type(value) is list, "array required")
        for i, item in enumerate(value):
            structure(item, kind[:-2], f"{location}[{i}]", tables, enums)
            if kind != "case[]":
                check(item not in value[:i], f"duplicate element at index {i}")
    elif kind in tables:
        check(type(value) is dict, "table required")
        if kind == "expect":
            check(value, "empty expectation")
        allowed = tables[kind]
        for key in allowed:
            if key.endswith("!"):
                check(key[:-1] in value, f"missing {key[:-1]}")
        for key, item in value.items():
            sub = allowed.get(key) or allowed.get(key + "!")
            check(sub is not None and not key.endswith("!"), f"unknown field {ascii(key)[:64]}")
            if key.startswith("append_"):
                check(key[7:] not in value, f"{key} conflicts with replacement")
            structure(item, sub, f"{location}.{key}", tables, enums)
    elif kind in ("version1", "zero"):
        check(type(value) is int and value == (1 if kind == "version1" else 0), f"expected integer {kind}")
    elif kind in ("true", "false", "boolean"):
        check(type(value) is bool and kind in ("boolean", str(value).lower()), f"expected {kind}")
    else:
        check(type(value) is str, "string required")
        if kind in enums:
            check(value in enums[kind], "unsupported value")
        elif kind in PATTERNS:
            check(re.fullmatch(PATTERNS[kind], value), f"invalid {kind}")
        else:
            check(kind == "string", "unregistered field type")


def decode(raw):
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        where = re.search(r"at (?:line [0-9]+, column [0-9]+|end of document)", str(error))
        raise ValueError("invalid UTF-8 TOML " + (where[0] if where else "")) from None
    package = data.get("package")
    if isinstance(package, dict) and "disabled" in package:
        reason = package["disabled"]
        require(type(reason) is str and reason.strip() not in ("", "available")
                and not any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in reason),
                "package.disabled: expected a single nonblank line other than available")
    build = data.get("build")
    require(type(build) is dict, "build: table required")
    adapter = "llvm" if build.get("profile") == "llvm-bootstrap" else build.get("system")
    require(type(adapter) is str and adapter in ADAPTER_FIELDS, "build.system: unsupported adapter")
    structure(data, "recipe", "recipe", *fields(adapter))
    source = data["source"]
    require("disabled" in package or "sha256" in source, "source.sha256 required")
    for key in ("url", "provenance"):
        https(source[key], f"source.{key}")
    for index, extra in enumerate(source.get("extra", ())):
        https(extra["url"], f"source.extra[{index}].url")
    https(data["update"]["url"], "update.url")
    try:
        pattern = re.compile(data["update"]["pattern"])
    except (ValueError, re.error, RecursionError, OverflowError):
        raise ValueError("update.pattern: invalid regular expression") from None
    require(pattern.groups == 1, "update.pattern: expected one capture group")
    return data


def merge(destination, layer):
    for key, value in layer.items():
        if key in ARCHES:
            continue
        if key.startswith("append_"):
            destination.setdefault(key[7:], []).extend(deepcopy(value))
        elif isinstance(value, dict):
            merge(destination.setdefault(key, {}), value)
        else:
            destination[key] = deepcopy(value)


def dependency_sources(layers):
    """Keep exact source indices across replacements and appends."""
    positions = {}
    for prefix, layer in layers:
        for key, items in layer.get("dependencies", {}).items():
            field = key.removeprefix("append_")
            if key == field:
                positions[field] = []
            positions.setdefault(field, []).extend(f"{prefix}dependencies.{key}[{i}]" for i in range(len(items)))
    return positions


def compose(data, system, arch):
    result = deepcopy({k: v for k, v in data.items() if k != "platform"})
    tests = [f"tests[{i}]" for i in range(len(result.get("tests", ())))]
    os = data.get("platform", {}).get(system, {})
    layers = ((f"platform.{system}.", os), (f"platform.{system}.{arch}.", os.get(arch, {})))
    for path, layer in layers:
        merge(result, layer)
        tests.extend(f"{path}append_tests[{i}]" for i in range(len(layer.get("append_tests", ()))))
    for table in ("dependencies", "exports"):
        for key in TABLES[table]:
            result.setdefault(table, {}).setdefault(key, [])
    result.setdefault("requirements", {})
    result.setdefault("tests", [])
    positions = dependency_sources((("", data), *layers))
    seen = {}
    for role, entries in result["dependencies"].items():
        for i, name in enumerate(entries):
            key = ("managed" if role in ("build", "runtime") else role, name)
            location = positions[role][i]
            require(key not in seen, f"{location} duplicates {seen.get(key)} ({name})")
            seen[key] = location
    structure(result, "recipe", "effective", *effective_fields(result["build"], system))
    return result, tests, positions


def effective_fields(build, system):
    if build.get("profile") == "llvm-bootstrap":
        tables, enums = fields("llvm")
        if system == "macos":
            tables["llvm"] = {**TABLES["llvm"], "use_system_debugserver!": "true"}
        return tables, enums
    return fields(build["system"])


def arguments(build):
    # Preserve table and array order. References remain typed until binding.
    for kind, items in build.get("configure", {}).items():
        if kind == "with":
            for flag, value in items.items():
                option = "--with-" + flag
                if isinstance(value, dict):
                    yield option, DependencyPrefix(value["dependency"])
                else:
                    yield option if value is True else f"{option}={value}"
        else:
            for feature in items:
                yield f"--{kind}-{feature}"
    for key, value in build.get("defines", {}).items():
        yield f"-D{key}={'ON' if value else 'OFF'}"
    if build["system"] == "meson":
        for key, value in build.get("options", {}).items():
            yield f"-D{key}={str(value).lower()}"


def effective_plan(name, data, target, digest, patches, extra_target=""):
    system, arch = target
    config, locations, positions = compose(data, system, arch)
    package, source = config["package"], config["source"]
    build, deps = config["build"], config["dependencies"]
    req = config["requirements"]
    external = deps["external"]
    require(not {"python", "python-embed"} <= set(external), "dependencies.external: conflicting Python providers")
    require(("perl" in external) == ("perl_min" in req), "requirements.perl_min: declare together with external Perl")
    scripts = req.get("optional_interpreters", ())
    optional = {x["script"]: x["interpreter"] for x in scripts}
    require(not scripts or name == "vim" and len(optional) == len(scripts), "requirements: unexpected private script")
    declared = exports(config["exports"])
    claim_exports({}, name, export_destinations(declared))
    optional_interpreters(optional, declared)
    require_cases(name, config["tests"], locations, "disabled" in package)
    require("env" not in build or name in ("zlib", "ncurses")
            and build["env"].get("CFLAGS") == ["-fPIC"], "build.env: unsupported flag scope")
    require("make_dir" not in build or name == "gettext", "build.make_dir: unsupported directory")
    require("source_dir" not in build or name in ("zstd", "llvm"), "build.source_dir: unsupported directory")
    if name == "llvm":
        options = build.get("options", {})
        require(build.get("source_dir") == "llvm" and options.get("projects") == ENUMS["project"]
                and options.get("runtimes") == ENUMS["runtime"]
                and ("use_system_debugserver" in options) == (system == "macos"),
                "build.options: incomplete LLVM profile or debugserver policy")
    if name == "cppcheck":
        require(declared["wrappers"] == (["cppcheck"] if system == "macos" else []),
                "exports.wrappers: need macOS Cppcheck wrapper only")
    rust = {"cargo", "rustc"}
    require(not rust.intersection(deps["host"]) or rust.issubset(deps["host"]),
            "dependencies.host: Cargo and rustc must be paired")
    if name == "glib":
        require(build.get("buildtype") == "release" and build.get("default_library") == "shared",
                "build: explicit release and shared settings required")
    if name in PUBLIC_COMMANDS:
        require(set(PUBLIC_COMMANDS[name]) <= set(declared["bin"]), "exports.bin: required command missing")
    profile = build.get("profile", "default")
    native = package.get("native", build["system"] != "files")
    declaration = {
        "schema": 1, "digest": digest, **package, **deps, **declared, **req,
        "dependency_locations": positions,
        "optional_interpreters": optional, "url": source["url"], "provenance": source["provenance"],
        "patch": source.get("patches", []), "patch_digests": patches,
        "extra": [item["url"] + " " + item["sha256"] for item in source.get("extra", [])],
        "upstream": config["update"]["url"], "tag_pattern": config["update"]["pattern"],
        "config": config, "tests": config["tests"], "test_locations": locations,
        "source_dir": build.get("source_dir", ""), "options": build.get("options", {}) if name == "llvm" else {},
    }
    if "sha256" in source:
        declaration["sha256"] = source["sha256"]
    recipe = Recipe(name, build["system"], build.get("generator", ""), "" if profile == "default" else profile,
                    native, source.get("kind", "archive"), declaration, tuple(arguments(build)))
    result = plan(recipe, {"os": SYSTEMS[system], "arch": arch}, extra_target)
    providers(result, shared_tools(native, SYSTEMS[system], bool(patches)), reserved_commands(native))
    return result


PUBLIC_COMMANDS = {
    "cmake": ("cmake", "ctest", "cpack"), "cppcheck": ("cppcheck",),
    "git": ("git", "git-upload-pack", "git-receive-pack", "git-shell"),
    "llvm": ("clang", "lldb", "kervlo-clang-libc++"), "mc": ("mc", "mcedit", "mcview"),
    "ninja": ("ninja",), "repo": ("repo",), "tmux": ("tmux",), "vim": ("vim", "vimdiff"), "wget": ("wget",),
}
