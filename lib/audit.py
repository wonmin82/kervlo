"""Inspect native loader metadata without running installed programs."""

import os
import platform
import re
import shlex
import shutil
import signal
import stat
import struct
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

import console
from source import AUDIT_METER, audit_checkpoint
from engine import python_launcher
from host_tools import PROBE_ENV, SYSTEM_PATH, host_file, optional_host_absent, probe_stderr
from llvm_contract import ALIASES, LIBCXX_CONFIG, libcxx_launcher, llvm_commands
from store import BUILD_DIR, NAME, SYSTEM_TOOL_DIRS, UID, CommonError, checked, confined, inside, lookup, require, walk


LINUX_ABI = re.compile(
    r"(?:lib(?:c|m|dl|pthread|rt|resolv|util|anl|gcc_s|stdc\+\+|atomic)"
    r"\.so(?:\.[0-9]+)+|ld-linux-(?:aarch64|x86-64)\.so\.[12])\Z"
)
MACHO_MAGIC = {b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe",
               b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"}
MACHO_SYSTEM = ("/usr/lib/", "/System/Library/Frameworks/")
ELF_LOADERS = {"x86_64": "/lib64/ld-linux-x86-64.so.2", "arm64": "/lib/ld-linux-aarch64.so.1"}
LLVM_I386_ROOT = Path("lib/clang/23/lib/linux")
LLVM_I386_CRT = frozenset(LLVM_I386_ROOT / name for name in (
    "clang_rt.crtbegin-i386.o", "clang_rt.crtend-i386.o",
))
I386_C_ABI = frozenset(("libc.so.6", "libgcc_s.so.1", "ld-linux.so.2"))
I386_SANITIZER_ABI = I386_C_ABI | {"libdl.so.2", "librt.so.1", "libpthread.so.0", "libstdc++.so.6"}
LLVM_I386_SHARED = {
    LLVM_I386_ROOT / "libclang_rt.asan-i386.so": I386_SANITIZER_ABI | {"libm.so.6"},
    LLVM_I386_ROOT / "libclang_rt.ubsan_standalone-i386.so": I386_SANITIZER_ABI | {"libm.so.6"},
    LLVM_I386_ROOT / "libclang_rt.ubsan_minimal-i386.so": I386_C_ABI,
    LLVM_I386_ROOT / "libclang_rt.scudo_standalone-i386.so": I386_C_ABI | {"libpthread.so.0", "libdl.so.2", "libm.so.6"},
}
# Short and long names GNU readelf --help lists. -wN is optional (GNU Binutils 2.37+); the others are required by
# the inspections that pass them.
READELF_HELP = {
    "-W": "--wide", "-h": "--file-header", "-l": "--program-headers", "-S": "--section-headers",
    "-t": "--section-details", "-d": "--dynamic", "-V": "--version-info", "-L": "--lint",
    "--dyn-syms": "--dyn-syms", "-wN": "--debug-dump=no-follow-links",
}
READELF_REQUIRED = ("-W", "-h", "-l", "-d", "-V")
LLVM_TARGET_READELF = ("-t", "-S", "-L", "--dyn-syms")
# Capabilities of each verified readelf file identity seen by this process.
READELF_TOOLS = {}
# Keep a whole audit error inside the 4,096-character excerpt that dev build diagnostics retain.
MESSAGE_LIMIT = 3584
# In the C locale, each of these displays prints its heading or an explicit absence notice.
READELF_DISPLAYS = {
    "-h": ("ELF Header:",),
    "-l": ("Program Headers:", "There are no program headers in this file."),
    "-d": ("Dynamic section at offset", "There is no dynamic section in this file."),
}


PARENT_AUDIT = ContextVar("parent_audit_warning", default=None)


@contextmanager
def parent_audit_warnings(forward):
    """Limit developer rechecks to fixed warnings outside the live install pipe."""
    token = PARENT_AUDIT.set(forward)
    try:
        yield
    finally:
        PARENT_AUDIT.reset(token)


def audit_warning(label, message):
    forward = PARENT_AUDIT.get()
    if forward is None:
        print(console.rows([("Warn", message)], sys.stderr), file=sys.stderr)
    else:
        forward(f"Warning: {label}\n")


def inspection_command(command, *, capture_output=False, **options):
    # Required stderr observations (e.g. readelf) still participate in the verdict.
    stderr = subprocess.PIPE if capture_output else probe_stderr()
    if AUDIT_METER.get() is None:
        return subprocess.run(command, stdout=subprocess.PIPE, stderr=stderr, **options)
    audit_checkpoint("tool launch")
    timeout = options.pop("timeout", None)
    deadline = time.monotonic() + timeout if timeout is not None else None
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr, **options)
    try:
        while True:
            audit_checkpoint("tool wait")
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(command, timeout)
            try:
                stdout, stderr = child.communicate(timeout=.2)
                # Preserve actual tool failures even during a concurrent stop.
                if child.returncode in (-signal.SIGINT, -signal.SIGTERM) or (not child.returncode and not stderr):
                    audit_checkpoint("tool completion")
                return subprocess.CompletedProcess(command, child.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                continue
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=2)
        for pipe in (child.stdout, child.stderr):
            if pipe:
                pipe.close()


def output(*command):
    """Return a host tool's output. A tool that cannot be started is a common failure, not one artifact's."""
    try:
        result = inspection_command(command, text=True, encoding="utf-8", errors="replace")
        result.check_returncode()
        return result.stdout
    except OSError as error:
        raise CommonError(f"cannot run host tool {command[0]}: {error}") from error


