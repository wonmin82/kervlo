"""Resolve an installed native Rust toolchain without invoking version managers."""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from audit import MACHO_MAGIC, check_elf_arch
from host_tools import SYSTEM_PATH, check_host_directory, host_file, probe, resolve_host_path
from source import digest
from store import require


RUST_TOOLS = {"cargo", "rustc"}
MINIMUM_RUST = (1, 49, 0)
EXPLICIT = "KERVLO_RUST_TOOLCHAIN"
ADVICE = f"activate an installed native Rust toolchain or set {EXPLICIT} to its real bin directory"
TOOLCHAIN_NAME = re.compile(
    r"(?:stable|beta|nightly|[0-9]+\.[0-9]+(?:\.[0-9]+)?)(?:-\d{4}-\d{2}-\d{2})?"
)


@dataclass(frozen=True)
class RustToolchain:
    origin: str
    target: str
    sysroot: Path
    tools: dict


def stable_path(value):
    require(re.fullmatch(r"/[A-Za-z0-9_./+@=-]+", value) and ".." not in Path(value).parts,
            f"expected a stable absolute Rust toolchain path: {value!r}")
    return Path(value)


def present(path):
    try:
        path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def tool_paths(path_list):
    """Recognize the caller's first entry for each command without executing it."""
    found = {}
    for entry in path_list.split(os.pathsep):
        if not entry.startswith("/"):
            continue
        for name in sorted(RUST_TOOLS - found.keys()):
            candidate = Path(entry) / name
            if not present(candidate):
                continue
            # stat follows candidate links so missing or inaccessible targets still fail.
            mode = candidate.stat().st_mode
            if stat.S_ISDIR(mode) or (stat.S_ISREG(mode) and not mode & 0o111):
                continue
            found[name] = candidate
        if found.keys() == RUST_TOOLS:
            break
    return found


def bin_paths(value):
    directory = resolve_host_path(stable_path(value))
    check_host_directory(directory, directory.lstat())
    return {name: directory / name for name in sorted(RUST_TOOLS) if present(directory / name)}


def checked_file(path, *, executable=False):
    return host_file(resolve_host_path(stable_path(str(path))), executable=executable)


def same_binary(left, right):
    return left.samefile(right) or (left.stat().st_size == right.stat().st_size and digest(left) == digest(right))


def resolve_pair(paths, origin):
    missing = sorted(RUST_TOOLS - paths.keys())
    require(not missing, f"{origin} is missing {', '.join(missing)}; {ADVICE}")
    tools = {name: checked_file(path, executable=True) for name, path in paths.items()}
    # A registered rustup proxy can be a hard link, symlink or copy of the dispatcher.
    proxies = []
    for name, path in paths.items():
        tool = tools[name]
        markers = dict.fromkeys((path.with_name("rustup"), tool.with_name("rustup")))
        if tool.name == "rustup" or any(
                present(marker) and same_binary(tool, checked_file(marker, executable=True)) for marker in markers):
            proxies.append(name)
    if proxies:
        require(len(proxies) == 2 and
                resolve_host_path(paths["cargo"].parent) == resolve_host_path(paths["rustc"].parent)
                and same_binary(tools["cargo"], tools["rustc"]),
                f"inconsistent Cargo/rustc pair includes a rustup proxy; {ADVICE}")
        return None
    require(tools["cargo"].parent == tools["rustc"].parent and
            not same_binary(tools["cargo"], tools["rustc"]),
            f"Cargo and rustc are not a consistent pair from one toolchain; {ADVICE}")
    for name, path in paths.items():
        require("shims" not in path.parts, f"unresolved version-manager shim for {name}: {path}; {ADVICE}")
    return tools


