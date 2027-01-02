"""Command completion, stored evidence checks and bounded developer output."""

import contextlib
import datetime
import hashlib
import json
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import time

from build_diagnostics import redact, child_directory, exclusive_file, file_info, regular_file, save_file
import console
from dev_progress import Progress
from dev_process import ERROR, FRAME, OUTPUT
from dev_smoke import MODE, check_smoke_version, execute, expectation, fingerprint, probe_detail, rejection, validate_smoke
from engine import LLVM_STAGES, TOML_PROFILES
from local_report import UNBOUND, check_digest, digest, read_json, report_local
from store import identity_hash, lookup, require
from test_verdicts import (LOCAL_ID, check_registry, check_report_activity, check_run_binding, child_code_in_range,
                           copied_inputs, history_resolved,
                           observed_row, saved_digest, saved_exclusions, stopped_children)


def safe(value):
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", str(value))
    text = "".join(c if c.isprintable() else " " for c in text).replace("RUN_ID=", "RUN ID ")
    return re.sub(r"(?<!\w)Run(?=\s|$)", "Run:", text)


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


def record(fd, name, expected=UNBOUND, *, diagnostic_marker=None):
    if expected is not UNBOUND:
        check_digest(expected, name)
    with regular_file(fd, name) as stream:
        file_info(fd, name, stream)
        value = read_json(name, 16 << 20, name, fd=fd, expected=expected)
    # A diagnostic without a completion digest must match the run before
    # even its format can be attributed to this run.
    if diagnostic_marker is not None:
        require(all(wire(value[k]) == wire(diagnostic_marker[k]) for k in
                    ("schema", "kind", "run_id", "generation", "verification_mode")), "wrong diagnostic")
    # Recovery can read a surviving completion without replaying validate_result.
    if name in ("complete.json", "verify.json") and value.get("schema") == 2:
        check_smoke_version(value.get("smoke"), archived=True)
    return value


def write_record(fd, name, value):
    data = wire(value)
    save_file(fd, name, data)
    expected = digest(data)
    require(record(fd, name, expected) == value, "record readback failed")
    return expected


def check_log(fd, prefix, *, exact=False):
    check_digest(prefix, "verify.log")
    require(type(prefix["inode"]) is list and all(type(v) is int for v in prefix["inode"]), "verify.log identity")
    with regular_file(fd, "verify.log") as stream:
        file_info(fd, "verify.log", stream)
        info = os.fstat(stream.fileno())
        length = prefix["length"]
        require(type(length) is int and 0 < length <= 16 << 20 and inode(info) == prefix["inode"]
                and (not exact or info.st_size == length)
                and dict(digest(stream.read(length)), inode=inode(info)) == prefix, "verification log changed")
        file_info(fd, "verify.log", stream)
        after = os.fstat(stream.fileno())
        require(after.st_size == info.st_size and after.st_ctime_ns == info.st_ctime_ns,
                "verification log changed while reading")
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


def writer_path(relative):
    return re.fullmatch(r"(?:(?:auxiliary-[a-z][a-z0-9-]{0,47}/)?(?:results\.jsonl|logs/[a-z][a-z0-9-]{0,47}\.log)"
                        r"|tests/(?:events\.jsonl|[a-z][a-z0-9-]{0,47}/[a-z0-9-]{1,48}\.log))", relative) is not None


def present(fd, relative, expected):
    """Inspect a fixed producer path. Unbound observations are diagnostic only."""
    require(writer_path(relative)
            or (expected is UNBOUND and relative in ("run.json", "summary.json", "summary.txt",
                                                      "complete.json", "verify.json", "verify.log")),
            "unexpected evidence path")
    parts = relative.split("/")
    with contextlib.ExitStack() as handles:
        for part in parts[:-1]:
            fd = handles.enter_context(child_directory(fd, part, private=True))
        with regular_file(fd, parts[-1]) as stream:
            file_info(fd, parts[-1], stream)
            info = os.fstat(stream.fileno())
            require(expected is UNBOUND or inode(info) == expected, "replaced evidence file")
            return inode(info) + [info.st_ctime_ns, info.st_size]


def log_index(fd, created, guide=None):
    """Bind the original writer identities, including incomplete stages."""
    stamps = {}
    for relative, expected in created.items():
        require(type(expected) is list and len(expected) == 2 and all(type(n) is int for n in expected),
                "unconfirmed evidence writer")
        try:
            stamps[relative] = present(fd, relative, expected)
        except (OSError, ValueError) as error:
            if guide is None:
                raise
            guide[relative] = damage_status(error)
    require(len(stamps) == len(created), "missing or unsafe evidence")
    return identity_hash(stamps)


def damage_status(error):
    return "missing" if isinstance(error, FileNotFoundError) else "changed or unsafe"


def check_text(fd, expected):
    check_digest(expected, "summary.txt")
    with regular_file(fd, "summary.txt") as text:
        file_info(fd, "summary.txt", text)
        before = os.fstat(text.fileno())
        left = expected["length"]
        require(before.st_size == left <= 16 << 20, "summary.txt size mismatch")
        digest = hashlib.sha256()
        while left:
            block = text.read(min(left, 65536))
            require(block, "short summary.txt")
            digest.update(block)
            left -= len(block)
        after = os.fstat(text.fileno())
        file_info(fd, "summary.txt", text)
        require(after.st_size == before.st_size and after.st_ctime_ns == before.st_ctime_ns
                and dict(length=after.st_size, sha256=digest.hexdigest()) == expected, "summary.txt changed")


def check_outputs(fd, completion, exact, guide):
    """Keep independent results even when a sibling file was lost."""
    for name, key in (("verify.log", "log"), ("summary.txt", "summary_text")):
        required = completion["kind"] == "verify" if name == "verify.log" else "summary.json" in completion["originals"]
        try:
            if key not in completion or (required and completion[key] is None):
                guide[name] = "identity unverified"
                continue
            if not required:
                require(completion[key] is None and name not in os.listdir(fd), "unexpected " + name)
                guide[name] = "not created"
                continue
            if name == "verify.log":
                check_log(fd, completion[key], exact=exact)
            else:
                check_text(fd, completion[key])
            guide[name] = "verified"
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            guide[name] = damage_status(error)


def log_status(fd, name, guide):
    if guide is None:
        try:
            present(fd, name, UNBOUND)
            return "present (legacy, identity unverified)"
        except (ValueError, OSError) as error:
            return damage_status(error)
    if guide.get("complete.json") != "verified" and guide.get(name, "identity unverified") == "identity unverified":
        try:
            present(fd, name, UNBOUND)
            return "present (identity unverified)"
        except (ValueError, OSError) as error:
            return damage_status(error) + " (identity unverified)"
    return guide.get(name, "not created")


