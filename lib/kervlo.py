"""Kervlo command dispatch and build planning."""

import argparse
import contextlib
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import sysconfig
import tarfile
from pathlib import Path

from audit import (LLVM_TARGET_READELF, READELF_REQUIRED, Audit, check_readelf, llvm_target_audit, output,
                   readelf_common, readelf_missing, readelf_tool)
from build_diagnostics import ERRORS as DIAGNOSTIC_ERRORS, FailureDiagnostics, redact
from build_test import run_build_test
from gcc_tools import gcc_development
from host_tools import (SYSTEM_PATH, capture_runtime, host_directory, host_file, perl_version, probe, python_library,
                        runtime_context, verify_external)
from removal import PRIVATE_NOTICE, clean, exact_build, release_history, remove_installations
from resources import DEFAULT_LINK_JOBS, MAX_JOBS, Parallelism, detect_resources, parallelism, print_parallelism
from rust_tools import RUST_TOOLS, check_cargo_config, rust_toolchain
from source import archive, digest, engine_digests, extract, https, metadata, patch_path
from store import (
    ID, NAME, RECORD, VERSION, CommonError, Store, checked, confined, directory, exists,
    exports, external_requirements, identity_hash, inventory, matches, mode_safe_home, optional_interpreters,
    public_paths, ref, require, token, write_data, managed_root,
)


ROOT = Path(__file__).resolve().parent.parent
INSTALL_TOOLS = {"bash", "cat", "chmod", "cp", "install", "mkdir", "sh"}
NATIVE_BUILD_TOOLS = set("""
awk basename bzip2 cksum cmp comm cut date dd diff dirname echo env expr false
file find getconf grep gzip head hostname id ln ls mktemp mv od paste printf pwd
readlink rm rmdir sed sleep sort stat strip tail tar tee test touch tr true uname uniq wc whoami xargs
""".split())
PYTHON_COMMANDS = ("python", "python3")
MAKE_ADAPTERS = {"make", "autotools", "cmake"}
EXPORT_FIELDS = ("bin", "man", "helpers", "wrappers")
RECIPE_FIELDS = {"version", "url", "sha256", "adapter", "upstream", "tag_pattern",
                 "disabled", "python_min", "perl_min", "native", "provenance"}
RECIPE_LISTS = {"build", "runtime", "external", "optional_interpreters", "host",
                "bin", "man", "helpers", "wrappers", "patch", "extra"}
SHELLS = ("sh", "bash", "zsh")
# Evaluated by the caller's shell. It prepends each public path only when no component equals it exactly.
# `test` string equality and prefix/suffix removal stay case-sensitive under Bash nocasematch, unlike `case`.
# Pattern operands hold the path unquoted so the leading `*` remains a wildcard; shellenv() rejects any
# path character that is special in POSIX, Bash or Zsh patterns.
SHELLENV = """\
if [ -z "${{PATH-}}" ] || {{
    [ "$PATH" != {path} ] &&
    [ "$PATH" = "${{PATH#{path_pattern}:}}" ] &&
    [ "$PATH" = "${{PATH%:{path_pattern}}}" ] &&
    [ "$PATH" = "${{PATH#*:{path_pattern}:}}" ]
}}; then
    PATH={path}${{PATH:+":$PATH"}}
fi

if [ -z "${{MANPATH-}}" ] || {{
    [ "$MANPATH" != {manual} ] &&
    [ "$MANPATH" = "${{MANPATH#{manual_pattern}:}}" ] &&
    [ "$MANPATH" = "${{MANPATH%:{manual_pattern}}}" ] &&
    [ "$MANPATH" = "${{MANPATH#*:{manual_pattern}:}}" ]
}}; then
    MANPATH={manual_prefix}"${{MANPATH-}}"
fi

export PATH MANPATH
"""


def system_tool(name):
    path = shutil.which(name, path=SYSTEM_PATH)
    if path is None:
        raise CommonError(f"missing host tool {name}; provision it on the system PATH")
    try:
        host_file(Path(path), executable=True)
    except (OSError, ValueError) as error:
        raise CommonError(f"host tool check failed for {name} at {path}: {error}") from error
    return path


def host_platform():
    os_name = platform.system()
    arch = {"aarch64": "arm64"}.get(platform.machine(), platform.machine())
    require(os_name in ("Darwin", "Linux") and arch in ("arm64", "x86_64"),
            f"unsupported host: {os_name} {arch}")
    if os_name == "Darwin" and arch == "x86_64":
        translated = subprocess.run(["/usr/sbin/sysctl", "-in", "sysctl.proc_translated"],
                                    capture_output=True, text=True, check=False)
        require(translated.stdout.strip() != "1", "Rosetta is active; use a native ARM64 shell")
    return {"os": os_name, "arch": arch}


def toolchain(host, *, fingerprint=True, timeout=None, env=None):
    def inspect(*command):
        return subprocess.check_output(command, text=True, encoding="utf-8", errors="replace",
                                       timeout=timeout, env=env).strip()

    if host["os"] == "Darwin":
        xcrun = system_tool("xcrun")
        tools = {name: inspect(xcrun, "--sdk", "macosx", "--find", tool)
                 for name, tool in (("cc", "clang"), ("cxx", "clang++"), ("ld", "ld"),
                                    ("ar", "ar"), ("ranlib", "ranlib"), ("nm", "nm"))}
        sdk = inspect(xcrun, "--sdk", "macosx", "--show-sdk-path")
        sdk_version = inspect(xcrun, "--sdk", "macosx", "--show-sdk-version")
        require((Path(sdk) / "usr" / "include" / "stdio.h").is_file(), f"incomplete Apple SDK: {sdk}")
        abi = "Apple SDK libc++ and libSystem"
    else:
        tools = {key: system_tool(name) for key, name in
                 (("cc", "gcc"), ("cxx", "g++"), ("ld", "ld"),
                  ("ar", "ar"), ("ranlib", "ranlib"), ("nm", "nm"))}
        from audit import ELF_LOADERS

        require(Path(ELF_LOADERS[host["arch"]]).is_file(), "native glibc loader is required")
        abi = inspect(system_tool("getconf"), "GNU_LIBC_VERSION")
        require(abi.startswith("glibc "), "glibc-based Linux is required")
        sdk, sdk_version = "", ""
        require(Path("/usr/include/stdio.h").is_file(), "missing Linux libc development headers")
    for path in tools.values():
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", path), f"unsupported host tool path: {path}")
        host_file(Path(path), executable=True)
    triple = inspect(tools["cc"], "-dumpmachine")
    target = triple.split("-", 1)[0]
    require({"aarch64": "arm64"}.get(target, target) == host["arch"], f"non-native compiler: {triple}")
    cxx_triple = inspect(tools["cxx"], "-dumpmachine")
    require(cxx_triple == triple, f"C and C++ targets disagree: {tools['cc']} ({triple}), "
            f"{tools['cxx']} ({cxx_triple}). Provide a matching native compiler pair.")
    return {**host, "tools": tools, "sdk": sdk, "sdk_version": sdk_version, "abi": abi,
            "host_release": platform.release(), "compiler_target": triple,
            "compiler": [inspect(tools[key], "--version") for key in ("cc", "cxx")],
            "tool_digests": {name: digest(Path(path)) for name, path in tools.items()} if fingerprint else {},
            "python": [sys.executable, platform.python_version()]}


