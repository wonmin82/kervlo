"""Bounded tool observation, independent of session ownership and exit status."""

import os
import re
import selectors
import subprocess
import time

from dev_progress import nested_build


class Drain:
    def __init__(self, progress, ninja=False):
        self.progress = progress
        self.relay = ninja and progress.events.fd is not None
        self.options = {}
        if progress.compact or self.relay:
            self.options = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT if self.relay else subprocess.PIPE)
        self.ready = None
        self.warnings = 0
        self.next_reminder = time.monotonic() + 60
        self.ninja = ninja
        self.previous = None

    def attach(self, child):
        if self.options:
            self.ready = selectors.DefaultSelector()
            for stream in (child.stdout, child.stderr):
                if stream is not None:
                    os.set_blocking(stream.fileno(), False)
                    self.ready.register(stream, selectors.EVENT_READ, b"")

    def close(self):
        if self.ready is not None:
            for key in list(self.ready.get_map().values()):
                key.fileobj.close()
            self.ready.close()

    def observe(self, line):
        if not line.isascii() or not line.isprintable():
            if self.relay and self.ninja:
                self.ninja = False
                self.progress.end_invocation()
            return
        if re.match(r"^(?:[^:]+:[0-9]+:(?:[0-9]+:)? )?warning: ", line, re.I):
            self.warnings += 1
            if self.warnings == 1:
                self.progress.notice("Warn", self.progress.current[0] + "   Compiler warning")
                self.progress.event("warning", type="compiler", count=1)
        if not self.relay or not self.ninja:
            return
        if nested_build(line) or line.startswith(("ninja:", "-- Install", "Installing ", "FAILED:", "-- Configuring ")):
            self.ninja = False
            self.progress.end_invocation()
            return
        match = re.fullmatch(r"\[([1-9][0-9]{0,6})/([1-9][0-9]{0,6})\] (?:Building|Compiling|Linking|Generating|Installing|Copying) .+", line)
        if not match and re.match(r"^\[[0-9]+/", line):
            self.ninja = False
            self.progress.end_invocation()
        if match:
            done, total = map(int, match.groups())
            if (done > total or (not self.previous and done != 1)
                    or (self.previous and (done != self.previous[0] + 1 or total != self.previous[1]))):
                self.ninja = False
                self.progress.end_invocation()
                return
            self.previous = done, total
            self.progress.event("counter", stage=self.progress.stage_name, invocation=self.progress.serial,
                                done=done, total=total)
            if done == total:
                self.ninja = False

    def consume(self, key, data):
        if self.relay:
            view = memoryview(data)
            while view:
                written = os.write(1, view)
                if written <= 0:
                    raise OSError("Installation stream forwarding failed")
                view = view[written:]
        partial = key.data
        for piece in data.splitlines(keepends=True):
            if partial is not None:
                partial = partial + piece if len(partial) + len(piece) <= 4098 else None
            if piece.endswith((b"\n", b"\r")):
                if partial is not None and len(partial.rstrip(b"\r\n")) <= 4096:
                    self.observe(partial.rstrip(b"\r\n").decode("ascii", "replace"))
                elif self.relay and self.ninja:
                    self.ninja = False
                    self.progress.end_invocation()
                partial = b""
        self.ready.modify(key.fileobj, selectors.EVENT_READ, partial)

    def wait(self, delay):
        if self.ready is None or not self.ready.get_map():
            time.sleep(delay)
        else:
            for key, _ in self.ready.select(delay):
                try:
                    data = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if data:
                    self.consume(key, data)
                else:
                    self.ready.unregister(key.fd)
                    key.fileobj.close()
        self.progress.events.flush()
        if self.progress.reminders and time.monotonic() >= self.next_reminder:
            self.progress.remind()
            self.next_reminder = time.monotonic() + 60

    def finish(self):
        deadline = time.monotonic() + 2
        while self.ready is not None and self.ready.get_map():
            if time.monotonic() >= deadline:
                raise OSError("Tool stream remained open")
            self.wait(.05)
        if self.warnings > 1:
            self.progress.notice("Warn", f"{self.warnings - 1} additional compiler warnings")
            self.progress.event("warning", type="compiler", count=self.warnings - 1)


def patch(command, progress, **kwargs):
    if not progress.compact:
        subprocess.run(command, check=True, **kwargs)
        return
    drain = Drain(progress)
    with subprocess.Popen(command, **kwargs, **drain.options) as process:
        try:
            drain.attach(process)
            while process.poll() is None:
                drain.wait(.05)
            drain.finish()
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command)
        except BaseException:
            if process.poll() is None:
                process.kill()
            if drain.ready is not None:
                drain.finish()
            raise
        finally:
            drain.close()
