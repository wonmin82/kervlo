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

from audit import Audit, output
from source import archive, digest, extract, https, metadata, verify_signature
from store import (
    ID, NAME, RECORD, VERSION, Store, checked, confined, directory, exists,
    exports, identity_hash, inventory, marker, matches, mode_safe_home, purge, ref,
    require, token, write_data, managed_root,
)


ROOT = Path(__file__).resolve().parent.parent
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
INSTALL_TOOLS = {"bash", "cat", "chmod", "cp", "install", "mkdir", "sh"}
NATIVE_BUILD_TOOLS = set("""
awk basename bzip2 cksum cmp comm cut date diff dirname echo env expr false
file find getconf grep gzip head hostname ln ls mktemp mv od paste printf pwd
readlink rm rmdir sed sort stat strip tail tar tee test touch tr true uname uniq wc xargs
""".split())
MAKE_ADAPTERS = {"make", "autotools", "cmake"}
EXPORT_FIELDS = ("bin", "man", "helpers", "wrappers")
RECIPE_FIELDS = {"version", "url", "sha256", "adapter", "upstream", "tag_pattern",
                 "disabled", "signature", "python_min", "python_embed", "native", "provenance"}
RECIPE_LISTS = {"build", "runtime", "host", "bin", "man", "helpers", "wrappers", "patch", "extra"}


def system_tool(name):
    path = shutil.which(name, path=SYSTEM_PATH)
    require(path is not None, f"missing host tool {name}; provision it on the system PATH")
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


def toolchain(host):
    if host["os"] == "Darwin":
        xcrun = system_tool("xcrun")
        tools = {name: output(xcrun, "--sdk", "macosx", "--find", tool).strip()
                 for name, tool in (("cc", "clang"), ("cxx", "clang++"), ("ld", "ld"),
                                    ("ar", "ar"), ("ranlib", "ranlib"), ("nm", "nm"))}
        sdk = output(xcrun, "--sdk", "macosx", "--show-sdk-path").strip()
        sdk_version = output(xcrun, "--sdk", "macosx", "--show-sdk-version").strip()
        require((Path(sdk) / "usr" / "include" / "stdio.h").is_file(), f"incomplete Apple SDK: {sdk}")
        abi = "Apple SDK libc++ and libSystem"
    else:
        tools = {key: system_tool(name) for key, name in
                 (("cc", "gcc"), ("cxx", "g++"), ("ld", "ld"),
                  ("ar", "ar"), ("ranlib", "ranlib"), ("nm", "nm"))}
        from audit import ELF_LOADERS

        require(Path(ELF_LOADERS[host["arch"]]).is_file(), "native glibc loader is required")
        abi = output(system_tool("getconf"), "GNU_LIBC_VERSION").strip()
        require(abi.startswith("glibc "), "glibc-based Linux is required")
        sdk, sdk_version = "", ""
        require(Path("/usr/include/stdio.h").is_file(), "missing Linux libc development headers")
    for path in tools.values():
        require(Path(path).is_absolute() and os.access(path, os.X_OK)
                and re.fullmatch(r"/[A-Za-z0-9_./+-]+", path), f"unsupported host tool path: {path}")
    triple = output(tools["cc"], "-dumpmachine").strip()
    target = triple.split("-", 1)[0]
    require({"aarch64": "arm64"}.get(target, target) == host["arch"], f"non-native compiler: {triple}")
    require(output(tools["cxx"], "-dumpmachine").strip() == triple, "C and C++ targets disagree")
    return {**host, "tools": tools, "sdk": sdk, "sdk_version": sdk_version, "abi": abi,
            "host_release": platform.release(), "compiler_target": triple,
            "compiler": [output(tools[key], "--version").strip() for key in ("cc", "cxx")],
            "tool_digests": {name: digest(Path(path)) for name, path in tools.items()},
            "python": [sys.executable, platform.python_version()]}


