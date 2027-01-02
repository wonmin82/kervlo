"""Pin the selected host runtime files and recheck them without executing launchers."""

import _imp
import ast
from hashlib import sha256
import os
import platform
import re
import stat
import subprocess
import sys
import sysconfig
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from engine import python_launcher
from source import digest, stream_digest
from store import SYSTEM_TOOL_DIRS, require


SYSTEM_PATH = os.pathsep.join(SYSTEM_TOOL_DIRS)
PROBE_ENV = {"PATH": SYSTEM_PATH, "LC_ALL": "C"}
# The pinned Git release's INSTALL file calls out these modules on minimal Perl installations.
GIT_PERL_MODULES = ("Digest::MD5", "File::Spec", "File::Temp", "Net::Domain", "Net::SMTP", "Time::HiRes")


class HostPathError(ValueError):
    """Keep the reviewed reason separate from paths and account details."""

    def __init__(self, message, reason):
        super().__init__(message)
        self.reason = reason


def host_path_error(path, info, kind, reason, selected):
    types = {stat.S_IFREG: "regular file", stat.S_IFDIR: "directory", stat.S_IFLNK: "symbolic link",
             stat.S_IFIFO: "FIFO", stat.S_IFSOCK: "socket", stat.S_IFCHR: "character device",
             stat.S_IFBLK: "block device"}
    origin = f" (selected path {selected})" if selected is not None and selected != path else ""
    return HostPathError(f"unsafe host {kind} {path}{origin}: {reason} "
                         f"[type {types.get(stat.S_IFMT(info.st_mode), 'unknown')}, "
                         f"mode {stat.S_IMODE(info.st_mode):04o}, owner UID {info.st_uid}, group GID {info.st_gid}, "
                         f"current UID {os.getuid()}, primary GID {os.getgid()}]", reason)


def check_host_permissions(path, info, *, directory=False, selected=None):
    kind = "parent/tool directory" if directory else "runtime/tool file"
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    uid, gid = os.getuid(), os.getgid()
    mode = info.st_mode
    if not expected(mode):
        reason = f"unexpected file type; expected {'a directory' if directory else 'a regular file'}"
    elif info.st_uid not in (0, uid):
        reason = "unexpected owner; expected root or the current user"
    elif not directory and mode & 0o7000:
        reason = "disallowed special file mode bits"
    elif mode & stat.S_IWOTH:
        reason = "other-write permission is enabled"
    elif mode & stat.S_IWGRP:
        if info.st_uid == 0:
            reason = "group write on a root-owned path"
        elif info.st_gid != gid:
            reason = "group write on a path outside the current primary group"
        elif uid != os.geteuid() or gid != os.getegid():
            reason = "group write requires matching real and effective user and group IDs"
        else:
            return
    else:
        return
    raise host_path_error(path, info, kind, reason, selected)


def check_host_directory(path, info, *, selected=None):
    check_host_permissions(path, info, directory=True, selected=selected)


def optional_host_absent(path):
    """Check each directory and alias before accepting an absent interpreter leaf."""
    return resolve_host_path(path, optional_leaf=True) is None


def resolve_host_path(path, *, optional_leaf=False, allow_parent=False, observe=None, check_link=None, check_path=None):
    """Resolve host path components with ownership and directory checks at each hop."""
    require(path.is_absolute() and (allow_parent or ".." not in path.parts),
            f"expected stable absolute host path: {path}")
    parent = Path("/")
    check_host_directory(parent, parent.lstat(), selected=path)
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
        if observe is not None:
            observe(entry, info)
        if stat.S_ISLNK(info.st_mode):
            aliases += 1
            if info.st_uid not in (0, os.getuid()) or aliases > 40:
                reason = "too many link hops" if aliases > 40 else "unexpected symbolic link owner"
                raise host_path_error(entry, info, "path link", reason, path)
            # Once the interpreter itself is a link, a missing target is an error.
            if not remaining:
                allow_missing_leaf = False
                if check_path is not None:
                    check_path(entry)
            try:
                target = Path(os.readlink(entry))
            except OSError as error:
                if observe is not None:
                    reason = "observed host alias changed"
                    raise HostPathError(reason, reason) from error
                raise
            if check_link is not None:
                check_link(entry, target)
            if target.is_absolute():
                parent = Path("/")
            remaining.extendleft(reversed(target.parts[1:] if target.is_absolute() else target.parts))
            if check_path is not None:
                check_path(parent.joinpath(*remaining))
        elif remaining:
            check_host_directory(entry, info, selected=path)
            parent = entry
        else:
            return entry
    return parent


