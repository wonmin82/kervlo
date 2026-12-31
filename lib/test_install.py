"""Bind a successful single-package child to its exact, audited installation."""

import contextlib
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import socket

from audit import interpreter_warnings, warn_interpreter, warning_text
from planner import Catalog, resolve
from source import engine_digests
from store import NAME, optional_interpreters, Store, identity_hash, public, ref, require, token, unique_pairs
from test_contracts import test_plan
from test_verdicts import check_build_counts


CHANNEL = "KERVLO_DEV_SOCKET"


def snapshot(root, index, nodes):
    recipes, patches = index.source_inputs(nodes)
    return {"engine": engine_digests(root, candidate=index.candidate), "recipes": recipes, "patches": patches}


@dataclass(frozen=True)
class Request:
    policy: object
    tests: object
    resources: dict
    auxiliary: dict
    nodes: tuple
    inputs: dict
    audit: object
    candidate: object

    def selection(self):
        return {**self.policy.selection(self.tests), "auxiliary": list(self.auxiliary),
                "levels": [case["level"] for _, _, case, _, _ in self.tests.cases],
                "provisioning": {name: "auxiliary" if name in self.auxiliary else "primary"
                                 for name in self.tests.tools}}

    def compare(self, root):
        compare_inputs(root, self.inputs, candidate=self.candidate)


def compare_inputs(root, inputs, *, candidate=None):
    """Rehash the full index, engine and pinned patches without repeating TOML validation."""
    index = Catalog(root, candidate=candidate)
    recipes, _ = index.source_inputs(())
    require(recipes == inputs["recipes"] and engine_digests(root, candidate=candidate) == inputs["engine"],
            "dev build inputs changed")
    for path, digest in inputs["patches"].items():
        require(sha256(index.read(Path(path))).hexdigest() == digest, "dev build patch changed")


def prepare(root, host, args, policy, extra_target, audit):
    candidate = getattr(args, "candidate", None)
    index = Catalog(root, candidate=candidate)
    target = ("macos" if host["os"] == "Darwin" else "linux", host["arch"])
    roots = args.names or index.names()
    graph = resolve(index, target, roots, validate=not args.names, extra_target=extra_target)
    if getattr(args, "with_smoke", False):
        llvm = graph.primary.get("llvm")
        require(llvm is not None and isinstance(llvm.options, Mapping)
                and type(llvm.options.get("extra_target")) is str, "missing or invalid prepared LLVM target")
        args.prepared_target = llvm.options["extra_target"]
        require(args.prepared_target == args.candidate.effective, "prepared LLVM target changed")
    primary = {name: node.recipe.declaration for name, node in graph.primary.items()}
    selected = [name for name in primary if name in roots]
    require(selected, "dev build has no executable targets")
    tests = test_plan(selected, args.level, {name: primary[name]["tests"] for name in selected}, policy.grants)
    policy.watch(tests)
    auxiliary = {}

    def include(name):
        if name in auxiliary:
            return
        item = graph.auxiliary[name].recipe.declaration
        for dep in item["build"] + item["runtime"]:
            include(dep)
        auxiliary[name] = item

    for name in tests.tools:
        if name not in primary:
            include(name)
    excluded = {name: {**index.load(name)[0]["package"], "disabled": reason}
                for name, reason in graph.disabled.items()}
    nodes = tuple(dict.fromkeys((*primary, *auxiliary)))
    resources = {name: node.policy for name, node in graph.primary.items()}
    request = Request(policy, tests, resources, auxiliary, nodes, snapshot(root, index, nodes), audit, candidate)
    request.compare(root)
    return primary, excluded, request


@contextlib.contextmanager
def delivery(nodes, fingerprint):
    """One anonymous socket per child. No filesystem name, shared log or global mailbox."""
    parent, child = socket.socketpair()
    with parent, child:
        parent.settimeout(2)
        message = [nodes, fingerprint]
        parent.sendall(json.dumps(message).encode("ascii"))
        parent.shutdown(socket.SHUT_WR)
        yield ChildReply(parent), child


