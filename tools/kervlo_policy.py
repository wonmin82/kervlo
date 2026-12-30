#!/usr/bin/env python3
"""Prepare Linux build-test policies for a dedicated non-root account.

Use local --hours 24 for the self-contained cases, including LLDB launch
and attach to a dedicated child. Add --install only on an authorized host.
Without --install the tool writes a draft. It never modifies /etc, changes
OS permissions for debugging, launches Kervlo or provisions test services.
"""
import argparse
from datetime import datetime, timezone
import ipaddress
import json
import locale
import math
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time

# Use the trusted checkout's case registry, including its additional scopes.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from host_tools import equipment_file, equipment_gpg_digest, mirror_directories
from store import ID, VERSION, identity_hash, matches, require, same_directory, unique_pairs
from test_contracts import CONTRACTS, FIXTURES
from test_policy import (POLICY_LIMIT, account_directory, account_policy_path,
                         read_policy, system_policy_present)


CASES = {f"{package}/{key}": fixture for fixture, (package, key, *_) in CONTRACTS.items()}
FUNCTIONAL = {label for label, fixture in CASES.items() if FIXTURES[fixture].minimum == "functional"}
LOOPBACK = {"wget/download", "wget/archive"}
# Required operator inputs. Credentials must never be embedded in the JSON.
NEEDED = {
    "libssh2/sftp": "host port user key fingerprint",
    "wget/tls": "host port ca wrong_ca sha256",
    "wget/ftp": "host port sha256 redirect_blocked",
    "repo/client": "mirror tag commit signer release_keys redirect_blocked",
    "cmake/https": "host port ca sha256 redirect_blocked",
    "libcurl/transfer": "host port ca sha256",
    "git/https": "host port ca commit",
    "git/ssh": "host port user key known_hosts wrong_hosts tree",
    "mc/sftp": "host port user key known_hosts sha256",
}
PATHS = {"ca", "wrong_ca", "known_hosts", "wrong_hosts", "release_keys", "key", "mirror", "gpg"}
PATTERNS = {
    "sha256": r"[0-9a-f]{64}", "fingerprint": r"[0-9a-f]{64}",
    "commit": r"[0-9a-f]{40}", "tree": r"[0-9a-f]{40}", "signer": r"[A-F0-9]{40}",
    "tag": r"v[0-9]+\.[0-9]+(?:\.[0-9]+)?", "user": r"[a-z_][a-z0-9_-]{0,30}",
    "term": r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}", "locale": r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}",
}
REPORT_FIELDS = {"host", "tests", "schema", "run_id", "planned_builds", "attempted", "counts", "results",
                 "package", "version", "build", "prefix", "child_started", "exit_code", "completion",
                 "status", "receipt_status", "cleanup_confirmed", "installation", "phase", "post_audit",
                 "cases", "first_denial", "runner_error", "runner_errors", "integrity_audits"}
LOCAL_ID = "n07-linux-local"
LOCAL_MIRROR_ID = "n07-linux-local-mirror"
MESSAGE_LOCALE = r"[a-z]{2,3}_[A-Z]{2}\.[Uu][Tt][Ff]-?8"


def local_cases(mirror=False):
    # A transfer probe can be self-contained. Wget supplies its own two
    # loopback fixtures. The other transfer cases require operator inputs.
    allowed = {label for label, fixture in CASES.items() if FIXTURES[fixture].probe != "transfer"}
    allowed.update(LOOPBACK)
    if mirror:
        allowed.add("repo/client")
    return allowed


def supports_locale(name, category):
    old = locale.setlocale(category)
    try:
        value = locale.setlocale(category, name)
        if category == locale.LC_MESSAGES:
            return value.split(".")[0] not in ("C", "POSIX", "")
        return locale.nl_langinfo(locale.CODESET).lower().replace("-", "") == "utf8"
    except locale.Error:
        return False
    finally:
        locale.setlocale(category, old)


