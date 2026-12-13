"""Pin the selected host runtime files and recheck them without executing launchers."""

import os
import platform
import re
import stat
import subprocess
import sys
import sysconfig
from collections import deque
from pathlib import Path

from source import digest
from store import SYSTEM_TOOL_DIRS, require


SYSTEM_PATH = os.pathsep.join(SYSTEM_TOOL_DIRS)
PROBE_ENV = {"PATH": SYSTEM_PATH, "LC_ALL": "C"}
# The pinned Git release's INSTALL file calls out these modules on minimal Perl installations.
GIT_PERL_MODULES = ("Digest::MD5", "File::Spec", "File::Temp", "Net::Domain", "Net::SMTP", "Time::HiRes")


def check_host_directory(path, info):
    require(stat.S_ISDIR(info.st_mode) and info.st_uid in (0, os.getuid()) and not info.st_mode & 0o022,
            f"unsafe host tool directory {path}: expected a directory owned by root or your user "
            "without group or other write permission")


def optional_host_absent(path):
    """Check each directory and alias before accepting an absent interpreter leaf."""
    check_host_directory(path.parent, path.parent.stat())
    return resolve_host_path(path, optional_leaf=True) is None


def resolve_host_path(path, *, optional_leaf=False, allow_parent=False):
    """Resolve host path components with ownership and directory checks at each hop."""
    require(path.is_absolute() and (allow_parent or ".." not in path.parts),
            f"expected stable absolute host path: {path}")
    parent = Path("/")
    check_host_directory(parent, parent.lstat())
    remaining = deque(path.parts[1:])
    aliases = 0
    allow_missing_leaf = optional_leaf
    while remaining:
        part = remaining.popleft()
        if part == "..":
            parent = parent.parent
            continue
        entry = parent / part
        try:
            info = entry.lstat()
        except FileNotFoundError:
            if not remaining and allow_missing_leaf:
                require(str(parent) in SYSTEM_TOOL_DIRS, f"absent interpreter resolves outside system tools: {entry}")
                return None
            raise
        if stat.S_ISLNK(info.st_mode):
            aliases += 1
            require(aliases <= 40 and info.st_uid in (0, os.getuid()),
                    f"unsafe or unresolvable host path link: {entry}")
            # Once the interpreter itself is a link, a missing target is an error.
            if not remaining:
                allow_missing_leaf = False
            target = Path(os.readlink(entry))
            if target.is_absolute():
                parent = Path("/")
            remaining.extendleft(reversed(target.parts[1:] if target.is_absolute() else target.parts))
        elif remaining:
            check_host_directory(entry, info)
            parent = entry
        else:
            return entry
    return parent


def host_file(path, *, executable=False):
    require(path.is_absolute() and ".." not in path.parts, f"expected stable absolute host path: {path}")
    resolved = path.resolve(strict=True)
    for parent in {*path.parents, *resolved.parents}:
        check_host_directory(parent, parent.stat())
    info = resolved.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid in (0, os.getuid()) and not info.st_mode & 0o7022,
            f"unsafe host runtime file {resolved}: expected a regular file owned by root or your user "
            "without special mode bits or group or other write permission")
    require(not executable or os.access(path, os.X_OK), f"host runtime tool is not executable: {path}")
    return resolved


def probe(path, *args):
    host_file(Path(path), executable=True)
    return subprocess.check_output([path, *args], cwd="/", env=PROBE_ENV, text=True, timeout=20).strip()


def perl_version(path):
    version = probe(path, "-e", 'print "$^V\\n";')
    require(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version), f"unrecognized Perl version at {path}")
    return version[1:]


def perl_modules(path):
    names = [module.replace("::", "/") + ".pm" for module in GIT_PERL_MODULES]
    options = ["-M" + module for module in GIT_PERL_MODULES]
    output = probe(path, *options, "-e", 'print map { "$INC{$_}\\n" } @ARGV;', "--", *names)
    files = output.splitlines()
    require(len(files) == len(names), f"unable to identify required Git Perl modules at {path}")
    return [fingerprint(file) for file in files]


def python_library():
    libdir = Path(sysconfig.get_config_var("LIBDIR") or "")
    candidates = [libdir / name for key in ("LDLIBRARY", "INSTSONAME")
                  if (name := sysconfig.get_config_var(key)) and Path(name).suffix != ".a"]
    if framework := sysconfig.get_config_var("PYTHONFRAMEWORK"):
        candidates.append(Path(sys.prefix) / framework)
    candidate = next((path for path in candidates if path.is_absolute() and path.is_file()), None)
    return host_file(candidate) if candidate is not None else None


def fingerprint(path, *, executable=False):
    resolved = host_file(Path(path), executable=executable)
    return {"path": str(path), "resolved": str(resolved), "sha256": digest(resolved)}


def check_fingerprint(item, *, executable=False):
    require(fingerprint(item["path"], executable=executable) == item,
            f"host runtime file changed: {item['path']}; rebuild against the current host tool")


def capture_runtime(name, package, host, embed=None):
    external = {}
    for kind in package["external"]:
        if kind == "perl":
            path = "/usr/bin/perl"
            external[kind] = {"file": fingerprint(path, executable=True), "version": perl_version(path),
                              "minimum": package["perl_min"], "modules": perl_modules(path)}
            continue
        require(sys.implementation.name == "cpython"
                and {"aarch64": "arm64"}.get(platform.machine(), platform.machine()) == host["arch"],
                f"{name} requires native CPython")
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", sys.executable),
                f"{name} requires an absolute Python executable path with portable build-path characters: "
                f"{sys.executable}")
        library = Path(embed["library"]) if embed else python_library()
        stdlib = Path(sysconfig.get_path("stdlib"))
        spec = {"file": fingerprint(sys.executable, executable=True), "version": platform.python_version(),
                "minimum": package.get("python_min", "3.9"), "arch": host["arch"],
                "stdlib": fingerprint(stdlib / "encodings" / "__init__.py"),
                "library": fingerprint(library) if library else None}
        if kind == "python-embed":
            spec.update(abi=sysconfig.get_config_var("SOABI"), prefix=sys.prefix)
            require(spec["abi"] and spec["library"], "Vim requires an identifiable shared CPython ABI")
        else:
            spec["launcher"] = f"bin/{name}"
        external[kind] = spec
    return external


def verify_external(requirements, host):
    def version(text):
        return tuple(map(int, text.split(".")))

    for kind, spec in requirements.items():
        path = spec["file"]["path"]
        require(version(spec["version"]) >= version(spec["minimum"]),
                f"{kind} at {path} is older than {spec['minimum']}")
        check_fingerprint(spec["file"], executable=True)
        if kind == "perl":
            for module in spec["modules"]:
                check_fingerprint(module)
        else:
            require(spec["arch"] == host["arch"], f"non-native Python recorded for {path}")
            check_fingerprint(spec["stdlib"])
            if spec["library"] is not None:
                check_fingerprint(spec["library"])
            if kind == "python-embed":
                prefix = Path(spec["prefix"])
                require(prefix.is_dir() and prefix.resolve().is_dir(),
                        f"Vim's recorded Python home is missing: {prefix}")
