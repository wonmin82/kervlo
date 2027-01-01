"""Check effective catalog inputs against current engine declarations, without imports."""

import ast
from collections import Counter
from copy import deepcopy
from functools import cache
from pathlib import Path
import os
import re
import tomllib
from urllib.parse import urlsplit


def check(condition, reason):
    if not condition:
        raise SystemExit(reason)


@cache
def tree(module):
    return ast.parse(Path("lib", module + ".py").read_bytes(), feature_version=(3, 11))


@cache
def literal(module, name):
    node, = (n for n in tree(module).body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == name)
    value = ast.literal_eval(node.value)
    if isinstance(value, dict):
        check(len(value) == len(node.value.keys), f"duplicate entry in {module}.{name}")
    return value


def regular(path):
    for parent in path.parents:
        if parent != Path("."):
            check(parent.is_dir() and not parent.is_symlink() and not parent.stat().st_mode & 0o022
                  and parent.stat().st_uid in (0, os.getuid()), f"unsafe directory {parent}")
    check(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1
          and path.stat().st_uid in (0, os.getuid()) and not path.stat().st_mode & 0o133,
          f"missing or unsafe input {path}")
    return path.read_bytes()


def effective(data, system, arch):
    def apply(target, changes):
        for key, value in changes.items():
            if key in ("arm64", "x86_64"):
                continue
            if key.startswith("append_"):
                check(key[7:] not in changes, "conflicting replacements")
                target[key[7:]] = target.get(key[7:], []) + value
            elif isinstance(value, dict):
                apply(target.setdefault(key, {}), value)
            else:
                target[key] = deepcopy(value)

    result = deepcopy(data)
    platform = result.pop("platform", {}).get(system, {})
    apply(result, platform)
    apply(result, platform.get(arch, {}))
    for section, keys in (("dependencies", ("build", "runtime", "external", "host")),
                          ("exports", ("bin", "helpers", "man", "wrappers"))):
        for key in keys:
            result.setdefault(section, {}).setdefault(key, [])
    return result


def https(url, name):
    check(isinstance(url, str) and re.fullmatch(r"https://[^\s\\#\x00-\x1f\x7f]+", url),
          f"{name}: unsafe URL")
    try:
        parts = urlsplit(url)
        valid = parts.hostname and parts.username is None and not parts.netloc.endswith(":") and parts.port in (None, 443)
    except ValueError:
        valid = False
    check(valid, f"{name}: invalid HTTPS authority")


def inputs(name, data):
    package, source, update = data["package"], data["source"], data["update"]
    version = package["version"]
    check(re.fullmatch(r"[0-9][a-zA-Z0-9._-]{0,47}", version) and "disabled" not in package,
          f"{name}: expected enabled package with valid version")
    https(source.get("provenance"), name)
    https(update.get("url"), name)
    try:
        pattern = re.compile(update["pattern"])
    except re.error:
        raise SystemExit(f"{name}: malformed update pattern") from None
    check(pattern.groups == 1, f"{name}: update pattern")
    extras = source.get("extra", [])
    for item in (source, *extras):
        https(item.get("url"), name)
        digest = item.get("sha256")
        check(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest), f"{name}: invalid SHA-256")
    check(len(extras) == literal("recipe", "AUXILIARY_ARCHIVES").get(name, 0), f"{name}: auxiliary inputs")
    patches = source.get("patches", [])
    required = literal("recipe", "PATCHES").get(name)
    check(not required or required in patches, f"{name}: required patch missing")
    for patch in patches:
        check(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.patch", patch)
              and source.get("kind") != "file", f"{name}: unsafe patch")
        regular(Path("patches", name, version, patch))


def repo_evidence(data, document):
    version = data["package"]["version"]
    url = data["source"]["url"]
    check(url == f"https://storage.googleapis.com/git-repo-downloads/repo-{version}", "Repo version mismatch")
    required = {"Package and version": f"Android Repo {version}", "Artifact": url,
                "Detached signature": url + ".asc", "Verified launcher SHA-256": data["source"]["sha256"],
                "Trusted primary fingerprint": "8BB9AD793E8E6153AF0F9A4416530D5E920F5C65"}
    # All facts must belong to one verification record, including the result.
    for block in document.split("\n\n"):
        rows = [line.strip("|").split("|") for line in block.splitlines() if line.startswith("|")]
        record = {k.strip(): v.strip(" <>`") for k, v in rows} if all(len(row) == 2 for row in rows) else {}
        if (len(record) == len(rows) and required.items() <= record.items()
                and record.get("Result", "").split(",")[0] == "PASS" and record.get("Verification time")):
            return
    raise SystemExit("missing Repo signature or checksum evidence")


