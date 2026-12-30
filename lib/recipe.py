"""TOML 1.0 declarations, closed structural checks and platform composition."""

from copy import deepcopy
import re
import tomllib
import unicodedata

from engine import DependencyPrefix, Recipe, plan, python_launcher, providers, reserved_commands, shared_tools
from recipe_fields import ADAPTER_FIELDS, ENUMS, PATTERNS, TABLES
from source import https
from store import claim_exports, export_destinations, exports, optional_interpreters, require
from test_contracts import FIXTURES, require_cases


SYSTEMS = {"macos": "Darwin", "linux": "Linux"}
ARCHES = ("arm64", "x86_64")
TARGETS = tuple((system, arch) for system in SYSTEMS for arch in ARCHES)


def public_system(adapter):
    return "cmake" if adapter == "llvm" else adapter


def fields(adapter, registry):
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
    return tables, {**ENUMS, "profile": profiles, "system": [public_system(adapter)], "fixture": registry}


def check_keys(value, allowed, location):
    for key in value:
        if key.endswith("!") or (key not in allowed and key + "!" not in allowed):
            field = key if re.fullmatch(r"[A-Za-z0-9_-]{1,32}", key) else ascii(key[:32])
            suffix = "..." if len(key) > 32 else ""
            raise ValueError(f"{location}.{field}{suffix}: unknown field")


def structure(value, kind, location, tables, enums, origins=None):
    def check(valid, reason):
        require(valid, f"{location}: {reason}")

    if kind.endswith("[]"):
        check(type(value) is list, "array required")
        seen = {}
        positions = (origins or {}).get(location)
        for i, item in enumerate(value):
            structure(item, kind[:-2], f"{location}[{i}]", tables, enums)
            if kind != "case[]":
                key = tuple(sorted(item.items())) if type(item) is dict else item
                here = positions[i] if positions else f"{location}[{i}]"
                check(key not in seen, f"{here} duplicates {seen.get(key)}")
                seen[key] = here
    elif kind in tables:
        check(type(value) is dict, "table required")
        if kind == "expect":
            check(value, "empty expectation")
        allowed = tables[kind]
        check_keys(value, allowed, location)
        for key in allowed:
            if key.endswith("!"):
                check(key[:-1] in value, f"missing {key[:-1]}")
        for key, item in value.items():
            sub = allowed.get(key) or allowed.get(key + "!")
            if key.startswith("append_"):
                check(key[7:] not in value, f"{key} conflicts with replacement")
            structure(item, sub, f"{location}.{key}", tables, enums, origins)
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


def decode(raw, registry=FIXTURES):
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        where = re.search(r"at (?:line [0-9]+, column [0-9]+|end of document)", str(error))
        raise ValueError("invalid UTF-8 TOML " + (where[0] if where else "")) from None
    check_keys(data, TABLES["recipe"], "recipe")
    package = data.get("package")
    if isinstance(package, dict) and "disabled" in package:
        reason = package["disabled"]
        require(type(reason) is str and reason.strip() not in ("", "available")
                and not any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in reason),
                "package.disabled: expected a single nonblank line other than available")
    build = data.get("build")
    require(type(build) is dict, "build: table required")
    # Before selection, only reject fields unknown to every adapter.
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
    if adapter == "llvm":
        require("use_system_debugserver" in data.get("platform", {}).get("macos", {}).get(
            "build", {}).get("options", {}), "platform.macos.build.options.use_system_debugserver required")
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


def array_sources(layers):
    """Map each effective array index to its original table and operation."""
    origins = {}

    def record(layer, prefix, destination):
        for key, value in layer.items():
            if key == "platform" or key in ARCHES:
                continue
            field = destination + "." + key.removeprefix("append_")
            if isinstance(value, list):
                if not key.startswith("append_"):
                    origins[field] = []
                origins.setdefault(field, []).extend(f"{prefix}{key}[{i}]" for i in range(len(value)))
            elif isinstance(value, dict):
                record(value, prefix + key + ".", field)

    for prefix, layer in layers:
        record(layer, prefix, "effective")
    return origins


