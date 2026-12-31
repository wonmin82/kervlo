"""Bounded Linux child supervision for local candidate inspection and smoke."""

import contextlib
import hashlib
import os
import selectors
import signal
import subprocess
import time

from store import require
from test_runtime import Unsafe, child_ids, has_children, subreaper


OUTPUT = 16 << 20
ERROR = 1 << 20
FRAME = 256 << 10


def supervise(value=None):
    try:
        return subreaper(value)
    except Unsafe:
        raise ValueError("Linux child supervision unavailable") from None


def idle():
    # Recovery relies on exited children remaining waitable until we reap them.
    require(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL, "unexpected child reaper")
    require(len(os.listdir("/proc/self/task")) == 1 and not has_children() and not child_ids(),
            "verification requires a single thread and no existing children")


def recover(child):
    """Only signal unreaped, direct children of this exclusive Linux subreaper.

    Once a leader exits, even detached grandchildren become direct children.
    A waitable PID stays reserved until this thread reaps it.
    """
    for sig in (signal.SIGTERM, signal.SIGKILL):
        end = time.monotonic() + 5
        notified = set()
        while has_children():
            if time.monotonic() >= end:
                break
            for pid in child_ids():
                require(pid > 1, "unknown child")
                state = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                if state is not None:
                    require(state.si_pid == pid, "ambiguous child")
                    if pid == child.pid and child.returncode is None:
                        child.wait()
                    else:
                        require(os.waitpid(pid, os.WNOHANG)[0] == pid, "child changed")
                    notified.discard(pid)
                elif pid not in notified:
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(pid, sig)
                    notified.add(pid)
            time.sleep(.01)
        if not has_children():
            idle()
            return True
    return False


class Capture:
    def __init__(self, limit):
        self.limit = limit
        self.data = bytearray()
        self.eof = False

    def facts(self):
        return dict(length=len(self.data), sha256=hashlib.sha256(self.data).hexdigest(), eof=self.eof)


class Process:
    def __init__(self):
        self.out = Capture(OUTPUT)
        self.err = Capture(ERROR)
        self.control = Capture(FRAME)
        self.started = False
        self.group_verified = False
        self.recovered = True
        self.reason = None
        self.returncode = None
        self.elapsed = 0

    def result(self):
        code = self.returncode
        return dict(status="NOT_RUN" if not self.started else "NO_RETURN" if code is None else "RETURNED",
                    code=code if code is not None and code >= 0 else None,
                    signal=-code if code is not None and code < 0 else None,
                    reason=self.reason, elapsed_ms=self.elapsed, recovered=self.recovered, group=self.group_verified,
                    stdout=self.out.facts() if self.started else None,
                    stderr=self.err.facts() if self.started else None)

    def run(self, argv, cwd, env, deadline, checkpoint, *, frame=False):
        start = time.monotonic()
        self.reason = "START"
        child = None
        self.recovered = False
        idle()
        previous = supervise()
        try:
            require(supervise(1) == 1, "cannot monitor descendants")
            with contextlib.ExitStack() as stack:
                selector = stack.enter_context(selectors.DefaultSelector())
                passed = ()
                if frame:
                    read, write = os.pipe()
                    source = stack.enter_context(os.fdopen(read, "rb"))
                    sink = stack.enter_context(os.fdopen(write, "wb"))
                    selector.register(source, selectors.EVENT_READ, self.control)
                    passed = (write,)
                    argv = [*argv, str(write)]
                checkpoint()
                if time.monotonic() >= deadline:
                    self.reason = "TIMEOUT"
                    return
                child = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         pass_fds=passed, start_new_session=True)
                self.started = True
                self.recovered = False
                self.reason = "IO"
                # The child cannot be reaped or its PID recycled by another waiter.
                self.group_verified = os.getpgid(child.pid) == child.pid and os.getsid(child.pid) == child.pid
                require(self.group_verified, "private session unavailable")
                if frame:
                    sink.close()
                selector.register(stack.enter_context(child.stdout), selectors.EVENT_READ, self.out)
                selector.register(stack.enter_context(child.stderr), selectors.EVENT_READ, self.err)
                self.drain(child, selector, checkpoint, deadline)
        except (Exception, KeyboardInterrupt):
            self.reason = self.reason or "IO"
            raise
        finally:
            try:
                if child is None:
                    idle()
                    self.recovered = True
                else:
                    if child.poll() is not None and not has_children():
                        idle()
                        self.recovered = True
                    else:
                        self.reason = self.reason or "RESIDUAL"
                        self.recovered = recover(child)
            except (Exception, KeyboardInterrupt):
                self.reason = self.reason or "IO"
                raise
            finally:
                self.returncode = child.returncode if child is not None else None
                self.elapsed = int((time.monotonic() - start) * 1000)
                recovered = self.recovered
                self.recovered = False
                try:
                    require(supervise(previous) == previous, "cannot restore supervision")
                except (Exception, KeyboardInterrupt):
                    self.reason = self.reason or "IO"
                    raise
                self.recovered = recovered

    def drain(self, child, selector, checkpoint, deadline):
        while True:
            checkpoint()
            left = deadline - time.monotonic()
            if left <= 0:
                self.reason = "TIMEOUT"
                return
            if child.poll() is not None:
                if has_children():
                    self.reason = "RESIDUAL"
                    return
                if not selector.get_map():
                    self.reason = None if time.monotonic() < deadline else "TIMEOUT"
                    return
            for key, _ in selector.select(min(.05, left)):
                stream = key.data
                block = os.read(key.fd, min(65536, stream.limit + 1 - len(stream.data)))
                if not block:
                    stream.eof = True
                    selector.unregister(key.fd)
                else:
                    stream.data.extend(block)
                    if len(stream.data) > stream.limit:
                        self.reason = "LIMIT"
                        return
