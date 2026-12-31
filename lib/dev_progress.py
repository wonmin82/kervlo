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

from engine import LLVM_STAGES


STREAM_ERRORS = (AttributeError, OSError, OverflowError, RuntimeError, TypeError, ValueError)


def is_terminal(stream):
    try:
        return stream.isatty() is True
    except STREAM_ERRORS:
        return False


def columns(stream):
    try:
        return max(1, os.get_terminal_size(stream.fileno()).columns - 1)
    except STREAM_ERRORS:
        return 79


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
    """Escape controls, retaining only an incomplete UTF-8 character and ID lookahead."""

    def __init__(self, sink):
        self.sink = sink
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.tail = ""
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
        text = self.tail + "".join(c if c == "\n" or c.isprintable() else ascii(c)[1:-1] for c in text)
        text = text.replace("RUN_ID=", "RUN ID ")
        text = re.sub(r"Run (?=[0-9]{8}T[0-9]{6}Z-[a-f0-9]{12})", "ID: ", text)
        # No ID prefix crosses LF. Flush complete lines immediately.
        end = len(text) if final else max(text.rfind("\n") + 1, len(text) - 32)
        self.tail = text[end:]
        output = text[:end]
        if end:
            self.unfinished = text[end - 1] != "\n"
        if final and self.unfinished:
            output += "\n"
            self.unfinished = False
        self.sink.write(output)


class Progress:
    """Resolve the mode once. Only the foreground compact display may overwrite."""

    def __init__(self, started, selection, plan):
        self.started = started
        self.plan = plan
        self.stdout_tty = is_terminal(sys.stdout)
        self.terminal = self.stdout_tty and is_terminal(sys.stderr)
        self.mode = selection or ("raw" if self.terminal else "compact")
        self.sink = Sink()
        self.next_counter = 0
        self.overwrite = False
        self.raw = None

    def child(self, package, ordinal, home):
        if self.mode == "raw":
            self.raw = RawMirror(self.sink)
            return self.raw
        return ProgressMirror(self, package, ordinal, home)

    def end_child(self):
        # Also finish a partial line on the interruption/cleanup path.
        if self.raw is not None:
            self.raw.feed(b"", final=True)
            self.raw = None
        self.clear()

    def line(self, text, ordinal=None, *, short=None):
        seconds = int(time.monotonic() - self.started)
        clock = f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
        prefix = f"[{ordinal[0]}/{ordinal[1]}] " if ordinal else ""
        line = f"{prefix}{text} | {clock}"
        if self.terminal and self.mode == "compact":
            width = columns(sys.stderr)
            if len(line) > width and short:
                line = short + " " + clock if len(short) + len(clock) < width else short
            self.sink.write("\r" + line[:width].ljust(width))
            self.overwrite = True
        else:
            self.sink.write(line + "\n")

    def parent(self, text, number=None, total=None):
        if self.mode != "full" and number is None and not text.startswith("Policy "):
            return
        if text.startswith("Installing ") and self.mode == "raw":
            return
        self.line(text, (number, total) if number else None, short=text.removeprefix("Installing "))

    def clear(self):
        if self.overwrite:
            self.sink.write("\r" + " " * columns(sys.stderr) + "\r")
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


