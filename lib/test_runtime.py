"""Private case resources and bounded execution for reviewed probe controllers."""

import contextlib
import ctypes
import errno
import fcntl
import json
import os
import pty
import re
import selectors
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

from engine import freeze
from host_tools import SYSTEM_PATH, checked_tool_digest, equipment_gpg_digest, host_file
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


def cleanup_failure(label, error):
    # Only reviewed diagnostics are public. System and subprocess errors can
    # contain private filenames, command arguments or program output.
    if type(error) in (Unsafe, Mismatch):
        detail = str(error)
    elif isinstance(error, OSError):
        detail = errno.errorcode.get(error.errno, "OSError")
    else:
        detail = type(error).__name__
    return f"{label}: {detail}"


def command_failure(code, stderr):
    """Return a fixed category only. Never publish a line from an external program."""
    if code < 0:
        return "signal"
    if code == 0:
        return "unexpected-success"
    for marker, category in (
            (b"Could not open temporary WARC", "warc-temporary-file"),
            (b"Could not open WARC file", "warc-output"),
            (b"No space left on device", "storage-full"),
            (b"Permission denied", "permission-denied"),
            (b"Operation not permitted", "operation-not-permitted"),
            (b"unrecognized option", "unsupported-option")):
        if marker in stderr:
            return category
    return "nonzero-exit"


def stage_label(label):
    guard(isinstance(label, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,47}", label), "invalid diagnostic stage")
    return label


def evidence_bytes(path, limit):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        guard(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
              and info.st_size <= limit, "unsafe verification evidence")
        data = stream.read(limit + 1)
        guard(len(data) == info.st_size and os.path.samestat(info, path.lstat())
              and os.fstat(stream.fileno()).st_ctime_ns == info.st_ctime_ns, "changed verification evidence")
        return data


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
        anchors, inputs = {}, {}
        with contextlib.ExitStack() as handles:
            try:
                for name in ("home", "tmp", "work"):
                    os.mkdir(name, 0o700, dir_fd=fd)
                    child = path / name
                    handle = handles.enter_context(opened_directory(child, parent_fd=fd,
                                                                    expected=directory(child, private=True)))
                    anchors[child] = os.fstat(handle)
                yield fd, anchors, inputs
            finally:
                check_workspace(path, fd, anchors, inputs)
                usage(fd, cleaning=True)
                check_workspace(path, fd, anchors, inputs)
                guard(os.path.samestat(os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False), os.fstat(fd)),
                      "workspace changed before removal")
                shutil.rmtree(path.name, dir_fd=parent_fd)
                guard(path.name not in os.listdir(parent_fd), "workspace removal incomplete")


def private_root(fd):
    info = os.fstat(fd)
    return info.st_uid == UID and not info.st_mode & 0o7077


def check_workspace(path, fd, anchors, inputs):
    guard(same_directory(path, fd) and private_root(fd), "workspace replaced or exposed")
    direct = {entry.name for entry in (*anchors, *inputs) if entry.parent == path}
    guard(set(os.listdir(fd)) == direct, "unexpected workspace entry")
    for child, stamp in anchors.items():
        guard(child.parent == path or child.parent in anchors, "untracked parent directory")
        info = child.lstat()
        guard(os.path.samestat(info, stamp) and not info.st_mode & 0o077, "workspace child replaced or exposed")
    for child, stamp in inputs.items():
        guard(child.parent == path or child.parent in anchors, "untracked parent directory")
        info = child.lstat()
        guard(stamp is not None and os.path.samestat(info, stamp) and info.st_ctime_ns == stamp.st_ctime_ns,
              "private test input changed before cleanup")


# Avoid preexec_fn in a process that may have a local HTTP fixture thread.
# The new session leader acquires only its own slave terminal before exec.
_CHILD = """
import fcntl, os, resource, selectors, signal, sys, termios
if sys.argv[1] == 'tty':
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
limit = int(sys.argv[2])
soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
hard = limit if hard == resource.RLIM_INFINITY else min(hard, limit)
soft = hard if soft == resource.RLIM_INFINITY else min(soft, hard)
resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
signal.signal(signal.SIGPIPE, signal.SIG_DFL)
signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
ready = int(sys.argv[3])
os.set_inheritable(ready, False)
cwd = os.stat(".")
if (cwd.st_dev, cwd.st_ino) != (int(sys.argv[4]), int(sys.argv[5])):
    sys.exit(125)
with selectors.DefaultSelector() as selector:
    selector.register(ready, selectors.EVENT_READ)
    os.write(ready, b"R")
    if not selector.select(10) or os.read(ready, 1) != b"G":
        sys.exit(125)
try:
    os.execv(sys.argv[6], sys.argv[6:])
except BaseException:
    os.write(ready, b"E")
    raise
"""