def build_test_host(host, overrides, plan, environment, checkpoint):
    details = {**host, "kernel_version": platform.release(), "python": [sys.executable, platform.python_version()],
               "os_version": None, "toolchain": None, "linker_version": None, "native_job_settings": None,
               "warnings": []}

    def observe(key, probe):
        checkpoint()
        try:
            details[key] = probe()
            if details[key] is None:
                details["warnings"].append(f"{key} unavailable")
        except DIAGNOSTIC_ERRORS as error:
            details["warnings"].append(f"{key} unavailable: {redact(str(error))[:512]}")

    def distribution():
        path = host_file(Path("/etc/os-release"))
        with path.open("rb") as stream:
            os_release = stream.read(16 * 1024).decode("utf-8", "replace")
        fields = dict(re.findall(r"^(ID|VERSION_ID|PRETTY_NAME)=(.*)$", os_release, re.M))
        require(fields, "no distribution identifiers in os-release")
        return {key: value.strip('\"\'') for key, value in fields.items()}

    def job_settings():
        resources = detect_resources(host["os"])
        settings = {"native": parallelism(resources, False, overrides)}
        if "llvm" in plan:
            settings["llvm"] = parallelism(resources, True, overrides)
        return {key: {"jobs": value.jobs, "link_jobs": value.link_jobs} for key, value in settings.items()}

    linux = host["os"] == "Linux"
    observe("os_version", distribution if linux else lambda: platform.mac_ver()[0] or None)
    observe("native_job_settings", job_settings)
    observe("toolchain", lambda: toolchain(host, fingerprint=False, timeout=3, env=environment))
    if details["toolchain"]:
        tools = details["toolchain"]["tools"]

        def version(*command):
            return subprocess.check_output(command, stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                                           timeout=3, text=True, errors="replace", env=environment).strip() or None

        observe("linker_version", lambda: version(tools["ld"], "--version" if linux else "-v"))
        if linux:
            observe("native_gcc_libgcc", lambda: version(tools["cc"], "-print-libgcc-file-name"))
    return details


def recipe(name):
    token(NAME, name, "package name")
    path = ROOT / "packages" / f"{name}.sh"
    require(path.is_file() and not path.is_symlink(), f"no trusted recipe for {name}")
    recipe_digest = digest(path)
    try:
        raw = subprocess.check_output(["/bin/bash", "-p", str(ROOT / "lib/build.sh"), "describe", name],
                                      env={**os.environ, "KERVLO_OS": platform.system()})
    except OSError as error:
        raise CommonError(f"cannot run the recipe interpreter /bin/bash: {error}") from error
    require(digest(path) == recipe_digest, f"recipe changed during planning: {name}")
    require(raw.endswith(b"\x00"), f"malformed recipe data: {name}")
    fields = raw[:-1].decode().split("\0")
    require(len(fields) % 2 == 0, f"malformed recipe data: {name}")
    result = {key: [] for key in RECIPE_LISTS}
    for key, value in zip(fields[::2], fields[1::2]):
        if key in RECIPE_LISTS:
            require(value not in result[key], f"duplicate recipe field {key}: {name}")
            result[key].append(value)
        else:
            require(key in RECIPE_FIELDS and key not in result, f"invalid recipe field {key}: {name}")
            result[key] = value
    require(result.keys() >= (RECIPE_LISTS | {"version", "url", "adapter", "upstream", "tag_pattern", "provenance"}),
            f"incomplete recipe: {name}")
    token(VERSION, result["version"], "version")
    https(result["url"])
    https(result["upstream"])
    re.compile(result["tag_pattern"])
    if "disabled" not in result:
        token(ID, result.get("sha256"), "source SHA-256")
    if "python_min" in result:
        require(re.fullmatch(r"3\.[0-9]+", result["python_min"]), f"invalid Python minimum: {name}")
    require(set(result["external"]) <= {"python", "python-embed", "perl"}
            and not {"python", "python-embed"} <= set(result["external"]),
            f"invalid external runtime declarations: {name}")
    require(("perl" in result["external"]) == ("perl_min" in result)
            and ("perl_min" not in result or re.fullmatch(r"5\.[0-9]+\.[0-9]+", result["perl_min"])),
            f"external Perl requires a valid minimum version: {name}")
    require(result["adapter"] in ("make", "autotools", "cmake", "bootstrap", "custom", "script"),
            f"unrecognized build adapter: {name}")
    declared = exports({key: result[key] for key in EXPORT_FIELDS})
    optional = {}
    for item in result["optional_interpreters"]:
        script, _, interpreter = item.partition(":")
        require(script not in optional, f"duplicate optional script path for {name}: {script}")
        optional[script] = interpreter
    result["optional_interpreters"] = optional_interpreters(optional, declared)
    for dependency in result["build"] + result["runtime"]:
        token(NAME, dependency, "dependency name")
    require(not set(result["build"]) & set(result["runtime"]), f"duplicate build/runtime dependency: {name}")
    require(result.get("native", "yes") in ("yes", "no"), f"invalid native field: {name}")
    https(result["provenance"])
    for tool in result["host"]:
        token(NAME, tool, "host tool")
    require(not set(PYTHON_COMMANDS).intersection(result["host"] + result["build"]),
            f"recipe claims a reserved Python worker command: {name}")
    for patch in result["patch"]:
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.patch", patch), f"invalid patch name: {patch}")
    for extra in result["extra"]:
        url, separator, checksum = extra.rpartition(" ")
        require(separator, f"invalid extra source: {name}")
        https(url)
        token(ID, checksum, "extra SHA-256")
    result["digest"] = recipe_digest
    return result


def catalog():
    return {path.stem: recipe(path.stem) for path in sorted((ROOT / "packages").glob("*.sh"))}


def dependency_order(names, lookup):
    ordered = {}
    stack = []

    def visit(name):
        require(name not in stack, f"dependency cycle: {' -> '.join([*stack, name])}")
        if name in ordered:
            return
        package = lookup(name)
        require(package is not None, f"missing recipe: {name}")
        require("disabled" not in package, f"{name} unavailable: {package.get('disabled', '')}")
        stack.append(name)
        for dependency in package["build"] + package["runtime"]:
            visit(dependency)
        stack.pop()
        ordered[name] = package

    for name in names:
        visit(name)
    return ordered


