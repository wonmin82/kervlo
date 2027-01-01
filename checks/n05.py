"""Compare the integrated catalog to the immutable pre-migration sources.

Run alongside n01..n04 (schema, execution gates and registered fixtures).
No Kervlo imports, execution or shell expansion. Requires local Git history.
"""

import ast
from collections import Counter
from copy import deepcopy
from functools import cache
from pathlib import Path
import re
import shlex
import subprocess
import tomllib


BASE = "94a6654aeff01f17f97f8fc121115badf8df7c9b"
GROUPS = (
    ("expat libevent libffi pcre2 pkgconf tmux utf8proc", 7, 7),
    ("libssh2 wget zstd glib ncurses zlib gettext", 7, 9),
    ("cppcheck meson repo lua openssl ninja cmake", 7, 8),
    ("libcurl git mc vim", 4, 8),
    ("llvm", 2, 6),
)


def check(condition, reason):
    if not condition:
        raise SystemExit(reason)


@cache
def original(path):
    return subprocess.check_output(["git", "--no-replace-objects", "cat-file", "blob", f"{BASE}:{path}"])


@cache
def tree(module):
    return ast.parse(Path("lib", module + ".py").read_bytes(), feature_version=(3, 11))


def literal(module, name):
    node, = (n for n in tree(module).body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == name)
    return ast.literal_eval(node.value)


def regular(path):
    check(path.resolve(strict=True) == Path.cwd() / path and path.is_file()
          and path.stat().st_nlink == 1 and not path.stat().st_mode & 0o133, f"unsafe input {path}")
    return path.read_bytes()


def read_catalog():
    names = [name for group, _, _ in GROUPS for name in group.split()]
    check(len(names) == len(set(names)) == 26, "invalid review groups")
    expected = {Path("packages", name + ".toml") for name in names}
    check(set(Path("packages").iterdir()) == expected, "partial, duplicate or mixed catalog")
    return {name: tomllib.loads(regular(Path("packages", name + ".toml")).decode("utf-8")) for name in names}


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


def array(text, name):
    # Literal assignments in these exact blobs. No expansions, function calls or shell evaluation.
    match = re.search(r"^ *" + name + r"=\(([^)]*)\)", text, re.M)
    return shlex.split(match[1]) if match else []


def metadata(name, data, system, text):
    fields = {key: value.strip("'") for key, value in re.findall(r"^(\w+)=([^\n(].*)$", text, re.M)}
    package, source = data["package"], data["source"]
    check("disabled" not in package and package["version"] == fields["version"], f"{name}: package")
    check(all(source[k] == fields[k] for k in ("url", "sha256", "provenance")), f"{name}: source pin")
    check(data["update"] == {"url": fields["upstream"], "pattern": fields["tag_pattern"]}
          and re.compile(data["update"]["pattern"]).groups == 1, f"{name}: update")
    check(source.get("kind", "archive") == ("file" if fields["adapter"] == "script" else "archive")
          and package.get("native", data["build"]["system"] != "files") is
          (fields["adapter"] != "script" and fields.get("native") != "no"), f"{name}: source and native mode")
    check([item["url"] + " " + item["sha256"] for item in source.get("extra", [])] == array(text, "extra"),
          f"{name}: auxiliary inputs")
    check(source.get("patches", []) == array(text, "patch"), f"{name}: ordered patches")
    for patch in source.get("patches", []):
        path = Path("patches", name, package["version"], patch)
        check(regular(path) == original(path), f"{name}: patch bytes")
    for role, values in data["dependencies"].items():
        check(values == array(text, role), f"{name}: {role} dependency order")
    requirements = data.get("requirements", {})
    check(all(requirements.get(k) == fields.get(k) for k in ("python_min", "perl_min"))
          and [v["script"] + ":" + v["interpreter"] for v in requirements.get("optional_interpreters", [])]
          == array(text, "optional_interpreters"), f"{name}: interpreter contract")
    for key, values in data["exports"].items():
        expected = array(text, key)
        if key == "bin" and name == "llvm":
            linux, driver = re.findall(r"^ *bin\+=\(([^)]+)\)", text, re.M)
            expected.extend(linux.split() if system == "linux" else ["lldb"])
            expected.append(driver)
        if key == "wrappers" and name == "cppcheck" and system == "linux":
            expected = []
        check(values == expected, f"{name}: {key} exports")
    return fields["adapter"]


