"""Retain bounded, private build-test failure evidence before scratch cleanup."""

import contextlib
import json
import os
import re
import selectors
import shutil
import stat
import subprocess
import sys
import tarfile
import time
from pathlib import Path

from audit import readelf_common, readelf_tool
from host_tools import SYSTEM_PATH, host_file
from store import UID, CommonError, StoreBoundary, directory, opened_directory, opened_scratch, require, same_directory


FD_KEY = "KERVLO_BUILD_TEST_DIAGNOSTICS_FD"
ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError, tarfile.TarError)
MAX_FILES = 64
MAX_FILE = 2 * 1024 * 1024
MAX_BYTES = 16 * 1024 * 1024
MAX_ENTRIES = 150_000
MAX_DEPTH = 24
MAX_METADATA = 128 * 1024
CHECKPOINT_DIR = ".kervlo-diagnostics"
CHECKPOINT_LIMIT = 32
CHECKPOINT_BYTES = 24 * 1024
CONFIG_FILES = {"config.log", "CMakeCache.txt", "CMakeConfigureLog.yaml", "CMakeError.log", "CMakeOutput.log",
                "meson-log.txt", "intro-buildoptions.json"}
ROOTS = ("stage-1", "stage-2", "stage-3", "build", "source")
WORKER_KEYS = ("CC", "CXX", "LD", "AR", "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "LIBS", "PKG_CONFIG",
               "PKG_CONFIG_PATH", "PKG_CONFIG_LIBDIR", "CMAKE_BUILD_PARALLEL_LEVEL", "SDKROOT",
               "MACOSX_DEPLOYMENT_TARGET", "KERVLO_ARCH", "KERVLO_LLVM_EXTRA_TARGET",
               "KERVLO_LLVM_GCC_INSTALL_DIR", "KERVLO_LLVM_GCC_TARGET", "KERVLO_PYTHON",
               "KERVLO_PYTHON_CONFIG", "KERVLO_PYTHON_LIBRARY", "KERVLO_JOBS", "KERVLO_LINK_JOBS")
SECRET = r"[\w.-]{0,128}(?:token|pass(?:word|phrase|wd)|secret|credential|(?:api|access|private)[_-]?key)[\w.-]{0,128}"
# Passed as the build of a step that continues the current build. An explicit None marks a common stage.
UNCHANGED = object()


def redact(value):
    value = re.sub(r"-----BEGIN [^\r\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^\r\n]*PRIVATE KEY-----|\Z)",
                   "[redacted private key]", value)
    value = re.sub(r"(?i)([\w+.-]+://)[^\s/@]+@", r"\1[redacted]@", value)
    value = re.sub(rf"(?i)([?&]{SECRET}=)[^&#\s\"']+", r"\1[redacted]", value)
    value = re.sub(r"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b", "[redacted]", value)
    value = re.sub(r"(?im)(\b(?:proxy-)?authorization\s*:\s*)[^\r\n]+", r"\1[redacted]", value)
    value = re.sub(rf"(?im)^(\s*{SECRET}\s*:\s*)[|>][^\r\n]*(?:\r?\n[ \t]+[^\r\n]*)+", r"\1[redacted]", value)
    return re.sub(rf"(?im)(\b{SECRET}[\"']?(?::[\w-]+)?\s*(?:=|:)\s*)[^\r\n]+", r"\1[redacted]", value)


def json_payload(value):
    def sanitize(item):
        if isinstance(item, str):
            return redact(item)
        if isinstance(item, dict):
            return {key: sanitize(value) for key, value in item.items()}
        if isinstance(item, (list, tuple)):
            return [sanitize(value) for value in item]
        return item

    return (json.dumps(sanitize(value), ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode("ascii")


def file_info(fd, name, stream):
    found = os.stat(name, dir_fd=fd, follow_symlinks=False)
    require(stat.S_ISREG(found.st_mode) and found.st_uid == UID and found.st_nlink == 1
            and stat.S_IMODE(found.st_mode) == 0o600 and os.path.samestat(found, os.fstat(stream.fileno())),
            f"unsafe or replaced test file: {name}")


@contextlib.contextmanager
def exclusive_file(fd, name):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_APPEND
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), "wb") as stream:
        file_info(fd, name, stream)
        yield stream