def check_updates(recipes):
    failed = False
    for name, package in recipes.items():
        try:
            data = metadata(package["upstream"])
            if package["upstream"].startswith(("https://api.github.com/", "https://gitlab.gnome.org/api/")):
                release = json.loads(data)
                if isinstance(release, dict):
                    require(isinstance(release.get("tag_name"), str)
                            and not release.get("prerelease") and not release.get("draft"),
                            "upstream did not return a stable release")
                    data = release["tag_name"]
                else:
                    require(isinstance(release, list) and all(isinstance(tag, dict)
                            and isinstance(tag.get("name"), str) for tag in release),
                            "invalid upstream tag list")
                    data = "\n".join(tag["name"] for tag in release)
            versions = re.findall(package["tag_pattern"], data)
            require(versions and all(matches(VERSION, version) for version in versions),
                    "no stable version in upstream metadata")

            def version_key(version):
                return tuple((0, int(part)) if part.isdecimal() else (1, part)
                             for part in re.findall(r"[0-9]+|[a-zA-Z]+", version))

            latest = max(versions, key=version_key).replace("_", ".")
            available = "update available" if version_key(latest) > version_key(package["version"]) else "current"
            print(f"{name}\tpinned {package['version']}\tupstream {latest}\t{available}")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            print(f"{name}\tunavailable: {error}", file=sys.stderr)
            failed = True
    return int(failed)


def job_count(value):
    if not re.fullmatch(r"[0-9]{1,4}", value) or not 1 <= int(value) <= MAX_JOBS:
        raise argparse.ArgumentTypeError(f"expected an integer from 1 to {MAX_JOBS}, got {value!r}")
    return int(value)


def job_overrides(args):
    result = []
    for option, key in (("jobs", "KERVLO_JOBS"), ("link_jobs", "KERVLO_LINK_JOBS")):
        value = getattr(args, option)
        if value is not None:
            result.append((value, "command line"))
        elif value := os.environ.get(key):
            try:
                result.append((job_count(value), "environment"))
            except argparse.ArgumentTypeError as error:
                raise ValueError(f"invalid {key}: {error}") from error
        else:
            result.append((None, "auto"))
    return result


def llvm_extra_target(host):
    target = os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")
    require(target in ("", "X86", "AArch64"), "KERVLO_LLVM_EXTRA_TARGET must be X86 or AArch64")
    native = "X86" if host["arch"] == "x86_64" else "AArch64"
    return target if target != native else ""


def python_embedding(host):
    include = Path(sysconfig.get_path("include")) / "Python.h"
    platform_include = Path(sysconfig.get_path("platinclude")) / "pyconfig.h"
    config_dir = Path(sysconfig.get_config_var("LIBPL") or "")
    prefix = Path(sys.prefix)
    library = python_library()
    require(library and include.is_file() and platform_include.is_file() and config_dir.is_absolute()
            and (config_dir / "Makefile").is_file()
            and Path(sysconfig.get_path("stdlib")).is_dir(),
            "Vim requires host Python development files, a shared library and standard library")
    for path in (include, platform_include, config_dir, prefix, library):
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(path))
                and not any(part.startswith(("work-", "stage-", "bootstrap-")) for part in path.parts),
                f"unsupported Python development path: {path}")
    host_file(config_dir / "Makefile")
    host_directory(prefix)
    include, platform_include = host_file(include), host_file(platform_include)
    inspector = Audit(host, prefix, prefix, [], package_root=prefix)
    if host["os"] == "Linux":
        inspector.elf_arch(library)
    else:
        require(host["arch"] in output("lipo", "-archs", str(library)).split(),
                f"host Python library lacks the native architecture: {library}")
    return {"library": str(library), "checksum": digest(library), "header": digest(include),
            "platform_header": digest(platform_include),
            "config": str(config_dir), "prefix": str(prefix)}


def external_inputs(name, package, host):
    embed = None
    if "python-embed" in package["external"]:
        with runtime_context("python-embed", platform.python_version()):
            embed = python_embedding(host)
    return embed, capture_runtime(name, package, host, embed)


def spawn(command, environment, work):
    child = None
    deferred = False

    def defer_interruption(_signum, _frame):
        nonlocal deferred
        deferred = True

    # Keep the worker handle if a signal arrives while the isolated session starts.
    with contextlib.ExitStack() as handlers:
        previous = {}
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, defer_interruption)
            handlers.callback(signal.signal, signum, previous[signum])
        try:
            child = subprocess.Popen(command, env=environment, cwd=work, start_new_session=True)
            for signum, handler in previous.items():
                signal.signal(signum, handler)
            if deferred:
                raise KeyboardInterrupt
            status = child.wait()
        except BaseException:
            for signum in previous:
                signal.signal(signum, defer_interruption)
            if child is not None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(child.pid, signal.SIGKILL)
                    try:
                        child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        print("kervlo: worker did not exit after escalation; cleanup may be incomplete",
                              file=sys.stderr)
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
            raise
    if status:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        raise subprocess.CalledProcessError(status, command)


