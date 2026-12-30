"""Command completion, stored evidence checks and bounded developer output."""

import contextlib
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time

from build_diagnostics import child_directory, exclusive_file, file_info, regular_file, save_file
from local_report import digest, read_json, report_local
from store import identity_hash, lookup, require
from test_verdicts import LOCAL_ID


def safe(value):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", str(value))
    return "".join(c if c.isprintable() else " " for c in text).replace("RUN_ID=", "RUN ID ")


def revision(root):
    def git(*args):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", str(root), *args],
                                       stderr=subprocess.DEVNULL, timeout=10).strip()
    try:
        if os.fsdecode(git("rev-parse", "--show-toplevel")) == str(root):
            head, tree = git("rev-parse", "HEAD", "HEAD^{tree}").decode("ascii").split()
            return dict(head=head, tree=tree, dirty=bool(git("status", "--porcelain")))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def wire(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False) + "\n").encode("ascii")


def inode(info):
    return [info.st_dev, info.st_ino]


def record(fd, name, expected=None):
    with regular_file(fd, name) as stream:
        file_info(fd, name, stream)
        return read_json(name, 16 << 20, name, fd=fd, expected=expected)


def write_record(fd, name, value):
    data = wire(value)
    save_file(fd, name, data)
    expected = digest(data)
    require(record(fd, name, expected) == value, "record readback failed")
    return expected


def check_log(fd, prefix, *, exact=False):
    with regular_file(fd, "verify.log") as stream:
        file_info(fd, "verify.log", stream)
        info = os.fstat(stream.fileno())
        length = prefix["length"]
        require(type(length) is int and 0 < length <= 16 << 20 and inode(info) == prefix["inode"]
                and (not exact or info.st_size == length)
                and dict(digest(stream.read(length)), inode=inode(info)) == prefix, "verification log changed")
        return info


def visible(path, fd):
    if fd is not None:
        with contextlib.suppress(OSError):
            info = lookup(path)
            return info is not None and os.path.samestat(info, os.fstat(fd))
    return False


def stage(code, started):
    status = ("NOT_RUN" if not started else "NO_RETURN" if code is None else
              "PASS" if code == 0 else "INTERRUPTED" if code == 130 else "FAIL")
    return dict(status=status, code=code)


def scope(run):
    tests = run.get("tests", {})
    return dict(profile=tests.get("policy"), level=tests.get("level", "install"), test_schema=tests.get("schema"),
                scope=run.get("requested_names") or "all", plan=identity_hash(tests),
                execution=run.get("execution_fingerprint"))


def log_index(fd, report):
    """Bind mandatory event and output files without rereading large raw streams."""
    stamps = {}

    def pin(parent, *parts):
        with contextlib.ExitStack() as stack:
            for part in parts:
                require(part not in ("", ".", "..") and "/" not in part, "invalid log path")
            for part in parts[:-1]:
                parent = stack.enter_context(child_directory(parent, part, private=True))
            with regular_file(parent, parts[-1]) as stream:
                file_info(parent, parts[-1], stream)
                info = os.fstat(stream.fileno())
                stamps["/".join(parts)] = inode(info) + [info.st_ctime_ns, info.st_size]

    pin(fd, "results.jsonl")
    for result in report["results"]:
        if result["child_started"]:
            pin(fd, "logs", result["package"] + ".log")
    if "tests" in report:
        tests = report["tests"]
        pin(fd, "tests", "events.jsonl")
        for case in tests["cases"]:
            pin(fd, "tests", case["package"], case["id"] + ".log")
        for name in tests["auxiliary_installs"]:
            pin(fd, "auxiliary-" + name, "results.jsonl")
            pin(fd, "auxiliary-" + name, "logs", name + ".log")
    return identity_hash(stamps)


