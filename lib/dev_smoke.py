"""Run and independently adjudicate the fixed Linux smoke probes."""

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import struct
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import console
from dev_candidate import ENV, MISSING
from dev_process import ERROR, FRAME, OUTPUT, Process
from store import identity_hash, require, unique_pairs


MODE = "with_smoke"
SMOKE_VERSION = 3
TARGETS = ("", "X86", "AArch64")
PROBES = (
    (1, ["recipe", "validate", "--all"], 0),
    (2, ["plan", "llvm", "--json"], 0),
    (2, ["plan", MISSING, "--json"], 1),
    (3, ["dev", "build", MISSING, "--al"], 2),
    (3, ["dev", "build", MISSING, "--fun"], 2),
    (3, ["dev", "build", MISSING, "--ac"], 2),
    (3, ["dev", "build", MISSING, "--all"], 2),
    (3, ["dev", "build", MISSING, "--functional", "--acceptance"], 2),
)
STAGES = [
    dict(name="stage-1", toolchain="host", destination="private"),
    dict(name="stage-2", toolchain="stage-1", destination="private"),
    dict(name="stage-3", toolchain="stage-2", destination="final"),
]
HEADER = struct.Struct("!4sI")


def decode(data):
    def invalid(_):
        raise ValueError("unexpected number")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_pairs,
                      parse_constant=invalid, parse_float=invalid)


def fingerprint(value):
    return identity_hash({key: value[key] for key in ("verification_mode", "run_id", "generation", "smoke")})


def sha(data):
    return hashlib.sha256(data).hexdigest()


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def number(value, limit):
    return type(value) is int and 0 <= value <= limit


def diagnostic(index, arch, argv):
    if index == 3:
        return f"kervlo: linux/{arch} {MISSING} (request → packages/{MISSING}.toml): missing TOML file"
    if index <= 6:
        return "kervlo: error: unrecognized arguments: " + argv[-1]
    if index == 7:
        return "kervlo dev build: error: --all cannot be combined with names"
    return "kervlo dev build: error: argument --acceptance: not allowed with argument --functional"


PLAN_ERRORS = ("JSON_INVALID", "FIELD_MISSING", "FIELD_TYPE", "PACKAGE_ORDER", "TARGET_MISSING",
               "TARGET_TYPE", "TARGET_INVALID", "OPTIONS_TYPE", "OPTIONS_MISSING")


ROOT_USAGE = (b"usage: kervlo [-h] {recipe,plan,list,doctor,check,install,upgrade,activate,deactivate,"
              b"rollback,remove,autoremove,purge,verify,clean,setup,shellenv,dev} ...")
BUILD_USAGE = (b"usage: kervlo dev build [NAME ... | --all] (default: all enabled public and private) "
               b"kervlo dev build [NAME ... | --all] [--functional | --acceptance] [options]")


def usage_bytes(index, version):
    """The checker has piped streams, C locale and no terminal width override."""
    if index >= 7:
        return BUILD_USAGE.replace(b") kervlo", b")\n       kervlo") + b"\n"
    # From 3.13 argparse wraps the whole subparser action as one unit.
    continuation = b"\n              "
    root = ROOT_USAGE.replace(b" {", continuation + b"{")
    if version.split(".")[1] in ("11", "12"):
        root = root.replace(b" ...", continuation + b"...")
    return root + b"\n"


def expected_bytes(index, arch, python):
    """N06 v3 oracle. Never import a terminal renderer here."""
    if index == 1:
        return (f"==> Recipes\n\n    Parser    Python {python}   tomllib\n"
                "    Pass      26 roots   4 targets\n").encode("ascii")
    if index == 3:
        return (f"==> Planning\n\n    Error     Recipe not found\n    Target    linux/{arch}\n"
                "    Path      packages/n06-no-such-recipe.toml\n\n    Next      kervlo list\n").encode("ascii")
    error = {4: "Unknown option --al", 5: "Unknown option --fun", 6: "Unknown option --ac",
             7: "Choose package names or --all", 8: "Choose --functional or --acceptance"}[index]
    suffix = " [--functional | --acceptance]\n              [OPTIONS]" if index == 8 else " [OPTIONS]"
    return (f"==> Command error\n\n    Error     {error}\n"
            f"    Usage     kervlo dev build [NAME ... | --all]{suffix}\n"
            "    Next      kervlo dev build --help\n").encode("ascii")


