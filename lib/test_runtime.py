"""Private case resources and bounded execution for reviewed probe controllers."""

import contextlib
import errno
import fcntl
import json
import os
import pty
import selectors
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path

from engine import freeze
from host_tools import SYSTEM_PATH, checked_tool_digest, host_file
from source import digest
from store import UID, directory, opened_directory, same_directory


LIMITS = {"seconds": 180, "output": 8 << 20, "disk": 256 << 20, "log": 256 << 10}


class Unavailable(Exception):
    """A prerequisite could not be prepared."""


class Unsafe(Exception):
    """Stop the run. A boundary or cleanup guarantee was lost."""


class Mismatch(ValueError):
    """A public, fixed diagnostic supplied by a trusted controller."""


def check(condition, reason):
    if not condition:
        raise Mismatch(reason)


def guard(condition, reason):
    if not condition:
        raise Unsafe(reason)


def command(installation, name):
    """Use the verified public entry, including invocation aliases, or private bin."""
    entry = installation.record
    relative = f"bin/{name}"
    path = installation.prefix / relative
    target = path.resolve(strict=True)
    guard(relative in entry["files"] and target.is_relative_to(installation.prefix)
          and target.is_file() and os.access(path, os.X_OK), "unverified package program")
    item = entry["files"][target.relative_to(installation.prefix).as_posix()]
    guard(item[0] == "file" and item[2] == digest(target), "package program changed")
    if name in entry["exports"]["bin"]:
        guard(installation.profile is not None, "missing test profile")
        path = installation.profile / relative
        if name in entry["exports"]["wrappers"]:
            # Profile wrappers are checked byte-for-byte by the store audit.
            guard(path.is_file() and not path.is_symlink(), "missing wrapper")
        else:
            guard(path.resolve(strict=True) == target, "wrong profile program")
    return path


def usage(fd, *, cleaning=False):
    total = 0
    device = os.fstat(fd).st_dev
    for _, dirs, files, current in os.fwalk(".", dir_fd=fd, onerror=raise_walk_error):
        for name in dirs + files:
            try:
                info = os.stat(name, dir_fd=current, follow_symlinks=False)
            except FileNotFoundError:
                if cleaning:
                    raise Unsafe("workspace changed during cleanup")
                continue
            guard(info.st_uid == UID and info.st_dev == device,
                  "foreign file in test workspace")
            if cleaning:
                guard(not stat.S_ISSOCK(info.st_mode), "unreleased test socket")
            total += info.st_size
    return total


def raise_walk_error(error):
    if not isinstance(error, FileNotFoundError):
        raise Unsafe("cannot inspect test workspace") from error


@contextlib.contextmanager
def workspace(parent_fd, path):
    """Delete only an anchored, independent case tree. Never follow its links."""
    guard(shutil.rmtree.avoids_symlink_attacks, "secure directory removal unavailable")
    os.mkdir(path.name, 0o700, dir_fd=parent_fd)
    with opened_directory(path, parent_fd=parent_fd, expected=directory(path, private=True)) as fd:
        try:
            for name in ("home", "tmp", "work"):
                os.mkdir(name, 0o700, dir_fd=fd)
            yield fd
        finally:
            guard(same_directory(path, fd), "workspace replaced")
            usage(fd, cleaning=True)
            guard(os.path.samestat(os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False), os.fstat(fd)),
                  "workspace changed before removal")
            shutil.rmtree(path.name, dir_fd=parent_fd)
            guard(path.name not in os.listdir(parent_fd), "workspace removal incomplete")


# Avoid preexec_fn in a process that may have a local HTTP fixture thread.
# The new session leader acquires only its own slave terminal before exec.
_CHILD = """
import fcntl, os, resource, signal, sys, termios
if sys.argv[1] == 'tty':
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
limit = int(sys.argv[2])
resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
signal.signal(signal.SIGPIPE, signal.SIG_DFL)
signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
os.execv(sys.argv[3], sys.argv[3:])
"""


def release(child):
    # An unreaped leader pins the group ID. Never signal a recycled PID
    # after wait/poll by a controller. Require separate detached cleanup.
    if child.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait(timeout=5)
    until = time.monotonic() + 3
    while True:
        try:
            os.killpg(child.pid, 0)
        except ProcessLookupError:
            return
        guard(time.monotonic() < until, "test process group still present")
        time.sleep(.05)