def validate_result(fd, marker, completion, *, exact=False):
    """Validate stored bindings without invoking the policy engine or current registry."""
    kind = marker["kind"]
    for key in ("schema", "generation", "kind", "run_id"):
        require(completion[key] == marker[key], "wrong completion identity")
    code = completion["code"]
    require(type(code) is int and code in (0, 1, 130)
            and completion["status"] == stage(code, True)["status"]
            and (completion["failed_phase"] is None) == (code == 0), "invalid completion")
    if kind == "verify":
        final = record(fd, "verify.json", completion["verification"])
        require(final == {k: v for k, v in completion.items() if k != "verification"}, "final record mismatch")
        check_log(fd, final["log"], exact=exact)
    else:
        require("verification" not in completion and completion["log"] is None, "mixed command records")
    originals = completion["originals"]
    require(set(originals) <= {"run.json", "summary.json"}, "unknown original")
    require(completion["absent"] == {name: completion["reason"] for name in ("run.json", "summary.json")
                                     if name not in originals}, "unexplained absence")
    for name in completion["absent"]:
        require(name not in os.listdir(fd), "unexpected original")
    raw = {name: record(fd, name, stamp) for name, stamp in originals.items()}
    for item in raw.values():
        require(all(item[key] == marker[key] for key in ("kind", "generation", "run_id")), "mixed originals")
    if "run.json" in raw:
        require(scope(raw["run.json"]) == completion["selection"], "wrong run scope")
    engine, reader = completion["engine"], completion["reader"]
    for step in (engine, reader):
        require((step["code"] is None or (type(step["code"]) is int and step["code"] in (0, 1, 130)))
                and step == stage(step["code"], step["status"] != "NOT_RUN"), "inconsistent stage")
    if engine["code"] is not None:
        require(len(raw) == 2 and raw["summary.json"]["status"] == engine["status"], "engine mismatch")
        with regular_file(fd, "summary.txt") as text:
            file_info(fd, "summary.txt", text)
            require(dict(length=os.fstat(text.fileno()).st_size,
                         sha256=hashlib.file_digest(text, "sha256").hexdigest()) == completion["summary_text"],
                    "text summary changed")
    if kind == "build" or engine["code"] != 0:
        require(reader == stage(None, False), "unexpected reader")
    if code == 0:
        require(completion["reason"] is None and log_index(fd, raw["summary.json"]) == completion["log_index"],
                "mandatory log evidence changed")
        if kind == "verify":
            selected = completion["selection"]
            require(selected["profile"] == LOCAL_ID and selected["test_schema"] == 2
                    and selected["level"] == "acceptance" and selected["scope"] == "all", "wrong saved scope")
        require(engine == stage(0, True) and (kind == "build" or reader == stage(0, True)), "incomplete success")
    else:
        require(completion["reason"], "missing failure reason")
    return raw