class Builder:
    def __init__(self, store, host, recipes, overrides, *, diagnostics=False, failure):
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", sys.executable),
                "build Python interpreter path must use portable path characters")
        self.store = store
        self.host = host
        self.native_host = None
        self.recipes = recipes
        self.overrides = overrides
        self.diagnostics = diagnostics
        self.failure = failure
        self.extra_target = llvm_extra_target(host)
        self.engine = engine_digests(ROOT)
        self.plan = {}
        self.verified = set()

    def visit(self, name):
        for package_name, package in dependency_order([name], self.recipes.get).items():
            self.failure.step("build_planning", (package_name, package["version"], None))
            try:
                self.plan_build(package_name, package)
            except ValueError as error:
                label = name if package_name == name else f"{name} dependency {package_name}"
                raise ValueError(f"{label} build planning: {error}") from error
        return self.plan[name][0]

    def plan_build(self, name, package):
        dependencies = {kind: [self.plan[item][0] for item in package[kind]]
                        for kind in ("build", "runtime")}
        patches = {}
        for patch in package["patch"]:
            patches[patch] = digest(patch_path(ROOT, name, package["version"], patch))
        sources = [(package["url"], package["sha256"]), *(item.rsplit(" ", 1) for item in package["extra"])]
        build_host = {**self.host, "python": [sys.executable, platform.python_version()]}
        if needs_native(package):
            if self.native_host is None:
                self.native_host = toolchain(self.host)
            build_host = self.native_host
        if name == "llvm" and self.host["os"] == "Linux":
            build_host = {**build_host, "gcc_installation": gcc_development(build_host, system_tool("readelf"))}
        embed, captured = external_inputs(name, package, self.host)
        if embed:
            build_host = {**build_host, "python_embed": embed}
        external = external_requirements(captured)
        build_options = {"extra_target": self.extra_target} if name == "llvm" else {}
        identity = {"schema": 4, "external": external, "optional_interpreters": package["optional_interpreters"],
                    "name": name, "version": package["version"], "source": sources,
                    "recipe": package["digest"], "patches": patches,
                    "engine": self.engine, "host": build_host, "options": build_options,
                    "runtime": dependencies["runtime"], "build_only": dependencies["build"],
                    "prefix_root": str(self.store.root), "signature": None,
                    "exports": {key: package[key] for key in EXPORT_FIELDS}}
        build = (name, package["version"], identity_hash(identity))
        self.plan[name] = (build, identity, package)
        return build

    def install(self, requested):
        # An exact reuse needs its recorded runtime closure, even if its former build tools were removed.
        needed = set()

        def include(build):
            if build in needed:
                return
            needed.add(build)
            if exists(self.store.prefix(build)):
                verify_builds(self.store, [build], self.host, self.verified, diagnostics=self.diagnostics,
                              failure=self.failure)
                print(f"reuse {build[0]} {build[1]} {build[2]}", file=sys.stderr)
                return
            identity = self.plan[build[0]][1]
            for dependency in identity["build_only"] + identity["runtime"]:
                include(ref(list(dependency)))

        include(requested)
        pending = {}
        for build, identity, package in self.plan.values():
            if build in needed and build not in self.verified:
                self.failure.step("build_prerequisite", build, identity)
                try:
                    tools, rust = requirements(build[0], package, self.host)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    raise ValueError(f"{build[0]} build prerequisite: {error}") from error
                pending[build] = (tools, rust, identity, package)
        if not pending:
            return
        self.failure.step("cache_setup", requested, self.plan[requested[0]][1])
        system_tool("curl")
        require(self.store.cache is not None, "cache not initialized")
        self.store.cache = managed_root(self.store.cache.parent, True, "cache")
        work_root = self.store.cache / "work"
        downloads = self.store.cache / "downloads"
        for path in (work_root, downloads):
            directory(path, True, private=True)
        for build, (tools, rust, identity, package) in pending.items():
            self.failure.step("runtime_requirements", build, identity)
            verify_external(identity["external"], self.host)
            direct = [ref(list(item)) for item in identity["runtime"]]
            used = direct + [ref(list(item)) for item in identity["build_only"]]
            verify_builds(self.store, used, self.host, self.verified, diagnostics=self.diagnostics,
                          failure=self.failure)
            self.failure.step("source_acquisition", build, identity)
            runtime = [self.store.prefix(item) for item in self.store.dependencies(direct)]
            prefix = self.store.prefix(build)
            directory(prefix.parent, True, private=True)
            inputs = [archive(downloads, url, sha, lambda path: checked(path, stat.S_ISREG, private=True))
                      for url, sha in identity["source"]]

            def verify_published():
                # Staging checks cannot establish the integrity of a published build.
                verify_builds(self.store, [build], self.host, self.verified, diagnostics=self.diagnostics,
                              failure=self.failure)

            try:
                self.failure.step("scratch_setup", build, identity)
                with self.store.scratch(work_root, "work") as work:
                    with self.failure.capture(work):
                        with self.store.scratch(self.store.state / "staging", "stage") as stage:
                            self.build(build, identity, package, prefix, runtime, inputs, work, stage, tools, rust)
                        if self.failure.enabled:
                            verify_published()
                if not self.failure.enabled:
                    verify_published()
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, tarfile.TarError, KeyboardInterrupt):
                with contextlib.suppress(OSError, ValueError, RuntimeError):
                    self.store.record(build)
                    print(f"installation already published at {prefix}", file=sys.stderr)
                raise

    def build(self, build, identity, package, prefix, runtime, inputs, work, stage, tools, rust):
        self.failure.step("source_preparation", build, identity)
        dest = stage / "dest"
        dest.mkdir()
        image = dest / prefix.relative_to("/")
        unpack = work / "source"
        unpack.mkdir()
        source = inputs[0] if package["adapter"] == "script" else extract(inputs[0], unpack)
        env = self.environment(identity, prefix, runtime, work, tools)
        if rust:
            env.update(CARGO_HOME=str(work / "home" / ".cargo"), CARGO_NET_OFFLINE="true",
                       RUSTC=tools["rustc"])
        env.update(KERVLO_SOURCE=str(source), KERVLO_DESTDIR=str(dest),
                   KERVLO_IMAGE=str(image), KERVLO_PREFIX=str(prefix), KERVLO_WORK=str(work))
        for index, extra in enumerate(inputs[1:]):
            target = work / f"extra{index}"
            target.mkdir()
            env[f"KERVLO_EXTRA_{index}"] = str(extract(extra, target, single_root=False))
        for patch, expected in identity["patches"].items():
            path = patch_path(ROOT, build[0], build[1], patch)
            require(digest(path) == expected, f"patch changed during planning: {path}")
            with path.open("rb") as stream:
                subprocess.run([tools["patch"], "-p1", "-f"], stdin=stream, cwd=source, env=env, check=True)
        recipe_path = ROOT / "packages" / f"{build[0]}.sh"
        require(not recipe_path.is_symlink() and digest(recipe_path) == identity["recipe"],
                f"recipe changed during planning: {build[0]}")
        print(f"build {build[0]} {build[1]} {build[2]}", file=sys.stderr)
        if needs_native(package):
            resources = detect_resources(self.host["os"])
            settings = parallelism(resources, build[0] == "llvm", self.overrides)
            print_parallelism("Build parallelism", settings, sys.stderr)
            for message in resources.diagnostics:
                print(f"    Note: {message}", file=sys.stderr)
        else:
            settings = Parallelism(1, 1, "not applicable", "not applicable", [])
            print("  Compilation and link jobs do not apply to this recipe.", file=sys.stderr)
        env.update(KERVLO_JOBS=str(settings.jobs), KERVLO_LINK_JOBS=str(settings.link_jobs))
        self.failure.step("worker_setup", build, identity, env, settings=settings)
        provenance = self.provenance(identity, tools, settings, rust)
        self.failure.prepare_worker(work, env)
        self.failure.step("worker")
        spawn(["/bin/bash", "-p", str(ROOT / "lib/build.sh"), "build", build[0]], env, work)
        self.failure.step("staging_validation")
        verify_external(identity["external"], self.host)
        # A DESTDIR image may only contain the path to the final prefix and its descendants.
        cursor = dest
        for component in prefix.relative_to("/").parts:
            require(sorted(path.name for path in cursor.iterdir()) == [component],
                    f"unexpected path in staged installation: {cursor}")
            cursor /= component
            directory(cursor)
        require(not exists(image / RECORD), f"upstream wrote reserved metadata: {image}")
        declared = identity["exports"]
        files = inventory(image, seal=True)
        self.store.export_targets(image, declared, package=build[0])
        self.failure.step("staging_audit")
        audit = Audit(self.host, image, prefix, runtime, package_root=self.store.packages, external=identity["external"],
                      package=build[0], optional=identity["optional_interpreters"])
        inspect_build(audit, image, self.store, declared, failure=self.failure)
        self.failure.step("publication")
        write_data(image / RECORD, {"schema": 2, "build": build, "identity": identity,
                                    "exports": declared, "files": files, "provenance": provenance})
        (image / RECORD).chmod(0o400)
        self.store.publish(image, build)

    def provenance(self, identity, paths, settings, rust):
        host = identity["host"]
        tools = {"python": {"path": sys.executable, "version": platform.python_version()}}
        if rust:
            tools.update(rust.tools)
        native_tools = dict(host.get("tools", {}))
        if "as" in paths:
            native_tools["as"] = paths["as"]
        for tool, path in native_tools.items():
            version = ""
            if tool in ("cc", "cxx"):
                version = host["compiler"][0 if tool == "cc" else 1].splitlines()[0]
            elif self.host["os"] == "Linux":
                try:
                    version = probe(path, "--version").splitlines()[0]
                except (subprocess.CalledProcessError, IndexError):
                    pass
            tools[tool] = {"path": path, "version": version}
        if "make" in paths:
            tools["make"] = {"path": paths["make"], "version": probe(paths["make"], "--version").splitlines()[0]}
        if "perl" in paths:
            runtime_perl = identity["external"].get("perl")
            require(not runtime_perl or paths["perl"] == runtime_perl["file"]["path"],
                    "Git build Perl differs from the recorded runtime Perl")
            tools["perl"] = {"path": paths["perl"],
                             "version": runtime_perl["version"] if runtime_perl else perl_version(paths["perl"])}
        if gcc := host.get("gcc_installation"):
            tools["gcc_installation"] = {
                "path": gcc["directory"],
                "version": (f"{gcc['release']} ({host['compiler_target']}). Bootstrap and installed Clang "
                            f"use --gcc-install-dir via {gcc['driver_target']}.cfg"),
            }
            for name, item in gcc["inputs"].items():
                tools[f"gcc_{name}"] = {"path": item["path"], "version": ""}
        sdk = {"path": host["sdk"], "version": host["sdk_version"]} if host.get("sdk") else None
        return {"tools": tools, "sdk": sdk, "jobs": settings.jobs, "link_jobs": settings.link_jobs}

    def environment(self, identity, prefix, runtime, work, paths):
        home, temporary, tools = (work / name for name in ("home", "tmp", "tools"))
        for path in (home, temporary, tools):
            path.mkdir()
        build_host = identity["host"]
        native_tools = dict(build_host.get("tools", {}))
        if "cxx" in native_tools:
            native_tools["c++"] = native_tools.pop("cxx")
        paths = {**paths, **native_tools}
        for tool, path in paths.items():
            (tools / tool).symlink_to(path)
        for command in PYTHON_COMMANDS:
            (tools / command).symlink_to(sys.executable)
        env = {f"KERVLO_HOST_{name.upper()}": path for name, path in paths.items()
               if name in ("awk", "make", "perl")}
        env.update({name.upper(): path for name, path in build_host.get("tools", {}).items()})
        for kind in ("build_only", "runtime"):
            for dep in identity[kind]:
                path = self.store.prefix(ref(list(dep)))
                env["KERVLO_DEP_" + dep[0].upper().replace("-", "_")] = str(path)
                if kind == "build_only":
                    tool = path / "bin" / dep[0]
                    info = checked(confined(tool, path), stat.S_ISREG)
                    require(info.st_mode & 0o100, f"build tool is not executable: {tool}")
                    (tools / dep[0]).symlink_to(tool)
        # Link using only the installation itself and its declared runtime closure.
        lib_dirs = [prefix / "lib"]
        pc_dirs = []
        include = []
        for dependency in runtime:
            for subdirectory in ("lib", "lib64"):
                directory_path = dependency / subdirectory
                if directory_path.is_dir():
                    lib_dirs.append(directory_path)
                    pc_dirs.append(str(directory_path / "pkgconfig"))
            include_path = dependency / "include"
            if include_path.is_dir():
                include.append(f"-I{include_path}")
            pc_dirs.append(str(dependency / "share/pkgconfig"))
        env["KERVLO_INSTALL_RPATH"] = ";".join(map(str, lib_dirs))
        ldflags = [flag for path in lib_dirs for flag in (f"-L{path}", f"-Wl,-rpath,{path}")]
        cflags = ["-O2", f"-ffile-prefix-map={work}=.", *include]
        pkgconf = env.get("KERVLO_DEP_PKGCONF")
        env.update(PATH=str(tools), LC_ALL="C",
                   HOME=str(home), TMPDIR=str(temporary), PYTHONNOUSERSITE="1",
                   CONFIG_SITE="/dev/null", SHELL="/bin/sh",
                   CFLAGS=" ".join(cflags), CXXFLAGS=" ".join(cflags),
                   CPPFLAGS=" ".join(include), LDFLAGS=" ".join(ldflags),
                   PKG_CONFIG=f"{pkgconf}/bin/pkgconf" if pkgconf else "/usr/bin/false",
                   PKG_CONFIG_LIBDIR=os.pathsep.join(pc_dirs) or str(work / "empty-pc"),
                   PKG_CONFIG_PATH="", KERVLO_CMAKE_PREFIXES=";".join(map(str, runtime)),
                   KERVLO_LLVM_EXTRA_TARGET=identity["options"].get("extra_target", ""),
                   KERVLO_ARCH=self.host["arch"], KERVLO_OS=self.host["os"],
                   KERVLO_PYTHON=sys.executable)
        if build_host.get("sdk"):
            env["SDKROOT"] = build_host["sdk"]
        if gcc := build_host.get("gcc_installation"):
            env.update(KERVLO_LLVM_GCC_INSTALL_DIR=gcc["directory"], KERVLO_LLVM_GCC_TARGET=gcc["driver_target"])
        if embed := build_host.get("python_embed"):
            env.update(KERVLO_PYTHON_LIBRARY=embed["library"], KERVLO_PYTHON_CONFIG=embed["config"])
        return env