def configure_flags(build):
    for kind, entries in build.get("configure", {}).items():
        if kind != "with":
            yield from ("--" + kind + "-" + value for value in entries)
            continue
        for key, value in entries.items():
            if isinstance(value, dict):
                value = "$KERVLO_DEP_" + value["dependency"].upper()
            yield "--with-" + key + ("" if value is True else "=" + value)


def build_contract(name, build, system, adapter, text):
    default = {"gettext": "autotools", "glib": "meson", "zstd": "cmake"}.get(name, adapter)
    profile = build.get("profile", "default")
    combo = (build["system"], build.get("generator", "make" if build["system"] == "cmake" else ""),
             "" if profile == "default" else profile)
    generator = {"cmake": "make", "meson": "ninja"}.get(default, "")
    check(combo == profiles.get(name, (default, generator, "")), f"{name}: build registration")
    if name == "openssl":
        targets = {(os, arch): value for os, arch, value in re.findall(
            r"(Darwin|Linux):(arm64|x86_64)\) target=([\w-]+)", text)}
        check(len(targets) == 4 and targets == literal("engine", "OPENSSL_TARGETS"), "OpenSSL targets")
    check(build.get("env") == ({"CFLAGS": ["-fPIC"]} if name in ("zlib", "ncurses") else None),
          f"{name}: compiler flags")
    if name in ("vim", "zlib"):
        check("configure" not in build, f"{name}: profile-owned configure")
    check(build.get("source_dir") == {"zstd": "build/cmake", "llvm": "llvm"}.get(name)
          and build.get("make_dir") == ("gettext-runtime" if name == "gettext" else None),
          f"{name}: build directories")
    if name == "llvm":
        expected = dict.fromkeys(literal("llvm_profile", "DISABLED"), False)
        expected.update(projects=list(literal("llvm_profile", "PROJECTS")),
                        runtimes=list(literal("llvm_profile", "RUNTIMES")))
        if system == "macos":
            expected["use_system_debugserver"] = True
        check(build["options"] == expected, "llvm: N02 options")
    elif name == "glib":
        flags = [f"-D{k}={str(v).lower()}" for k, v in build["options"].items()]
        check(flags == re.findall(r"-D[\w-]+=\w+", text) and build["buildtype"] == "release"
              and build["default_library"] == "shared", "glib: Meson settings")
    elif build["system"] == "cmake":
        flags = [f"-D{k}={'ON' if v else 'OFF'}" for k, v in build["defines"].items()]
        expected = re.findall(r"-D\w+=\w+", text) if name == "zstd" else array(text, "cmake_args")
        check(flags == expected, f"{name}: CMake settings")
    elif build["system"] == "autotools":
        # Vim's entire argument set and libcurl's first three exact provider paths are profile-owned.
        expected = [] if name == "vim" else array(text, "configure_args")
        if name == "gettext":
            expected = re.findall(r"--(?:disable|without)-[\w-]+", text)
        if name == "libcurl":
            check(expected[:3] == ["--with-" + k + "=$KERVLO_DEP_" + k.upper()
                                   for k in ("openssl", "zlib", "zstd")], "libcurl: profile boundary")
            expected = expected[3:]
        # Keep the first occurrence of each option group and the order within it.
        groups = {}
        for flag in expected:
            groups.setdefault(flag[2:].split("-", 1)[0], []).append(flag)
        check(list(configure_flags(build)) == [v for group in groups.values() for v in group],
              f"{name}: configure flags")


def graph(catalog, names):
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
    return Counter(t["level"] for t in tests)


