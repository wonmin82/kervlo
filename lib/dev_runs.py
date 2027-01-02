"""Private developer run directories, history and scoped removal."""

import contextlib
import datetime
import fcntl
import os
from pathlib import Path
import re
import secrets
import shlex
import signal
import stat
import sys

from console import confirm, deliver, rows, screen

from build_diagnostics import CONFIG_FILES, MAX_DEPTH, child_directory, exclusive_file, regular_file
from dev_records import (check_log, failure_lines, inode, history_logs, installation_logs, log_label, log_status,
                         publication_detail, publish_once, record, safe, validate_result, wire, write_record)
from dev_smoke import InvalidSmokeVersion, UnsupportedSmoke, probe_detail
from local_report import read_json
from removal import cleanup_plan, retained
from store import (GENERATION, MARKER, UID, Store, directory, identity_hash, lookup, opened_directory,
                   require, same_directory)
from test_verdicts import (CASES, LOCAL_ID, LOCAL_MIRROR_ID, PreRecovery, check_report_activity, check_run_binding,
                           copied_inputs, full_request, historical_view, implicit_receipt, registry_identity)


LOGS = "kervlo-test-logs"
RUNS = "kervlo-test-runs"
ROLE = ".kervlo-run.json"
ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}")


def run_id(value):
    require(ID.fullmatch(value), "expected a complete run ID")
    datetime.datetime.strptime(value[:16], "%Y%m%dT%H%M%SZ")
    return value


def lock(fd, exclusive):
    fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)


def worker_leases(home):
    """Let a surviving build worker keep the ordinary CLI's run lease."""
    return (retain_home.fd,) if getattr(retain_home, "home", None) == home else ()


def managed_name(path, name):
    """Recognize a case alias only when it names the same directory entry."""
    if path.name == name:
        return True
    if path.name.casefold() != name.casefold():
        return False
    canonical = lookup(path.with_name(name))
    return canonical is not None and os.path.samestat(canonical, path.lstat())


def managed_id(root, role):
    if not managed_name(root.parent, role):
        return False
    name = root.name[:16].upper() + root.name[16:].lower()
    return ID.fullmatch(name) is not None and managed_name(root, name)


def retain_home(home):
    """Hold a shared run lock through ordinary commands, even before a store exists."""
    require(all(not managed_id(root, LOGS) for root in (home, *home.parents)),
            "evidence cannot serve as an install home")
    require(not managed_id(home, RUNS), "run root cannot serve as an install home")
    for root in reversed(home.parents):
        if managed_id(root, RUNS):
            relative = home.relative_to(root).as_posix()
            require(re.fullmatch(r"(?:auxiliary-[a-z][a-z0-9-]{0,47}/)?home", relative),
                    "expected a primary or auxiliary install home")
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            lock(fd, False)
            require(same_directory(root, fd) and home.resolve(strict=True) == home
                    and not lookup(root.parent / ("." + root.name + ".removal")), "run under removal")
            directory(root, private=True)
            retain_home.home, retain_home.fd = home, fd  # One command per process.
            return


def outside(home):
    require(not any(managed_name(path, name) for path in (home, *home.parents) for name in (LOGS, RUNS)),
            "HOME inside managed test data")


def legacy_identity(item, identifier):
    require(type(item["schema"]) is int and item["schema"] == 1 and item["run_id"] == identifier
            and {"generation", "kind", "verification_mode", "smoke_sha256", "candidate", "smoke",
                 "first_log", "handoff", "workers_recovered", "installs", "summary_attempted",
                 "execution_version", "registry"}.isdisjoint(item)
            and type(item["planned_builds"]) is list and item["planned_builds"]
            and all(re.fullmatch("[a-f0-9]{64}", item[key]) for key in
                    ("execution_fingerprint", "source_fingerprint")), "ambiguous legacy original")


def legacy_pair(run, summary, identifier):
    for item in (run, summary):
        legacy_identity(item, identifier)
    require(copied_inputs(run, summary), "legacy inputs differ")
    require(summary["status"] in ("PASS", "FAIL", "INTERRUPTED")
            and all(wire(run[key]) == wire(summary[key]) for key in
                    ("execution_fingerprint", "source_fingerprint", "started_at", "planned_builds"))
            and ("tests" in run) == ("tests" in summary), "legacy mismatch")
    check_report_activity(run, summary)
    if "tests" in run:
        for item in (run, summary):
            require(type(item["tests"]["schema"]) is int and
                    (item["tests"]["level"], item["tests"]["schema"]) in
                    (("functional", 1), ("acceptance", 1), ("acceptance", 2)), "legacy test format")
        require(all(run["tests"][key] == summary["tests"][key] for key in ("level", "schema")),
                "mixed legacy test formats")
        if run["tests"]["schema"] == 2:
            check_run_binding(run, summary["tests"])


class Pair:
    def __init__(self, home, identifier, stack, create=False):
        self.home = home
        self.logs = home / LOGS / identifier
        self.environment = home / RUNS / identifier
        self.stack = stack
        self.anchors = {}
        self.home_fd = self.hold(home, None)
        self.parents = {}
        for path in (self.logs.parent, self.environment.parent):
            if create:
                try:
                    os.mkdir(path.name, 0o700, dir_fd=self.home_fd)
                except FileExistsError:
                    pass
            if lookup(path):
                self.parents[path] = self.hold(path, self.home_fd)
        self.recovery = self.environment.parent / ("." + identifier + ".removal")
        self.fd = self.env_fd = None
        self.marker = None
        self.seals = {}
        self.legacy = False
        self.home_removed = False

    def hold(self, path, parent):
        info = directory(path, private=parent is not None)
        fd = self.stack.enter_context(opened_directory(path, parent_fd=parent, expected=info))
        self.anchors[path] = fd
        return fd

    def make(self, path, parent):
        os.mkdir(path.name, 0o700, dir_fd=parent)
        return self.hold(path, parent)

    def validate(self, *, logs_only=False):
        if not logs_only and self.home_removed:
            require(not lookup(self.environment / "home"), "removed home reappeared")
        for path, fd in self.anchors.items():
            if logs_only and path not in (self.home, self.logs.parent, self.logs):
                continue
            directory(path, private=path != self.home)
            require(same_directory(path, fd), "run path replaced")
        if self.marker:
            for fd, role in ((self.fd, "logs"), (self.env_fd, "environment")):
                if fd is not None and (not logs_only or role == "logs"):
                    stamp = os.stat(ROLE, dir_fd=fd, follow_symlinks=False)
                    seal = inode(stamp) + [stamp.st_ctime_ns]
                    require(self.seals.setdefault(role, seal) == seal, "role marker replaced")
                    require(wire(record(fd, ROLE)) == wire(dict(self.marker, role=role))
                            and wire(inode(os.fstat(fd))) == wire(self.marker[role]), "run identity changed")

    def inspect(self, *, diagnostic=False):
        if lookup(self.logs):
            self.fd = self.hold(self.logs, self.parents[self.logs.parent])
            self.marker = record(self.fd, ROLE)
            require(self.marker["role"] == "logs" and type(self.marker["schema"]) is int and self.marker["schema"] in (1, 2)
                    and self.marker["run_id"] == self.logs.name and self.marker["kind"] in ("build", "verify")
                    and re.fullmatch("[0-9a-f]{32}", self.marker["generation"])
                    and all(type(root) is list and len(root) == 2 and all(type(n) is int for n in root)
                            for root in (self.marker["environment"], self.marker["logs"])), "invalid log marker")
            keys = {"schema", "kind", "generation", "run_id", "role", "environment", "logs"}
            if self.marker["schema"] == 2:
                keys.update(("verification_mode", "candidate"))
                require(self.marker["kind"] == "verify" and self.marker["verification_mode"] == "with_smoke",
                        "unknown verification mode")
            require(set(self.marker) == keys, "unexpected marker fields")
        if lookup(self.environment):
            self.env_fd = self.hold(self.environment, self.parents[self.environment.parent])
        if self.fd is None:
            require(self.env_fd is not None and not lookup(self.environment / ROLE), "no verified run")
            run = record(self.env_fd, "run.json")
            # A damaged original remains available for read-only diagnostics.
            require(run["run_id"] == self.logs.name, "wrong legacy root")
            if not diagnostic:
                legacy_identity(run, self.logs.name)
                if lookup(self.environment / "summary.json"):
                    legacy_pair(run, record(self.env_fd, "summary.json"), self.logs.name)
            self.legacy = True
        self.validate()

    def cleaned(self):
        if self.legacy or not lookup(self.logs / "clean.json"):
            return False
        proof = record(self.fd, "clean.json")
        require(self.env_fd is None and not lookup(self.environment) and proof.get("removed") is True
                and wire(proof) == wire(dict(self.marker, removed=True)), "contradictory removal record")
        return True