def installation_logs(run, report, created):
    """Derive eligible install files from producer rows, never from arbitrary index keys."""
    packages = {item["package"] for item in run["planned_builds"]}
    plan = run.get("tests", {})
    auxiliary = report.get("tests", {}).get("auxiliary_installs", {})
    require(set(auxiliary) <= set(plan.get("auxiliary", ())) & set(plan.get("tools", ())),
            "unexpected auxiliary installation")
    paths = set()
    for row in report["results"]:
        name = row["package"]
        if "log" in row or row["child_started"]:
            require(name in packages and re.fullmatch("[a-z][a-z0-9-]*", name)
                    and row["log"] == f"logs/{name}.log", "wrong installation log")
            paths.add(row["log"])
    for name, row in auxiliary.items():
        require(name not in packages and re.fullmatch("[a-z][a-z0-9-]*", name) and row["package"] == name,
                "wrong auxiliary identity")
        prefix = f"auxiliary-{name}/"
        event = prefix + "results.jsonl"
        # Earlier split runs registered the event writer only in the creation index.
        if event in created or "log" in row:
            require(row.get("events", "results.jsonl") == "results.jsonl", "wrong auxiliary event")
            paths.add(event)
        if "log" in row or row["child_started"]:
            require(row["log"] == f"logs/{name}.log" and event in paths, "wrong auxiliary log")
            paths.add(prefix + row["log"])
    return paths


def history_logs(report):
    """Derive fixed diagnostic paths independently for each recognizable row."""
    def rows(items):
        for row in items if type(items) is list else ():
            if (isinstance(row, dict) and isinstance(row.get("package"), str)
                    and re.fullmatch("[a-z][a-z0-9-]{0,47}", row["package"])):
                yield row

    for row in rows(report.get("results")):
        if row.get("child_started") is True or "log" in row:
            yield f"logs/{row['package']}.log"
    tests = report.get("tests")
    if not isinstance(tests, dict):
        return
    yield "tests/events.jsonl"
    for row in rows(tests.get("cases")):
        if isinstance(row.get("id"), str) and re.fullmatch("[a-z0-9-]{1,48}", row["id"]):
            yield f"tests/{row['package']}/{row['id']}.log"
    auxiliary = tests.get("auxiliary_installs")
    if type(auxiliary) is dict:
        for row in rows(list(auxiliary.values())):
            name = row["package"]
            if name in auxiliary and auxiliary[name] is row:
                yield f"auxiliary-{name}/results.jsonl"
                if row.get("child_started") is True or "log" in row:
                    yield f"auxiliary-{name}/logs/{name}.log"


def required_logs(report):
    paths = set()
    if report:
        if report["status"] == "PASS" or report["attempted"]:
            paths.add("results.jsonl")
        for row in report["results"]:
            if row["child_started"] or "log" in row:
                paths.add("logs/" + row["package"] + ".log")
        tests = report.get("tests", {})
        if tests and (report["status"] == "PASS" or any(case["status"] for case in tests["cases"])):
            paths.add("tests/events.jsonl")
        for case in tests.get("cases", []):
            if case["status"]:
                paths.add("tests/{package}/{id}.log".format(**case))
        for name, row in tests.get("auxiliary_installs", {}).items():
            if row["child_started"] or "log" in row:
                paths.add(f"auxiliary-{name}/logs/{name}.log")
            if "events" in row or "log" in row or row["child_started"]:
                paths.add(f"auxiliary-{name}/results.jsonl")
    return paths


def smoke_segment(smoke, stamp, *, archived=False):
    """Only validated public facts enter the first, independently readable JSON lines."""
    validate_smoke(smoke, archived=archived)
    arch = smoke["host"]["arch"]
    version, extra = smoke["python_version"], smoke["effective"]
    limits = dict(stdout=OUTPUT, stderr=ERROR, frame=FRAME, total_ms=600000)
    lines = [wire(dict(event="N06_START", started_ns=smoke["started_ns"], candidate=smoke["candidate"],
                       host=smoke["host"], python_version=version, request=smoke["request"], effective=extra,
                       zip_sha256=smoke["zip_sha256"], zip_verified=smoke["zip_verified"], limits=limits))]
    for group, passed in enumerate(smoke["groups"], 1):
        lines.append(wire(dict(event="N06_GROUP", group=group, passed=passed)))
        for item in smoke["calls"]:
            if item["group"] == group:
                lines.append(wire(dict(event="N06_CALL", launcher="bin/kervlo", call=item,
                                       criteria=expectation(item["index"], arch, version, extra, smoke["version"]),
                                       reason=rejection(item))))
    lines.append(wire(dict(event="N06_END", finished_ns=smoke["finished_ns"], elapsed_ms=smoke["elapsed_ms"],
                           checker=smoke["checker"], frame_received=smoke["frame_received"],
                           frame_verified=smoke["frame_verified"], copy_verified=smoke["copy_verified"],
                           recovered=smoke["recovered"], cleaned=smoke["cleaned"], rechecked=smoke["rechecked"],
                           status=smoke["status"], failure=smoke["failure"], checks_passed=smoke["checks_passed"],
                           smoke_sha256=stamp)))
    data = b"".join(lines)
    check_segment(data, smoke, stamp)
    return data


def check_segment(data, smoke, stamp):
    """Enforce field coverage independently of the writer and file digest."""
    rows = [json.loads(line) for line in data.splitlines()]
    require(len(rows) == 13 and rows[0]["event"] == "N06_START" and rows[-1]["event"] == "N06_END"
            and rows[-1]["smoke_sha256"] == stamp and
            rows[0]["limits"] == dict(stdout=16 << 20, stderr=1 << 20, frame=256 << 10, total_ms=600000),
            "incomplete N06 log")
    for key in ("started_ns", "candidate", "host", "python_version", "request", "effective", "zip_sha256", "zip_verified"):
        require(wire(rows[0][key]) == wire(smoke[key]), "missing N06 input")
    for key in ("finished_ns", "elapsed_ms", "checker", "frame_received", "frame_verified", "copy_verified",
                "recovered", "cleaned", "rechecked", "status", "failure", "checks_passed"):
        require(wire(rows[-1][key]) == wire(smoke[key]), "missing N06 outcome")
    cursor = 1
    calls = iter(smoke["calls"])
    for group, count in enumerate((1, 2, 5), 1):
        header = rows[cursor]
        require(header["event"] == "N06_GROUP" and header["group"] == group
                and header["passed"] is smoke["groups"][group - 1], "missing N06 group")
        cursor += 1
        for row in rows[cursor:cursor + count]:
            call = next(calls)
            index = call["index"]
            require(row["event"] == "N06_CALL" and row["launcher"] == "bin/kervlo"
                    and wire(row["call"]) == wire(call) and row["reason"] == rejection(call)
                    and wire(row["criteria"]) == wire(expectation(index, smoke["host"]["arch"],
                            smoke["python_version"], smoke["effective"], smoke["version"])), "incomplete N06 call")
            cursor += 1