def review(raw, system, arch):
    catalog = {name: effective(data, system, arch) for name, data in raw.items()}
    totals = Counter()
    destinations = set()
    for group, functional, additional in GROUPS:
        levels = Counter()
        for name in group.split():
            data = catalog[name]
            text = original(f"packages/{name}.sh").decode("utf-8")
            adapter = metadata(name, data, system, text)
            build_contract(name, data["build"], system, adapter, text)
            exports = data["exports"]
            paths = [f"bin/{key}" for key in exports["bin"] + exports["helpers"]] + exports["man"]
            for path in paths:
                check(path.casefold() not in destinations, f"{name}: export collision")
                destinations.add(path.casefold())
            deps = data["dependencies"]
            for dep in deps["build"]:
                check(dep in catalog[dep]["exports"]["bin"] or f"bin/{dep}" in private.get(dep, ()),
                      f"{name}: missing provider for {dep}")
            check(data.get("tests") == raw[name].get("tests"), f"{name}: expected common cases")
            levels.update(cases(name, data.get("tests", [])))
            totals.update(packages=1, public=bool(paths), build=len(deps["build"]), runtime=len(deps["runtime"]),
                          patches=len(data["source"].get("patches", [])))
        check(levels == {"functional": functional, "acceptance": additional}, f"wrong case totals for {group}")
        totals.update(levels)
    check(totals == dict(packages=26, public=10, build=17, runtime=30, patches=2, functional=27, acceptance=38),
          f"catalog totals: {totals}")
    check(len(graph(catalog, catalog)) == len(catalog), "incomplete graph")
    check(graph(catalog, ["llvm"]) == ["openssl", "cmake", "ninja", "zlib", "zstd", "llvm"], "LLVM plan")
    minimum, = (node for node in tree("dev_smoke").body if isinstance(node, ast.FunctionDef)
                and node.name == "minimum_plan_bytes")
    names, = (node.value for node in minimum.body if isinstance(node, ast.Assign)
              and ast.unparse(node.targets[0]) == "names")
    required = [item.value for item in names.elts if isinstance(item, ast.Constant)]
    check(required == graph(catalog, ["llvm"])[-5:] and len(catalog) == 26, "smoke plan names")
    chain = graph(catalog, ["repo"])
    check(chain.index("libcurl") < chain.index("git") < chain.index("repo"), "Repo consumer order")
    auxiliary = [tool for d in catalog.values() for case in d["tests"] for tool in case.get("tools", [])]
    check(graph(catalog, ["meson"]) == ["meson"] and graph(catalog, auxiliary) == ["ninja"], "test-only plan")
    return totals


