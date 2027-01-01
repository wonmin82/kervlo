"""Strict, bounded report reader shared by the CLI and offline review."""

import hashlib
import json
import math
import os
import stat
from typing import NamedTuple

from store import identity_hash, require, unique_pairs
from test_contracts import FIXTURES
from test_verdicts import (CASES, FUNCTIONAL, LOCAL_ID, LOCAL_MIRROR_ID, exclusions,
                           full_request, verify_evidence, verify_plan)


def digest(raw):
    return dict(length=len(raw), sha256=hashlib.sha256(raw).hexdigest())


LOOPBACK = {"wget/download", "wget/archive"}


def local_cases(mirror=False):
    # A transfer probe can be self-contained. Wget supplies its own two
    # loopback fixtures. The other transfer cases require operator inputs.
    allowed = {label for label, fixture in CASES.items() if FIXTURES[fixture].probe != "transfer"}
    allowed.update(LOOPBACK)
    if mirror:
        allowed.add("repo/client")
    return allowed


UNBOUND = object()


def check_digest(value, label):
    require(type(value) is dict and type(value.get("length")) is int and value["length"] > 0
            and isinstance(value.get("sha256"), str) and len(value["sha256"]) == 64
            and all(c in "0123456789abcdef" for c in value["sha256"]), f"{label}: invalid digest")


def read_json(path, limit, label, *, fd=None, expected=UNBOUND):
    if expected is not UNBOUND:
        check_digest(expected, label)

    def stamp(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    try:
        before = os.stat(path, dir_fd=fd, follow_symlinks=False)
        require(stat.S_ISREG(before.st_mode) and before.st_size <= limit,
                f"{label}: expected a size-limited regular file")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags, dir_fd=fd), "rb") as stream:
            opened = os.fstat(stream.fileno())
            require(stat.S_ISREG(opened.st_mode) and stamp(opened) == stamp(before),
                    f"{label}: file changed before reading")
            raw = stream.read(limit + 1)
            require(len(raw) == opened.st_size <= limit and stamp(os.fstat(stream.fileno())) == stamp(opened)
                    and stamp(os.stat(path, dir_fd=fd, follow_symlinks=False)) == stamp(opened), f"{label}: file changed while reading")
    except OSError:
        raise ValueError(f"{label}: cannot read input file") from None

    if expected is not UNBOUND:
        require(digest(raw) == expected, f"{label}: published bytes changed")

    def invalid_constant(_):
        raise ValueError

    try:
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        raise ValueError(f"{label}: invalid UTF-8, JSON, duplicate key or excessive nesting") from None
    require(isinstance(record, dict), f"{label}: expected JSON object")

    def check_depth(value, depth):
        require(depth <= 64, f"{label}: excessive JSON nesting")
        if isinstance(value, float):
            require(math.isfinite(value), f"{label}: nonfinite JSON number")
        if isinstance(value, (dict, list)):
            for child in value.values() if isinstance(value, dict) else value:
                check_depth(child, depth + 1)

    check_depth(record, 0)
    return record


class Review(NamedTuple):
    status: str
    code: int
    reason: str | None


def report_local(directory, *, invocation=None, emit=print):
    try:
        return read_report(directory, invocation=invocation, emit=emit)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
        return Review("FAIL", 1, "saved evidence is invalid, unavailable or inconsistent")


def read_report(directory, *, invocation, emit):
    """Review one saved run without access to the original host."""
    if invocation is None:
        run = read_json(directory / "run.json", 16 << 20, "run.json")
        report = read_json(directory / "summary.json", 16 << 20, "summary.json")
    else:
        run_id, generation, originals = invocation
        run = read_json("run.json", 16 << 20, "run.json", fd=directory, expected=originals["run.json"])
        report = read_json("summary.json", 16 << 20, "summary.json", fd=directory, expected=originals["summary.json"])
        require(run["run_id"] == run_id and run["generation"] == generation and run["kind"] == "verify"
                and run["requested_names"] == [] and run["tests"]["schema"] == 2
                and run["tests"]["policy"] == LOCAL_ID, "Wrong verification invocation")
    plan, tests = run["tests"], report["tests"]
    require(plan["policy"] in (LOCAL_ID, LOCAL_MIRROR_ID) and full_request(run["requested_names"]),
            "Expected a full local Linux acceptance run")
    local = local_cases(plan["policy"] == LOCAL_MIRROR_ID)
    require(set(CASES) - local == exclusions(plan["policy"]), "Unexpected local partition")
    scope = verify_plan(run, report)
    computed = verify_evidence(run, report, scope)
    fields = {"policy_result", "full_acceptance", "run_fingerprint", "confirmed_exclusions", "confirmed_labels"}
    require(fields.isdisjoint(run) and fields.isdisjoint(report) and "evidence_error" not in tests
            and fields.isdisjoint(plan) and {"denials", "authority_digest"}.isdisjoint(tests)
            and tests["success"] is False, "Mixed report fields")
    if plan["schema"] == 1:
        require(fields.isdisjoint(tests) and {"denials", "authority_digest"}.isdisjoint(plan)
                and report["status"] == "FAIL" and report["reason"] == "required test evidence incomplete",
                "Invalid legacy result")
        emit("Historical command FAIL (exit 1) | Local review PASS")
    else:
        require(report["status"] == "PASS" and report["reason"] is None
                and all(identity_hash(tests[key]) == identity_hash(value) for key, value in computed.items()),
                "Contradictory verdict")
        emit("Engine PASS (exit 0) | Policy PASS")
    expected = len(CASES) - len(local)
    confirmed = tests["confirmed_exclusions"] if plan["schema"] == 2 else expected
    emit(f"Local cases {tests['passed']}/{len(local)} | Initial policy exclusions NOT_RUN {confirmed}/{expected}")
    emit(f"Additional acceptance {len(local - FUNCTIONAL)}/{len(local - FUNCTIONAL)} approved "
          f"| {len(local - FUNCTIONAL)}/{len(CASES) - len(FUNCTIONAL)} planned")
    coverage = "INCOMPLETE" if plan["schema"] == 2 else "historically incomplete"
    emit(f"LOCAL CHECK COMPLETE | Full acceptance {coverage} {tests['passed']}/{tests['planned']}")
    return Review("PASS", 0, None)