def waiting(child):
    """Leave an exited leader unreaped until the group has been signalled."""
    if child.returncode is not None:
        return False
    if not hasattr(os, "waitid") or not hasattr(os, "WNOWAIT"):
        return child.poll() is None
    return os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None


def release(child):
    # A controller may already have reaped a server. In that case never
    # signal by numeric ID, even when a group by that name still exists.
    waiting(child)
    pinned = child.returncode is None
    if pinned:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait(timeout=5)
    until = time.monotonic() + 3
    while True:
        if pinned and sys.platform == "linux":
            # A killed descendant can remain in this group as our zombie.
            with contextlib.suppress(ChildProcessError):
                while os.waitid(os.P_PGID, child.pid, os.WEXITED | os.WNOHANG):
                    guard(time.monotonic() < until, "group reaping timed out")
        try:
            os.killpg(child.pid, 0)
        except ProcessLookupError:
            return
        guard(time.monotonic() < until, "test process group still present")
        time.sleep(.05)


def has_children():
    # Only ECHILD proves absence. A /proc children listing can miss entries
    # during concurrent exits, and WNOHANG alone does not distinguish absence.
    try:
        os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        return True
    except ChildProcessError:
        return False


def child_ids():
    path = Path("/proc/self/task") / str(os.getpid()) / "children"
    return [int(value) for value in path.read_bytes().split()]


def subreaper(enable=None):
    # Linux prctl's second argument is a pointer for GET, an unsigned
    # long for SET. Preserve the mode inherited by this runner.
    get_child_subreaper, set_child_subreaper = 37, 36
    prctl = ctypes.CDLL(None).prctl
    value = ctypes.c_int()
    zero = ctypes.c_ulong(0)
    if enable is not None:
        guard(prctl(set_child_subreaper, ctypes.c_ulong(enable), zero, zero, zero) == 0,
              "cannot set child subreaper")
    guard(prctl(get_child_subreaper, ctypes.byref(value), zero, zero, zero) == 0,
          "cannot inspect child subreaper")
    return value.value


def reap_adopted():
    """Only after callbacks and normal child handles are finished."""
    end = time.monotonic() + 5
    removed = []
    while has_children():
        guard(time.monotonic() < end, "unconfirmed descendant shutdown")
        for pid in child_ids():
            # The sole waiter never reaps between the relationship check and
            # kill. Even a concurrent exit keeps the child's PID allocated.
            guard(pid > 1 and time.monotonic() < end, "cannot confirm adopted process")
            state = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            if state is None:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            elif state.si_pid == pid:
                guard(os.waitpid(pid, os.WNOHANG)[0] == pid, "cannot reap adopted process")
                removed.append(pid)
        time.sleep(.02)
    return removed


def account_processes():
    """Darwin has no Linux subreaper. Detect leaks without assuming ownership."""
    ps = Path("/bin/ps")
    host_file(ps, executable=True)
    with subprocess.Popen([ps, "-ax", "-o", "uid=,pid=,lstart="], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env={"PATH": SYSTEM_PATH, "LC_ALL": "C"}) as child:
        try:
            data, _ = child.communicate(timeout=3)
        except (Exception, KeyboardInterrupt):
            child.kill()
            raise
        guard(child.returncode == 0, "cannot inspect dedicated account processes")
        rows = set()
        for line in data.splitlines():
            uid, pid, started = line.split(None, 2)
            if int(uid) == UID and int(pid) != child.pid:
                rows.add((int(pid), started))
        guard(any(pid == os.getpid() for pid, _ in rows), "incomplete process snapshot")
        return rows


