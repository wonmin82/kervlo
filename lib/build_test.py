"""Run regular installs sequentially in a private test HOME."""

import codecs
import contextlib
import datetime
import json
import os
import secrets
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

from host_tools import SYSTEM_PATH
from source import digest, engine_digests, patch_path
from store import Store, UID, directory, identity_hash, opened_directory, require, same_directory


RUN_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
ATTEMPT_ERRORS = (KeyboardInterrupt, *RUN_ERRORS)
STATES = ("NOT_RUN", "RUNNING", "PASS", "FAIL", "SKIPPED", "INTERRUPTED")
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


def source_inputs(root, plan):
    recipes = {}
    for path in sorted((root / "packages").glob("*.sh")):
        require(path.is_file() and not path.is_symlink(), f"unsafe test recipe: {path}")
        recipes[path.stem] = digest(path)
    patches = {path.relative_to(root).as_posix(): digest(path)
               for name, item in plan.items() for patch in item["patch"]
               for path in (patch_path(root, name, item["version"], patch),)}
    return {"engine": engine_digests(root), "recipes": recipes, "patches": patches}


def file_info(fd, name, stream):
    found = os.stat(name, dir_fd=fd, follow_symlinks=False)
    require(stat.S_ISREG(found.st_mode) and found.st_uid == UID and found.st_nlink == 1
            and stat.S_IMODE(found.st_mode) == 0o600 and os.path.samestat(found, os.fstat(stream.fileno())),
            f"unsafe or replaced test file: {name}")


@contextlib.contextmanager
def exclusive_file(fd, name):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_APPEND
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), "wb") as stream:
        file_info(fd, name, stream)
        yield stream


@contextlib.contextmanager
def new_run(home):
    with contextlib.ExitStack() as stack:
        home_fd = stack.enter_context(opened_directory(home))
        root = home / "kervlo-test-runs"
        try:
            os.mkdir(root.name, 0o700, dir_fd=home_fd)
        except FileExistsError:
            pass
        root_fd = stack.enter_context(opened_directory(root, parent_fd=home_fd,
                                                        expected=directory(root, private=True)))
        run = root / (datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ-")
                      + secrets.token_hex(6))
        os.mkdir(run.name, 0o700, dir_fd=root_fd)
        run_fd = stack.enter_context(opened_directory(run, parent_fd=root_fd,
                                                       expected=directory(run, private=True)))
        anchors = [(home, home_fd), (root, root_fd), (run, run_fd)]
        for name in ("home", "logs"):
            path = run / name
            os.mkdir(name, 0o700, dir_fd=run_fd)
            fd = stack.enter_context(opened_directory(path, parent_fd=run_fd,
                                                       expected=directory(path, private=True)))
            anchors.append((path, fd))

        def validate():
            for path, fd in anchors:
                directory(path, private=path != home)
                require(same_directory(path, fd), f"test directory changed: {path}")

        validate()
        yield run, run_fd, anchors[-1][1], validate


def remove_own_file(fd, name, stream):
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if os.path.samestat(info, os.fstat(stream.fileno())):
        os.unlink(name, dir_fd=fd)


def publish_reports(fd, files, validate):
    staged = []
    published = []
    with contextlib.ExitStack() as stack:
        try:
            for name, payload in files.items():
                validate()
                temporary = "." + name + "." + secrets.token_hex(6)
                stream = stack.enter_context(exclusive_file(fd, temporary))
                staged.append((name, temporary, stream))
                stream.write(payload)
                stream.flush()
            for name, temporary, stream in staged:
                validate()
                file_info(fd, temporary, stream)
                # Publish complete files atomically without replacing an existing entry.
                os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                published.append((name, stream))
        except RUN_ERRORS:
            for name, stream in published:
                remove_own_file(fd, name, stream)
            raise
        finally:
            for _, temporary, stream in staged:
                remove_own_file(fd, temporary, stream)