def build_contract(name, data, system, arch):
    build, deps = data["build"], data["dependencies"]
    adapter = build["system"]
    generator = build.get("generator", "make" if adapter == "cmake" else "")
    profile = build.get("profile", "default")
    profile = "" if profile == "default" else profile
    adapters = literal("engine", "ADAPTERS")
    check((adapter, generator) in adapters and (adapter, generator, profile) == profiles[name],
          f"{name}: unsupported build registration")
    native = adapter != "files"
    check(data["package"].get("native", native) is native and data["source"].get("kind", "archive") ==
          ("file" if profile == "python-launcher" else "archive"), f"{name}: source or native mode")
    host, managed = adapters[adapter, generator]
    reserved = set(literal("engine", "PYTHON_COMMANDS")) | ({"cc", "c++"} if native else set())
    host_tools = set(host) | set(deps["host"]) | set(literal("engine", "PROFILE_HOST").get(profile, ()))
    if {"cargo", "rustc"}.intersection(deps["host"]):
        check(native and {"cargo", "rustc"} <= set(deps["host"]), f"{name}: Rust provider pair")
    check(not reserved.intersection(host_tools | set(deps["build"]))
          and not host_tools.intersection(deps["build"]), f"{name}: conflicting tool providers")
    check(set(managed) <= set(deps["build"]) and set(literal("engine", "PROFILE_RUNTIME").get(profile, ()))
          <= set(deps["runtime"]), f"{name}: missing adapter input")
    for role, required in literal("recipe", "INPUTS").get(name, {}).items():
        check(set(required) <= set(deps[role]), f"{name}: required {role} inputs")
    settings = literal("recipe", "BUILD_SETTINGS").get(name, {})
    for key in ("env", "source_dir", "make_dir"):
        check(build.get(key) == settings.get(key), f"{name}: unsupported {key}")
    if name in literal("recipe", "PROFILE_CONFIGURE"):
        check("configure" not in build, f"{name}: profile owns configure")
    config = build.get("configure", {})
    enabled, disabled = set(config.get("enable", [])), set(config.get("disable", []))
    selected, excluded = config.get("with", {}), set(config.get("without", []))
    check(not enabled & disabled and not excluded.intersection(selected), f"{name}: conflicting options")
    for value in selected.values():
        if isinstance(value, dict):
            check(value["dependency"] in deps["runtime"], f"{name}: missing prefix provider")
    check(set(literal("recipe", "REQUIRED_WITH").get(name, ())) <= selected.keys(), f"{name}: selectors")
    feature = literal("recipe", "REQUIRED_FEATURES").get(name)
    check(not feature or feature in enabled, f"{name}: missing feature")
    defines = build.get("defines", {})
    for key, value in literal("recipe", "OUTPUT_DEFINES").get(name, {}).items():
        check(defines.get(key) is value, f"{name}: required {key}")
    if name in literal("recipe", "SHARED_LIBRARIES"):
        check("shared" not in disabled | excluded and defines.get("BUILD_SHARED_LIBS", True) is True,
              f"{name}: shared library disabled")
    if name in literal("recipe", "STATIC_LIBRARIES"):
        check("static" not in disabled and "shared" not in enabled, f"{name}: static library disabled")
    if profile == "ncurses":
        check({"widec", "pc-files"} <= enabled and "db-install" in disabled and "normal" in selected
              and "shared" in excluded, "ncurses features")
    if profile == "openssl":
        check(literal("engine", "OPENSSL_TARGETS").get(("Linux" if system == "linux" else "Darwin", arch)),
              "missing OpenSSL target")
    if name == "glib":
        check(build.get("buildtype") == "release" and build.get("default_library") == "shared", "GLib profile")
    if name == "llvm":
        # validate_llvm compares these ordered tuples, including the OS-specific suffix.
        commands = list(literal("llvm_contract", "COMMANDS"))
        if system == "linux":
            commands.append("lldb-server")
        exports = data["exports"]
        check(data["package"]["version"] == "23.1.7" and deps["build"] == ["cmake", "ninja"]
              and deps["runtime"] == ["zlib", "zstd"], "unsupported LLVM version or input order")
        check(exports["bin"] == commands + ["kervlo-clang-libc++"]
              and not any(exports[key] for key in ("helpers", "man", "wrappers")), "LLVM public commands")
        expected = dict.fromkeys(literal("llvm_profile", "DISABLED"), False)
        expected.update(projects=list(literal("llvm_profile", "PROJECTS")),
                        runtimes=list(literal("llvm_profile", "RUNTIMES")))
        if system == "macos":
            expected["use_system_debugserver"] = True
        check(build.get("options") == expected and not any(k in build for k in ("defines", "configure", "env")),
              "LLVM profile")
    req = data.get("requirements", {})
    check(req.get("optional_interpreters", []) == literal("recipe", "PRIVATE_SCRIPTS").get(name, []),
          f"{name}: private interpreters")
    check(not {"python", "python-embed"} <= set(deps["external"])
          and ("python" not in deps["external"] or adapter == "files"), f"{name}: external Python provider")
    check(("perl" in deps["external"]) == ("perl_min" in req)
          and tuple(map(int, req.get("perl_min", "5.26.0").split("."))) >= (5, 26, 0)
          and tuple(map(int, req.get("python_min", "3.9").split("."))) >=
          literal("recipe", "PYTHON_FLOORS").get(name, (3, 9)), f"{name}: interpreter requirements")


