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
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
    require(isinstance(data, dict), "Expected a JSON object keyed by package/id")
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


def read_record(path):
    with path.open("rb") as stream:
        data = stream.read(16 * 1024 * 1024 + 1)
    require(len(data) <= 16 * 1024 * 1024, f"Too large: {path.name}")
    record = json.loads(data.decode("utf-8"), object_pairs_hook=unique_pairs)
    require(isinstance(record, dict) and record["schema"] == 1, f"Unknown format: {path.name}")
    return record


def report_local(directory):
    """Compare one local run with the reviewed case registry without rewriting its verdict."""
    run = read_record(directory / "run.json")
    report = read_record(directory / "summary.json")
    plan, tests = run["tests"], report["tests"]
    for key in ("run_id", "source_fingerprint", "execution_fingerprint"):
        require(run[key] and run[key] == report[key], f"Mismatched {key}")
    require(run["host"]["os"] == "Linux" and plan["policy"] in (LOCAL_ID, LOCAL_MIRROR_ID)
            and plan["level"] == tests["level"] == "acceptance", "Expected a local Linux acceptance run")
    local = local_cases(plan["policy"] == LOCAL_MIRROR_ID)
    excluded = set(CASES) - local
    packages = {label.split("/")[0] for label in CASES}
    require(set(plan["targets"]) == packages and len(plan["targets"]) == len(packages),
            "Expected all 26 packages")
    planned = {}
    for entry, level in zip(plan["cases"], plan["levels"], strict=True):
        pkg, key, probe, fixture, grants = entry
        label = pkg + "/" + key
        require(label not in planned and CASES.get(label) == fixture and fixture in FIXTURES
                and FIXTURES[fixture].probe == probe and FIXTURES[fixture].minimum == level,
                "Unexpected or duplicate plan case: " + label)
        expected = [[scope, target, True, plan["expires"]] if label in local else [scope, "", False, 0]
                    for scope, target in case_scopes(label).items()]
        require(grants == expected, "Unexpected initial grants: " + label)
        planned[label] = fixture
    require(set(planned) == set(CASES), "Incomplete initial plan")
    issues = []
    builds = {}
    for row in report["results"]:
        name = row["package"]
        require(name in packages and name not in builds, "Unexpected installation: " + name)
        if row["status"] != "PASS" or row.get("receipt_status") != "PASS" or row.get("cleanup_confirmed") is not True:
            issues.append(name + ": installation, receipt or cleanup incomplete")
            builds[name] = None
        else:
            require(row["build"][0] == name and row["build"][2], "Missing build identity: " + name)
            builds[name] = row["build"][2]
    require(set(builds) == packages, "Incomplete installation records")
    if (report["runner_error"] is not None or tests["runner_error"] is not None
            or tests["runner_errors"] != [] or report["interruption"] is not None):
        issues.append("Runner error or interruption. Inspect the original report.")
    seen, passed, omitted = set(), set(), set()
    for row in tests["cases"]:
        label = row["package"] + "/" + row["id"]
        require(label in planned and label not in seen, "Unknown or duplicate result: " + label)
        seen.add(label)
        level = "functional" if label in FUNCTIONAL else "acceptance"
        require(row["run_id"] == run["run_id"] and row["level"] == level, "Foreign or mismatched result: " + label)
        status = row["status"]
        common = (row.get("event") == "terminal" and row.get("fixture") == planned[label]
                  and row.get("cleanup") is True and builds[row["package"]]
                  and row["installation"]["build_id"] == builds[row["package"]])
        if label in local:
            if common and status == "PASS" and row.get("post_audit") == "PASS":
                passed.add(label)
                continue
        elif (common and status == "NOT_RUN" and row.get("phase") == "selection"
              and row.get("reason") == "missing or changed authorization: case"
              and (row.get("first_denial") or {}).get("phase") == "planning"
              and row.get("post_audit") == "NOT_RUN"):
            omitted.add(label)
            continue
        issues.append(f"{label}: {status or 'UNRESOLVED'} (check case evidence)")
    print(f"Local cases {len(passed)}/{len(local)} | Expected exclusions {len(omitted)}/{len(excluded)}")
    print(f"Kervlo overall: {report['status']} | {tests['passed']}/{tests['planned']}")
    require(seen == set(CASES), "Missing terminal results")
    require(not issues, "\n".join(issues))
    require(report["status"] == "FAIL" and report["reason"] == "required test evidence incomplete"
            and report["counts"]["PASS"] == len(packages) and report["planned"] == len(packages)
            and tests["success"] is False and tests["passed"] == len(local)
            and tests["planned"] == len(CASES), "Unexpected aggregate result")
    for level, labels in (("functional", FUNCTIONAL), ("acceptance", set(CASES) - FUNCTIONAL)):
        counts = tests["counts"][level]
        require(counts["planned"] == len(labels) and counts["PASS"] == len(labels & local)
                and counts["NOT_RUN"] == len(labels & excluded)
                and all(counts[k] == 0 for k in ("FAIL", "UNAVAILABLE", "INTERRUPTED", "unresolved")),
                f"Inconsistent {level} counts")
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
    except (OSError, OverflowError, ValueError, RuntimeError, TypeError, KeyError,
            IndexError, AttributeError) as exc:
        sys.exit(f"Policy tool error: {exc}")