def escaped(text, limit=240):
    """Escape untrusted text as one printable ASCII line of at most limit characters and a clip marker."""
    shown = re.sub(r"[^\x20-\x7e]", lambda match: ascii(match[0])[1:-1], text[:limit])
    return shown if len(text) <= limit and len(shown) <= limit else shown[:limit] + " [clipped]"


def message(lines):
    """Join diagnostic lines, keeping whole leading lines within MESSAGE_LIMIT characters."""
    kept, size = [], 0
    for index, line in enumerate(lines):
        if index and size + len(line) + 1 > MESSAGE_LIMIT - 48:
            kept.append(f"  [{len(lines) - index} further diagnostic lines omitted]")
            break
        kept.append(line)
        size += len(line) + 1
    return "\n".join(kept)


def listing(label, values, limit=16):
    """Bounded detail lines for an already ordered list; the caller reports its size first."""
    if not values:
        return []
    shown = f" (first {limit} shown)" if len(values) > limit else ""
    lines = [f"  {label}{shown}:", *(f"    {escaped(value, 120)}" for value in values[:limit])]
    return lines + ([f"    [{len(values) - limit} additional entries omitted]"] if len(values) > limit else [])


@dataclass(frozen=True)
class VerifiedBuild:
    package: str
    version: str
    build_id: str
    prefix: Path


@dataclass(frozen=True)
class AuditPolicy:
    llvm: bool
    i386: bool


def audit_policy(package, version, host):
    key = package, version, host["os"], host["arch"]
    return AuditPolicy(key[:2] == ("llvm", "23.1.7"),
                       key == ("llvm", "23.1.7", "Linux", "x86_64"))


class Violation(ValueError):
    def __init__(self, code, message, observed):
        super().__init__(message)
        self.code = code
        self.observed = observed


class AuditFailure(ValueError):
    def __init__(self, inspector, error):
        super().__init__(str(error))
        relative, rule = inspector.subject
        self.details = {
            "package": inspector.package, "version": inspector.version,
            "inspection": rule, "rule": getattr(error, "code", rule),
            "path": relative.as_posix() if relative else None,
            "expected_architecture": "i386" if rule.startswith("llvm_i386_") else inspector.arch,
            "host_architecture": inspector.arch, "observed_architecture": None,
            "observed": getattr(error, "observed", str(error)[:512]), "error": str(error)[:4096],
        }


class CommonAuditFailure(AuditFailure, CommonError):
    """Keep shared host failures distinct from an individual package's audit."""


# Match the complete source so a second assignment cannot hide behind a line break.
LIT_SETTING = r'(?im)^[ \t]*set\s*\(\s*"?LLVM_DEFAULT_EXTERNAL_LIT\b'


def check_lit(config, prefix):
    source = config.read_text()
    # This is a fixed generator output, not a general CMake interpreter. Reject
    # alternate spellings (including bracket arguments) before matching the line.
    require(source.count("LLVM_DEFAULT_EXTERNAL_LIT") == 1, f"ambiguous lit setting in {config}")
    settings = list(re.finditer(LIT_SETTING, source))
    require(len(settings) == 1, f"expected one LLVM_DEFAULT_EXTERNAL_LIT in {config}")
    line = source[settings[0].start():].splitlines()[0].strip()
    allowed = ("${LLVM_INSTALL_PREFIX}/bin/llvm-lit", str(prefix / "bin/llvm-lit"))
    require(any(re.fullmatch(r'(?i:set)\s*\(\s*LLVM_DEFAULT_EXTERNAL_LIT\s+("?)'
                             + re.escape(value) + r'\1\s*\)', line) for value in allowed),
            f"unsafe LLVM_DEFAULT_EXTERNAL_LIT in {config}")


def check_libcxx(image, system, artifact):
    root = image / "lib/kervlo-cxx"
    darwin = system == "Darwin"
    runtime = "libc++.1.dylib" if darwin else "libc++.so.1"
    provider = artifact(f"lib/kervlo-cxx/{runtime}", "library")
    versioned = r"libc\+\+\.1(?:\.[0-9]+)*\.dylib" if darwin else r"libc\+\+\.so\.1(?:\.[0-9]+)*"
    require(provider.parent == root and re.fullmatch(versioned, provider.name),
            f"invalid private libc++ provider: {provider}")
    linker = root / ("libc++.dylib" if darwin else "libc++.so")
    resolved = artifact(f"lib/kervlo-cxx/{linker.name}", "linker")
    if resolved == provider:
        return
    # Linux libc++ can install a small GNU ld INPUT script in place of a symlink.
    require(not darwin and resolved == linker and checked(linker, stat.S_ISREG).st_size <= 4096,
            f"invalid private libc++ linker input: {linker}")
    script = re.fullmatch(r"\s*INPUT\s*\(\s*libc\+\+\.so\.1(\s+-lc\+\+abi)?(\s+-lunwind)?\s*\)\s*",
                          linker.read_text())
    require(script, f"unrecognized private libc++ linker input: {linker}")
    for flag, name in zip(script.groups(), ("libc++abi", "libunwind")):
        if flag:
            selected = artifact(f"lib/kervlo-cxx/{name}.so", "library")
            require(selected.parent == root and re.fullmatch(re.escape(name) + r"\.so(?:\.[0-9]+)*", selected.name),
                    f"invalid private linker input: {selected}")


