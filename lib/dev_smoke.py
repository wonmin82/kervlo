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

from dev_candidate import ENV, MISSING
from dev_process import ERROR, FRAME, OUTPUT, Process, idle
from store import identity_hash, require, unique_pairs


MODE = "with_smoke"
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


def observe(index, process, arch, argv):
    out, err = process.out.data, process.err.data
    if index == 1:
        expected = f"Python {sys.version.split()[0]} tomllib PASS (26 roots, 4 targets)\n"
        return dict(catalog=out == expected.encode(), roots=26 if out == expected.encode() else None,
                    targets=4 if out == expected.encode() else None)
    if index == 2:
        value = decode(out)
        packages = value["packages"]
        names = [item["name"] for item in packages]
        require(type(packages) is list and 5 <= len(names) <= 26 and len(names) == len(set(names))
                and all(isinstance(name, str) and re.fullmatch("[a-z][a-z0-9-]{0,47}", name) for name in names)
                and names == value["order"] and names[-1] == "llvm"
                and {"cmake", "ninja", "zlib", "zstd"} <= set(names[:-1]), "wrong order")
        llvm = packages[-1]
        extra = llvm["options"]["extra_target"]
        require(type(extra) is str and extra in TARGETS, "invalid LLVM option")
        return dict(schema=type(value["schema"]) is int and value["schema"] == 1,
                    static=value["kind"] == "static", roots=value["roots"] == ["llvm"],
                    platform=value["platform"] == dict(os="linux", arch=arch),
                    order=True, count=len(names), extra_target=extra,
                    bootstrap=llvm["profile"] == "llvm-bootstrap" and llvm["stages"] == STAGES)
    expected = diagnostic(index, arch, argv).encode()
    lines = err.splitlines()
    return dict(diagnostic=bool(lines and lines[-1] == expected and err.endswith(b"\n")
                                and (len(lines) == 1 if index == 3 else
                                     sum(b": error:" in line for line in lines) == 1)))


def process_valid(process):
    require(set(process) == {"status", "code", "signal", "reason", "elapsed_ms", "recovered", "group", "stdout", "stderr"}
            and type(process["recovered"]) is bool and number(process["elapsed_ms"], 2**63 - 1)
            and process["reason"] in (None, "START", "IO", "RESIDUAL", "LIMIT", "TIMEOUT"), "invalid process")
    code, sig = process["code"], process["signal"]
    returned = number(code, 255) and sig is None or code is None and number(sig, 127) and sig > 0
    require((process["status"] == "RETURNED" and returned) or
            (process["status"] in ("NOT_RUN", "NO_RETURN", "UNOBSERVED") and code is None and sig is None),
            "invalid exit observation")
    require(type(process["group"]) is bool, "missing process group observation")
    complete = process["group"] and process["recovered"] and returned and process["reason"] is None and sig is None
    for name, limit in (("stdout", OUTPUT), ("stderr", ERROR)):
        stream = process[name]
        if process["status"] in ("NOT_RUN", "UNOBSERVED"):
            require(stream is None, "unexpected stream")
            continue
        require(set(stream) == {"length", "sha256", "eof"} and type(stream["eof"]) is bool
                and number(stream["length"], limit + 1) and valid_digest(stream["sha256"])
                and (stream["length"] or stream["sha256"] == sha(b"")), "invalid stream")
        complete = complete and stream["length"] <= limit and stream["eof"]
    return complete


def matches(index, facts, extra, proc):
    if facts is None:
        return False
    if index == 1:
        require(identity_hash(facts) in (identity_hash(dict(catalog=True, roots=26, targets=4)),
                                       identity_hash(dict(catalog=False, roots=None, targets=None))), "invalid counts")
        return facts["catalog"]
    if index == 2:
        flags = {"schema", "static", "roots", "platform", "order", "bootstrap"}
        require(set(facts) == flags | {"count", "extra_target"} and all(type(facts[k]) is bool for k in flags)
                and number(facts["count"], 26) and facts["count"] >= 5 and facts["extra_target"] in TARGETS,
                "invalid plan observation")
        return all(facts[k] for k in flags) and facts["extra_target"] == extra
    require(set(facts) == {"diagnostic"} and type(facts["diagnostic"]) is bool, "invalid diagnostic")
    return facts["diagnostic"] and proc["stdout"]["length"] == 0 and proc["stderr"]["length"] > 0


def row(index, process, facts, extra):
    group, argv, expected = PROBES[index - 1]
    valid = process_valid(process)
    observed = matches(index, facts, extra, process)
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
    return [row(index, proc, None, extra) for index in range(1, len(PROBES) + 1)]


def validate_calls(calls, extra):
    require(type(calls) is list and len(calls) == 8, "incomplete smoke checks")
    for index, item in enumerate(calls, 1):
        expected = row(index, item["process"], item["facts"], extra)
        require(identity_hash(item) == identity_hash(expected), "inconsistent smoke result")
    return [all(item["result"] == "PASS" for item in calls if item["group"] == group) for group in (1, 2, 3)]