@contextlib.contextmanager
def new_run(home, kind, candidate=None):
    outside(home)
    identifier = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + secrets.token_hex(6)
    with contextlib.ExitStack() as stack:
        pair = Pair(home, identifier, stack, True)
        require(not any(lookup(p) for p in (pair.recovery, pair.environment, pair.logs)), "run collision")
        pair.fd = pair.make(pair.logs, pair.parents[pair.logs.parent])
        lock(pair.fd, True)
        pair.env_fd = pair.make(pair.environment, pair.parents[pair.environment.parent])
        lock(pair.env_fd, False)
        pair.generation = secrets.token_hex(16)
        pair.marker = dict(schema=1, kind=kind, generation=pair.generation, run_id=identifier, role="logs",
                           environment=inode(os.fstat(pair.env_fd)), logs=inode(os.fstat(pair.fd)))
        if candidate:
            pair.marker.update(schema=2, verification_mode="with_smoke", candidate=candidate.revision)
        write_record(pair.fd, ROLE, pair.marker)
        write_record(pair.env_fd, ROLE, dict(pair.marker, role="environment"))
        pair.make(pair.environment / "home", pair.env_fd)
        pair.logs_fd = pair.make(pair.logs / "logs", pair.fd)
        pair.validate()
        yield pair


def compatibility(run, kind):
    if not run:
        return "unknown (no published plan)"
    if "tests" not in run:
        return "not applicable (installation only)"
    plan = run["tests"]
    if not isinstance(plan, dict):
        return "unknown test format"
    level, version = plan.get("level"), plan.get("schema")
    if level == "functional" and type(version) is int and version == 1 and kind != "verify":
        return "functional v1, local acceptance reread not applicable"
    if level != "acceptance" or type(version) is not int or version not in (1, 2):
        return "current reread unavailable (test format)"
    if plan.get("policy") not in (LOCAL_ID, LOCAL_MIRROR_ID) or not full_request(run["requested_names"]):
        return "current reread unavailable (policy or selection)"
    stored = run.get("registry")
    if stored is None or stored == identity_hash(CASES):
        return "unknown (historical fixture details unavailable)"
    if wire(stored) != wire(registry_identity()):
        return "current reread unavailable (fixture contract changed)"
    return "matching local acceptance contracts"


def remainder(pair, operation, *, recovered=None):
    try:
        plan = recovered
        if plan is None and lookup(pair.recovery):
            plan = read_plan(pair)
        pair.validate()
        cleaned = pair.cleaned()
        if plan:
            require(plan["operation"] == operation, "wrong recovery operation")
            if recovered is None:
                recheck(pair, plan)
        phase = plan["phase"] if plan else "before removal"
        paths = [pair.environment]
        if operation == "purge" and not pair.legacy:
            paths.append(pair.logs)
        details = []
        for path in paths:
            info = lookup(path)
            scope = plan["scopes"].get(path.parent.name) if plan else None
            held = pair.fd if path == pair.logs else pair.env_fd
            if info:
                require(held is not None and os.path.samestat(info, os.fstat(held)), "unverified root")
                if plan:
                    require(scope and inode(info) == scope["root"], "replaced root")
                details.append(f"{path} remaining")
            else:
                require(held is None and (scope or cleaned or (plan and logs_only_purge(pair, plan))), "unexplained absence")
                details.append(f"{path} absent")
        command = f"dev runs {operation} {pair.logs.name}"
        return safe(f"{phase} | " + " | ".join(details) + f" | preview {command} --dry-run then reapprove {command}")
    except (KeyError, TypeError, OSError, ValueError, AttributeError):
        return "Unverified removal state. Preserve both paths for inspection of " + pair.logs.name


def damage(error):
    if isinstance(error, UnsupportedSmoke):
        return "unsupported smoke version, preserve this run"
    if isinstance(error, InvalidSmokeVersion):
        return "missing or invalid smoke version"
    if isinstance(error, OSError):
        return type(error).__name__ + " checking evidence"
    if isinstance(error, KeyError):
        return "missing required evidence field"
    if isinstance(error, ValueError):
        if re.fullmatch(r"(?:run\.json|summary\.json|summary\.txt|verify\.log) (?:missing|changed or unsafe)", str(error)):
            return str(error)
        return "invalid or inconsistent evidence"
    return type(error).__name__ + " while checking required evidence"


def show_verification(pair, complete, run, summary, verified):
    if not verified:
        print("Completion unverified. Reread command omitted because evidence is incomplete or damaged.")
        return
    print("Completion verified | Generation", pair.marker["generation"])
    source = run.get("source_revision")
    python = run.get("python")
    if pair.marker["schema"] == 2:
        smoke = complete["smoke"]
        source, python = smoke["candidate"], smoke["python"]
        print("Mode with_smoke | ZIP", safe(smoke["zip_sha256"]))
        print("N06", smoke["status"], sum(smoke["groups"]), "groups",
              sum(item["result"] == "PASS" for item in smoke["calls"]), "checks")
        for item in smoke["calls"]:
            if item["result"] in ("FAIL", "BLOCKED"):
                print(probe_detail(item, smoke))
        checker = smoke["checker"]
        print("Checker", checker["status"], "exit", checker["code"], "signal", checker["signal"])
        print("Handoff", safe(complete["handoff"]), "Installs", complete["installs"]["children"])
        print("Verified first and committed log segments")
    if isinstance(source, dict):
        print("HEAD", safe(source.get("head")), "Tree", safe(source.get("tree")))
    print("Original Python", safe(python))
    entry = run.get("entrypoint")
    if not (run and summary and isinstance(source, dict) and source.get("dirty") is False
            and isinstance(entry, str) and isinstance(python, str) and Path(entry).is_absolute()
            and Path(entry).parts[-2:] == ("lib", "kervlo.py") and Path(python).is_absolute()
            and all(path.isprintable() and safe(path) == path and ".." not in Path(path).parts
                    for path in (entry, python, str(pair.logs)))):
        print("Reread command omitted because the original pair or safe candidate paths are unavailable.")
        return
    argv = [python, "-I", "-S", "-B", "tools/kervlo_policy.py", "report-local", str(pair.logs)]
    print("From the matching reviewed checkout", shlex.quote(str(Path(entry).parent.parent)))
    print(shlex.join(argv))


def history_start(value):
    if isinstance(value, str) and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", value):
        with contextlib.suppress(ValueError):
            datetime.datetime.fromisoformat(value)
            return value
    return "-"


