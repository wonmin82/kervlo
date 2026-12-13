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

from host_tools import SYSTEM_PATH, host_file, optional_host_absent
from store import BUILD_DIR, NAME, SYSTEM_TOOL_DIRS, confined, inside, require, walk


LINUX_ABI = re.compile(
    r"(?:lib(?:c|m|dl|pthread|rt|resolv|util|anl|gcc_s|stdc\+\+|atomic)"
    r"\.so(?:\.[0-9]+)+|ld-linux-(?:aarch64|x86-64)\.so\.[12])\Z"
)
MACHO_MAGIC = {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
               b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"}
MACHO_SYSTEM = ("/usr/lib/", "/System/Library/Frameworks/")
ELF_LOADERS = {"x86_64": "/lib64/ld-linux-x86-64.so.2", "arm64": "/lib/ld-linux-aarch64.so.1"}
LLVM_I386_CRT = frozenset(Path("lib/clang/23/lib/linux") / name for name in (
    "clang_rt.crtbegin-i386.o", "clang_rt.crtend-i386.o",
))


def output(*command):
    return subprocess.check_output(command, text=True, encoding="utf-8", errors="replace")


def check_elf_arch(file, arch, info):
    expected = {"x86_64": "Advanced Micro Devices X86-64", "arm64": "AArch64"}[arch]
    require(re.search(r"^\s*Machine:\s+" + re.escape(expected) + r"\s*$", info, re.M)
            and re.search(r"^\s*Class:\s+ELF64\s*$", info, re.M)
            and "little endian" in info, f"unexpected ELF architecture: {file}")


def check_i386_crt(file, logical, size):
    result = subprocess.run(["readelf", "-W", "-h", "-l", "-d", "-t", str(file)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    require(result.returncode == 0 and not result.stderr,
            f"cannot inspect LLVM CRT object {logical}: {result.stderr.strip() or result.returncode}")
    info = result.stdout
    header, _, section_info = info.partition("\nSection Headers:\n")
    expected = {
        "Class": "ELF32", "Data": "2's complement, little endian", "Machine": "Intel 80386",
        "Type": "REL (Relocatable file)", "Entry point address": "0x0",
        "Start of program headers": "0 (bytes into file)", "Number of program headers": "0",
        "Size of this header": "52 (bytes)", "Size of section headers": "40 (bytes)",
    }
    fields = dict(re.findall(r"^  ([A-Za-z ]+):[ \t]+([^\n]+)$", header, re.M))
    require(all(fields.get(key) == value for key, value in expected.items())
            and re.findall(r"^  Version:[ \t]+(.+)$", header, re.M) == ["1 (current)", "0x1"],
            f"expected a little-endian ELF32 i386 relocatable CRT with no program headers: {logical}")
    require("There are no program headers in this file." in info.splitlines()
            and "There is no dynamic section in this file." in info.splitlines(),
            f"unexpected program headers or dynamic section in LLVM CRT object: {logical}")

    # The wide section-details display puts type, address, file offset and size on the next line.
    sections = re.findall(r"^  \[[ \t]*(\d+)\] [^\n]*\n {6}[ \t]*(\S+)[ \t]+[0-9a-f]+"
                          r"[ \t]+([0-9a-f]+)[ \t]+([0-9a-f]+)[ \t]", section_info, re.M)
    start = re.fullmatch(r"([0-9]+) \(bytes into file\)", fields.get("Start of section headers", ""))
    require(start and len(sections) > 1 and sections[0][1] == "NULL"
            and "<corrupt>" not in section_info and "<no-strings>" not in section_info
            and fields.get("Number of section headers") == str(len(sections))
            and 52 <= int(start[1]) <= size - 40 * len(sections),
            f"malformed section table in LLVM CRT object: {logical}")
    for index, (number, kind, offset, length) in enumerate(sections):
        require(int(number) == index and kind not in {"DYNAMIC", "DYNSYM", "VERDEF", "VERNEED", "VERSYM"}
                and (kind == "NOBITS" or int(offset, 16) + int(length, 16) <= size),
                f"invalid section {number} ({kind}) in LLVM CRT object: {logical}")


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
    def __init__(self, host, image, prefix, runtime, *, package_root, external=None, package=None, optional=None):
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
        self.package = package
        self.optional = optional or {}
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
        check_elf_arch(file, self.arch, info)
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
        for prefix in forbidden:
            if prefix in line:
                return f"temporary build path {os.fsdecode(prefix)!r}"
        # Installed helpers/configuration may reference the owning or runtime prefixes.
        for match in re.finditer(re.escape(self.package_root) + rb"[a-z][a-z0-9-]*/[A-Za-z0-9._-]+-[0-9a-f]{64}(?=/|[^a-zA-Z0-9]|$)", line):
            if not any(match[0] == os.fsencode(prefix) for prefix in self.locations):
                return f"undeclared managed path {os.fsdecode(match[0])!r}"
        return None

    def check_host_interpreter(self, interpreter, file, *, optional=False):
        try:
            if optional and optional_host_absent(interpreter):
                self.script_tools.discard(interpreter)
                relative = file.relative_to(self.prefix)
                print(f"kervlo: optional host interpreter {interpreter} is unavailable for "
                      f"{self.package}:{relative}; this helper requires it to run", file=sys.stderr)
                return
            resolved = host_file(interpreter, executable=True)
            require(not optional or (str(resolved.parent) in SYSTEM_TOOL_DIRS and resolved.name != "env"
                                     and not inside(resolved, Path(os.fsdecode(self.package_root)))),
                    f"optional interpreter resolves outside the supported system tools: {resolved}")
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError(f"host interpreter {interpreter} required by installed script {file}: {error}") from error
        self.script_tools.add(interpreter)

    def shebang(self, line, file, *, optional=None):
        fields = line[2:].strip().split(maxsplit=1)
        require(fields and fields[0].startswith(b"/"), f"script has no absolute interpreter: {file}")
        interpreter = Path(os.fsdecode(fields[0]))
        via_env = interpreter == Path("/usr/bin/env")
        command = os.fsdecode(fields[1]) if via_env and len(fields) == 2 else ""
        if perl := self.external.get("perl"):
            if interpreter.name == "perl" or (via_env and command == "perl"):
                require(interpreter == Path(perl["file"]["path"]),
                        f"script does not use the recorded Perl interpreter: {file}")
        declared = {Path(item["file"]["path"]) for item in self.external.values()}
        if optional is not None:
            require(os.fsdecode(fields[0]) == optional,
                    f"optional interpreter mismatch for {file}: declared {optional}, found {os.fsdecode(fields[0])}")
            require(not via_env and interpreter not in declared
                    and not any(inside(interpreter, prefix) for prefix in self.locations),
                    f"invalid optional interpreter for {file}: {interpreter}")
            self.check_host_interpreter(interpreter, file, optional=True)
            return
        if interpreter not in self.script_tools and any(inside(interpreter, prefix) for prefix in self.locations):
            tool = self.location(interpreter)
            require(tool and os.access(tool, os.X_OK), f"missing executable managed interpreter: {file}")
            self.script_tools.add(interpreter)
        elif interpreter not in self.script_tools:
            require(interpreter in declared or str(interpreter.parent) in SYSTEM_TOOL_DIRS,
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

    def inspect_text(self, file, relative, forbidden, *, script, optional):
        for number, raw in enumerate(file.read_bytes().splitlines(), 1):
            line = raw.strip()
            if script and number == 1:
                if reference := self.effective_path(line, forbidden):
                    raise ValueError(f"{reference} in {self.package}:{relative}:{number} (interpreter)")
                self.shebang(line, self.prefix / relative, optional=optional)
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
            if reference := self.effective_path(line, forbidden):
                raise ValueError(f"{reference} in installed integration {self.package}:{relative}:{number}")

    def inspect(self, image, forbidden, exports, *, diagnostics=False):
        forbidden = [os.fsencode(path) for path in forbidden]
        if diagnostics:
            binary_paths = BinaryPaths(forbidden, self.package_root, self.locations)
        if exports["helpers"] or exports.get("wrappers"):
            host_file(Path("/bin/sh"), executable=True)
        if python := self.external.get("python"):
            launcher = confined(image / python["launcher"], image)
            require(launcher.is_file() and os.access(launcher, os.X_OK), f"invalid installed launcher: {launcher}")
            commands = [shlex.split(line) for line in launcher.read_text().splitlines()
                        if line.startswith("exec ")]
            require(len(commands) == 1 and commands[0][1:2] == [python["file"]["path"]],
                    f"installed Python launcher differs from its recorded interpreter: {launcher}")
        pending = set(self.optional)
        build = BUILD_DIR.fullmatch(self.prefix.name)
        crt_paths = ()
        if (self.os, self.arch, self.package) == ("Linux", "x86_64", "llvm") and build and build[1] == "23.1.7":
            crt_paths = LLVM_I386_CRT
        public = set()
        if pending or crt_paths:
            targets = ([image / "bin" / name for name in exports["bin"]]
                       + [image / "share/kervlo" / name for name in exports["helpers"]])
            for target in targets:
                info = confined(target, image).stat()
                public.add((info.st_dev, info.st_ino))
        for file, info in walk(image):
            relative = file.relative_to(image)
            logical = self.prefix / relative
            target_crt = relative in crt_paths
            if target_crt:
                require(stat.S_ISREG(info.st_mode) and confined(file, image) == file,
                        f"LLVM CRT must be a confined regular file: {logical}")
                require((info.st_dev, info.st_ino) not in public,
                        f"LLVM CRT cannot be a public export target: {logical}")
            if not stat.S_ISREG(info.st_mode):
                continue
            with file.open("rb") as stream:
                magic = stream.read(4)
            native = magic == b"\x7fELF" or magic in MACHO_MAGIC
            if target_crt:
                require(magic == b"\x7fELF", f"LLVM CRT is not an ELF object: {logical}")
                check_i386_crt(file, logical, info.st_size)
            elif magic == b"\x7fELF":
                self.elf(file, logical)
            elif magic in MACHO_MAGIC:
                self.macho(file, logical)
            script = bool(info.st_mode & 0o111 and magic.startswith(b"#!"))
            optional = self.optional.get(relative.as_posix())
            if optional is not None:
                require(script and info.st_mode & 0o100,
                        f"optional interpreter requires a regular executable script: {logical}")
                require((info.st_dev, info.st_ino) not in public,
                        f"public export target cannot have an optional interpreter: {logical}")
                pending.remove(relative.as_posix())
            if script or file.suffix in (".pc", ".la", ".cmake", ".cfg"):
                self.inspect_text(file, relative, forbidden, script=script, optional=optional)
            if native and diagnostics:
                binary_paths.report(file, self.package, relative)
        require(not pending, f"missing regular executable optional scripts for {self.package}: {', '.join(sorted(pending))}")
        for command in exports["bin"]:
            file = confined(image / "bin" / command, image)
            with file.open("rb") as stream:
                magic = stream.read(4)
            require(magic == b"\x7fELF" or magic in MACHO_MAGIC or magic.startswith(b"#!"),
                    f"export is neither a native program nor a script: {file}")


class BinaryPaths:
    """Report bounded distinct prefixes without treating binary strings as loader inputs."""

    LIMIT = 10

    def __init__(self, forbidden, package_root, locations):
        temporary = b"|".join(map(re.escape, sorted(set(forbidden), key=len, reverse=True)))
        managed = (re.escape(package_root) + NAME.pattern[:-2].encode("ascii") + b"/"
                   + BUILD_DIR.pattern[:-2].encode("ascii"))
        self.patterns = []
        boundary = rb"(?![a-zA-Z0-9._-])"
        if temporary:
            self.patterns.append(("temporary build path", re.compile(b"(?:" + temporary + b")" + boundary)))
        self.patterns.append(("undeclared managed path", re.compile(managed + boundary)))
        self.locations = {os.fsencode(prefix) for prefix in locations}
        # A name and version may each use 48 bytes. Keep one extra byte for the boundary.
        self.overlap = 1 + max([len(package_root) + 48 + 1 + 48 + 1 + 64, *map(len, forbidden)])

    def report(self, file, package, relative):
        seen = {}
        additional = False
        with file.open("rb") as stream:
            tail = b""
            while True:
                chunk = stream.read(1024 * 1024)
                if not additional:
                    data = tail + chunk
                    for category, pattern in self.patterns:
                        for match in pattern.finditer(data):
                            prefix = match[0]
                            if ((chunk and match.end() == len(data)) or prefix in seen
                                    or (category == "undeclared managed path" and prefix in self.locations)):
                                continue
                            if len(seen) == self.LIMIT:
                                additional = True
                                break
                            seen[prefix] = category
                        if additional:
                            break
                    tail = data[-self.overlap:]
                if not chunk:
                    break
        if seen:
            print("kervlo: unclassified native binary path", file=sys.stderr)
            print(f"  Package: {ascii(package)}\n  Artifact: {ascii(relative.as_posix())}", file=sys.stderr)
            for prefix, category in seen.items():
                print(f"  Category: {category}\n  Matched prefix: {ascii(os.fsdecode(prefix))}", file=sys.stderr)
            if additional:
                print("  Additional distinct prefixes detected", file=sys.stderr)
            print("  Action: check resource and helper lookup during native verification", file=sys.stderr)