def recipe(name):
    token(NAME, name, "package name")
    path = ROOT / "packages" / f"{name}.sh"
    require(path.is_file() and not path.is_symlink(), f"no trusted recipe for {name}")
    recipe_digest = digest(path)
    raw = subprocess.check_output(["/bin/bash", "-p", str(ROOT / "lib/build.sh"), "describe", name],
                                  env={**os.environ, "KERVLO_OS": platform.system()})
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
    if "signature" in result:
        signature_url, _, fingerprint = result["signature"].partition(" ")
        https(signature_url)
        require(re.fullmatch(r"[0-9A-F]{40}", fingerprint), f"invalid signer fingerprint: {name}")
    if "python_min" in result:
        require(re.fullmatch(r"3\.[0-9]+", result["python_min"]), f"invalid Python minimum: {name}")
    require(result.get("python_embed", "yes") == "yes", f"invalid Python embedding field: {name}")
    require(result["adapter"] in ("make", "autotools", "cmake", "bootstrap", "custom", "script"),
            f"unrecognized build adapter: {name}")
    exports({key: result[key] for key in EXPORT_FIELDS})
    for dependency in result["build"] + result["runtime"]:
        token(NAME, dependency, "dependency name")
    require(not set(result["build"]) & set(result["runtime"]), f"duplicate build/runtime dependency: {name}")
    require(result.get("native", "yes") in ("yes", "no"), f"invalid native field: {name}")
    https(result["provenance"])
    for tool in result["host"]:
        token(NAME, tool, "host tool")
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


def check_updates(recipes):
    failed = False
    for name, package in recipes.items():
        try:
            data = metadata(package["upstream"])
            if package["upstream"].startswith(("https://api.github.com/", "https://gitlab.gnome.org/api/")):
                release = json.loads(data)
                data = release["tag_name"] if isinstance(release, dict) else "\n".join(tag["name"] for tag in release)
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


def bounded_jobs(key, default):
    value = os.environ.get(key) or str(default)
    require(re.fullmatch(r"[0-9]{1,4}", value) and 1 <= int(value) <= 1024, f"invalid {key}: {value!r}")
    return int(value)


def verifier_paths():
    verifier = os.environ.get("KERVLO_GPGV") or shutil.which("gpgv", path=SYSTEM_PATH)
    keyring = os.environ.get("KERVLO_KEYRING")
    require(verifier and keyring, "signed recipes require gpgv and KERVLO_KEYRING for the upstream release key")
    for value in (verifier, keyring):
        path = Path(value)
        require(path.is_absolute(), f"signature prerequisite must be an absolute path: {path}")
        info = path.resolve(strict=True).stat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid in (0, os.getuid())
                and not info.st_mode & 0o7022, f"unsafe signature prerequisite: {path}")
    require(os.access(verifier, os.X_OK), f"signature verifier is not executable: {verifier}")
    return verifier, keyring


def options(host):
    jobs = bounded_jobs("KERVLO_JOBS", min(os.cpu_count() or 1, 1024))
    link = bounded_jobs("KERVLO_LINK_JOBS", 1)
    target = os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")
    require(target in ("", "X86", "AArch64"), "KERVLO_LLVM_EXTRA_TARGET must be X86 or AArch64")
    native = "X86" if host["arch"] == "x86_64" else "AArch64"
    return jobs, link, target if target != native else ""


def python_embedding(host):
    include = Path(sysconfig.get_path("include")) / "Python.h"
    platform_include = Path(sysconfig.get_path("platinclude")) / "pyconfig.h"
    config_dir = Path(sysconfig.get_config_var("LIBPL") or "")
    libdir = Path(sysconfig.get_config_var("LIBDIR") or "")
    prefix = Path(sys.prefix)
    candidates = [libdir / name for key in ("LDLIBRARY", "INSTSONAME")
                  if (name := sysconfig.get_config_var(key)) and ".a" != Path(name).suffix]
    framework = sysconfig.get_config_var("PYTHONFRAMEWORK")
    if framework:
        candidates.append(prefix / framework)
    library = next((path.resolve(strict=True) for path in candidates
                    if path.is_absolute() and path.is_file()), None)
    require(library and include.is_file() and platform_include.is_file() and config_dir.is_absolute()
            and (config_dir / "Makefile").is_file()
            and Path(sysconfig.get_path("stdlib")).is_dir(),
            "Vim requires host Python development files, a shared library and standard library")
    for path in (include, platform_include, config_dir, prefix, library):
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(path))
                and not any(part.startswith(("work-", "stage-", "bootstrap-")) for part in path.parts),
                f"unsupported Python development path: {path}")
    info = library.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid in (0, os.getuid()) and not info.st_mode & 0o022,
            f"unsafe host Python library: {library}")
    inspector = Audit(host, prefix, prefix, [], package_root=prefix)
    if host["os"] == "Linux":
        inspector.elf_arch(library)
    else:
        require(host["arch"] in output("lipo", "-archs", str(library)).split(),
                f"host Python library lacks the native architecture: {library}")
    return {"library": str(library), "checksum": digest(library), "header": digest(include),
            "platform_header": digest(platform_include),
            "config": str(config_dir), "prefix": str(prefix)}