class ChildReply:
    """Newline-delimited audit observations followed by the original bounded receipt at EOF."""

    def __init__(self, channel):
        self.channel = channel
        self.pending = bytearray()
        self.closed = False

    def feed(self, data, log):
        if not data:
            self.closed = True
            return
        self.pending.extend(data)
        while b"\n" in self.pending:
            end = self.pending.index(b"\n")
            require(end <= 8192, "oversized interpreter observation")
            try:
                build, script, interpreter = json.loads(self.pending[:end])
                build = ref(build)
                optional_interpreters({script: interpreter}, {"bin": [], "helpers": []})
            except (ValueError, TypeError, RecursionError):
                raise ValueError("invalid interpreter observation") from None
            del self.pending[:end + 1]
            log.write((warning_text(build, script, interpreter) + "\n").encode("utf-8"))
            log.flush()
            warn_interpreter(build, script, interpreter)
        require(len(self.pending) <= 8192, "oversized dev build reply")

    def message(self):
        require(self.closed and len(self.pending) <= 4096, "missing or oversized installation receipt")
        try:
            return json.loads(self.pending, object_pairs_hook=unique_pairs)
        except (ValueError, RecursionError):
            raise ValueError("invalid child receipt") from None


def receive(stream, limit=4096):
    data = bytearray()
    while True:
        chunk = stream.recv(limit + 1 - len(data))
        if not chunk:
            break
        data.extend(chunk)
        require(len(data) <= limit, "oversized dev build message")
    try:
        return json.loads(data, object_pairs_hook=unique_pairs)
    except (ValueError, RecursionError):
        raise ValueError("missing or invalid dev build message") from None


def check_loaded_engine(loaded, engine):
    require("lib/kervlo.py" in loaded, "unmeasured child entry point")
    require(loaded and all(engine.get(name) == stamp for name, stamp in loaded.items()),
            "loaded child engine changed")


class Child:
    """An inherited socket supplies constraints only. Never select a path or command from it."""

    def __init__(self, channel, root, name, loaded):
        self.loaded = loaded
        self.channel = channel
        self.root = root
        self.name = name
        message = receive(channel, 65536)
        self.sent = False
        self.integrity_failed = False
        self.inputs = None
        require(isinstance(message, list) and len(message) == 2, "invalid test request")
        self.nodes, self.digest = message
        require(isinstance(self.nodes, list) and name in self.nodes, "unexpected test child")
        for item in self.nodes:
            token(NAME, item, "test input")

    def compare(self):
        require(not self.integrity_failed, "test input integrity already lost")
        try:
            if self.inputs is None:
                current = snapshot(self.root, Catalog(self.root), self.nodes)
                require(identity_hash(current) == self.digest, "child source fingerprint changed")
                self.inputs = current
            else:
                compare_inputs(self.root, self.inputs)
            check_loaded_engine(self.loaded, self.inputs["engine"])
        except (OSError, ValueError, RuntimeError):
            self.integrity_failed = True
            raise

    def warning(self, build, script, interpreter):
        event = json.dumps([build, script, interpreter]).encode("ascii")
        require(len(event) <= 8192, "oversized interpreter observation")
        self.channel.sendall(event + b"\n")

    def confirm(self, build, progress):
        require(progress.cleanup_confirmed is True, "worker cleanup unconfirmed")
        self.compare()
        require(build[0] == self.name, "unexpected installation receipt")
        self.channel.sendall(json.dumps([build, len(progress.completed), progress.cleanup_confirmed]).encode("ascii"))
        self.sent = True
        self.channel.shutdown(socket.SHUT_WR)

    def incomplete(self, progress):
        if not self.sent:
            require(type(progress.cleanup_confirmed) is bool, "invalid worker cleanup state")
            counts = {"started": progress.new_builds, "completed": len(progress.completed),
                      "integrity_failed": self.integrity_failed, "cleanup_confirmed": progress.cleanup_confirmed}
            self.channel.sendall(json.dumps(counts).encode("ascii"))
            self.channel.shutdown(socket.SHUT_WR)