def history_verdict(value, *, full=False):
    """Render only known status labels and bounded counters, even for a damaged report."""
    if not isinstance(value, dict):
        return "unavailable"
    status = value.get("status")
    if full and status == "NOT_EVALUATED":
        return status
    labels = ("PASS", "FAIL", "INCOMPLETE") if full else ("PASS", "FAIL")
    fields = ("passed", "required") if full else ("passed", "required", "excluded")
    if status not in labels or not all(type(value.get(k)) is int and 0 <= value[k] <= 99999 for k in fields):
        return "unavailable"
    counts = f"{status} {value['passed']}/{value['required']}"
    return counts if full else f"{counts} excluded={value['excluded']}"


def show(pair, operation):
    root = pair.environment if pair.legacy else pair.logs
    fd = pair.env_fd if pair.legacy else pair.fd
    state = "INDETERMINATE"
    retention = "present" if pair.env_fd is not None else "unexplained absence"
    try:
        cleaned = pair.cleaned()
        if cleaned:
            retention = "REMOVED"
    except (ValueError, TypeError, KeyError, OSError, AttributeError):
        cleaned = None
        retention = "UNKNOWN (clean.json invalid or inconsistent)"
    kind = "legacy" if pair.legacy else pair.marker["kind"]
    try:
        lock(fd, False)
    except BlockingIOError:
        state = "RUNNING or removal in progress"
    run, summary = {}, {}
    bound = {}
    detail = recovery = None
    complete = {}
    guide = None if pair.legacy else {}
    if lookup(pair.recovery):
        try:
            plan = read_plan(pair)
            recover(pair, plan, acquire=False)
            recovery = remainder(pair, plan["operation"], recovered=plan)
            if plan["phase"] == "logs" and pair.logs in pair.remaining:
                recovery += f" | partial removal, {len(pair.remaining[pair.logs])} entries left"
            if cleaned is False:
                retention = "partial removal" if pair.env_fd is not None else "absent during recovery"
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
            recovery = "unverified recovery record " + damage(error)
    try:
        if not pair.legacy and state == "INDETERMINATE":
            complete = record(fd, "complete.json")
            originals = validate_result(fd, pair.marker, complete, guide=guide, bound=bound, archived=True)
            run = originals.get("run.json", {})
            summary = originals.get("summary.json", {})
            state = complete["status"]
        else:
            run = record(fd, "run.json")
            summary = record(fd, "summary.json")
            require(run["run_id"] == summary["run_id"] == root.name, "wrong run")
            if pair.legacy and state == "INDETERMINATE":
                view = historical_view(run, summary)
                legacy_pair(run, view, root.name)
                summary = view
                state = summary["status"]
    except UnsupportedSmoke as error:
        print(safe(f"{root.name} {kind} INDETERMINATE environment={retention}"))
        print("Evidence issue", damage(error))
        return
    except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
        detail = ("legacy originals" if pair.legacy else "complete.json") + " / " + damage(error)
        for value, name in ((run, "run.json"), (summary, "summary.json")):
            if name in bound:
                value.update(bound[name])
            else:
                with contextlib.suppress(OSError, ValueError):
                    value.update(record(fd, name))
    plan = run.get("tests") or {}
    level = plan.get("level") if isinstance(plan, dict) else None
    if level not in ("functional", "acceptance"):
        level = "unknown" if "tests" in run else "install"
    if not run:
        level = "pre-engine" if state in ("FAIL", "INTERRUPTED") else "unknown"
    if not pair.legacy and pair.marker["schema"] == 2 and state in ("PASS", "FAIL", "INTERRUPTED"):
        activity = complete["installs"]
        level = (f"{level} mode=with_smoke phase={complete['failed_phase'] or 'complete'} "
                 f"entered={activity['entered']} children={activity['children']} "
                 f"workers_recovered={complete['workers_recovered']}")
    elif not pair.legacy and pair.marker["schema"] == 2:
        level = "unknown mode=with_smoke"
    if pair.legacy and state in ("PASS", "FAIL", "INTERRUPTED") and any(
            isinstance(row, PreRecovery) for row in [*summary["results"],
            *summary.get("tests", {}).get("auxiliary_installs", {}).values()]):
        level += " historical outcome only, worker recovery unrecorded"
    started = history_start(run.get("started_at"))
    if operation == "show":
        outcome = "FAILED" if state == "FAIL" else state
        deliver(sys.stdout, screen("Saved run", [
            ("Lookup", "Record found"), ("Run", root.name),
            ("Outcome", f"{outcome}   dev {kind}", outcome),
            ("Logs", f"~/{root.parent.name}/{root.name}"), ("Started", started),
            ("Scope", safe(level)), ("Retention", retention)], sys.stdout))
    else:
        outcome = "FAILED" if state == "FAIL" else state
        deliver(sys.stdout, rows([("Run", root.name), ("Started", started), ("Scope", safe(f"{kind} {level}")),
                                  ("Outcome", outcome, outcome), ("Environment", retention)], sys.stdout) + "\n")
    if recovery:
        print("Recovery", safe(recovery))
    # A bound reader rejection can guide inspection even when an original
    # was later lost. It cannot establish a phase, reason or verdict.
    reader_hint = bool(guide and guide.get("verify.json") == "verified"
                       and complete.get("failed_phase") == "reader")
    if detail:
        print("Evidence issue", detail)
        if not pair.legacy and pair.marker["schema"] == 2:
            complete = {}  # Do not display a reason from an unverified integrated record.
    if operation != "list":
        print(safe(f"Evidence {root}"))
        if kind == "verify":
            if state == "INDETERMINATE" and pair.marker["schema"] == 2:
                try:
                    saved = record(fd, "verify.json", diagnostic_marker=pair.marker)
                    if "publication_failure" in saved:
                        print("Unverified at publication |", publication_detail(saved["publication_failure"]))
                    else:
                        print("verify.json present without a verified completion")
                except UnsupportedSmoke as error:
                    print("Evidence issue", "verify.json /", damage(error))
                except FileNotFoundError:
                    print("verify.json missing")
                except (ValueError, TypeError, KeyError, OSError) as error:
                    print("Unverified diagnostic", "verify.json /", damage(error))
            show_verification(pair, complete, run, summary, state in ("PASS", "FAIL", "INTERRUPTED")
                              and cleaned is not None and (cleaned or pair.env_fd is not None) and not recovery)
        if pair.env_fd is not None:
            print(safe(f"Environment {pair.environment}"))
        tests = summary.get("tests")
        if state not in ("PASS", "FAIL", "INTERRUPTED"):
            tests = None  # Unbound policy counts do not establish activity.
        outcome = summary.get("status")
        print("Raw outcome", outcome if outcome in ("PASS", "FAIL", "INTERRUPTED") else "unavailable")
        if not pair.legacy and state in ("PASS", "FAIL", "INTERRUPTED"):
            print(safe(f"Engine {complete['engine']} Reader {complete['reader']} Exit {complete['code']}"))
        if isinstance(tests, dict):
            print("Policy", history_verdict(tests.get("policy_result")),
                  "Full", history_verdict(tests.get("full_acceptance"), full=True))
        try:
            print("Registry", compatibility(run, kind))
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
            print("Registry unknown", damage(error))
        files = {"run.json", "summary.json", "summary.txt", "results.jsonl"}
        if not pair.legacy:
            files.add("complete.json")
        if kind == "verify":
            files.update(("verify.log", "verify.json"))
        try:
            if state != "RUNNING or removal in progress" and (
                    (summary and summary.get("status") != "PASS") or complete.get("code") or detail):
                for line in failure_lines(fd, run, summary, complete.get("failed_phase"), complete.get("reason"),
                                          trusted=state in ("PASS", "FAIL", "INTERRUPTED"), guide=guide,
                                          bound=bool(bound), reader_hint=reader_hint):
                    print(line)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
            print("Incomplete details", damage(error))
        if operation == "logs":
            files.update(guide or {})
            files.update(history_logs(summary))
        for name in sorted(files):
            print(log_label(name) or "Log name withheld", log_status(fd, name, guide))
        info = lookup(root / "logs")
        print("logs", "directory" if info is not None and stat.S_ISDIR(info.st_mode) else "missing or unsafe")