class Interruption:
    def __init__(self):
        self.signal = None
        self.mirroring = False

    def receive(self, signum, _frame):
        if self.signal is None:
            self.signal = signum
            if self.mirroring:
                raise KeyboardInterrupt

    def check(self):
        if self.signal is not None:
            raise KeyboardInterrupt

    def console(self, value):
        self.mirroring = True
        try:
            self.check()
            encoding = sys.stdout.encoding or "utf-8"
            print(value.encode(encoding, "backslashreplace").decode(encoding), end="", flush=True)
        finally:
            self.mirroring = False


def pump(selector, sink, timeout):
    for key, _ in selector.select(timeout):
        try:
            data = os.read(key.fd, CHUNK_SIZE)
        except BlockingIOError:
            continue
        if data:
            sink(data)
        else:
            selector.unregister(key.fd)


def stop_child(child, selector, log):
    if child.poll() is None:
        with contextlib.suppress(ProcessLookupError):
            child.terminate()
    deadline = time.monotonic() + CLEANUP_GRACE
    exit_deadline = None
    log_error = None

    def save(data):
        nonlocal log_error
        if log_error is None:
            try:
                log.write(data)
                log.flush()
            except OSError as error:
                log_error = error

    while time.monotonic() < deadline:
        if child.poll() is not None:
            if not selector.get_map():
                return log_error
            if exit_deadline is None:
                exit_deadline = time.monotonic() + OUTPUT_GRACE
            if time.monotonic() >= exit_deadline:
                break
        if selector.get_map():
            pump(selector, save, 0.2)
        else:
            time.sleep(0.2)
    # The worker can have its own session. Escalation here cannot guarantee its cleanup.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(child.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        child.wait(timeout=OUTPUT_GRACE)
    return RuntimeError("child shutdown or output drain timed out; worker cleanup may be incomplete")


def install_child(command, env, cwd, log, stop, validate):
    with selectors.DefaultSelector() as selector:
        stop.check()
        child = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        with child.stdout as output:
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            error = cleanup = None

            def mirror(data):
                log.write(data)
                log.flush()
                stop.console(decoder.decode(data))

            try:
                os.set_blocking(output.fileno(), False)
                selector.register(output, selectors.EVENT_READ)
                exit_at = None
                next_validation = 0
                while True:
                    stop.check()
                    now = time.monotonic()
                    if now >= next_validation:
                        validate()
                        next_validation = now + 1
                    if child.poll() is not None:
                        if not selector.get_map():
                            break
                        if exit_at is None:
                            exit_at = now
                        require(now - exit_at < OUTPUT_GRACE, "child exited while a descendant retained its output pipe")
                    if selector.get_map():
                        pump(selector, mirror, 0.2)
                    else:
                        time.sleep(0.2)
                stop.console(decoder.decode(b"", final=True))
            except ATTEMPT_ERRORS as failure:
                error = failure
                try:
                    cleanup = stop_child(child, selector, log)
                except RUN_ERRORS as failure:
                    cleanup = RuntimeError(f"child cleanup failed: {failure}; worker cleanup may be incomplete")
            return child.returncode, error, cleanup


def test_environment(home, isolated_home):
    environment = {key: os.environ[key] for key in CHILD_KEYS if key in os.environ}
    environment.update(HOME=str(isolated_home), PATH=SYSTEM_PATH, LC_ALL="C")
    environment.setdefault("RUSTUP_HOME", str(home / ".rustup"))
    return environment


def installed_observation(home, name, package):
    store = Store(home)
    with store.locked(False, create=False):
        candidates = [(build, record) for build, record in store.builds(name)
                      if build[1] == package["version"] and record["identity"]["recipe"] == package["digest"]]
    if len(candidates) != 1:
        return None
    build, record = candidates[0]
    provenance = record.get("provenance")
    if not provenance:
        return None
    return {"build_id": build[2], "jobs": provenance["jobs"], "link_jobs": provenance["link_jobs"],
            "rust": {key: provenance["tools"][key] for key in ("cargo", "rustc") if key in provenance["tools"]}}