class Descendants:
    """One boundary per case, established before the first possible spawn."""

    def __init__(self, system):
        self.system = system
        self.observed = set()
        guard(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL, "unexpected child reaper")
        if system == "Linux":
            guard(threading.active_count() == 1 and threading.get_native_id() == os.getpid()
                  and not has_children() and not child_ids(), "test runner must be the sole waiter")
            self.previous = subreaper()
            try:
                guard(subreaper(1) == 1, "cannot supervise descendants")
            except (Exception, KeyboardInterrupt):
                subreaper(self.previous)
                raise
        else:
            self.baseline = account_processes()

    def finish(self):
        removed = []
        if self.system == "Linux":
            try:
                removed = reap_adopted()
            finally:
                guard(subreaper(self.previous) == self.previous, "cannot restore subreaper mode")
        end = time.monotonic() + 3
        while True:
            for pid in tuple(self.observed):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    self.observed.remove(pid)
            if not self.observed and (self.system == "Linux" or account_processes() <= self.baseline):
                return removed
            guard(time.monotonic() < end, "detached process shutdown unconfirmed")
            time.sleep(.1)


def abort_terminal(child, master, data, abort):
    """Give the controller a bounded chance to detach before forced release."""
    if not waiting(child):
        return
    reply = abort(child.pid, bytes(data))
    guard(len(reply) <= 1024 and os.write(master, reply) == len(reply), "incomplete terminal abort")
    end = time.monotonic() + 3
    while waiting(child) and time.monotonic() < end:
        try:
            os.read(master, 65536)
        except OSError as error:
            if error.errno not in (errno.EAGAIN, errno.EIO):
                raise
        time.sleep(.02)


class TerminalProgress:
    """Track public stage labels, never screen contents, prompts or replies."""

    def __init__(self, runtime, steps, stages, timeout):
        self.runtime = runtime
        if stages is None:
            stages = tuple(f"prompt-{n + 1}" for n in range(len(steps))) + ("exit",)
        guard(len(stages) == len(steps) + 1, "missing terminal stage")
        self.stages = tuple(stage_label(label) for label in stages)
        self.index = 0
        self.timeout = timeout
        self.started = time.monotonic()

    def check_time(self):
        if self.timeout is not None:
            check(time.monotonic() - self.started < self.timeout,
                  f"terminal stage timed out: {self.stages[self.index]}")

    def record_step(self, completed):
        now = time.monotonic()
        if self.index == len(self.stages):
            return
        last = self.index if completed else self.index - 1
        self.runtime.record(pty_stage=self.stages[self.index], completed=completed,
                            last_completed=self.stages[last] if last >= 0 else None,
                            stage_seconds=round(now - self.started, 3))
        if completed:
            self.index += 1
            self.started = now