def observe(index, process, arch, argv):
    out, err = process.out.data, process.err.data
    if index == 1:
        correct = out == expected_bytes(index, arch, sys.version.split()[0])
        return dict(catalog=correct, roots=26 if correct else None, targets=4 if correct else None)
    if index == 2:
        try:
            if not out.endswith(b"\n") or out.endswith(b"\n\n"):
                return dict(error="JSON_INVALID")
            value = decode(out)
        except (ValueError, RecursionError):
            return dict(error="JSON_INVALID")
        try:
            packages = value["packages"]
            if type(packages) is not list or type(value["order"]) is not list:
                return dict(error="FIELD_TYPE")
            names = [item["name"] for item in packages]
            if not all(type(name) is str for name in names):
                return dict(error="FIELD_TYPE")
            if not (5 <= len(names) <= 26 and len(names) == len(set(names))
                    and all(re.fullmatch("[a-z][a-z0-9-]{0,47}", name) for name in names)
                    and names == value["order"] and names[-1] == "llvm"
                    and {"cmake", "ninja", "zlib", "zstd"} <= set(names[:-1])):
                return dict(error="PACKAGE_ORDER")
            llvm = packages[-1]
            if "options" not in llvm:
                return dict(error="OPTIONS_MISSING")
            if type(llvm["options"]) is not dict:
                return dict(error="OPTIONS_TYPE")
            if "extra_target" not in llvm["options"]:
                return dict(error="TARGET_MISSING")
            extra = llvm["options"]["extra_target"]
            if type(extra) is not str:
                return dict(error="TARGET_TYPE")
            if extra not in TARGETS:
                return dict(error="TARGET_INVALID")
            return dict(schema=type(value["schema"]) is int and value["schema"] == 1,
                        static=value["kind"] == "static", roots=value["roots"] == ["llvm"],
                        platform=value["platform"] == dict(os="linux", arch=arch),
                        order=True, count=len(names), extra_target=extra,
                        bootstrap=llvm["profile"] == "llvm-bootstrap" and llvm["stages"] == STAGES)
        except KeyError:
            return dict(error="FIELD_MISSING")
        except (TypeError, IndexError):
            return dict(error="FIELD_TYPE")
    return dict(diagnostic=err == expected_bytes(index, arch, sys.version.split()[0]))


def process_valid(process):
    require(set(process) == {"status", "code", "signal", "reason", "elapsed_ms", "recovered", "group", "stdout", "stderr"}
            and type(process["recovered"]) is bool and number(process["elapsed_ms"], 2**63 - 1)
            and process["reason"] in (None, "START", "IO", "RESIDUAL", "LIMIT", "TIMEOUT"), "invalid process")
    code, sig = process["code"], process["signal"]
    returned = number(code, 255) and sig is None or code is None and number(sig, 64) and sig > 0
    require((process["status"] == "RETURNED" and returned) or
            (process["status"] in ("NOT_RUN", "NO_RETURN", "UNOBSERVED") and code is None and sig is None),
            "invalid exit observation")
    require(type(process["group"]) is bool, "missing process group observation")
    status, reason = process["status"], process["reason"]
    if status in ("NOT_RUN", "UNOBSERVED"):
        require(not process["group"] and reason in (None, "START", "TIMEOUT"), "invalid unstarted process")
        if reason is None:
            require(process["elapsed_ms"] == 0 and process["recovered"] is (status == "NOT_RUN"),
                    "false recovery observation")
        else:
            require(status == "NOT_RUN", "unknown process with start evidence")
    else:
        require(reason != "START" and (process["group"] or reason == "IO")
                and (returned or not process["recovered"] and reason is not None), "invalid worker state")
    complete = process["group"] and process["recovered"] and returned and process["reason"] is None and sig is None
    for name, limit in (("stdout", OUTPUT), ("stderr", ERROR)):
        stream = process[name]
        if process["status"] in ("NOT_RUN", "UNOBSERVED"):
            require(stream is None, "unexpected stream")
            continue
        require(set(stream) == {"length", "sha256", "eof"} and type(stream["eof"]) is bool
                and number(stream["length"], limit + 1) and valid_digest(stream["sha256"])
                and (stream["length"] == 0) == (stream["sha256"] == sha(b"")), "invalid stream")
        if stream["length"] > limit:
            require(not stream["eof"] and reason == "LIMIT", "unexplained output overflow")
        if not process["group"]:
            require(not stream["length"] and not stream["eof"], "capture without private group")
        if reason is None:
            require(stream["eof"] and process["recovered"], "incomplete normal return")
        complete = complete and stream["length"] <= limit and stream["eof"]
    return complete