def spawn(command, environment, work):
    child = subprocess.Popen(command, env=environment, cwd=work, start_new_session=True)
    try:
        status = child.wait()
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        raise
    if status:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM)
        raise subprocess.CalledProcessError(status, command)


class Builder:
    def __init__(self, store, host, recipes):
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", sys.executable),
                "build Python interpreter path must use portable path characters")
        self.store = store
        self.host = host
        self.native_host = None
        self.recipes = recipes
        self.jobs, self.link_jobs, self.extra_target = options(host)
        self.engine = {file.relative_to(ROOT).as_posix(): digest(file) for file in
                       sorted([ROOT / "bin/kervlo", *ROOT.glob("lib/*.py"), ROOT / "lib/build.sh"])}
        self.plan = {}
        self.visiting = []
        self.verified = set()

    def visit(self, name):
        package = self.recipes.get(name)
        require(package is not None, f"missing recipe: {name}")
        require(name not in self.visiting, f"dependency cycle: {' -> '.join([*self.visiting, name])}")
        require("disabled" not in package, f"{name} unavailable: {package.get('disabled', '')}")
        if name in self.plan:
            return self.plan[name][0]
        self.visiting.append(name)
        dependencies = {}
        for kind in ("build", "runtime"):
            dependencies[kind] = [self.visit(item) for item in package[kind]]
        self.visiting.pop()
        patches = {}
        for patch in package["patch"]:
            path = ROOT / "patches" / name / package["version"] / patch
            require(path.is_file() and not path.is_symlink() and inside_repo(path), f"missing patch: {path}")
            patches[patch] = digest(path)
        sources = [(package["url"], package["sha256"]), *(item.rsplit(" ", 1) for item in package["extra"])]
        build_host = {**self.host, "python": [sys.executable, platform.python_version()]}
        if needs_native(package):
            if self.native_host is None:
                self.native_host = toolchain(self.host)
            build_host = self.native_host
        if package.get("python_embed"):
            build_host = {**build_host, "python_embed": python_embedding(self.host)}
        build_options = {"extra_target": self.extra_target} if name == "llvm" else {}
        identity = {"schema": 2, "name": name, "version": package["version"], "source": sources,
                    "recipe": package["digest"], "patches": patches,
                    "engine": self.engine, "host": build_host, "options": build_options,
                    "runtime": dependencies["runtime"], "build_only": dependencies["build"],
                    "prefix_root": str(self.store.root), "signature": package.get("signature"),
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
                verify_builds(self.store, [build], self.host, self.verified)
                print(f"reuse {build[0]} {build[1]} {build[2]}", file=sys.stderr)
                return
            identity = self.plan[build[0]][1]
            for dependency in identity["build_only"] + identity["runtime"]:
                include(ref(list(dependency)))

        include(requested)
        pending = {}
        for build, identity, package in self.plan.values():
            if build in needed and build not in self.verified:
                pending[build] = (requirements(build[0], package, self.host), identity, package)
        if not pending:
            return
        require(self.store.cache is not None, "cache not initialized")
        self.store.cache = managed_root(self.store.cache.parent, True, "cache")
        work_root = self.store.cache / "work"
        downloads = self.store.cache / "downloads"
        for path in (work_root, downloads):
            directory(path, True, private=True)
        for build, (tools, identity, package) in pending.items():
            direct = [ref(list(item)) for item in identity["runtime"]]
            used = direct + [ref(list(item)) for item in identity["build_only"]]
            verify_builds(self.store, used, self.host, self.verified)
            runtime = [self.store.prefix(item) for item in self.store.dependencies(direct)]
            prefix = self.store.prefix(build)
            directory(prefix.parent, True, private=True)
            print(f"build {build[0]} {build[1]} {build[2]}", file=sys.stderr)
            inputs = [archive(downloads, url, sha, lambda path: checked(path, stat.S_ISREG, private=True))
                      for url, sha in identity["source"]]
            with self.store.scratch(work_root, "work") as work:
                if identity["signature"]:
                    url, fingerprint = identity["signature"].split()
                    verify_signature(inputs[0], url, fingerprint, *verifier_paths(), work)
                with self.store.scratch(self.store.state / "staging", "stage") as stage:
                    self.build(build, identity, package, prefix, runtime, inputs, work, stage, tools)
            self.verified.add(build)

    def build(self, build, identity, package, prefix, runtime, inputs, work, stage, tools):
        dest = stage / "dest"
        dest.mkdir()
        image = dest / prefix.relative_to("/")
        unpack = work / "source"
        unpack.mkdir()
        source = inputs[0] if package["adapter"] == "script" else extract(inputs[0], unpack)
        env = self.environment(identity, prefix, runtime, work, tools)
        env.update(KERVLO_SOURCE=str(source), KERVLO_DESTDIR=str(dest),
                   KERVLO_IMAGE=str(image), KERVLO_PREFIX=str(prefix), KERVLO_WORK=str(work))
        for index, extra in enumerate(inputs[1:]):
            target = work / f"extra{index}"
            target.mkdir()
            env[f"KERVLO_EXTRA_{index}"] = str(extract(extra, target, single_root=False))
        for patch, expected in identity["patches"].items():
            patch_path = ROOT / "patches" / build[0] / build[1] / patch
            require(inside_repo(patch_path) and not patch_path.is_symlink()
                    and digest(patch_path) == expected, f"patch changed during planning: {patch_path}")
            with patch_path.open("rb") as stream:
                subprocess.run([tools["patch"], "-p1", "-f"], stdin=stream, cwd=source, env=env, check=True)
        recipe_path = ROOT / "packages" / f"{build[0]}.sh"
        require(not recipe_path.is_symlink() and digest(recipe_path) == identity["recipe"],
                f"recipe changed during planning: {build[0]}")
        spawn(["/bin/bash", "-p", str(ROOT / "lib/build.sh"), "build", build[0]], env, work)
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
        self.store.export_targets(image, declared)
        Audit(self.host, image, prefix, runtime, package_root=self.store.packages).inspect(image, [work, stage], declared)
        write_data(image / RECORD, {"schema": 1, "build": build, "identity": identity,
                                    "exports": declared, "files": files})
        (image / RECORD).chmod(0o400)
        image.chmod(0o500)
        require(not exists(prefix), f"installation prefix appeared while building: {prefix}")
        image.rename(prefix)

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
        (tools / "python3").symlink_to(sys.executable)
        env = {f"KERVLO_HOST_{name.upper()}": path for name, path in paths.items() if name in ("make", "perl")}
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
                   KERVLO_JOBS=str(self.jobs), KERVLO_LINK_JOBS=str(self.link_jobs),
                   KERVLO_LLVM_EXTRA_TARGET=identity["options"].get("extra_target", ""),
                   KERVLO_ARCH=self.host["arch"], KERVLO_OS=self.host["os"],
                   KERVLO_PYTHON=sys.executable)
        if build_host.get("sdk"):
            env["SDKROOT"] = build_host["sdk"]
        if embed := build_host.get("python_embed"):
            env.update(KERVLO_PYTHON_LIBRARY=embed["library"], KERVLO_PYTHON_CONFIG=embed["config"])
        return env