def choose_locales(preferred):
    # gettext rejects C-family locales even if the terminal accepts UTF-8.
    if preferred is not None:
        require(re.fullmatch(MESSAGE_LOCALE, preferred)
                and supports_locale(preferred, locale.LC_MESSAGES)
                and supports_locale(preferred, locale.LC_CTYPE),
                "--locale needs an installed non-C UTF-8 locale such as ko_KR.UTF-8")
        return preferred, preferred
    candidates = ["en_US.UTF-8", "ko_KR.UTF-8", locale.setlocale(locale.LC_CTYPE)]
    try:
        installed = subprocess.run(["/usr/bin/locale", "-a"], env={"LC_ALL": "C"},
                                   capture_output=True, timeout=5, check=True)
        candidates.extend(installed.stdout.decode("ascii", "ignore").splitlines())
    except (OSError, subprocess.SubprocessError):
        pass
    for item in dict.fromkeys(candidates):
        if (re.fullmatch(MESSAGE_LOCALE, item) and supports_locale(item, locale.LC_MESSAGES)
                and supports_locale(item, locale.LC_CTYPE)):
            return item, item
    print("WARNING: no non-C UTF-8 locale detected. gettext/translate may be UNAVAILABLE.",
          file=sys.stderr)
    return ("C.UTF-8" if supports_locale("C.UTF-8", locale.LC_CTYPE) else "en_US.UTF-8",
            "en_US.UTF-8")


def local_equipment(term, language, mirror_file):
    terminal_locale, messages = choose_locales(language)
    require(re.fullmatch(PATTERNS["term"], term), "Invalid terminfo name")
    if not any((Path(root) / leaf / term).is_file()
               for root in ("/usr/share/terminfo", "/lib/terminfo", "/etc/terminfo")
               for leaf in (term[0], f"{ord(term[0]):02x}")):
        print(f"WARNING: {term} terminfo not found. Check the host or use --term.", file=sys.stderr)
    settings = {"gettext/translate": {"locale": messages}}
    for name in sorted(local_cases()):
        if "terminal" in FIXTURES[CASES[name]].scopes:
            settings[name] = {"term": term}
            if name != "ncurses/terminal-db":
                settings[name]["locale"] = terminal_locale
    if mirror_file:
        settings.update(load_equipment(mirror_file, mirror_only=True))
    print(f"Terminal {term} | LC_CTYPE {terminal_locale} | LC_MESSAGES {messages}")
    return settings


def load_equipment(path, *, mirror_only=False):
    data = read_json(path, 1 << 20, "equipment")
    require(set(data) <= set(CASES), "Unknown case in equipment file")
    if mirror_only:
        require(set(data) == {"repo/client"}, "Specify only repo/client in the mirror worksheet")
    for name in (("repo/client",) if mirror_only else NEEDED):
        require(name in data, "Missing equipment for " + name)
    for name, fields in data.items():
        required = set(NEEDED.get(name, "").split())
        optional = set()
        if "terminal" in FIXTURES[CASES[name]].scopes:
            optional.add("term")
            if name != "ncurses/terminal-db":
                optional.add("locale")
        if name == "gettext/translate":
            optional.add("locale")
        if name == "repo/client":
            optional.add("gpg")
        require(isinstance(fields, dict) and required <= set(fields) <= required | optional,
                name + " requires " + " ".join(sorted(required)) + ". Check field names.")
        controls = {}
        for k, value in fields.items():
            hint = name + "." + k
            if k == "port":
                require(type(value) is int and 1 <= value <= 65535, hint + " requires a TCP port")
                continue
            if k == "redirect_blocked":
                require(type(value) is int and value == 1, hint + " needs verified host filtering before setting 1")
                continue
            require(isinstance(value, str) and value.strip() and value == value.strip(), "Fill " + hint)
            if k in PATHS:
                p = Path(value)
                try:
                    require(str(p) == value, "expected canonical path")
                    if k == "mirror":
                        mirror_directories(p)
                    elif k == "gpg":
                        equipment_gpg_digest(p)
                    else:
                        content = equipment_file(p, k)
                        if k in ("ca", "wrong_ca", "known_hosts", "wrong_hosts"):
                            controls[k] = content
                except FileNotFoundError:
                    raise ValueError(hint + ": missing equipment or parent directory") from None
                except PermissionError:
                    raise ValueError(hint + ": insufficient access to equipment or parent directory") from None
                except (OSError, ValueError, RuntimeError):
                    reason = {"key": "expected a private account-owned mode-0600 key under trusted directories",
                              "gpg": "expected a canonical trusted executable",
                              "mirror": "expected trusted accessible repo.git and manifest.git directories"}
                    raise ValueError(hint + ": " + reason.get(k, "unsafe file type, path, size, mode or owner")) from None
            elif k == "host":
                try:
                    ip = ipaddress.IPv4Address(value)
                except ValueError:
                    raise ValueError(hint + ": expected an IPv4 address") from None
                require(not (ip.is_multicast or ip.is_unspecified or value == "255.255.255.255"), "Check " + hint)
            elif name == "gettext/translate" and k == "locale":
                require(re.fullmatch(MESSAGE_LOCALE, value), "Expected a non-C UTF-8 message locale")
            else:
                pattern = r"[A-Za-z0-9_-]+" if name == "libssh2/sftp" and k == "user" else PATTERNS[k]
                require(re.fullmatch(pattern, value), "Check format of " + hint)
        for a, b in (("ca", "wrong_ca"), ("known_hosts", "wrong_hosts")):
            if b in fields:
                require(controls[a] != controls[b], "Expected different controls for " + name)
    return data