def exact(stream, data):
    return stream["length"] == len(data) and stream["sha256"] == sha(data)


def minimum_plan_bytes(facts, arch):
    """Smallest compact JSON consistent with the typed planning observations."""
    # Additional unique names can each be a single ASCII letter. A failed
    # comparison needs only one byte for its value and may short-circuit stages.
    names = ["cmake", "ninja", "zlib", "zstd", *"abcdefghijklmnopqrstu"[:facts["count"] - 5], "llvm"]
    packages = [dict(name=name) for name in names]
    llvm = packages[-1]
    llvm.update(options=dict(extra_target=facts["extra_target"]), profile=0)
    if facts["bootstrap"]:
        llvm.update(profile="llvm-bootstrap", stages=STAGES)
    plan = dict(schema=1 if facts["schema"] else 0, kind="static" if facts["static"] else 0,
                platform=dict(os="linux", arch=arch) if facts["platform"] else 0,
                roots=["llvm"] if facts["roots"] else 0, order=names, packages=packages)
    return len(json.dumps(plan, separators=(",", ":")).encode("ascii"))


def matches(index, facts, extra, proc, arch, version, contract=SMOKE_VERSION):
    if proc["status"] in ("NOT_RUN", "UNOBSERVED"):
        require(facts is None, "observations without a probe")
        return False
    if facts is None:
        require(proc["reason"] is not None, "missing observations")
        return False
    require(type(facts) is dict, "invalid facts")
    if index == 1:
        require(identity_hash(facts) in (identity_hash(dict(catalog=True, roots=26, targets=4)),
                                       identity_hash(dict(catalog=False, roots=None, targets=None))), "invalid counts")
        expected = f"Python {version} tomllib PASS (26 roots, 4 targets)\n".encode()
        if contract == 3:
            expected = expected_bytes(index, arch, version)
        require(facts["catalog"] is exact(proc["stdout"], expected), "catalog stream mismatch")
        return facts["catalog"]
    if index == 2:
        if "error" in facts:
            require(set(facts) == {"error"} and facts["error"] in PLAN_ERRORS, "unknown plan failure")
            return False
        flags = {"schema", "static", "roots", "platform", "order", "bootstrap"}
        require(set(facts) == flags | {"count", "extra_target"} and all(type(facts[k]) is bool for k in flags)
                and facts["order"] and number(facts["count"], 26) and facts["count"] >= 5
                and facts["extra_target"] in TARGETS, "invalid plan observation")
        require(proc["stdout"]["length"] >= minimum_plan_bytes(facts, arch), "impossible plan length")
        return all(facts[k] for k in flags) and facts["extra_target"] == extra
    require(set(facts) == {"diagnostic"} and type(facts["diagnostic"]) is bool, "invalid diagnostic")
    if contract == 3:
        require(facts["diagnostic"] is exact(proc["stderr"], expected_bytes(index, arch, version)),
                "v3 diagnostic mismatch")
        return facts["diagnostic"] and not proc["stdout"]["length"]
    expected = (diagnostic(index, arch, PROBES[index - 1][1]) + "\n").encode()
    if index == 3:
        require(facts["diagnostic"] is exact(proc["stderr"], expected), "missing-recipe stream mismatch")
    elif facts["diagnostic"]:
        minimum = len(BUILD_USAGE) if index >= 7 else len(ROOT_USAGE)
        require(proc["stderr"]["length"] >= len(expected) + minimum + 1,
                "missing usage or diagnostic")
    if index >= 4:
        require(facts["diagnostic"] is exact(proc["stderr"], usage_bytes(index, version) + expected),
                "usage or diagnostic mismatch")
    return facts["diagnostic"] and proc["stdout"]["length"] == 0


def expectation(index, arch, version, extra, contract=SMOKE_VERSION):
    if index == 1:
        return dict(python_version=version, roots=26, targets=4, catalog=True)
    if index == 2:
        return dict(schema=1, kind="static", roots=["llvm"], platform=dict(os="linux", arch=arch),
                    before_llvm=["cmake", "ninja", "zlib", "zstd"], order="unique", extra_target=extra,
                    profile="llvm-bootstrap", stages=STAGES)
    if contract == 3:
        return dict(stdout_bytes=0, usage=index > 3, diagnostic=expected_bytes(index, arch, version).decode("ascii"))
    return dict(stdout_bytes=0, usage=index > 3, diagnostic=diagnostic(index, arch, PROBES[index - 1][1]))