def inside_repo(path):
    return ROOT in path.resolve(strict=True).parents


def verify_builds(store, builds, host, verified=None):
    if verified is None:
        verified = set()
    dependencies = store.dependencies(build for build in builds if build not in verified)
    for build, record in dependencies.items():
        if build in verified:
            continue
        prefix = store.prefix(build)
        identity = record["identity"]
        require(all(identity["host"].get(key) == value for key, value in host.items()),
                f"installation platform differs from current host: {prefix}")
        if host["os"] == "Linux" and identity["host"].get("abi"):
            recorded = identity["host"]["abi"]
            current = output(system_tool("getconf"), "GNU_LIBC_VERSION").strip()
            pattern = r"glibc ([0-9]+)\.([0-9]+)"
            old, new = re.fullmatch(pattern, recorded), re.fullmatch(pattern, current)
            require(old and new and old[1] == new[1] and int(old[2]) <= int(new[2]),
                    f"installed build requires {recorded}, current host reports {current}: {prefix}")
        if embed := identity["host"].get("python_embed"):
            require(isinstance(embed, dict) and embed == python_embedding(host),
                    f"select the original host Python development installation for {prefix}")
        store.record(build, verify=True)
        direct = [ref(item) for item in identity["runtime"]]
        runtime = [store.prefix(item) for item in store.dependencies(direct)]
        forgotten = [store.root / "state/staging", store.root.parent.parent / ".cache/kervlo/work"]
        Audit(host, prefix, prefix, runtime, package_root=store.packages).inspect(prefix, forgotten, record["exports"])
        verified.add(build)