@contextlib.contextmanager
def child_directory(fd, name, *, create=False, private=False):
    if create:
        os.mkdir(name, 0o700, dir_fd=fd)
    info = os.stat(name, follow_symlinks=False, dir_fd=fd)
    require(stat.S_ISDIR(info.st_mode) and info.st_dev == os.fstat(fd).st_dev and info.st_uid == UID
            and not info.st_mode & (0o7077 if private else 0o7022), f"unsafe diagnostic directory: {name}")
    with opened_directory(Path(name), parent_fd=fd, expected=info) as child:
        yield child
        require(os.path.samestat(os.stat(name, follow_symlinks=False, dir_fd=fd), os.fstat(child)),
                f"diagnostic directory changed: {name}")


@contextlib.contextmanager
def regular_file(fd, name, expected=None):
    def valid(info):
        return (stat.S_ISREG(info.st_mode) and info.st_uid == UID and info.st_nlink == 1
                and info.st_dev == os.fstat(fd).st_dev and not info.st_mode & 0o7022)

    found = os.stat(name, follow_symlinks=False, dir_fd=fd)
    require(valid(found) and (expected is None or os.path.samestat(found, expected)),
            f"unsafe diagnostic file: {name}")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
        opened = os.fstat(stream.fileno())
        require(valid(opened) and os.path.samestat(found, opened), f"diagnostic file changed: {name}")
        yield stream
        current = os.stat(name, follow_symlinks=False, dir_fd=fd)
        require(valid(current) and os.path.samestat(current, opened) and
                (current.st_size, current.st_mtime_ns) == (opened.st_size, opened.st_mtime_ns),
                f"diagnostic file changed while reading: {name}")


def save_file(fd, name, content):
    with exclusive_file(fd, name) as stream:
        try:
            stream.write(content)
            stream.flush()
            file_info(fd, name, stream)
        except OSError:
            # Remove only our incomplete output. The reader still treats a missing manifest as incomplete.
            with contextlib.suppress(OSError, ValueError):
                file_info(fd, name, stream)
                os.unlink(name, dir_fd=fd)
            raise


def clean_artifact(name, data):
    text = data.decode("utf-8", "replace")
    if name == "intro-buildoptions.json":
        try:
            options = json.loads(text)
        except (ValueError, RecursionError):
            # A clipped or invalid JSON document can hide option values from structured redaction.
            return b"[Meson build options omitted because JSON was incomplete or invalid]\n", False
        if not isinstance(options, list):
            return b"[Meson build options omitted because JSON did not contain an option list]\n", False
        for option in options:
            if isinstance(option, dict) and re.fullmatch(SECRET, str(option.get("name")), re.I):
                option["value"] = "[redacted]"
        return json_payload(options), True
    return redact(text).encode("utf-8"), True


@contextlib.contextmanager
def descended(fd, parts, *, create=False):
    with contextlib.ExitStack() as stack:
        for part in parts:
            require(part not in {"", ".", ".."} and "/" not in part, "invalid diagnostic path component")
            try:
                fd = stack.enter_context(child_directory(fd, part, create=create, private=create))
            except FileExistsError:
                require(create, f"unexpected diagnostic directory collision: {part}")
                fd = stack.enter_context(child_directory(fd, part, private=True))
        yield fd