def rejection(item):
    result, proc = item["result"], item["process"]
    if result != "FAIL":
        return proc["reason"] or result
    if proc["reason"]:
        return proc["reason"]
    if proc["signal"]:
        return "SIGNAL"
    if proc["code"] != item["expected"]:
        return "EXIT"
    if proc["elapsed_ms"] > item["timeout_ms"]:
        return "TIMEOUT"
    if item["index"] == 2:
        facts = item["facts"]
        if "error" in facts:
            return facts["error"]
        for flag in ("schema", "static", "roots", "platform", "order", "bootstrap"):
            if not facts[flag]:
                return flag.upper() + "_MISMATCH"
        return "TARGET_MISMATCH"
    if item["index"] == 1:
        return "CATALOG"
    return "STDOUT" if proc["stdout"]["length"] else "DIAGNOSTIC"


def probe_detail(item, smoke):
    proc = item["process"]
    target = ""
    if item["index"] == 2:
        observed = (item["facts"] or {}).get("extra_target")
        target = f" | expected extra_target={smoke['effective']!r} observed={observed!r}"
    return (f"N06 check {item['index']} {item['result']} {rejection(item)} | expected {item['expected']} | "
            f"{proc['status']} exit {proc['code']} signal {proc['signal']}{target}")


def row(index, process, facts, extra, arch, version, contract=SMOKE_VERSION):
    group, argv, expected = PROBES[index - 1]
    valid = process_valid(process)
    observed = matches(index, facts, extra, process, arch, version, contract)
    if contract == 3 and valid and index <= 2 and process["stderr"]["length"]:
        observed = False
    if process["reason"] == "LIMIT":
        require(process["stdout"]["length"] > OUTPUT or process["stderr"]["length"] > ERROR,
                "unproven probe overflow")
    success = (valid and process["code"] == expected and observed and process["elapsed_ms"] <= 60000
               and (expected != 0 or process["stdout"]["length"] > 0))
    result = "PASS" if success else "FAIL"
    if process["status"] in ("NOT_RUN", "UNOBSERVED"):
        result = process["status"] if process["reason"] is None else "BLOCKED"
    # Never retain free text. Even a truncated excerpt may disclose credentials.
    return dict(index=index, group=group, argv=argv, expected=expected, timeout_ms=60000,
                process=process, facts=facts, result=result)


def skipped(extra, unknown=False):
    proc = Process().result()
    if unknown:
        proc.update(status="UNOBSERVED", recovered=False)
    return [row(index, proc, None, extra, None, None) for index in range(1, len(PROBES) + 1)]


def validate_calls(calls, extra, arch, version, contract=SMOKE_VERSION):
    require(type(calls) is list and len(calls) == 8, "incomplete smoke checks")
    stopped = False
    for index, item in enumerate(calls, 1):
        proc = item["process"]
        expected = row(index, proc, item["facts"], extra, arch, version, contract)
        require((expected["result"] == "NOT_RUN") is stopped, "unexplained probe sequence")
        if proc["reason"] or not proc["recovered"] or proc["status"] == "NOT_RUN":
            stopped = True
        require(identity_hash(item) == identity_hash(expected), "inconsistent smoke result")
    return [all(item["result"] == "PASS" for item in calls if item["group"] == group) for group in (1, 2, 3)]


