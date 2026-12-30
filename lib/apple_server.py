"""Read-only preflight for the Apple server used by the Darwin LLDB driver."""

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import stat
import subprocess

from host_tools import HostPathError, checked_tool_digest, host_directory, host_file, probe
from store import inside, require


@dataclass(frozen=True)
class AppleServer:
    developer: Path
    sdk: Path
    provider: str
    candidate: Path
    path: Path
    arch: str
    identity: tuple
    sha256: str
    walk: tuple
    anchors: tuple = ()

    def report(self):
        return (f"{datetime.now(timezone.utc).isoformat()} Apple debugserver ({self.provider}) {self.candidate} -> {self.path} | {self.arch} | "
                f"Apple signature and identifier verified | SHA-256 {self.sha256} | "
                "launch and attach permissions unverified")


def selection(native):
    developer = host_directory(Path(probe("/usr/bin/xcode-select", "-p")))
    xcrun = "/usr/bin/xcrun"
    sdk = probe(xcrun, "--sdk", "macosx", "--show-sdk-path")
    require(sdk == native["sdk"] and probe(xcrun, "--sdk", "macosx", "--show-sdk-version") == native["sdk_version"],
            f"Apple SDK selection changed: {sdk}")
    sdk = host_directory(Path(sdk))
    require(inside(sdk, developer), f"SDK {sdk} outside selected developer tools {developer}")
    for key, name in (("cc", "clang"), ("cxx", "clang++"), ("ld", "ld")):
        selected = probe(xcrun, "--sdk", "macosx", "--find", name)
        require(selected == native["tools"][key] and inside(host_file(Path(selected), executable=True), developer),
                f"Apple {name} does not match selected developer tools {developer}: {selected}")
    return developer, sdk


class MissingServer(ValueError):
    """All trusted search locations were checked and no candidate exists."""


def boundary(valid, reason):
    if not valid:
        raise HostPathError(f"Apple debugserver: {reason}", reason)


def candidate_path(root, relative):
    # A missing original component permits fallback. A missing link target
    # or a replacement during the walk is an integrity failure.
    seen = {}

    def check_link(entry, target):
        boundary(inside(entry.parent, root), "search root replaced")
        boundary(not target.is_absolute() and ".." not in target.parts, "unsafe link target")

    def observe(entry, info):
        if inside(entry, root):
            stamp = identity(info)
            boundary(seen.setdefault(entry, stamp) == stamp, "search component replaced")

    def recheck():
        for entry, stamp in seen.items():
            try:
                current = file_identity(entry)
            except FileNotFoundError as error:
                raise HostPathError("Apple search component missing", "search component disappeared") from error
            boundary(current == stamp, "search component replaced")

    resolved = host_directory(root, observe=observe, check_link=check_link)
    boundary(resolved == root, "search root changed")
    path = root
    chosen = root / relative
    for part in relative.parts:
        path /= part
        entry = resolved / part
        try:
            info = entry.lstat()
        except FileNotFoundError:
            recheck()
            return None
        observe(entry, info)
        if path == chosen:
            resolved = host_file(path, executable=True, observe=observe, check_link=check_link)
        else:
            resolved = host_directory(path, observe=observe, check_link=check_link)
        boundary(inside(resolved, root), "search root escape")
    recheck()
    return path, resolved, tuple(seen.items())


def candidate(developer, sdk):
    boundary(inside(sdk, developer), "SDK outside selected developer tools")
    suffix = Path("LLDB.framework/Resources/debugserver")
    if developer.name == "Developer" and developer.parent.name == "Contents":
        boundary(inside(sdk, developer / "Platforms/MacOSX.platform/Developer/SDKs"),
                 "SDK outside selected Xcode platform")
        first = candidate_path(developer.parent, "SharedFrameworks" / suffix)
        if first:
            return "Xcode SharedFrameworks", *first
    second = candidate_path(developer, "Library/PrivateFrameworks" / suffix)
    if second:
        provider = "Command Line Tools" if developer.name == "CommandLineTools" else "selected developer"
        return f"{provider} PrivateFrameworks", *second
    raise MissingServer(f"missing Apple debugserver for {developer} (SDK {sdk})")


def file_identity(path):
    return identity(path.lstat())


def trust(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid


def identity(info):
    return trust(info), info.st_ctime_ns, info.st_mtime_ns, info.st_size


def server_roots(developer, sdk, *, expected=None):
    """Pin the selected directories and aliases, including the SDK link chain."""
    seen = {}
    if expected is not None:
        prior_developer, prior_sdk, entries, _, _ = expected
        boundary((developer, sdk) == (prior_developer, prior_sdk), "developer or SDK selection changed")
        pinned = dict(entries)

    def observe(entry, info):
        # Unrelated changes to siblings above the tools do not replace an ancestor.
        stamp = trust(info) if stat.S_ISDIR(info.st_mode) else identity(info)
        if expected is not None:
            boundary(pinned.get(entry) == stamp, "developer or SDK path changed")
        boundary(seen.setdefault(entry, stamp) == stamp, "developer or SDK component replaced")

    tools = host_directory(developer, observe=observe)
    platform = host_directory(sdk, observe=observe)
    anchors = developer, sdk, tuple(seen.items()), file_identity(tools), file_identity(platform)
    boundary(expected is None or anchors == expected, "developer or SDK identity changed")
    return tools, platform, anchors


def confirm_absence(previous):
    """Only unlinking the regular leaf can explain a trusted second miss."""
    # The walk records physical entries in resolution order. Check each
    # ancestor before inspecting children, never resolving a saved alias.
    for entry, stamp in previous.walk:
        try:
            info = entry.lstat()
        except FileNotFoundError as error:
            _, _, mode, _, _ = stamp[0]
            if entry == previous.path and stat.S_ISREG(mode):
                return
            raise HostPathError("Apple search component missing", "search component disappeared") from error
        if entry == previous.path.parent and stat.S_ISDIR(info.st_mode):
            # Removing a child can change the directory times and size.
            boundary(trust(info) == stamp[0], "server parent replaced")
        else:
            boundary(identity(info) == stamp, "previous search component changed")
    boundary(False, "previous server still present after search miss")


def select_server(native):
    require(native["os"] == "Darwin", "Apple debugserver requires macOS")
    try:
        developer, sdk = selection(native)
        provider, chosen, path, walk = candidate(developer, sdk)
        before = tuple(map(file_identity, (developer, sdk, chosen, path)))
        arch = native["arch"]
        slices = probe("/usr/bin/lipo", "-archs", str(path)).split()
        require(arch in slices, f"debugserver {path} lacks native slice {arch}: {slices}")
        # Only Apple's own signed debugserver satisfies this requirement. No signing operation.
        probe("/usr/bin/codesign", "--verify", "--strict", "--all-architectures",
              '-R=anchor apple and identifier "com.apple.debugserver"', str(path))
        checksum = checked_tool_digest(path, {})
        require(selection(native) == (developer, sdk) and candidate(developer, sdk) == (provider, chosen, path, walk)
                and tuple(map(file_identity, (developer, sdk, chosen, path))) == before,
                f"Apple tools or debugserver changed during preflight: {chosen}")
        return AppleServer(developer, sdk, provider, chosen, path, arch, before, checksum, walk)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise ValueError(f"{datetime.now(timezone.utc).isoformat()} Apple debugserver unavailable: {error}") from error