def check_cutover():
    worker = Path("lib/build.sh").read_text()
    check("$1 != curl-config" in worker and "check_report --vernum 081800" in worker
          and 'check_report --libs "-L$KERVLO_DEP_LIBCURL/lib -lcurl"' in worker
          and 'result=("${PIPESTATUS[@]}")' in worker,
          "Git must verify the libcurl version and shared link arguments")
    for path in [Path("bin/kervlo"), *Path("lib").rglob("*.sh")]:
        text = path.read_text()
        check(not re.search(r"\b(?:describe|recipe_(?:build|prepare|finish))\b|packages/|\\0", text),
              f"legacy shell dispatch in {path}")
    for path in Path("lib").rglob("*.py"):
        tree = ast.parse(path.read_bytes())
        git_records = None
        if path == Path("lib/dev_candidate.py"):
            listing, = (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "listing")
            # Only the top-level loop over Git's z-terminated tree records may split on NUL.
            loop, = (n for n in listing.body if isinstance(n, ast.For))
            git_records = loop.iter
            check(ast.dump(git_records) == ast.dump(ast.parse(r'output[:-1].split(b"\0")', mode="eval").body),
                  "wrong Git tree record boundary")
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                check(not node.value.endswith(".sh") or node.value in ("build.sh", "lib/build.sh", "libexec/mc/mc-wrapper.sh"),
                      f"unexpected shell path in {path}")
                check(node.value not in ("recipe_build", "recipe_prepare", "recipe_finish", "describe"),
                      f"legacy command in {path}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split":
                check(node is git_records or not any(isinstance(arg, ast.Constant) and arg.value in ("\0", b"\0") for arg in node.args),
                      f"NUL metadata in {path}")


profiles = literal("engine", "TOML_PROFILES")
private = literal("planner", "PRIVATE_OUTPUTS")
contracts = literal("test_contracts", "CONTRACTS")
tools = literal("test_contracts", "TOOLS")
outputs = literal("test_contracts", "EXPECTED")
raw = read_catalog()
record = Path("docs/packages.md").read_text().split("### Repo 2.65 maintainer verification record")[1].split("\n##")[0]
source = raw["repo"]["source"]
check(all(token in record for token in (source["url"], source["url"] + ".asc", source["sha256"],
                                        "8BB9AD793E8E6153AF0F9A4416530D5E920F5C65", "PASS, three valid signatures")),
      "missing Repo maintainer evidence")
totals = Counter()
for system in ("macos", "linux"):
    for arch in ("arm64", "x86_64"):
        counts = review(raw, system, arch)
        totals.update(counts)
        print(system, arch, dict(counts))
print("N05 effective declarations", totals["packages"], "planned cases", totals["functional"] + totals["acceptance"])


def reject(name, path, value, reason):
    changed = deepcopy(raw)
    target = changed[name]
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    try:
        review(changed, "linux", "arm64")
    except SystemExit as error:
        check(error.code == f"{name}: {reason}", f"unexpected rejection for {name}: {error.code}")
    else:
        raise SystemExit(f"accepted {name} mutation: {path}")


reject("tmux", ("source", "sha256"), "0" * 64, "source pin")
reject("git", ("dependencies", "runtime"), list(reversed(raw["git"]["dependencies"]["runtime"])),
       "runtime dependency order")
reject("llvm", ("platform", "linux", "arm64"), {"exports": {"bin": []}}, "bin exports")
reject("llvm", ("tests", -1, "level"), "functional", "case binding")
reject("meson", ("tests", 1, "tools"), [], "test tools")
reject("zlib", ("tests", 0, "expect", "stdout"), "roundtrip-ok", "expectation")
reject("ncurses", ("build", "env", "CFLAGS"), [], "compiler flags")
reject("pcre2", ("build", "configure", "enable"), ["shared"], "configure flags")
reject("repo", ("tests",), raw["repo"]["tests"][:1], "fixture coverage")
reject("vim", ("tests", 1, "id"), "edit", "case binding")
reject("libevent", ("build", "env"), {}, "compiler flags")
for package in ("vim", "zlib"):
    reject(package, ("build", "configure"), {}, "profile-owned configure")
explicit = deepcopy(raw)
explicit["expat"]["build"]["profile"] = "default"
review(explicit, "linux", "arm64")
guide = Path("docs/packages.md").read_text().split("### Optional interpreter declarations")[1].split("\n##")[0]
check("optional_interpreters=(" not in guide and tomllib.loads(guide.split("```toml")[1].split("```")[0])
      == {"requirements": raw["vim"]["requirements"]}, "Vim optional interpreter example")
recovery = Path("docs/usage.md").read_text().split("### Recover a damaged activation profile")[1]
check(".kervlo-generation" in recovery and "kervlo store 1\\n" in recovery and
      "under the lock and before every move" in recovery, "recovery must verify the generation")
evidence = ast.parse(Path("checks/toml_versions.py").read_bytes())
calls = [node for node in ast.walk(evidence) if isinstance(node, ast.Call)
         and ast.unparse(node.func) == "subprocess.check_output"]
check(len(calls) == 1 and ast.unparse(calls[0].args[0]) == "['git', '--no-replace-objects', *args]",
      "parser evidence must read original Git objects")
for module, method, tokens in (
    ("adapters", "operation_path", ("context.paths.image", "('cmake', 'meson')", "context.paths.output",
                                    "command.cwd / command.argv[2]", "return command.cwd")),
    ("kervlo", "run_stage", ("location = operation_path(context, command)", "output={location}",
                             "self.failure.checkpoint(command.operation, location, environment)")),
):
    func, = (n for n in ast.walk(tree(module)) if isinstance(n, ast.FunctionDef) and n.name == method)
    check(all(token in ast.unparse(func) for token in tokens), f"{method}: incorrect diagnostic path")
check_cutover()
print("N05 source comparisons and catalog mutations passed")
