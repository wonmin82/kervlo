"""Inspect native loader metadata without running installed programs."""

import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from host_tools import SYSTEM_PATH, host_file
from store import confined, inside, require, walk


LINUX_ABI = re.compile(
    r"(?:lib(?:c|m|dl|pthread|rt|resolv|util|anl|gcc_s|stdc\+\+|atomic)"
    r"\.so(?:\.[0-9]+)+|ld-linux-(?:aarch64|x86-64)\.so\.[12])\Z"
)
MACHO_MAGIC = {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
               b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"}
MACHO_SYSTEM = ("/usr/lib/", "/System/Library/Frameworks/")
ELF_LOADERS = {"x86_64": "/lib64/ld-linux-x86-64.so.2", "arm64": "/lib/ld-linux-aarch64.so.1"}


def output(*command):
    return subprocess.check_output(command, text=True, encoding="utf-8", errors="replace")


def parse_elf_versions(info, file):
    """Parse GNU readelf's separate VERNEED and VERDEF tables."""
    headers = list(re.finditer(r"^Version (symbols|definition|needs) section '[^'\n]+' "
                               r"contains ([0-9]+) entr(?:y|ies):\s*$", info, re.M))
    diagnostic = f"invalid or unsupported GNU readelf version information: {file}"
    require(headers or "No version information found in this file." in info, diagnostic)
    tables = {}
    for index, header in enumerate(headers):
        kind, count = header[1], int(header[2])
        require(kind not in tables, diagnostic)
        end = headers[index + 1].start() if index + 1 < len(headers) else len(info)
        tables[kind] = (count, info[header.end():end])
    requirements, definitions = {}, set()
    for kind, tag in (("needs", "VERNEED"), ("definition", "VERDEF")):
        dynamic = re.findall(rf"\({tag}NUM\)\s+([0-9]+)\s*$", info, re.M)
        count, section = tables.get(kind, (0, ""))
        if re.search(rf"\({tag}(?:NUM)?\)", info):
            require(dynamic == [str(count)] and count > 0, diagnostic)
        if kind == "definition":
            names = re.findall(r"^\s*(?:0x)?[0-9a-f]+:\s+Rev:\s+\d+\s+Flags:.*?\s+Index:\s+\d+"
                               r"\s+Cnt:\s+\d+\s+Name:\s+(\S+)\s*$", section, re.M)
            require(len(names) == count and len(set(names)) == count, diagnostic)
            definitions.update(names)
        else:
            groups = list(re.finditer(r"^\s*(?:0x)?[0-9a-f]+:\s+Version:\s+\d+\s+File:\s+(\S+)"
                                      r"\s+Cnt:\s+(\d+)\s*$", section, re.M))
            require(len(groups) == count, diagnostic)
            for index, group in enumerate(groups):
                end = groups[index + 1].start() if index + 1 < len(groups) else len(section)
                entries = re.findall(r"^\s*(?:0x)?[0-9a-f]+:\s+Name:\s+(\S+)\s+Flags:\s+([^\n]+?)"
                                     r"\s+Version:\s+\d+\s*$", section[group.end():end], re.M)
                require(group[1] not in requirements and len(entries) == int(group[2]), diagnostic)
                versions = {}
                for name, flags in entries:
                    bits = {flag.strip().upper() for flag in flags.split("|")}
                    require(bits == {"NONE"} or bits == {"WEAK"}, diagnostic)
                    require(name not in versions, diagnostic)
                    versions[name] = "WEAK" in bits
                requirements[group[1]] = versions
    return requirements, definitions


class Audit:
    def __init__(self, host, image, prefix, runtime, *, package_root, external=None):
        self.os = host["os"]
        self.arch = host["arch"]
        self.prefix = prefix
        self.package_root = os.fsencode(package_root) + b"/"
        self.elf_headers = set()
        self.elf_sonames = {}
        self.elf_versions = {}
        self.macho_headers = set()
        self.locations = {prefix: image, **{path: path for path in runtime}}
        self.external = external or {}
        self.script_tools = set()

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
            if os.path.lexists(path):
                resolved = path.resolve(strict=True)
                require(str(resolved).startswith(MACHO_SYSTEM) and resolved.is_file(),
                        f"system library escapes approved paths: {path}")
            return path
        raise ValueError(f"undeclared loader path: {path}")

    def elf_arch(self, file, info=None):
        if file in self.elf_headers:
            return
        if info is None:
            info = output("readelf", "-W", "-h", str(file))
        expected = {"x86_64": "Advanced Micro Devices X86-64", "arm64": "AArch64"}[self.arch]
        require(re.search(r"^\s*Machine:\s+" + re.escape(expected) + r"\s*$", info, re.M)
                and re.search(r"^\s*Class:\s+ELF64\s*$", info, re.M)
                and "little endian" in info, f"unexpected ELF architecture: {file}")
        self.elf_headers.add(file)

    def elf_library(self, file, needed):
        if file not in self.elf_sonames:
            info = output("readelf", "-W", "-h", "-d", str(file))
            self.elf_arch(file, info)
            require(re.search(r"^\s*Type:\s+DYN\b", info, re.M),
                    f"ELF dependency is not a shared object: {file}")
            self.elf_sonames[file] = re.findall(r"\(SONAME\)[^\n]*\[([^\]]*)\]", info)
        require(self.elf_sonames[file] in ([], [needed]), f"ELF SONAME mismatch for {needed}: {file}")

    def system_elf(self, soname, file):
        require(LINUX_ABI.fullmatch(soname), f"undeclared ELF dependency in {file}: {soname}")
        multiarch = "aarch64-linux-gnu" if self.arch == "arm64" else "x86_64-linux-gnu"
        roots = [Path(path) for path in ("/lib", "/lib64", "/usr/lib", "/usr/lib64")]
        roots += [Path("/lib") / multiarch, Path("/usr/lib") / multiarch]
        roots = {path.resolve(strict=True) for path in roots if path.is_dir()} & set(roots)
        candidates = set()
        for directory in roots:
            path = directory / soname
            if path.is_file():
                resolved = path.resolve(strict=True)
                info = resolved.stat()
                require(resolved.parent in roots and stat.S_ISREG(info.st_mode) and info.st_uid == 0
                        and not info.st_mode & 0o022, f"untrusted host ABI library: {path}")
                candidates.add(resolved)
        require(len(candidates) == 1, f"missing or ambiguous host ABI library in {file}: {soname}")
        provider = next(iter(candidates))
        self.elf_library(provider, soname)
        return provider

    def versions(self, file):
        if file not in self.elf_versions:
            info = output("readelf", "-W", "--dynamic", "--version-info", str(file))
            self.elf_versions[file] = parse_elf_versions(info, file)
        return self.elf_versions[file]

    def elf(self, file, logical):
        require(self.os == "Linux", f"ELF on a non-Linux host: {file}")
        info = output("readelf", "-W", "-h", "-l", "-d", str(file))
        self.elf_arch(file, info)
        interpreters = re.findall(r"Requesting program interpreter: ([^\]]+)\]", info)
        require(not interpreters or interpreters == [ELF_LOADERS[self.arch]], f"unexpected ELF interpreter: {file}")
        if interpreters:
            interpreter = Path(interpreters[0])
            require(interpreter.resolve(strict=True) == self.system_elf(interpreter.name, file),
                    f"ELF interpreter resolves to a different host library: {file}")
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
        dependencies = re.findall(r"\(NEEDED\)[^\n]*\[([^\]]*)\]", info)
        versions, _ = self.versions(file)
        require(versions.keys() <= set(dependencies), f"ELF version requirements lack a DT_NEEDED entry: {file}")
        for needed in dependencies:
            require("/" not in needed and "$" not in needed and needed not in ("", ".", ".."),
                    f"unsupported ELF dependency name in {file}: {needed}")
            candidates = {target for path in search if (target := self.location(path / needed)) is not None}
            require(len(candidates) <= 1, f"ambiguous ELF dependency in {file}: {needed}")
            # Each object resolves its own dependencies, independently of inherited loader state.
            if candidates:
                provider = next(iter(candidates))
                self.elf_library(provider, needed)
            else:
                provider = self.system_elf(needed, file)
            if needed in versions:
                _, definitions = self.versions(provider)
                for name, weak in versions[needed].items():
                    if name in definitions:
                        continue
                    problem = f"{file} needs ELF version {name} from {needed}; {provider} does not define it"
                    if weak:
                        print(f"kervlo: weak requirement: {problem}", file=sys.stderr)
                    else:
                        raise ValueError(problem)

    def macho(self, file, logical):
        require(self.os == "Darwin", f"Mach-O on a non-macOS host: {file}")
        self.macho_arch(file)
        executable = bool(re.search(r"\b(?:MH_)?EXECUTE\b",
                                    output("otool", "-arch", self.arch, "-hv", str(file))))
        commands = output("otool", "-arch", self.arch, "-l", str(file))
        search = []
        loads = []
        for block in re.split(r"^Load command \d+\s*$", commands, flags=re.M)[1:]:
            command = re.search(r"^\s*cmd (LC_\w+)\s*$", block, re.M)
            require(command, f"unrecognized Mach-O load command: {file}")
            command = command[1]
            if command in ("LC_BUILD_VERSION", "LC_VERSION_MIN_MACOSX"):
                if command == "LC_BUILD_VERSION":
                    require(re.search(r"^\s*platform (?:macos|1)\s*$", block, re.M | re.I),
                            f"unexpected Mach-O target platform: {file}")
                minimum = re.search(r"^\s*(?:minos|version) ([0-9.]+)\s*$", block, re.M)
                require(minimum and self.macos_compatible(minimum[1]),
                        f"Mach-O deployment target exceeds current macOS: {file}")
            elif command == "LC_RPATH":
                value = re.search(r"^\s*path (.+) \(offset \d+\)$", block, re.M)
                require(value, f"missing Mach-O rpath: {file}")
                path = self.macho_path(value[1], logical, executable)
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
                suffix = Path(value[len("@rpath/"):])
                require(suffix.parts and not suffix.is_absolute() and ".." not in suffix.parts,
                        f"unsafe Mach-O install name in {file}: {value}")
                # An ID is a label. It has no consumer or runpath stack of its own.
                if command == "LC_ID_DYLIB":
                    continue
                candidates = [base / suffix for base in search]
            else:
                candidates = [self.macho_path(value, logical, executable)]
            resolved = {target for path in candidates if (target := self.location(path)) is not None}
            require(len(resolved) == 1, f"unresolved or ambiguous Mach-O dependency in {file}: {value}")
            if command == "LC_ID_DYLIB":
                require(resolved == {file}, f"Mach-O install name does not identify its library: {file}")
            else:
                target = next(iter(resolved))
                if not str(target).startswith(MACHO_SYSTEM):
                    self.macho_arch(target)

    def macho_arch(self, file):
        if file not in self.macho_headers:
            require(self.arch in output("lipo", "-archs", str(file)).split(),
                    f"missing native Mach-O slice: {file}")
            self.macho_headers.add(file)

    @staticmethod
    def macos_compatible(minimum):
        def version(value):
            parts = tuple(map(int, value.split(".")))
            return parts + (0,) * (3 - len(parts))

        host = platform.mac_ver()[0]
        return bool(host) and version(minimum) <= version(host)

    @staticmethod
    def macho_path(value, logical, executable):
        anchor, _, suffix = value.partition("/")
        if anchor == "@loader_path" or (anchor == "@executable_path" and executable):
            require(suffix and not suffix.startswith("/"), f"invalid Mach-O path in {logical}: {value}")
            return logical.parent / suffix
        require(value.startswith("/"), f"unsupported Mach-O loader path in {logical}: {value}")
        return Path(value)

    def effective_path(self, line, forbidden):
        if any(prefix in line for prefix in forbidden):
            return True
        # Installed helpers/configuration may reference the owning or runtime prefixes.
        for match in re.finditer(re.escape(self.package_root) + rb"[a-z][a-z0-9-]*/[A-Za-z0-9._-]+-[0-9a-f]{64}(?=/|[^a-zA-Z0-9]|$)", line):
            if not any(match[0] == os.fsencode(prefix) for prefix in self.locations):
                return True
        return False

    def check_host_interpreter(self, interpreter, file):
        try:
            host_file(interpreter, executable=True)
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError(f"host interpreter {interpreter} required by installed script {file}: {error}") from error
        self.script_tools.add(interpreter)

    def shebang(self, line, file):
        fields = line[2:].strip().split(maxsplit=1)
        require(fields and fields[0].startswith(b"/"), f"script has no absolute interpreter: {file}")
        interpreter = Path(os.fsdecode(fields[0]))
        via_env = interpreter == Path("/usr/bin/env")
        command = os.fsdecode(fields[1]) if via_env and len(fields) == 2 else ""
        if perl := self.external.get("perl"):
            if interpreter.name == "perl" or (via_env and command == "perl"):
                require(interpreter == Path(perl["file"]["path"]),
                        f"script does not use the recorded Perl interpreter: {file}")
        if interpreter not in self.script_tools and any(inside(interpreter, prefix) for prefix in self.locations):
            tool = self.location(interpreter)
            require(tool and os.access(tool, os.X_OK), f"missing executable managed interpreter: {file}")
            self.script_tools.add(interpreter)
        elif interpreter not in self.script_tools:
            declared = {Path(item["file"]["path"]) for item in self.external.values()}
            require(interpreter in declared or any(interpreter.parent == Path(directory)
                    for directory in SYSTEM_PATH.split(os.pathsep)),
                    f"undeclared external interpreter {interpreter}: {file}")
            self.check_host_interpreter(interpreter, file)
        if via_env:
            if re.fullmatch(r"[A-Za-z0-9_.+-]+", command) and (path := shutil.which(command, path=SYSTEM_PATH)):
                path = Path(path)
                if path not in self.script_tools:
                    self.check_host_interpreter(path, file)
            else:
                print(f"kervlo: /usr/bin/env interpreter depends on the user's PATH or options: {file}",
                      file=sys.stderr)

    def inspect_text(self, file, forbidden, *, script):
        for number, raw in enumerate(file.read_bytes().splitlines(), 1):
            line = raw.strip()
            if script and number == 1:
                require(not self.effective_path(line, forbidden), f"temporary or undeclared interpreter: {file}")
                self.shebang(line, self.prefix / file.relative_to(self.locations[self.prefix]))
                continue
            elif not line or line.startswith(b"#"):
                continue
            elif file.suffix == ".pc" and line.startswith((b"Name:", b"Description:", b"URL:", b"Version:")):
                continue
            elif file.suffix == ".la" and not line.startswith((b"dependency_libs=", b"libdir=", b"dlname=",
                                                               b"library_names=", b"old_library=")):
                continue
            elif file.suffix == ".cmake" and re.fullmatch(rb"message\([^)]*\)", line, re.I):
                continue
            require(not self.effective_path(line, forbidden),
                    f"temporary or undeclared managed path in installed integration: {file}:{number}")

    def inspect(self, image, forbidden, exports):
        forbidden = [os.fsencode(path) for path in forbidden]
        if exports["helpers"] or exports.get("wrappers"):
            host_file(Path("/bin/sh"), executable=True)
        if python := self.external.get("python"):
            launcher = confined(image / python["launcher"], image)
            require(launcher.is_file() and os.access(launcher, os.X_OK), f"invalid installed launcher: {launcher}")
            commands = [shlex.split(line) for line in launcher.read_text().splitlines()
                        if line.startswith("exec ")]
            require(len(commands) == 1 and commands[0][1:2] == [python["file"]["path"]],
                    f"installed Python launcher differs from its recorded interpreter: {launcher}")
        for file, info in walk(image):
            if not stat.S_ISREG(info.st_mode):
                continue
            with file.open("rb") as stream:
                magic = stream.read(4)
            logical = self.prefix / file.relative_to(image)
            native = magic == b"\x7fELF" or magic in MACHO_MAGIC
            if magic == b"\x7fELF":
                self.elf(file, logical)
            elif magic in MACHO_MAGIC:
                self.macho(file, logical)
            script = bool(info.st_mode & 0o111 and magic.startswith(b"#!"))
            if script or file.suffix in (".pc", ".la", ".cmake", ".cfg"):
                self.inspect_text(file, forbidden, script=script)
            elif native and contains_paths(file, lambda data: self.effective_path(data, forbidden),
                                           max(map(len, [*forbidden, self.package_root])) + 180):
                print(f"kervlo: informational or unclassified build path in {file}; "
                      "check resource and helper lookup during native verification", file=sys.stderr)
        for command in exports["bin"]:
            file = confined(image / "bin" / command, image)
            with file.open("rb") as stream:
                magic = stream.read(4)
            require(magic == b"\x7fELF" or magic in MACHO_MAGIC or magic.startswith(b"#!"),
                    f"export is neither a native program nor a script: {file}")


def contains_paths(file, matches_path, overlap):
    with file.open("rb") as stream:
        tail = b""
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            data = tail + chunk
            if matches_path(data):
                return True
            tail = data[-overlap:]
    return False