def inspect_history(home, identifier, args):
    with contextlib.ExitStack() as stack:
        pair = Pair(home, identifier, stack)
        if args.operation in ("clean", "purge"):
            outside(home)
            try:
                return manual(pair, args)
            except (OSError, ValueError, RuntimeError) as error:
                # Inventory and store checks can fail on unmanaged names.
                # Only fixed, actionable messages may cross this boundary.
                if type(error) is ValueError and str(error) in (
                        "Confirmation requires a terminal", "Confirmation ended at EOF. No changes made.",
                        "Cannot verify a confirmation terminal shared with stdin",
                        "removal not approved", "legacy clean cannot preserve evidence",
                        "resume the original removal operation", "unexplained environment absence",
                        "worker cleanup unconfirmed", "case cleanup unconfirmed", "standard output unavailable",
                        "no verified run", "implicit historical receipts are read-only"):
                    raise
                raise ValueError("removal failed: " + damage(error)) from None
            except (KeyError, TypeError, AttributeError, IndexError, EOFError, OverflowError) as error:
                raise ValueError("invalid removal evidence or missing approval") from error
        try:
            pair.inspect(diagnostic=True)
            show(pair, args.operation)
        except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as error:
            raise ValueError("invalid history identity") from error
    return 0


def history(home, args):
    if args.operation not in ("clean", "purge"):
        require(sys.stdout is not None, "standard output unavailable")
    if args.operation != "list":
        return inspect_history(home, args.id, args)
    ids = set()
    code = 0
    for root in (home / LOGS, home / RUNS):
        try:
            if lookup(root):
                with opened_directory(root, expected=directory(root, private=True)) as fd:
                    ids.update(name for name in os.listdir(fd) if ID.fullmatch(name))
        except (ValueError, OSError) as error:
            print(root.name, "unavailable", damage(error))
            code = 1
    if not code and not ids:
        deliver(sys.stdout, screen("Saved runs", [("Runs", "No saved runs")], sys.stdout))
    for identifier in sorted(ids, reverse=True):
        try:
            inspect_history(home, run_id(identifier), args)
        except (ValueError, OSError, OverflowError) as error:
            print(identifier, "unavailable", damage(error))
            code = 1
    return code


def check_store(home, stack):
    """Reject unrecognized store data before preparing any removal journal."""
    directory(home, private=True)
    require(set(os.listdir(home)) <= {".local", ".cache"}, "unmanaged home data")
    for name in os.listdir(home):
        directory(home / name)
        require(set(os.listdir(home / name)) <= {"kervlo"}, "unmanaged home entry")
    store = Store(home, cache=True)
    if not stack.enter_context(store.locked(True)):
        require(not lookup(store.cache), "unlocked cache")
        return
    require(set(os.listdir(store.root)) <= {MARKER, GENERATION, "active", "packages", "profiles", "state"}
            and set(os.listdir(store.state)) == {"lock", "staging"}, "unknown store content")
    store.active()
    retained(store)
    for build, _ in store.builds():
        store.record(build, verify=True)
    _, preserved = cleanup_plan(store)
    require(not preserved, "unmanaged cache data")


def signature(info):
    fields = inode(info) + [stat.S_IFMT(info.st_mode)]
    if not stat.S_ISDIR(info.st_mode):
        fields.extend([info.st_ctime_ns, info.st_size])
    return fields


def private_directory(path):
    # Remain checkable after partial deletion, without reopening a store
    # whose lock or ownership markers may already have been removed.
    return re.fullmatch(
        r"auxiliary-[a-z][a-z0-9-]*|(?:auxiliary-[a-z][a-z0-9-]*/)?home(?:/\.local/kervlo"
        r"(?:/state(?:/staging(?:/stage-[a-z0-9_]{8})?)?|/packages(?:/[^/]+(?:/[^/]+)?)?|/profiles)?"
        r"|/\.cache/kervlo(?:/downloads|/work(?:/work-[a-z0-9_]{8})?)?)?", path) is not None


def check_directory_mode(info, key, modes, partial):
    if modes is None:
        return  # Older journals still require private roots on every open.
    mode = stat.S_IMODE(info.st_mode)
    approved = modes[key]
    # An interrupted descent may already have added owner write.
    require(type(approved) is int and (mode == approved or partial and mode == approved | stat.S_IWUSR),
            "directory permissions changed after approval")


def check_removal_root(fd):
    # Unlike installed subdirectories a run root is never made writable
    # during descent. Check both IDs before removing either one's contents.
    info = os.fstat(fd)
    require(info.st_uid == UID and stat.S_IMODE(info.st_mode) == 0o700, "unsafe run root permissions")
    return info


def inventory(fd, *, logs=False, capture=None, approved=None, partial=False):
    """Pin every removable entry. Never descend through a link or across a device."""
    device = check_removal_root(fd).st_dev
    entries = {}

    def visit(parent, prefix):
        for name in sorted(os.listdir(parent)):
            path = prefix + name
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            mode = info.st_mode
            require(info.st_uid == UID and info.st_dev == device, "foreign removal entry")
            if stat.S_ISDIR(mode):
                require(not mode & 0o7022, "unsafe directory")
                if capture is not None:
                    capture[path] = stat.S_IMODE(mode)
                check_directory_mode(info, path, approved, partial)
                with child_directory(parent, name, private=private_directory(path)) as child:
                    require(os.path.samestat(info, os.fstat(child)), "replaced directory")
                    visit(child, path + "/")
            elif stat.S_ISLNK(mode):
                require(not logs and "/.local/kervlo/" in path, "unexpected link")
            else:
                require(stat.S_ISREG(mode) and info.st_nlink == 1 and not mode & 0o7022, "unsafe file")
            entries[path] = signature(info)
    visit(fd, "")
    return entries


def check_host_entries(complete, entries):
    names = {"diagnostics", "diagnostics/host.json"}
    saved = complete.get("host_entries", {})
    require(type(saved) is dict and saved.keys() <= names and (not saved or "diagnostics" in saved)
            and wire(saved) == wire({key: entries[key] for key in names & entries.keys()}),
            "unverified host diagnostics")


def check_initial_only(pair, complete, run, entries, logs, retry):
    """A sealed engine entry with no attempt to publish a summary."""
    activity = complete["installs"]
    require(complete["summary_attempted"] is False and activity["recovered"] is True
            and complete["engine"] == dict(status="NO_RETURN", code=None)
            and complete["reader"] == dict(status="NOT_RUN", code=None)
            and complete["failed_phase"] == "engine" and complete["code"] in (1, 130),
            "unproven single original")
    created = complete["created"]
    packages = [row["package"] for row in run["planned_builds"]]
    count = activity["children"]
    require(all(re.fullmatch("[a-z][a-z0-9-]*", name) for name in packages)
            and created.keys() <= {"results.jsonl", *("logs/" + name + ".log" for name in packages)}
            and (not count or "results.jsonl" in created and
                 all("logs/" + name + ".log" in created for name in packages[:count])), "unknown install scope")
    if logs:
        files = files_for_early(pair, pair.cleaned()) | {"run.json"} | created.keys()
        require(entries.keys() == files | complete.get("host_entries", {}).keys()
                and all(info[2] == (stat.S_IFDIR if name in ("logs", "diagnostics") else stat.S_IFREG)
                        for name, info in entries.items()), "unrecognized initial evidence")
    else:
        require(all(key in (ROLE, "home") or key.startswith("home/") for key in entries), "unknown environment")
        if not count and "home" in entries:
            require(empty_child(pair.env_fd, "home"), "unexpected installation")
        if not retry:
            check_store(pair.environment / "home", pair.stack)


