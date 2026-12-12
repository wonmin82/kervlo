"""Inspect native loader metadata without running installed programs."""

import os
import re
import stat
import subprocess
from pathlib import Path

from store import confined, inside, require, walk


LINUX_ABI = re.compile(
    r"(?:lib(?:c|m|dl|pthread|rt|resolv|util|anl|gcc_s|stdc\+\+|atomic|tinfo|ncursesw?)"
    r"\.so(?:\.[0-9]+)+|ld-linux-(?:aarch64|x86-64)\.so\.[12])\Z"
)
MACHO_MAGIC = {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
               b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"}
MACHO_SYSTEM = ("/usr/lib/", "/System/Library/Frameworks/")
ELF_LOADERS = {"x86_64": "/lib64/ld-linux-x86-64.so.2", "arm64": "/lib/ld-linux-aarch64.so.1"}


def output(*command):
    return subprocess.check_output(command, text=True, encoding="utf-8", errors="replace")


class Audit:
    def __init__(self, host, image, prefix, runtime):
        self.os = host["os"]
        self.arch = host["arch"]
        self.prefix = prefix
        self.locations = {prefix: image, **{path: path for path in runtime}}

    def location(self, path, *, directory=False):
        require(path.is_absolute(), f"loader path must be absolute: {path}")
        normalized = Path(os.path.normpath(path))
        for prefix, image in self.locations.items():
            if inside(normalized, prefix) and inside(path, prefix):
                result = image / path.relative_to(prefix)
                if not result.exists():
                    return None
                result = confined(result, image)
                valid = result.is_dir() if directory else result.is_file()
                require(valid, f"unexpected loader target type: {result}")
                return result
        if self.os == "Darwin" and not directory and path == normalized and str(path).startswith(MACHO_SYSTEM):
            # Dyld's shared cache need not expose these files in the filesystem.
            return path
        raise ValueError(f"undeclared loader path: {path}")

    def elf(self, file, logical):
        require(self.os == "Linux", f"ELF on a non-Linux host: {file}")
        info = output("readelf", "-W", "-h", "-l", "-d", str(file))
        expected = {"x86_64": "Advanced Micro Devices X86-64", "arm64": "AArch64"}[self.arch]
        require(re.search(r"^\s*Machine:\s+" + re.escape(expected) + r"\s*$", info, re.M)
                and re.search(r"^\s*Class:\s+ELF64\s*$", info, re.M)
                and "little endian" in info, f"unexpected ELF architecture: {file}")
        interpreters = re.findall(r"Requesting program interpreter: ([^\]]+)\]", info)
        require(not interpreters or interpreters == [ELF_LOADERS[self.arch]], f"unexpected ELF interpreter: {file}")
        require(not re.search(r"\((?:AUDIT|DEPAUDIT|FILTER|AUXILIARY)\)", info), f"unsupported ELF loader hook: {file}")
        tags = dict(re.findall(r"\((RUNPATH|RPATH)\)[^\n]*\[([^\]]*)\]", info))
        search = []
        for tag, paths in tags.items():
            for entry in paths.split(":"):
                entry = re.sub(r"^\$(?:ORIGIN|\{ORIGIN\})(?=/|$)", str(logical.parent), entry)
                require("$" not in entry, f"unsupported ELF token in {file}: {entry}")
                path = Path(entry)
                # Some builds put every dependency's lib and lib64 on the link line.
                # An absent directory cannot satisfy a dependency.
                if self.location(path, directory=True) is not None and tag == ("RUNPATH" if "RUNPATH" in tags else "RPATH"):
                    search.append(path)
        for needed in re.findall(r"\(NEEDED\)[^\n]*\[([^\]]*)\]", info):
            require("/" not in needed and "$" not in needed and needed not in ("", ".", ".."),
                    f"unsupported ELF dependency name in {file}: {needed}")
            if any(self.location(path / needed) is not None for path in search):
                continue
            # Evaluate each object separately; an executable's RUNPATH is not inherited.
            system_dirs = (Path("/lib"), Path("/lib64"), Path("/usr/lib"), Path("/usr/lib64"),
                           Path("/usr/lib") / ("aarch64-linux-gnu" if self.arch == "arm64" else "x86_64-linux-gnu"))
            require(LINUX_ABI.fullmatch(needed) and any((path / needed).is_file() for path in system_dirs),
                    f"unresolved or undeclared ELF dependency in {file}: {needed}")

    def macho(self, file, logical):
        require(self.os == "Darwin", f"Mach-O on a non-macOS host: {file}")
        archs = output("lipo", "-archs", str(file)).split()
        require(self.arch in archs, f"missing native Mach-O slice: {file}")
        commands = output("otool", "-arch", self.arch, "-l", str(file))
        search = []
        loads = []
        for block in re.split(r"^Load command \d+\s*$", commands, flags=re.M)[1:]:
            command = re.search(r"^\s*cmd (LC_\w+)\s*$", block, re.M)
            require(command, f"unrecognized Mach-O load command: {file}")
            command = command[1]
            if command == "LC_RPATH":
                value = re.search(r"^\s*path (.+) \(offset \d+\)$", block, re.M)
                require(value, f"missing Mach-O rpath: {file}")
                path = self.macho_path(value[1], logical)
                # lib paths recorded by the recipe may be absent in some prefixes.
                self.location(path, directory=True)
                search.append(path)
            elif command in {"LC_LOAD_DYLIB", "LC_LOAD_WEAK_DYLIB", "LC_REEXPORT_DYLIB",
                             "LC_LOAD_UPWARD_DYLIB", "LC_LAZY_LOAD_DYLIB", "LC_ID_DYLIB",
                             "LC_LOAD_DYLINKER"}:
                value = re.search(r"^\s*name (.+) \(offset \d+\)$", block, re.M)
                require(value, f"missing Mach-O install name: {file}")
                if command == "LC_LOAD_DYLINKER":
                    require(value[1] == "/usr/lib/dyld", f"unexpected dynamic linker: {file}")
                else:
                    loads.append((command, value[1]))
            elif command == "LC_DYLD_ENVIRONMENT":
                raise ValueError(f"unexpected Mach-O loader environment: {file}")
        for command, value in loads:
            if value.startswith("@rpath/"):
                candidates = [base / value[len("@rpath/"):] for base in search]
                if command == "LC_ID_DYLIB":
                    candidates = [logical.parent / value[len("@rpath/"):]]
            else:
                candidates = [self.macho_path(value, logical)]
            resolved = next((target for path in candidates if (target := self.location(path)) is not None), None)
            require(resolved is not None, f"unresolved Mach-O dependency in {file}: {value}")
            if command == "LC_ID_DYLIB":
                require(resolved == file, f"Mach-O install name does not identify its library: {file}")

    @staticmethod
    def macho_path(value, logical):
        if value.startswith("@loader_path/"):
            return logical.parent / value[len("@loader_path/"):]
        require(value.startswith("/"), f"unsupported Mach-O loader path in {logical}: {value}")
        return Path(value)

    def inspect(self, image, forbidden, exports):
        for file, info in walk(image):
            if not stat.S_ISREG(info.st_mode):
                continue
            with file.open("rb") as stream:
                magic = stream.read(4)
            logical = self.prefix / file.relative_to(image)
            if magic == b"\x7fELF":
                self.elf(file, logical)
            elif magic in MACHO_MAGIC:
                self.macho(file, logical)
            if (magic == b"\x7fELF" or magic in MACHO_MAGIC or (info.st_mode & 0o111)
                    or file.suffix in (".pc", ".la", ".cmake")):
                reject_paths(file, forbidden)
        for command in exports["bin"]:
            file = confined(image / "bin" / command, image)
            with file.open("rb") as stream:
                magic = stream.read(4)
            require(magic == b"\x7fELF" or magic in MACHO_MAGIC or magic.startswith(b"#!"),
                    f"export is neither a native program nor a script: {file}")


def reject_paths(file, prefixes):
    needles = [os.fsencode(prefix) for prefix in prefixes]
    if not needles:
        return
    overlap = max(map(len, needles)) - 1
    with file.open("rb") as stream:
        tail = b""
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            data = tail + chunk
            require(not any(needle in data for needle in needles), f"temporary build path in {file}")
            tail = data[-overlap:]