def checker():
    request, arch, extra, head, tree, end, descriptor = sys.argv[1:]
    # Leave two five-second recovery windows plus ten seconds for the
    # single frame, EOF, copy verification, cleanup and parent recheck.
    deadline = float(end) - 20
    fd = int(descriptor)
    os.set_inheritable(fd, False)
    root = Path(__file__).resolve().parent.parent
    home = root.parent / "home"
    require(home.is_file() and not home.is_symlink() and extra in TARGETS, "unsafe checker context")
    calls = skipped(extra)
    for index, (_, argv, _) in enumerate(PROBES, 1):
        env = dict(ENV, HOME=str(home), KERVLO_PYTHON=sys.executable)
        if index == 2:
            env["KERVLO_LLVM_EXTRA_TARGET"] = extra
        process = Process()
        facts = None
        try:
            process.run([str(root / "bin/kervlo"), *argv], root, env,
                        min(time.monotonic() + 60, deadline), lambda: None)
            if process.started:
                facts = observe(index, process, arch, argv)
        except Exception:
            pass  # Only fixed observations and process facts leave this process.
        calls[index - 1] = row(index, process.result(), facts, extra, arch, sys.version.split()[0])
        # Process.run records a pre-spawn TIMEOUT if the shared budget expired.
        if not process.recovered or process.reason:
            break
    groups = validate_calls(calls, extra, arch, sys.version.split()[0])
    code = 0 if all(groups) else 1
    payload = json.dumps(dict(version=SMOKE_VERSION, request=request, head=head, tree=tree, arch=arch, extra=extra,
                              calls=calls, groups=groups, code=code), allow_nan=False).encode()
    frame = HEADER.pack(b"N061", len(payload)) + payload
    require(len(frame) <= FRAME, "frame overflow")
    with os.fdopen(fd, "wb") as stream:
        require(stream.write(frame) == len(frame), "short frame")
    return code


def accept_frame(proc, request, candidate):
    data = proc.control.data
    magic, size = HEADER.unpack_from(data)
    require(proc.control.eof and magic == b"N061" and HEADER.size + size == len(data) <= FRAME, "invalid frame")
    value = decode(data[HEADER.size:])
    calls = value["calls"]
    groups = validate_calls(calls, candidate.effective, candidate.host["arch"], sys.version.split()[0])
    require(all(item["result"] != "UNOBSERVED" for item in calls), "empty checker response")
    require(sum(item["process"]["elapsed_ms"] for item in calls) <= proc.elapsed, "invalid probe times")
    code = 0 if all(groups) else 1
    expected = dict(version=SMOKE_VERSION, request=request, head=candidate.head, tree=candidate.tree, arch=candidate.host["arch"],
                    extra=candidate.effective, groups=groups, calls=calls, code=code)
    require(identity_hash(value) == identity_hash(expected), "invalid checker response")
    return calls, code


def inspect_copy(candidate, work, proc, smoke):
    raw = candidate.archive(work)
    smoke["zip_sha256"] = sha(raw)
    copy = work / "source"
    smoke["failure"] = "ZIP"
    candidate.extract(raw, copy)
    smoke["zip_verified"] = True
    home = work / "home"
    home.touch(mode=0o600, exist_ok=False)
    request = secrets.token_hex(16)
    smoke["failure"] = "CHECKER"
    try:
        proc.run([sys.executable, "-I", "-S", "-B", str(copy / "lib/dev_smoke.py"),
                  request, candidate.host["arch"], candidate.effective, candidate.head, candidate.tree,
                  str(candidate.deadline)], copy, dict(ENV, HOME=str(home)), candidate.deadline,
                 candidate.checkpoint, frame=True)
    finally:
        candidate.recovered &= proc.recovered
        try:
            calls, code = accept_frame(proc, request, candidate)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, struct.error, RecursionError):
            if proc.started:
                smoke["calls"] = skipped(candidate.effective, unknown=True)
        else:
            smoke["calls"] = calls
            smoke["frame_received"] = True
            candidate.recovered &= all(item["process"]["recovered"] for item in calls)
            if (process_valid(proc.result()) and proc.returncode == code and
                    not proc.out.data and not proc.err.data):
                smoke["frame_verified"] = True
                smoke["failure"] = "PROBES" if code else None
        if candidate.recovered:
            candidate.check_source(copy)
            smoke["copy_verified"] = True


def execute(candidate):
    started = time.monotonic()
    candidate.deadline = started + candidate.remaining
    proc = Process()
    smoke = dict(version=SMOKE_VERSION, started_ns=candidate.started_ns, frame_received=False,
                 candidate=candidate.revision, host=candidate.host, python=sys.executable,
                 python_version=sys.version.split()[0], request=candidate.request, effective=candidate.effective,
                 zip_sha256=None, zip_verified=False, frame_verified=False, copy_verified=False, cleaned=False,
                 rechecked=False, calls=skipped(candidate.effective), failure="ARCHIVE")
    try:
        with candidate.workspace() as work:
            try:
                inspect_copy(candidate, work, proc, smoke)
            except (Exception, KeyboardInterrupt):
                smoke["failure"] = smoke["failure"] or "COPY"
        smoke["cleaned"] = True
    except (Exception, KeyboardInterrupt):
        smoke["failure"] = smoke["failure"] or "CLEANUP"
    try:
        candidate.check_idle()
        require(candidate.recovered, "worker recovery uncertain")
        candidate.recheck()
        smoke["rechecked"] = True
    except (Exception, KeyboardInterrupt):
        smoke["failure"] = smoke["failure"] or "CANDIDATE"
    smoke["checks_passed"] = sum(item["result"] == "PASS" for item in smoke["calls"])
    smoke["checker"] = proc.result()
    smoke["groups"] = call_groups(smoke)
    smoke["recovered"] = candidate.recovered
    smoke["elapsed_ms"] = int((600 - candidate.remaining + time.monotonic() - started) * 1000)
    smoke["finished_ns"] = time.time_ns()
    if smoke["elapsed_ms"] >= 600000:
        smoke["failure"] = smoke["failure"] or "TIMEOUT"
    candidate.deadline = None
    smoke["status"] = verdict(smoke)
    return smoke