def record_event(events, fd, result, event, **details):
    file_info(fd, "results.jsonl", events)
    events.write(json_line({"event": event, "package": result["package"], "version": result["version"], **details}))
    events.flush()
    result.update(details)


def attempt(command, env, cwd, run, run_fd, logs_fd, validate, events, result, package, stop, compare):
    name = result["package"] + ".log"
    path = "logs/" + name
    start = time.monotonic()
    started = timestamp()
    rc = error = cleanup = observed = None
    with exclusive_file(logs_fd, name) as log:
        record_event(events, run_fd, result, "start", status="RUNNING", log=path,
                     command=command, started_at=started)
        try:
            print(f"\n==> {result['package']} {result['version']} | {run / path}", flush=True)
            log.write(json_line({"package": result["package"], "version": result["version"],
                                 "command": command, "started_at": started}))
            log.flush()

            def check_paths():
                validate()
                file_info(run_fd, "results.jsonl", events)
                file_info(logs_fd, name, log)

            compare()
            rc, error, cleanup = install_child(command, env, cwd, log, stop, check_paths)
            check_paths()
            compare()
            if rc == 0 and error is None and stop.signal is None:
                observed = installed_observation(run / "home", result["package"], package)
        except ATTEMPT_ERRORS as failure:
            if error is None or not isinstance(error, KeyboardInterrupt):
                error = failure
        if stop.signal is not None and error is None:
            error = KeyboardInterrupt()
        status = "INTERRUPTED" if error is not None else "PASS" if rc == 0 else "FAIL"
        details = {"status": status, "exit_code": rc, "finished_at": timestamp(),
                   "duration_seconds": elapsed(start), "installed_provenance": observed}
        if error is not None:
            reason = "user interruption" if isinstance(error, KeyboardInterrupt) else str(error)
            details["reason"] = reason + (f"; {cleanup}" if cleanup else "")
        validate()
        file_info(logs_fd, name, log)
        # A logging failure leaves the start event without an asserted terminal outcome.
        log.write(b"\n" + json_line(details))
        log.flush()
        record_event(events, run_fd, result, "finish", **details)
        print(f"<== {result['package']} {status} | {run / path}", flush=True)
    return error, cleanup


def report_model(initial, results, started, reason, interrupted):
    counts = {status: sum(result["status"] == status for result in results) for status in STATES}
    status = "INTERRUPTED" if interrupted else "FAIL" if reason or (
        counts["PASS"] + counts["SKIPPED"] != len(results)
    ) else "PASS"
    return {**initial, "status": status, "reason": reason, "finished_at": timestamp(),
            "duration_seconds": elapsed(started), "counts": counts,
            "planned": len(results) - counts["SKIPPED"],
            "attempted": sum("started_at" in result for result in results),
            "failed_logs": [result["log"] for result in results if result["status"] == "FAIL"],
            "results": results}


def describe_report(report):
    rows = [f"Build test {report['run_id']}: {report['status']}",
            f"Elapsed {report['duration_seconds']}s | planned {report['planned']} | attempted {report['attempted']}",
            " | ".join(f"{state} {count}" for state, count in report["counts"].items())]
    if report["reason"]:
        rows.append(f"Reason: {report['reason']}")
    for result in report["results"]:
        path = f" | {result['log']}" if "log" in result else ""
        code = f" | exit {result['exit_code']}" if result.get("exit_code") is not None else ""
        rows.append(f"{result['package']} {result['version']} | {result['status']}{code}{path}")
    return "\n".join(rows) + "\n"