def forbidden_build_roots(store):
    return [store.state / "staging", store.root.parent.parent / ".cache/kervlo/work"]


def inspect_build(audit, image, store, declared, *, diagnostics=False, failure=None):
    try:
        audit.inspect(image, forbidden_build_roots(store), declared, diagnostics=diagnostics)
    except DIAGNOSTIC_ERRORS as error:
        if failure is not None:
            failure.note_audit(audit, image, error)
        raise


def verify_builds(store, builds, host, verified=None, *, diagnostics=False, failure=None):
    if verified is None:
        verified = set()
    dependencies = store.dependencies(build for build in builds if build not in verified)
    for build, record in dependencies.items():
        if build in verified:
            continue
        prefix = store.prefix(build)
        identity = record["identity"]
        if failure is not None:
            failure.step("installed_integrity", build, identity)
        require(all(identity["host"].get(key) == value for key, value in host.items()),
                f"installation platform differs from current host: {prefix}")
        if host["os"] == "Linux" and identity["host"].get("abi"):
            recorded = identity["host"]["abi"]
            require(isinstance(recorded, str), f"invalid installed glibc ABI record: {prefix}")
            pattern = r"glibc ([0-9]+)\.([0-9]+)"
            # The host query is shared by every build. Only the comparison with this record is build-specific.
            try:
                current = output(system_tool("getconf"), "GNU_LIBC_VERSION").strip()
            except subprocess.CalledProcessError as error:
                raise CommonError(f"host glibc version query failed: {error}") from error
            new = re.fullmatch(pattern, current)
            if not new:
                raise CommonError(f"unrecognized host glibc version: {current!r}")
            old = re.fullmatch(pattern, recorded)
            require(old and old[1] == new[1] and int(old[2]) <= int(new[2]),
                    f"installed build requires {recorded}, current host reports {current}: {prefix}")
        if identity["schema"] in (3, 4):
            try:
                verify_external(identity["external"], host)
            except (OSError, ValueError, RuntimeError) as error:
                raise ValueError(
                    f"external runtime check failed for {prefix}: {error}. "
                    "If multiple active packages are affected, pass all affected active package names "
                    "to one 'kervlo deactivate' command before reinstalling."
                ) from error
        else:
            if embed := identity["host"].get("python_embed"):
                require(isinstance(embed, dict) and isinstance(embed.get("library"), str)
                        and matches(ID, embed.get("checksum")), f"invalid legacy Python ABI record: {prefix}")
                require(digest(host_file(Path(embed["library"]))) == embed["checksum"],
                        f"legacy host Python shared library changed: {prefix}")
            print(f"kervlo: {prefix} predates explicit external runtime records; launcher coverage is limited",
                  file=sys.stderr)
        store.record(build, verify=True)
        direct = [ref(item) for item in identity["runtime"]]
        runtime = [store.prefix(item) for item in store.dependencies(direct)]
        if failure is not None:
            failure.step("installed_audit")
        audit = Audit(host, prefix, prefix, runtime, package_root=store.packages, external=identity.get("external"),
                      package=build[0], optional=identity.get("optional_interpreters"))
        inspect_build(audit, prefix, store, record["exports"], diagnostics=diagnostics, failure=failure)
        verified.add(build)