class WorkEvidence:
    def __init__(self, fd, warnings):
        self.fd = fd
        self.warnings = warnings
        self.files = []
        self.bytes = 0
        self.deadline = time.monotonic() + 10

    def warn(self, message):
        if len(self.warnings) < 16:
            self.warnings.append(str(message)[:1024])

    def scan(self, fd, prefix, remaining, *, skip=()):
        with os.scandir(fd) as entries:
            for item in entries:
                if time.monotonic() >= self.deadline:
                    self.warn("diagnostic scan time limit reached")
                    return
                if not remaining[0]:
                    self.warn(f"directory scan limit reached under {prefix}")
                    return
                remaining[0] -= 1
                if item.name in skip or item.name in ("home", "tmp", "tools", "prefix"):
                    continue
                relative = prefix / item.name
                try:
                    if item.name in CONFIG_FILES and self.matches(relative):
                        self.copy(fd, relative, item.stat(follow_symlinks=False))
                    elif item.is_dir(follow_symlinks=False):
                        if len(relative.parts) >= MAX_DEPTH:
                            self.warn(f"directory depth limit reached at {relative}")
                            continue
                        with child_directory(fd, item.name) as child:
                            self.scan(child, relative, remaining)
                except ERRORS as error:
                    self.warn(f"{relative}: {error}")
                if len(self.files) >= MAX_FILES or self.bytes >= MAX_BYTES:
                    self.warn("diagnostic file count or total size limit reached")
                    return

    @staticmethod
    def matches(path):
        parent = {"CMakeConfigureLog.yaml": "CMakeFiles", "CMakeError.log": "CMakeFiles",
                  "CMakeOutput.log": "CMakeFiles", "meson-log.txt": "meson-logs",
                  "intro-buildoptions.json": "meson-info"}
        return path.name not in parent or path.parent.name == parent[path.name]

    def copy(self, source_fd, relative, expected):
        limit = min(MAX_FILE, MAX_BYTES - self.bytes)
        if not limit or len(self.files) >= MAX_FILES:
            return
        require(all(not re.search(r"[\x00-\x1f\x7f]", part) for part in relative.parts),
                "unsafe diagnostic path name")
        with regular_file(source_fd, relative.name, expected) as stream:
            data = stream.read(limit + 1)
        clean, complete = clean_artifact(relative.name, data[:limit])
        if not complete:
            self.warn(f"incomplete or invalid Meson build options: {relative}")
        if len(data) > limit or len(clean) > limit:
            self.warn(f"diagnostic size limit reached for {relative}")
        with descended(self.fd, relative.parts[:-1], create=True) as target:
            save_file(target, relative.name, clean[:limit])
        self.files.append(relative.as_posix())
        self.bytes += min(len(clean), limit)

    def collect(self, work, expected, stage_roots):
        with opened_scratch(work, "work", expected) as (_, fd, _, _):
            # Give each LLVM stage and the source tree an independent scan budget.
            roots = tuple(dict.fromkeys((*stage_roots, *ROOTS)))
            for name in roots:
                if len(self.files) >= MAX_FILES or self.bytes >= MAX_BYTES:
                    break
                try:
                    info = os.stat(name, follow_symlinks=False, dir_fd=fd)
                except FileNotFoundError:
                    continue
                try:
                    require(stat.S_ISDIR(info.st_mode), f"unsafe diagnostic search root: {name}")
                    with child_directory(fd, name) as child:
                        self.scan(child, Path("work") / name, [MAX_ENTRIES])
                except ERRORS as error:
                    self.warn(error)
            if len(self.files) < MAX_FILES and self.bytes < MAX_BYTES:
                self.scan(fd, Path("work"), [MAX_ENTRIES],
                          skip=(*roots, "home", "tmp", "tools", "bootstrap-1", "bootstrap-2", CHECKPOINT_DIR))
            require(same_directory(work, fd), f"diagnostic workspace changed: {work}")


