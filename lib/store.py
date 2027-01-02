"""Owned paths, installation records, locks, and activation profiles."""

import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import stat
import sys
import tempfile
import uuid
from pathlib import Path

import console
from source import audit_checkpoint, digest, https, stream_digest, valid_input_path


NAME = re.compile(r"[a-z][a-z0-9-]{0,47}\Z")
VERSION = re.compile(r"[0-9][a-zA-Z0-9._-]{0,47}\Z")
ID = re.compile(r"[0-9a-f]{64}\Z")
PROFILE = re.compile(r"[0-9a-f]{32}\Z")
EXPORT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*\Z")
MAN = re.compile(r"share/man/man([1-9][a-z]?)/[A-Za-z0-9][A-Za-z0-9_.+-]*\.\1(?:\.gz)?\Z")
BUILD_DIR = re.compile(rf"({VERSION.pattern[:-2]})-({ID.pattern[:-2]})\Z")
GENERATION = ".kervlo-generation"
FORMAT = b"kervlo store 1\n"
MARKER = ".kervlo-owner"
RECORD = ".kervlo.json"
UID = os.getuid()
SEALED_ROOT = 0o500
MOVABLE_ROOT = 0o700
SYSTEM_TOOL_DIRS = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
SWITCH_OUTCOMES = {
    "not published": "The active profile is unchanged.",
    "published, not switched": ("Profile {profile} was published but the active link was not replaced, so the "
                                "previous active profile remains. The retained profile protects its builds from "
                                "removal until clean --release-rollback releases it."),
    "switched": "The active link already names profile {profile}.",
    "switched, cleanup failed": ("The active link names profile {profile}. Staging cleanup failed after the "
                                 "switch; run clean after checking the error."),
    "unknown": ("The active state could not be determined; run list and inspect profile {profile} before "
                "retrying."),
}


class CommonError(ValueError):
    """A failure of a host tool or interpreter shared by every target, not of one selected target."""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def token(pattern, value, label):
    require(matches(pattern, value), f"invalid {label}: {value!r}")
    return value


def exists(path):
    return os.path.lexists(path)