def check_scope(pair, fd, entries, logs, *, retry=False, recovery=None):
    """Derive removable names from the producer and independently bound originals."""
    root = pair.logs if logs else pair.environment
    evidence = pair.env_fd if pair.legacy else pair.fd
    files = set() if pair.legacy else {ROLE}
    directories = set()
    if not logs:
        directories.add("home")
    if logs or pair.legacy:
        directories.add("logs")
        if not pair.legacy:
            files.add("complete.json")
            if pair.marker["kind"] == "verify":
                files.update(("verify.log", "verify.json"))
            if pair.cleaned():
                files.add("clean.json")

    deleting_logs = recovery is not None and recovery["phase"] == "logs" and recovery["operation"] == "purge"
    if pair.legacy:
        legacy_identity(record(evidence, "run.json"), root.name)
    if logs and deleting_logs and "initial" in recovery["scopes"][LOGS]:
        approved = recovery["scopes"][LOGS]
        require(pair.marker["schema"] == 2 and ROLE in entries and recovery["schema"] == 3
                and all(stamp == approved["entries"][key] for key, stamp in entries.items())
                and ("complete.json" in entries or entries.keys() <= {ROLE, "run.json"}),
                "unproven single-original removal tail")
        if "complete.json" in entries:
            require("run.json" in entries and identity_hash(record(fd, "complete.json")) == approved["initial"],
                    "changed initial completion")
        return
    if logs and deleting_logs and "early" in recovery["scopes"][LOGS]:
        check_early_tail(pair, entries, recovery)
        return
    if deleting_logs and (logs or pair.legacy) and set(os.listdir(evidence)) <= {"run.json", ROLE}:
        # Only the final identity files may survive deletion of the summary.
        require(set(os.listdir(fd)) <= ({"run.json"} if pair.legacy else {"run.json", ROLE}),
                "unproven removal tail")
        return
    complete = None
    if not pair.legacy and lookup(pair.logs / "complete.json"):
        complete = record(pair.fd, "complete.json")
        if not deleting_logs or not logs or not complete["originals"]:
            originals = validate_result(pair.fd, pair.marker, complete, archived=True)
            if logs and ("host_entries" in complete or set(originals) == {"run.json"}):
                check_host_entries(complete, entries)
            if pair.marker["schema"] == 2:
                require(complete["smoke"]["recovered"] is True and complete["smoke"]["cleaned"] is True
                        and complete["installs"]["recovered"] is True and complete["workers_recovered"] is True,
                        "worker or copy recovery unconfirmed")
                if set(originals) == {"run.json"}:
                    check_initial_only(pair, complete, originals["run.json"], entries, logs, retry)
                    return
            if not originals:
                require(complete["engine"]["status"] == "NOT_RUN" and complete["code"] in (1, 130)
                        and not complete["created"] and (pair.env_fd is not None or recovery is not None or pair.cleaned())
                        and (pair.env_fd is None or (set(os.listdir(pair.env_fd)) <= {ROLE, "home"}
                             and (recovery is not None and not lookup(pair.environment / "home") or
                                  empty_child(pair.env_fd, "home"))))
                        and set(os.listdir(pair.fd)) == files_for_early(pair, pair.cleaned())
                        and empty_child(pair.fd, "logs"), "unproven early failure")
                return identity_hash(complete)
    require(pair.legacy or complete is not None or deleting_logs, "missing completion proof")
    run = record(evidence, "run.json")
    summary = record(evidence, "summary.json")
    require(run["run_id"] == summary["run_id"] == root.name and summary["status"] in ("PASS", "FAIL", "INTERRUPTED")
            and run["execution_fingerprint"] == summary["execution_fingerprint"]
            and run["planned_builds"] == summary["planned_builds"]
            and ("tests" in run) == ("tests" in summary), "unproven run ownership")
    if pair.legacy:
        legacy_pair(run, summary, root.name)
        # A missing status cannot be distinguished from a stripped modern
        # field. A validated prior approval still binds unchanged survivors.
        require(retry and recovery is not None or not any(implicit_receipt(run, row) for row in summary["results"]),
                "implicit historical receipts are read-only")
        require([item["package"] for item in run["planned_builds"]] ==
                [item["package"] for item in summary["results"] if item["status"] != "SKIPPED"],
                "inconsistent legacy evidence")
    else:
        require(all(item[key] == pair.marker[key] for item in (run, summary) for key in ("generation", "kind")),
                "inconsistent command evidence")
    tests = summary.get("tests", {})
    auxiliary = tests.get("auxiliary_installs", {})
    diagnostics = [summary.get("runner_error"), summary.get("reason"),
                   tests.get("runner_error"), *tests.get("runner_errors", [])]
    for row in [*summary["results"], *auxiliary.values()]:
        require(type(row["child_started"]) is bool and (not row["child_started"] or row.get("cleanup_confirmed") is True),
                "worker cleanup unconfirmed")
        diagnostics.append(row.get("runner_error"))
    for diagnostic in diagnostics:
        require(diagnostic is None or type(diagnostic) is str and not any(fragment in diagnostic for fragment in (
            "worker cleanup may be incomplete", "child worker cleanup unconfirmed", "auxiliary worker cleanup unconfirmed",
            "cannot establish child input integrity or worker cleanup")), "worker cleanup unconfirmed")
    if "tests" in run:
        # A shortened list, including an empty replacement, cannot prove cleanup.
        cases = tests["cases"]
        require(len(cases) == len(run["tests"]["cases"]) and all(
            (row["package"], row["id"]) == tuple(case[:2]) and row.get("cleanup") is True
            for row, case in zip(cases, run["tests"]["cases"], strict=True)), "case cleanup unconfirmed")
    plan = run.get("tests", {})
    require(set(auxiliary) <= set(plan.get("auxiliary", [])) & set(plan.get("tools", [])), "unexpected auxiliary")
    if tests:
        require(tests["level"] == plan["level"] and tests["level"] in ("functional", "acceptance"),
                "unexpected test level")
        directories.add("tests")
    for name, row in auxiliary.items():
        require(re.fullmatch("[a-z][a-z0-9-]*", name) and row["package"] == name, "invalid auxiliary name")
        prefix = "auxiliary-" + name
        directories.add(prefix)
        if not logs:
            directories.add(prefix + "/home")
        if logs or pair.legacy:
            directories.add(prefix + "/logs")

    if not logs:
        for row in summary["results"]:
            if row.get("prefix"):
                package, version, build_id = row["build"]
                require(package == row["package"] and version == row["version"]
                        and re.fullmatch("[a-z][a-z0-9-]*", package) and "/" not in version
                        and re.fullmatch("[a-f0-9]{64}", build_id)
                        and row["prefix"] == str(root / "home/.local/kervlo/packages" / package / (version + "-" + build_id)),
                        "wrong installation location")
        if pair.legacy:
            require(any(row.get("prefix") and Path(row["prefix"]).is_relative_to(root / "home/.local/kervlo/packages")
                        for row in summary["results"]), "insufficient legacy provenance")
    homes = ["home", *sorted("auxiliary-" + n + "/home" for n in auxiliary)] if not logs else []
    if logs or pair.legacy:
        if not pair.legacy and complete is None:
            # Only the identity tail can outlive a verified completion during purge.
            require(deleting_logs and "complete.json" in recovery["scopes"][LOGS]["entries"]
                    and entries.keys() <= {ROLE, "run.json", "summary.json"}, "unbound evidence writers")
        files.update(("run.json", "summary.json", "summary.txt", "results.jsonl"))
        files.update(installation_logs(run, summary, complete["created"] if complete else {}))
        if tests:
            directories.update("tests/" + name for name in plan["targets"])
            files.add("tests/events.jsonl")
            planned = {(pkg, key) for pkg, key, *_ in plan["cases"]}
            for row in tests["cases"]:
                require((row["package"], row["id"]) in planned, "unplanned case")
                path = "tests/{package}/{id}.log".format(**row)
                if row.get("log") == path or (complete and path in complete["created"]):
                    files.add(path)
        if complete:
            files -= {path for path in files if path.endswith((".log", ".jsonl")) and path != "verify.log"
                      and path not in complete["created"]}
        if "host_diagnostics" in summary:
            directories.add("diagnostics")
            if summary["host_diagnostics"]["path"] == "diagnostics/host.json":
                files.add("diagnostics/host.json")
        for row in [*summary["results"], *auxiliary.values()]:
            base = "diagnostics/" + row["package"]
            diagnostics = row.get("diagnostics", {})
            if row["child_started"] and row["status"] != "PASS" and diagnostics.get("directory") == base:
                directories.add(base)
                for relative in diagnostics["collected_files"]:
                    item = Path(relative)
                    require(relative in ("metadata.json", "audit.json") or (
                        2 <= len(item.parts) <= MAX_DEPTH and item.parts[0] == "work"
                        and ".." not in item.parts and item.name in CONFIG_FILES), "unexpected diagnostic")
                    path = Path(base) / item
                    files.add(str(path))
                    directories.update(str(parent) for parent in path.parents)
    for path, stamp in entries.items():
        if any(path.startswith(home + "/") for home in homes):
            continue
        require((path in directories and stamp[2] == stat.S_IFDIR)
                or (path in files and stamp[2] == stat.S_IFREG), "unmanaged run entry or wrong type")
    for home in homes:
        if home in entries and not retry:
            check_store(root / home, pair.stack)