class PrivatePrefixes:
    """Stream bytes, including static archives. Only the managed work directory is in scope."""

    def __init__(self, work_root, workspace):
        self.root = os.fsencode(work_root) + b"/work-"
        if workspace is not None:
            require(workspace.parent == work_root, f"unexpected LLVM workspace: {workspace}")
        # Scratch names fit one filesystem component. Keep a trailing boundary byte
        # so bootstrap-10 at a read boundary is not mistaken for bootstrap-1.
        component = rb"[^/\0]{1,255}"
        self.pattern = re.compile(re.escape(self.root) + component + rb"/bootstrap-[12](?![a-zA-Z0-9._-])")
        self.overlap = len(self.root) + 255 + len(b"/bootstrap-1") + 1

    def check(self, file):
        with file.open("rb") as stream:
            tail = b""
            while True:
                audit_checkpoint("binary scan")
                chunk = stream.read(1024 * 1024)
                block = tail + chunk
                if self.root in block:
                    match = self.pattern.search(block)
                    require(not match or (chunk and match.end() == len(block)), f"private LLVM prefix in {file}")
                if not chunk:
                    break
                tail = block[-self.overlap:]


def readelf_query(path, option):
    """Run one capability query like host_tools.probe(), but also fail on stderr or empty output."""
    heading = f"GNU readelf capability query failed: {escaped(path)} {option}"
    try:
        result = inspection_command([path, option], cwd="/", env=PROBE_ENV, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise CommonError(message([heading, f"  Error: {escaped(str(error))}"])) from error
    if result.returncode or result.stderr or not result.stdout.strip():
        lines = result.stderr.splitlines()
        raise CommonError(message([
            heading, f"  Exit status: {result.returncode}",
            f"  Stderr lines: {len(lines)}" + (f" (first {min(len(lines), 8)} shown)" if lines else ""),
            *(f"    {escaped(line)}" for line in lines[:8]),
            *([] if result.stdout.strip() else ["  Stdout: empty"]),
        ]))
    return result.stdout


def readelf_tool():
    """Return the system-PATH GNU readelf, its version line and the READELF_HELP options its --help lists.

    The host tool checks run on every call. Query results are reused only for the same checked file identity,
    and a changed or replaced tool is queried again.
    """
    path = shutil.which("readelf", path=SYSTEM_PATH)
    if path is None:
        raise CommonError("missing host tool readelf; provision GNU readelf on the system PATH")
    try:
        resolved = host_file(Path(path), executable=True)
        info = os.stat(resolved)
    except (OSError, ValueError) as error:
        raise CommonError(f"host tool check failed for readelf at {path}: {escaped(str(error))}") from error
    key = (path, str(resolved), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
           info.st_mode, info.st_uid)
    if key in READELF_TOOLS:
        return READELF_TOOLS[key]
    version = readelf_query(path, "--version").splitlines()[0]
    usage = readelf_query(path, "--help")
    if not version.startswith("GNU readelf"):
        raise CommonError(f"system readelf is not GNU readelf: {path}: {escaped(version, 120)}")
    supported = frozenset(option for option, name in READELF_HELP.items()
                          if any(re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", usage)
                                 for token in (option, name)))
    if not supported:
        raise CommonError(f"cannot determine GNU readelf capabilities at {path}: unrecognized --help output")
    READELF_TOOLS[key] = (path, escaped(version, 120), supported)
    return READELF_TOOLS[key]


def readelf_common(supported):
    """Options for every inspection: wide output, and -wN when the tool lists it."""
    return ("-W", "-wN") if "-wN" in supported else ("-W",)


def readelf_missing(supported, options):
    return [f"{option} ({READELF_HELP.get(option, 'unlisted')})" for option in options if option not in supported]


def check_readelf(target_audit=False):
    """Fail before a build when the selected readelf does not list an option its ELF audits require.

    A missing common option affects every ELF audit. A missing LLVM target-object option affects that audit only.
    """
    path, version, supported = readelf_tool()
    missing = readelf_missing(supported, READELF_REQUIRED)
    if missing:
        raise CommonError(f"GNU readelf at {path} ({version}) does not list required inspection options in --help: "
                          + ", ".join(missing))
    target = readelf_missing(supported, LLVM_TARGET_READELF) if target_audit else []
    require(not target, f"GNU readelf at {path} ({version}) does not list the LLVM target-object inspection options "
                        "in --help: " + ", ".join(target))


def readelf(target, options, *, purpose, artifact=None, fd=None):
    """Run system-PATH GNU readelf once; fail closed on a missing capability or display, launch error, status or stderr.

    Without -wN the tool's own debug-link default applies. No failure is retried with other options.
    """
    path, version, supported = readelf_tool()
    artifact = target if artifact is None else artifact
    command = [path, *readelf_common(supported), *options, str(target)]
    details = [f"  Artifact: {escaped(str(artifact), 512)}", f"  Inspection: {purpose}",
               f"  Tool: {escaped(path)} | {version}", f"  Options: {' '.join(command[1:-1])}"]
    if "-wN" not in supported:
        details.append("  Debug-file discovery: tool default; --help does not list --debug-dump=no-follow-links")
    requirement = "  Requirement: exit status 0 and empty stderr from GNU readelf"
    missing = readelf_missing(supported, ("-W", *options))
    if missing:
        # A common option affects every ELF audit. An LLVM target-object option affects only this inspection.
        common = any(option not in supported for option in READELF_REQUIRED if option in ("-W", *options))
        raise (CommonError if common else ValueError)(message([
            "GNU readelf does not list a required inspection option in --help", *details,
            f"  Missing: {', '.join(missing)}"]))
    try:
        result = inspection_command(command, capture_output=True, pass_fds=() if fd is None else (fd,), text=True,
                                encoding="utf-8", errors="replace", env={**os.environ, "LC_ALL": "C"})
    except OSError as error:
        raise CommonError(message(["cannot run GNU readelf for ELF inspection", *details,
                                   f"  Error: {escaped(str(error))}", requirement])) from error
    if result.returncode or result.stderr:
        lines = result.stderr.splitlines()
        details += [f"  Exit status: {result.returncode}",
                    f"  Stderr lines: {len(lines)}" + (f" (first {min(len(lines), 8)} shown)" if lines else "")]
        details += [f"    {escaped(line)}" for line in lines[:8]]
        raise ValueError(message(["GNU readelf reported an error or warning during ELF inspection",
                                  *details, requirement]))
    for option in options:
        markers = READELF_DISPLAYS.get(option, ())
        require(not markers or any(marker in result.stdout for marker in markers),
                message([f"incomplete GNU readelf {option} display during ELF inspection", *details]))
    return result.stdout


def check_elf_arch(file, arch, info):
    expected = {"x86_64": "Advanced Micro Devices X86-64", "arm64": "AArch64"}[arch]
    valid = (re.search(r"^\s*Machine:\s+" + re.escape(expected) + r"\s*$", info, re.M)
             and re.search(r"^\s*Class:\s+ELF64\s*$", info, re.M)
             and "little endian" in info)
    if not valid:
        observed = re.findall(r"^\s*(?:Machine|Class|Data):\s+(.+)$", info, re.M)
        raise Violation("elf_architecture", f"unexpected ELF architecture: {file}", observed[:3])


def check_i386_crt(file, logical, size):
    info = readelf(file, ("-h", "-l", "-d", "-t"), purpose="LLVM i386 CRT object", artifact=logical)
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


def i386_dynamic(stream, size, logical):
    """Read the loader's dynamic table and tie it to the sections GNU readelf examines."""
    malformed = f"malformed ELF32 structures in LLVM target runtime: {logical}"

    def block(offset, length):
        require(0 <= offset <= size and 0 <= length <= size - offset, malformed)
        stream.seek(offset)
        payload = stream.read(length)
        require(len(payload) == length, malformed)
        return payload

    def table(offset, count, fmt):
        entry = struct.Struct(fmt)
        return list(entry.iter_unpack(block(offset, count * entry.size)))

    ident, kind, machine, version, entry, phoff, shoff, flags, ehsize, phsize, phnum, shsize, shnum, names = (
        struct.unpack("<16sHHIIIIIHHHHHH", block(0, 52)))
    require(ident[:7] == b"\x7fELF\x01\x01\x01" and ident[7] in (0, 3) and ident[8:] == b"\0" * 8
            and (kind, machine, version, entry, flags) == (3, 3, 1, 0, 0),
            f"expected a little-endian ELF32 i386 shared library with no entry point: {logical}")
    require((ehsize, phsize, shsize) == (52, 32, 40) and phoff >= ehsize and phnum > 0
            and shoff >= phoff + phnum * phsize and 0 < names < shnum < 0xff00, malformed)
    programs = table(phoff, phnum, "<8I")
    loads = [segment for segment in programs if segment[0] == 1]  # PT_LOAD
    dynamic = [segment for segment in programs if segment[0] == 2]  # PT_DYNAMIC
    require(loads and len(dynamic) == 1 and all(p[0] != 3 for p in programs),
            f"missing load/dynamic segments or unexpected ELF interpreter: {logical}")
    for kind, offset, address, _, length, memory, permissions, align in programs:
        require(offset + length <= size and address + memory <= 2**32
                and (align <= 1 or (align & (align - 1)) == 0), malformed)
        if kind == 1:
            require(length <= memory and (align <= 1 or address % align == offset % align)
                    and permissions & 3 != 3, malformed)
        # PT_GNU_STACK must not request an executable stack.
        require(kind != 0x6474e551 or not permissions & 1, malformed)

    def mapped(address, offset, length):
        return any(address - p[2] == offset - p[1] and p[1] <= offset <= offset + length <= p[1] + p[4]
                   for p in loads)

    sections = table(shoff, shnum, "<10I")
    require(sections[0] == (0,) * 10 and sections[names][1] == 3, malformed)  # SHT_STRTAB
    strings = block(*sections[names][4:6])
    require(strings.startswith(b"\0") and strings.endswith(b"\0"), malformed)
    for name, kind, bits, address, offset, length, link, _, align, entsize in sections:
        require(name < len(strings) and link < shnum and (align <= 1 or (align & (align - 1)) == 0)
                and address + length <= 2**32 and (not entsize or length % entsize == 0), malformed)
        if kind != 8:  # SHT_NOBITS occupies memory only.
            require(offset + length <= size and (not bits & 2 or mapped(address, offset, length)), malformed)

    def section(kind):
        found = [item for item in sections if item[1] == kind]
        require(len(found) == 1, malformed)
        return found[0]

    dyn = section(6)  # SHT_DYNAMIC
    sym = section(11)  # SHT_DYNSYM
    strtab = sections[dyn[6]]
    require(dyn[3:6] == (dynamic[0][2], dynamic[0][1], dynamic[0][4]) and dynamic[0][4] == dynamic[0][5]
            and 0 < dyn[5] <= 64 * 1024 and dyn[9] == 8 and sym[6] == dyn[6] and strtab[1] == 3
            and 0 < strtab[5] <= 4 * 1024 * 1024 and 0 < sym[5] <= 16 * 65536
            and sym[9] == 16 and all(item[2] & 2 for item in (dyn, sym, strtab)), malformed)
    tags = {}
    terminated = False
    for tag, value in table(dyn[4], dyn[5] // 8, "<II"):
        require((not terminated or tag == 0) and (tag != 0 or value == 0), malformed)
        if tag == 0:
            terminated = True
        else:
            tags.setdefault(tag, []).append(value)
    require(terminated and all(tag == 1 or len(values) == 1 for tag, values in tags.items())
            and tags.get(5) == [strtab[3]] and tags.get(10) == [strtab[5]]
            and tags.get(6) == [sym[3]] and tags.get(11) == [16], malformed)
    # Every table used by the loader must refer to file-backed load data.
    for pointer, length in ((3, None), (4, None), (7, 8), (12, None), (13, None), (17, 18), (23, 2),
                            (25, 27), (26, 28), (36, 35), (0x6ffffef5, None)):
        if pointer in tags or length in tags:
            address = tags.get(pointer, [-1])[0]
            count = tags.get(length, [1 if length is None else -1])[0]
            require(count >= 0 and any(p[2] <= address < p[2] + p[4] and address + count <= p[2] + p[4]
                                       and (pointer not in (12, 13) or p[6] & 1)
                                       for p in loads), malformed)
    for pointer, length, entsize, width in ((7, 8, 9, 12), (17, 18, 19, 8), (36, 35, 37, 4)):
        if entsize in tags:
            require(tags[entsize] == [width], malformed)
        if pointer in tags:
            require(entsize in tags and tags[length][0] % width == 0, malformed)
    if 23 in tags:
        require(tags.get(20) in ([7], [17]) and tags[2][0] % (12 if tags[20] == [7] else 8) == 0, malformed)
    for tag, kind in ((0x6ffffff0, 0x6fffffff), (0x6ffffffc, 0x6ffffffd), (0x6ffffffe, 0x6ffffffe)):
        if tag in tags or any(item[1] == kind for item in sections):
            version_section = section(kind)
            link = sections.index(sym) if tag == 0x6ffffff0 else dyn[6]
            require(tags.get(tag) == [version_section[3]] and version_section[2] & 2
                    and version_section[6] == link and version_section[5] > 0, malformed)
            if tag == 0x6ffffff0:
                require(version_section[9] == 2 and version_section[5] * 8 == sym[5], malformed)
    return tags, block(*strtab[4:6])


def check_i386_shared_runtime(file, logical, expected, allowed, image, prefix, package):
    def same_file(found):
        return (stat.S_ISREG(found.st_mode) and os.path.samestat(found, expected) and found.st_uid == UID
                and found.st_nlink == 1 and found.st_mode == expected.st_mode and not found.st_mode & 0o7222
                and (found.st_size, found.st_mtime_ns) == (expected.st_size, expected.st_mtime_ns))

    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(file, flags), "rb") as stream:
        fd = stream.fileno()
        require(same_file(os.fstat(fd)), f"unsafe or replaced LLVM target runtime: {logical}")
        tags, strings = i386_dynamic(stream, expected.st_size, logical)
        info = readelf(f"/proc/self/fd/{fd}", ("-h", "-l", "-S", "-d", "-V", "-L", "--dyn-syms"),
                       purpose="LLVM i386 shared runtime", artifact=logical, fd=fd)
        require(same_file(os.fstat(fd)) and same_file(file.lstat()) and confined(file, image) == file,
                f"LLVM target runtime changed during inspection: {logical}")
    # Standard linker tags only. DT_DEBUG, audit/filter hooks and unrecognized loader features fail closed.
    standard = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 23, 24, 25,
                26, 27, 28, 29, 30, 35, 36, 37, 0x6ffffef5, 0x6ffffff0, *range(0x6ffffff9, 0x70000000)}
    require(tags.keys() <= standard and not tags.get(30, [0])[0] & ~0x1b
            and not tags.get(0x6ffffffb, [0])[0] & ~0x9,
            f"unsupported loader hook or flags in LLVM target runtime: {logical}")
    require(strings.startswith(b"\0") and strings.endswith(b"\0"), f"invalid dynamic string table: {logical}")

    def names(tag):
        values = []
        for offset in tags.get(tag, []):
            require(0 < offset < len(strings) and strings[offset] != 0, f"invalid dynamic string: {logical}")
            values.append(strings[offset:strings.index(b"\0", offset)].decode("ascii"))
        return values

    needed = names(1)
    counts = Counter(needed)
    unexpected = sorted(counts.keys() - allowed)
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    if unexpected or duplicates:
        # Every entry was checked above. The counts come first, so a bounded report still shows the scale.
        raise Violation("i386_dependency_allowlist", message([
            f"unapproved i386 target ABI dependency in {escaped(str(logical), 512)}",
            f"  Package: {escaped(str(package))} {escaped(prefix.name)}",
            f"  Artifact: {escaped(logical.relative_to(prefix).as_posix(), 512)}",
            "  Policy: exact LLVM_I386_SHARED entry for LLVM 23.1.7 on Linux x86-64",
            f"  Unexpected dependencies (distinct names): {len(unexpected)}",
            f"  Duplicate dependencies (distinct names repeated): {len(duplicates)}, "
            f"extra DT_NEEDED entries: {sum(counts[name] - 1 for name in duplicates)}",
            f"  Allowed dependencies (names): {len(allowed)}",
            f"  Actual dependencies (DT_NEEDED entries): {len(needed)}",
            *listing("Unexpected dependency details", unexpected),
            *listing("Duplicate dependency details", [f"{counts[name]} entries: {name}" for name in duplicates]),
            *listing("Allowed dependency details", sorted(allowed)),
            *listing("Actual dependencies in DT_NEEDED order", needed),
        ]), {"unexpected": [escaped(v, 120) for v in unexpected[:16]],
              "duplicates": [escaped(v, 120) for v in duplicates[:16]]})
    require(names(14) in ([], [file.name]), f"LLVM target runtime SONAME mismatch: {logical}")
    # The pinned recipe passes this single install RPATH to nested stage-3 CMake builds.
    search = names(15) + names(29)
    if search:
        own = Path("lib/kervlo-cxx")
        require(search == [str(prefix / own)], f"unsupported LLVM target runtime search path: {logical}: {search}")
        directory = image / own
        require(confined(directory, image) == directory and directory.is_dir()
                and not any(os.path.lexists(directory / name) for name in needed),
                f"LLVM target runtime search path could select a managed provider: {logical}")
    require(all(label in info for label in ("ELF Header:", "Program Headers:", "Section Headers:",
                "Dynamic section at offset", "Symbol table")) and "<corrupt>" not in info
            and "<no-strings>" not in info, f"incomplete GNU readelf metadata: {logical}")
    requirements, _ = parse_elf_versions(info, logical)
    require(requirements.keys() <= set(needed)
            and (0x6ffffff0 in tags) == ("Version symbols section" in info)
            and (0x6ffffffe in tags) == bool(requirements), f"invalid i386 symbol version metadata: {logical}")