class Command:
    """Latch the outcome only at the successful no-replace link."""

    def __init__(self, pair, args, stop, compare, started, discard, warning):
        self.pair, self.args, self.stop = pair, args, stop
        self.compare, self.started, self.validate = compare, started, pair.validate
        self.discard, self.warning = discard, warning
        self.fd = pair.fd
        self.verify = args.action == "verify"
        self.phase = "preflight"
        self.engine_started = False
        self.engine = self.reader = self.report = self.initial = self.prefix = None
        self.reading = False
        self.originals = {}
        self.text_identity = None
        self.notes = ["Host and policy checked"]
        self.code = 1
        self.reason = None
        self.removed = False
        self.terminal = all(s and s.isatty() for s in (sys.stdout, sys.stderr))

    def __enter__(self):
        return self

    def progress(self, text):
        if self.stop.full:
            self.warning(safe(text) + "\n")
        elif self.terminal:
            self.warning("\r" + safe(text)[:76].ljust(76))

    def warn(self, message):
        self.notes.append("Warning: " + message)
        self.warning("Warning: " + safe(message) + "\n")

    def close_log(self):
        data = ("\n".join(self.notes) + "\n").encode()
        with exclusive_file(self.fd, "verify.log") as stream:
            require(stream.write(data) == len(data), "short verification log")
            stream.flush()
            file_info(self.fd, "verify.log", stream)
            stamp = inode(os.fstat(stream.fileno()))
        self.prefix = dict(digest(data), inode=stamp)
        check_log(self.fd, self.prefix, exact=True)

    def append_warning(self, message):
        stamp = check_log(self.fd, self.prefix, exact=True)
        flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_APPEND
        with os.fdopen(os.open("verify.log", flags, dir_fd=self.fd), "ab") as stream:
            file_info(self.fd, "verify.log", stream)
            current = os.fstat(stream.fileno())
            require(os.path.samestat(stamp, current) and current.st_size == stamp.st_size, "log replaced")
            stream.write(("Warning: " + message + "\n").encode())

    def review(self):
        self.phase = "reader"
        self.stop.check()
        self.compare()
        self.validate()
        self.reading = True
        self.reader = report_local(self.fd, invocation=(self.pair.logs.name, self.pair.generation, self.originals),
                                   emit=self.notes.append)
        require(self.reader == 0, "saved evidence rejected")

    def commit(self, code):
        marker = self.pair.marker
        value = {key: marker[key] for key in ("schema", "generation", "kind", "run_id")}
        value.update(code=code, status=stage(code, True)["status"], reason=self.reason,
                     failed_phase=self.phase if code else None, originals=self.originals,
                     absent={name: self.reason for name in ("run.json", "summary.json") if name not in self.originals},
                     selection=scope(self.initial or {}), engine=stage(self.engine, self.engine_started),
                     reader=stage(self.reader, self.reading), log=self.prefix, summary_text=self.text_identity)
        if code == 0:
            value["log_index"] = log_index(self.fd, self.report)
        if self.verify:
            value["verification"] = write_record(self.fd, "verify.json", value)
        private = ".completion-" + secrets.token_hex(12)
        expected = write_record(self.fd, private, value)
        with regular_file(self.fd, private) as stream:
            stamp = os.fstat(stream.fileno())
        try:
            if code == 0:
                self.compare()
                self.validate()
            self.pair.validate()
            validate_result(self.fd, marker, record(self.fd, private, expected), exact=True)
            current = os.stat(private, dir_fd=self.fd, follow_symlinks=False)
            require(os.path.samestat(stamp, current) and stamp.st_ctime_ns == current.st_ctime_ns,
                    "completion changed")
            if code != 130:
                self.stop.check()
            os.link(private, "complete.json", src_dir_fd=self.fd, dst_dir_fd=self.fd, follow_symlinks=False)
            self.stop.published = True
            self.code = code
        finally:
            if os.path.samestat(stamp, os.stat(private, dir_fd=self.fd, follow_symlinks=False)):
                os.unlink(private, dir_fd=self.fd)
        self.completion = expected

    def finish(self, error):
        if error is not None:
            self.reason = ("standard plan or authorization mismatch" if self.phase == "preflight" else
                           type(error).__name__ + " during " + self.phase)
        elif self.engine != 0:
            self.phase = "engine"
            report = self.report or {}
            if report.get("runner_error"):
                self.reason = "runner error, inspect summary.txt"
            elif report.get("counts", {}).get("FAIL"):
                self.reason = "installation failed"
            else:
                self.reason = report.get("reason") or "required evidence incomplete"
        elif self.verify:
            try:
                self.review()
            except (Exception, KeyboardInterrupt) as failure:
                self.reason = "saved evidence check failed (" + type(failure).__name__ + ")"
        if self.stop.signal is not None or isinstance(error, KeyboardInterrupt):
            if self.phase == "publication" and self.engine == 0:
                self.phase = "completion"
            self.reason = "interrupted"
            code = 130
        else:
            code = 1 if self.reason else 0
        if self.verify:
            self.notes.extend([f"Engine: {stage(self.engine, self.engine_started)}", f"Reader: {stage(self.reader, self.reading)}",
                               self.reason or "Ready for completion"])
            self.close_log()
        self.commit(code)
        if code == 0 and self.verify and self.args.clean_on_success:
            self.cleanup()

    def cleanup(self):
        from dev_runs import automatic_clean
        def verify():
            self.validate()
            self.compare()
            complete = record(self.fd, "complete.json", self.completion)
            validate_result(self.fd, self.pair.marker, complete, exact=True)
            self.stop.check()

        try:
            verify()
            automatic_clean(self.pair, self.stop.check, verify)
            self.removed = True
        except (Exception, KeyboardInterrupt):
            message = "Optional cleanup incomplete. Inspect the environment path."
            self.warn(message)
            with contextlib.suppress(Exception, KeyboardInterrupt):
                self.append_warning(message)

    def display(self):
        output = sys.stdout
        try:
            if self.terminal and not self.stop.full:
                self.warning("\r" + " " * 76 + "\r")
            if output is None:
                raise OSError("standard output unavailable")
            identifier = self.pair.logs.name
            lines = [("Run " if output.isatty() else "RUN_ID=") + identifier]
            lines.append(f"dev {self.args.action}  {stage(self.code, True)['status']}  {time.monotonic()-self.started:.1f}s")
            report = self.report or {}
            if self.code:
                lines.append(safe(f"{self.phase}: {self.reason}"))
                if not report:
                    lines.append("Affected 1 run")
            if report:
                host = report["host"]
                lines.append(safe(f"{host['os']} {host['arch']}  Install {report['counts']['PASS']}/{report['planned']}"))
                tests = report.get("tests", {})
                if tests:
                    plan = self.initial["tests"]
                    lines.append(safe(f"Policy {plan['policy']}  expires {plan['expires']} UTC epoch"))
                    for level, counts in tests["counts"].items():
                        excluded = tests.get("policy_result", {}).get("excluded", 0) if level == "acceptance" else 0
                        lines.append(f"{level} {counts['PASS']}/{counts['planned']-excluded} required of {counts['planned']}")
                    if "policy_result" in tests:
                        policy, full = tests["policy_result"], tests["full_acceptance"]
                        lines.append(f"Initial exclusions {tests['confirmed_exclusions']}/{policy['excluded']}")
                        lines.append(f"Policy {policy['status']} {policy['passed']}/{policy['required']}")
                        lines.append(f"Full {full['status']} {full.get('passed','-')}/{full.get('required','-')}")
                if self.code:
                    exemptions = tests.get("policy_result", {}).get("excluded")
                    bad = [row for row in report["results"] + tests.get("cases", [])
                           if row["status"] not in ("PASS", "SKIPPED")
                           and not (exemptions and row.get("first_denial", {}) and row["phase"] == "selection"
                                    and row["first_denial"]["phase"] == "planning" and row.get("attempted") is False)]
                    lines.append(f"Affected {len(bad) or 1}")
                    lines.extend(safe(row["package"] + " " + row.get("id", "") + " " + str(row["status"]))
                                 for row in bad[:3])
            if self.verify:
                lines.append("Saved report " + stage(self.reader, self.reading)["status"])
            if visible(self.pair.logs, self.fd):
                lines.append("Logs ~/kervlo-test-logs/" + identifier)
            if self.removed:
                lines.append("Environment REMOVED")
            elif visible(self.pair.environment, self.pair.env_fd):
                lines.append("Environment ~/kervlo-test-runs/" + identifier)
            print("\n".join(lines), file=output, flush=True)
        except (Exception, KeyboardInterrupt):
            self.discard(output)
            self.warning("Summary unavailable. Inspect retained evidence.\n")

    def __exit__(self, kind, error, traceback):
        try:
            self.finish(error)
        except (Exception, KeyboardInterrupt) as failure:
            if not self.stop.published:
                self.code = 130 if self.stop.signal or isinstance(failure, KeyboardInterrupt) else 1
                self.phase = "completion"
                self.reason = "interrupted" if self.code == 130 else "mandatory evidence unavailable or changed"
            self.warning("Check retained command records before cleanup.\n")
        self.display()
        return True