def integrated_evidence(fd, marker, value, raw, *, archived):
    smoke = value["smoke"]
    validate_smoke(smoke, archived=archived)
    source = marker["candidate"]
    require(set(source) == {"head", "tree", "dirty"} and source["dirty"] is False
            and re.fullmatch("[a-f0-9]{40}([a-f0-9]{24})?", source["head"])
            and len(source["tree"]) == len(source["head"]) and re.fullmatch("[a-f0-9]+", source["tree"])
            and source == smoke["candidate"] == value["candidate"], "mixed candidates")
    require(value["kind"] == "verify" and value["verification_mode"] == marker["verification_mode"] == MODE
            and value["smoke_sha256"] == fingerprint(value), "smoke binding mismatch")
    first = value["first_log"]
    check_log(fd, first)
    require(first == dict(digest(smoke_segment(smoke, value["smoke_sha256"], archived=archived)), inode=value["log"]["inode"])
            and first["length"] < value["log"]["length"], "invalid first log segment")
    require(type(value["workers_recovered"]) is bool and
            (value["workers_recovered"] or value["code"] != 0), "unproven worker recovery")
    installs = value["installs"]
    count = installs["children"]
    require(type(count) is int and count >= 0 and type(installs["entered"]) is bool
            and type(installs["recovered"]) is bool and (not count or installs["entered"])
            and type(value["summary_attempted"]) is bool, "invalid install activity")
    require(type(value["handoff"].get("code")) in (type(None), int), "invalid handoff code")
    if not raw:
        require(not installs["entered"] and count == 0 and not value["summary_attempted"] and not value["created"]
                and value["failed_phase"] in ("smoke", "handoff") and not value["engine_started"]
                and not value["reader_started"], "unproven pre-publication stop")
        if smoke["status"] == "PASS":
            require(value["failed_phase"] == "handoff" and value["handoff"] == stage(value["code"], True),
                    "wrong handoff result")
        else:
            require(value["failed_phase"] == "smoke" and value["handoff"] == stage(None, False),
                    "handoff after smoke failure")
        return
    require(smoke["status"] == "PASS" and value["handoff"] == stage(0, True)
            and "run.json" in raw and value["engine_started"], "engine without smoke")
    for item in raw.values():
        require(item["verification_mode"] == MODE and item["smoke_sha256"] == value["smoke_sha256"]
                and item["source_revision"] == source and item["python"] == smoke["python"]
                and item["host"] == smoke["host"] and item["options"]["llvm_extra_target"] == smoke["request"],
                "original smoke mismatch")
    require(count <= len(raw["run.json"]["planned_builds"]), "too many installs")
    if value["code"] == 0:
        require(installs["entered"] and installs["recovered"] and count == len(raw["run.json"]["planned_builds"]),
                "incomplete successful installation")
    if "summary.json" in raw:
        rows = raw["summary.json"]["results"]
        started = [item for item in rows if item["child_started"] is True]
        require(value["summary_attempted"] and count == len(started)
                and installs["recovered"] is all(item.get("cleanup_confirmed") is True for item in started),
                "install activity mismatch")
    else:
        require(not value["summary_attempted"] and value["engine"] == stage(None, True)
                and value["reader"] == stage(None, False) and value["failed_phase"] == "engine"
                and value["code"] in (1, 130), "unproven summary absence")


def validate_stages(kind, completion, raw):
    engine, reader = completion["engine"], completion["reader"]
    for step in (engine, reader):
        number = step["code"]
        require((number is None or (type(number) is int and number in (0, 1, 130)))
                and (step["status"] != "NOT_RUN" or number is None)
                and step == stage(number, step["status"] != "NOT_RUN"), "inconsistent stage")
    require(completion["engine_started"] is (engine["status"] != "NOT_RUN")
            and completion["reader_started"] is (reader["status"] != "NOT_RUN"), "inconsistent entry flags")
    require((engine["status"] != "NOT_RUN") == ("run.json" in raw)
            and (engine["code"] is not None) == ("summary.json" in raw), "unobserved engine result")
    if engine["code"] is not None:
        require(raw["summary.json"]["status"] == engine["status"], "engine mismatch")
    code, phase = completion["code"], completion["failed_phase"]
    if kind == "build" or engine["code"] != 0:
        require(reader == stage(None, False), "unexpected reader")
    require(reader["code"] != 130 and (engine["code"] != 130 or code == 130), "invalid interruption")
    if code == 0:
        require(completion["reason"] is None and engine == stage(0, True)
                and (kind == "build" or reader == stage(0, True)), "incomplete success")
    else:
        require(isinstance(completion["reason"], str) and completion["reason"], "missing failure reason")
        if engine["status"] == "NOT_RUN":
            require(phase in (("smoke", "handoff") if completion["schema"] == 2 else ("preflight", "publication")),
                    "invalid early failure")
        elif engine["code"] == 0:
            require((kind == "verify" and phase == "reader" and (reader["code"] != 0 or code == 130))
                    or (phase == "completion" and (kind == "build" or reader == stage(0, True) or
                                                   code == 130 and reader == stage(None, False))),
                    "invalid post-engine failure")
        else:
            require(phase == "engine" or (phase == "publication" and engine["code"] is None),
                    "invalid engine failure")


RAW_FILES = ("run.json", "summary.json", "summary.txt")


def publication_detail(value):
    """Render only fixed diagnostic vocabulary, even on an unbound reread."""
    name, operation, files = value["name"], value["operation"], value["files"]
    require(name in RAW_FILES and operation in ("prepare", "open", "write", "flush", "link", "unlink",
            "close", "recheck", "checkpoint") and type(files) is dict and set(files) == set(RAW_FILES)
            and all(state in ("not created", "partial", "confirmed", "unknown") for state in files.values()),
            "invalid publication diagnostic")
    return f"Publication incomplete: {name} {operation} | " + " | ".join(
        f"{key} {files[key]}" for key in RAW_FILES)