def case_scopes(label):
    target = label.replace("/", ".")
    return {scope: ("local" if scope == "case" else scope) + "-" + target
            for scope in FIXTURES[CASES[label]].scopes}


def generate(profile, uid, expires, equipment):
    if profile == "zlib":
        selected = {name for name in CASES if name.startswith("zlib/")}
    elif profile == "local":
        selected = local_cases("repo/client" in equipment)
    else:
        require(profile == "all", "Unknown policy profile")
        selected = set(CASES)
    cases = {}
    for label in CASES:
        if label not in selected:
            continue
        cases[label] = {"scopes": case_scopes(label), "expires": expires}
        if equipment.get(label):
            cases[label]["equipment"] = equipment[label]
    identifier = "n07-linux-" + profile
    if profile == "local":
        identifier = LOCAL_MIRROR_ID if "repo/client" in selected else LOCAL_ID
    return {"schema": 1, "uid": uid, "id": identifier,
            "dedicated": True, "expires": expires, "cases": cases}


def read_json(path, limit, label):
    def stamp(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    try:
        before = path.lstat()
        require(stat.S_ISREG(before.st_mode) and before.st_size <= limit,
                f"{label}: expected a size-limited regular file")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            require(stat.S_ISREG(opened.st_mode) and stamp(opened) == stamp(before),
                    f"{label}: file changed before reading")
            raw = stream.read(limit + 1)
            require(len(raw) == opened.st_size <= limit and stamp(os.fstat(stream.fileno())) == stamp(opened)
                    and stamp(path.lstat()) == stamp(opened), f"{label}: file changed while reading")
    except OSError:
        raise ValueError(f"{label}: cannot read input file") from None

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


def integer(value, expected):
    return type(value) is int and value == expected


def check_counts(actual, expected, location):
    require(isinstance(actual, dict) and actual.keys() == expected.keys(), location + ": unexpected fields")
    for key, count in expected.items():
        require(integer(actual[key], count), f"{location}.{key}: inconsistent count")


def installations(run, report, packages):
    require(isinstance(run["planned_builds"], list) and isinstance(report["results"], list),
            "Expected planned_builds and results arrays")
    versions = {}
    for row in run["planned_builds"]:
        name = row["package"]
        require(name in packages and name not in versions and matches(VERSION, row["version"]),
                "planned_builds: unexpected package or version")
        versions[name] = row["version"]
    require(versions.keys() == packages and run["policy_exclusions"] == [], "Incomplete installation plan")

    builds = {}
    roots = set()
    completed = 0
    counts = dict.fromkeys(("NOT_RUN", "RUNNING", "PASS", "FAIL", "SKIPPED", "INTERRUPTED"), 0)
    attempted = 0
    for row in report["results"]:
        name = row["package"]
        require(name in versions and name not in builds, "results.package: unexpected or duplicate installation")
        for key, value in (("version", versions[name]), ("completion", "normal_exit"), ("status", "PASS"),
                           ("receipt_status", "PASS")):
            require(row[key] == value, f"results.{name}.{key}: inconsistent installation")
        require(row["child_started"] is True and integer(row["exit_code"], 0)
                and row["cleanup_confirmed"] is True, f"results.{name}: child_started, exit_code or cleanup")
        require(row.get("integrity_failed", False) is False and row.get("runner_error") is None
                and row.get("counts_error") is None and row.get("error") is None, f"results.{name}: integrity or runner error")
        build = row["build"]
        require(isinstance(build, list) and len(build) == 3 and build[:2] == [name, versions[name]]
                and matches(ID, build[2]) and row["installed_provenance"]["build_id"] == build[2],
                f"results.{name}.build: inconsistent receipt")
        require(type(row["new_builds"]) is int and row["new_builds"] >= 0
                and integer(row["completed_builds"], row["new_builds"]), f"results.{name}: invalid build counts")
        completed += row["completed_builds"]
        prefix = row["prefix"]
        require(isinstance(prefix, str) and re.fullmatch(r"/[A-Za-z0-9_./+-]+", prefix),
                f"results.{name}.prefix: invalid path")
        path = Path(prefix)
        require(path.anchor == "/" and str(path) == prefix and ".." not in path.parts
                and len(path.parts) >= 10
                and path.parts[-8:] == ("kervlo-test-runs", run["run_id"], "home", ".local", "kervlo",
                                        "packages", name, versions[name] + "-" + build[2]),
                f"results.{name}.prefix: wrong run or build")
        roots.add(path.parent.parent)
        builds[name] = dict(build_id=build[2], version=versions[name], prefix=prefix)
        counts[row["status"]] += 1
        attempted += row["child_started"]
    require(builds.keys() == packages, "results.package: missing installation")
    require(len(roots) == 1 and completed >= len(builds), "Inconsistent fresh store or build total")
    check_counts(report["counts"], counts, "summary.counts")
    require(integer(report["planned"], len(builds) - counts["SKIPPED"]) and integer(report["attempted"], attempted)
            and report["failed_logs"] == [], "summary.planned, attempted or failed_logs")
    return builds


def planned_cases(plan, local):
    require(isinstance(plan["cases"], list) and isinstance(plan["levels"], list)
            and len(plan["cases"]) == len(plan["levels"]) == len(CASES), "run.tests: incomplete cases or levels")
    planned = {}
    for entry, level in zip(plan["cases"], plan["levels"], strict=True):
        require(isinstance(entry, list) and len(entry) == 5, "run.tests.cases: invalid entry")
        pkg, key, probe, fixture, grants = entry
        label = pkg + "/" + key
        require(label not in planned and CASES.get(label) == fixture and fixture in FIXTURES
                and FIXTURES[fixture].probe == probe and FIXTURES[fixture].minimum == level,
                "run.tests.cases: unexpected or duplicate case")
        expected = [[scope, target, True, plan["expires"]] if label in local else [scope, "", False, 0]
                    for scope, target in case_scopes(label).items()]
        require(grants == expected and all(type(grant[2]) is bool and type(grant[3]) is int for grant in grants),
                f"run.tests.{label}: initial grants")
        planned[label] = fixture
    require(planned.keys() == CASES.keys(), "Incomplete initial plan")
    helpers = {tool for fixture in planned.values() for tool in FIXTURES[fixture].tools}
    require(plan["exclusions"] == [] and plan["auxiliary"] == [] and isinstance(plan["tools"], list)
            and set(plan["tools"]) == helpers
            and len(plan["tools"]) == len(helpers) and plan["provisioning"] == dict.fromkeys(helpers, "primary"),
            "run.tests: inconsistent tool plan or exclusions")
    return planned, helpers


def terminal_results(run_id, policy, tests, planned, helpers, builds, local, excluded):
    require(isinstance(tests["cases"], list) and isinstance(tests["tools"], list)
            and tests["auxiliary_installs"] == {}, "summary.tests: invalid cases, tools or auxiliary installations")
    available = set()
    for item in tests["tools"]:
        name = item["name"]
        require(name in helpers and name not in available and item["available"] is True
                and item["installation"] == builds[name] and item.get("failure") is None, "summary.tests.tools")
        available.add(name)
    require(available == helpers, "Incomplete tool records")
    # Older runs omit the boolean everywhere. A single new row commits the
    # entire report to explicit evidence, independent of installation counts.
    has_attempts = any("attempted" in row for row in tests["cases"])
    passed, omitted = set(), set()
    for row in tests["cases"]:
        label = row["package"] + "/" + row["id"]
        require(label in planned and label not in passed and label not in omitted, "Unknown or duplicate terminal case")
        fixture = planned[label]
        require(row["event"] == "terminal" and integer(row["schema"], 1) and row["run_id"] == run_id
                and row["fixture"] == fixture and row["level"] == FIXTURES[fixture].minimum
                and row["cleanup"] is True and row["installation"] == builds[row["package"]]
                and row["tools"] == {name: builds[name] for name in FIXTURES[fixture].tools},
                f"summary.tests.{label}: terminal identity, installation, tools or cleanup")
        if has_attempts:
            require(row.get("attempted") is (label in local), f"summary.tests.{label}: inconsistent attempt")
        if label in local:
            require(row["status"] == "PASS" and row["phase"] == "execution" and row["post_audit"] == "PASS"
                    and row["reason"] is None and row["first_denial"] is None, f"summary.tests.{label}: incomplete pass")
            passed.add(label)
        else:
            denial = row["first_denial"]
            scopes = case_scopes(label)
            require(isinstance(denial, dict) and row["status"] == "NOT_RUN" and row["phase"] == "selection"
                    and row["post_audit"] == "NOT_RUN"
                    and row["reason"] == denial["reason"] == "missing or changed authorization: case"
                    and denial["phase"] == "planning" and denial["policy"] == policy
                    and denial["initial"] == dict.fromkeys(scopes, "") and denial["current"] == dict.fromkeys(scopes),
                    f"summary.tests.{label}: unexpected exclusion")
            omitted.add(label)
    require(passed == local and omitted == excluded, "Incomplete terminal results")
    return passed, omitted


def check_audits(tests, builds, planned, passed):
    case_audits = sum(1 + len(FIXTURES[planned[label]].tools) for label in passed)
    expected_audits = dict(primary_receipt=len(builds), attachment=len(builds), before=case_audits, after=case_audits)
    audits = tests["integrity_audits"]
    require(audits.keys() == expected_audits.keys(), "summary.tests.integrity_audits: unexpected phases")
    for phase, expected_count in expected_audits.items():
        meter = audits[phase]
        require(all(type(meter[k]) is int and meter[k] >= 0 for k in ("elapsed_ns", "hashed_bytes"))
                and integer(meter["attempts"], expected_count) and integer(meter["completed"], expected_count)
                and "interrupted_at" not in meter, f"summary.tests.integrity_audits.{phase}: incomplete")


def report_local(directory):
    """Review a single saved run against its initial grants and the current case registry."""
    run = read_json(directory / "run.json", 16 << 20, "run.json")
    report = read_json(directory / "summary.json", 16 << 20, "summary.json")
    plan, tests = run["tests"], report["tests"]
    require(all(integer(obj["schema"], 1) for obj in (run, report, plan, tests)), "Unknown report schema")
    for key in ("python", "started_at", "source_revision", "available_bytes", "run_id", "source_fingerprint",
                "execution_fingerprint", "host", "planned_builds", "requested_names", "policy_exclusions", "options"):
        require(identity_hash(run[key]) == identity_hash(report[key]), f"summary.{key}: differs from run.json")
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}", run["run_id"])
            and matches(ID, run["source_fingerprint"]), "Invalid run_id or source_fingerprint")
    digest = identity_hash(dict(source=run["source_fingerprint"], names=run["requested_names"],
                                plan=run["planned_builds"], exclusions=run["policy_exclusions"],
                                options=run["options"], selection=plan))
    require(run["execution_fingerprint"] == digest, "execution_fingerprint: plan mismatch")
    require(type(plan["uid"]) is int and plan["uid"] > 0 and matches(ID, plan["equipment_digest"])
            and plan["policy_source"] in ("user", "system"), "run.tests: invalid policy metadata")
    require(run["host"]["os"] == "Linux" and run["host"]["arch"] in ("x86_64", "arm64")
            and plan["policy"] in (LOCAL_ID, LOCAL_MIRROR_ID) and type(plan["expires"]) is int
            and plan["expires"] > 0 and plan["level"] == tests["level"] == "acceptance",
            "Expected a local Linux acceptance run")
    local = local_cases(plan["policy"] == LOCAL_MIRROR_ID)
    excluded = set(CASES) - local
    packages = {label.split("/")[0] for label in CASES}
    names = run["requested_names"]
    require(isinstance(names, list) and (not names or set(names) == packages and len(names) == len(packages)),
            "requested_names: incomplete or duplicate target")
    require(isinstance(plan["targets"], list) and set(plan["targets"]) == packages
            and len(plan["targets"]) == len(packages), "Incomplete test targets")
    builds = installations(run, report, packages)
    require(report["runner_error"] is None and tests["runner_error"] is None and tests["runner_errors"] == []
            and report["interruption"] is None, "Runner error or interruption")
    planned, helpers = planned_cases(plan, local)
    passed, omitted = terminal_results(run["run_id"], plan["policy"], tests, planned, helpers, builds, local, excluded)
    check_audits(tests, builds, planned, passed)
    require(report["status"] == "FAIL" and report["reason"] == "required test evidence incomplete"
            and tests["success"] is False and integer(tests["passed"], len(passed))
            and integer(tests["planned"], len(CASES)), "Unexpected aggregate result")
    require(isinstance(tests["counts"], dict) and set(tests["counts"]) == {"functional", "acceptance"},
            "Unexpected test count levels")
    for level, labels in (("functional", FUNCTIONAL), ("acceptance", set(CASES) - FUNCTIONAL)):
        check_counts(tests["counts"][level], dict(planned=len(labels), PASS=len(labels & passed),
                     NOT_RUN=len(labels & omitted), FAIL=0, UNAVAILABLE=0, INTERRUPTED=0, unresolved=0),
                     f"summary.tests.counts.{level}")
    print(f"Local cases {len(passed)}/{len(local)} | Expected exclusions {len(omitted)}/{len(excluded)}")
    print(f"Kervlo overall: {report['status']} | {tests['passed']}/{tests['planned']}")
    print("LOCAL CHECK COMPLETE | Full acceptance remains incomplete.")


