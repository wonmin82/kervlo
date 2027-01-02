"""Run regular installs sequentially in a private test HOME."""

import contextlib
import datetime
import hashlib
import json
import os
import secrets
import selectors
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from audit import interpreter_warnings, parent_audit_warnings
from build_diagnostics import FD_KEY, diagnostic_result, exclusive_file, file_info, json_payload, redact, regular_file, save_file
import console
import events
from dev_progress import Sink
from dev_records import Command, inode, installation_detail, receipt_problem, record, revision, safe
from dev_runs import new_run, signature
from local_report import digest
from test_verdicts import INSTALL_STATES as STATES, check_planning, registry_identity, standard_plan
from host_tools import SYSTEM_PATH
from source import AUDIT_METER, audit_checkpoint
from test_install import CHANNEL, compare_inputs, delivery, failed_counts, observe_confirmation, read_installation, receipt, snapshot
from test_verdicts import check_build_counts, confirmed_labels, execution_digest, install_flags, verdicts, verify_evidence, verify_plan
from test_runner import Denied, describe, remember_failure, run_tests
from store import (GENERATION, MARKER, cache_snapshot, directory, identity_hash, lookup, observed_entry,
                   opened_directory, require, same_directory, store_snapshot)


RUN_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
ATTEMPT_ERRORS = (KeyboardInterrupt, *RUN_ERRORS)
OUTPUT_GRACE = 2
CLEANUP_GRACE = 20
CHUNK_SIZE = 64 * 1024
CHILD_KEYS = ("KERVLO_RUST_PATH", "KERVLO_RUST_TOOLCHAIN", "RUSTUP_HOME", "RUSTUP_TOOLCHAIN",
              "KERVLO_JOBS", "KERVLO_LINK_JOBS", "KERVLO_LLVM_EXTRA_TARGET")


def timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def elapsed(start):
    return round(time.monotonic() - start, 3)