def verdict(smoke):
    if smoke["failure"] is None:
        return "PASS"
    if (smoke["failure"] == "ARCHIVE" or
            smoke["failure"] == "ZIP" and smoke["zip_verified"] or
            smoke["failure"] == "CHECKER" and smoke["checker"]["status"] == "NOT_RUN" or
            smoke["failure"] == "PROBES" and smoke["calls"][0]["result"] == "BLOCKED"):
        return "BLOCKED"
    return "FAIL"


def call_groups(smoke):
    calls = smoke["calls"]
    if not smoke["frame_received"]:
        expected = skipped(smoke["effective"], unknown=smoke["checker"]["status"] != "NOT_RUN")
        require(identity_hash(calls) == identity_hash(expected), "probes without frame")
        return [False] * 3
    groups = validate_calls(calls, smoke["effective"], smoke["host"]["arch"], smoke["python_version"], smoke["version"])
    require(all(item["result"] != "UNOBSERVED" for item in calls),
            "unobserved checker response")
    return groups


def supported_python(version):
    # sys.version's leading word can include a prerelease and a development '+' marker.
    match = re.fullmatch(r"3\.([1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:(?:a|b|rc)[0-9]+)?\+?", version)
    return match is not None and int(match[1]) >= 11


class UnsupportedSmoke(ValueError):
    """An older or unknown contract cannot be adjudicated by this checkout."""


class InvalidSmokeVersion(ValueError):
    """The record does not identify a smoke contract."""


def check_smoke_version(smoke, *, archived=False):
    if type(smoke) is not dict or type(smoke.get("version")) is not int:
        raise InvalidSmokeVersion("invalid smoke version")
    if smoke["version"] != SMOKE_VERSION and not (archived and smoke["version"] == 2):
        raise UnsupportedSmoke("unsupported smoke version")