def run_build_test(root, home, host, args, overrides, recipes, plan, excluded):
    require(Path(sys.executable).is_absolute(), "build-test requires the selected absolute Python path")
    options = {"jobs": args.jobs, "link_jobs": args.link_jobs, "diagnostics": args.diagnostics,
               "requested_limits": dict(zip(("jobs", "link_jobs"), overrides)),
               "llvm_extra_target": os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")}
    inputs = source_inputs(root, plan)
    require(inputs["recipes"] == {name: item["digest"] for name, item in recipes.items()},
            "recipe catalog changed while planning the build test")
    fingerprint = identity_hash({"sources": inputs, "names": args.names,
                                 "options": {key: value for key, value in options.items() if key != "diagnostics"}})

    def compare():
        require(source_inputs(root, plan) == inputs, "test source fingerprint changed during the run")

    flags = []
    for key, value in (("--jobs", args.jobs), ("--link-jobs", args.link_jobs)):
        if value is not None:
            flags.extend((key, str(value)))
    if args.diagnostics:
        flags.append("--diagnostics")
    results = [{"package": name, "version": item["version"], "status": "NOT_RUN"} for name, item in plan.items()]
    results.extend({"package": name, "version": item["version"], "status": "SKIPPED", "reason": item["disabled"]}
                   for name, item in excluded.items())
    cwd = Path.cwd()
    stop = Interruption()
    started = time.monotonic()
    reason = None
    with contextlib.ExitStack() as stack:
        for signum in (signal.SIGINT, signal.SIGTERM):
            stack.callback(signal.signal, signum, signal.signal(signum, stop.receive))
        stop.check()
        compare()
        with new_run(home) as (run, run_fd, logs_fd, validate):
            available = None
            try:
                available = shutil.disk_usage(run).free
            except OSError:
                pass
            print(f"Build test directory: {run} | available bytes: {available if available is not None else 'unknown'}",
                  flush=True)
            initial = {"schema": 1, "run_id": run.name, "started_at": timestamp(), "host": host,
                       "python": sys.executable, "source_fingerprint": fingerprint, "source_revision": None,
                       "options": options, "requested_names": args.names, "planned_builds":
                       [{"package": name, "version": item["version"]} for name, item in plan.items()],
                       "policy_exclusions": [{"package": name, "reason": item["disabled"]}
                                             for name, item in excluded.items()],
                       "available_bytes": available}
            env = test_environment(home, run / "home")
            try:
                with exclusive_file(run_fd, "run.json") as stream:
                    stream.write(json_line(initial))
                    stream.flush()
                with exclusive_file(run_fd, "results.jsonl") as events:
                    for result in results[:len(plan)]:
                        stop.check()
                        validate()
                        compare()
                        name = result["package"]
                        command = [sys.executable, "-E", "-s", "-S", "-B", str(root / "lib/kervlo.py"),
                                   "install", name, *flags]
                        error, cleanup = attempt(command, env, cwd, run, run_fd, logs_fd, validate, events,
                                                 result, plan[name], stop, compare)
                        if error is not None:
                            reason = result.get("reason") or str(error)
                            if cleanup and str(cleanup) not in reason:
                                reason += f"; {cleanup}"
                            break
            except KeyboardInterrupt:
                reason = "user interruption"
            except RUN_ERRORS as error:
                reason = str(error)
            # Finalize the outcome before report publication. There is no active child at this point.
            interrupted = stop.signal is not None
            if interrupted and reason is None:
                reason = f"received signal {signal.Signals(stop.signal).name}"
            report = report_model(initial, results, started, reason, interrupted)
            description = describe_report(report)
            try:
                publish_reports(run_fd, {"summary.json": json_line(report),
                                         "summary.txt": description.encode("utf-8", "backslashreplace")}, validate)
            except RUN_ERRORS as error:
                print(f"kervlo: could not publish complete reports in {run}: {error}", file=sys.stderr)
                report_error = f"{reason}; report publication failed: {error}" if reason else str(error)
                failed = report_model(initial, results, started, report_error, interrupted)
                print(describe_report(failed), end="", file=sys.stderr)
                return 130 if interrupted else 1
            print(description, end="", flush=True)
            if interrupted:
                return 130
            return 0 if report["status"] == "PASS" else 1