def lookup(path, fd=None):
    """Return lstat data, or None only when the entry is absent; other lookup errors propagate."""
    try:
        return path.lstat() if fd is None else os.stat(path.name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def same_entry(first, second):
    return os.path.samestat(first, second) and (first.st_mode, first.st_uid) == (second.st_mode, second.st_uid)


def entry_policy(path, info, kind, *, private=False):
    require(kind(info.st_mode) and info.st_uid == UID and not info.st_mode & 0o7022,
            f"unexpected type, ownership or mode: {path}")
    require(not private or not info.st_mode & 0o077, f"expected a private path: {path}")
    if kind is stat.S_ISREG:
        require(info.st_nlink == 1, f"unexpected hard link: {path}")
    return info


def checked(path, kind, *, private=False, fd=None):
    info = path.lstat() if fd is None else os.stat(path.name, dir_fd=fd, follow_symlinks=False)
    return entry_policy(path, info, kind, private=private)


def directory(path, create=False, *, private=False):
    if create and not exists(path):
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
    return checked(path, stat.S_ISDIR, private=private)


def writable_directory(path, device=None):
    info = directory(path, private=True)
    require(device is None or info.st_dev == device, f"staging move crosses filesystems: {path}")
    require(os.access(path, os.W_OK | os.X_OK), f"managed directory is not writable: {path}")
    return info


@contextlib.contextmanager
def opened_directory(path, *, parent_fd=None, expected=None):
    # Callers that already validated the entry pass its stat result, with or without a parent descriptor.
    info = expected if expected is not None else directory(path)
    fd = os.open(path if parent_fd is None else path.name,
                 os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    try:
        opened = os.fstat(fd)
        require(os.path.samestat(info, opened) and opened.st_uid == UID and opened.st_mode == info.st_mode,
                f"directory changed during operation: {path}")
        yield fd
    finally:
        os.close(fd)


def same_directory(path, fd):
    try:
        return os.path.samestat(path.lstat(), os.fstat(fd))
    except FileNotFoundError:
        return False


def mode_safe_home():
    value = os.environ.get("HOME", "")
    path = Path(value)
    # These prefixes are also transported in compiler arguments and CMake lists.
    require(path.is_absolute() and path != Path("/") and re.fullmatch(r"/[A-Za-z0-9_./+-]+", value),
            "HOME must be an absolute path with portable build-path characters")
    canonical = path.resolve(strict=True)
    require(path == canonical and value == str(path), "HOME must be a canonical directory")
    directory(path)
    return path


def marker(path, role, *, fd=None):
    flag = path / MARKER
    info = checked(flag, stat.S_ISREG, fd=fd)
    if fd is None:
        content = flag.read_bytes()
    else:
        with os.fdopen(os.open(MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
            # Apply the marker policy to the opened file and confirm the entry still names it after reading.
            opened = entry_policy(flag, os.fstat(stream.fileno()), stat.S_ISREG)
            require(same_entry(info, opened), f"directory marker changed: {flag}")
            content = stream.read(64)
            require(same_entry(opened, checked(flag, stat.S_ISREG, fd=fd)), f"directory marker changed: {flag}")
    require(content == f"kervlo 1 {role}\n".encode(),
            f"unrecognized directory marker: {path}")
    return info


def mark(path, role):
    with (path / MARKER).open("x") as stream:
        stream.write(f"kervlo 1 {role}\n")


def marker_stamp(info):
    return observed_entry(info), info.st_ctime_ns, info.st_mtime_ns


def cache_snapshot(root, *, create=False):
    """Only pending installations may initialize a missing cache. Absence is a pinned state."""
    parent = root.parent
    with boundary(root):
        if lookup(parent) is None and not create:
            return None, None, None
        parent_info = directory(parent, create)
        with opened_directory(parent, expected=parent_info) as parent_fd:
            initial = lookup(root, parent_fd)
            if initial is None and not create:
                require(same_directory(parent, parent_fd), "cache parent changed")
                return observed_entry(parent_info), None, None
            if initial is None:
                require(same_directory(parent, parent_fd), "cache parent changed before creation")
                os.mkdir(root.name, 0o700, dir_fd=parent_fd)
            info = checked(root, stat.S_ISDIR, private=True, fd=parent_fd)
            require(initial is None or same_entry(initial, info), "cache root changed")
            with opened_directory(root, parent_fd=parent_fd, expected=info) as fd:
                if initial is None:
                    require(same_directory(parent, parent_fd) and same_directory(root, fd) and not os.listdir(fd),
                            "new cache changed before marking")
                    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                    with os.fdopen(os.open(MARKER, flags, 0o600, dir_fd=fd), "wb") as stream:
                        stream.write(b"kervlo 1 cache\n")
                owner = marker(root, "cache", fd=fd)
                require(same_directory(parent, parent_fd) and same_directory(root, fd), "cache path changed")
                return observed_entry(parent_info), observed_entry(info), marker_stamp(owner)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate metadata key: {key!r}")
        result[key] = value
    return result


def data(path):
    checked(path, stat.S_ISREG)
    require(path.stat().st_size <= 64 * 1024 * 1024, f"metadata too large: {path}")
    with path.open(encoding="utf-8") as stream:
        return json.load(stream, object_pairs_hook=unique_pairs)


def write_data(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, separators=(",", ":"))
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def ref(value):
    require(isinstance(value, list) and len(value) == 3, f"invalid build reference: {value!r}")
    return token(NAME, value[0], "name"), token(VERSION, value[1], "version"), token(ID, value[2], "build ID")


def exports(value):
    require(isinstance(value, dict) and set(value) == {"bin", "man", "helpers", "wrappers"}, "invalid exports")
    for key, pattern in (("bin", EXPORT), ("man", MAN), ("helpers", EXPORT), ("wrappers", EXPORT)):
        entries = value.get(key, [])
        require(isinstance(entries, list) and all(matches(pattern, entry) for entry in entries)
                and len(set(entries)) == len(entries), f"invalid {key} exports")
    require(set(value.get("wrappers", [])) <= set(value["bin"]), "wrapper must name an exported executable")
    return value


def export_destinations(declared):
    """Profile entries that Store.export_targets() creates for a validated export declaration.

    Wrappers replace the link of an exported executable, so they add no entry of their own.
    """
    return ([f"bin/{name}" for name in declared["bin"]] + list(declared["man"])
            + [f"bin/{name}" for name in declared["helpers"]])


def public(declared):
    """Whether a recipe or installation declaration places any entry in an activation profile."""
    return bool(export_destinations(declared))


def claim_exports(owners, package, relatives):
    """Claim profile entries for package, rejecting a case-insensitive collision with any earlier claim."""
    for relative in relatives:
        folded = relative.casefold()
        if folded in owners:
            other = owners[folded]
            raise ValueError(f"export name conflict: {relative}"
                             + (f" ({other} and {package})" if other != package else f" ({package})"))
        owners[folded] = package


def optional_interpreters(value, declared):
    require(isinstance(value, dict), "invalid optional interpreter mapping")
    exported = ({f"bin/{name}".casefold() for name in declared["bin"]}
                | {f"share/kervlo/{name}".casefold() for name in declared["helpers"]})
    seen = set()
    for script, interpreter in value.items():
        require(isinstance(script, str) and all(matches(EXPORT, part) for part in script.split("/")),
                f"invalid optional script path: {script!r}")
        require(isinstance(interpreter, str) and interpreter.startswith("/")
                and str(Path(interpreter)) == interpreter
                and str(Path(interpreter).parent) in SYSTEM_TOOL_DIRS
                and matches(EXPORT, Path(interpreter).name) and Path(interpreter).name != "env",
                f"invalid optional host interpreter for {script}: {interpreter!r}")
        folded = script.casefold()
        require(folded not in seen, f"duplicate optional script path: {script}")
        require(folded not in exported, f"public export cannot have an optional interpreter: {script}")
        seen.add(folded)
    return value


def external_requirements(value):
    require(isinstance(value, dict) and set(value) <= {"python", "python-embed", "perl"},
            "invalid external runtime requirements")

    def stable_path(path):
        return (isinstance(path, str) and Path(path).is_absolute()
                and str(Path(path)) == path and ".." not in Path(path).parts
                and not re.search(r"[\x00-\x1f\x7f]", path))

    def valid_file(entry):
        return (isinstance(entry, dict) and set(entry) == {"path", "resolved", "sha256"}
                and stable_path(entry["path"]) and stable_path(entry["resolved"]) and matches(ID, entry["sha256"]))

    for kind, entry in value.items():
        expected = {"file", "version", "minimum"}
        if kind == "perl":
            expected.add("modules")
        else:
            expected |= {"arch", "stdlib", "library"}
            expected |= {"abi", "prefix"} if kind == "python-embed" else {"launcher"}
        require(isinstance(entry, dict) and set(entry) == expected and valid_file(entry["file"])
                and all(isinstance(entry[key], str) and re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", entry[key])
                        for key in ("version", "minimum")), f"invalid external runtime record: {kind}")
        if kind == "perl":
            require(isinstance(entry["modules"], list) and entry["modules"]
                    and all(valid_file(item) for item in entry["modules"]), "invalid Perl module records")
        else:
            require(entry["arch"] in ("arm64", "x86_64") and valid_file(entry["stdlib"])
                    and (entry["library"] is None or valid_file(entry["library"])),
                    f"invalid external Python files: {kind}")
        if kind == "python":
            launcher = entry["launcher"]
            require(isinstance(launcher, str) and launcher.startswith("bin/") and matches(EXPORT, launcher[4:]),
                    "invalid pinned Python launcher path")
        if kind == "python-embed":
            require(entry["library"] is not None and stable_path(entry["prefix"])
                    and isinstance(entry["abi"], str) and bool(entry["abi"]), "invalid embedded Python ABI record")
    return value


def validate_identity(identity):
    name = identity["name"]
    host = identity["host"]
    external = external_requirements(identity["external"])
    require(not {"python", "python-embed"} <= set(external), "ambiguous Python runtime")
    for field in ("engine", "patches"):
        values = identity[field]
        require(isinstance(values, dict) and all(
            valid_input_path(key) and matches(ID, value)
            for key, value in values.items()), f"invalid {field} digests")
    require({"bin/kervlo", "lib/kervlo.py"} <= identity["engine"].keys()
            and matches(ID, identity["recipe"]) and identity["signature"] is None
            and isinstance(identity["source"], list) and identity["source"], "invalid source identity")
    require(matches(NAME, name), "invalid identity package")
    for index, source in enumerate(identity["source"]):
        field = f"{name}.source[{index}]"
        require(isinstance(source, list) and len(source) == 2 and matches(ID, source[1]),
                f"{field}: invalid source reference")
        https(source[0], field)

    def strings(value):
        return isinstance(value, list) and len(value) == 2 and all(isinstance(v, str) and v for v in value)

    def absolute(value):
        return isinstance(value, str) and Path(value).is_absolute() and ".." not in Path(value).parts

    keys = {"os", "arch", "python"}
    require(host.get("os") in ("Linux", "Darwin") and host.get("arch") in ("arm64", "x86_64")
            and strings(host.get("python")) and absolute(host["python"][0]), "invalid platform")
    require("tools" in host or "python" in external, "missing native toolchain or file launcher")
    if "python" in external:
        require(external["python"]["launcher"] == f"bin/{name}", "incorrect launcher target")
    if "tools" in host:
        fields = {"sdk", "sdk_version", "abi", "host_release", "compiler_target"}
        keys.update(fields, {"tools", "compiler", "tool_digests"})
        tools = {"cc", "cxx", "ld", "ar", "ranlib", "nm"}
        require(all(isinstance(host.get(k), str) for k in fields) and strings(host.get("compiler"))
                and isinstance(host["tools"], dict) and isinstance(host.get("tool_digests"), dict)
                and set(host["tools"]) == set(host["tool_digests"]) == tools
                and all(absolute(host["tools"][k]) and matches(ID, host["tool_digests"][k]) for k in tools),
                "invalid native toolchain")
    if "python-embed" in external:
        keys.add("python_embed")
        spec, embed = external["python-embed"], host.get("python_embed")
        require(isinstance(embed, dict) and set(embed) == {
            "library", "checksum", "header", "platform_header", "config", "prefix"}
            and host["python"] == [spec["file"]["path"], spec["version"]] and host["arch"] == spec["arch"]
            and embed["library"] == spec["library"]["path"] and embed["checksum"] == spec["library"]["sha256"]
            and embed["prefix"] == spec["prefix"] and absolute(embed["config"])
            and all(matches(ID, embed[key]) for key in ("header", "platform_header")), "invalid embedding inputs")
    if name == "openssl" and host["os"] == "Linux":
        keys.add("openssldir")
        require(host.get("openssldir") in ("/etc/pki/tls", "/etc/ssl"), "invalid Linux openssldir")
    options = identity["options"]
    if name == "llvm":
        extra = "X86" if host["arch"] == "arm64" else "AArch64"
        require(options in ({"extra_target": ""}, {"extra_target": extra}), "invalid LLVM options")
        if host["os"] == "Linux":
            keys.add("gcc_installation")
            gcc = host.get("gcc_installation")
            machine = "aarch64" if host["arch"] == "arm64" else "x86_64"
            required = {"libgcc.a", "cc1", "cc1plus", "libstdc++.so", "crtbegin.o", "crtbeginS.o",
                        "crtend.o", "crtendS.o", "crt1.o", "Scrt1.o", "crti.o", "crtn.o", "vector", "c++config.h"}
            require(isinstance(gcc, dict) and set(gcc) == {"directory", "release", "driver_target", "inputs"}
                    and absolute(gcc["directory"]) and isinstance(gcc["release"], str)
                    and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", gcc["release"])
                    and gcc["driver_target"] == f"{machine}-unknown-linux-gnu" and isinstance(gcc["inputs"], dict)
                    and set(gcc["inputs"]) == required and all(isinstance(v, dict) and set(v) == {"path", "resolved", "sha256"}
                    and absolute(v["path"]) and absolute(v["resolved"]) and matches(ID, v["sha256"])
                    for v in gcc["inputs"].values()), "invalid GCC installation")
    else:
        require(options == {}, "unexpected build options")
    require(set(host) == keys, "unexpected platform inputs")


def build_provenance(value):
    require(isinstance(value, dict) and set(value) == {"tools", "sdk", "jobs", "link_jobs"},
            "invalid build provenance")
    require(isinstance(value["tools"], dict) and "python" in value["tools"] and all(
        isinstance(entry, dict) and set(entry) == {"path", "version"} and isinstance(entry["path"], str)
        and Path(entry["path"]).is_absolute() and isinstance(entry["version"], str)
        for entry in value["tools"].values()), "invalid provenance tools")
    require(all(type(value[key]) is int and 1 <= value[key] <= 1024 for key in ("jobs", "link_jobs")),
            "invalid provenance job counts")
    sdk = value["sdk"]
    require(sdk is None or (isinstance(sdk, dict) and set(sdk) == {"path", "version"}
            and all(isinstance(item, str) for item in sdk.values())), "invalid SDK provenance")


def inside(path, base):
    return path == base or base in path.parents


def confined(path, base):
    resolved = path.resolve(strict=True)
    require(inside(resolved, base), f"link escapes installation: {path}")
    return resolved


def walk(path):
    def raise_error(error):
        raise error

    device = path.lstat().st_dev
    for parent, dirs, files in os.walk(path, followlinks=False, onerror=raise_error):
        for name in sorted(dirs + files):
            audit_checkpoint("walk")
            child = Path(parent) / name
            info = child.lstat()
            require(info.st_dev == device and info.st_uid == UID, f"external or unowned entry: {child}")
            yield child, info


def inventory(root, *, sealing_store=None):
    directory(root)
    result = {}
    directories = []
    seen = set()
    for path, info in walk(root):
        relative = path.relative_to(root).as_posix()
        require(not re.search(r"[\x00-\x1f\x7f]", relative), f"unsafe installed name: {path}")
        require(relative.casefold() not in seen, f"ambiguous installed path: {path}")
        seen.add(relative.casefold())
        if relative == RECORD:
            checked(path, stat.S_ISREG)
            continue
        if stat.S_ISLNK(info.st_mode):
            target = os.readlink(path)
            require(not Path(target).is_absolute() and inside(Path(os.path.normpath(path.parent / target)), root),
                    f"non-local installed symlink: {path}")
            confined(path, root)
            result[relative] = ["link", target]
            continue
        kind = stat.S_ISDIR if stat.S_ISDIR(info.st_mode) else stat.S_ISREG
        checked(path, kind)
        mode = stat.S_IMODE(info.st_mode) & ~0o222
        require(sealing_store is not None or not info.st_mode & 0o222, f"writable published entry: {path}")
        if kind is stat.S_ISDIR:
            directories.append((path, mode))
            result[relative] = ["dir", mode]
        else:
            result[relative] = ["file", mode, digest(path)]
            if sealing_store is not None:
                sealing_store.guard_write()
                path.chmod(mode)
    if sealing_store is not None:
        for path, mode in reversed(directories):
            sealing_store.guard_write()
            path.chmod(mode)
    return result


def require_cleaner():
    require(shutil.rmtree.avoids_symlink_attacks, "Python lacks descriptor-based tree removal")


def scratch_entry(parent_fd, path, device, expected=None):
    info = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
    require(info.st_uid == UID and info.st_dev == device, f"external or unowned scratch entry: {path}")
    if expected is not None:
        require(os.path.samestat(info, expected) and info.st_mode == expected.st_mode,
                f"scratch entry changed during cleanup: {path}")
    return info


def scratch_marker(fd, path, role, device):
    try:
        info = scratch_entry(fd, path / MARKER, device)
    except FileNotFoundError as error:
        contents = "nonempty" if os.listdir(fd) else "empty"
        raise ValueError(f"markerless {contents} scratch directory preserved: {path}; "
                         "see usage.md for locked manual recovery") from error
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o7022,
            f"unsafe scratch marker: {path / MARKER}")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(MARKER, flags, dir_fd=fd), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(os.path.samestat(info, opened) and opened.st_mode == info.st_mode
                and opened.st_uid == UID and opened.st_nlink == 1,
                f"scratch marker changed: {path / MARKER}")
        content = f"kervlo 1 {role}\n".encode()
        require(stream.read(len(content) + 1) == content, f"unrecognized scratch marker: {path / MARKER}")
    return info


@contextlib.contextmanager
def opened_scratch(path, role, expected=None):
    require_cleaner()
    require(role in ("stage", "work") and re.fullmatch(rf"{role}-[a-z0-9_]{{8}}", path.name)
            and path.parent.name == ("staging" if role == "stage" else "work")
            and path.parent.resolve(strict=True) == path.parent,
            f"unexpected scratch location: {path}")
    parent_info = writable_directory(path.parent)
    with opened_directory(path.parent) as parent_fd:
        parent = os.fstat(parent_fd)
        require(os.path.samestat(parent_info, parent) and parent_info.st_mode == parent.st_mode,
                f"scratch parent changed during cleanup: {path.parent}")
        require(not parent.st_mode & 0o077, f"expected a private scratch parent: {path.parent}")
        info = scratch_entry(parent_fd, path, parent.st_dev, expected)
        require(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o7077,
                f"expected a private scratch directory: {path}")
        with opened_directory(path, parent_fd=parent_fd, expected=info) as fd:
            yield parent_fd, fd, info, scratch_marker(fd, path, role, info.st_dev)


def scratch_contents(fd, path, device, *, planned=None, store=None, root=False):
    """Inspect or remove the same entries through verified directory descriptors."""
    names = set(os.listdir(fd))
    if root:
        names.discard(MARKER)
    if planned is not None:
        require(names == planned.keys(), f"scratch contents changed during cleanup: {path}")
        if stat.S_IMODE(os.fstat(fd).st_mode) != MOVABLE_ROOT:
            store.guard_write()
            os.fchmod(fd, MOVABLE_ROOT)
    entries = {}
    for name in sorted(names):
        child = path / name
        expected, subtree = planned[name] if planned is not None else (None, None)
        info = scratch_entry(fd, child, device, expected)
        if stat.S_ISDIR(info.st_mode):
            with opened_directory(child, parent_fd=fd, expected=info) as child_fd:
                children = scratch_contents(child_fd, child, device, planned=subtree, store=store)
                if planned is not None:
                    scratch_entry(fd, child, device, os.fstat(child_fd))
                    store.guard_write()
                    os.rmdir(name, dir_fd=fd)
        else:
            require(any(kind(info.st_mode) for kind in (stat.S_ISREG, stat.S_ISLNK, stat.S_ISFIFO, stat.S_ISSOCK)),
                    f"unsupported scratch entry type: {child}")
            children = None
            if planned is not None:
                store.guard_write()
                os.unlink(name, dir_fd=fd)
        if planned is None:
            entries[name] = (info, children)
    return entries


def inspect_scratch(path, role):
    """Validate reachable contents without changing modes."""
    with opened_scratch(path, role) as (_, fd, info, _):
        scratch_contents(fd, path, info.st_dev, root=True)
        return info


def purge(store, path, role, expected):
    """Remove an inspected scratch tree without following its links."""
    try:
        with opened_scratch(path, role, expected) as (parent_fd, fd, info, flag):
            entries = scratch_contents(fd, path, info.st_dev, root=True)
            scratch_entry(parent_fd, path, info.st_dev, info)
            store.guard_write()
            scratch_contents(fd, path, info.st_dev, planned=entries, store=store, root=True)
            scratch_entry(parent_fd, path, info.st_dev, os.fstat(fd))
            scratch_entry(fd, path / MARKER, info.st_dev, flag)
            # The marker remains until all payload has been removed.
            require(set(os.listdir(fd)) == {MARKER}, f"scratch payload remains: {path}")
            store.guard_write()
            os.unlink(MARKER, dir_fd=fd)
            store.guard_write()
            os.rmdir(path.name, dir_fd=parent_fd)
    except StoreBoundary:
        raise
    except KeyboardInterrupt:
        print(f"scratch cleanup interrupted at {path}; see usage.md for recovery", file=sys.stderr)
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise ValueError(f"scratch cleanup failed at {path}: {error}; see usage.md for recovery") from error


class ActiveChanged(ValueError):
    """A concurrent change prevented a consistent observation of the active link."""


def same_link(first, second):
    return same_entry(first, second) and first.st_ctime_ns == second.st_ctime_ns


def active_target(link, fd=None):
    """Read an owned active link whose literal target is profiles/PROFILE-ID from one link inode."""
    name = link if fd is None else link.name
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    require(stat.S_ISLNK(info.st_mode) and info.st_uid == UID, f"unexpected active entry: {link}")
    value = os.readlink(name, dir_fd=fd)
    if not same_link(info, os.stat(name, dir_fd=fd, follow_symlinks=False)):
        raise ActiveChanged(f"active link changed while reading: {link}")
    require(value.startswith("profiles/"), f"unexpected active target: {value}")
    return token(PROFILE, value[len("profiles/"):], "active profile ID"), info


def check_public_generation(snapshot, root_id, stamp):
    # A valid mode or parent change must not conceal a rewrite on the same root inode.
    previous = snapshot[1]
    if previous is not None and root_id is not None and previous[:2] == root_id[:2]:
        require(snapshot[2] == stamp, "store markers changed during shellenv")


def public_snapshot(home, snapshot):
    """Run one read-only check from HOME through the public profile directories.

    Each directory is opened relative to its validated parent and held with its first validated stat.
    Return True for a consistent observation and False after an observed concurrent change.
    Stable structural, permission, marker and lookup errors raise.
    """
    with contextlib.ExitStack() as stack:
        held = []
        expected = {}
        current = home

        def hold(path, parent, *, private=False):
            nonlocal current
            current = path
            try:
                initial = checked(path, stat.S_ISDIR, private=private, fd=parent)
            except FileNotFoundError as error:
                raise ValueError(f"missing managed directory: {path}") from error
            fd = stack.enter_context(opened_directory(path, parent_fd=parent, expected=initial))
            held.append((path, parent, private, fd, initial))
            return fd

        def absent(path, parent):
            nonlocal current
            current = path
            if lookup(path, parent) is not None:
                return False
            expected["absent"] = (path, parent)
            return True

        def consistent():
            """Compare the first validated state with each current entry and held descriptor."""
            if "link" in expected:
                link, parent, first = expected["link"]
                now = lookup(link, parent)
                if now is None or not same_link(now, first):
                    return False
            if "absent" in expected and lookup(*expected["absent"]) is not None:
                return False
            for path, parent, private, fd, initial in held:
                try:
                    now = checked(path, stat.S_ISDIR, private=private, fd=parent)
                except FileNotFoundError:
                    return False
                # A valid but different identity, type, owner or mode is a concurrent change.
                if not (same_entry(initial, now) and same_entry(now, os.fstat(fd))):
                    return False
            return True

        try:
            home_fd = hold(home, None)
            local = home / ".local"
            if absent(local, home_fd):
                return consistent()
            local_fd = hold(local, home_fd)
            root = local / "kervlo"
            if absent(root, local_fd):
                return consistent()
            root_fd = hold(root, local_fd, private=True)
            current = root / MARKER
            with boundary(root):
                check_public_generation(snapshot, observed_entry(os.fstat(root_fd)), generation(root, root_fd))
            link = root / "active"
            if absent(link, root_fd):
                return consistent()
            current = link
            try:
                profile, first = active_target(link, root_fd)
            except (FileNotFoundError, ActiveChanged):
                return False
            expected["link"] = (link, root_fd, first)
            profiles_fd = hold(root / "profiles", root_fd, private=True)
            selected = root / "profiles" / profile
            profile_fd = hold(selected, profiles_fd)
            hold(selected / "bin", profile_fd)
            share_fd = hold(selected / "share", profile_fd)
            hold(selected / "share" / "man", share_fd)
            return consistent()
        except StoreBoundary:
            raise
        except (OSError, ValueError) as error:
            # Retry only when the recorded state has visibly changed. Otherwise the error is stable.
            failure = error
            try:
                if not consistent():
                    return False
            except (OSError, ValueError) as recheck:
                failure = recheck
            raise ValueError(f"shellenv validation failed at {current}: {failure}; "
                             "see usage.md for recovery") from failure


def public_paths(home):
    """Return the stable public paths after a lock-free, point-in-time check of existing managed state."""
    link = home / ".local" / "kervlo" / "active"
    paths = (link / "bin", link / "share" / "man")
    # Every attempt applies the store generation policy, then repeats it through descriptors from HOME.
    for _ in range(3):
        snapshot = store_snapshot(home / ".local")
        with boundary(link.parent):
            stable = public_snapshot(home, snapshot)
            final = store_snapshot(home / ".local")
            check_public_generation(snapshot, final[1], final[2])
            if stable and snapshot == final:
                return paths
    raise ValueError(f"managed paths changed during each validation attempt: {home / '.local'}; "
                     "retry after the managed paths stop changing")


class StoreBoundary(ValueError):
    """A rejected root must not trigger diagnostic writes."""


@contextlib.contextmanager
def boundary(root):
    try:
        yield
    except StoreBoundary:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise StoreBoundary(f"store rejected at {root}: {error}. Preserve it unchanged and install afresh "
                            "in a separate empty root under a different safe HOME.") from error


def generation(root, fd):
    flag = root / GENERATION
    info = checked(flag, stat.S_ISREG, private=True, fd=fd)
    with os.fdopen(os.open(GENERATION, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
        require(same_entry(info, os.fstat(stream.fileno())) and stream.read(64) == FORMAT
                and same_entry(info, checked(flag, stat.S_ISREG, private=True, fd=fd)),
                f"unknown, corrupt or replaced store generation: {flag}")
    owner = marker(root, "store", fd=fd)
    # Directories change during normal use. Neither marker should ever be rewritten.
    return tuple(marker_stamp(item) for item in (info, owner))


def initialize_store(root, parent_fd, fd):
    # Serialize even when two installers find the same empty directory.
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    created = {}

    def check():
        require(same_directory(root.parent, parent_fd) and same_directory(root, fd)
                and same_entry(directory(root, private=True), os.fstat(fd))
                and set(os.listdir(fd)) == set(created)
                and all(same_entry(info, checked(root / name, kind, private=True, fd=fd))
                        for name, (info, kind) in created.items()), f"store changed during initialization: {root}")

    def flag(name, content):
        check()
        with os.fdopen(os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                               0o600, dir_fd=fd), "wb") as stream:
            stream.write(content)
            created[name] = os.fstat(stream.fileno()), stat.S_ISREG

    flag(MARKER, b"kervlo 1 store\n")
    for name in ("state", "packages", "profiles"):
        check()
        os.mkdir(name, 0o700, dir_fd=fd)
        created[name] = checked(root / name, stat.S_ISDIR, private=True, fd=fd), stat.S_ISDIR
    with opened_directory(root / "state", parent_fd=fd, expected=created["state"][0]) as state:
        check()
        require(not os.listdir(state), "unexpected initial store state")
        os.mkdir("staging", 0o700, dir_fd=state)
        staging = checked(root / "state/staging", stat.S_ISDIR, private=True, fd=state)
        check()
        lock = os.open("lock", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=state)
        try:
            def complete():
                check()
                marker(root, "store", fd=fd)
                require(sorted(os.listdir(state)) == ["lock", "staging"]
                        and same_entry(os.fstat(lock), checked(root / "state/lock", stat.S_ISREG,
                                                               private=True, fd=state)),
                        "unexpected initial store state")
                for name, parent, expected in (("packages", fd, created["packages"][0]),
                                               ("profiles", fd, created["profiles"][0]),
                                               ("state/staging", state, staging)):
                    with opened_directory(root / name, parent_fd=parent, expected=expected) as child:
                        require(not os.listdir(child), f"unexpected initial contents: {name}")

            complete()
            flag(GENERATION, FORMAT)
            complete()
        finally:
            os.close(lock)


def observed_entry(info):
    return None if info is None else (info.st_dev, info.st_ino, info.st_mode, info.st_uid)


def store_snapshot(parent, *, create=False, allow_empty=False, expected=None):
    root = parent / "kervlo"
    with boundary(root):
        directory(parent.parent)
        require(parent.parent.resolve(strict=True) == parent.parent, "unsafe HOME path")
        if expected is not None:
            require(expected == store_snapshot(parent, allow_empty=True), "store changed since request validation")
        if lookup(parent) is None and not create:
            return (None, None, None)
        directory(parent, create)
        with opened_directory(parent) as parent_fd:
            initial = lookup(root, parent_fd)
            parent_id = observed_entry(os.fstat(parent_fd))
            if expected is not None:
                require((expected[0] is None or expected[0] == parent_id)
                        and expected[1] == observed_entry(initial), "store replaced during setup")
            if initial is None:
                if not create:
                    return (parent_id, None, None)
                require(same_directory(parent, parent_fd), "store parent changed")
                os.mkdir(root.name, 0o700, dir_fd=parent_fd)
            info = checked(root, stat.S_ISDIR, private=True, fd=parent_fd)
            require(initial is None or same_entry(initial, info), "store root replaced")
            with opened_directory(root, parent_fd=parent_fd, expected=info) as fd:
                empty = not os.listdir(fd)
                require(initial is not None or empty, "new store is no longer empty")
                if expected is not None:
                    require(empty == (expected[2] is None), "store contents changed during setup")
                if empty and create:
                    initialize_store(root, parent_fd, fd)
                    print(console.rows([("Store", root, "copy")], sys.stderr), file=sys.stderr)
                elif empty and allow_empty:
                    return (parent_id, observed_entry(info), None)
                stamp = generation(root, fd)
                require(same_directory(parent, parent_fd) and same_directory(root, fd), "store path replaced")
                if expected is not None and expected[2] is not None:
                    require(expected[2] == stamp, "generation marker replaced")
                return (parent_id, observed_entry(info), stamp)


@contextlib.contextmanager
def defer_download_interrupts():
    """Deliver one cancellation after publication, only if the operation succeeded."""
    pending = False

    def request(_signum, _frame):
        nonlocal pending
        pending = True

    with contextlib.ExitStack() as restore:
        for signum in (signal.SIGINT, signal.SIGTERM):
            # Register restoration before changing either handler, including partial setup.
            restore.callback(signal.signal, signum, signal.getsignal(signum))
            signal.signal(signum, request)
        yield
    if pending:
        raise KeyboardInterrupt


@contextlib.contextmanager
def download_stream(handle, path, mode):
    """Close the unbuffered descriptor even on setup failure, preserving any transfer exception."""
    original = None
    try:
        with os.fdopen(handle, mode, buffering=0, closefd=False) as stream:
            yield stream
    except BaseException as error:
        original = error
        raise
    finally:
        try:
            os.close(handle)
        except (OSError, KeyboardInterrupt) as problem:
            if original is None:
                raise
            with contextlib.suppress(OSError, KeyboardInterrupt):
                print(f"could not close download {path}: {problem}", file=sys.stderr)


class Store:
    def __init__(self, home, *, create=False, cache=False, expected=None):
        self.home = home
        self._held = None
        self._scope = None
        self._roots = {}
        self._downloads = None
        self.rejected = False
        self.root = home / ".local" / "kervlo"
        self.snapshot = store_snapshot(self.root.parent, create=create, expected=expected)
        self.cache = home / ".cache" / "kervlo" if cache else None
        self.cache_state = cache_snapshot(self.cache) if cache else None
        self.state = self.root / "state"
        self.packages = self.root / "packages"
        self.profiles = self.root / "profiles"

    def prepare_cache(self):
        self.guard_write()
        require(self.cache is None, "cache already registered")
        root = self.home / ".cache" / "kervlo"
        self.cache_state = cache_snapshot(root, create=True)
        self.cache = root
        self.guard_write()
        work = root / "work"
        directory(work, True, private=True)
        writable_directory(work)
        # Pin downloads once, before any package starts. The lock scope owns the descriptor.
        path = root / "downloads"
        with self.download_boundary(path):
            initial = directory(path, True, private=True)
            require(same_entry(initial, writable_directory(path)), f"cache directory changed: {path}")
            fd = self._scope.enter_context(opened_directory(path, parent_fd=self._roots[root], expected=initial))
            self._downloads = (fd, initial)
        self.guard_write()

    @contextlib.contextmanager
    def download_boundary(self, path):
        try:
            with boundary(path):
                self.guard_write()
                yield
        except StoreBoundary:
            self.reject()
            raise

    def check_download(self, path, stream, expected, *, stable=False):
        """Allow a transfer to change size and timestamps, never the selected file or its access policy."""
        with self.download_boundary(path):
            fd, _ = self._downloads
            current = entry_policy(path, os.fstat(stream.fileno()), stat.S_ISREG, private=True)
            named = checked(path, stat.S_ISREG, private=True, fd=fd)
            require(same_entry(expected, current) and same_entry(current, named),
                    f"download file replaced: {path}")
            if stable:
                require(current.st_size == expected.st_size and current.st_mtime_ns == expected.st_mtime_ns
                        and current.st_ctime_ns == expected.st_ctime_ns, f"download changed during hashing: {path}")
            return current

    def verify_download(self, path, stream, expected, checksum):
        before = self.check_download(path, stream, expected)
        stream.seek(0)
        actual = stream_digest(stream)
        verified = self.check_download(path, stream, before, stable=True)
        if actual != checksum:
            if path.name == checksum:
                raise ValueError(f"cache checksum mismatch: {path}. Run kervlo clean and retry.")
            raise ValueError(f"download checksum mismatch: {path}")
        return verified

    def finish_download(self, temporary, target, stream, verified):
        # link() cannot clobber a competing destination. The only allowed transient pair
        # consists of exactly these two names for the still-open, verified private file.
        fd, _ = self._downloads
        with self.download_boundary(target):
            current = os.fstat(stream.fileno())
            require(same_entry(verified, current) and current.st_nlink == 2
                    and current.st_size == verified.st_size and current.st_mtime_ns == verified.st_mtime_ns,
                    f"download changed during publication: {target}")
            for path in (target, temporary):
                named = lookup(path, fd)
                require(named is not None and named.st_nlink == 2 and same_entry(current, named),
                        f"download link changed: {path}")
            os.unlink(temporary.name, dir_fd=fd)
        self.check_download(target, stream, verified)

    @contextlib.contextmanager
    def download(self, checksum):
        """Yield a verified hit or an exclusive transfer stream. Never re-adopt a temporary name."""
        token(ID, checksum, "source digest")
        self.guard_write()
        require(self._downloads is not None, "downloads were not prepared under this lock")
        fd, _ = self._downloads
        target = self.cache / "downloads" / checksum
        flags = os.O_NOFOLLOW | os.O_NONBLOCK
        if lookup(target, fd) is not None:
            with self.download_boundary(target):
                expected = checked(target, stat.S_ISREG, private=True, fd=fd)
                handle = os.open(target.name, os.O_RDONLY | flags, dir_fd=fd)
            with download_stream(handle, target, "rb") as stream:
                self.verify_download(target, stream, expected, checksum)
            yield target, None
            return

        temporary = target.with_name(".part-" + uuid.uuid4().hex[:8])
        self.guard_write()
        handle = os.open(temporary.name, os.O_RDWR | os.O_CREAT | os.O_EXCL | flags, 0o600, dir_fd=fd)
        with download_stream(handle, temporary, "r+b") as stream, contextlib.ExitStack() as publication:
            with self.download_boundary(temporary):
                initial = os.fstat(handle)
            try:
                self.check_download(temporary, stream, initial)
                yield target, stream
                verified = self.verify_download(temporary, stream, initial, checksum)
                # Exit outside both exception handlers, after the last single-link check.
                publication.enter_context(defer_download_interrupts())
                self.check_download(temporary, stream, verified, stable=True)
                os.link(temporary.name, target.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            except StoreBoundary:
                with contextlib.suppress(OSError, KeyboardInterrupt):
                    print(f"download stopped, last temporary path {temporary}, state unknown", file=sys.stderr)
                raise
            except BaseException as original:
                try:
                    self.check_download(temporary, stream, initial)
                    os.unlink(temporary.name, dir_fd=fd)
                except StoreBoundary as violation:
                    with contextlib.suppress(OSError, KeyboardInterrupt):
                        print(f"download cleanup stopped at {temporary}: {violation}", file=sys.stderr)
                    raise original from violation
                except (OSError, KeyboardInterrupt) as problem:
                    with contextlib.suppress(OSError, KeyboardInterrupt):
                        print(f"could not clean download {temporary}: {problem}", file=sys.stderr)
                raise
            # No failure cleanup or retry may touch the temporary name after publication.
            try:
                self.finish_download(temporary, target, stream, verified)
            except (StoreBoundary, OSError, KeyboardInterrupt):
                with contextlib.suppress(OSError, KeyboardInterrupt):
                    print(f"download publication interrupted, inspect {temporary} and {target}", file=sys.stderr)
                raise

    def check_root(self, root, snapshot):
        """Reuse a directory descriptor only within locked(). Re-read named entries and marker bytes."""
        parent_id, root_id, stamp = snapshot
        if parent_id is None:
            require(lookup(root.parent) is None, f"unexpected parent appeared: {root.parent}")
            return
        parent = directory(root.parent)
        require(observed_entry(parent) == parent_id, f"managed parent changed: {root.parent}")
        if root_id is None:
            require(lookup(root) is None, f"unexpected managed root appeared: {root}")
            return
        named = directory(root, private=True)
        require(observed_entry(named) == root_id, f"managed root changed: {root}")
        if root not in self._roots:
            self._roots[root] = self._scope.enter_context(opened_directory(root, expected=named))
        fd = self._roots[root]
        require(same_entry(named, os.fstat(fd)), f"managed directory descriptor changed: {root}")
        if root == self.root:
            require(stamp and generation(root, fd) == stamp, "store generation or owner marker changed")
        else:
            require(marker_stamp(marker(root, "cache", fd=fd)) == stamp,
                    f"cache owner marker replaced or rewritten: {root}")
        require(same_entry(parent, directory(root.parent)) and same_entry(named, directory(root, private=True)),
                f"managed path changed during inspection: {root}")

    def required_paths(self):
        return (self.state, self.packages, self.profiles, self.state / "staging")

    def structure(self):
        """Check the original lock, even after a blocking prompt. Never reopen it."""
        try:
            with boundary(self.root):
                require(self._scope is not None and not self.rejected, "inactive store inspection")
                directory(self.home)
                require(self.home.resolve(strict=True) == self.home, "unsafe HOME path")
                self.check_root(self.root, self.snapshot)
                if self.cache is not None:
                    self.check_root(self.cache, self.cache_state)
                if self._downloads is not None:
                    downloads_fd, pinned = self._downloads
                    named = directory(self.cache / "downloads", private=True)
                    require(same_entry(pinned, named) and same_entry(named, os.fstat(downloads_fd)),
                            f"downloads directory changed: {self.cache}")
                entries = tuple(observed_entry(directory(path, private=True)) for path in self.required_paths())
                if self._held is not None:
                    fd, expected, initial, _ = self._held
                    current = os.fstat(fd)
                    named = checked(self.state / "lock", stat.S_ISREG, private=True)
                    require(initial == entries and current.st_nlink == 1 and same_entry(expected, current)
                            and same_entry(current, named), "store directory or held lock replaced")
                return entries
        except StoreBoundary:
            self.reject()
            raise

    def reject(self):
        # A later cleanup must not resume even if someone puts the old path back.
        self.rejected = True
        self._held = None

    def guard_write(self):
        with boundary(self.root):
            require(self._held is not None and self._held[3], "no valid exclusive store lock")
            self.structure()

    @contextlib.contextmanager
    def locked(self, write):
        """Hold the existing lock exclusively for write or shared for read, and yield whether the store exists.

        An absent store yields False without creating anything. Callers decide whether absence is an error.
        """
        if self.rejected:
            raise StoreBoundary("cannot relock a rejected store")
        if self.snapshot[1] is None:
            with boundary(self.root):
                require(lookup(self.root) is None, "store appeared during lookup")
            yield False
            return
        require(self._scope is None, "store lock already in use")
        with contextlib.ExitStack() as scope:
            self._scope = scope
            try:
                with boundary(self.root):
                    initial = self.structure()
                    lock = self.state / "lock"
                    expected = checked(lock, stat.S_ISREG, private=True)
                    require(stat.S_IMODE(expected.st_mode) == 0o600, "unsafe lock mode")
                    flags = os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_RDWR if write else os.O_RDONLY)
                    fd = os.open(lock, flags)
                    scope.callback(os.close, fd)
                    info = os.fstat(fd)
                    require(same_entry(expected, info) and info.st_nlink == 1, "unsafe store lock")
                try:
                    fcntl.flock(fd, (fcntl.LOCK_EX if write else fcntl.LOCK_SH) | fcntl.LOCK_NB)
                except BlockingIOError as error:
                    raise ValueError("store is busy; retry after the other command exits") from error
                self._held = (fd, expected, initial, write)
                self.structure()
                yield True
            finally:
                self._held = None
                self._downloads = None
                self._roots.clear()
                self._scope = None

    def prefix(self, build):
        name, version, build_id = ref(list(build))
        return self.packages / name / f"{version}-{build_id}"

    def record(self, build, *, verify=False):
        prefix = self.prefix(build)
        directory(prefix.parent, private=True)
        info = directory(prefix)
        require(stat.S_IMODE(info.st_mode) == SEALED_ROOT,
                f"incomplete or unprotected installation root: {prefix}; expected 0500, "
                "see usage.md for interrupted installation or removal recovery")
        return self._read_installation(prefix, build, verify=verify)

    def _read_installation(self, prefix, build, *, verify):
        require(stat.S_IMODE(checked(prefix / RECORD, stat.S_ISREG).st_mode) == 0o400,
                f"unexpected installation record mode: {prefix}")
        entry = data(prefix / RECORD)
        require(isinstance(entry, dict) and type(entry.get("schema")) is int
                and entry["schema"] == 2, f"unknown installation schema: {prefix}")
        keys = {"schema", "build", "identity", "exports", "files", "provenance"}
        require(set(entry) == keys and ref(entry["build"]) == build
                and isinstance(entry["files"], dict), f"invalid installation record: {prefix}")
        identity = entry["identity"]
        # Keep the historical signature field in the exact identity hash.
        identity_keys = {
            "schema", "name", "version", "source", "recipe", "patches", "engine", "host",
            "options", "runtime", "build_only", "prefix_root", "exports", "signature",
        }
        require(isinstance(identity, dict) and type(identity.get("schema")) is int
                and identity["schema"] == 4, f"unknown build identity schema: {prefix}")
        identity_keys.update(("external", "optional_interpreters"))
        build_provenance(entry["provenance"])
        require(set(identity) == identity_keys
                and isinstance(identity["host"], dict)
                and identity["name"] == build[0]
                and identity["version"] == build[1] and identity["prefix_root"] == str(self.root)
                and identity_hash(identity) == build[2], f"invalid installation identity: {prefix}")
        validate_identity(identity)
        seen = {build[0]}
        for key in ("runtime", "build_only"):
            require(isinstance(identity[key], list), f"invalid dependency records: {prefix}")
            dependencies = [ref(item) for item in identity[key]]
            names = {item[0] for item in dependencies}
            require(not names & seen and len(names) == len(dependencies),
                    f"ambiguous recorded dependency: {prefix}")
            seen.update(names)
        require(exports(entry["exports"]) == identity["exports"], f"exports differ from build identity: {prefix}")
        optional_interpreters(identity["optional_interpreters"], entry["exports"])
        for path, item in entry["files"].items():
            audit_checkpoint("record")
            require(path and not {"", ".", ".."}.intersection(path.split("/")) and path != RECORD
                    and isinstance(item, list) and len(item) >= 2 and (
                        (item[0] == "link" and len(item) == 2 and isinstance(item[1], str)
                         and item[1] and not Path(item[1]).is_absolute())
                        or (type(item[1]) is int and 0 <= item[1] <= 0o555 and not item[1] & 0o222 and (
                            (item[0] == "dir" and len(item) == 2)
                            or (item[0] == "file" and len(item) == 3 and matches(ID, item[2]))))),
                    f"invalid inventory item: {path}")
        if verify:
            self.export_targets(prefix, entry["exports"], package=build[0])
            require(inventory(prefix) == entry["files"], f"installation inventory has changed: {prefix}")
        return entry

    def publish(self, image, build):
        prefix = self.prefix(build)
        parent = directory(prefix.parent, private=True)
        staging = directory(image.parent)
        location = image

        def check_target(path, fd, destination=None):
            self.guard_write()
            try:
                with boundary(self.root):
                    require(same_entry(parent, directory(prefix.parent, private=True))
                            and same_entry(staging, directory(image.parent)), "publication parent replaced")
                    require(same_entry(directory(path), os.fstat(fd)), f"publication target changed: {path}")
                    if destination is not None:
                        require(lookup(destination) is None, f"publication destination appeared: {destination}")
            except StoreBoundary:
                self.reject()
                raise

        with opened_directory(image) as fd:
            try:
                check_target(image, fd)
                os.fchmod(fd, MOVABLE_ROOT)
                self._read_installation(image, build, verify=False)
                check_target(image, fd, prefix)
                image.rename(prefix)
                location = prefix
                require(same_directory(prefix, fd), f"installation directory changed during publication: {prefix}")
                self._read_installation(prefix, build, verify=True)
                check_target(prefix, fd)
                os.fchmod(fd, SEALED_ROOT)
                require(same_directory(prefix, fd), f"installation directory changed before verification: {prefix}")
                self.record(build)
                check_target(prefix, fd)
            except StoreBoundary:
                with contextlib.suppress(OSError):
                    print(f"publication stopped, last known location {location}, integrity unknown", file=sys.stderr)
                raise
            except BaseException as original:
                # A signal may arrive between rename and the assignment to location.
                try:
                    self.guard_write()
                    if location == prefix or same_directory(prefix, fd):
                        check_target(prefix, fd, image)
                        os.fchmod(fd, MOVABLE_ROOT)
                        check_target(prefix, fd, image)
                        prefix.rename(image)
                    else:
                        check_target(image, fd)
                except StoreBoundary as violation:
                    with contextlib.suppress(OSError):
                        print(f"recovery stopped for {image} and {prefix}: {violation}", file=sys.stderr)
                    raise original from violation
                except (OSError, ValueError, KeyboardInterrupt) as problem:
                    with contextlib.suppress(OSError):
                        print(f"could not return {prefix} to staging: {problem}", file=sys.stderr)
                raise

    def stage_removal(self, build, scratch, expected):
        prefix = self.prefix(build)
        with opened_directory(prefix) as fd:
            info = os.fstat(fd)
            require(stat.S_IMODE(info.st_mode) == SEALED_ROOT and os.path.samestat(info, expected),
                    f"installation root changed after removal planning: {prefix}")
            self.guard_write()
            try:
                os.fchmod(fd, MOVABLE_ROOT)
                require(same_directory(prefix, fd), f"installation directory changed before removal: {prefix}")
                self.guard_write()
                prefix.rename(scratch / "removed")
            finally:
                if self._held and same_directory(prefix, fd) and stat.S_IMODE(os.fstat(fd).st_mode) != SEALED_ROOT:
                    try:
                        self.guard_write()
                        os.fchmod(fd, SEALED_ROOT)
                    except OSError as error:
                        raise ValueError(f"could not restore installation protection: {prefix}: {error}; "
                                         "see usage.md for interrupted removal recovery") from error

    def package_names(self):
        """List stored package directory names without reading any installation record."""
        return sorted(path.name for path in self.packages.iterdir())

    def builds(self, name=None):
        if not exists(self.root):
            return
        for package in sorted(self.packages.iterdir()):
            if name and package.name != name:
                continue
            token(NAME, package.name, "stored package name")
            directory(package, private=True)
            for path in sorted(package.iterdir()):
                match = BUILD_DIR.fullmatch(path.name)
                require(match, f"unrecognized package entry: {path}")
                build = (package.name, *match.groups())
                yield build, self.record(build)

    def dependencies(self, builds, *, verify=False, known=None):
        """Return the exact runtime closure of builds with their records, dependencies first.

        known holds records already read under the same lock, such as an earlier result. They are reused
        without reading the store again, so they are never treated as verified.
        """
        result = {}
        visiting = set()

        def visit(build):
            require(build not in visiting, f"runtime dependency cycle: {build[0]}")
            if build in result:
                return
            visiting.add(build)
            entry = known[build] if known is not None and build in known and not verify \
                else self.record(build, verify=verify)
            for item in entry["identity"]["runtime"]:
                visit(ref(item))
            visiting.remove(build)
            result[build] = entry

        for build in builds:
            visit(build)
        return result

    def active(self):
        link = self.root / "active"
        if not exists(link):
            return None
        try:
            profile, _ = active_target(link)
            self.profile(profile)
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError(f"damaged activation at {link}: {error}; see usage.md for profile recovery") from error
        return profile

    def profile(self, profile_id):
        path = self.profiles / token(PROFILE, profile_id, "profile ID")
        return self._read_profile(path, profile_id)

    def _read_profile(self, path, profile_id):
        directory(path)
        entry = data(path / RECORD)
        require(isinstance(entry, dict) and set(entry) == {"schema", "id", "previous", "builds"}
                and type(entry["schema"]) is int and entry["schema"] == 1 and entry["id"] == profile_id
                and isinstance(entry["builds"], list), f"invalid profile record: {path}")
        if entry["previous"] is not None:
            token(PROFILE, entry["previous"], "previous profile")
            require(entry["previous"] != profile_id, f"profile refers to itself: {path}")
        builds = [ref(item) for item in entry["builds"]]
        require(len({item[0] for item in builds}) == len(builds), f"ambiguous profile: {path}")
        links, helpers, dirs = self.profile_entries(builds)
        found = {RECORD}
        for child, info in walk(path):
            relative = child.relative_to(path).as_posix()
            if relative in dirs:
                directory(child)
            elif relative in links:
                require(stat.S_ISLNK(info.st_mode) and os.readlink(child) == str(links[relative]),
                        f"unexpected profile link: {child}")
            elif relative in helpers:
                checked(child, stat.S_ISREG)
                require(child.read_bytes() == helpers[relative] and info.st_mode & 0o100,
                        f"unexpected profile helper: {child}")
            else:
                require(relative == RECORD, f"unmanaged profile entry: {child}")
            found.add(relative)
        require(found == dirs | links.keys() | helpers.keys() | {RECORD}, f"incomplete profile: {path}")
        return entry, builds

    def export_targets(self, prefix, declared, *, package):
        def checked_target(relative, kind, *, executable=False):
            path = prefix / relative
            try:
                info = checked(confined(path, prefix), stat.S_ISREG)
                require(not executable or info.st_mode & 0o100, "target is not executable")
            except FileNotFoundError as error:
                raise ValueError(f"missing declared {kind} for {package}: {relative}") from error
            except (OSError, ValueError, RuntimeError) as error:
                raise ValueError(f"invalid declared {kind} for {package}: {relative}: {error}") from error
            return path

        programs = {}
        generated = {}
        wrappers = declared.get("wrappers", [])
        for executable in declared["bin"]:
            kind = "wrapper target" if executable in wrappers else "executable"
            path = checked_target(f"bin/{executable}", kind, executable=True)
            if executable in wrappers:
                generated[f"bin/{executable}"] = f'#!/bin/sh\nexec {shlex.quote(str(path))} "$@"\n'.encode()
            else:
                programs[f"bin/{executable}"] = path
        for manual in declared["man"]:
            programs[manual] = checked_target(manual, "manual")
        for helper in declared["helpers"]:
            path = checked_target(f"share/kervlo/{helper}", "helper")
            target = shlex.quote(str(path))
            relative = f"bin/{helper}"
            require(relative not in generated, f"export name conflict: {relative}")
            generated[relative] = f"#!/bin/sh\nprintf '%s\\n' {target}\n".encode()
        return programs, generated

    def profile_entries(self, builds):
        dirs = {"bin", "share", "share/man"}
        links = {}
        helpers = {}
        owners = {}
        for build in builds:
            entry = self.record(build)
            require(public(entry["exports"]), f"private profile entry: {build[0]}")
            package_links, package_helpers = self.export_targets(
                self.prefix(build), entry["exports"], package=build[0])
            claim_exports(owners, build[0], [*package_links, *package_helpers])
            for relative in package_links:
                if relative.startswith("share/man/"):
                    dirs.add(str(Path(relative).parent))
            links.update(package_links)
            helpers.update(package_helpers)
        return links, helpers, dirs

    @contextlib.contextmanager
    def scratch(self, parent, role):
        require((role == "stage" and parent == self.state / "staging")
                or (role == "work" and self.cache is not None and parent == self.cache / "work"),
                f"unexpected scratch parent: {parent}")
        writable_directory(parent)
        self.guard_write()
        path = Path(tempfile.mkdtemp(prefix=f"{role}-", dir=parent))
        expected = directory(path, private=True)
        self.guard_write()
        mark(path, role)
        original = None
        try:
            yield path
        except StoreBoundary:
            self.reject()
            raise
        except BaseException as error:
            original = error
            raise
        finally:
            try:
                if not self.rejected:
                    self.guard_write()
                    purge(self, path, role, expected)
            except StoreBoundary as violation:
                if original is None:
                    raise
                with contextlib.suppress(OSError):
                    print(f"cleanup stopped at {path}: {violation}", file=sys.stderr)
                raise original from violation
            except (KeyboardInterrupt, OSError, ValueError) as error:
                if original is None:
                    raise
                with contextlib.suppress(OSError):
                    print(f"{error}; preserving the original operation failure", file=sys.stderr)

    def switch_outcome(self, stage, profile_id):
        """Classify a failed switch from the last confirmed stage and, where needed, the observed state."""
        if stage == "not published":
            return stage
        if stage == "switched":
            return "switched, cleanup failed"
        try:
            link = self.root / "active"
            if lookup(link) is not None and active_target(link)[0] == profile_id:
                return "switched"
            return "published, not switched" if lookup(self.profiles / profile_id) is not None else "not published"
        except (OSError, ValueError):
            return "unknown"

    def activate(self, builds, previous):
        """Publish one complete profile and replace the active link once.

        Profile directory publication and the atomic link replacement, the commit point, are separate steps.
        A failure reports which of them took effect and preserves the original error.
        """
        profile_id = uuid.uuid4().hex
        stage = "not published"
        try:
            links, helpers, dirs = self.profile_entries(builds)
            with self.scratch(self.state / "staging", "stage") as scratch:
                path = scratch / "profile"
                self.guard_write()
                path.mkdir()
                for relative in sorted(dirs):
                    (path / relative).mkdir()
                for relative, target in links.items():
                    (path / relative).symlink_to(target)
                for relative, contents in helpers.items():
                    helper = path / relative
                    helper.write_bytes(contents)
                    helper.chmod(0o500)
                write_data(path / RECORD, {"schema": 1, "id": profile_id, "previous": previous,
                                           "builds": sorted(builds)})
                self._read_profile(path, profile_id)
                require(not exists(self.profiles / profile_id), "profile ID collision")
                (scratch / "next").symlink_to(f"profiles/{profile_id}")
                require(self.active() == previous, "active profile changed while building")
                stage = "publishing"
                self.guard_write()
                path.rename(self.profiles / profile_id)
                stage = "published, not switched"
                self.guard_write()
                os.replace(scratch / "next", self.root / "active")
                stage = "switched"
        except (OSError, ValueError, RuntimeError, KeyboardInterrupt):
            outcome = self.switch_outcome(stage, profile_id)
            with contextlib.suppress(OSError):
                message = SWITCH_OUTCOMES[outcome].format(profile=profile_id)
                print(console.rows([("Impact", outcome), ("", message)], sys.stderr), file=sys.stderr)
            raise
        return profile_id


def identity_hash(identity):
    import hashlib

    return hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