def validate_smoke(smoke, *, archived=False):
    check_smoke_version(smoke, archived=archived)
    arch = smoke["host"]["arch"]
    require(set(smoke) == {"version", "started_ns", "finished_ns", "frame_received", "candidate", "host", "python", "python_version", "request", "effective",
                           "zip_sha256", "zip_verified", "frame_verified", "copy_verified", "cleaned", "rechecked",
                           "calls", "failure", "groups", "checker", "recovered", "elapsed_ms", "status", "checks_passed"}
            and set(smoke["host"]) == {"os", "arch"}
            and supported_python(smoke["python_version"])
            and all(type(smoke[k]) is bool for k in ("zip_verified", "frame_received", "frame_verified", "copy_verified", "cleaned",
                                                      "rechecked", "recovered"))
            and (smoke["zip_sha256"] is None or valid_digest(smoke["zip_sha256"])), "invalid smoke fields")
    require(arch in ("x86_64", "arm64")
            and smoke["host"]["os"] == "Linux" and Path(smoke["python"]).is_absolute()
            and smoke["request"] in TARGETS and smoke["effective"] ==
            ("" if smoke["request"] == ("X86" if arch == "x86_64" else "AArch64") else smoke["request"])
            and number(smoke["elapsed_ms"], 2**63 - 1), "invalid smoke inputs")
    checker = smoke["checker"]
    valid = process_valid(checker)
    groups = call_groups(smoke)
    source = smoke["candidate"]
    require(set(source) == {"head", "tree", "dirty"} and source["dirty"] is False
            and re.fullmatch("[a-f0-9]{40}([a-f0-9]{24})?", source["head"])
            and len(source["head"]) == len(source["tree"]) and re.fullmatch("[a-f0-9]+", source["tree"])
            and all(number(smoke[key], 2**63 - 1) for key in ("started_ns", "finished_ns")),
            "invalid source or clock")
    started = checker["status"] != "NOT_RUN"
    received = smoke["frame_received"]
    verified = (received and valid and checker["code"] == (0 if all(groups) else 1)
                and not checker["stdout"]["length"] and not checker["stderr"]["length"])
    if received and checker["reason"] == "LIMIT":
        require(checker["stdout"]["length"] > OUTPUT or checker["stderr"]["length"] > ERROR,
                "complete frame cannot explain overflow")
    recovered = checker["recovered"] and (not received or all(row["process"]["recovered"] for row in smoke["calls"]))
    require(recovered or not smoke["cleaned"] and not smoke["recovered"], "unverified cleanup")
    require(smoke["status"] == verdict(smoke)
            and smoke["frame_verified"] is verified and (not received or started and checker["group"])
            and (smoke["zip_verified"] or not started and checker["reason"] is None)
            and (not smoke["zip_verified"] or valid_digest(smoke["zip_sha256"]))
            and (not smoke["copy_verified"] or smoke["zip_verified"] and recovered
                 and (started or checker["reason"] is not None))
            and (not smoke["rechecked"] or smoke["recovered"])
            and sum(row["process"]["elapsed_ms"] for row in smoke["calls"]) <= checker["elapsed_ms"]
            and checker["elapsed_ms"] <= smoke["elapsed_ms"], "inconsistent supervision")
    failure = ("ARCHIVE" if smoke["zip_sha256"] is None else
               "ZIP" if not smoke["zip_verified"] or checker["status"] == "NOT_RUN" and checker["reason"] is None else
               "CHECKER" if not verified else "PROBES" if not all(groups) else
               "COPY" if not smoke["copy_verified"] else "CLEANUP" if not smoke["cleaned"] else
               "CANDIDATE" if not smoke["rechecked"] else "TIMEOUT" if smoke["elapsed_ms"] >= 600000 else None)
    require(smoke["failure"] == failure, "inconsistent smoke phase")
    require(number(smoke["checks_passed"], 8)
            and smoke["checks_passed"] == sum(item["result"] == "PASS" for item in smoke["calls"])
            and identity_hash(groups) == identity_hash(smoke["groups"]) and checker["status"] != "UNOBSERVED"
            and smoke["failure"] in (None, "ARCHIVE", "ZIP", "CHECKER", "PROBES", "COPY", "CLEANUP",
                                     "CANDIDATE", "TIMEOUT"), "invalid smoke evidence")
    if smoke["failure"] is None:
        require(smoke["status"] == "PASS" and valid and checker["code"] == 0 and all(groups)
                and not checker["stdout"]["length"] and not checker["stderr"]["length"]
                and valid_digest(smoke["zip_sha256"]) and smoke["elapsed_ms"] <= 600000
                and all(smoke[k] is True for k in ("zip_verified", "copy_verified", "frame_verified",
                                                   "cleaned", "recovered", "rechecked")), "incomplete smoke")
    else:
        require(smoke["status"] in ("FAIL", "BLOCKED"), "wrong smoke failure")


def standalone(candidate):
    smoke = execute(candidate)
    validate_smoke(smoke)
    if smoke["status"] != "PASS":
        rejected = [item for item in smoke["calls"] if item["result"] in ("FAIL", "BLOCKED")]
        items = [("Error", f"Linux smoke {smoke['status']}   {smoke['failure']}"),
                 ("Affected", len(rejected) if rejected else "Unknown")]
        items.extend(("Check", probe_detail(item, smoke)) for item in rejected[:3])
        items.extend([None, ("Next", "Inspect the clean checkout and prerequisites.")])
        candidate.warning(console.screen("Checking Linux smoke", items, sys.stderr))
        return 1
    console.deliver(sys.stdout, console.screen("Linux smoke", [
        ("Pass", "3/3 groups   8/8 checks"), ("Host", f"Linux {candidate.host['arch']}   Python {smoke['python_version']}"),
        ("HEAD", candidate.head, "copy"), ("Tree", candidate.tree, "copy"), ("ZIP SHA-256", smoke["zip_sha256"], "copy"),
        ("Checks", "Recipes, planning and argument rejection")], sys.stdout))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(checker())
    except Exception:
        sys.exit(1)