def active_builds(store, active):
    return {build[0]: build for build in store.profile(active)[1]} if active else {}


def install_cli(home):
    local = home / ".local"
    directory(local, True)
    directory(local / "bin", True)
    target = ROOT / "bin/kervlo"
    destination = local / "bin/kervlo"
    if exists(destination):
        require(destination.is_symlink() and destination.lstat().st_uid == os.getuid()
                and os.readlink(destination) == str(target), f"preserved existing CLI path: {destination}")
    else:
        destination.symlink_to(target)
    print(destination)


def shell_literal(value):
    return "'" + value.replace("'", "'\\''") + "'"


def write_stdout(data):
    """Write directly to the descriptor so a failed write is not retried by buffered flushing at exit."""
    require(sys.stdout is not None, "standard output is unavailable")
    fd = sys.stdout.fileno()
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        require(written > 0, "standard output accepted no data")
        view = view[written:]


def shellenv(home):
    """Return the same POSIX code for every supported shell after the read-only public path check."""
    executable, manual = (str(path) for path in public_paths(home))
    for path in (executable, manual):
        # The validated HOME characters are literal in every supported shell's patterns.
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", path), f"unsupported characters for shell pattern matching: {path}")
    return SHELLENV.format(path=shell_literal(executable), path_pattern=executable,
                           manual=shell_literal(manual), manual_pattern=manual,
                           manual_prefix=shell_literal(f"{manual}:"))


def needs_native(package):
    return package["adapter"] != "script" and package.get("native") != "no"


def requirements(name, package, host):
    if "python_min" in package:
        minimum = tuple(map(int, package["python_min"].split(".")))
        require(sys.version_info[:2] >= minimum, f"{name} requires Python {package['python_min']}+; set KERVLO_PYTHON")
    tools = INSTALL_TOOLS | set(package["host"])
    if package["adapter"] in MAKE_ADAPTERS:
        tools.add("make")
    if package["patch"]:
        tools.add("patch")
    if needs_native(package):
        tools |= NATIVE_BUILD_TOOLS | {"ar", "as", "ld", "nm", "ranlib"}
        if host["os"] == "Darwin":
            tools |= {"xcrun", "libtool", "lipo"}
            for tool in ("lipo", "otool"):
                system_tool(tool)
        else:
            tools.add("readelf")
    rust = None
    paths = {tool: system_tool(tool) for tool in sorted(tools - RUST_TOOLS)}
    if needs_native(package) and host["os"] == "Linux":
        # Find a missing audit capability before a long build. Each audit checks the tool again.
        check_readelf(llvm_target_audit(host["os"], host["arch"], name, package["version"]))
    if tools & RUST_TOOLS:
        require(RUST_TOOLS <= tools, f"{name} must declare Cargo and rustc together")
        check_cargo_config()
        inspection_tool = paths["lipo" if host["os"] == "Darwin" else "readelf"]
        rust = rust_toolchain(host, inspection_tool)
        paths.update({tool: info["path"] for tool, info in rust.tools.items()})
    if "make" in paths:
        require(output(paths["make"], "--version").startswith("GNU Make"), f"{name} requires GNU Make")
    if "bison" in paths:
        require(probe(paths["bison"], "--version").startswith("bison (GNU Bison)"),
                f"{name} requires GNU Bison")
    return paths, rust