def active_builds(store, active):
    return {build[0]: build for build in store.profile(active)[1]} if active else {}


def exact_build(store, name, build_id):
    candidates = [build for build, _ in store.builds(name) if build[2] == build_id]
    require(len(candidates) == 1, f"expected one installed build of {name} with ID {build_id}")
    return candidates[0]


def retained(store):
    return {path.name: store.profile(path.name) for path in sorted(store.profiles.iterdir())}


def remove(store, name, build_id):
    build = exact_build(store, name, build_id)
    for _, builds in retained(store).values():
        require(build not in store.dependencies(builds), f"build is protected by a retained profile: {build_id}")
    for other, _ in store.builds():
        if other != build:
            require(build not in store.dependencies([other]), f"build is required by {other[0]} {other[2]}")
    store.record(build, verify=True)
    prefix = store.prefix(build)
    with store.scratch(store.state / "staging", "stage") as scratch:
        prefix.rename(scratch / "removed")
    print(f"removed {name} {build_id}")


def release_history(store, active):
    for profile in retained(store):
        if profile != active:
            require(store.active() == active, "active profile changed while releasing rollback history")
            with store.scratch(store.state / "staging", "stage") as scratch:
                (store.profiles / profile).rename(scratch / "profile")
    print("released inactive rollback profiles")


def clean(store):
    targets = [(store.state / "staging", "stage")]
    if store.cache is not None and exists(store.cache):
        targets.append((store.cache / "work", "work"))
        downloads = store.cache / "downloads"
        if exists(downloads):
            directory(downloads, private=True)
            for item in sorted(downloads.iterdir()):
                if matches(ID, item.name) or re.fullmatch(r"\.part-[a-z0-9_]{8}", item.name):
                    checked(item, stat.S_ISREG, private=True)
                    item.unlink()
                else:
                    print(f"preserved unrecognized cache entry: {item}", file=sys.stderr)
    for parent, role in targets:
        if not exists(parent):
            continue
        directory(parent, private=True)
        for item in sorted(parent.iterdir()):
            if re.fullmatch(rf"{role}-[a-z0-9_]{{8}}", item.name):
                directory(item, private=True)
                marker(item, role)
                purge(item, frozen=role == "stage")
            else:
                print(f"preserved unrecognized scratch entry: {item}", file=sys.stderr)
    print("cleaned verified scratch data and download cache")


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


def needs_native(package):
    return package["adapter"] != "script" and package.get("native") != "no"


def requirements(name, package, host):
    if "python_min" in package:
        minimum = tuple(map(int, package["python_min"].split(".")))
        require(sys.version_info[:2] >= minimum, f"{name} requires Python {package['python_min']}+; set KERVLO_PYTHON")
    if "signature" in package:
        verifier_paths()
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
            system_tool("readelf")
    system_tool("curl")
    paths = {tool: system_tool(tool) for tool in sorted(tools)}
    if "make" in paths:
        require(output(paths["make"], "--version").startswith("GNU Make"), f"{name} requires GNU Make")
    return paths