def json_line(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")


def remove_own_file(fd, name, stream):
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    require(os.path.samestat(info, os.fstat(stream.fileno())), f"test report path changed: {name}")
    os.unlink(name, dir_fd=fd)


def publish_reports(fd, files, validate, checkpoint, command, *, retain=False):
    staged = []
    published = []
    with contextlib.ExitStack() as stack:
        try:
            for name, payload in files.items():
                command.publishing = name, "checkpoint"
                checkpoint()
                command.publishing = name, "recheck"
                validate()
                temporary = "." + name + "." + secrets.token_hex(6)
                stream = stack.enter_context(command.raw_writer(name, temporary))
                staged.append((name, temporary, stream))
                require(stream.write(payload) == len(payload), "short report write")
                command.publishing = name, "flush"
                stream.flush()
            for name, temporary, stream in staged:
                command.publishing = name, "checkpoint"
                checkpoint()
                command.publishing = name, "recheck"
                validate()
                file_info(fd, temporary, stream)
                command.publishing = name, "link"
                os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                published.append((name, stream))
            for name, temporary, stream in staged:
                command.publishing = name, "unlink"
                remove_own_file(fd, temporary, stream)
                command.publishing = name, "recheck"
                file_info(fd, name, stream)
            validate()
            for name, writer in published:
                command.publishing = name, "recheck"
                with regular_file(fd, name, os.fstat(writer.fileno())) as reader:
                    file_info(fd, name, reader)
                    expected = files[name]
                    require(reader.read(len(expected) + 1) == expected, f"published report changed: {name}")
            command.publishing = name, "checkpoint"
            # Raw publication is separate from command completion.
            checkpoint()
        except ATTEMPT_ERRORS as error:
            if retain:
                raise
            failures = []
            for name, stream in [*published, *((tmp, stream) for _, tmp, stream in staged)]:
                try:
                    remove_own_file(fd, name, stream)
                except RUN_ERRORS as failure:
                    failures.append(str(failure))
            if failures:
                detail = str(error) or "user interruption"
                raise RuntimeError(f"{detail}; report cleanup incomplete: {', '.join(failures)}") from error
            raise


class Interruption:
    def __init__(self):
        self.signal = None
        self.published = False

    def restore(self, signum, previous):
        # This CLI performs one command. Keep latching late signals through
        # the final interpreter warnings and stream flushes after publication.
        if not self.published:
            signal.signal(signum, previous)

    def receive(self, signum, _frame):
        if self.signal is None:
            # Do not interrupt an in-flight display write or decoder update.
            self.signal = signum

    def check(self):
        if self.signal is not None:
            raise KeyboardInterrupt

    def console(self, mirror, data, *, final=False, draining=False):
        # Already logged bytes must reach the display even if a signal
        # arrived during the read or flush. Cleanup honors the original stop.
        if not draining and not data:
            self.check()
        try:
            if data is None:
                mirror.tick()
            else:
                mirror.feed(data, final=final)
        except (OSError, OverflowError, TypeError, ValueError, KeyError):
            self.command.display_progress.sink.disable()
        if not draining:
            self.check()


def pump(selector, sink, timeout):
    for key, _ in selector.select(timeout):
        try:
            data = os.read(key.fd, CHUNK_SIZE)
        except BlockingIOError:
            continue
        except OSError:
            if not isinstance(key.data, events.Receiver):
                raise
            data = b""
        if key.data is not None:
            try:
                key.data(data)
            except RUN_ERRORS:
                selector.unregister(key.fd)
                raise
        elif data:
            sink(data)
        if not data:
            selector.unregister(key.fd)


def required_streams(selector):
    return any(not isinstance(k.data, events.Receiver) for k in selector.get_map().values())


def stop_child(child, selector, log, stop, progress):
    if child.poll() is None:
        with contextlib.suppress(ProcessLookupError):
            child.terminate()
    deadline = time.monotonic() + CLEANUP_GRACE
    exit_deadline = None
    log_error = pump_error = None

    def outcome(timeout=None):
        failures = [error for error in (pump_error, log_error, timeout) if error is not None]
        return RuntimeError("; ".join(map(str, failures))) if failures else None

    def save(data):
        nonlocal log_error
        if log_error is None:
            try:
                log.write(data)
                log.flush()
            except RUN_ERRORS as error:
                log_error = error
            else:
                stop.console(progress, data, draining=True)

    while time.monotonic() < deadline:
        if child.poll() is not None:
            if not required_streams(selector):
                return outcome()
            if exit_deadline is None:
                exit_deadline = time.monotonic() + OUTPUT_GRACE
            if time.monotonic() >= exit_deadline:
                break
        if selector.get_map():
            try:
                pump(selector, save, 0.2)
            except RUN_ERRORS as error:
                # A rejected receipt does not close the independent output pipe.
                pump_error = pump_error or error
        else:
            time.sleep(0.2)
    # The worker can have its own session. Escalation here cannot guarantee its cleanup.
    if child.poll() is None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(timeout=OUTPUT_GRACE)
    return outcome("child shutdown or output drain timed out; worker cleanup may be incomplete")


def add_runner_error(result, error):
    if not isinstance(error, KeyboardInterrupt):
        previous = result.get("runner_error")
        result["runner_error"] = f"{previous}; {error}" if previous else str(error)


def install_child(command, env, cwd, log, stop, check_paths, result, started, diagnostics_fd,
                  channel, reply, authorize=None):
    with contextlib.ExitStack() as stack, selectors.DefaultSelector() as selector:
        stop.check()
        pass_fds = ()
        if diagnostics_fd is not None:
            env = {**env, FD_KEY: str(diagnostics_fd)}
            pass_fds = (diagnostics_fd,)
        env = {**env, CHANNEL: str(channel.fileno())}
        pass_fds += (channel.fileno(),)

        def validate(*, active=None):
            check_paths(active=bool(active))
            if active is None and authorize:
                authorize()

        progress = stop.command.display_progress.child(result["package"], stop.ordinal, env["HOME"])
        pipe = events.Pipe(stack, progress, selector)
        env = {**env, **pipe.env}
        pass_fds += pipe.pass_fds
        stop.command.install_entered = True
        validate()
        stop.check()
        child = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, pass_fds=pass_fds,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        pipe.close_writer()
        start = time.monotonic()
        stop.command.children.append(result)
        result.update(status="RUNNING", child_started=True, started_at=timestamp())
        normal_exit = None
        interrupted = False
        with child.stdout as output:
            def mirror(data):
                log.write(data)
                log.flush()
                stop.console(progress, data)

            try:
                channel.close()
                os.set_blocking(output.fileno(), False)
                selector.register(output, selectors.EVENT_READ)
                selector.register(reply.channel, selectors.EVENT_READ, lambda data: reply.feed(data, log))
                started()
                exit_at = None
                next_validation = 0
                while True:
                    normal_exit = child.poll()
                    now = time.monotonic()
                    if normal_exit is not None:
                        if not selector.get_map():
                            break
                        if not required_streams(selector):
                            # Detail never extends the required pipe grace period.
                            pump(selector, mirror, 0)
                            for key in list(selector.get_map().values()):
                                key.data(b"")
                                selector.unregister(key.fd)
                            break
                        if exit_at is None:
                            exit_at = now
                        require(now - exit_at < OUTPUT_GRACE, "child exited while a descendant retained its output pipe")
                    stop.check()
                    if now >= next_validation:
                        validate(active=normal_exit is None)
                        next_validation = now + 1
                    if selector.get_map():
                        pump(selector, mirror, 0.2)
                    else:
                        time.sleep(0.2)
                    stop.console(progress, None)
                stop.console(progress, b"", final=True)
            except ATTEMPT_ERRORS as failure:
                # Poll before asking the child to stop. Its subsequent status is not an install outcome.
                normal_exit = child.poll()
                interrupted = normal_exit is None and isinstance(failure, KeyboardInterrupt)
                add_runner_error(result, failure)
                try:
                    cleanup = stop_child(child, selector, log, stop, progress)
                    if cleanup:
                        add_runner_error(result, cleanup)
                except RUN_ERRORS as error:
                    add_runner_error(result, f"child cleanup failed: {error}; worker cleanup may be incomplete")
            finally:
                result.update(exit_code=child.returncode, finished_at=timestamp(),
                              duration_seconds=elapsed(start))
                if normal_exit is not None:
                    result.update(status="PASS" if normal_exit == 0 else "FAIL", completion="normal_exit")
                elif interrupted:
                    result.update(status="INTERRUPTED", completion="user_interruption")
                else:
                    result["completion"] = "unresolved"
                stop.command.display_progress.end_child()


class TestStorePaths:
    """Check only the isolated HOME's two managed roots and their parents."""

    def __init__(self, home):
        self.home = home
        self.directories = {}
        self.markers = {}

    def observe(self, path, *, private=False):
        try:
            info = directory(path, private=private)
        except FileNotFoundError:
            require(path not in self.directories, f"test store or cache directory disappeared: {path}")
            return False
        identity = observed_entry(info)
        require(self.directories.setdefault(path, identity) == identity,
                f"test store or cache directory changed: {path}")
        return True

    def validate(self, *, active=False):
        for name, role in ((".local", "store"), (".cache", "cache")):
            parent = self.home / name
            if not self.observe(parent):
                continue
            root = parent / "kervlo"
            if not self.observe(root, private=True):
                continue
            if active and root not in self.markers:
                # The child writes the generation last. Either final flag can briefly be empty.
                flag = lookup(root / (GENERATION if role == "store" else MARKER))
                if flag is None or flag.st_size == 0:
                    continue
            snapshot = store_snapshot(parent) if role == "store" else cache_snapshot(root)
            require(snapshot[:2] == (self.directories[parent], self.directories[root]),
                    f"test {role} path changed during validation: {root}")
            stamp = snapshot[2]
            require(stamp is not None and self.markers.setdefault(root, stamp) == stamp,
                    f"test {role} marker changed: {root}")


def test_environment(home, isolated_home):
    environment = {key: os.environ[key] for key in CHILD_KEYS if key in os.environ}
    environment.update(HOME=str(isolated_home), PATH=SYSTEM_PATH, LC_ALL="C")
    environment.setdefault("RUSTUP_HOME", str(home / ".rustup"))
    return environment


class InstallLog:
    """Hash exactly what the runner writes, without retaining build output."""

    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()

    def write(self, data):
        require(self.stream.write(data) == len(data), "short install log write")
        self.digest.update(data)

    def flush(self):
        self.stream.flush()

    def fileno(self):
        return self.stream.fileno()


class Evidence:
    """Pin installation evidence independently of the mutable summary model."""

    def __init__(self, fd):
        self.fd = fd
        self.files = {}
        self.logs = {}

    def seal(self, fd, name, log, writer):
        stamp = os.fstat(log.fileno())
        require(inode(stamp) == writer, "install log writer changed")
        with regular_file(fd, name, stamp) as stream:
            file_info(fd, name, stream)
            require(hashlib.file_digest(stream, "sha256").digest() == log.digest.digest(),
                    "install log content changed")
        self.logs[name] = fd, stamp
        return writer

    def append(self, name, stream, payload, *, publication=None):
        stamp, data = self.files.setdefault(name, (os.fstat(stream.fileno()), bytearray()))
        require(os.path.samestat(stamp, os.fstat(stream.fileno())), "changed run evidence writer")
        require(stream.write(payload) == len(payload), "short evidence write")
        if publication is not None:
            publication.publishing = name, "flush"
        stream.flush()
        data.extend(payload)

    def check_files(self):
        for name, (fd, stamp) in self.logs.items():
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            require(os.path.samestat(info, stamp) and info.st_ctime_ns == stamp.st_ctime_ns
                    and info.st_mtime_ns == stamp.st_mtime_ns and info.st_size == stamp.st_size,
                    f"completed installation log changed: {name}")
        for name, (stamp, data) in self.files.items():
            with regular_file(self.fd, name, stamp) as stream:
                file_info(self.fd, name, stream)
                require(stream.read(len(data) + 1) == data, f"run evidence changed: {name}")


def record_event(events, fd, result, event, evidence, **details):
    file_info(fd, "results.jsonl", events)
    payload = json_line({"event": event, "package": result["package"], "version": result["version"], **details})
    evidence.append("results.jsonl", events, payload)


def diagnostics_status(status, warning=None):
    return {"status": status, "directory": None, "collected_files": [], "failure_phase": None,
            "warnings": [warning] if warning else []}


def validate_diagnostics(run, fd):
    path = run / "diagnostics"
    directory(path, private=True)
    require(same_directory(path, fd), f"test diagnostics directory changed: {path}")


@contextlib.contextmanager
def measured(audits, stop, phase):
    totals = audits.setdefault(phase, dict(attempts=0, completed=0, hashed_bytes=0, elapsed_ns=0))
    totals["attempts"] += 1
    started = time.monotonic_ns()

    def checkpoint(location, size):
        totals["hashed_bytes"] += size
        if stop.signal is not None:
            totals["interrupted_at"] = location
            stop.check()

    token = AUDIT_METER.set(checkpoint)
    try:
        audit_checkpoint("start")
        yield
        audit_checkpoint("completion")
        totals["completed"] += 1
    finally:
        AUDIT_METER.reset(token)
        totals["elapsed_ns"] += time.monotonic_ns() - started


def attempt(command, env, cwd, run, run_fd, logs_fd, validate, storage, events, result, package, stop, compare,
            diagnostics_fd, diagnostic_warning, evidence, request=None, authorize=None, *, audits, receipt_phase, nodes, fingerprint):
    name = result["package"] + ".log"
    log_path = "logs/" + name
    start_recorded = False
    try:
        stop.check()
        validate()
        storage.validate()
        compare()
        relative = log_path if receipt_phase == "primary_receipt" else "auxiliary-" + result["package"] + "/" + log_path
        with delivery(nodes, fingerprint) as (parent, child), exclusive_file(
                logs_fd, name, tracker=stop.command, relative=relative) as stream:
            # Keep the path pending on every exit until the original bytes are verified.
            writer = stop.command.created[relative]
            stop.command.created[relative] = None
            result.update(command=command, log=log_path)
            log = InstallLog(stream)
            stop.progress("Installing " + result["package"], *stop.ordinal)
            log.write(json_line({"package": result["package"], "version": result["version"], "command": command}))
            log.flush()

            def check_paths(*, active=False):
                validate()
                file_info(run_fd, "results.jsonl", events)
                file_info(logs_fd, name, log)
                storage.validate(active=active)

            def started():
                nonlocal start_recorded
                fields = {key: result[key] for key in ("status", "child_started", "started_at", "command", "log")}
                record_event(events, run_fd, result, "start", evidence, **fields)
                start_recorded = True
                log.write(json_line({"started_at": result["started_at"]}))
                log.flush()

            denial = None
            try:
                compare()
                if diagnostics_fd is not None:
                    try:
                        validate_diagnostics(run, diagnostics_fd)
                    except RUN_ERRORS as error:
                        diagnostic_warning = redact(str(error))[:1024]
                        diagnostics_fd = None
                install_child(command, env, cwd, log, stop, check_paths, result, started, diagnostics_fd,
                              child, parent, authorize)
            except Denied as error:
                # The last auxiliary authorization precedes Popen. Finish
                # the opened log before returning the denial to prepare_tools.
                require(receipt_phase == "auxiliary_receipt" and not result["child_started"],
                        "unexpected installation denial")
                denial = error
            except ATTEMPT_ERRORS as error:
                add_runner_error(result, error)

            if result["child_started"]:
                for check in (check_paths, compare):
                    try:
                        check()
                    except RUN_ERRORS as error:
                        add_runner_error(result, error)
                limit = (len(request.auxiliary) if receipt_phase == "auxiliary_receipt"
                         else min(stop.ordinal[0], len(stop.command.initial["planned_builds"])))
                result.update(new_builds=None, completed_builds=None)
                if result["status"] == "PASS" and not result.get("runner_error"):
                    try:
                        with measured(audits, stop, receipt_phase):
                            fields, observed = receipt(parent, storage.home, result, package, request)
                            check_build_counts(fields["new_builds"], fields["completed_builds"], limit)
                            require(receipt_phase != "auxiliary_receipt" or fields["new_builds"] > 0,
                                    "empty auxiliary installation")
                        result.update(fields, receipt_status="PASS")
                        if request is None:
                            rust = {k: v for k, v in observed["tools"].items() if k in ("cargo", "rustc")}
                            observed = {k: observed[k] for k in ("build_id", "jobs", "link_jobs")}
                            observed["rust"] = rust
                        result["installed_provenance"] = observed
                    except KeyboardInterrupt:
                        result["receipt_status"] = "INTERRUPTED"
                        if stop.signal is None:
                            add_runner_error(result, "unexpected receipt interruption")
                    except RUN_ERRORS as error:
                        result["receipt_status"] = "FAIL"
                        add_runner_error(result, error)
                elif result["status"] != "PASS":
                    try:
                        failed_counts(parent, result, limit)
                        if not result["cleanup_confirmed"]:
                            add_runner_error(result, "child worker cleanup unconfirmed")
                        if result["integrity_failed"]:
                            add_runner_error(result, "child observed changed or inaccessible inputs")
                    except RUN_ERRORS:
                        result["counts_error"] = "child build counts unavailable"
                        add_runner_error(result, "cannot establish child input integrity or worker cleanup")
                if "cleanup_confirmed" not in result:
                    observe_confirmation(parent, result, package, limit, receipt_phase == "auxiliary_receipt")

            if result["child_started"] and result["status"] != "PASS":
                try:
                    if diagnostics_fd is None:
                        result["diagnostics"] = diagnostics_status("unavailable", diagnostic_warning)
                    else:
                        validate_diagnostics(run, diagnostics_fd)
                        code = result.get("exit_code")
                        interrupted = result["completion"] != "normal_exit" or code == 130 or (code is not None and code < 0)
                        result["diagnostics"] = diagnostic_result(diagnostics_fd, result["package"], signature=signature,
                                                                  interrupted=interrupted)
                        validate_diagnostics(run, diagnostics_fd)
                except RUN_ERRORS as error:
                    result["diagnostics"] = diagnostics_status("failed", redact(str(error))[:1024])

            validate()
            file_info(logs_fd, name, log)
            log.write(b"\n" + json_line(result))
            log.flush()
            stop.command.created[relative] = evidence.seal(logs_fd, name, log, writer)
            if start_recorded:
                details = {key: value for key, value in result.items() if key not in ("package", "version")}
                record_event(events, run_fd, result, "finish", evidence, **details)
            if result.get("receipt_status") == "FAIL":
                stop.command.warning(console.screen("Checking " + result["package"], [
                    ("Child", "Install process exited with 0"),
                    ("Receipt", "FAIL   Installation receipt could not be verified")], sys.stderr))
            elif result.get("runner_error"):
                stop.command.warning("Installation runner failed\n")
            else:
                stop.progress(result["package"] + " " + result["status"])
        if denial is not None:
            raise denial
    except ATTEMPT_ERRORS as error:
        add_runner_error(result, error)
    if result["diagnostics"]["status"] in ("failed", "unavailable", "partial"):
        stop.command.warn("Incomplete failure diagnostics for " + result["package"])
    return result.get("runner_error")


def report_model(initial, results, started, runner_error, signum, tests):
    counts = {status: sum(result["status"] == status for result in results) for status in STATES}
    interruption = signal.Signals(signum).name if signum is not None else None
    status = "INTERRUPTED" if signum is not None else "FAIL" if runner_error or (
        counts["PASS"] + counts["SKIPPED"] != len(results)
    ) else "PASS"
    reason = runner_error or (f"received signal {interruption}" if interruption else None)
    report = {**initial, "status": status, "reason": reason, "runner_error": runner_error,
              "interruption": interruption, "finished_at": timestamp(), "duration_seconds": elapsed(started),
              "counts": counts, "planned": len(results) - counts["SKIPPED"],
              "attempted": sum(result["child_started"] for result in results),
              "failed_logs": [result["log"] for result in results if result["status"] == "FAIL"],
              "results": results}
    if tests is None:
        return report
    report["tests"] = dict(tests)
    if initial["tests"]["level"] == "acceptance":
        # Use the wire representation for tuples in grants, plans and receipts.
        # Host diagnostics were collected only after run.json was sealed.
        run = {key: value for key, value in initial.items() if key != "host_diagnostics"}
        report["tests"]["confirmed_exclusions"] = 0
        wire = json.loads(json_line(report))
        excluded = set()
        try:
            scope = verify_plan(run, wire)
            excluded = scope.excluded
            labels = confirmed_labels(run, wire["tests"]["cases"], excluded)
            report["tests"]["confirmed_labels"] = wire["tests"]["confirmed_labels"] = sorted(labels)
            confirmed = len(labels)
            report["tests"]["confirmed_exclusions"] = confirmed
            wire["tests"]["confirmed_exclusions"] = confirmed
            computed = verify_evidence(run, wire, scope)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
            report["tests"]["evidence_error"] = str(error) if isinstance(error, ValueError) else "Malformed test evidence"
            computed = verdicts(run, tests["passed"], excluded, False)
        report["tests"].update(computed)
        success = computed["policy_result"]["status"] == "PASS"
    else:
        success = tests.get("success")
    if not success and status == "PASS":
        unmet = "policy_result" in report["tests"] and "evidence_error" not in report["tests"]
        report.update(status="FAIL", reason="required tests did not pass" if unmet else "required test evidence incomplete")
    return report


def describe_report(report):
    rows = [f"Build test {report['run_id']}: {report['status']}",
            f"Elapsed {report['duration_seconds']}s | planned {report['planned']} | attempted {report['attempted']}",
            " | ".join(f"{'UNRESOLVED (RUNNING)' if state == 'RUNNING' else state} {count}"
                       for state, count in report["counts"].items())]
    if report["runner_error"]:
        rows.append(f"Runner error: {report['runner_error']}")
    if report["interruption"]:
        rows.append(f"Interruption: {report['interruption']}")
    for result in report["results"]:
        path = f" | {result['log']}" if "log" in result else ""
        detail = result.get("runner_error") or result.get("reason")
        duration = f"{result['duration_seconds']}s" if "duration_seconds" in result else "-"
        code = result.get("exit_code") if result.get("completion") == "normal_exit" else None
        rows.append(f"{result['package']} {result['version']} | {result['status']} | {duration} "
                    f"| exit {code if code is not None else '-'}{path}")
        if detail:
            rows.append(f"  {detail}")
        if result["status"] not in ("PASS", "SKIPPED") or receipt_problem(result):
            rows.append("  " + safe(redact(installation_detail(result, result["status"]))))
        evidence = result.get("diagnostics")
        if isinstance(evidence, dict) and evidence.get("status") not in (None, "not_applicable"):
            location = f" | {evidence['directory']}" if evidence.get("directory") else ""
            rows.append(f"  Diagnostics {evidence['status']}{location}")
    if "tests" in report:
        for name, item in report["tests"].get("auxiliary_installs", {}).items():
            if item["status"] != "PASS" or item.get("runner_error") or receipt_problem(item):
                detail = installation_detail(item, item.get("runner_error") or item["status"])
                rows.append(safe(redact(f"Auxiliary {name} | {detail}"))[:240])
        rows.extend(describe(report["tests"]))
        if "policy_result" in report["tests"]:
            if "evidence_error" in report["tests"]:
                rows.append(f"Evidence: {report['tests']['evidence_error']}")
            rows.append(f"Installation {report['counts']['PASS']}/{report['planned']}")
            code = 130 if report["interruption"] else 0 if report["status"] == "PASS" else 1
            rows.append(f"Engine {report['status']} | Exit code {code}")
    return "\n".join(rows) + "\n"


def discard_failed_output(stream):
    """Prevent a buffered retry from changing the process exit at shutdown."""
    if stream is None:
        return
    try:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), stream.fileno())
    except (OSError, ValueError, KeyboardInterrupt):
        with contextlib.suppress(OSError, ValueError, KeyboardInterrupt):
            stream.close()