def doctor(host, name, overrides):
    recipes = None if name else catalog()
    status = 0
    print(f"Core: Bash 3.2+ | Python {platform.python_version()} | {host['os']} {host['arch']}")
    try:
        system_tool("curl")
    except ValueError as error:
        print(f"Core download prerequisite: {error}", file=sys.stderr)
        status = 1
    try:
        mode_safe_home()
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Core storage prerequisite: {error}", file=sys.stderr)
        status = 1
    if name:
        lookup = recipe
        roots = [name]
    else:
        lookup = recipes.get
        roots = []
        for item_name, item in recipes.items():
            if "disabled" in item:
                print(f"Disabled recipe {item_name}: {item['disabled']}")
            else:
                roots.append(item_name)
    selected = dependency_order(roots, lookup)
    resources = detect_resources(host["os"])
    print(f"System resources ({host['os']} {host['arch']})")
    print(f"  Logical CPUs: {resources.logical or 'unavailable'}")
    if host["os"] == "Linux":
        print(f"  CPU affinity: {resources.affinity or 'unavailable'}")
        quota = f"{float(resources.quota):.2f} CPUs" if resources.quota is not None else None
        for controller, label, value in (("cpuset", "CPU set", resources.cpuset), ("cpu", "CPU quota", quota)):
            incomplete = controller in resources.incomplete_controllers
            if value is None:
                value = "unavailable" if incomplete else "no visible limit"
            elif incomplete:
                value = f"{value} (partial)"
            print(f"  cgroup {label}: {value}")
    print(f"  Visible effective CPUs: {resources.cpus or 'unavailable'}")
    for message in resources.diagnostics:
        print(f"  Note: {message}")
    print("Automatic build parallelism")
    print(f"  Build jobs: {resources.auto_jobs}")
    print(f"  LLVM link jobs: {DEFAULT_LINK_JOBS}")
    print("Effective build parallelism for selected recipes")
    general = [item_name for item_name, item in selected.items() if needs_native(item) and item_name != "llvm"]
    if general:
        print_parallelism(", ".join(general), parallelism(resources, False, overrides), sys.stdout)
    if "llvm" in selected:
        print_parallelism("llvm", parallelism(resources, True, overrides), sys.stdout)
    nonnative = [item_name for item_name, item in selected.items() if not needs_native(item)]
    if nonnative:
        print(f"  Compilation and link jobs do not apply: {', '.join(nonnative)}")
    if any(needs_native(item) for item in selected.values()):
        try:
            current = toolchain(host)
            print(f"Native adapters: {current['abi']} | {current['compiler_target']}")
            if current["sdk"]:
                print(f"Apple SDK {current['sdk_version']} at {current['sdk']}")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"Native adapter prerequisite: {error}", file=sys.stderr)
            status = 1
        else:
            if "llvm" in selected and host["os"] == "Linux":
                try:
                    gcc = gcc_development(current, system_tool("readelf"))
                    print(f"LLVM native GCC {gcc['release']} | {current['compiler_target']}")
                    print(f"  GCC: {current['tools']['cc']}")
                    print(f"  G++: {current['tools']['cxx']}")
                    print(f"  Installation: {gcc['directory']}")
                    print(f"  libstdc++ development input: {gcc['inputs']['libstdc++.so']['path']}")
                    print("  C++ headers and native startup objects: found by read-only checks")
                    print(f"  Bootstrap and installed drivers: {gcc['driver_target']}.cfg")
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    print(error, file=sys.stderr)
                    status = 1
    if host["os"] == "Linux" and any(needs_native(item) for item in selected.values()):
        llvm = selected.get("llvm")
        target_audit = bool(llvm) and llvm_target_audit(host["os"], host["arch"], "llvm", llvm["version"])
        print("Native ELF inspection")
        try:
            path, version, supported = readelf_tool()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"Native ELF inspection prerequisite: {error}", file=sys.stderr)
            status = 1
        else:
            missing = readelf_missing(supported, READELF_REQUIRED)
            target = readelf_missing(supported, LLVM_TARGET_READELF) if target_audit else []
            print(f"  GNU readelf: {path} | {version}")
            print(f"  Common options: {' '.join(readelf_common(supported))}")
            print("  Separate debug-file discovery: " + ("disabled with -wN" if "-wN" in supported else
                                                         "tool default (--help does not list -wN)"))
            print(f"  Required inspection options: {'missing ' + ', '.join(missing) if missing else 'listed'}")
            if target_audit:
                print(f"  LLVM target-object audit options: {'missing ' + ', '.join(target) if target else 'listed'}")
            if missing or target:
                status = 1
            # Listed options do not establish that every artifact inspection will pass.
            print("  Status: " + ("required options missing" if missing or target else "options available"
                                  + ("" if "-wN" in supported else " (compatibility mode)")))
    for item_name, item in selected.items():
        try:
            _, rust = requirements(item_name, item, host)
            print(f"Build prerequisites ({item_name}, {item['adapter']}): available")
            if rust:
                print(f"  Rust toolchain ({rust.origin}) | {rust.target}")
                for info in rust.tools.values():
                    print(f"    {info['version']} at {info['path']}")
                print(f"    Sysroot {rust.sysroot}")
                print("    Cargo uses a fresh private home and offline mode")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"Build prerequisite ({item_name}): {error}", file=sys.stderr)
            status = 1
        if item["external"]:
            try:
                _, external = external_inputs(item_name, item, host)
                verify_external(external, host)
                print(f"External runtime prerequisites ({item_name}): " +
                      ", ".join(f"{kind} {spec['version']} at {spec['file']['path']}"
                                for kind, spec in external.items()))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                label = f"{name} dependency {item_name}" if name and name != item_name else item_name
                print(f"External runtime prerequisite ({label}): {error}", file=sys.stderr)
                status = 1
    return status


def arguments():
    parser = argparse.ArgumentParser(
        prog="kervlo",
        description="Build reviewed source pins into independent prefixes and activate selected commands.",
        epilog="Exit 0 on success, 1 on an operation failure, 2 on invalid usage, 130 on interruption.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for command, help_text in {
        "list": "list recipe, installed and active versions",
        "build-test": "run sequential installs in a fresh test HOME and retain results",
        "doctor": "inspect build and runtime prerequisites for the catalog or one package",
        "check": "read upstream release metadata without changing Kervlo state",
        "install": "install the reviewed pin and activate its exports",
        "upgrade": "build the reviewed pin for an active package and switch its exports",
        "activate": "activate an eligible installation by full build ID",
        "deactivate": "remove one or more packages' exports in a single profile switch",
        "rollback": "activate an older build from retained profile history",
        "remove": "remove an exact build, all builds of one package, or every installation",
        "autoremove": "remove unreferenced private builds",
        "purge": "reset profiles, installations and managed caches",
        "verify": "check one exact build or all builds of a package and their runtime dependencies",
        "clean": "clear managed cache and interrupted scratch data",
        "install-cli": "link this checkout at ~/.local/bin/kervlo",
        "shellenv": "print shell code that adds the active public paths to PATH and MANPATH",
    }.items():
        child = commands.add_parser(command, help=help_text, description=help_text)
        if command == "shellenv":
            child.add_argument("shell", metavar="SHELL", nargs="?", default="sh", choices=SHELLS,
                               help="target shell: sh (default), bash or zsh; each receives the same POSIX code")
            child.epilog = ("Evaluate the generated code only if shellenv exits with status 0. Generation failure "
                            "and evaluation failure are separate conditions: a failed generator changes nothing, "
                            "while a failed evaluation can leave PATH or MANPATH partly updated. The short form "
                            'eval "$(kervlo shellenv)" can hide a generator failure because eval accepts empty '
                            "input. See docs/usage.md for status-aware script and startup forms. An existing "
                            "exact entry keeps its position. The command creates no files and changes no Kervlo "
                            "state.")
        if command == "doctor":
            child.add_argument("name", metavar="NAME", nargs="?")
        if command in ("install", "upgrade", "activate", "rollback", "verify"):
            child.add_argument("name", metavar="NAME")
        if command in ("deactivate", "build-test"):
            child.add_argument("names", metavar="NAME", nargs="+" if command == "deactivate" else "*")
        if command in ("install", "upgrade", "verify", "activate", "rollback", "deactivate", "build-test"):
            child.add_argument("--diagnostics", action="store_true",
                               help="scan native binaries for advisory path references")
        if command == "activate":
            child.add_argument("build_id", metavar="BUILD-ID")
        if command == "verify":
            child.add_argument("build_id", metavar="BUILD-ID", nargs="?")
        if command in ("install", "upgrade", "doctor", "build-test"):
            child.add_argument("-j", "--jobs", metavar="N", type=job_count,
                               help="override general compile jobs or LLVM's total stage job limit")
            child.add_argument("--link-jobs", metavar="N", type=job_count,
                               help="override the LLVM stage link pool limit")
        if command == "clean":
            child.add_argument("--release-rollback", action="store_true", help="release inactive rollback history instead of cleaning caches")
        if command == "remove":
            child.usage = "kervlo remove NAME BUILD-ID | kervlo remove [NAME] --all [--dry-run] [-y]"
            child.add_argument("name", metavar="NAME", nargs="?")
            child.add_argument("build_id", metavar="BUILD-ID", nargs="?")
            child.add_argument("--all", action="store_true",
                               help="remove all builds of NAME or reset all installations when NAME is omitted")
        if command == "autoremove":
            child.epilog = PRIVATE_NOTICE
        if command in ("remove", "autoremove", "purge"):
            child.add_argument("--dry-run", action="store_true", help="print a read-only bulk removal plan")
            child.add_argument("-y", "--yes", action="store_true", help="skip confirmation for bulk removal")
    args = parser.parse_args()
    if args.command == "remove":
        if args.all:
            if args.build_id is not None:
                parser.error("remove --all does not accept a build ID")
        elif args.name is None or args.build_id is None or args.dry_run or args.yes:
            parser.error("use remove NAME BUILD-ID or remove [NAME] --all with optional --dry-run or --yes")
    names = args.names if args.command in ("deactivate", "build-test") else [getattr(args, "name", None)]
    seen = set()
    for name in names:
        if name is None:
            continue
        if not matches(NAME, name):
            parser.error(f"invalid name: {name!r}")
        if name in seen:
            parser.error(f"duplicate package name: {name!r}")
        seen.add(name)
    build_id = getattr(args, "build_id", None)
    if build_id is not None and not matches(ID, build_id):
        parser.error(f"invalid build ID: {build_id!r}")
    return args