def checker():
    request, arch, extra, head, tree, end, descriptor = sys.argv[1:]
    deadline = float(end)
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
            facts = observe(index, process, arch, argv)
        except Exception:
            pass  # Only fixed observations and process facts leave this process.
        calls[index - 1] = row(index, process.result(), facts, extra)
        if not process.recovered or process.reason or time.monotonic() >= deadline:
            break
    groups = validate_calls(calls, extra)
    code = 0 if all(groups) else 1
    payload = json.dumps(dict(request=request, head=head, tree=tree, arch=arch, extra=extra,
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
    groups = validate_calls(calls, candidate.effective)
    code = 0 if all(groups) else 1
    expected = dict(request=request, head=candidate.head, tree=candidate.tree, arch=candidate.host["arch"],
                    extra=candidate.effective, groups=groups, calls=calls, code=code)
    require(identity_hash(value) == identity_hash(expected) and proc.returncode == code, "checker disagreement")
    return calls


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
        smoke["calls"] = accept_frame(proc, request, candidate)
        require(process_valid(proc.result()) and not proc.out.data and not proc.err.data,
                "unexpected checker termination")
        smoke["frame_verified"] = True
        smoke["failure"] = "PROBES"
        require(all(validate_calls(smoke["calls"], candidate.effective)), "unexpected CLI response")
        smoke["failure"] = None
    finally:
        candidate.recovered &= proc.recovered
        if proc.started and all(item["result"] == "NOT_RUN" for item in smoke["calls"]):
            smoke["calls"] = skipped(candidate.effective, unknown=True)
        if candidate.recovered:
            candidate.check_source(copy)
            smoke["copy_verified"] = True


def execute(candidate):
    started = time.monotonic()
    candidate.deadline = started + candidate.remaining
    proc = Process()
    smoke = dict(version=1, candidate=candidate.revision, host=candidate.host, python=sys.executable,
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
        idle()
        candidate.recheck()
        smoke["rechecked"] = True
    except (Exception, KeyboardInterrupt):
        smoke["failure"] = smoke["failure"] or "CANDIDATE"
    smoke["groups"] = validate_calls(smoke["calls"], candidate.effective)
    smoke["checks_passed"] = sum(item["result"] == "PASS" for item in smoke["calls"])
    smoke["checker"] = proc.result()
    smoke["recovered"] = candidate.recovered
    smoke["elapsed_ms"] = int((600 - candidate.remaining + time.monotonic() - started) * 1000)
    if time.monotonic() >= candidate.deadline:
        smoke["failure"] = smoke["failure"] or "TIMEOUT"
    candidate.deadline = None
    smoke["status"] = ("PASS" if smoke["failure"] is None else
                       "BLOCKED" if smoke["failure"] == "ARCHIVE" or not proc.started and
                       smoke["failure"] == "CHECKER" else "FAIL")
    return smoke


def validate_smoke(smoke):
    arch = smoke["host"]["arch"]
    require(set(smoke) == {"version", "candidate", "host", "python", "python_version", "request", "effective",
                           "zip_sha256", "zip_verified", "frame_verified", "copy_verified", "cleaned", "rechecked",
                           "calls", "failure", "groups", "checker", "recovered", "elapsed_ms", "status", "checks_passed"}
            and set(smoke["host"]) == {"os", "arch"}
            and re.fullmatch(r"3\.[0-9]+\.[a-zA-Z0-9.+-]+", smoke["python_version"])
            and all(type(smoke[k]) is bool for k in ("zip_verified", "frame_verified", "copy_verified", "cleaned",
                                                      "rechecked", "recovered"))
            and (smoke["zip_sha256"] is None or valid_digest(smoke["zip_sha256"])), "invalid smoke fields")
    require(type(smoke["version"]) is int and smoke["version"] == 1 and arch in ("x86_64", "arm64")
            and smoke["host"]["os"] == "Linux" and Path(smoke["python"]).is_absolute()
            and smoke["request"] in TARGETS and smoke["effective"] ==
            ("" if smoke["request"] == ("X86" if arch == "x86_64" else "AArch64") else smoke["request"])
            and number(smoke["elapsed_ms"], 2**63 - 1), "invalid smoke inputs")
    checker = smoke["checker"]
    valid = process_valid(checker)
    groups = validate_calls(smoke["calls"], smoke["effective"])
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
        print("Linux smoke", smoke["status"], smoke["failure"], file=sys.stderr)
        rejected = [item for item in smoke["calls"] if item["result"] in ("FAIL", "BLOCKED")]
        print("Affected checks", len(rejected) if rejected else "unknown", file=sys.stderr)
        for item in rejected[:3]:
            print("Check", item["index"], item["result"], "expected", item["expected"],
                  "exit", item["process"]["code"], "signal", item["process"]["signal"], file=sys.stderr)
        return 1
    print("HEAD", candidate.head)
    print("Tree", candidate.tree)
    print("ZIP SHA-256", smoke["zip_sha256"])
    print("Linux", candidate.host["arch"], "Python", smoke["python_version"])
    print("Recipes PASS | Planning PASS | Argument rejection PASS")
    print("3/3 groups  8/8 checks  LINUX SMOKE PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(checker())
    except Exception:
        sys.exit(1)