def empty_child(fd, name):
    with child_directory(fd, name, private=True) as child:
        return not os.listdir(child)


def files_for_early(pair, cleaned):
    files = {ROLE, "logs", "complete.json"}
    if pair.marker["kind"] == "verify":
        files.update(("verify.log", "verify.json"))
    if cleaned:
        files.add("clean.json")
    return files


def check_early_tail(pair, entries, plan):
    """Only peers removed before the pinned completion can already be missing."""
    require(plan["schema"] == 3 and plan["operation"] == "purge" and plan["phase"] == "logs"
            and pair.env_fd is None and not lookup(pair.environment), "wrong early removal phase")
    scope = plan["scopes"][LOGS]
    approved = scope["entries"]
    require(set(approved) == files_for_early(pair, RUNS not in plan["scopes"])
            and all(stamp[2] == (stat.S_IFDIR if path == "logs" else stat.S_IFREG)
                    for path, stamp in approved.items())
            and ROLE in entries and all(wire(v) == wire(approved[k]) for k, v in entries.items()),
            "invalid early inventory")
    if "complete.json" not in entries:
        require(set(entries) == {ROLE}, "missing early completion")
        return
    complete = record(pair.fd, "complete.json")
    require(identity_hash(complete) == scope["early"] and complete["originals"] == {}
            and complete["engine_started"] is False and complete["reader_started"] is False
            and complete["code"] in (1, 130) and not complete["created"]
            and all(complete[key] == pair.marker[key] for key in ("kind", "generation", "run_id")),
            "changed early completion")
    if "logs" in entries:
        require(empty_child(pair.fd, "logs"), "nonempty early logs")
    if "verify.json" in entries:
        final = record(pair.fd, "verify.json", complete["verification"])
        require(wire(final) == wire({k: v for k, v in complete.items() if k != "verification"}),
                "changed early verification")
    if "verify.log" in entries:
        check_log(pair.fd, complete["log"])


def lock_remainders(pair, entries):
    """Partial stores may lack their marker. Never initialize or repair them."""
    homes = [key for key in entries if key == "home" or re.fullmatch("auxiliary-[a-z0-9-]+/home", key)]
    for home in sorted(homes, key=lambda path: (path != "home", path)):
        key = home + "/.local/kervlo/state/lock"
        if key not in entries:
            # The lock is the last leaf removed. Only empty ancestors can survive.
            require(all(path in {str(p) for p in Path(key).parents}
                        for path in entries if path.startswith(home + "/")), "unlocked store remainder")
            continue
        parent = pair.env_fd
        with contextlib.ExitStack() as handles:
            for part in key.split("/")[:-1]:
                parent = handles.enter_context(child_directory(parent, part))
            fd = os.open("lock", os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            pair.stack.callback(os.close, fd)
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
                and signature(info) == entries[key], "changed recovery lock")
        lock(fd, True)


def defer_retirement_interrupts(stack):
    # Delay delivery across the last identity unlink and rmdir, or across
    # the clean receipt write. The final stack also protects journal unlink.
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    stack.callback(signal.pthread_sigmask, signal.SIG_SETMASK, previous)


def remove_tree(parent, name, expected, entries, checkpoint, legacy=False, after_homes=None, env_pair=None,
                *, modes=None, resume=False, final_stack=None):
    """Use only enumerated names and re-open every directory relative to a pinned parent."""
    def descend(fd, prefix, only=None):
        def priority(item):
            if prefix.endswith("home/") and item == ".local":
                return 6
            if prefix.endswith("home/.local/kervlo/") and item == "state":
                return 6
            if prefix.endswith("home/.local/kervlo/state/") and item == "lock":
                return 6
            if item == "home" or item.startswith("auxiliary-"):
                return 0
            return {"complete.json": 2, "summary.json": 3, "run.json": 4, ROLE: 5}.get(item, 1)
        for child in sorted(os.listdir(fd), key=priority):
            if only and only != child:
                continue
            checkpoint()
            key = prefix + child
            before = os.stat(child, dir_fd=fd, follow_symlinks=False)
            require(signature(before) == entries.get(key)
                    and before.st_uid == UID, "entry replaced during removal")
            if stat.S_ISDIR(before.st_mode):
                with child_directory(fd, child, private=private_directory(key)) as held:
                    require(os.path.samestat(before, os.fstat(held)), "directory changed")
                    check_directory_mode(os.fstat(held), key, modes, resume)
                    if not before.st_mode & stat.S_IWUSR and os.listdir(held):
                        os.fchmod(held, stat.S_IMODE(before.st_mode) | stat.S_IWUSR)
                    descend(held, key + "/")
                current = os.stat(child, dir_fd=fd, follow_symlinks=False)
                require(os.path.samestat(before, current) and current.st_uid == UID
                        and not current.st_mode & (0o7077 if private_directory(key) else 0o7022), "path changed")
                check_directory_mode(current, key, modes, True)
                home = env_pair is not None and key == "home"
                if home and env_pair.environment / "home" in env_pair.anchors:
                    held_home = env_pair.anchors[env_pair.environment / "home"]
                    require(os.path.samestat(before, os.fstat(held_home)), "home anchor changed")
                os.rmdir(child, dir_fd=fd)
                if home:
                    require(child not in os.listdir(fd), "home removal incomplete")
                    # ExitStack still owns the handle and the store locks.
                    env_pair.anchors.pop(env_pair.environment / "home", None)
                    env_pair.home_removed = True
            else:
                if not prefix and child == ("run.json" if legacy else ROLE):
                    require(set(os.listdir(fd)) == {child}, "identity must be last")
                    check_removal_root(fd)
                    defer_retirement_interrupts(final_stack if final_stack is not None else local)
                os.unlink(child, dir_fd=fd)

    with contextlib.ExitStack() as local:
        with child_directory(parent, name, private=True) as fd:
            require(inode(check_removal_root(fd)) == expected, "run replaced")
            if legacy:
                descend(fd, "", only="home")
                for auxiliary in os.listdir(fd):
                    if auxiliary.startswith("auxiliary-"):
                        with child_directory(fd, auxiliary, private=True) as aux:
                            require(signature(os.fstat(aux)) == entries[auxiliary], "auxiliary replaced")
                            descend(aux, auxiliary + "/", only="home")
                after_homes()
            descend(fd, "")
        require(inode(os.stat(name, dir_fd=parent, follow_symlinks=False)) == expected, "run changed")
        os.rmdir(name, dir_fd=parent)
        require(name not in os.listdir(parent), "removal incomplete")