def host_file(path, *, executable=False, observe=None, check_link=None, check_path=None):
    try:
        resolved = resolve_host_path(path, observe=observe, check_link=check_link, check_path=check_path)
        try:
            info = resolved.lstat()
        except FileNotFoundError as error:
            if observe is not None:
                reason = "host file disappeared after resolution"
                raise HostPathError(reason, reason) from error
            raise
    except FileNotFoundError as error:
        raise FileNotFoundError(error.errno, f"missing host tool or runtime path while resolving {path}",
                                error.filename or str(path)) from error
    check_host_permissions(resolved, info, selected=path)
    if observe is not None:
        observe(resolved, info)
    if executable and not os.access(path, os.X_OK):
        raise host_path_error(resolved, info, "runtime/tool file", "host tool is not executable", path)
    return resolved


def checked_tool_digest(path, cache):
    """Reuse bytes only for a stable file during one input check. Validate every alias."""
    def key(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)

    resolved = host_file(path, executable=True)
    expected = key(resolved.lstat())
    fd = os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        check_host_permissions(resolved, info, selected=path)
        require(key(info) == expected, f"tool replaced before hashing: {path}")
        actual = cache.get(expected)
        if actual is None:
            actual = stream_digest(stream)
        require(host_file(path, executable=True) == resolved and key(os.fstat(fd)) == expected
                and key(resolved.lstat()) == expected, f"tool changed during input check: {path}")
        cache[expected] = actual
        return actual


def host_directory(path, *, observe=None, check_link=None):
    resolved = resolve_host_path(path, observe=observe, check_link=check_link)
    check_host_directory(resolved, resolved.lstat(), selected=path)
    return resolved


def equipment_file(path, name):
    """Read the same canonical, bounded input for policy review and isolated copying."""
    limit = 4 << 20
    require(path.is_absolute() and host_file(path) == path, "noncanonical equipment path")
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o7022
            and 0 < info.st_size <= limit, "unsafe equipment type, mode, size or link count")
    if name == "key":
        require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600,
                "expected an account-owned mode-0600 private key")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(os.path.samestat(info, opened) and info.st_ctime_ns == opened.st_ctime_ns,
                "equipment changed before reading")
        content = stream.read(limit + 1)
        final = path.lstat()
        require(host_file(path) == path and os.path.samestat(final, opened)
                and final.st_ctime_ns == os.fstat(stream.fileno()).st_ctime_ns == opened.st_ctime_ns
                and len(content) == opened.st_size, "equipment changed while reading")
    return content


def equipment_gpg_digest(path):
    require(host_file(path, executable=True) == path and not path.lstat().st_mode & 0o022,
            "expected a canonical GnuPG executable")
    return checked_tool_digest(path, {})


def mirror_directories(mirror):
    require(mirror.is_absolute(), "expected absolute Repo mirror path")
    stamps = {}
    for path in (mirror, mirror / "repo.git", mirror / "manifest.git"):
        info = path.lstat()
        require(host_directory(path) == path and not info.st_mode & 0o022
                and os.access(path, os.R_OK | os.X_OK), "unsafe or inaccessible Repo mirror directory")
        final = path.lstat()
        require(os.path.samestat(info, final) and info.st_ctime_ns == final.st_ctime_ns,
                "Repo mirror directory changed")
        stamps[path] = info
    return stamps


def probe_stderr():
    # Python stream redirection does not change fd 2 in host tools. Only
    # install children may send their uncaptured output to the live pipe.
    return subprocess.DEVNULL if sys.argv[1:3] in (["dev", "build"], ["dev", "verify"]) else None