def failed_counts(stream, result, limit):
    message = stream.message()
    require(isinstance(message, dict) and set(message) == {"started", "completed", "integrity_failed", "cleanup_confirmed"}
            and type(message["cleanup_confirmed"]) is bool
            and type(message["integrity_failed"]) is bool
            and type(message["started"]) is int and type(message["completed"]) is int
            and 0 <= message["completed"] <= message["started"], "invalid failed installation counts")
    check_build_counts(message["started"], message["completed"], limit)
    result.update(new_builds=message["started"], completed_builds=message["completed"],
                  integrity_failed=message["integrity_failed"], cleanup_confirmed=message["cleanup_confirmed"])


@contextlib.contextmanager
def child_channel(root, single, progress, loaded):
    raw = os.environ.pop(CHANNEL, None)
    if raw is None:
        yield None
        return
    require(single and raw.isdecimal() and 2 < int(raw) < 2**31, "invalid test child descriptor")
    with socket.socket(fileno=int(raw)) as channel:
        os.set_inheritable(channel.fileno(), False)
        require(channel.family == socket.AF_UNIX and channel.type == socket.SOCK_STREAM
                and not channel.getsockname() and not channel.getpeername(), "expected local socket pair")
        channel.settimeout(2)
        child = Child(channel, root, single, loaded)
        try:
            child.compare()
            with interpreter_warnings(forward=child.warning):
                yield child
        finally:
            with contextlib.suppress(OSError):
                child.incomplete(progress)


@dataclass(frozen=True)
class Installation:
    home: Path
    build: tuple
    prefix: Path
    profile: Path | None
    record: dict
    deps: dict
    host: dict


def read_installation(home, build, host, request):
    store = Store(home)
    with store.locked(False) as present:
        require(present, "test store disappeared")
        verified = request.audit(store, [build], host)
        require(build in verified and verified[build].prefix == store.prefix(build), "missing mandatory audit")
        record = store.record(build)
        for item in verified:
            identity = store.record(item)["identity"]
            require(identity["engine"] == request.inputs["engine"]
                    and identity["recipe"] == request.inputs["recipes"].get(item[0]),
                    "installation does not match pinned sources")
            directory = f"patches/{item[0]}/{item[1]}/"
            expected = {key.removeprefix(directory): value for key, value in request.inputs["patches"].items()
                        if key.startswith(directory)}
            require(identity["patches"] == expected, "installed patch mismatch")
        profile = None
        if public(record["exports"]):
            active = store.active()
            require(active and build in store.profile(active)[1], "wrong active test installation")
            profile = store.profiles / active
        deps = {dep[0]: store.prefix(ref(dep)) for dep in record["identity"]["runtime"]}
        return Installation(home, build, store.prefix(build), profile, record, deps, host)


def confirmation(stream, result, package):
    message = stream.message()
    require(isinstance(message, list) and len(message) == 3 and message[2] is True,
            "invalid child receipt or unconfirmed cleanup")
    build, count = ref(message[0]), message[1]
    require(build[:2] == (result["package"], package["version"]) and type(count) is int and count >= 0,
            "wrong child receipt")
    return build, count


def observe_confirmation(stream, result, package, limit, auxiliary):
    """An EOF before interruption is evidence of a claim, never of a verified installation."""
    with contextlib.suppress(ValueError, TypeError):
        _, count = confirmation(stream, result, package)
        check_build_counts(count, count, limit)
        if not auxiliary or count > 0:
            result["unverified_reply"] = dict(completed=count, cleanup_claimed=True)


def receipt(stream, home, result, package, request):
    build, count = confirmation(stream, result, package)
    store = Store(home)
    with store.locked(False) as present:
        require(present, "missing child store")
        entry = store.record(build, verify=True)
        require(entry["identity"]["recipe"] == package["digest"], "wrong child recipe")
        if request is not None:
            require(entry["identity"]["engine"] == request.inputs["engine"], "wrong child engine")
        fields = dict(cleanup_confirmed=True, build=build, prefix=str(store.prefix(build)),
                      new_builds=count, completed_builds=count)
        if request is not None and request.tests.level == "acceptance" and build[0] in request.tests.tools:
            identity = entry["identity"]
            fields["tool_inputs_digest"] = identity_hash([identity["source"], identity["patches"]])
        return fields, {"build_id": build[2], **entry["provenance"]}