def report_warning(message):
    # Includes parser errors, checkout warnings and late cleanup diagnostics.
    if sys.argv[1:3] in (["dev", "build"], ["dev", "verify"]):
        with contextlib.closing(Sink()) as sink:
            sink.write(message)
        return
    stream = sys.stderr
    if stream is None:
        return
    try:
        print(message, end="", file=stream, flush=True)
    except (OSError, ValueError, KeyboardInterrupt):
        discard_failed_output(stream)


def finalize_run(run, run_fd, initial, results, started, runner_error, stop, validate, tests):
    stop.command.summary_attempted = True
    stop.command.publishing = "summary.json", "prepare"
    for retry in (False, True):
        signum = stop.signal
        report = report_model(initial, results, started, runner_error, signum, tests)
        # Diagnostics may survive a failed publish. Only closed originals bind a verdict.
        stop.command.report = report
        files = {"summary.json": json_line(report)}
        stop.command.publishing = "summary.txt", "prepare"
        files["summary.txt"] = describe_report(report).encode("utf-8", "backslashreplace")
        try:
            publish_reports(run_fd, files, validate, stop.check if signum is None else lambda: None,
                            stop.command, retain=stop.command.integrated)
        except KeyboardInterrupt:
            if stop.command.integrated or retry or stop.signal is None:
                raise
            continue
        break
    stop.command.originals["summary.json"] = digest(files["summary.json"])
    stop.command.text_identity = digest(files["summary.txt"])
    stop.command.publishing = None
    if report["interruption"]:
        return 130
    return 0 if report["status"] == "PASS" else 1