def probe(path, *args):
    host_file(Path(path), executable=True)
    return subprocess.check_output([path, *args], cwd="/", env=PROBE_ENV, text=True, timeout=20,
                                   stderr=probe_stderr()).strip()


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


@contextmanager
def runtime_context(kind, version=""):
    try:
        yield
    except ValueError as error:
        label = f"{kind} {version}" if version else kind
        raise ValueError(f"external runtime {label}: {error}") from error


def capture_runtime(name, package, host, embed=None):
    external = {}
    for kind in package["external"]:
        if kind == "perl":
            with runtime_context(kind):
                path = "/usr/bin/perl"
                external[kind] = {"file": fingerprint(path, executable=True), "version": perl_version(path),
                                  "minimum": package["perl_min"], "modules": perl_modules(path)}
            continue
        version = platform.python_version()
        with runtime_context(kind, version):
            require(sys.implementation.name == "cpython"
                    and {"aarch64": "arm64"}.get(platform.machine(), platform.machine()) == host["arch"],
                    f"{name} requires native CPython")
            require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", sys.executable),
                    f"{name} requires an absolute Python executable path with portable build-path characters: "
                    f"{sys.executable}")
            library = Path(embed["library"]) if embed else python_library()
            stdlib = Path(sysconfig.get_path("stdlib"))
            spec = {"file": fingerprint(sys.executable, executable=True), "version": version,
                    "minimum": package.get("python_min", "3.9"), "arch": host["arch"],
                    "stdlib": fingerprint(stdlib / "encodings" / "__init__.py"),
                    "library": fingerprint(library) if library else None}
            if kind == "python-embed":
                spec.update(abi=sysconfig.get_config_var("SOABI"), prefix=sys.prefix)
                require(spec["abi"] and spec["library"], "Vim requires an identifiable shared CPython ABI")
            else:
                spec["launcher"] = python_launcher(name, package["config"]["build"]["profile"])
            external[kind] = spec
    return external


def embedding_abi(spec, *, inspect_source=False):
    """Use the pinned standard library without importing its code or launching a recorded executable."""
    prefix = host_directory(Path(spec["prefix"]))
    marker = Path(spec["stdlib"]["path"])
    require(marker.parts[-2:] == ("encodings", "__init__.py"), "invalid Python standard library marker")
    if (os.path.samefile(sys.executable, spec["file"]["resolved"])
            and os.path.samefile(sys.prefix, prefix)
            and os.path.samefile(sysconfig.get_path("stdlib"), marker.parent.parent)):
        require(platform.python_version() == spec["version"], "pinned CPython version changed")
        abi = sysconfig.get_config_var("SOABI")
        source = live_configuration(spec, marker, abi) if inspect_source else None
        return abi, source

    # Only aliases of one configuration file within this pinned standard library are admissible.
    stdlib = host_directory(marker.parent.parent)
    require(stdlib == Path(spec["stdlib"]["resolved"]).parent.parent, "ambiguous pinned standard library")
    version = ".".join(spec["version"].split(".")[:2])
    candidates = {}
    for path in stdlib.iterdir():
        if not path.match("_sysconfigdata_*.py"):
            continue
        resolved = host_file(path)
        require(stdlib in resolved.parents, f"Python configuration escapes the pinned library: {path}")
        info = resolved.lstat()
        candidates[(info.st_dev, info.st_ino)] = resolved
    require(len(candidates) == 1, f"missing or ambiguous pinned CPython configuration under {stdlib}")
    expected, resolved = candidates.popitem()
    return read_configuration(resolved, resolved, expected, version)