def validate_result(fd, marker, completion, *, exact=False, guide=None, bound=None, archived=False):
    """Validate stored bindings without invoking the policy engine or current registry."""
    guide = {} if guide is None else guide
    kind = marker["kind"]
    require("publication_failure" not in completion, "incomplete raw publication")
    for key in ("schema", "generation", "kind", "run_id"):
        require(wire(completion[key]) == wire(marker[key]), "wrong completion identity")
    code = completion["code"]
    require(type(code) is int and code in (0, 1, 130)
            and completion["status"] == stage(code, True)["status"]
            and (completion["failed_phase"] is None) == (code == 0), "invalid completion")
    if kind == "verify":
        final = record(fd, "verify.json", completion["verification"])
        require(wire(final) == wire({k: v for k, v in completion.items() if k != "verification"}),
                "verify.json mismatch")
        guide["verify.json"] = "verified"
    else:
        require("verification" not in completion and completion["log"] is None, "mixed command records")
    originals = completion["originals"]
    require(type(originals) is dict and set(originals) <= {"run.json", "summary.json"}, "unknown original")
    require(completion["absent"] == {name: completion["reason"] for name in ("run.json", "summary.json")
                                     if name not in originals}, "unexplained absence")
    # Output bindings belong to the validated command record. Check them
    # before accessing either original, even for a read-only history request.
    check_outputs(fd, completion, exact, guide)
    for name in completion["absent"]:
        require(name not in os.listdir(fd), "unexpected original")
        guide[name] = "not created"
    raw = {}
    for name, stamp in originals.items():
        try:
            item = record(fd, name, stamp)
            require(type(item["schema"]) is int and item["schema"] == 1
                    and all(wire(item[key]) == wire(marker[key]) for key in ("kind", "generation", "run_id")),
                    "mixed originals")
            raw[name] = item
            guide[name] = "verified"
        except (OSError, ValueError, KeyError, TypeError) as error:
            guide[name] = damage_status(error)
    for name in originals:
        require(name in raw, name + " " + guide[name])
    validate_stages(kind, completion, raw)
    if not raw:
        require(completion["selection"] is None, "selection without a published plan")
    if marker["schema"] == 2:
        integrated_evidence(fd, marker, completion, raw, archived=archived)
    else:
        require(marker["schema"] == 1 and all({"verification_mode", "smoke_sha256", "smoke", "first_log",
                "handoff", "candidate", "installs", "summary_attempted", "workers_recovered"}.isdisjoint(item) for item in (completion, *raw.values())),
                "mixed management schema")
    if "run.json" in raw:
        run = raw["run.json"]
        check_registry(run, raw.get("summary.json", run))
        require(run["execution_fingerprint"] == saved_digest(run, raw.get("summary.json", run)),
                "wrong execution identity")
        for key in ("execution_fingerprint", "source_fingerprint"):
            require(isinstance(run[key], str) and re.fullmatch("[a-f0-9]{64}", run[key]), "invalid " + key)
        if "tests" in run:
            expected = {"functional": 1, "acceptance": 2}.get(run["tests"]["level"])
            require(type(run["tests"]["schema"]) is int and run["tests"]["schema"] == expected,
                    "invalid run.json test schema")
        selected = scope(run)
        require(wire(selected) == wire(completion["selection"]), "wrong run scope")
        if kind == "verify":
            require(selected["profile"] == LOCAL_ID and type(selected["test_schema"]) is int
                    and selected["test_schema"] == 2 and selected["level"] == "acceptance"
                    and selected["scope"] == "all", "wrong saved scope")
    if "summary.json" in raw:
        summary = raw["summary.json"]
        require(copied_inputs(run, summary), "summary.json inputs differ")
        if "tests" in run:
            for key in ("schema", "level"):
                require(wire(run["tests"][key]) == wire(summary["tests"][key]), "summary.json tests mismatch")
            if selected["test_schema"] == 2:
                check_run_binding(run, summary["tests"])
        check_report_activity(run, summary)
        if bound is not None:
            # Keep these exact originals for diagnostics if a later file check fails.
            bound.update(raw)
    created = completion["created"]
    require(type(created) is dict, "invalid log index")
    if "summary.json" in raw:
        plan = run.get("tests", {})
        planned = {(pkg, key) for pkg, key, *_ in plan.get("cases", [])}
        eligible = {"results.jsonl"}
        if plan:
            eligible.add("tests/events.jsonl")
            for row in summary["tests"]["cases"]:
                require((row["package"], row["id"]) in planned, "unplanned case log")
                path = "tests/{package}/{id}.log".format(**row)
                require(row.get("log", path) == path, "wrong case log")
                eligible.add(path)
        installed = {path for path in created if path.startswith(("logs/", "auxiliary-"))}
        require(installed == installation_logs(run, summary, created), "inconsistent installation log index")
        require(created.keys() <= eligible | installed, "unplanned evidence writer")
    elif "run.json" in raw:
        packages = {item["package"] for item in raw["run.json"]["planned_builds"]}
        require(all(re.fullmatch("[a-z][a-z0-9-]*", name) for name in packages)
                and created.keys() <= {"results.jsonl", *(f"logs/{name}.log" for name in packages)},
                "unknown early writer")
    require(all(writer_path(name) for name in created), "invalid evidence writer path")
    guide.update(dict.fromkeys(created, "identity unverified"))
    require(type(created) is dict and required_logs(raw.get("summary.json")) <= created.keys()
            and all(type(v) is list and all(type(n) is int for n in v) for v in created.values())
            and log_index(fd, created, guide) == completion["log_index"], "mandatory log evidence changed")
    guide.update(dict.fromkeys(created, "verified"))
    for name in ("verify.log", "summary.txt"):
        require(guide[name] in ("verified", "not created"), name + " " + guide[name])
    guide["complete.json"] = "verified"
    return raw