def publish_policy(path, fd, raw):
    """Link a complete policy into place. Never replace a file or follow a link."""
    temp = ".build-test-" + secrets.token_hex(16)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    handle = os.open(temp, flags, 0o600, dir_fd=fd)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        require(same_directory(path.parent, fd) and not system_policy_present(), "Policy source changed")
        os.link(temp, path.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
    finally:
        os.unlink(temp, dir_fd=fd)


def install_policy(raw):
    path = account_policy_path()
    require(not system_policy_present(), "System policy takes precedence. User installation refused.")
    with account_directory(path, create=True) as fd:
        try:
            publish_policy(path, fd, raw)
            require(read_policy(path, os.getuid(), fd=fd) == raw and not system_policy_present(),
                    "Policy changed during installation")
        except FileExistsError:
            raise ValueError(f"Policy already exists at {path}. Review and retire it before installing.") from None
        except (OSError, ValueError) as error:
            raise ValueError(f"{error}. A policy may already be present. Inspect {path} before retrying.") from error
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("profile", choices=("zlib", "local", "all", "report-local"))
    parser.add_argument("run_directory", nargs="?", type=Path, help="Existing run directory for report-local")
    parser.add_argument("--hours", type=int, help="Approved lifetime in hours, starting now")
    parser.add_argument("--equipment", type=Path, help="all: completed operator worksheet for 65 cases")
    parser.add_argument("--repo-equipment", type=Path,
                        help="local: optionally add repo/client from a reviewed local mirror worksheet")
    parser.add_argument("--locale", help="local: installed non-C UTF-8 locale (auto-detect by default)")
    parser.add_argument("--term", help="local: system terminfo entry (default xterm)")
    destination = parser.add_mutually_exclusive_group()
    destination.add_argument("--install", action="store_true",
                             help="Install for the dedicated Linux account without overwriting an existing policy")
    destination.add_argument("--output", type=Path, help="New local draft. Defaults to build-test.PROFILE.json")
    args = parser.parse_args()
    local_opts = any(opt is not None for opt in (args.repo_equipment, args.locale, args.term))
    if args.profile == "report-local":
        if (args.run_directory is None or local_opts or args.hours is not None
                or args.equipment or args.output or args.install):
            parser.error("usage: report-local RUN_DIRECTORY")
        report_local(args.run_directory)
        return
    if args.run_directory is not None or not args.hours or args.hours <= 0:
        parser.error("use --hours with a positive integer, without a run directory")
    if local_opts and args.profile != "local":
        parser.error("--repo-equipment, --term and --locale only apply to local")
    if (args.profile == "all") != bool(args.equipment):
        parser.error("--equipment is required for all and cannot be used with other profiles")
    uid = os.getuid()
    require(sys.platform == "linux" and uid == os.geteuid() != 0, "Run as the dedicated non-root Linux account")
    equipment = {}
    if args.profile == "all":
        equipment = load_equipment(args.equipment)
    if args.profile == "local":
        equipment = local_equipment(args.term if args.term is not None else "xterm",
                                    args.locale, args.repo_equipment)
    expires = int(time.time()) + args.hours * 3600
    until = datetime.fromtimestamp(expires, timezone.utc).isoformat()
    policy = generate(args.profile, uid, expires, equipment)
    raw = (json.dumps(policy, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    require(len(raw) <= POLICY_LIMIT, "Policy exceeds 1 MiB")
    os.umask(0o077)
    if args.install:
        out = install_policy(raw)
    else:
        out = args.output or Path("build-test." + args.profile + ".json")
        destination_path = out.resolve()
        require(not destination_path.is_relative_to(Path("/etc")) and destination_path != account_policy_path(),
                "Write drafts outside policy locations. Use --install for account installation.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open(out, flags, 0o600), "wb") as stream:
            stream.write(raw)
    action = "Installed" if args.install else "Draft"
    print(f"{action} {out} | uid {uid} | {len(policy['cases'])} cases | expires {until}")
    if args.profile == "local":
        allowed = set(policy["cases"])
        excluded = set(CASES) - allowed
        print(f"Functional {len(allowed & FUNCTIONAL)} | Additional acceptance {len(allowed - FUNCTIONAL)}")
        print("Not authorized: " + ", ".join(sorted(excluded)))
        print(f"Full selection retains all {len(CASES)} cases. Expect {len(excluded)} NOT_RUN and exit 1.")
        print("Review local coverage separately with: report-local RUN_DIRECTORY")
    if not args.install:
        print("Review before installation. No host settings have changed.")


if __name__ == "__main__":
    try:
        main()
    except (TypeError, IndexError, AttributeError, RecursionError, OSError, OverflowError):
        sys.exit("Policy tool error: invalid input structure, file access or lifetime")
    except KeyError as exc:
        # Only field names from the reader may appear in a diagnostic.
        field = exc.args[0]
        label = field if isinstance(field, str) and field in REPORT_FIELDS else "field"
        sys.exit(f"Policy tool error: missing required {label}")
    except (ValueError, RuntimeError) as exc:
        sys.exit(f"Policy tool error: {exc}")