def check_diagnostic_entries(fd, entries, legacy):
    """Bind surviving optional evidence before its first inclusion in a purge."""
    if "diagnostics/host.json" in entries:
        require(not legacy, "unverified legacy host diagnostics")
        check_host_entries(record(fd, "complete.json"), entries)
    packages = {path for path in entries if path.startswith("diagnostics/") and path != "diagnostics/host.json"}
    if not packages:
        return
    summary = record(fd, "summary.json")
    auxiliary = summary.get("tests", {}).get("auxiliary_installs", {})
    manifests = {row["package"]: row.get("diagnostics", {}) for row in [*summary["results"], *auxiliary.values()]}
    for path in packages:
        _, name, *parts = path.split("/")
        manifest = manifests[name]
        relative = "/".join(parts) or "."
        require(manifest.get("directory") == "diagnostics/" + name
                and wire(manifest.get("entries", {}).get(relative)) == wire(entries[path]),
                "unverified package diagnostics")


def removal_plan(pair, operation):
    scopes = {}
    for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
        if fd is None:
            continue
        logs = path == pair.logs
        if logs and operation == "clean":
            # Retained logs are checked separately and never enter the deletion set.
            continue
        modes = {}
        entries = inventory(fd, logs=logs, capture=modes)
        early = check_scope(pair, fd, entries, logs)
        if operation == "purge" and (logs or pair.legacy):
            check_diagnostic_entries(fd, entries, pair.legacy)
        scope = dict(root=inode(os.fstat(fd)), entries=entries, modes=modes)
        if not pair.legacy and pair.marker["schema"] == 2:
            complete = record(pair.fd, "complete.json")
            require(complete["workers_recovered"] is True, "missing worker proof")
            scope["recovery_digest"] = identity_hash(complete)
        if logs and pair.env_fd is None:
            require(pair.cleaned(), "missing clean proof")
            scope["clean"] = clean_binding(pair, entries)
        if logs and early:
            scope["early"] = early
        if logs and pair.marker["schema"] == 2 and "run.json" in entries and "summary.json" not in entries:
            scope["initial"] = identity_hash(record(fd, "complete.json"))
        if not logs and not pair.legacy and operation == "clean":
            observed = inventory(pair.fd, logs=True)
            check_scope(pair, pair.fd, observed, True)
            if pair.marker["schema"] == 2:
                scope["evidence"] = identity_hash(observed)
        scopes[path.parent.name] = scope
    plan = dict(schema=3, operation=operation, run_id=pair.logs.name, marker=pair.marker,
                legacy=pair.legacy, scopes=scopes, phase="environment")
    plan["binding"] = plan_binding(plan)
    return plan


def clean_binding(pair, entries):
    stamp = entries["clean.json"]
    require(len(stamp) == 5 and all(type(n) is int for n in stamp) and stamp[2] == stat.S_IFREG,
            "invalid approved clean proof")
    return identity_hash([dict(pair.marker, removed=True), stamp])


def logs_only_purge(pair, plan):
    if pair.legacy or RUNS in plan["scopes"]:
        return False
    require(plan["schema"] == 3 and plan["operation"] == "purge" and set(plan["scopes"]) == {LOGS}
            and pair.env_fd is None and not lookup(pair.environment), "wrong logs-only scope")
    scope = plan["scopes"][LOGS]
    require(scope["clean"] == clean_binding(pair, scope["entries"])
            and (pair.cleaned() or plan["phase"] == "logs"), "unproven prior clean")
    return True


def plan_binding(plan):
    fields = [plan["operation"], plan["marker"], plan["scopes"]]
    if plan["schema"] == 3:
        fields.extend((plan["run_id"], plan["legacy"], plan["phase"]))
    return identity_hash(fields)


def read_plan(pair, expected=None):
    parent = pair.parents[pair.environment.parent]
    with regular_file(parent, pair.recovery.name, expected) as stream:
        stamp = signature(os.fstat(stream.fileno()))
        require(pair.seals.setdefault(pair.recovery, stamp) == stamp, "removal record replaced")
        plan = read_json(pair.recovery.name, 512 << 20, "removal plan", fd=parent)
        require(signature(os.fstat(stream.fileno())) == stamp, "removal record changed")
    return plan


def persist(pair, plan):
    parent = pair.parents[pair.environment.parent]
    temp = pair.recovery.name + "-" + secrets.token_hex(8)
    payload = wire(plan)
    with exclusive_file(parent, temp) as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
        written = os.fstat(stream.fileno())
    require(read_json(temp, 512 << 20, "removal plan", fd=parent) == plan and
            signature(os.stat(temp, dir_fd=parent, follow_symlinks=False)) == signature(written),
            "invalid removal plan")
    if plan["phase"] == "environment":
        publish_once(parent, temp, pair.recovery.name)
    else:
        require(signature(os.stat(pair.recovery.name, dir_fd=parent, follow_symlinks=False))
                == pair.seals[pair.recovery], "removal record changed before transition")
        os.replace(temp, pair.recovery.name, src_dir_fd=parent, dst_dir_fd=parent)
        del pair.seals[pair.recovery]
    require(read_plan(pair, written) == plan, "recovery record changed")


def recheck(pair, plan, *, partial=True):
    require(type(plan["schema"]) is int and plan["schema"] in (2, 3)
            and plan["binding"] == plan_binding(plan)
            and plan["phase"] in ("environment", "logs")
            and plan["operation"] in ("clean", "purge"), "invalid removal phase")
    require(plan["run_id"] == pair.logs.name and wire(plan["marker"]) == wire(pair.marker) and plan["legacy"] is pair.legacy,
            "wrong removal identity")
    pair.validate()
    if not pair.legacy and pair.marker["schema"] == 2:
        proofs = {scope["recovery_digest"] for scope in plan["scopes"].values()}
        require(plan["schema"] == 3 and len(proofs) == 1 and re.fullmatch("[a-f0-9]{64}", next(iter(proofs))),
                "missing approved recovery evidence")
        if lookup(pair.logs / "complete.json"):
            complete = record(pair.fd, "complete.json")
            require(complete["workers_recovered"] is True and identity_hash(complete) in proofs,
                    "unrecovered workers")
        else:
            require(plan["phase"] == "logs" and set(os.listdir(pair.fd)) <= {ROLE, "run.json", "summary.json"},
                    "missing worker proof before log retirement")
    pair.cleaned()  # Any present proof must remain valid through approval.
    if not pair.legacy and pair.marker["schema"] == 2 and plan["operation"] == "clean":
        observed = inventory(pair.fd, logs=True)
        if pair.cleaned():
            observed.pop("clean.json")
        require(identity_hash(observed) == plan["scopes"][RUNS]["evidence"], "changed approval evidence")
    require(plan["phase"] == "environment" or (plan["operation"] == "purge" and
            (pair.legacy or pair.env_fd is None)),
            "contradictory recovery phase")
    require(plan["scopes"].keys() <= {RUNS, LOGS} and (RUNS in plan["scopes"] or logs_only_purge(pair, plan)),
            "unknown recovery scope")
    require((LOGS in plan["scopes"]) == (not pair.legacy and plan["operation"] == "purge")
            and (pair.env_fd is None or RUNS in plan["scopes"]),
            "incomplete removal scope")
    if not pair.legacy:
        for key, role in ((RUNS, "environment"), (LOGS, "logs")):
            if key in plan["scopes"]:
                require(wire(plan["scopes"][key]["root"]) == wire(pair.marker[role]), "wrong approved root")
    for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
        if fd is None:
            require(not lookup(path), "unexpected run entry")
        elif path.parent.name in plan["scopes"]:
            scope = plan["scopes"][path.parent.name]
            current = inventory(fd, logs=path == pair.logs, approved=scope.get("modes"), partial=partial)
            if plan["phase"] == "logs" and pair.legacy:
                require(not any(key == "home" or key.endswith("/home") for key in current), "legacy home remains")
            if path == pair.logs and plan["phase"] == "environment":
                require(current == scope["entries"], "evidence changed before environment removal")
            require(partial or current == scope["entries"], "removal scope changed")
            require(inode(os.fstat(fd)) == scope["root"] and all(wire(scope["entries"].get(k)) == wire(v)
                    for k, v in current.items()), "unverified removal remainder")


