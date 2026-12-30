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
from store import identity_hash, require, same_directory, unique_pairs
from test_contracts import FIXTURES
from test_verdicts import (CASES, FUNCTIONAL, LOCAL_ID, LOCAL_MIRROR_ID, case_scopes, exclusions,
                           full_request, verify_evidence, verify_plan)
from test_policy import (POLICY_LIMIT, account_directory, account_policy_path,
                         read_policy, system_policy_present)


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


def report_local(directory):
    """Review one saved run without access to the original host."""
    run = read_json(directory / "run.json", 16 << 20, "run.json")
    report = read_json(directory / "summary.json", 16 << 20, "summary.json")
    plan, tests = run["tests"], report["tests"]
    require(plan["policy"] in (LOCAL_ID, LOCAL_MIRROR_ID) and full_request(run["requested_names"]),
            "Expected a full local Linux acceptance run")
    local = local_cases(plan["policy"] == LOCAL_MIRROR_ID)
    require(set(CASES) - local == exclusions(plan["policy"]), "Unexpected local partition")
    scope = verify_plan(run, report)
    computed = verify_evidence(run, report, scope)
    fields = {"policy_result", "full_acceptance", "run_fingerprint", "confirmed_exclusions"}
    require(fields.isdisjoint(run) and fields.isdisjoint(report) and "evidence_error" not in tests
            and fields.isdisjoint(plan) and {"denials", "authority_digest"}.isdisjoint(tests)
            and tests["success"] is False, "Mixed report fields")
    if plan["schema"] == 1:
        require(fields.isdisjoint(tests) and {"denials", "authority_digest"}.isdisjoint(plan)
                and report["status"] == "FAIL" and report["reason"] == "required test evidence incomplete",
                "Invalid legacy result")
        print("Historical command FAIL (exit 1) | Local review PASS")
    else:
        require(report["status"] == "PASS" and report["reason"] is None
                and all(identity_hash(tests[key]) == identity_hash(value) for key, value in computed.items()),
                "Contradictory verdict")
        print("Command PASS (exit 0) | Policy PASS")
    expected = len(CASES) - len(local)
    confirmed = tests["confirmed_exclusions"] if plan["schema"] == 2 else expected
    print(f"Local cases {tests['passed']}/{len(local)} | Initial policy exclusions NOT_RUN {confirmed}/{expected}")
    print(f"Additional acceptance {len(local - FUNCTIONAL)}/{len(local - FUNCTIONAL)} approved "
          f"| {len(local - FUNCTIONAL)}/{len(CASES) - len(FUNCTIONAL)} planned")
    coverage = "INCOMPLETE" if plan["schema"] == 2 else "historically incomplete"
    print(f"LOCAL CHECK COMPLETE | Full acceptance {coverage} {tests['passed']}/{tests['planned']}")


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
        print(f"Full selection retains all {len(CASES)} cases. Expect {len(excluded)} initial NOT_RUN.")
        print(f"Verified policy PASS {len(allowed)}/{len(allowed)} returns 0 with full acceptance "
              f"INCOMPLETE {len(allowed)}/{len(CASES)}. Focused runs require every selected case.")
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