def publish_once(fd, private, name, checkpoint=None):
    """Move the closed private file atomically, with no second public link."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename, flag = libc.renameatx_np, 4  # RENAME_EXCL
    else:
        rename, flag = libc.renameat2, 1  # RENAME_NOREPLACE
    source, target = os.fsencode(private), os.fsencode(name)
    if checkpoint:
        checkpoint()
    if rename(fd, source, fd, target, flag) != 0:
        raise OSError(ctypes.get_errno(), "exclusive publication failed")


def child_outcome(row):
    started, completion, code = row.get("child_started"), row.get("completion"), row.get("exit_code")
    if started is False and completion is None and code is None:
        return "child not started"
    if started is not True:
        return "child outcome unknown"
    if completion == "user_interruption":
        return "child interrupted"
    if completion == "normal_exit" and type(code) is int and child_code_in_range(code):
        return f"child signal {-code}" if code < 0 else f"child exit {code}"
    return "no confirmed child return"


def receipt_problem(row):
    # Old installation-only successes can omit receipt_status altogether.
    return row["status"] == "PASS" and row.get("receipt_status") in ("FAIL", "INTERRUPTED")


# Only installer phases and planned adapter operations can appear in live
# output. The saved diagnostic and its historical rendering stay independent.
INSTALL_PHASES = {
    "build_planning", "runtime_planning", "build_resolution", "reuse_verification",
    "worker_preflight", "path_preflight", "build_prerequisite", "runtime_requirements",
    "preflight", "export_conflicts", "cache_setup", "input_revalidation", "build_start",
    "source_acquisition", "scratch_setup", "scratch_cleanup", "source_preparation",
    "worker_setup", "staging_validation", "staging_audit", "publication", "installed_integrity",
    "installed_audit", "store_setup", "store_revalidation", "activation_preparation",
    "runtime_revalidation", "activation",
}


def public_phase(phase, label, plan):
    if phase in INSTALL_PHASES:
        return True
    parts = label.split("/")
    if len(parts) != 4:
        return False
    package, profile, stage, operation = parts
    if package not in plan or package not in TOML_PROFILES:
        return False
    system, _, registered = TOML_PROFILES[package]
    stages = tuple(item.name for item in LLVM_STAGES) if registered == "llvm-bootstrap" else ("build",)
    if profile != (registered or system) or stage not in stages:
        return False
    if operation in ("setup", "prepare", "postprocess", "install"):
        return True
    if operation == "build":
        return system != "files" and registered != "ninja-bootstrap"
    if operation == "configure":
        return system in ("autotools", "cmake", "meson")
    return ((operation == "bootstrap" and system == "bootstrap")
            or (operation == "Configure" and registered == "openssl")
            or (operation == "curl-config" and registered == "git"))


def installation_detail(row, reason, *, live_plan=None):
    reason = failure_detail(reason)
    if receipt_problem(row):
        # A parser error may quote the private receipt, even after exit 0.
        status = "receipt " + row["receipt_status"]
        reason = f"{status} | {reason}" if live_plan is None and reason != "PASS" else status
    diagnostics = row.get("diagnostics")
    phase = diagnostics.get("failure_phase") if isinstance(diagnostics, dict) else None
    # Composite phases can end in a workspace path or command context.
    label = phase.partition(" ")[0] if isinstance(phase, str) else ""
    known = (len(label) <= 80 and re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+){0,4}", label)
             and not re.search(CREDENTIAL_DETAIL, label))
    if known and live_plan is not None:
        known = public_phase(phase, label, live_plan)
    prefix = f"{label} | " if known else ""
    return f"{prefix}{child_outcome(row)} | {reason}"


# These short CLI and history details can contain a separate credential
# argument. Omit the whole detail instead of guessing where the value ends.
CREDENTIAL_DETAIL = (r"(?i)(?:bearer|pass[-_ ]?(?:word|phrase|wd)|credential|secret|token|cookie"
                     r"|(?:api|access|private)[-_ ]?key|--(?:auth|header|user)|authorization(?! mismatch\Z)"
                     r"|(?:gl(?:pat|rt|ptt|cbt|oas|deploy)|gh[pousr]|github_pat|xox[a-z])[_-]"
                     r"|(?<![a-z0-9])(?:sk|rk|pk|npm|pypi)[_-]"
                     r"|(?:akia|asia)[a-z0-9]{16}|[a-z0-9]{20,}"
                     r"|(?<![a-z0-9])(?:basic|auth|passwd|pwd)(?![a-z0-9]))")


def log_label(name):
    # Identifiers in damaged rows and even the writer index are not trusted
    # for display. Keep the actual path for the independent identity check.
    if len(name) > 256 or not name.isprintable() or re.search(CREDENTIAL_DETAIL, name):
        return None
    return safe(name)


def failure_detail(text):
    # Even an unbound report can supply a long, unbroken string. Never
    # search it for credentials or expose a fragment by clipping it first.
    if not isinstance(text, str):
        return "Failure detail omitted (invalid type)"
    if len(text) > 1024:
        return "Failure detail omitted (too long)"
    if not text.isprintable() or re.search(CREDENTIAL_DETAIL, text):
        return "Failure detail omitted (unsafe content)"
    return safe(redact(text))[:240]


def failures(report, confirmed, uncertain, stopped, *, include_skips, live_plan=None):
    deferred = []
    tests = report.get("tests")
    tests = tests if isinstance(tests, dict) else {}
    auxiliary = tests.get("auxiliary_installs", {})
    for rows, role in ((report.get("results", []), "install"),
                       (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                       (tests.get("cases", []), "test")):
        if not isinstance(rows, list):
            continue
        usable = [item for item in rows if observed_row(item, role, stopped)]
        for row in usable:
            package = row["package"]
            if (row["status"] in ("PASS", "SKIPPED") and not row.get("runner_error")
                    and row.get("cleanup", True) is True and (role == "test" or not receipt_problem(row))):
                continue
            if row["status"] == "NOT_RUN" and not include_skips and not row.get("runner_error"):
                continue
            target = package
            path = "logs/" + package + ".log"
            if role == "test":
                target += "/" + row["id"]
                if target in confirmed:
                    continue
                if target in uncertain:
                    continue
                path = "tests/" + target + ".log"
            elif role == "auxiliary":
                path = "auxiliary-" + package + "/" + path
            reason = row.get("reason") or row.get("runner_error") or row["status"]
            if row["status"] == "RUNNING":
                reason = "UNRESOLVED (RUNNING)"
            if role != "test":
                reason = installation_detail(row, reason, live_plan=live_plan)
            # Keep the independently filtered target even when the reason
            # resembles a credential. Only this exact public denial is fixed.
            label = failure_detail(f"{role} {target}")
            if role == "test" and reason == "missing or changed authorization: case":
                detail = "missing or changed authorization: case"
            else:
                detail = failure_detail(reason)
            finding = (label + " " + detail)[:240], path
            if row["status"] == "NOT_RUN" and not row.get("runner_error"):
                deferred.append(finding)
            else:
                yield finding
    yield from deferred


def failure_lines(fd, run, report, phase, reason, *, trusted, guide, bound=False, reader_hint=False, live_plan=None):
    confirmed, resolved = None, None
    uncertain = set()
    stopped = set()
    if report:
        try:
            confirmed, uncertain = saved_exclusions(run, report)
            stopped = stopped_children(run, report)
            if trusted:
                resolved = history_resolved(run, report) and not stopped
        except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
            resolved = None  # Keep any exclusions already established for individual rows.
    # A raw pair can explain a failure without establishing a count or granting deletion.
    findings = list(failures(report, confirmed or set(), uncertain, stopped,
                             include_skips=confirmed is not None and (trusted or bound), live_plan=live_plan)) if report else []
    if not isinstance(phase, str):
        phase = None
    detail = reason or report.get("reason")
    if isinstance(detail, str) and detail:
        yield failure_detail(f"{phase or 'engine'}: {detail}")
    if resolved is None or uncertain:
        yield "Affected unknown (incomplete or inconsistent saved evidence)"
    elif not resolved:
        yield "Affected unknown (unresolved results)"
    else:
        yield f"Affected {len(findings)}"
    if uncertain:
        yield "Some initial denials could not be verified"
    for detail, path in findings[:3]:
        yield detail
    first = "verify.log" if phase == "reader" or reader_hint else findings[0][1] if findings else "summary.txt"
    if guide and guide.get("summary.txt") == "not created" and guide.get("verify.log") == "verified":
        first = "verify.log"
    for name in dict.fromkeys((first, "summary.txt")):
        status = log_status(fd, name, guide)
        if status == "not created":
            continue
        label = log_label(name)
        if label is None:
            yield "Log name withheld (" + status + ")"
        else:
            yield ("See " + label) if status == "verified" else (label + " " + status)


def policy_expiry(epoch):
    try:
        expiry = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)
        return expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return f"{epoch} UTC epoch"


class Command:
    """Latch the outcome only at the successful no-replace rename."""

    def __init__(self, pair, args, stop, compare, started, discard, plan):
        self.pair, self.args, self.stop = pair, args, stop
        self.compare, self.started, self.validate = compare, started, pair.validate
        self.discard = discard
        self.fd = pair.fd
        self.verify = args.action == "verify"
        self.integrated = pair.marker["schema"] == 2
        self.install_entered = self.summary_attempted = self.handoff = False
        self.children = []
        self.smoke = self.first = None
        self.phase = "preflight"
        self.engine_started = False
        self.engine = self.reader = self.report = self.initial = self.prefix = None
        self.reading = False
        self.originals = {}
        self.publishing = self.publication_failure = None
        self.writers = {}
        self.host_entries = {}
        self.created = {}
        self.guide = {}
        self.text_identity = None
        self.notes = ["Host and policy checked"]
        self.code = 1
        self.reason = None
        self.removed = False
        self.display_progress = Progress(started, getattr(args, "progress", None), plan)
        self.warning = self.display_progress.warning
        self.observations = {}

    def __enter__(self):
        return self

    def track(self, path, stream):
        require(self.created[path] is None, "writer registration conflict")
        self.created[path] = inode(os.fstat(stream.fileno()))

    def progress(self, text, number=None, total=None):
        self.display_progress.parent(safe(text), number, total)

    def interpreter_warning(self, build, script, interpreter):
        # Count observations by helper without echoing private receipt fields.
        key = tuple(build), script, interpreter
        self.observations[key] = self.observations.get(key, 0) + 1

    def warn(self, message):
        self.notes.append("Warning: " + message)
        self.warning(console.rows([("Warn", safe(message))], sys.stderr) + "\n")

    @contextlib.contextmanager
    def raw_writer(self, name, path):
        self.publishing = name, "open"
        closing = False
        try:
            with exclusive_file(self.fd, path) as stream:
                self.writers[name] = inode(os.fstat(stream.fileno()))
                self.publishing = name, "write"
                yield stream
                closing = True
        except (Exception, KeyboardInterrupt):
            if closing:
                self.publishing = name, "close"
            raise

    def publication_state(self, name):
        try:
            info = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
            if (not stat.S_ISREG(info.st_mode) or inode(info) != self.writers.get(name)
                    or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_nlink not in (1, 2)):
                return "unknown"
            if name in self.originals:
                record(self.fd, name, self.originals[name])
                return "confirmed"
            return "partial"
        except FileNotFoundError:
            return "unknown" if name in self.originals else "not created"
        except (OSError, ValueError):
            return "unknown"

    def begin_smoke(self, candidate):
        self.phase = "smoke"
        self.smoke = execute(candidate)
        validate_smoke(self.smoke)
        self.smoke_hash = fingerprint(dict(self.pair.marker, smoke=self.smoke))
        if self.smoke["status"] == "PASS":
            self.phase = "handoff"
        else:
            self.reason = "N06 " + self.smoke["failure"]
        self.validate()
        self.first = self.create_log(smoke_segment(self.smoke, self.smoke_hash))
        require(self.phase == "handoff", "Linux smoke failed")

    def confirm_first(self):
        check_log(self.fd, self.first, exact=True)

    def create_log(self, data):
        require(0 < len(data) <= 16 << 20, "invalid verification log length")
        with exclusive_file(self.fd, "verify.log") as stream:
            require(stream.write(data) == len(data), "short verification log")
            stream.flush()
            file_info(self.fd, "verify.log", stream)
            stamp = inode(os.fstat(stream.fileno()))
        prefix = dict(digest(data), inode=stamp)
        check_log(self.fd, prefix, exact=True)
        return prefix

    def close_log(self):
        data = ("\n".join(self.notes) + "\n").encode()
        if not self.integrated:
            self.prefix = self.create_log(data)
            return
        self.confirm_first()
        first = smoke_segment(self.smoke, self.smoke_hash)
        require(len(first) + len(data) <= 16 << 20, "verification log too large")
        flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_APPEND
        with os.fdopen(os.open("verify.log", flags, dir_fd=self.fd), "ab") as stream:
            file_info(self.fd, "verify.log", stream)
            stamp = os.fstat(stream.fileno())
            require(inode(stamp) == self.first["inode"] and stamp.st_size == len(first), "log replaced")
            self.confirm_first()
            require(stream.write(data) == len(data), "short log suffix")
            stream.flush()
        self.prefix = dict(digest(first + data), inode=self.first["inode"])
        check_log(self.fd, self.first)
        check_log(self.fd, self.prefix, exact=True)

    def append_warning(self, message):
        stamp = check_log(self.fd, self.prefix, exact=True)
        flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_APPEND
        with os.fdopen(os.open("verify.log", flags, dir_fd=self.fd), "ab") as stream:
            file_info(self.fd, "verify.log", stream)
            current = os.fstat(stream.fileno())
            self.pair.validate(logs_only=True)
            require(os.path.samestat(stamp, current) and current.st_size == stamp.st_size
                    and current.st_ctime_ns == stamp.st_ctime_ns, "log replaced")
            stream.write(("Warning: " + message + "\n").encode())

    def review(self):
        self.phase = "reader"
        self.progress("Reading saved evidence", 1, 1)
        self.stop.check()
        if not self.integrated:
            self.compare()
        self.validate()
        if self.integrated:
            self.confirm_first()
            self.boundary()
        self.reading = True
        review = report_local(self.fd, invocation=(self.pair.logs.name, self.pair.generation, self.originals),
                                   emit=self.notes.append)
        self.reader = review.code
        self.reason = review.reason
        require(review.status == stage(self.reader, True)["status"] and (review.reason is None) == (self.reader == 0),
                "invalid reader response")

    def before_completion(self, code):
        if self.integrated and code == 0:
            self.publication_authority()
        if {signal.SIGINT, signal.SIGTERM} & signal.sigpending():
            raise KeyboardInterrupt
        self.stop.check()

    def commit(self, code):
        if self.integrated:
            check_smoke_version(self.smoke)
        marker = self.pair.marker
        value = {key: marker[key] for key in ("schema", "generation", "kind", "run_id")}
        value.update(code=code, status=stage(code, True)["status"], reason=self.reason,
                     failed_phase=self.phase if code else None, originals=self.originals,
                     absent={name: self.reason for name in ("run.json", "summary.json") if name not in self.originals},
                     engine_started=self.engine_started, reader_started=self.reading,
                     selection=scope(self.initial) if "run.json" in self.originals else None,
                     engine=stage(self.engine, self.engine_started),
                     reader=stage(self.reader, self.reading), log=self.prefix, summary_text=self.text_identity)
        if self.publication_failure:
            # Diagnostic only. No absence claims, completion or removal authority.
            value.pop("absent")
            value.update(publication_failure=self.publication_failure, verification_mode=MODE,
                         smoke=self.smoke, smoke_sha256=self.smoke_hash, first_log=self.first)
            self.pair.validate(logs_only=True)
            write_record(self.fd, "verify.json", value)
            self.code = value["code"]
            return
        self.validate()
        value.update(created=self.created, log_index=log_index(self.fd, self.created), host_entries=self.host_entries)
        if self.integrated:
            handoff = stage(0 if self.handoff else code if self.phase == "handoff" else None,
                            self.handoff or self.phase == "handoff")
            value.update(verification_mode=MODE, candidate=marker["candidate"], smoke=self.smoke,
                         smoke_sha256=self.smoke_hash, first_log=self.first, handoff=handoff,
                         summary_attempted=self.summary_attempted,
                         installs=dict(entered=self.install_entered, children=len(self.children),
                                       recovered=all(row.get("cleanup_confirmed") is True for row in self.children)))
            if code == 0:
                self.boundary()
            # Keep the frozen N06 verdict separate from subsequent supervision.
            candidate = self.args.candidate
            with contextlib.suppress(Exception, KeyboardInterrupt):
                candidate.check_idle()
            value["workers_recovered"] = candidate.recovered
            require(code or candidate.recovered, "worker recovery unconfirmed")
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
            originals = validate_result(self.fd, marker, record(self.fd, private, expected), exact=True, guide=self.guide)
            # Use the validated wire representation for immediate diagnostics
            # as well as history. In-memory receipts can contain tuples.
            if "summary.json" in originals:
                self.report = originals["summary.json"]
            current = os.stat(private, dir_fd=self.fd, follow_symlinks=False)
            require(os.path.samestat(stamp, current) and stamp.st_ctime_ns == current.st_ctime_ns,
                    "completion changed")
            if code == 0 and self.integrated:
                self.boundary()
                self.validate()
                self.pair.validate()
                validate_result(self.fd, marker, record(self.fd, private, expected), exact=True)
                current = os.stat(private, dir_fd=self.fd, follow_symlinks=False)
                require(os.path.samestat(stamp, current) and stamp.st_ctime_ns == current.st_ctime_ns,
                        "completion replaced during final checks")
            if code != 130:
                self.stop.check()
            # Sample pending signals after the last authority check. Defer
            # delivery across rename and the corresponding in-memory commit.
            previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
            try:
                checkpoint = (lambda: self.before_completion(code)) if code != 130 else None
                publish_once(self.fd, private, "complete.json", checkpoint)
                self.stop.published = True
                self.code = code
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous)
        finally:
            if not self.stop.published and os.path.samestat(stamp, os.stat(private, dir_fd=self.fd, follow_symlinks=False)):
                os.unlink(private, dir_fd=self.fd)
        self.completion = expected

    def finish(self, error):
        if self.phase in ("smoke", "handoff"):
            self.reason = self.reason or ("handoff failed" if self.phase == "handoff" else "smoke unavailable")
        elif error is not None:
            self.reason = ("standard plan or authorization mismatch" if self.phase == "preflight" else
                           type(error).__name__ + " during " + self.phase)
        elif self.engine is not None and self.engine != 0:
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
                if isinstance(failure, KeyboardInterrupt):
                    error = failure
                self.reason = ("inputs changed or unavailable, start a new run" if not self.reading else
                               "saved evidence check failed (" + type(failure).__name__ + ")")
        if self.engine == 0 and (not self.verify or self.reader == 0):
            self.phase = "completion"
        if self.stop.signal is not None or isinstance(error, KeyboardInterrupt):
            if self.phase == "publication" and self.engine == 0:
                self.phase = "completion"
            self.reason = "interrupted"
            code = 130
        else:
            code = 1 if self.reason else 0
        if self.integrated and self.phase == "publication" and self.publishing:
            name, operation = self.publishing
            files = dict.fromkeys(RAW_FILES, "unknown")
            with contextlib.suppress(OSError, ValueError):
                self.pair.validate(logs_only=True)
                files = {key: self.publication_state(key) for key in RAW_FILES}
            self.publication_failure = dict(name=name, operation=operation, files=files)
            self.reason = "interrupted during raw publication" if code == 130 else "raw publication failed"
            self.notes.append(publication_detail(self.publication_failure))
        if self.verify:
            self.notes.extend([f"Engine: {stage(self.engine, self.engine_started)}", f"Reader: {stage(self.reader, self.reading)}",
                               self.reason or "Ready for completion"])
            self.close_log()
        try:
            self.commit(code)
        except (Exception, KeyboardInterrupt) as failure:
            if (not self.integrated or code or self.stop.published or self.phase != "completion"
                    or "verify.json" in os.listdir(self.fd)):
                raise
            code = 130 if self.stop.signal or isinstance(failure, KeyboardInterrupt) else 1
            self.reason = "interrupted" if code == 130 else "final input or publication check failed"
            self.commit(code)
        if code == 0 and self.verify and not self.integrated and self.args.clean_on_success:
            self.cleanup()

    def cleanup(self):
        from dev_runs import automatic_clean, remainder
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
            message = "Optional cleanup incomplete. " + remainder(self.pair, "clean")
            self.warn(message)
            with contextlib.suppress(Exception, KeyboardInterrupt):
                self.pair.validate(logs_only=True)
                require(visible(self.pair.logs, self.fd), "log path replaced")
                self.append_warning(message)

    def diagnostic_guide(self):
        if self.stop.published:
            return self.guide
        # A closed prefix can guide inspection even if final publication failed.
        guide = {}
        if self.verify and (self.prefix or self.first):
            with contextlib.suppress(OSError, ValueError):
                self.pair.validate(logs_only=True)
                check_log(self.fd, self.prefix or self.first, exact=True)
                guide["verify.log"] = "verified"
                if "summary.txt" not in os.listdir(self.fd):
                    guide["summary.txt"] = "not created"
        return guide

    def summary(self, report, identifier, output):
        w = console.width(output) or 80
        clock = console.elapsed(time.monotonic() - self.started)
        tests = report.get("tests", {})
        policy = tests.get("policy_result")
        label = "Interrupted" if self.code == 130 else "Failed" if self.code else "Pass"
        action = "dev " + self.args.action
        if policy and not self.code:
            action += " (policy)"
        items = [(label, action + ("   " + clock if w >= 45 else ""))]
        if w < 45:
            items.append(("Elapsed", clock))
        if self.code:
            items.append(("Phase", self.phase))
            if self.integrated:
                items.append(("Children", f"{len(self.children)}   Install entered {self.install_entered}"))
        if self.integrated and self.smoke:
            smoke = self.smoke
            host = "Linux " + smoke["host"]["arch"]
            if w >= 43:
                items.append(("Host", host + "   Python " + smoke["python_version"]))
            else:
                items.extend([("Host", host), ("Python", smoke["python_version"])])
            items.append(("Policy", LOCAL_ID))
            if self.initial:
                items.append(("Expires", policy_expiry(self.initial["tests"]["expires"])))
            source = smoke["candidate"]
            git = "Git " + source["head"][:9]
            tree = source["tree"][:9] + ("  " if w == 40 else "   ") + "CLEAN at entry"
            if w >= 64:
                items.append(("Candidate", git + "   Tree " + tree))
            else:
                items.extend([("Candidate", git), ("Tree", tree)])
            checks = sum(item["result"] == "PASS" for item in smoke["calls"])
            items.append(("N06", f"{smoke['status']}   {sum(smoke['groups'])}/3 groups   {checks}/8"
                          + (" checks" if w >= 45 else "")))
        elif report:
            items.append(("Host", "{os} {arch}".format(**report["host"])))
        if report and not self.publication_failure:
            items.append(("Install", f"{report['counts']['PASS']}/{report['planned']}"))
            if tests:
                if not self.integrated:
                    plan = self.initial["tests"]
                    items.extend([("Policy", plan["policy"]), ("Expires", policy_expiry(plan["expires"]))])
                for level, counts in tests["counts"].items():
                    excluded = policy["excluded"] if policy and level == "acceptance" else 0
                    items.append((level.capitalize(), f"{counts['PASS']}/{counts['planned']-excluded} required "
                                  f"of {counts['planned']}"))
                if policy:
                    full = tests["full_acceptance"]
                    items.append(("N07", "{status}   {passed}/{required} required".format(**policy)))
                    items.append(("Full", f"{full['status']}   {full.get('passed','-')}/{full.get('required','-')}",
                                  full["status"]))
        if self.verify:
            status = stage(self.reader, self.reading)["status"]
            if status == "PASS":
                status += "   Saved report verified" if w >= 43 else "   Verified"
            items.append(("Report", status))
        if self.integrated and not self.code:
            items.append(("Post-clean", "PENDING", "PENDING"))
        if visible(self.pair.logs, self.fd):
            items.append(("Logs", f"~/{self.pair.logs.parent.name}/{identifier}"))
        if self.removed:
            items.append(("Environment", "REMOVED"))
        elif visible(self.pair.environment, self.pair.env_fd):
            items.append(("Environment", f"~/{self.pair.environment.parent.name}/{identifier}"))
        return console.rows(items, output, summary=self.integrated)

    def display(self):
        output = sys.stdout
        try:
            for (build, _, _), count in self.observations.items():
                package = build[0] if build[0] in self.display_progress.plan else "a helper"
                self.warning(console.rows([("Warn", f"Optional interpreter unavailable for {package}")], sys.stderr) + "\n")
                if count > 1:
                    self.warning(f"  {count - 1} additional observations\n")
            if self.publication_failure:
                self.warning(publication_detail(self.publication_failure) + "\n")
            if output is None:
                raise OSError("standard output unavailable")
            identifier = self.pair.logs.name
            report = self.report or {}
            if self.code:
                run = {key: value for key, value in (self.initial or {}).items() if key != "host_diagnostics"}
                for line in failure_lines(self.fd, run, report, self.phase, self.reason,
                                          trusted=self.stop.published, guide=self.diagnostic_guide(),
                                          live_plan=self.display_progress.plan):
                    self.warning(console.rows([("Error", safe(line))], sys.stderr) + "\n")
                if self.integrated and self.smoke and self.phase == "smoke":
                    for item in self.smoke["calls"]:
                        if item["result"] in ("FAIL", "BLOCKED"):
                            self.warning(probe_detail(item, self.smoke) + "\n")
            self.display_progress.finish()
            first = (console.heading("Run") + " " if self.display_progress.stdout_tty else "RUN_ID=")
            print(first + identifier, file=output, flush=True)
            text = self.summary(report, identifier, output)
            print(text, file=output, flush=True)
        except (Exception, KeyboardInterrupt):
            self.discard(output)
            self.warning(console.rows([("Warn", "Summary unavailable"), None, ("Next", "Inspect retained evidence.")], sys.stderr) + "\n")
        finally:
            self.display_progress.sink.close()

    def __exit__(self, kind, error, traceback):
        try:
            self.finish(error)
        except (Exception, KeyboardInterrupt) as failure:
            if not self.stop.published:
                self.code = 130 if self.stop.signal or isinstance(failure, KeyboardInterrupt) else 1
                if self.phase not in ("smoke", "handoff", "publication"):
                    self.phase = "completion"
                self.reason = self.reason or ("interrupted" if self.code == 130 else "mandatory evidence unavailable or changed")
            self.warning("Check retained command records before cleanup. Start a new run after input changes.\n")
        self.display()
        return True
