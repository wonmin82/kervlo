"""Read-only preflight for the Apple server used by the Darwin LLDB driver."""

from dataclasses import dataclass
from datetime import datetime, timezone
import os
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


def candidate_path(root, relative):
    # Fall through on a missing component only. Dangling links and unsafe ancestors fail closed.
    path = root
    resolved = host_directory(root)
    require(resolved == root, "debugserver search root changed")
    chosen = root / relative
    for part in relative.parts:
        parent = file_identity(resolved)
        path /= part
        try:
            info = path.lstat()
        except FileNotFoundError:
            require(host_directory(path.parent) == resolved and file_identity(resolved) == parent,
                    "debugserver search directory changed")
            return None
        if stat.S_ISLNK(info.st_mode):
            target = Path(os.readlink(path))
            if target.is_absolute() or ".." in target.parts:
                raise HostPathError(f"unsafe debugserver link {path} -> {target}", "unsafe link target")
        resolved = host_file(path, executable=True) if path == chosen else host_directory(path)
        if not inside(resolved, root):
            raise HostPathError(f"debugserver path outside {root}: {path} -> {resolved}", "search root escape")
    return path, resolved


def candidate(developer, sdk):
    require(inside(sdk, developer), "SDK outside selected developer tools")
    suffix = Path("LLDB.framework/Resources/debugserver")
    if developer.name == "Developer" and developer.parent.name == "Contents":
        require(inside(sdk, developer / "Platforms/MacOSX.platform/Developer/SDKs"),
                f"SDK does not match Xcode developer directory: {sdk}")
        first = candidate_path(developer.parent, "SharedFrameworks" / suffix)
        if first:
            return "Xcode SharedFrameworks", *first
    second = candidate_path(developer, "Library/PrivateFrameworks" / suffix)
    if second:
        provider = "Command Line Tools" if developer.name == "CommandLineTools" else "selected developer"
        return f"{provider} PrivateFrameworks", *second
    raise MissingServer(f"missing Apple debugserver for {developer} (SDK {sdk})")


def file_identity(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size


def select_server(native):
    require(native["os"] == "Darwin", "Apple debugserver requires macOS")
    try:
        developer, sdk = selection(native)
        provider, chosen, path = candidate(developer, sdk)
        before = tuple(map(file_identity, (developer, sdk, chosen, path)))
        arch = native["arch"]
        slices = probe("/usr/bin/lipo", "-archs", str(path)).split()
        require(arch in slices, f"debugserver {path} lacks native slice {arch}: {slices}")
        # Only Apple's own signed debugserver satisfies this requirement. No signing operation.
        probe("/usr/bin/codesign", "--verify", "--strict", "--all-architectures",
              '-R=anchor apple and identifier "com.apple.debugserver"', str(path))
        checksum = checked_tool_digest(path, {})
        require(selection(native) == (developer, sdk) and candidate(developer, sdk) == (provider, chosen, path)
                and tuple(map(file_identity, (developer, sdk, chosen, path))) == before,
                f"Apple tools or debugserver changed during preflight: {chosen}")
        return AppleServer(developer, sdk, provider, chosen, path, arch, before, checksum)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise ValueError(f"{datetime.now(timezone.utc).isoformat()} Apple debugserver unavailable: {error}") from error