class Runtime:
    def __init__(self, context, installation, fixture, equipment, fd, anchors, inputs, deadline, authorize, stop):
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
        self.launch_failures = []
        self.cleaning = False
        self.observations = []
        self.log_size = self.output = 0
        self.last = None
        self.attempted = False
        self.next_scan = self.next_check = 0
        self.anchors, self.inputs = anchors, inputs
        self.pinned = {}
        self.descendants = Descendants(self.system)

    def pin_file(self, path, content, *, executable=False):
        """Register derived transport inputs without overwriting any existing entry."""
        self.authorize()
        guard(path.parent.resolve(strict=True) == path.parent and path.is_relative_to(self.home.parent),
              "untrusted transport input directory")
        # Carry all case-local pins through workspace teardown, even when
        # execution or the final boundary check fails. External tools stay separate.
        parent = path.parent
        while parent not in self.anchors:
            guard(parent != self.home.parent and parent.is_relative_to(self.home.parent),
                  "unanchored transport directory")
            self.anchors[parent] = directory(parent, private=True)
            parent = parent.parent
        self.inputs[path] = None
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(path, flags, 0o600), "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fchmod(stream.fileno(), 0o700 if executable else 0o600)
            self.inputs[path] = os.fstat(stream.fileno())
        self.boundary()

    def observe(self, pid):
        guard(type(pid) is int and pid > 1, "invalid observed process")
        self.descendants.observed.add(pid)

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
        equipment_gpg = False
        if kind in external:
            item = external[kind]["file"]
            path, expected = Path(item["path"]), item["sha256"]
        elif name in host.get("tools", {}):
            path, expected = Path(host["tools"][name]), host["tool_digests"][name]
        elif name == "gpg" and "gpg" in self.equipment:
            location = self.equipment["gpg"]
            if not isinstance(location, str) or not Path(location).is_absolute():
                raise Unavailable("absolute GnuPG executable required")
            path = Path(location)
            equipment_gpg = True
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
            actual = equipment_gpg_digest(path) if equipment_gpg else checked_tool_digest(path, {})
        except FileNotFoundError as error:
            raise Unavailable(f"missing host tool {name}") from error
        except ValueError as error:
            raise Unsafe("unsafe host tool") from error
        guard(expected is None or actual == expected, "host tool changed")
        if name in ("gpg", "ssh"):
            path = host_file(path, executable=True)
            self.pinned[path] = path.lstat()
            guard(checked_tool_digest(path, {}) == actual, "transport executable changed")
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
        guard(same_directory(self.home.parent, self.fd) and private_root(self.fd), "case directory changed")
        for path, pinned in (*self.inputs.items(), *self.pinned.items()):
            try:
                info = path.lstat()
            except OSError as error:
                raise Unsafe("missing private test input") from error
            guard(pinned is not None and os.path.samestat(info, pinned) and info.st_ctime_ns == pinned.st_ctime_ns,
                  "changed private test input")
        for path, expected in self.anchors.items():
            info = path.lstat()
            guard(os.path.samestat(info, expected) and not info.st_mode & 0o077,
                  "case directory replaced or exposed")

    def authorize(self):
        self.boundary()
        now = time.monotonic()
        (_, budget), check_expiry = self.recheck(self.remaining())
        # Snapshot, grant and evidence checks may block. Do not carry an old
        # cancellation or deadline decision across that work.
        self.boundary()
        self.remaining()
        check_expiry()
        self.check_expiry = check_expiry
        self.next_check = now + min(1, budget)

    def attempt(self):
        """Mark actual resource use after the last authorization check."""
        self.remaining()
        self.check_expiry()
        self.attempted = True

    def checkpoint(self, *, force=False):
        now = time.monotonic()
        self.remaining()
        if force or now >= self.next_scan:
            check(usage(self.fd) <= LIMITS["disk"], "case disk limit exceeded")
            self.next_scan = now + .5
        if force or time.monotonic() >= self.next_check:
            self.authorize()

    def defer(self, callback, *, label):
        self.callbacks.append((label, callback))

    def close(self):
        self.cleaning = True
        failures = self.launch_failures
        for label, cleanup in reversed(self.callbacks):
            try:
                cleanup()
            except (Exception, KeyboardInterrupt) as error:
                failures.append(cleanup_failure(label, error))
        for child in self.children:
            try:
                release(child)
            except (Exception, KeyboardInterrupt) as error:
                failures.append(cleanup_failure("child process", error))
        try:
            removed = self.descendants.finish()
            self.record(adopted=removed, descendant_check=self.system, descendants_released=True)
        except (Exception, KeyboardInterrupt) as error:
            failures.append(cleanup_failure("descendants", error))
        guard(not failures, "resource cleanup failed: " + ", ".join(failures))
        self.boundary()

    def start(self, argv, env, cwd, *, tty=False, cleanup=False, before_spawn=None, work_tmp=False,
              setup=False, **streams):
        guard(cleanup == self.cleaning, "command outside its execution or cleanup phase")
        requested = Path(cwd or self.work)
        directory = requested.resolve(strict=True)
        stamp = directory.lstat()
        guard(stat.S_ISDIR(stamp.st_mode) and stamp.st_uid == UID, "unsafe command directory")
        guard(directory.is_relative_to(self.home.parent) and Path(argv[0]).is_absolute(),
              "unconfined cwd or relative executable")
        # Descendants (including a launcher invoking Git) must never discover
        # an enclosing checkout and inherit its transport or hook settings.
        ceiling = self.home.parent.resolve(strict=True)
        guard(ceiling == self.home.parent and os.pathsep not in str(ceiling) and directory != ceiling,
              "ambiguous repository discovery boundary")
        values = {"PATH": SYSTEM_PATH, "LANG": "C", "SHELL": "/bin/sh", "PYTHONNOUSERSITE": "1",
                  "PYTHONDONTWRITEBYTECODE": "1", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
                  **(env or {}), "GIT_CEILING_DIRECTORIES": str(ceiling),
                  "HOME": str(self.home), "TMPDIR": str(self.tmp)}
        if work_tmp:
            # A short relative name is valid only in this case's pinned private work directory.
            guard(directory == self.work and directory in self.anchors, "unverified temporary working directory")
            values["TMPDIR"] = "."
        if cleanup:
            self.boundary()
        else:
            self.checkpoint(force=True)
        child = None
        try:
            # Only the launcher inherits the peer. Its close-on-exec EOF is
            # distinct from the ready byte and from explicit exec failure.
            parent, peer = socket.socketpair()
            with parent, peer, selectors.DefaultSelector() as selector:
                parent.setblocking(False)
                selector.register(parent, selectors.EVENT_READ)
                child = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", _CHILD,
                                          "tty" if tty else "pipe", str(LIMITS["disk"]), str(peer.fileno()),
                                          str(stamp.st_dev), str(stamp.st_ino), *argv],
                                         cwd=directory, env=values, start_new_session=True, umask=0o077,
                                         pass_fds=(peer.fileno(),), **streams)
                self.children.append(child)
                peer.close()
                end = time.monotonic() + 5
                for expected in (b"R", b""):
                    while not selector.select(.05):
                        guard(time.monotonic() < end, "launcher setup timeout")
                        if not cleanup:
                            self.checkpoint()
                            self.check_expiry()
                    response = parent.recv(2)
                    if expected == b"" and response == b"E":
                        raise Mismatch("test program exec failed")
                    guard(response == expected, "launcher setup or protocol failed")
                    if expected == b"R":
                        if before_spawn:
                            before_spawn()
                        if cleanup:
                            self.boundary()
                        else:
                            self.checkpoint(force=True)
                        guard(requested.resolve(strict=True) == directory and os.path.samestat(stamp, directory.lstat()),
                              "command directory replaced")
                        guard(time.monotonic() < end, "launcher permission timeout")
                        if not cleanup:
                            self.remaining()
                            self.check_expiry()
                            self.stop.check()
                        # The runner's signal handler latches interruption outside
                        # console writes. Preserve a successful handoff before polling.
                        try:
                            sent = parent.send(b"G")
                        except OSError as error:
                            raise Unsafe("launcher permission send failed") from error
                        guard(sent == 1, "launcher permission not delivered")
                        if not cleanup and not setup:
                            self.attempted = True
                        if not cleanup:
                            self.stop.check()
            self.record(pid=child.pid, program=Path(argv[0]).name, pty=tty, cleanup=cleanup)
            return child
        except BaseException:
            if child is not None:
                self.abandon(child)
            raise

    def abandon(self, child):
        """Reap a failed launch before callbacks and retain the original error."""
        try:
            release(child)
            self.children.remove(child)
        except (Exception, KeyboardInterrupt) as error:
            self.launch_failures.append(cleanup_failure("launcher", error))
        for stream in (child.stdout, child.stderr):
            if stream:
                try:
                    stream.close()
                except (Exception, KeyboardInterrupt) as error:
                    self.launch_failures.append(cleanup_failure("launcher stream", error))

    def spawn(self, argv, *, env=None, cwd=None):
        return self.start(argv, env, cwd, setup=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @contextlib.contextmanager
    def foreground(self, *args, **kwargs):
        child = self.start(*args, **kwargs)
        try:
            yield child
        except BaseException:
            self.abandon(child)
            raise
        else:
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

    def run(self, argv, *, env=None, cwd=None, stdin=b"", codes=(0,), before_spawn=None,
            stage="command", work_tmp=False, setup=False):
        return self._run(argv, env, cwd, stdin, codes, False, before_spawn, stage=stage, work_tmp=work_tmp, setup=setup)

    def cleanup_run(self, argv, *, env=None, cwd=None, stdin=b"", codes=(0,)):
        return self._run(argv, env, cwd, stdin, codes, True, stage="cleanup")

    def _run(self, argv, env, cwd, stdin, codes, cleanup, before_spawn=None, *, stage, work_tmp=False, setup=False):
        stage_label(stage)
        if stage != "command":
            self.record(command_stage=stage)
        end = time.monotonic() + 5
        out, err = bytearray(), bytearray()
        with contextlib.ExitStack() as stack, selectors.DefaultSelector() as selector:
            source = subprocess.DEVNULL
            if stdin:
                self.boundary()
                source = stack.enter_context(tempfile.TemporaryFile(dir=self.tmp))
                source.write(stdin)
                source.seek(0)
            with self.foreground(argv, env, cwd, cleanup=cleanup, before_spawn=before_spawn, work_tmp=work_tmp,
                                 setup=setup,
                                 stdin=source, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
                for stream, data in ((child.stdout, out), (child.stderr, err)):
                    stack.enter_context(stream)
                    selector.register(stream, selectors.EVENT_READ, data)
                while selector.get_map() or waiting(child):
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
        failure = None if child.returncode in codes else command_failure(child.returncode, err)
        self.record(command_stage=stage, exit=child.returncode, stdout_bytes=len(out), stderr_bytes=len(err),
                    failure_kind=failure)
        check(failure is None, f"{stage}: unexpected command exit {child.returncode} ({failure})")
        if not cleanup:
            self.last = result
        return result

    def pty(self, argv, *, env=None, cwd=None, steps=(), codes=(0,), abort=None, stages=None, step_timeout=None,
            attempt_step=None):
        progress = TerminalProgress(self, steps, stages, step_timeout)
        try:
            output = self._pty(argv, env, cwd, steps, codes, abort, progress, attempt_step)
            progress.check_time()
            progress.record_step(True)
            return output
        except (Exception, KeyboardInterrupt):
            # A full log must not obscure the original execution or cleanup error.
            with contextlib.suppress(Mismatch):
                progress.record_step(False)
            raise

    def _pty(self, argv, env, cwd, steps, codes, abort, progress, attempt_step):
        data = bytearray()
        pending = iter(steps)
        step = next(pending, None)
        stage_start = search_from = checked_end = 0
        with contextlib.ExitStack() as stack, selectors.DefaultSelector() as selector:
            try:
                master, slave = pty.openpty()
            except OSError as error:
                raise Unavailable("PTY unavailable") from error
            stack.callback(os.close, master)
            with os.fdopen(slave, "rb", buffering=0) as device:
                info = os.fstat(slave)
                self.record(terminal=os.ttyname(slave), device=info.st_dev, inode=info.st_ino)
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 100, 0, 0))
                child = stack.enter_context(self.foreground(argv, env, cwd, tty=True, setup=True,
                                                            stdin=device, stdout=device, stderr=device))
            os.set_blocking(master, False)
            if abort is not None:
                def on_abort(kind, error, traceback):
                    if error is not None:
                        try:
                            abort_terminal(child, master, data, abort)
                        except (Exception, KeyboardInterrupt) as failure:
                            if isinstance(error, Unsafe):
                                # Keep the integrity error primary and report cleanup separately.
                                self.launch_failures.append("terminal abort failed")
                            else:
                                raise Unsafe("terminal abort failed") from failure
                stack.push(on_abort)
            selector.register(master, selectors.EVENT_READ)
            while selector.get_map() or waiting(child):
                self.checkpoint()
                progress.check_time()
                if step is not None and len(data) > checked_end:
                    marker, reply = step
                    checked_end = len(data)
                    match = data.find(marker, search_from)
                    if match >= 0:
                        if callable(reply):
                            reply = reply(child.pid, bytes(memoryview(data)[stage_start:match]))
                        stage_start = search_from = checked_end
                        self.authorize()
                        progress.check_time()
                        check(len(reply) <= 1024, "oversized PTY input")
                        self.remaining()
                        self.check_expiry()
                        written = os.write(master, reply)
                        if written and step[1] is attempt_step:
                            self.attempted = True
                        check(written == len(reply), "PTY input incomplete")
                        progress.record_step(True)
                        step = next(pending, None)
                    else:
                        search_from = max(stage_start, checked_end - len(marker) + 1)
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
        failure = None if child.returncode in codes else command_failure(child.returncode, b"")
        if step is not None and failure is None:
            failure = "incomplete-terminal-sequence"
        self.record(exit=child.returncode, terminal_bytes=len(data), failure_kind=failure)
        check(step is None and failure is None, "terminal sequence or exit mismatch")
        return bytes(data)