def compose(data, system, arch, registry):
    result = deepcopy({k: v for k, v in data.items() if k != "platform"})
    os = data.get("platform", {}).get(system, {})
    layers = ((f"platform.{system}.", os), (f"platform.{system}.{arch}.", os.get(arch, {})))
    for _, layer in layers:
        merge(result, layer)
    for table in ("dependencies", "exports"):
        for key in TABLES[table]:
            result.setdefault(table, {}).setdefault(key, [])
    result.setdefault("requirements", {})
    result.setdefault("tests", [])
    origins = array_sources((("", data), *layers))
    tests = origins.get("effective.tests", [])
    positions = {role: origins.get(f"effective.dependencies.{role}", []) for role in result["dependencies"]}
    seen = {}
    for role, entries in result["dependencies"].items():
        for i, name in enumerate(entries):
            key = ("managed" if role in ("build", "runtime") else role, name)
            location = positions[role][i]
            require(key not in seen, f"{location} duplicates {seen.get(key)} ({name})")
            seen[key] = location
    structure(result, "recipe", "effective", *effective_fields(result["build"], system, registry), origins)
    return result, tests, positions


def effective_fields(build, system, registry):
    if build.get("profile") == "llvm-bootstrap":
        tables, enums = fields("llvm", registry)
        if system == "macos":
            tables["llvm"] = {**TABLES["llvm"], "use_system_debugserver!": "true"}
        return tables, enums
    return fields(build["system"], registry)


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


