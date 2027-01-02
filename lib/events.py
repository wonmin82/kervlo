"""One optional v1 progress stream per developer installation."""

import contextlib
import json
import os
import selectors


FD = "KERVLO_PROGRESS_FD"
LIMIT = 4096
FIELDS = {
    "plan": {"graph", "required", "reused", "new"},
    "reuse": set(),
    "start": {"index"},
    "stage": {"stage", "jobs", "link_jobs"},
    "invocation": {"stage", "invocation", "tool", "phase"},
    "counter": {"stage", "invocation", "done", "total"},
    "warning": {"type", "count"},
    "end": {"stage", "invocation"},
}
ERRORS = (KeyError, IndexError, ValueError, TypeError, OSError, OverflowError, RecursionError)


def check(ok):
    if not ok:
        raise ValueError("Invalid progress record")


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


class Protocol:
    """Match records to the installation's dependency closure on both ends."""

    def __init__(self, package, plan):
        self.package = package
        self.targets = {}

        def include(name):
            if name not in self.targets:
                item = plan[name]
                for dep in item["build"] + item["runtime"]:
                    include(dep)
                self.targets[name] = item["config"]["build"]

        include(package)
        self.seq = self.serial = self.index = self.reused = 0
        self.plan = self.target = self.stage = self.tool = self.counter = None
        self.seen = set()
        self.ordering = {name: i for i, name in enumerate(self.targets)}
        self.last = -1

    def accept(self, obj):
        check(type(obj) is dict)
        kind, name = obj["kind"], obj["package"]
        check(obj.keys() == FIELDS[kind] | {"kind", "v", "seq", "package"})
        for key, value in obj.items():
            if key in ("package", "kind", "stage", "phase", "type", "tool"):
                check(type(value) is str and value.isascii())
            else:
                check(type(value) is int and 0 <= value <= 9_999_999)
        check(obj["v"] == 1 and obj["seq"] == self.seq + 1 and name in self.targets)
        if kind == "plan":
            check(not self.seq and name == self.package and obj["graph"] == len(self.targets))
            # Reused records can require runtime builds outside the current graph.
            check(0 < obj["required"] == obj["new"] + obj["reused"] and obj["new"] <= obj["graph"])
            self.plan = obj
        elif kind == "reuse":
            check(self.plan and not self.index and self.reused < self.plan["reused"] and name not in self.seen)
            self.reused += 1
            self.seen.add(name)
        elif kind == "start":
            check(self.plan and self.target is None and self.tool is None and self.stage is None and name not in self.seen
                  and self.index + 1 == obj["index"] <= self.plan["new"])
            check(self.ordering[name] > self.last)
            self.last = self.ordering[name]
            self.index += 1
            self.seen.add(name)
            self.target = name
            self.stages = ("stage-1", "stage-2", "stage-3") if name == "llvm" else ("build",)
            self.position = 0
        else:
            check(name == self.target)
            if kind == "stage":
                check(self.stage is None and obj["stage"] == self.stages[self.position]
                      and 1 <= obj["jobs"] <= 1024 and 1 <= obj["link_jobs"] <= 1024)
                self.stage = obj["stage"]
                self.position += 1
                self.order = -1
            elif kind == "warning":
                check(self.stage and obj["type"] in ("resource", "compiler") and obj["count"] > 0)
            else:
                check(self.stage and obj["stage"] == self.stage)
                if kind == "invocation":
                    phase, tool = obj["phase"], obj["tool"]
                    order = ("prepare", "configure", "build", "install").index(phase)
                    ninja = phase == "build" and self.targets[name].get("generator") == "ninja"
                    check(not self.tool and obj["invocation"] == self.serial + 1 and order >= self.order
                          and tool == ("ninja" if ninja else "adapter"))
                    self.serial += 1
                    self.tool, self.order = tool, order
                elif kind == "counter":
                    done, total = obj["done"], obj["total"]
                    check(self.tool == "ninja" and obj["invocation"] == self.serial and 1 <= done <= total
                          and (not self.counter or (self.counter[0] < done and self.counter[1] == total)))
                    self.counter = done, total
                elif self.tool:
                    check(obj["invocation"] == self.serial)
                    self.tool = None
                else:
                    check(obj["invocation"] == 0 and self.order >= 0)
                    self.stage = None
                    if self.position == len(self.stages):
                        self.target = None
        if kind not in ("counter", "warning"):
            self.counter = None
        self.seq += 1


class Sender:
    def __init__(self):
        self.fd = None
        self.pending = bytearray()
        value = os.environ.pop(FD, None)
        if value and "KERVLO_DEV_SOCKET" in os.environ:
            try:
                fd = int(value)
                check(fd > 2)
                self.fd = fd
                os.set_inheritable(fd, False)
                os.set_blocking(fd, False)
            except ERRORS:
                self.close()

    def close(self):
        if self.fd is not None:
            with contextlib.suppress(OSError):
                os.close(self.fd)
            self.fd = None
        self.pending.clear()

    def begin(self, package, recipes, **counts):
        if self.fd is not None:
            try:
                self.protocol = Protocol(package, recipes)
                self.send("plan", package, **counts)
            except ERRORS:
                self.close()

    def send(self, kind, package, **fields):
        if self.fd is None:
            return
        try:
            obj = dict(v=1, seq=self.protocol.seq + 1, package=package, kind=kind, **fields)
            self.protocol.accept(obj)
            data = json.dumps(obj, ensure_ascii=True, separators=(",", ":")).encode("ascii")
            check(len(data) <= LIMIT and len(self.pending) + len(data) + 1 <= 65536)
            self.pending.extend(data + b"\n")
            self.flush()
        except ERRORS:
            self.close()

    def flush(self):
        if self.fd is not None and self.pending:
            try:
                n = os.write(self.fd, self.pending)
                check(n > 0)
                del self.pending[:n]
            except BlockingIOError:
                pass
            except ERRORS:
                self.close()


class Receiver:
    def __init__(self, mirror):
        self.mirror = mirror
        self.partial = b""
        self.failed = False

    def __call__(self, data):
        if self.failed:
            return
        try:
            if not data:
                protocol = self.mirror.protocol
                check(not self.partial and protocol.plan and not protocol.target and protocol.index == protocol.plan["new"])
                self.mirror.reset()
                return
            lines = (self.partial + data).split(b"\n")
            self.partial = lines.pop()
            check(len(self.partial) <= LIMIT)
            with self.mirror.display.sink.batch():
                for line in lines:
                    check(len(line) <= LIMIT and line.isascii() and b"\r" not in line)
                    obj = json.loads(line.decode("ascii"), object_pairs_hook=unique)
                    self.mirror.protocol.accept(obj)
                    self.mirror.event(obj)
        except ERRORS:
            self.failed = True
            self.mirror.reset()
            self.mirror.fallback()


class Pipe:
    def __init__(self, stack, mirror, selector):
        self.writer = None
        self.pass_fds = ()
        self.env = {}
        if not hasattr(mirror, "protocol"):
            return
        try:
            read, write = os.pipe()
            stack.callback(self.close_writer)
            self.writer = write
            stack.callback(os.close, read)
            os.set_blocking(read, False)
            os.set_blocking(write, False)
            selector.register(read, selectors.EVENT_READ, Receiver(mirror))
            self.pass_fds = (write,)
            self.env = {FD: str(write)}
        except ERRORS:
            self.close_writer()

    def close_writer(self):
        if self.writer is not None:
            with contextlib.suppress(OSError):
                os.close(self.writer)
            self.writer = None
