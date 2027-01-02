"""Best-effort console presentation for developer builds and verification."""

import codecs
import contextlib
import fcntl
import os
import re
import select
import signal
import socket
import stat
import sys
import time

import console
from events import ERRORS, Protocol


STREAM_ERRORS = (AttributeError, OSError, OverflowError, RuntimeError, TypeError, ValueError)


def timed_write(fd, block):
    """Limit time spent writing to an inherited descriptor that may block."""

    def write():
        return os.write(fd, block)

    def timeout(_signum, frame):
        # Only interrupt the syscall's frame, never timer setup or cleanup.
        if frame is not None and frame.f_code is write.__code__:
            raise TimeoutError("progress output stalled")

    alarm = signal.SIGALRM
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {alarm, signal.SIGINT, signal.SIGTERM})
    try:
        # An inherited mask or ignored disposition need not reserve the timer.
        disposition = signal.getsignal(alarm)
        if (disposition not in (signal.SIG_DFL, signal.SIG_IGN)
                or signal.getitimer(signal.ITIMER_REAL) != (0, 0) or alarm in signal.sigpending()):
            raise OSError("progress timeout unavailable")
        signal.signal(alarm, timeout)
        try:
            # Repeat in case the first alarm arrives just before os.write.
            signal.setitimer(signal.ITIMER_REAL, 0.01, 0.01)
            signal.pthread_sigmask(signal.SIG_UNBLOCK, {alarm})
            return write()
        finally:
            signal.pthread_sigmask(signal.SIG_BLOCK, {alarm})
            try:
                signal.setitimer(signal.ITIMER_REAL, 0)
            except OSError:
                signal.alarm(0)
            # POSIX discards pending alarms when their disposition becomes IGN.
            signal.signal(alarm, signal.SIG_IGN)
            signal.signal(alarm, disposition)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


class Sink:
    """Keep the parent stream's file status flags and buffering untouched."""

    LIMIT = 1 << 20

    def __init__(self):
        self.pending = bytearray()
        self.batching = False
        self.fd = self.owned = self.socket = None
        self.block = 65536
        self.timed = False
        try:
            fd = sys.stderr.fileno()
            # Reopening a read end through /proc can grant write access.
            access = fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE
            if access not in (os.O_WRONLY, os.O_RDWR):
                return
            info = os.fstat(fd)
            if stat.S_ISSOCK(info.st_mode):
                self.socket = socket.fromfd(fd, socket.AF_UNIX, socket.SOCK_STREAM)
                self.fd = self.socket.fileno()
            elif stat.S_ISREG(info.st_mode):
                # Neither poll nor O_NONBLOCK limits regular file write latency.
                self.timed = True
                self.fd = fd
            elif not os.get_blocking(fd):
                self.fd = fd
            elif stat.S_ISFIFO(info.st_mode) or os.isatty(fd):
                # dup and Darwin /dev/fd share the original open file description.
                # A usable inherited terminal or pipe may deny a second open.
                if not stat.S_ISFIFO(info.st_mode) or sys.platform == "linux":
                    with contextlib.suppress(OSError, ValueError):
                        path = f"/proc/self/fd/{fd}" if sys.platform == "linux" else os.ttyname(fd)
                        self.owned = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
                        if os.path.samestat(info, os.fstat(self.owned)) and not os.get_blocking(self.owned):
                            self.fd = self.owned
                if self.fd is None:
                    if self.owned is not None:
                        self.disable()
                    self.timed = True
                    self.block = select.PIPE_BUF
                    self.fd = fd
            if self.fd is not None:
                self.ready = select.poll()
                self.ready.register(self.fd, select.POLLOUT)
        except STREAM_ERRORS:
            self.disable()

    def disable(self):
        self.fd = None
        self.pending.clear()
        with contextlib.suppress(OSError):
            if self.socket is not None:
                self.socket.close()
                self.socket = None
            if self.owned is not None:
                os.close(self.owned)
                self.owned = None

    def drain(self, *, final=False):
        if self.fd is None or not self.pending:
            return
        # Poll without waiting during the child pump. Only the final
        # boundary gets a grace period for backpressure or short writes.
        deadline = time.monotonic() + (0.2 if final else 0.005)
        try:
            while self.pending and time.monotonic() < deadline:
                ready = self.ready.poll(10 if final else 0)
                if not ready:
                    if final:
                        continue
                    return
                if not ready[0][1] & select.POLLOUT:
                    raise OSError("progress output unavailable")
                block = self.pending[:self.block]
                try:
                    if self.timed:
                        written = timed_write(self.fd, block)
                    elif self.socket is None:
                        written = os.write(self.fd, block)
                    else:
                        written = self.socket.send(block, socket.MSG_DONTWAIT)
                except BlockingIOError:
                    if final:
                        continue
                    return
                if written <= 0:
                    raise OSError("progress output closed")
                del self.pending[:written]
        except STREAM_ERRORS:
            self.disable()

    @contextlib.contextmanager
    def batch(self):
        # A read can contain thousands of events. Give the entire callback
        # one drain budget, including when the pending buffer fills.
        self.batching = True
        try:
            yield
        finally:
            self.batching = False
            self.drain()

    def write(self, text):
        if self.fd is None or not text:
            return
        data = text.encode("utf-8", "replace")
        if len(self.pending) + len(data) > self.LIMIT:
            self.disable()
            return
        self.pending.extend(data)
        if not self.batching:
            self.drain()

    def close(self):
        try:
            self.drain(final=True)
        finally:
            self.disable()