def live_configuration(spec, marker, abi):
    """Inspect only the source already selected by the running CPython."""
    selector = getattr(sysconfig, "_get_sysconfigdata_name", None)
    if selector is None:
        require(not any(key.startswith("_sysconfigdata_") for key in sys.modules),
                "cannot determine the loaded CPython configuration selector")
    name = selector() if selector else None
    module = sys.modules.get(name)
    origin = getattr(getattr(module, "__spec__", None), "origin", None)
    version = ".".join(spec["version"].split(".")[:2])
    if origin in ("built-in", "frozen") or selector is None:
        # An embedded configuration has no source file to reopen. Check
        # the interpreter's compiled extension suffix independently of sysconfig.
        require(selector is None or _imp.is_builtin(name) or _imp.is_frozen(name),
                "unverified embedded CPython configuration")
        suffixes = tuple(_imp.extension_suffixes())
        require(f".{abi}.so" in suffixes, "compiled CPython extension suffix disagrees with SOABI")
        return name, origin, suffixes

    require(isinstance(origin, str) and origin.endswith(".py") and getattr(module, "__file__", None) == origin,
            "cannot identify selected CPython configuration source")
    path = Path(origin)
    stdlib = host_directory(marker.parent.parent)
    require(stdlib == Path(spec["stdlib"]["resolved"]).parent.parent, "ambiguous pinned standard library")
    resolved = host_file(path)
    require(stdlib in resolved.parents, "selected CPython configuration escapes the pinned library")
    info = resolved.lstat()
    disk_abi, stamp = read_configuration(path, resolved, (info.st_dev, info.st_ino), version)
    require(disk_abi == abi, "selected CPython configuration SOABI differs from running Python")
    return name, path, resolved, stamp


def read_configuration(path, resolved, expected, version):
    with os.fdopen(os.open(resolved, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        check_host_permissions(resolved, info)
        require(expected == (info.st_dev, info.st_ino), "Python configuration replaced")
        data = stream.read(1024 * 1024 + 1)
        require(len(data) <= 1024 * 1024, "oversized Python configuration")
        require(host_file(path) == resolved, "Python configuration alias changed")
        for current in (os.fstat(stream.fileno()), resolved.lstat()):
            require(os.path.samestat(info, current) and info.st_ctime_ns == current.st_ctime_ns
                    and info.st_mtime_ns == current.st_mtime_ns and info.st_size == current.st_size == len(data),
                    "Python configuration changed while reading")
    return literal_abi(data, version), (expected, info.st_ctime_ns, info.st_mtime_ns, sha256(data).digest())


def literal_abi(data, version):
    """Accept one assignment to a literal mapping, with no later code or ambiguous keys."""
    try:
        statements = ast.parse(data).body
    except (SyntaxError, RecursionError) as error:
        raise ValueError("invalid Python configuration") from error
    require(len(statements) == 1, "expected only one Python configuration assignment")
    node = statements[0]
    require(isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "build_time_vars"
            and isinstance(node.value, ast.Dict), "expected a literal build_time_vars dictionary")
    fields = {}
    for key, value in zip(node.value.keys, node.value.values):
        require(isinstance(key, ast.Constant) and isinstance(key.value, str),
                "dynamic or unpacked Python configuration key")
        require(key.value not in fields, f"duplicate Python configuration key: {key.value!r}")
        require(isinstance(value, ast.Constant), "nonliteral Python configuration value")
        fields[key.value] = value.value
    require(fields.get("VERSION") == version, "missing or mismatched pinned Python VERSION")
    abi = fields.get("SOABI")
    require(isinstance(abi, str) and abi, "missing or invalid pinned Python SOABI")
    return abi


def verify_external(requirements, host, *, expected_config=None):
    def version(text):
        return tuple(map(int, text.split(".")))

    for kind, spec in requirements.items():
        with runtime_context(kind, spec["version"]):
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
                    abi, source = embedding_abi(spec, inspect_source=expected_config is not None)
                    require(abi == spec["abi"], "pinned CPython embedding SOABI mismatch")
                    if expected_config is not None:
                        require(source == expected_config, "CPython configuration source changed since planning")


def openssl_directory():
    """Select before identification and repeat the same safety checks before Configure and publication."""
    preferred = Path("/etc/pki/tls")
    try:
        info = preferred.stat()
    except FileNotFoundError:
        if preferred.is_symlink() or (preferred.parent.is_symlink() and not preferred.parent.exists()):
            raise ValueError(f"broken certificate directory link: {preferred}")
    else:
        if stat.S_ISDIR(info.st_mode):
            host_directory(preferred)
            return str(preferred)
    fallback = Path("/etc/ssl")
    host_directory(fallback)
    return str(fallback)