def run_engine(root, home, host, args, overrides, recipes, plan, excluded, host_details, *, stop, request=None):
    require(Path(sys.executable).is_absolute(), "dev build requires the selected absolute Python path")
    options = {"jobs": args.jobs, "link_jobs": args.link_jobs, "diagnostics": args.diagnostics,
               "requested_limits": dict(zip(("jobs", "link_jobs"), overrides)),
               "llvm_extra_target": os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")}
    if request is None:
        inputs = snapshot(root, recipes.index, plan)
        recipes.index.recheck()
    else:
        inputs = request.inputs
    planned_builds = [{"package": name, "version": item["version"]} for name, item in plan.items()]
    exclusions = [{"package": name, "reason": item["disabled"]} for name, item in excluded.items()]
    source_fingerprint = identity_hash(inputs)
    if request is None:
        execution_fingerprint = execution_digest(source_fingerprint, args.names, planned_builds, exclusions, options)
    else:
        selection = json.loads(json_line(request.selection()))
        execution_fingerprint = execution_digest(source_fingerprint, args.names, planned_builds, exclusions, options,
                                                 selection)

    def compare():
        require(inputs["engine"] == args.engine and all(args.engine.get(name) == stamp
                for name, stamp in args.loaded.items()), "engine changed, start a new run")
        if request is not None:
            request.compare(root)
        else:
            compare_inputs(root, inputs)

    flags = install_flags(options)
    if args.action == "verify":
        standard_plan(dict(tests=selection, host=host, requested_names=args.names, policy_exclusions=exclusions), plan)
        require(request.policy.now() < selection["expires"], "expired verification plan")

    candidate = getattr(args, "candidate", None)

    if candidate:
        request.policy.permissions.pin_authority()

    def boundary():
        if candidate:
            candidate.recheck(compare)
            if command_state.first and not command_state.prefix:
                command_state.confirm_first()
            require(args.prepared_target == candidate.effective and options["llvm_extra_target"] == candidate.request,
                    "LLVM inputs changed")
            standard_plan(dict(tests=selection, host=host, requested_names=args.names, policy_exclusions=exclusions), plan)
            authorize()
            require(json.loads(json_line(request.policy.selection(request.tests))) ==
                    {key: value for key, value in selection.items() if key not in ("auxiliary", "levels", "provisioning")},
                    "authorization or planned denials changed")
            candidate.check_idle()
            stop.check()

    def authorize():
        first = args.action == "verify" and not results[0]["child_started"]
        if first and not candidate:
            compare()
        current, now = request.policy.check()
        if first or candidate:
            policy = request.policy
            if first:
                require(current.expires == policy.expires and current.grants == policy.grants,
                        "initial authorization changed")
            require(now < selection["expires"] and current.equipment == policy.equipment
                    and {"/".join(key) for key in policy.permissions.blocked} == selection["denials"].keys(),
                    "standard authorization changed before installation")

    def publication_authority():
        # Observe the current policy again after all file and candidate reads.
        authorize()
        policy = request.policy
        history = policy.permissions
        limit = min((history.grant_expiry[key] for key, grant in policy.grants.items() if grant.granted),
                    default=history.host_expires)
        require(not history.lost and policy.now() < min(history.host_expires, limit, selection["expires"]),
                "authorization expired before publication")

    results = [{**item, "status": "NOT_RUN", "child_started": False,
                "diagnostics": diagnostics_status("not_applicable")} for item in planned_builds]
    results.extend({**item, "version": excluded[item["package"]]["version"],
                    "status": "SKIPPED", "child_started": False,
                    "diagnostics": diagnostics_status("not_applicable")} for item in exclusions)
    cwd = Path.cwd()
    audits = {}
    started = time.monotonic()
    runner_error = None
    with contextlib.ExitStack() as stack:
        for signum in (signal.SIGINT, signal.SIGTERM):
            stack.callback(stop.restore, signum, signal.signal(signum, stop.receive))
        stop.check()
        if candidate:
            candidate.deadline = time.monotonic() + candidate.remaining
            candidate.recheck(compare)
            candidate.remaining = candidate.deadline - time.monotonic()
            candidate.deadline = None
        else:
            compare()
        stop.check()
        with new_run(home, args.action, candidate) as pair, contextlib.ExitStack() as diagnostic_dirs:
            run, run_fd, logs_fd, validate = pair.logs, pair.fd, pair.logs_fd, pair.validate
            environment = pair.environment
            pair.diagnostics_fd = None
            display_plan = {**plan, **(request.auxiliary if request else {})}
            command_state = Command(pair, args, stop, compare, started, discard_failed_output, display_plan)
            stop.command = command_state
            stop.progress = command_state.progress
            with command_state:
                stack.enter_context(interpreter_warnings(forward=command_state.interpreter_warning))
                if candidate:
                    command_state.publication_authority = publication_authority
                    command_state.boundary = boundary
                    command_state.begin_smoke(candidate)
                    boundary()
                available = None
                try:
                    available = shutil.disk_usage(run).free
                except OSError:
                    pass
                initial = {"schema": 1, "run_id": run.name, "started_at": timestamp(), "host": host,
                           "python": sys.executable, "source_fingerprint": source_fingerprint,
                           "source_revision": candidate.revision if candidate else revision(root),
                           "entrypoint": str(root / "lib/kervlo.py"), "kind": args.action,
                           "generation": pair.generation, "registry": registry_identity(),
                           "execution_fingerprint": execution_fingerprint, "execution_version": 2, "options": options,
                           "requested_names": args.names, "planned_builds": planned_builds, "policy_exclusions": exclusions,
                           "available_bytes": available}
                if candidate:
                    initial.update(verification_mode=pair.marker["verification_mode"], smoke_sha256=command_state.smoke_hash)
                if request is not None:
                    initial["tests"] = selection
                    if request.tests.level == "acceptance":
                        # Both readings use the policy clock, including its monotonic floor.
                        start = request.policy.now()
                        initial["planning"] = dict(checked=request.policy.permissions.planned_at, start=start)
                        initial["started_at"] = datetime.datetime.fromtimestamp(
                            start, datetime.timezone.utc).isoformat(timespec="milliseconds")
                        if args.action == "build":
                            check_planning(initial)
                    run_fingerprint = identity_hash(initial)
                command_state.initial = initial
                if args.action == "verify":
                    verify_plan(initial, dict(initial, tests=dict(schema=2, level="acceptance",
                                                                 run_fingerprint=run_fingerprint)))
                    command_state.notes.append("Validated the complete ordered local plan")
                    command_state.progress(f"Policy expires {selection['expires']} UTC epoch")
                tests = None
                env = test_environment(home, environment / "home")
                storage = TestStorePaths(environment / "home")
                evidence = Evidence(run_fd)
                auxiliary_evidence = []
                journals = []

                def validate_run():
                    validate()
                    evidence.check_files()
                    for journal in journals:
                        journal.inspect_files()
                    for path, fd, logs, pins in auxiliary_evidence:
                        require(same_directory(path, fd) and same_directory(path / "logs", logs),
                                "auxiliary log directory changed")
                        pins.check_files()

                command_state.validate = validate_run
                if candidate:
                    validate_run()
                    boundary()
                    command_state.confirm_first()
                    command_state.handoff = True
                command_state.phase = "publication"
                with command_state.raw_writer("run.json", "run.json") as stream:
                    evidence.append("run.json", stream, json_line(initial), publication=command_state)
                command_state.publishing = "run.json", "recheck"
                stamp = digest(json_line(initial))
                record(run_fd, "run.json", stamp)
                evidence.check_files()
                command_state.originals["run.json"] = stamp
                command_state.publishing = None
                command_state.phase = "engine"
                command_state.engine_started = True
                if candidate:
                    boundary()
                try:
                    diagnostics_fd = None
                    diagnostic_warning = None
                    host_diagnostics = {"status": "unavailable", "path": None, "warnings": []}
                    initial["host_diagnostics"] = host_diagnostics
                    try:
                        validate()
                        path = run / "diagnostics"
                        os.mkdir(path.name, 0o700, dir_fd=run_fd)
                        diagnostics_fd = diagnostic_dirs.enter_context(opened_directory(
                            path, parent_fd=run_fd, expected=directory(path, private=True)))
                        validate_diagnostics(run, diagnostics_fd)
                        command_state.host_entries["diagnostics"] = signature(os.fstat(diagnostics_fd))
                        observed = host_details(env, stop.check)
                        stop.check()
                        validate()
                        validate_diagnostics(run, diagnostics_fd)
                        saved = save_file(diagnostics_fd, "host.json", json_payload(observed))
                        command_state.host_entries["diagnostics/host.json"] = signature(saved)
                        host_diagnostics.update(status="partial" if observed["warnings"] else "complete",
                                                path="diagnostics/host.json", warnings=observed["warnings"])
                    except RUN_ERRORS as error:
                        diagnostic_warning = redact(str(error))[:1024]
                        host_diagnostics.update(status="failed", warnings=[diagnostic_warning])
                    pair.diagnostics_fd = diagnostics_fd
                    if host_diagnostics["warnings"]:
                        command_state.warn("Host diagnostics incomplete")
                    with exclusive_file(run_fd, "results.jsonl", tracker=command_state, relative="results.jsonl") as events:
                        evidence.append("results.jsonl", events, b"")
                        for result in results[:len(plan)]:
                            stop.check()
                            stop.ordinal = (results.index(result) + 1, len(plan))
                            name = result["package"]
                            command = [sys.executable, "-E", "-s", "-S", "-B", str(root / "lib/kervlo.py"),
                                       "install", name, *flags]
                            runner_error = attempt(command, env, cwd, run, run_fd, logs_fd, validate_run, storage, events,
                                                   result, plan[name], stop, compare, diagnostics_fd, diagnostic_warning,
                                                   evidence, request, boundary if candidate and not command_state.children
                                                   else authorize if request else None,
                                                   audits=audits, receipt_phase="primary_receipt",
                                                   nodes=request.nodes if request else tuple(plan), fingerprint=source_fingerprint)
                            if runner_error or stop.signal is not None:
                                break
                    if not runner_error:
                        validate_run()
                        storage.validate()
                        compare()
                except KeyboardInterrupt:
                    pass
                except RUN_ERRORS as error:
                    runner_error = str(error)
                if candidate:
                    candidate.check_idle()
                if request is not None:
                    tests = extended(root, home, host, run, run_fd, validate_run, storage, compare, request, results,
                                     plan, flags, stop, runner_error, diagnostic_dirs, auxiliary_evidence, journals, audits, pair)
                    if request.tests.level == "acceptance":
                        tests["run_fingerprint"] = run_fingerprint
                    runner_error = runner_error or tests.get("runner_error")
                try:
                    validate_run()
                except RUN_ERRORS as error:
                    if request is not None:
                        validation_failure(tests, "run evidence", error)
                        runner_error = runner_error or tests["runner_error"]
                    else:
                        runner_error = runner_error or str(error)
                command_state.phase = "publication"
                command_state.engine = finalize_run(run, run_fd, initial, results, started, runner_error, stop,
                                                   validate if runner_error else validate_run, tests)
            return command_state.code


def validation_failure(report, stage, error):
    report["success"] = False
    reason = f"final {stage} validation failed: {type(error).__name__}"
    report["runner_error"] = remember_failure(report["runner_errors"], reason)


def extended(root, home, host, run, run_fd, validate, storage, compare, request, results,
             plan, flags, stop, runner_error, handles, auxiliary_evidence, journals, audits, pair):
    installed = {}
    prepared = {}
    auxiliary_stores = []

    def audited(home, build, phase):
        with measured(audits, stop, phase), parent_audit_warnings(stop.command.warning):
            return read_installation(home, build, host, request)

    def validate_all(*, final_report=None):
        stage = "run evidence"
        try:
            validate()
            stage = "installation store"
            storage.validate()
            stage = "source inputs"
            compare()
            stage = "auxiliary store"
            validated = set()
            for path, fd, auxiliary in auxiliary_stores:
                directory(path, private=True)
                require(same_directory(path, fd), "auxiliary workspace changed")
                if auxiliary not in validated:
                    auxiliary.validate()
                    validated.add(auxiliary)
        except RUN_ERRORS as error:
            if final_report is None:
                raise
            validation_failure(final_report, stage, error)

    def verify(item, phase):
        validate_all()
        require(audited(item.home, item.build, phase) == item,
                "verified test installation changed")

    def install_aux(name, authorize, outcome):
        require(name not in plan and name in request.tests.tools and name not in prepared,
                "unplanned or repeated auxiliary installation")
        item = request.auxiliary[name]
        result = {"package": name, "version": item["version"], "status": "NOT_RUN", "child_started": False,
                  "diagnostics": diagnostics_status("not_applicable")}
        result["inputs"] = {key: request.inputs[key] for key in ("recipes", "patches")}
        prepared[name] = result
        stop.check()
        validate_all()
        path = run / ("auxiliary-" + name)
        os.mkdir(path.name, 0o700, dir_fd=run_fd)
        fd = handles.enter_context(opened_directory(path, parent_fd=run_fd, expected=directory(path, private=True)))
        workspace = pair.environment / path.name
        os.mkdir(path.name, 0o700, dir_fd=pair.env_fd)
        work_fd = handles.enter_context(opened_directory(workspace, parent_fd=pair.env_fd,
                                                        expected=directory(workspace, private=True)))
        local = TestStorePaths(workspace / "home")
        for parent, handle, child in ((workspace, work_fd, "home"), (path, fd, "logs")):
            os.mkdir(child, 0o700, dir_fd=handle)
            child_fd = handles.enter_context(opened_directory(parent / child, parent_fd=handle,
                                                               expected=directory(parent / child, private=True)))
            auxiliary_stores.append((parent / child, child_fd, local))
        auxiliary_stores.extend(((workspace, work_fd, local), (path, fd, local)))

        pins = Evidence(fd)
        auxiliary_evidence.append((path, fd, child_fd, pins))

        def check_auxiliary():
            validate()
            storage.validate()
            for current, handle, _ in auxiliary_stores:
                require(same_directory(current, handle), "auxiliary directory replaced")

        command = [sys.executable, "-E", "-s", "-S", "-B", str(root / "lib/kervlo.py"), "install", name, *flags]
        env = test_environment(home, local.home)
        stop.ordinal = (len(prepared), len(request.tests.tools))
        with exclusive_file(fd, "results.jsonl", tracker=stop.command,
                            relative="auxiliary-" + name + "/results.jsonl") as events:
            result["events"] = "results.jsonl"
            pins.append("results.jsonl", events, b"")
            error = attempt(command, env, Path.cwd(), run, fd, child_fd, check_auxiliary, local, events,
                            result, item, stop, compare, pair.diagnostics_fd, None, pins, request, authorize,
                            audits=audits, receipt_phase="auxiliary_receipt",
                            nodes=request.nodes, fingerprint=identity_hash(request.inputs))
        if result.get("receipt_status") == "INTERRUPTED":
            outcome["interrupted_at"] = "receipt"
        if result.get("receipt_status") == "PASS":
            outcome["receipt"] = dict(build_id=result["build"][2], version=result["version"], prefix=result["prefix"])
        if error:
            outcome["failure"] = ("auxiliary worker cleanup unconfirmed" if result.get("cleanup_confirmed") is False
                                  else "auxiliary installation evidence failed")
        require(not error, error)
        stop.check()
        validate_all()
        if result["status"] != "PASS":
            return None
        try:
            return audited(local.home, result["build"], "auxiliary")
        except KeyboardInterrupt:
            outcome["interrupted_at"] = "audit"
            raise
        except Exception:
            outcome["failure"] = "auxiliary installation audit failed"
            raise

    try:
        if not runner_error:
            for row in results:
                stop.check()
                if row["status"] == "PASS" and row["package"] in (*request.tests.targets, *request.tests.tools):
                    validate_all()
                    installed[row["package"]] = audited(storage.home, row["build"], "attachment")
    except KeyboardInterrupt:
        if stop.signal is None:
            runner_error = "unexpected installation audit interruption"
    except RUN_ERRORS as error:
        runner_error = f"installation recheck failed: {error}"
    report = run_tests(run, run_fd, request.tests, request.policy, installed, tuple(plan), verify,
                       install_aux, validate_all, stop, runner_error, results, handles, journals, pair.environment, pair.env_fd)
    report["integrity_audits"] = audits
    report["auxiliary_installs"] = prepared
    validate_all(final_report=report)
    return report