def doctor(host, recipes):
    print(f"Core: Bash 3.2+ | Python {platform.python_version()} | {host['os']} {host['arch']}")
    try:
        system_tool("curl")
        current = toolchain(host)
        print(f"Native adapter: {current['abi']} | {current['compiler_target']}")
        if current["sdk"]:
            print(f"Apple SDK {current['sdk_version']} at {current['sdk']}")
        status = 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Core download or native adapter requirement: {error}", file=sys.stderr)
        status = 1
    for name, item in recipes.items():
        if "disabled" in item:
            print(f"{name} unavailable: {item['disabled']}")
            continue
        try:
            requirements(name, item, host)
            if item.get("python_embed"):
                python_embedding(host)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"{name} build prerequisite: {error}", file=sys.stderr)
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
        "doctor": "inspect host build prerequisites",
        "check": "read upstream release metadata without changing Kervlo state",
        "install": "install the reviewed pin and activate its exports",
        "upgrade": "build the reviewed pin for an active package and switch its exports",
        "activate": "activate an eligible installation by full build ID",
        "deactivate": "remove package exports from the active profile",
        "rollback": "activate an older build from retained profile history",
        "remove": "remove a managed installation with no references",
        "verify": "check installed files and native loader references",
        "clean": "clear managed cache and interrupted scratch data",
        "install-cli": "link this checkout at ~/.local/bin/kervlo",
    }.items():
        child = commands.add_parser(command, help=help_text, description=help_text)
        if command in ("install", "upgrade", "activate", "deactivate", "rollback", "remove", "verify"):
            child.add_argument("name", metavar="NAME")
        if command in ("activate", "remove"):
            child.add_argument("build_id", metavar="BUILD-ID")
        if command == "clean":
            child.add_argument("--release-rollback", action="store_true", help="release inactive rollback history instead of cleaning caches")
    args = parser.parse_args()
    for pattern, value, label in ((NAME, getattr(args, "name", None), "name"),
                                  (ID, getattr(args, "build_id", None), "build ID")):
        if value is not None and not matches(pattern, value):
            parser.error(f"invalid {label}: {value!r}")
    return args


def main():
    require(os.geteuid() != 0 and os.geteuid() == os.getuid(), "run as an ordinary user")
    require(sys.version_info >= (3, 9), "Python 3.9 or later is required")
    args = arguments()
    command = args.command
    host = host_platform()
    if command in ("doctor", "check"):
        recipes = catalog()
        return doctor(host, recipes) if command == "doctor" else check_updates(recipes)
    home = mode_safe_home()
    if command == "install-cli":
        install_cli(home)
        return 0
    building = command in ("install", "upgrade")
    write = command not in ("list", "verify")
    # Resolve and reject unavailable build requests before creating any managed directories.
    recipes = catalog() if building or command == "list" else {}
    if building:
        require(args.name in recipes, f"no trusted recipe for {args.name}")
        require("disabled" not in recipes[args.name], f"{args.name} unavailable: {recipes[args.name].get('disabled', '')}")
    uses_cache = building or (command == "clean" and not args.release_rollback)
    store = Store(home, write=command == "install", cache=uses_cache)
    if command == "clean" and not exists(store.root):
        return 0
    with store.locked(write):
        active = store.active()
        selected = active_builds(store, active)
        if command == "list":
            for name, item in recipes.items():
                status = item.get("disabled", "available")
                print(f"recipe\t{name}\t{item['version']}\t{status}")
            for build, _ in store.builds():
                print("\t".join(["active" if selected.get(build[0]) == build else "installed", *build]))
            return 0
        if command == "verify":
            builds = [build for build, _ in store.builds(args.name)]
            require(builds, f"no installed builds of {args.name}")
            verify_builds(store, builds, host)
            print(f"verified {len(builds)} installation(s) of {args.name}")
            return 0
        if command == "remove":
            remove(store, args.name, args.build_id)
            return 0
        if command == "clean":
            if args.release_rollback:
                release_history(store, active)
            else:
                clean(store)
            return 0
        if building:
            if command == "upgrade":
                require(args.name in selected, f"{args.name} is not active; use install first")
            builder = Builder(store, host, recipes)
            build = builder.visit(args.name)
            builder.install(build)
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
            require(args.name in selected, f"{args.name} is not active")
            del selected[args.name]
        else:
            require(any(store.record(build)["exports"].values()), f"{args.name} has no public exports")
            if selected.get(args.name) == build:
                verify_builds(store, [build], host, builder.verified if building else None)
                print(f"{args.name} already active at {build[2]}")
                return 0
            selected[args.name] = build
        verify_builds(store, selected.values(), host, builder.verified if building else None)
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