def main():
    require(os.geteuid() != 0 and os.geteuid() == os.getuid(), "run as an ordinary user")
    require(sys.version_info[0] == 3 and sys.version_info[:2] >= (3, 9),
            "Python 3.9 or a newer Python 3 release is required")
    args = arguments()
    command = args.command
    if command == "shellenv":
        # Validate and build the complete code before writing it, without host, Store or toolchain probes.
        write_stdout(shellenv(mode_safe_home()).encode("ascii"))
        return 0
    host = host_platform()
    overrides = job_overrides(args) if command in ("install", "upgrade", "doctor", "build-test") else None
    if command == "doctor":
        return doctor(host, args.name, overrides)
    if command == "check":
        return check_updates(catalog())
    home = mode_safe_home()
    if command == "build-test":
        recipes = catalog()
        excluded = {name: item for name, item in recipes.items() if "disabled" in item} if not args.names else {}
        targets = args.names or [name for name in recipes if name not in excluded]
        plan = dependency_order(targets, recipes.get)
        require(plan, "build-test has no executable targets")
        return run_build_test(ROOT, home, host, args, overrides, recipes, plan, excluded,
                              lambda env, checkpoint: build_test_host(host, overrides, plan, env, checkpoint))
    if command == "install-cli":
        install_cli(home)
        return 0
    if command in ("remove", "autoremove", "purge"):
        return remove_installations(Store(home, cache=command == "purge"), args)
    building = command in ("install", "upgrade")
    write = command not in ("list", "verify")
    # Resolve and reject unavailable build requests before creating any managed directories.
    recipes = catalog() if building or command == "list" else {}
    if building:
        require(args.name in recipes, f"no trusted recipe for {args.name}")
        require("disabled" not in recipes[args.name], f"{args.name} unavailable: {recipes[args.name].get('disabled', '')}")
    failure = None
    if building:
        failure = FailureDiagnostics(home, args.name, recipes[args.name]["version"], install=command == "install")
        failure.step("store_setup")
    with failure.capture() if failure is not None else contextlib.nullcontext():
        return operate(args, home, host, recipes, overrides, failure, building, write)


def operate(args, home, host, recipes, overrides, failure, building, write):
    command = args.command
    uses_cache = building or (command == "clean" and not args.release_rollback)
    store = Store(home, write=command == "install", cache=uses_cache)
    if command == "clean" and not exists(store.root):
        return 0
    with store.locked(write):
        if command == "verify":
            if args.build_id is None:
                builds = [build for build, _ in store.builds(args.name)]
                require(builds, f"no installed builds of {args.name}")
                verify_builds(store, builds, host, diagnostics=args.diagnostics)
                print(f"verified {len(builds)} installation(s) of {args.name}")
            else:
                build = exact_build(store, args.name, args.build_id)
                verify_builds(store, [build], host, diagnostics=args.diagnostics)
                print(f"verified {args.name} build {args.build_id}")
            return 0
        if command == "list":
            list_status = 0
            try:
                selected = active_builds(store, store.active())
            except (OSError, ValueError, RuntimeError) as error:
                print(f"kervlo: {error}", file=sys.stderr)
                selected = {}
                list_status = 1
            for name, item in recipes.items():
                status = item.get("disabled", "available")
                print(f"recipe\t{name}\t{item['version']}\t{status}")
            for build, _ in store.builds():
                print("\t".join(["active" if selected.get(build[0]) == build else "installed", *build]))
            return list_status
        active = store.active()
        selected = active_builds(store, active)
        if command == "clean":
            if args.release_rollback:
                release_history(store, active)
            else:
                clean(store)
            return 0
        if building:
            if command == "upgrade":
                require(args.name in selected, f"{args.name} is not active; use install first")
            builder = Builder(store, host, recipes, overrides, diagnostics=args.diagnostics, failure=failure)
            failure.step("build_planning")
            build = builder.visit(args.name)
            builder.install(build)
            failure.step("activation_preparation", build)
            declared = store.record(build)["exports"]
            if not any(declared.values()):
                print(f"installed private package {build[0]} {build[2]}")
                return 0
        elif command == "activate":
            build = exact_build(store, args.name, args.build_id)
        elif command == "rollback":
            seen = set()
            profile = active
            build = None
            while profile:
                require(profile not in seen, "cycle in profile history")
                seen.add(profile)
                record, builds = store.profile(profile)
                for candidate in builds:
                    if candidate[0] == args.name and candidate != selected.get(args.name):
                        build = candidate
                        break
                if build:
                    break
                profile = record["previous"]
                if profile and not exists(store.profiles / profile):
                    break
            require(build is not None, f"no retained previous installation of {args.name}; activate an installed build by ID")
        if command == "deactivate":
            for name in args.names:
                require(name in selected, f"{name} is not active")
            for name in args.names:
                del selected[name]
        else:
            require(any(store.record(build)["exports"].values()), f"{args.name} has no public exports")
            if selected.get(args.name) == build:
                verify_builds(store, [build], host, builder.verified if building else None,
                              diagnostics=args.diagnostics, failure=failure)
                print(f"{args.name} already active at {build[2]}")
                return 0
            selected[args.name] = build
        verify_builds(store, selected.values(), host, builder.verified if building else None,
                      diagnostics=args.diagnostics, failure=failure)
        if failure is not None:
            failure.step("activation", build)
        print(f"active profile {store.activate(selected.values(), active)}")
        return 0


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupted)
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("kervlo: interrupted", file=sys.stderr)
        sys.exit(130)
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError, RuntimeError) as error:
        print(f"kervlo: {error}", file=sys.stderr)
        sys.exit(1)