class RawMirror:
    """Escape controls and carry unfinished UTF-8 and CRLF boundaries across reads."""

    def __init__(self, sink):
        self.sink = sink
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.cr = self.unfinished = False

    def tick(self):
        self.sink.drain()

    def feed(self, data, *, final=False):
        text = self.decoder.decode(data, final)
        if self.cr:
            text = "\r" + text
        self.cr = not final and text.endswith("\r")
        if self.cr:
            text = text[:-1]
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        # Visible escapes cannot act as CSI, OSC, backspace or bidi controls.
        # Prefix every logical raw line, including lines crossing read boundaries.
        # Whitespace and arbitrary control sequences cannot cancel a visible prefix.
        output = ""
        for line in text.splitlines(keepends=True):
            if not self.unfinished:
                output += "| "
            output += "".join(c if c == "\n" or c.isprintable() else ascii(c)[1:-1] for c in line)
            self.unfinished = not line.endswith("\n")
        if final and self.unfinished:
            output += "\n"
            self.unfinished = False
        self.sink.write(output)


class Progress:
    """Resolve the mode once. Only the foreground compact display may overwrite."""

    def __init__(self, started, selection, plan):
        self.started = started
        self.plan = plan
        self.stdout_tty = console.OUT
        self.terminal = console.INTERACTIVE
        self.mode = console.progress_mode(selection)
        self.next_update = 0
        self.sink = Sink()
        self.next_counter = 0
        self.overwrite = False
        self.raw = None

    def child(self, package, ordinal, home):
        if self.mode == "raw":
            self.raw = RawMirror(self.sink)
            return self.raw
        try:
            return ProgressMirror(self, package, ordinal, home)
        except ERRORS:
            return QuietMirror(self)

    def end_child(self):
        # Also finish a partial line on the interruption/cleanup path.
        if self.raw is not None:
            self.raw.feed(b"", final=True)
            self.raw = None
        self.clear()

    def line(self, text, ordinal=None, *, label="Stage"):
        self.clear()
        prefix = f"[{ordinal[0]}/{ordinal[1]}] " if ordinal else ""
        self.sink.write(console.rows([(label, prefix + text)], sys.stderr) + "\n")

    def parent(self, text, number=None, total=None):
        self.line(text, (number, total) if number else None)

    def clear(self):
        if self.overwrite:
            w = console.width(sys.stderr)
            if w and w >= self.overwrite:
                self.sink.write("\r" + " " * (self.overwrite - 1) + "\r")
            else:
                self.sink.write("\n")
            self.overwrite = False

    def warning(self, message):
        self.clear()
        self.sink.write(message)

    def finish(self):
        self.clear()
        self.sink.drain(final=True)
        if self.sink.pending:
            self.sink.disable()