def binary_output(command, fd):
    tool = shutil.which(command[0], path=SYSTEM_PATH)
    require(tool is not None, f"{command[0]} unavailable")
    host_file(Path(tool), executable=True)
    with subprocess.Popen([tool, *command[1:]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, pass_fds=(fd,),
                          env={"PATH": SYSTEM_PATH, "LC_ALL": "C"}) as child:
        end = time.monotonic() + 3
        output = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            try:
                while len(output) <= 48 * 1024:
                    remaining = end - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        return output.decode("utf-8", "replace"), f"{command[0]} diagnostic timed out"
                    chunk = os.read(child.stdout.fileno(), 4096)
                    if not chunk:
                        try:
                            status = child.wait(timeout=max(0, end - time.monotonic()))
                        except subprocess.TimeoutExpired:
                            return output.decode("utf-8", "replace"), f"{command[0]} diagnostic timed out"
                        return output.decode("utf-8", "replace"), f"{command[0]} exited with status {status}" if status else None
                    output.extend(chunk)
                return output[:48 * 1024].decode("utf-8", "replace"), f"{command[0]} output truncated"
            finally:
                if child.poll() is None:
                    with contextlib.suppress(ProcessLookupError):
                        child.kill()


class FailureDiagnostics:
    def __init__(self, home, requested, version, *, install):
        self.request = (requested, version)
        self.search_roots = ()
        self.build = None
        self.phase = None
        self.environment = None
        self.identity = {}
        self.audit_info = None
        self.captured = False
        self.fd = None
        self.warnings = []
        raw = os.environ.get(FD_KEY) if install else None
        if raw is None:
            return
        try:
            require(raw.isascii() and raw.isdecimal() and 3 <= int(raw) <= 1_048_576, "invalid diagnostics descriptor")
            fd = int(raw)
            run = home.parent
            require(home.name == "home" and run.parent.name == "kervlo-test-runs"
                    and re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{12}", run.name), "invalid diagnostics run location")
            self.path = run / "diagnostics"
            self.validate(fd)
            os.set_inheritable(fd, False)
            self.fd = fd
        except ERRORS:
            print_diagnostic_error("unable to validate the inherited diagnostic directory")

    @property
    def enabled(self):
        return self.fd is not None

    def validate(self, fd):
        for path in (self.path.parent.parent, self.path.parent, self.path.parent / "home", self.path):
            directory(path, private=True)
        require(same_directory(self.path, fd), "inherited diagnostic directory was replaced")

    def step(self, phase, build=UNCHANGED, identity=None, env=None, *, settings=None):
        """Record the phase. A different build, or None for a common stage, discards the previous build context."""
        if self.fd is None:
            return
        self.phase = phase
        if build is not UNCHANGED:
            if build != self.build or build is None:
                self.environment = None
                self.identity = {}
                self.audit_info = None
                self.search_roots = ()
                self.warnings = []
            self.build = build
            if build is None:
                return
            if env is not None:
                self.environment = {key: env[key] for key in WORKER_KEYS if key in env}
            identity = identity or {}
            host = identity.get("host", {})
            self.identity.update({key: identity[key] for key in ("build_only", "runtime") if key in identity})
            self.identity.update({key: host[key] for key in
                                  ("compiler_target", "sdk", "sdk_version", "gcc_installation", "python_embed")
                                  if key in host})
            if settings:
                self.identity["jobs"] = {
                    "compile": settings.jobs, "link": settings.link_jobs, "nested": settings.nested_jobs,
                    "jobs_source": settings.jobs_source, "link_source": settings.link_source,
                    "compile_applies": settings.jobs_source != "not applicable",
                    "link_applies": settings.link_source != "not applicable", "warnings": settings.warnings}

    def prepare_worker(self, work, env):
        if self.fd is None:
            return
        try:
            with opened_scratch(work, "work") as (_, fd, _, _):
                with child_directory(fd, CHECKPOINT_DIR, create=True, private=True):
                    pass
            env["KERVLO_BUILD_CHECKPOINT"] = "1"
        except ERRORS as error:
            self.warnings.append(f"worker checkpoints unavailable: {error}")

    def note_audit(self, inspector, image, error):
        if self.fd is None:
            return
        relative, rule = inspector.subject
        message = str(error)[:4096]
        failed_check = next((name for prefix, name in (
            ("unexpected ELF architecture:", "elf_architecture"),
            ("unexpected ELF interpreter:", "elf_interpreter"),
            ("unsupported ELF loader hook:", "elf_loader_hook"),
            ("unapproved i386 target ABI dependency", "i386_dependency_allowlist"),
        ) if message.startswith(prefix)), rule)
        details = {"rule": failed_check, "inspection": rule, "path": relative.as_posix() if relative else None,
                   "error": message, "host_architecture": inspector.arch, "observed_architecture": None}
        if rule in {"llvm_i386_crt", "llvm_i386_shared", "elf", "mach_o"}:
            details["expected_architecture"] = "i386" if rule.startswith("llvm_i386_") else inspector.arch
        self.audit_info = details
        if relative is None or rule not in {"elf", "mach_o", "llvm_i386_crt", "llvm_i386_shared"}:
            return
        try:
            # Walk from the private run, including the staging or installed prefix, without following links.
            parts = (image / relative).relative_to(self.path.parent).parts
            require(len(parts) <= 64, "audit diagnostic file path exceeds depth limit")
            with opened_directory(self.path.parent) as run_fd:
                require(os.path.samestat(os.stat("diagnostics", follow_symlinks=False, dir_fd=run_fd),
                                         os.fstat(self.fd)), "audit diagnostics run changed")
                with descended(run_fd, parts[:-1]) as parent_fd, regular_file(parent_fd, parts[-1]) as stream:
                    binary_fd = stream.fileno()
                    os_path = f"/proc/self/fd/{binary_fd}" if inspector.os == "Linux" else f"/dev/fd/{binary_fd}"
                    if rule == "mach_o":
                        command = ("otool", "-hv", "-l", os_path)
                    else:
                        # binary_output() resolves the same system-PATH readelf; the name keeps the audit.json key.
                        command = ("readelf", *readelf_common(readelf_tool()[2]), "-h", "-l", "-d", "-V", os_path)
                    output, warning = binary_output(command, binary_fd)
                    if warning:
                        self.warnings.append(warning)
                    details[command[0]] = output
                    observed = re.findall(r"^\s*Machine:\s*(.+)$", output, re.M)
                    if rule == "mach_o":
                        observed = sorted(set(re.findall(r"\b(?:ARM64E?|X86_64|I386|ARM)\b", output)))
                    details["observed_architecture"] = observed or None
        except (KeyboardInterrupt, *ERRORS) as problem:
            self.warnings.append(f"audit binary metadata unavailable: {str(problem) or 'interrupted'}")

    @contextlib.contextmanager
    def capture(self, work=None):
        expected = None
        if work is not None and self.fd is not None:
            try:
                expected = directory(work, private=True)
            except ERRORS as problem:
                self.warnings.append(f"cannot anchor diagnostic workspace: {problem}")
        try:
            yield
        except (KeyboardInterrupt, *ERRORS) as error:
            if (not isinstance(error, StoreBoundary) and not isinstance(error.__cause__, StoreBoundary)
                    and self.fd is not None and not self.captured):
                self.captured = True
                try:
                    self.save(error, work, expected)
                except (KeyboardInterrupt, *ERRORS) as problem:
                    print_diagnostic_error(str(problem) or "collection interrupted")
            raise

    def save(self, error, work, expected):
        self.validate(self.fd)
        with child_directory(self.fd, self.request[0], create=True, private=True) as fd:
            evidence = WorkEvidence(fd, self.warnings)
            interrupted = isinstance(error, KeyboardInterrupt)
            checkpoint = None
            if expected is not None and not interrupted:
                try:
                    checkpoint = last_checkpoint(work, expected)
                except ERRORS as problem:
                    evidence.warn(f"worker checkpoint unavailable: {problem}")
                try:
                    evidence.collect(work, expected, self.search_roots)
                except ERRORS as problem:
                    evidence.warn(problem)
            if self.audit_info is not None:
                try:
                    audit = json_payload(self.audit_info)
                    require(len(evidence.files) < MAX_FILES and len(audit) <= min(MAX_FILE, MAX_BYTES - evidence.bytes),
                            "audit evidence exceeds collection budget")
                    save_file(fd, "audit.json", audit)
                    evidence.files.append("audit.json")
                except ERRORS as problem:
                    evidence.warn(problem)
            status = "partial" if evidence.warnings else "complete" if evidence.files else "unavailable"
            if interrupted:
                status = "partial" if evidence.files else "unavailable"
                evidence.warn("interruption curtailed worker diagnostic collection")
            metadata = {"stage_roots": self.search_roots, "status": status, "failure_phase": self.phase, "collected_files": evidence.files,
                        "warnings": evidence.warnings, "requested": self.request,
                        # A common host tool or interpreter failure is not the failure of the build in progress.
                        "failed_build": None if isinstance(error, CommonError) else self.build,
                        "returncode": getattr(error, "returncode", 130 if interrupted else 1),
                        "error": str(error)[:4096] or "interrupted", "build_context": self.identity,
                        "worker_launch_environment": self.environment, "worker_checkpoint": checkpoint}
            payload = json_payload(metadata)
            require(len(payload) <= MAX_METADATA, "diagnostic metadata exceeds size limit")
            self.validate(self.fd)
            save_file(fd, "metadata.json", payload)


def print_diagnostic_error(message):
    with contextlib.suppress(OSError, KeyboardInterrupt):
        print(f"kervlo: failure diagnostics: {redact(message)[:1024]}", file=sys.stderr)


def diagnostic_result(fd, name, *, interrupted=False):
    result = {"status": "unavailable", "directory": None, "collected_files": [], "warnings": [],
              "failure_phase": None}
    try:
        with child_directory(fd, name, private=True) as child:
            result["directory"] = f"diagnostics/{name}"
            with regular_file(child, "metadata.json") as stream:
                file_info(child, "metadata.json", stream)
                data = stream.read(MAX_METADATA + 1)
            require(len(data) <= MAX_METADATA, "diagnostic metadata exceeds size limit")
            metadata = json.loads(data)
            require(isinstance(metadata, dict) and metadata.get("status") in ("complete", "partial", "unavailable"),
                    "invalid diagnostic manifest")
            files, warnings, phase = (metadata[key] for key in ("collected_files", "warnings", "failure_phase"))
            require(isinstance(files, list) and len(files) <= MAX_FILES + 1
                    and all(isinstance(relative, str) for relative in files) and len(set(files)) == len(files)
                    and isinstance(warnings, list) and len(warnings) <= 16
                    and all(isinstance(warning, str) for warning in warnings)
                    and (phase is None or isinstance(phase, str)), "invalid diagnostic result")
            for relative in files:
                path = Path(relative)
                require(path.as_posix() == relative and not path.is_absolute() and
                        (path == Path("audit.json") or 2 <= len(path.parts) <= MAX_DEPTH
                         and path.parts[0] == "work" and path.name in CONFIG_FILES), "unexpected diagnostic file name")
                with descended(child, path.parts[:-1]) as parent:
                    with regular_file(parent, path.name) as stream:
                        file_info(parent, path.name, stream)
                result["collected_files"].append(relative)
            result["collected_files"].append("metadata.json")
            result.update(status=metadata["status"], warnings=warnings, failure_phase=phase)
            if interrupted and result["status"] == "complete":
                result["status"] = "partial"
                result["warnings"].append("installation did not complete normally")
    except FileNotFoundError:
        if result["directory"]:
            result.update(status="partial" if interrupted else "failed",
                          warnings=["diagnostic manifest or a listed file is missing"])
        else:
            result["warnings"] = ["installation did not produce diagnostic evidence"]
    except (KeyError, *ERRORS) as error:
        result.update(status="partial" if interrupted and result["directory"] else "failed",
                      warnings=[redact(str(error))[:1024]])
    return result


def last_checkpoint(work, expected):
    with opened_scratch(work, "work", expected) as (_, fd, _, _):
        try:
            os.stat(CHECKPOINT_DIR, follow_symlinks=False, dir_fd=fd)
        except FileNotFoundError:
            return None
        with child_directory(fd, CHECKPOINT_DIR, private=True) as checkpoints:
            for number in range(CHECKPOINT_LIMIT, 0, -1):
                try:
                    with regular_file(checkpoints, f"{number}.json") as stream:
                        data = stream.read(CHECKPOINT_BYTES + 1)
                except FileNotFoundError:
                    continue
                require(len(data) <= CHECKPOINT_BYTES, "worker checkpoint exceeds size limit")
                value = json.loads(data)
                require(isinstance(value, dict) and value.get("phase") in
                        ("prepare", "configure", "build", "install", "recipe", "finish")
                        and isinstance(value.get("environment"), dict), "invalid worker checkpoint")
                return {"phase": value["phase"], "build_directory": value.get("build_directory"),
                        "environment": {key: value["environment"][key] for key in WORKER_KEYS
                                        if isinstance(value["environment"].get(key), str)}}
    return None


def write_checkpoint(number, phase, output):
    if not number.isascii() or not number.isdecimal() or len(number) > 2 or not 1 <= int(number) <= CHECKPOINT_LIMIT:
        return
    work = Path(os.environ["KERVLO_WORK"])
    require(work.is_absolute(), "invalid worker checkpoint workspace")
    environment = {key: os.environ[key][:2048] for key in WORKER_KEYS if key in os.environ}
    payload = json_payload({"phase": phase, "build_directory": output, "environment": environment})
    require(len(payload) <= CHECKPOINT_BYTES, "worker checkpoint exceeds size limit")
    with opened_scratch(work, "work") as (_, fd, _, _):
        with child_directory(fd, CHECKPOINT_DIR, private=True) as checkpoints:
            save_file(checkpoints, f"{number}.json", payload)


if __name__ == "__main__":
    try:
        write_checkpoint(*sys.argv[1:])
    except (KeyError, *ERRORS) as error:
        print_diagnostic_error(str(error))
        sys.exit(1)