WARNING_SINK = ContextVar("optional_interpreter_warning", default=None)


def warning_text(build, script, interpreter):
    return (f"kervlo: optional host interpreter {interpreter} is unavailable for "
            f"{build[0]}:{script}; this helper requires it to run")


def interpreter_warning(message):
    stream = sys.stderr
    if stream is not None:
        try:
            print(console.rows([("Warn", message)], stream), file=stream, flush=True)
        except (OSError, ValueError):
            return  # Keep console errors separate from observation and receipt errors.


@contextmanager
def interpreter_warnings(forward=None):
    counts = Counter()

    def observe(build, script, interpreter):
        key = (tuple(build), script, interpreter)
        counts[key] += 1
        if counts[key] == 1:
            interpreter_warning(warning_text(*key))

    token = WARNING_SINK.set(forward or observe)
    try:
        yield
    finally:
        WARNING_SINK.reset(token)
        for (build, script, interpreter), count in counts.items():
            if count > 1:
                interpreter_warning(f"kervlo: {build[0]}:{build[2]} {script}: {interpreter} unavailable "
                                    f"({count - 1} additional observations)")


def warn_interpreter(build, script, interpreter):
    sink = WARNING_SINK.get()
    if sink is None:
        interpreter_warning(warning_text(build, script, interpreter))
    else:
        sink(build, script, interpreter)