class Runtime:
    def __init__(self, context, installation, fixture, equipment, fd, deadline, authorize, stop):
        self.home, self.tmp = context.home, context.temporary
        self.work = self.home.parent / "work"
        self.tools, self.fixture = context.tools, fixture
        self.prefix, self.deps = installation.prefix, freeze(installation.deps)
        self.installation = installation
        self.identity = installation.record["identity"]
        host = self.identity["host"]
        self.system, self.arch = host["os"], host["arch"]
        self.equipment = freeze(equipment)
        self.fd, self.deadline, self.stop = fd, deadline, stop
        self.recheck = authorize
        self.children, self.callbacks = [], []
        self.observations = []
        self.log_size = self.output = 0
        self.last = None
        self.next_scan = self.next_check = 0
        self.anchors = {p: p.lstat() for p in (self.home, self.tmp, self.work)}

    def record(self, **fields):
        # Controllers submit only public observations. Never store raw streams,
        # environment, stdin, command arguments or arbitrary exceptions.
        value = json.dumps(fields, ensure_ascii=True, default=str)
        self.log_size += len(value) + 2
        check(self.log_size <= LIMITS["log"] - 16384, "case observation limit exceeded")
        self.observations.append(json.loads(value))

    def command(self, name):
        path = command(self.installation, name)
        self.record(program=path, target=path.resolve(strict=True))
        return path

    def host(self, name):
        host = self.identity["host"]
        external = self.identity["external"]
        kind = "python-embed" if name == "python" and "python-embed" in external else name
        expected = None
        if kind in external:
            item = external[kind]["file"]
            path, expected = Path(item["path"]), item["sha256"]
        elif name in host.get("tools", {}):
            path, expected = Path(host["tools"][name]), host["tool_digests"][name]
        elif name == "python":
            path = Path(host["python"][0])
            guard(path == Path(sys.executable), "engine Python changed")
        elif name == "perl":
            raise Unsafe("missing recorded interpreter")
        else:
            found = shutil.which(name, path=SYSTEM_PATH)
            if not found:
                raise Unavailable(f"missing host tool {name}")
            path = Path(found)
        try:
            actual = checked_tool_digest(path, {})
        except FileNotFoundError as error:
            raise Unavailable(f"missing host tool {name}") from error
        except ValueError as error:
            raise Unsafe("unsafe host tool") from error
        guard(expected is None or actual == expected, "host tool changed")
        self.record(host_tool=name, path=path, sha256=actual)
        return path

    @property
    def python_library(self):
        spec = self.identity["external"]["python-embed"]["library"]
        path = Path(spec["path"])
        guard(digest(host_file(path)) == spec["sha256"], "Python library changed")
        return path

    def remaining(self):
        self.stop.check()
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("case deadline exceeded")
        return left

    def boundary(self):
        guard(same_directory(self.home.parent, self.fd), "case directory changed")
        for path, expected in self.anchors.items():
            info = path.lstat()
            guard(os.path.samestat(info, expected) and not info.st_mode & 0o077,
                  "case directory replaced or exposed")

    def authorize(self):
        self.boundary()
        now = time.monotonic()
        _, budget = self.recheck(self.remaining())
        self.next_check = now + min(1, budget)

    def checkpoint(self, *, force=False):
        now = time.monotonic()
        self.remaining()
        if force or now >= self.next_scan:
            check(usage(self.fd) <= LIMITS["disk"], "case disk limit exceeded")
            self.next_scan = now + .5
        if force or time.monotonic() >= self.next_check:
            self.authorize()

    def defer(self, callback):
        self.callbacks.append(callback)

    def close(self):
        failures = []
        for cleanup in reversed(self.callbacks):
            try:
                cleanup()
            except (Exception, KeyboardInterrupt) as error:
                failures.append(type(error).__name__)
        for child in self.children:
            try:
                release(child)
            except (Exception, KeyboardInterrupt) as error:
                failures.append(type(error).__name__)
        guard(not failures, "resource cleanup failed: " + ", ".join(failures))
        self.boundary()

    def start(self, argv, env, cwd, *, tty=False, cleanup=False, **streams):
        directory = Path(cwd or self.work).resolve(strict=True)
        guard(directory.is_relative_to(self.home.parent) and Path(argv[0]).is_absolute(),
              "unconfined cwd or relative executable")
        values = {"PATH": SYSTEM_PATH, "LANG": "C", "SHELL": "/bin/sh", "PYTHONNOUSERSITE": "1",
                  "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
                  **(env or {}), "HOME": str(self.home), "TMPDIR": str(self.tmp)}
        if cleanup:
            self.boundary()
        else:
            self.checkpoint(force=True)
        child = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", _CHILD,
                                  "tty" if tty else "pipe", str(LIMITS["disk"]), *argv],
                                 cwd=directory, env=values, start_new_session=True, umask=0o077, **streams)
        self.children.append(child)
        try:
            self.record(pid=child.pid, program=Path(argv[0]).name, pty=tty, cleanup=cleanup)
        except Exception:
            for stream in (child.stdout, child.stderr):
                if stream:
                    stream.close()
            raise
        return child

    def spawn(self, argv, *, env=None, cwd=None):
        return self.start(argv, env, cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @contextlib.contextmanager
    def foreground(self, *args, **kwargs):
        child = self.start(*args, **kwargs)
        try:
            yield child
        finally:
            try:
                release(child)
                self.children.remove(child)
            except Exception as error:
                raise Unsafe("unconfirmed child cleanup") from error

    def collect(self, data, chunk, cleanup=False):
        if not cleanup:
            self.output += len(chunk)
            check(self.output <= LIMITS["output"], "case output limit exceeded")
        check(len(data) + len(chunk) <= LIMITS["output"], "output limit exceeded")
        data.extend(chunk)

    def run(self, argv, *, env=None, cwd=None, stdin=b"", codes=(0,)):
        return self._run(argv, env, cwd, stdin, codes, False)

    def cleanup_run(self, argv, *, env=None, cwd=None, stdin=b"", codes=(0,)):
        return self._run(argv, env, cwd, stdin, codes, True)

    def _run(self, argv, env, cwd, stdin, codes, cleanup):
        end = time.monotonic() + 5
        out, err = bytearray(), bytearray()
        with contextlib.ExitStack() as stack, selectors.DefaultSelector() as selector:
            source = subprocess.DEVNULL
            if stdin:
                self.boundary()
                source = stack.enter_context(tempfile.TemporaryFile(dir=self.tmp))
                source.write(stdin)
                source.seek(0)
            with self.foreground(argv, env, cwd, cleanup=cleanup, stdin=source,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                for stream, data in ((child.stdout, out), (child.stderr, err)):
                    stack.enter_context(stream)
                    selector.register(stream, selectors.EVENT_READ, data)
                while selector.get_map() or child.poll() is None:
                    if cleanup:
                        guard(time.monotonic() < end, "cleanup deadline exceeded")
                    else:
                        self.checkpoint()
                    for key, _ in selector.select(.1):
                        chunk = os.read(key.fd, 65536)
                        if chunk:
                            self.collect(key.data, chunk, cleanup)
                        else:
                            selector.unregister(key.fd)
        result = subprocess.CompletedProcess(argv, child.returncode, bytes(out), bytes(err))
        self.record(exit=child.returncode, stdout_bytes=len(out), stderr_bytes=len(err))
        check(child.returncode in codes, "unexpected command exit")
        if not cleanup:
            self.last = result
        return result

    def pty(self, argv, *, env=None, cwd=None, steps=(), codes=(0,)):
        data = bytearray()
        pending = iter(steps)
        step, cursor = next(pending, None), 0
        with contextlib.ExitStack() as stack, selectors.DefaultSelector() as selector:
            try:
                master, slave = pty.openpty()
            except OSError as error:
                raise Unavailable("PTY unavailable") from error
            stack.callback(os.close, master)
            with os.fdopen(slave, "rb", buffering=0) as device:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 100, 0, 0))
                child = stack.enter_context(self.foreground(argv, env, cwd, tty=True,
                                                            stdin=device, stdout=device, stderr=device))
            os.set_blocking(master, False)
            selector.register(master, selectors.EVENT_READ)
            while selector.get_map() or child.poll() is None:
                self.checkpoint()
                while step is not None:
                    marker, reply = step
                    index = data.find(marker, cursor)
                    if index < 0:
                        break
                    cursor = index + len(marker)
                    if callable(reply):
                        reply = reply(child.pid, bytes(data))
                    self.authorize()
                    check(len(reply) <= 1024 and os.write(master, reply) == len(reply), "PTY input incomplete")
                    step = next(pending, None)
                if not selector.select(.1):
                    continue
                try:
                    chunk = os.read(master, 65536)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    chunk = b""
                if not chunk:
                    selector.unregister(master)
                    continue
                self.collect(data, chunk)
        self.record(exit=child.returncode, terminal_bytes=len(data))
        check(step is None and child.returncode in codes, "terminal sequence or exit mismatch")
        return bytes(data)