def effective_plan(name, data, target, digest, patches, extra_target="", registry=FIXTURES):
    system, arch = target
    config, locations, positions = compose(data, system, arch, registry)
    package, source = config["package"], config["source"]
    build, deps = config["build"], config["dependencies"]
    for role in ("build", "runtime"):
        if name in deps[role]:
            where = positions[role][deps[role].index(name)]
            raise ValueError(f"{where}: dependency cycle {name} -> {name}")
    validate_inputs(name, config)
    validate_registered(name, config, system)
    req = config["requirements"]
    external = deps["external"]
    require(not {"python", "python-embed"} <= set(external), "dependencies.external: conflicting Python providers")
    require(("perl" in external) == ("perl_min" in req), "requirements.perl_min: declare together with external Perl")
    scripts = req.get("optional_interpreters", ())
    optional = {x["script"]: x["interpreter"] for x in scripts}
    require(len(optional) == len(scripts), "requirements: unexpected private script")
    declared = exports(config["exports"])
    claim_exports({}, name, export_destinations(declared))
    optional_interpreters(optional, declared)
    require_cases(name, config["tests"], locations, "disabled" in package, registry)
    rust = {"cargo", "rustc"}
    native = package.get("native", build["system"] != "files")
    if rust.intersection(deps["host"]):
        require(native, "dependencies.host: Rust tools require native inspection")
        require(rust.issubset(deps["host"]), "dependencies.host: Cargo and rustc must be paired")
    if name in PUBLIC_COMMANDS:
        require(set(PUBLIC_COMMANDS[name]) <= set(declared["bin"]), "exports.bin: required command missing")
    profile = build.get("profile", "default")
    declaration = {
        "schema": 1, "digest": digest, **package, **deps, **declared, **req,
        "dependency_locations": positions,
        "optional_interpreters": optional, "url": source["url"], "provenance": source["provenance"],
        "patch": source.get("patches", []), "patch_digests": patches,
        "extra": [item["url"] + " " + item["sha256"] for item in source.get("extra", [])],
        "upstream": config["update"]["url"], "tag_pattern": config["update"]["pattern"],
        "config": config, "tests": config["tests"], "test_locations": locations,
        "source_dir": build.get("source_dir", ""), "options": build.get("options", {}) if profile == "llvm-bootstrap" else {},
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

# Required inputs to registered operations, in addition to adapter and
# profile tools resolved in engine.plan. Applies to disabled entries too.
INPUTS = {
    "git": {"host": ("perl", "cargo", "rustc"), "external": ("perl",), "build": ("pkgconf",),
            "runtime": ("libcurl", "expat", "zlib", "pcre2", "openssl")},
    "cppcheck": {"runtime": ("pcre2",)},
    "meson": {"external": ("python",)},
    "repo": {"external": ("python",)},
    "vim": {"host": ("perl",), "external": ("python-embed",), "build": ("pkgconf",), "runtime": ("ncurses", "lua")},
    "mc": {"host": ("perl",), "build": ("pkgconf",), "runtime": ("glib", "ncurses", "libssh2")},
    "libcurl": {"host": ("perl",), "build": ("pkgconf",), "runtime": ("openssl", "zlib", "zstd")},
    "libssh2": {"build": ("pkgconf",), "runtime": ("openssl", "zlib")},
    "glib": {"build": ("pkgconf",), "runtime": ("pcre2", "libffi", "zlib", "gettext")},
    "ncurses": {"build": ("pkgconf",)},
    "tmux": {"host": ("bison",), "build": ("pkgconf",), "runtime": ("libevent", "ncurses", "utf8proc")},
    "wget": {"host": ("perl", "pod2man"), "build": ("pkgconf",), "runtime": ("openssl", "zlib", "pcre2")},
    "llvm": {"runtime": ("zlib", "zstd")},
}


# Reviewed against Git's curl-config version and shared link contract.
DEPENDENCY_VERSIONS = {"git": {"libcurl": "8.24.0"}}

SHARED_LIBRARIES = {
    "expat": "expat", "libevent": "event", "libffi": "ffi", "pcre2": "pcre2-8",
    "utf8proc": "utf8proc", "libssh2": "ssh2", "glib": "glib-2.0", "libcurl": "curl",
}


# Options which determine the promised private installation outputs.
OUTPUT_DEFINES = {
    "cppcheck": {"HAVE_RULES": True, "BUILD_CLI": True},
    "expat": {"EXPAT_SHARED_LIBS": True},
    "utf8proc": {"BUILD_SHARED_LIBS": True},
    "zstd": {"ZSTD_BUILD_STATIC": True, "ZSTD_BUILD_SHARED": False, "CMAKE_POSITION_INDEPENDENT_CODE": True},
}
# Values and direct dependency references are constrained by the typed with table.
REQUIRED_WITH = {
    "wget": ("ssl", "libssl-prefix"),
    "libssh2": ("crypto", "libssl-prefix", "libz", "libz-prefix"),
    "mc": ("screen", "search-engine"),
}
REQUIRED_FEATURES = {"pcre2": "jit", "mc": "vfs-sftp", "tmux": "utf8proc"}
STATIC_LIBRARIES = ("ncurses", "zlib", "pkgconf")


def validate_outputs(name, build):
    defines = build.get("defines", {})
    for option, expected in OUTPUT_DEFINES.get(name, {}).items():
        require(defines.get(option) is expected, f"build.defines.{option}: required value is {expected}")
    configure = build.get("configure", {})
    disabled = configure.get("disable", ())
    for option in REQUIRED_WITH.get(name, ()):
        require(option in configure.get("with", {}) and option not in configure.get("without", ()),
                f"build.configure.with.{option}: required by {name}")
    feature = REQUIRED_FEATURES.get(name)
    if feature:
        require(feature in configure.get("enable", ()) and feature not in disabled,
                f"build.configure.enable: {name} requires {feature}")
    if name in SHARED_LIBRARIES:
        require("shared" not in disabled and "shared" not in configure.get("without", ())
                and defines.get("BUILD_SHARED_LIBS", True) is True,
                "build: required shared library disabled")
    if name in STATIC_LIBRARIES:
        require("static" not in disabled and "shared" not in configure.get("enable", ()),
                "build: incompatible with static library policy")


def validate_inputs(name, config):
    source = config["source"]
    require(source.get("kind") != "file" or not source.get("patches"),
            "source.patches: single-file sources cannot be patched")
    validate_outputs(name, config["build"])
    deps = config["dependencies"]
    for role, names in INPUTS.get(name, {}).items():
        for item in names:
            require(item in deps[role], f"dependencies.{role}: missing {item}")
    requirements = config["requirements"]
    if "python" in deps["external"]:
        python_launcher(name, config["build"].get("profile", "default"))
    if "perl" in deps["external"]:
        require("perl_min" in requirements, "requirements.perl_min missing")
        minimum = tuple(map(int, requirements["perl_min"].split(".")))
        require(minimum >= (5, 26, 0), "requirements.perl_min: need at least 5.26.0")
    if name in PYTHON_FLOORS or "python_min" in requirements:
        minimum = tuple(map(int, requirements.get("python_min", "3.9").split(".")))
        floor = PYTHON_FLOORS.get(name, (3, 9))
        require(minimum >= floor, f"requirements.python_min: need at least 3.{floor[1]}")


def git_manuals(config, system):
    require(config["exports"]["man"], "exports.man: Git manuals required")
    require(config["source"].get("extra"), "source.extra[0]: Git manuals require an auxiliary archive")


def mc_helper(config, system):
    require("kervlo-mc-wrapper-path" in config["exports"]["helpers"], "exports.helpers: missing MC helper")


def cppcheck_wrapper(config, system):
    require(config["exports"]["wrappers"] == (["cppcheck"] if system == "macos" else []),
            "exports.wrappers: need macOS Cppcheck wrapper only")


def llvm_settings(config, system):
    options = config["build"].get("options", {})
    require(options.get("projects") == ENUMS["project"] and options.get("runtimes") == ENUMS["runtime"]
            and ("use_system_debugserver" in options) == (system == "macos"),
            "build.options: incomplete LLVM profile or debugserver policy")


def glib_settings(config, system):
    build = config["build"]
    require(build.get("buildtype") == "release" and build.get("default_library") == "shared",
            "build: explicit release and shared settings required")


PYTHON_FLOORS = {"meson": (3, 10)}
AUXILIARY_ARCHIVES = {"git": 1}
PATCHES = {"git": "cargo-worker.patch", "ninja": "bootstrap-jobs.patch"}
PROFILE_CONFIGURE = {"vim", "zlib"}
PRIVATE_SCRIPTS = {"vim": [{"script": "share/vim/vim92/tools/vim132", "interpreter": "/bin/csh"}]}
BUILD_SETTINGS = {
    "zlib": {"env": {"CFLAGS": ["-fPIC"]}},
    "ncurses": {"env": {"CFLAGS": ["-fPIC"]}},
    "gettext": {"make_dir": "gettext-runtime"},
    "zstd": {"source_dir": "build/cmake"},
    "llvm": {"source_dir": "llvm"},
}
VALIDATORS = {"git": git_manuals, "mc": mc_helper, "cppcheck": cppcheck_wrapper,
              "llvm": llvm_settings, "glib": glib_settings}


def validate_registered(name, config, system):
    build = config["build"]
    expected = BUILD_SETTINGS.get(name, {})
    for field in ("env", "source_dir", "make_dir"):
        require(build.get(field) == expected.get(field), f"build.{field}: missing or unsupported setting")
    if name in PROFILE_CONFIGURE:
        require("configure" not in build, "build.configure: owned by profile")
    require(config["requirements"].get("optional_interpreters", []) == PRIVATE_SCRIPTS.get(name, []),
            "requirements.optional_interpreters: missing or unsupported private script")
    patch = PATCHES.get(name)
    if patch:
        require(patch in config["source"].get("patches", ()), f"source.patches: missing {patch}")
    validator = VALIDATORS.get(name)
    require(len(config["source"].get("extra", ())) == AUXILIARY_ARCHIVES.get(name, 0),
            "source.extra: incorrect auxiliary archive count")
    if validator:
        validator(config, system)