class Audit:
    def __init__(self, host, image, prefix, runtime, *, package_root, external=None,
                 package=None, version=None, optional=None, workspace=None, build=None):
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
        self.version = version
        self.workspace = workspace
        self.policy = audit_policy(package, version, host)
        self.binary_types = {}
        self.build = build
        self.optional = optional or {}
        self.script_tools = set()
        self.subject = (None, "package_inspection")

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
            info = readelf(file, ("-h",), purpose="native ELF architecture")
        check_elf_arch(file, self.arch, info)
        self.elf_headers.add(file)

    def elf_library(self, file, needed):
        if file not in self.elf_sonames:
            info = readelf(file, ("-h", "-d"), purpose="ELF dependency provider")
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
            info = readelf(file, ("-d", "-V"), purpose="ELF symbol versions")
            self.elf_versions[file] = parse_elf_versions(info, file)
        return self.elf_versions[file]

    def elf(self, file, logical):
        require(self.os == "Linux", f"ELF on a non-Linux host: {file}")
        info = readelf(file, ("-h", "-l", "-d"), purpose="native ELF loader metadata")
        self.elf_arch(file, info)
        interpreters = re.findall(r"Requesting program interpreter: ([^\]]+)\]", info)
        if interpreters and interpreters != [ELF_LOADERS[self.arch]]:
            raise Violation("elf_interpreter", f"unexpected ELF interpreter: {file}", interpreters[:2])
        kind = re.search(r"^\s*Type:\s+(\w+)", info, re.M)
        if kind:
            self.binary_types[file] = {"REL": "object", "EXEC": "executable",
                                       "DYN": "executable" if interpreters else "library"}.get(kind[1])
        if interpreters:
            interpreter = Path(interpreters[0])
            require(interpreter.resolve(strict=True) == self.system_elf(interpreter.name, file),
                    f"ELF interpreter resolves to a different host library: {file}")
        if hook := re.search(r"\((?:AUDIT|DEPAUDIT|FILTER|AUXILIARY)\)", info):
            raise Violation("elf_loader_hook", f"unsupported ELF loader hook: {file}", hook[0])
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
                        audit_warning("unmet weak ELF version requirement", f"kervlo: weak requirement: {problem}")
                    else:
                        raise ValueError(problem)

    def macho(self, file, logical):
        require(self.os == "Darwin", f"Mach-O on a non-macOS host: {file}")
        self.macho_arch(file)
        header = output("otool", "-arch", self.arch, "-hv", str(file))
        # otool prefixes its table with the entire path, which can itself contain EXECUTE.
        rows = [line.split() for line in header.splitlines()]
        types = []
        for columns, values in zip(rows, rows[1:]):
            if columns[:1] == ["magic"] and "filetype" in columns:
                index = columns.index("filetype")
                require(len(values) > index and values[0].startswith("MH_MAGIC"), f"invalid Mach header: {file}")
                types.append(values[index].removeprefix("MH_"))
        require(len(types) == 1, f"expected a single native Mach header: {file}")
        executable = types[0] == "EXECUTE"
        self.binary_types[file] = {"EXECUTE": "executable", "DYLIB": "library"}.get(types[0])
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
                warn_interpreter(self.build, str(relative), str(interpreter))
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
                audit_warning("script interpreter depends on PATH or options",
                              f"kervlo: /usr/bin/env interpreter depends on the user's PATH or options: {file}")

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

    def artifacts(self, image, contract):
        for relative in contract["required"] + contract["optional"]:
            path = image / relative
            if relative in contract["optional"] and lookup(path) is None:
                continue
            self.subject = (Path(relative), "installation_artifact")
            target = confined(path, image)
            info = checked(target, stat.S_ISREG)
            require(info.st_size > 0, f"empty artifact: {relative}")
            if relative.startswith("bin/") and not relative.endswith(".cfg"):
                require(info.st_mode & 0o100 and os.access(path, os.X_OK), f"invalid executable: {path}")
                if self.binary_types.get(target) != "executable":
                    with target.open("rb") as stream:
                        require(stream.read(2) == b"#!", f"expected executable or script: {relative}")
            if path.parent == image / "lib" and path.suffix in (".so", ".dylib", ".a"):
                require(target.parent == image / "lib", f"wrong library location: {relative}")
                if path.suffix == ".a":
                    with target.open("rb") as stream:
                        require(info.st_size > 68 and stream.read(8) == b"!<arch>\n",
                                f"expected static archive: {relative}")
                else:
                    require(self.binary_types.get(target) == "library", f"expected shared library: {relative}")

    def llvm_outputs(self, image, exports, *, diagnostics):
        def artifact(name, kind):
            self.subject = (Path(name), "llvm_artifact")
            path = confined(image / name, image)
            info = checked(path, stat.S_ISREG)
            require(info.st_size > 0, f"empty LLVM artifact: {name}")
            if kind == "text":
                with path.open("rb") as stream:
                    require(b"\x00" not in stream.read(4096), f"expected text file: {name}")
            elif kind == "script":
                with path.open("rb") as stream:
                    require(stream.readline(32) == b"#!/bin/sh\n", f"invalid LLVM launcher: {name}")
            elif kind != "linker":
                require(self.binary_types.get(path) == kind, f"expected native {kind}: {name}")
            return path

        self.subject = (None, "llvm_exports")
        require(tuple(exports["bin"]) == llvm_commands(self.os)
                and not any(exports.get(k) for k in ("man", "helpers", "wrappers")), "unexpected LLVM exports")
        library = "libomp.dylib" if self.os == "Darwin" else "libomp.so"
        omp = artifact(f"lib/{library}", "library")
        pattern = r"libomp(?:\.[0-9]+)*\.dylib" if self.os == "Darwin" else r"libomp\.so(?:\.[0-9]+)*"
        require(omp.parent == image / "lib" and re.fullmatch(pattern, omp.name), f"invalid OpenMP provider: {omp}")
        for header in ("lib/clang/23/include/omp.h", "include/kervlo-cxx/v1/vector"):
            path = artifact(header, "text")
            require(path == image / header and not path.stat().st_mode & 0o111, f"invalid LLVM header: {path}")
        check_libcxx(image, self.os, artifact)
        config = artifact("lib/cmake/llvm/LLVMConfig.cmake", "text")
        check_lit(config, self.prefix)
        cfg = artifact("share/kervlo/libcxx.cfg", "text")
        require(cfg.read_bytes() == LIBCXX_CONFIG.encode(), f"invalid private libc++ configuration: {cfg}")
        if self.os == "Linux":
            machine = "aarch64" if self.arch == "arm64" else "x86_64"
            for obj in ("crtbegin", "crtend"):
                artifact(f"lib/clang/23/lib/linux/clang_rt.{obj}-{machine}.o", "object")
        commands = list(exports["bin"])
        if self.os == "Darwin" and lookup(image / "bin/lldb-server") is not None:
            # Apply the native helper policy without adding a profile export.
            commands.append("lldb-server")
        for command in commands:
            target = artifact(f"bin/{command}", "script" if command == "kervlo-clang-libc++" else "executable")
            if command == "kervlo-clang-libc++":
                require(target.read_bytes() == libcxx_launcher(self.prefix).encode(), f"incorrect launcher: {target}")
            names = (command, ALIASES.get(command, command))
            require(target.parent == image / "bin" and any(
                re.fullmatch(re.escape(name) + r"(?:-23(?:\.1(?:\.7)?)?)?", target.name) for name in names),
                f"invalid {command} target: {target}")
        # LLVM_DEFAULT_EXTERNAL_LIT may point at a launcher which upstream never installs.
        self.subject = (Path("bin/llvm-lit"), "llvm_optional_utility")
        present = lookup(image / "bin/llvm-lit") is not None
        if present:
            path = confined(image / "bin/llvm-lit", image)
            require(checked(path, stat.S_ISREG).st_mode & 0o100, f"invalid private llvm-lit: {path}")
        if diagnostics:
            print(f"LLVM private bin/llvm-lit present: {present}", file=sys.stderr)
        self.subject = (None, "package_inspection")

    def inspect(self, image, forbidden, exports, contract, *, diagnostics=False):
        try:
            self.inspect_files(image, forbidden, exports, diagnostics=diagnostics)
            self.artifacts(image, contract)
            if self.policy.llvm:
                self.llvm_outputs(image, exports, diagnostics=diagnostics)
        except CommonError as error:
            raise CommonAuditFailure(self, error) from error
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            raise AuditFailure(self, error) from error

    def inspect_files(self, image, forbidden, exports, *, diagnostics):
        self.subject = (None, "package_inspection")
        _, work_root = forbidden
        private = PrivatePrefixes(work_root, self.workspace) if self.policy.llvm else None
        forbidden = [os.fsencode(path) for path in forbidden]
        if diagnostics:
            binary_paths = BinaryPaths(forbidden, self.package_root, self.locations)
        if exports["helpers"] or exports.get("wrappers"):
            host_file(Path("/bin/sh"), executable=True)
        if python := self.external.get("python"):
            require(python["launcher"] == python_launcher(self.package), "wrong Python launcher provider")
            launcher = confined(image / python["launcher"], image)
            require(launcher.is_file() and os.access(launcher, os.X_OK), f"invalid installed launcher: {launcher}")
            commands = [shlex.split(line) for line in launcher.read_text().splitlines()
                        if line.startswith("exec ")]
            require(len(commands) == 1 and commands[0][1:2] == [python["file"]["path"]],
                    f"installed Python launcher differs from its recorded interpreter: {launcher}")
        pending = set(self.optional)
        if self.os == "Linux" and self.policy.llvm:
            self.subject = (None, "readelf_requirements")
            check_readelf(self.policy.i386)
        crt_paths, shared_paths = (), {}
        if self.policy.i386:
            crt_paths, shared_paths = LLVM_I386_CRT, LLVM_I386_SHARED
        public = set()
        if pending or crt_paths or shared_paths:
            targets = ([image / "bin" / name for name in exports["bin"]]
                       + [image / "share/kervlo" / name for name in exports["helpers"]]
                       + [image / name for name in exports["man"] if shared_paths])
            for target in targets:
                info = confined(target, image).stat()
                public.add((info.st_dev, info.st_ino))
        for file, info in walk(image):
            relative = file.relative_to(image)
            logical = self.prefix / relative
            target_crt = relative in crt_paths
            target_shared = shared_paths.get(relative)
            rule = "llvm_i386_crt" if target_crt else "llvm_i386_shared" if target_shared else "file_inspection"
            self.subject = (relative, rule)
            if self.policy.llvm and self.os == "Darwin":
                require(file.name.casefold() != "debugserver", f"unexpected packaged debugserver: {logical}")
            if target_crt or target_shared:
                label = "LLVM CRT" if target_crt else "LLVM target runtime"
                require(stat.S_ISREG(info.st_mode) and confined(file, image) == file,
                        f"{label} must be a confined regular file: {logical}")
                require((info.st_dev, info.st_ino) not in public,
                        f"{label} cannot be a public export target: {logical}")
            if not stat.S_ISREG(info.st_mode):
                self.subject = (None, "package_inspection")
                continue
            if private:
                private.check(file)
            if target_shared:
                check_i386_shared_runtime(file, logical, info, target_shared, image, self.prefix, self.package)
                magic = b"\x7fELF"
            else:
                with file.open("rb") as stream:
                    magic = stream.read(4)
            native = magic == b"\x7fELF" or magic in MACHO_MAGIC
            if target_crt:
                require(magic == b"\x7fELF", f"LLVM CRT is not an ELF object: {logical}")
                check_i386_crt(file, logical, info.st_size)
            elif magic == b"\x7fELF" and not target_shared:
                self.subject = (relative, "elf")
                self.elf(file, logical)
            elif magic in MACHO_MAGIC:
                self.subject = (relative, "mach_o")
                self.macho(file, logical)
            script = bool(info.st_mode & 0o111 and magic.startswith(b"#!"))
            optional = self.optional.get(relative.as_posix())
            if optional is not None:
                self.subject = (relative, "optional_interpreter")
                require(script and info.st_mode & 0o100,
                        f"optional interpreter requires a regular executable script: {logical}")
                require((info.st_dev, info.st_ino) not in public,
                        f"public export target cannot have an optional interpreter: {logical}")
                pending.remove(relative.as_posix())
            if script or file.suffix in (".pc", ".la", ".cmake", ".cfg"):
                self.subject = (relative, "installed_text")
                self.inspect_text(file, relative, forbidden, script=script, optional=optional)
            if native and diagnostics:
                self.subject = (relative, "optional_binary_paths")
                binary_paths.report(file, self.package, relative)
            self.subject = (None, "package_inspection")
        require(not pending, f"missing regular executable optional scripts for {self.package}: {', '.join(sorted(pending))}")
        for command in exports["bin"]:
            self.subject = (Path("bin") / command, "public_export")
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
                audit_checkpoint("binary scan")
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