class ProgressMirror:
    """Recognize complete ASCII records in one installation's dependency closure."""

    def __init__(self, display, package, ordinal, home):
        self.work = re.escape(home + "/.cache/kervlo/work/") + r"(work-[a-z0-9_]{8})/"
        self.display, self.package, self.ordinal = display, package, ordinal
        self.full = display.mode == "full"
        self.partial = b""
        self.targets = {}
        pending = [package]
        while pending:
            name = pending.pop()
            if name not in self.targets:
                item = self.targets[name] = display.plan[name]
                pending.extend(item["build"] + item["runtime"])
        self.index = 0
        self.total = None
        self.target = None
        self.reset()

    def reset(self):
        if self.target:
            self.display.clear()
        self.target = self.identity = self.stage = self.generator = None
        self.scratch = None
        self.label = ""
        self.invocation = False
        self.count = self.shown = None
        self.refresh = 0

    def status(self, detail="", *, transition=False):
        now = time.monotonic()
        if not self.full and not transition:
            if self.display.terminal:
                if now < self.refresh:
                    return
            elif self.count is None or self.shown == self.count or now < self.display.next_counter:
                return
        target = self.target or self.package
        short = target
        text = "Installing " + target
        if self.label:
            text += " | " + self.label
            short += " " + self.label
        if self.count:
            done, total = self.count
            tenths = min(1000 if done == total else 999, (done * 1000 + total // 2) // total)
            value = f"{done}/{total} ({tenths // 10}.{tenths % 10}%)"
            text += " | Ninja " + value
            short += " " + value
        if detail:
            text += " | " + detail
        self.display.line(text, self.ordinal, short=short)
        self.shown = self.count
        if self.display.terminal:
            self.refresh = now + 0.25
        elif not self.full and self.count is not None:
            # Redirected counts share a deadline across every install child.
            self.display.next_counter = now + 30

    def tick(self):
        with self.display.sink.batch():
            if not self.full and self.stage:
                self.status()

    def end_invocation(self):
        self.invocation = False
        self.count = None
        if self.shown and not self.full and self.display.terminal:
            self.status(transition=True)

    def describe_line(self, line):
        if not line.isprintable():
            self.end_invocation()
            return
        if re.search(r"(?i)\bwarning(?:\s|:|$)", line):
            message = "Warning: build diagnostic for " + (self.target or self.package)
            if self.full:
                self.display.line(message, self.ordinal)
            else:
                self.display.warning(message + "\n")

        # A child may print prose with the same prefixes as the installer.
        # Only validated transitions replace the target and its stage sequence.
        if line.startswith("reuse "):
            match = re.fullmatch(r"reuse ([a-z][a-z0-9-]*) ([^ ]+) [a-f0-9]{64}", line)
            if match:
                self.end_invocation()
                if self.total is None and match[1] in self.targets and match[2] == self.targets[match[1]]["version"]:
                    self.display.line("Reuse " + match[1], self.ordinal)
            return
        if line.startswith("Plan:"):
            plan = re.fullmatch(r"Plan: ([0-9]{1,4}) identities \| ([0-9]{1,4}) required \| "
                                r"([0-9]{1,4}) reusable \| ([0-9]{1,4}) new", line)
            if plan:
                self.end_invocation()
                identities, required, reused, new = map(int, plan.groups())
                if self.total is None and identities == len(self.targets) and 0 < required == reused + new <= identities:
                    self.total = new
                    if self.full:
                        self.display.line(f"Plan: {identities} identities | {required} required | "
                                          f"{reused} reusable | {new} new", self.ordinal)
            return
        # A complete installer header takes precedence over Ninja. A Ninja
        # action can itself start with "new build", so let other lines through.
        header = re.fullmatch(r"\[([1-9][0-9]{0,3})/([1-9][0-9]{0,3})\] new build "
                              r"([a-z][a-z0-9-]*):([a-f0-9]{64}) \(([^ ]+)\)", line)
        if header is not None:
            if (header[3] in self.targets and header[5] == self.targets[header[3]]["version"]
                    and self.index + 1 == int(header[1]) <= int(header[2]) == self.total):
                self.reset()
                self.index += 1
                self.target, self.identity = header[3], header[4]
                self.label = "" if self.target == "llvm" else "Build"
                self.status(transition=True)
            else:
                self.end_invocation()
            return
        marker = re.fullmatch(r"build ([a-z][a-z0-9-]*):([a-f0-9]{64}) stage ([a-z0-9-]+)", line)
        if marker is not None:
            if (marker[1], marker[2]) != (self.target, self.identity):
                self.end_invocation()
                return
            build = self.targets[self.target]["config"]["build"]
            llvm = self.target == "llvm" and build.get("profile") == "llvm-bootstrap"
            stages = tuple(stage.name for stage in LLVM_STAGES) if llvm else ("build",)
            index = stages.index(self.stage) + 1 if self.stage else 0
            if index >= len(stages) or marker[3] != stages[index]:
                self.end_invocation()
                return
            self.stage = stages[index]
            self.label = f"Stage {index + 1}/{len(stages)}" if llvm else "Build"
            self.generator = build["system"] if build.get("generator") == "ninja" else None
            self.invocation = False
            self.count = self.shown = None
            self.status(transition=True)
            return
        if self.stage:
            self.activity(line)

    def activity(self, line):
        # The adapter builds after CMake writes this stage's build files.
        # Meson invokes Ninja with -C. Neither a stage nor the package name
        # alone proves that a counter belongs to this invocation.
        cmake = line.startswith("-- Build files have been written to: ")
        meson = line.startswith("ninja: Entering directory ")
        if cmake or meson:
            self.end_invocation()
            # Only the direct stage output under this child's work root
            # can start progress. All LLVM stages share one scratch directory.
            prefix = "-- Build files have been written to: " if cmake else "ninja: Entering directory `"
            notice = re.fullmatch(re.escape(prefix) + self.work + re.escape(self.stage) + ("" if cmake else "'"), line)
            if (notice and self.generator == ("cmake" if cmake else "meson")
                    and self.scratch in (None, notice[1])):
                self.scratch = notice[1]
                self.invocation = True
                # Never re-arm on nested or repeated notices in this stage.
                self.generator = None
            if self.full:
                self.status("Configure" if cmake else "Compile")
            return
        # describe_line already reported the warning. Ninja can continue.
        if line.startswith("ninja: warning: "):
            return
        if line.startswith(("ninja:", "-- Install", "Installing ", "FAILED:", "-- Configuring ")):
            self.end_invocation()
        # Bracketed prose is common. Only a numeric ordinal can suggest
        # a conflicting counter, including zero or oversized values.
        if self.invocation and re.match(r"\[[0-9]+/[0-9]+\]", line):
            match = re.fullmatch(r"\[([1-9][0-9]{0,6})/([1-9][0-9]{0,6})\] (.+)", line)
            if not match:
                self.end_invocation()
                return
            done, total = int(match[1]), int(match[2])
            if (done > total or (self.count and (done <= self.count[0] or total != self.count[1]))
                    or (not self.count and done != 1)):
                self.end_invocation()
                return
            self.count = done, total
            activity = match[3]
            detail = "Compile" if activity.startswith(("Building ", "Compiling ")) else (
                "Link" if activity.startswith("Linking ") else "")
            self.status(detail if self.full else "")
            if done == total or nested_build(activity):
                self.end_invocation()
        elif self.invocation and nested_build(line):
            self.end_invocation()
        elif self.full:
            for prefix, label in (("-- Configuring ", "Configure"), ("checking ", "Configure"),
                                  ("Compiling ", "Compile"), ("Building C", "Compile"), ("Linking ", "Link")):
                if line.startswith(prefix):
                    self.status(label)
                    break

    def feed(self, data, *, final=False):
        # A read is bounded by CHUNK_SIZE. Skip an oversized or incomplete
        # record through its delimiter, including an unterminated EOF tail.
        with self.display.sink.batch():
            parts = data.split(b"\n")
            for index, part in enumerate(parts):
                if self.partial is not None:
                    self.partial = self.partial + part if len(self.partial) + len(part) <= 4096 else None
                if index == len(parts) - 1:
                    break
                if self.partial and self.partial.isascii():
                    self.describe_line(self.partial.decode("ascii"))
                elif self.partial != b"":
                    self.end_invocation()
                self.partial = b""
            if final:
                self.partial = b""