def nested_build(line):
    # Look for ExternalProject notices or executable tokens, including
    # quoted paths, shell wrappers and env assignments. A source filename
    # such as ninja.cc.o is not a command. Never execute or echo this text.
    # Only a diagnostic prefix marks prose. "warning" may also be a
    # directory or the value of an environment variable in a command.
    if re.match(r"(?i)^ *(?:(?:build|cmake|meson|ninja) +|[^ ]+: +)?warning(?: *:| +at )", line):
        return False
    for part in re.split(r"[;&|]+", line):
        part = re.sub(r"""\\?['"]""", "", part)
        if re.search(
                r"(?i)^ *(?:-- +)?Performing +(?:configure|build|install) +step\b"
                r"|(?:^|[ /\x60(])(?:ninja(?:-build)?|cmake3? +--(?:build|install)"
                r"|meson +compile)(?=$|[ \x60)<>])", part):
            return True
    return False


class QuietMirror:
    """Optional detail could not be initialized. Keep draining the mandatory stream."""

    def __init__(self, display):
        self.display = display

    def feed(self, data, *, final=False):
        pass

    def tick(self):
        self.display.sink.drain()


class ProgressMirror:
    """The combined byte stream is log-only. Only validated v1 records update detail."""

    def __init__(self, display, package, ordinal, home):
        self.display, self.package, self.ordinal = display, package, ordinal
        self.protocol = Protocol(package, display.plan)
        self.count = self.shown = None

    def reset(self):
        self.display.clear()
        self.count = self.shown = None

    def feed(self, data, *, final=False):
        if final:
            self.reset()

    def fallback(self):
        elapsed = console.elapsed(time.monotonic() - self.display.started)
        self.display.line(f"{self.package}   Elapsed {elapsed}", self.ordinal, label="Build")

    def event(self, obj):
        name, kind = obj["package"], obj["kind"]
        if kind == "counter":
            self.count = obj["done"], obj["total"]
            self.tick()
            return
        self.reset()
        if kind == "end":
            return
        if kind == "plan":
            text = "{required} required   {new} new   {reused} reused".format(**obj)
            label = "Plan"
        elif kind == "stage":
            label = "Stage"
            text = name
            if name == "llvm":
                text += f"   {self.protocol.position}/3   " + (
                    "Bootstrap compiler", "Self-hosted compiler", "Final compiler")[self.protocol.position - 1]
            if self.display.mode == "full":
                text += f"   Jobs {obj['jobs']}"
                if name == "llvm":
                    text += f"   Link {obj['link_jobs']}"
        elif kind == "warning":
            label, text = "Warn", f"{name}   {obj['type']} warnings   {obj['count']}"
        elif kind == "invocation":
            label, text = obj["phase"].capitalize(), name
        else:
            label, text = ("Reuse" if kind == "reuse" else "Build"), name
        self.display.line(text, self.ordinal if kind == "start" else None, label=label)

    def tick(self):
        d = self.display
        if not d.sink.batching:
            d.sink.drain()
        if not self.count:
            return
        now = time.monotonic()
        done, total = self.count
        percent = 100 if done == total else min(99.9, 100 * done / total)
        package = self.protocol.target
        stage = f" Stage {self.protocol.position}/3" if package == "llvm" else ""
        ordinal = f"[{self.ordinal[0]}/{self.ordinal[1]}] "
        clock = console.elapsed(now - d.started)
        target = package + stage
        counter = f"Ninja {done}/{total}  {percent:.1f}%"
        base = ordinal + target + "  " + counter
        w = console.width(sys.stderr)
        budget = (w or 80) - 1 - (14 if (w or 80) >= 60 else 10)
        choices = (base + "  Elapsed " + clock, base + "  " + clock, base,
                   target + "  " + counter, target + " " + counter.replace("  ", " "),
                   target + f"  Ninja {percent:.1f}%")
        fit = next((text for text in choices if len(text) <= budget), None)
        if d.mode == "full":
            d.line(fit or choices[-1], label="Build")
            self.count = None
            return
        if d.terminal and w and w >= 40 and fit:
            if now < d.next_update:
                return
            d.clear()
            prefix = ("    " if w >= 60 else "  ") + console.paint("Build", "36")
            d.sink.write("\r" + prefix + ("     " if w >= 60 else "   ") + fit)
            d.overwrite = w
            d.next_update = now + .25
        else:
            d.clear()
            if self.count != self.shown and now >= d.next_counter:
                d.line(fit or choices[-1], label="Build")
                self.shown = self.count
                d.next_counter = now + 30