def retained_evidence(pair, plan):
    # Clean leaves the log tree out of the removal inventory. After the
    # environment disappears no remaining removal scope can prove the logs.
    require(not pair.legacy and pair.env_fd is None and not lookup(pair.environment)
            and read_plan(pair) == plan, "clean recovery changed")
    pair.validate()
    check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)
    pair.validate()
    require(not lookup(pair.environment) and read_plan(pair) == plan, "clean recovery replaced")


def recover(pair, plan, *, acquire):
    pair.remaining = {}
    recheck(pair, plan)
    if plan["operation"] == "clean" and pair.env_fd is None:
        retained_evidence(pair, plan)
    elif plan["operation"] == "clean":
        check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)
    for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
        if fd is None or path.parent.name not in plan["scopes"]:
            continue
        entries = inventory(fd, logs=path == pair.logs)
        pair.remaining[path] = entries
        if path == pair.environment and acquire:
            lock_remainders(pair, entries)
        check_scope(pair, fd, entries, path == pair.logs, retry=True, recovery=plan)
    recheck(pair, plan)


def apply(pair, plan, checkpoint, resume=False, verify=None):
    def after_homes():
        require(read_plan(pair) == plan, "removal plan changed before log deletion")
        if plan["phase"] == "environment":
            plan["phase"] = "logs"
            plan["binding"] = plan_binding(plan)
            persist(pair, plan)

    inventory_names = pair.remaining if resume else {path: plan["scopes"][path.parent.name]["entries"]
        for path in (pair.environment, pair.logs) if path.parent.name in plan["scopes"]}
    recheck(pair, plan, partial=resume)
    if resume:
        for path, entries in inventory_names.items():
            fd = pair.fd if path == pair.logs else pair.env_fd
            require(inventory(fd, logs=path == pair.logs) == entries, "remainder changed after approval")
    checkpoint()
    if not resume:
        persist(pair, plan)
    recheck(pair, plan, partial=resume)
    parent = pair.parents[pair.environment.parent]
    for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
        if path == pair.logs:
            if pair.legacy:
                break
            if fd is not None:
                pair.validate()
                require(same_directory(path, fd) and wire(record(fd, ROLE)) == wire(pair.marker), "log identity changed")
            require(not lookup(pair.environment), "environment remains")
            if plan["operation"] == "clean":
                retained_evidence(pair, plan)
                if not lookup(pair.logs / "clean.json"):
                    defer_retirement_interrupts(pair.stack)
                    write_record(pair.fd, "clean.json", dict(pair.marker, removed=True))
                require(pair.cleaned(), "cannot prove removal")
                break
            recheck(pair, plan, partial=resume)
            after_homes()
        if fd is None:
            continue
        checkpoint()
        scope = plan["scopes"][path.parent.name]
        require(read_plan(pair) == plan and same_directory(path.parent, pair.parents[path.parent]), "scope changed")
        require(inventory(fd, logs=path == pair.logs) == inventory_names[path], "changed removal selection")
        if path == pair.logs and "early" in scope:
            check_early_tail(pair, inventory_names[path], plan)
        if plan["operation"] == "clean":
            check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)
            pair.validate()
        if verify:
            verify()
        elif path == pair.environment and not pair.legacy:
            # Clean excludes the log tree from its deletion inventory. Reopen
            # the independent worker and ownership records after the prompt.
            check_scope(pair, fd, inventory_names[path], False, retry=True, recovery=plan if resume else None)
        remove_tree(pair.parents[path.parent], path.name, scope["root"], scope["entries"], checkpoint,
                    pair.legacy, after_homes, pair if path == pair.environment and not pair.legacy else None,
                    modes=scope.get("modes"), resume=resume,
                    final_stack=pair.stack if path == pair.logs or pair.legacy else None)
        if path == pair.environment:
            pair.env_fd = None
            pair.anchors.pop(pair.environment, None)
            if not pair.legacy:
                checkpoint()
    require(read_plan(pair) == plan, "removal record replaced")
    os.unlink(pair.recovery.name, dir_fd=parent)


def automatic_clean(pair, checkpoint, verify):
    lock(pair.env_fd, True)
    plan = removal_plan(pair, "clean")
    verify()
    apply(pair, plan, checkpoint, verify=verify)


def manual(pair, args):
    resume = lookup(pair.recovery) is not None
    pair.inspect()
    require(not pair.legacy or args.operation == "purge", "legacy clean cannot preserve evidence")
    cleaned = pair.cleaned()
    if not resume and cleaned and args.operation == "clean":
        lock(pair.fd, True)
        pair.validate()
        require(pair.cleaned() and not lookup(pair.recovery), "clean proof changed")
        check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True)
        pair.validate()
        require(pair.cleaned() and not lookup(pair.recovery), "clean proof changed during inspection")
        deliver(sys.stdout, rows([("Unchanged", "Environment already removed")], sys.stdout) + "\n")
        return 0
    require(sys.stdout is not None, "standard output unavailable")
    if not resume:
        require(pair.env_fd is not None or cleaned, "unexplained environment absence")
    if pair.fd is not None:
        lock(pair.fd, True)
    if pair.env_fd is not None:
        lock(pair.env_fd, True)
    if resume:
        plan = read_plan(pair)
        require(plan["operation"] == args.operation, "resume the original removal operation")
        recover(pair, plan, acquire=True)
    else:
        plan = removal_plan(pair, args.operation)
    items = [("Request", f"dev runs {args.operation} {pair.logs.name}", "copy")]
    for path in (pair.environment, pair.logs):
        if path.parent.name in plan["scopes"]:
            items.append(("Remove" if lookup(path) else "Absent", safe(path), "copy"))
    items.append(("Evidence", "Keep" if args.operation == "clean" else "Delete"))
    if pair.marker and pair.marker["schema"] == 2:
        items.append(("Generation", pair.marker["generation"]))
        items.append(("Candidate", safe(pair.marker["candidate"]["head"]), "copy"))
        if lookup(pair.logs / "run.json") and not lookup(pair.logs / "summary.json"):
            items.append(("Warn", "Only the initial original remains. Confirm this limited scope separately."))

    def render(stream):
        return screen("Run cleanup", items, stream)

    deliver(sys.stdout, render(sys.stdout))
    if args.dry_run:
        return 0
    if not args.yes and not confirm(render, "Proceed with removal?", strict=True):
        print("\n" + rows([("Cancelled", "No changes made")], sys.stderr), file=sys.stderr)
        return 1
    try:
        require(not resume or read_plan(pair) == plan, "recovery record changed")
        apply(pair, plan, lambda: None, resume)
    except (Exception, KeyboardInterrupt):
        if sys.stderr is not None:
            with contextlib.suppress(OSError, ValueError, KeyboardInterrupt):
                print(remainder(pair, args.operation), file=sys.stderr, flush=True)
        raise
    deliver(sys.stdout, rows([("Done", "Run environment removed" if args.operation == "clean"
                                      else "Run environment and evidence removed")], sys.stdout) + "\n")
    return 0