def graph(catalog, names, *, include_tests=False):
    order = []
    active = set()

    def visit(name):
        check(name in catalog and name not in active, f"{name}: missing or cyclic dependency")
        if name in order:
            return
        active.add(name)
        deps = catalog[name]["dependencies"]
        for dep in deps["build"] + deps["runtime"]:
            visit(dep)
        if include_tests:
            for case in catalog[name].get("tests", []):
                for tool in case.get("tools", []):
                    visit(tool)
        active.remove(name)
        order.append(name)

    for name in names:
        visit(name)
    return order


def cases(name, tests):
    expected = {fixture: row[1:4] for fixture, row in contracts.items() if row[0] == name}
    check(Counter(t["fixture"] for t in tests) == Counter(expected.keys()), f"{name}: fixture coverage")
    for test in tests:
        key = test["fixture"]
        check((test["id"], test["level"], test["probe"]) == expected[key], f"{name}: case binding")
        check(tuple(test.get("tools", ())) == tools.get(key, ()), f"{name}: test tools")
        expectation = {"exit_code": 0, "stdout": outputs[key]} if key in outputs else None
        check(test.get("expect") == expectation, f"{name}: expectation")


def review(raw, system, arch):
    catalog = {name: effective(data, system, arch) for name, data in raw.items()}
    graph(catalog, catalog, include_tests=True)
    destinations = set()
    for name, data in catalog.items():
        deps, exports = data["dependencies"], data["exports"]
        check(all(len(v) == len(set(v)) for v in (*deps.values(), *exports.values()))
              and not set(deps["build"]).intersection(deps["runtime"]), f"{name}: duplicate role")
        for dep in deps["build"]:
            check(dep in catalog[dep]["exports"]["bin"] or f"bin/{dep}" in private.get(dep, ()),
                  f"{name}: missing provider for {dep}")
        for path in [*exports["man"], *("bin/" + key for key in exports["bin"] + exports["helpers"])]:
            check(path.casefold() not in destinations, f"{name}: export collision")
            destinations.add(path.casefold())
        check(set(literal("recipe", "PUBLIC_COMMANDS").get(name, ())) <= set(exports["bin"])
              and set(exports["wrappers"]) <= set(exports["bin"]), f"{name}: missing public command")
        if name == "cppcheck":
            check(exports["wrappers"] == (["cppcheck"] if system == "macos" else []), "Cppcheck wrapper")
        if name == "git":
            check(exports["man"], "Git manuals")
        if name == "mc":
            check("kervlo-mc-wrapper-path" in exports["helpers"], "MC helper")
        build_contract(name, data, system, arch)
        cases(name, data.get("tests", []))
        for case in data.get("tests", []):
            for tool in case.get("tools", []):
                check(tool in catalog[tool]["exports"]["bin"], f"{name}: invalid test provider")

    chain = graph(catalog, ["repo"])
    check(chain.index("libcurl") < chain.index("git") < chain.index("repo"), "Repo consumer order")


def check_cutover():
    worker = Path("lib/build.sh").read_text()
    check("$1 != curl-config" in worker and "check_report --vernum 081800" in worker
          and 'check_report --libs "-L$KERVLO_DEP_LIBCURL/lib -lcurl"' in worker
          and "PIPESTATUS" in worker, "Git must verify the libcurl version and shared link arguments")
    for path in [Path("bin/kervlo"), *Path("lib").rglob("*.sh")]:
        text = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("#"))
        check(not re.search(r"\b(?:describe|recipe_(?:build|prepare|finish))\b|packages/|\\0", text),
              f"legacy shell dispatch in {path}")
    for path in Path("lib").rglob("*.py"):
        tree = ast.parse(path.read_bytes())
        git_records = {loop.iter for loop in ast.walk(tree) if isinstance(loop, ast.For)
                       and path == Path("lib/dev_candidate.py") and isinstance(loop.iter, ast.Call)
                       and isinstance(loop.iter.func, ast.Attribute) and isinstance(loop.iter.func.value, ast.Subscript)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                check(not node.value.endswith(".sh") or node.value in ("build.sh", "lib/build.sh", "libexec/mc/mc-wrapper.sh"),
                      f"unexpected shell path in {path}")
                check(node.value not in ("recipe_build", "recipe_prepare", "recipe_finish", "describe"),
                      f"legacy command in {path}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split":
                check(node in git_records or not any(isinstance(arg, ast.Constant) and arg.value in ("\0", b"\0") for arg in node.args),
                      f"NUL metadata in {path}")


profiles = literal("engine", "TOML_PROFILES")
private = literal("planner", "PRIVATE_OUTPUTS")
contracts = literal("test_contracts", "CONTRACTS")
tools = literal("test_contracts", "TOOLS")
outputs = literal("test_contracts", "EXPECTED")
raw = {p.stem: tomllib.loads(regular(p).decode("utf-8")) for p in Path("packages").glob("*.toml")}
check(raw.keys() == profiles.keys(), "catalog and engine profiles disagree")
for name, data in raw.items():
    inputs(name, data)
repo_evidence(raw["repo"], Path("docs/packages.md").read_text())
for system in ("macos", "linux"):
    for arch in ("arm64", "x86_64"):
        review(raw, system, arch)
check_cutover()
print("N05 effective catalog inputs, profiles and dependencies passed")