def rustup_settings(path, *, use_default):
    if not use_default and not present(path):
        return {}
    settings = checked_file(path)
    with settings.open("rb") as stream:
        raw = stream.read(65537)
    require(len(raw) <= 65536, f"rustup settings are too large: {settings}")
    fields = {}
    in_overrides = False
    for line in raw.decode("utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line == "[overrides]" and not in_overrides:
            if not use_default:
                break
            in_overrides = True
            continue
        require(not in_overrides, "rustup directory overrides require a resolved bin path")
        field = re.fullmatch(r'([a-z_]+)\s*=\s*"([^"]*)"(?:(?:\s+#.*)|\s*)', line)
        require(field and field[1] not in fields, f"unrecognized rustup settings format at {settings}")
        fields[field[1]] = field[2]
    return fields


def installed_rustup_bin(native_target):
    """Read only supported rustup selectors and its installed default."""
    selector = os.environ.get("RUSTUP_TOOLCHAIN")
    if selector and selector.startswith("/"):
        return stable_path(selector) / "bin"
    home = resolve_host_path(stable_path(os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup"))))
    check_host_directory(home, home.lstat())
    if not selector:
        cwd = Path.cwd()
        for directory in (cwd, *cwd.parents):
            if any(present(directory / item) for item in ("rust-toolchain", "rust-toolchain.toml")):
                raise ValueError("rustup project selector requires a resolved bin path")
    suffix = "-" + native_target
    if not selector or not selector.endswith(suffix):
        settings = rustup_settings(home / "settings.toml", use_default=not selector)
        selector = selector or settings.get("default_toolchain")
        require(selector, "rustup has no recognizable installed default toolchain")
        default_host = settings.get("default_host_triple", native_target)
        require(default_host == native_target or selector.endswith(suffix),
                f"rustup default host {default_host} is not {native_target}")
    require(TOOLCHAIN_NAME.fullmatch(selector.removesuffix(suffix)),
            f"unsupported rustup selection {selector!r}")
    if not selector.endswith(suffix):
        selector += suffix
    directory = home / "toolchains" / selector / "bin"
    require(present(directory), f"active rustup toolchain is not installed at {directory}")
    return directory


def select_tools(native_target):
    if EXPLICIT in os.environ:
        origin = EXPLICIT
        try:
            tools = resolve_pair(bin_paths(os.environ[EXPLICIT]), origin)
            require(tools is not None, f"expected real Cargo and rustc executables; {ADVICE}")
        except (OSError, ValueError) as error:
            raise ValueError(f"invalid {EXPLICIT}: {error}") from error
        return origin, tools
    active = tool_paths(os.environ.get("KERVLO_RUST_PATH", ""))
    origin = "caller PATH" if active else "system PATH"
    paths = active or tool_paths(SYSTEM_PATH)
    require(paths, f"missing Rust toolchain; {ADVICE}")
    tools = resolve_pair(paths, origin)
    if tools is None:
        origin = "installed rustup toolchain"
        try:
            tools = resolve_pair(bin_paths(str(installed_rustup_bin(native_target))), origin)
            require(tools is not None, "unresolved rustup proxy")
        except (OSError, ValueError) as error:
            raise ValueError(f"cannot resolve installed rustup toolchain: {error}; {ADVICE}") from error
    return origin, tools


def tool_version(name, report):
    version = re.match(rf"{name} ([0-9]+)\.([0-9]+)\.([0-9]+)(?:[ +\-]|$)", report)
    require(version, f"unrecognized {name} version: {report!r}")
    release = tuple(map(int, version.groups()))
    require(release >= MINIMUM_RUST, f"{name} requires version 1.49.0 or later; found {version[0].strip()}")
    designation = re.match(r"-(stable|beta|nightly)(?=[. +]|$)", report[version.end(3):])
    return release, designation[1] if designation else None


def rust_toolchain(host, inspection_tool):
    arch = "aarch64" if host["arch"] == "arm64" else "x86_64"
    target = f"{arch}-{'apple-darwin' if host['os'] == 'Darwin' else 'unknown-linux-gnu'}"
    origin, tools = select_tools(target)
    for name, path in tools.items():
        require(re.fullmatch(rf"{name}(?:[-.][0-9][0-9.]*)?", path.name) and "shims" not in path.parts,
                f"unresolved version-manager shim for {name}: {path}; {ADVICE}")
        with path.open("rb") as stream:
            magic = stream.read(4)
        require(magic in MACHO_MAGIC if host["os"] == "Darwin" else magic == b"\x7fELF",
                f"{name} is not a native executable for {host['os']}: {path}; {ADVICE}")
        if host["os"] == "Darwin":
            require(host["arch"] in probe(inspection_tool, "-archs", str(path)).split(),
                    f"unexpected Mach-O architecture for {name}: {path}; expected {host['arch']}")
        else:
            check_elf_arch(path, host["arch"], probe(inspection_tool, "-W", "-h", str(path)))
    cargo_report = probe(str(tools["cargo"]), "--version")
    rust_report = probe(str(tools["rustc"]), "--version", "--verbose")
    cargo_version = cargo_report.partition("\n")[0]
    rust_version = rust_report.partition("\n")[0]
    cargo_release, cargo_channel = tool_version("cargo", cargo_version)
    rust_release, rust_channel = tool_version("rustc", rust_version)
    require(cargo_release[:2] == rust_release[:2],
            f"Cargo and rustc release series differ: {cargo_version}; {rust_version}")
    require(not (cargo_channel and rust_channel) or cargo_channel == rust_channel,
            f"Cargo and rustc release channels differ: {cargo_version}; {rust_version}")
    actual_target = re.search(r"^host:\s*(\S+)\s*$", rust_report, re.M)
    require(actual_target and actual_target[1] == target,
            f"unsupported rustc host {actual_target[1] if actual_target else 'unknown'}; expected {target}")
    try:
        sysroot = resolve_host_path(stable_path(probe(str(tools["rustc"]), "--print", "sysroot")))
        check_host_directory(sysroot, sysroot.lstat())
        libdir = resolve_host_path(stable_path(probe(str(tools["rustc"]), "--print", "target-libdir")))
        check_host_directory(libdir, libdir.lstat())
        require(libdir.is_relative_to(sysroot) and libdir.parts[-3:] == ("rustlib", target, "lib"),
                f"native library directory is outside the expected sysroot: {libdir}")
    except (OSError, ValueError) as error:
        raise ValueError(f"incomplete or unsafe Rust sysroot for {target}: {error}") from error
    for library in ("std", "core"):
        candidates = list(libdir.glob(f"lib{library}-*.rlib"))
        require(candidates, f"Rust standard library for {target} is missing lib{library} in {libdir}")
        for path in candidates:
            checked_file(path)
    descriptions = {"cargo": cargo_version, "rustc": f"{rust_version} ({target})"}
    return RustToolchain(origin, target, sysroot,
                         {name: {"path": str(path), "version": descriptions[name]} for name, path in tools.items()})


def check_cargo_config():
    # Git starts Cargo at / with an absolute manifest path and fresh CARGO_HOME.
    for name in ("config", "config.toml"):
        config = Path("/") / ".cargo" / name
        require(not present(config), f"Cargo configuration at the filesystem root would affect isolation: {config}")
