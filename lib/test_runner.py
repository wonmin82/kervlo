"""Bind a fixed test plan to audited installation receipts and reconcile the run."""

import json
import os
import re
import secrets
import time
from pathlib import Path

from build_diagnostics import child_directory, exclusive_file, file_info, redact, regular_file
from engine import freeze
from host_tools import equipment_file
from store import NAME, UID, identity_hash, require, same_directory, unique_pairs
from test_contracts import (FIXTURES, Authorization, TestContext, intersect_permissions,
                            valid_grant, validate_case)
from test_policy import SYSTEM_POLICY, policy_bytes
from test_verdicts import CASE_STATES as STATES
from test_runtime import LIMITS, Mismatch, Runtime, Unavailable, Unsafe, check, command, guard, workspace


PUBLIC_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}")


class Denied(Exception):
    """Propagate through the installation callback without simulating a tool failure."""


class Policy:
    @classmethod
    def load(cls):
        try:
            path, content = policy_bytes()
            return cls(path, json.loads(content.decode("utf-8"), object_pairs_hook=unique_pairs))
        except FileNotFoundError:
            raise ValueError("test policy absent, ask the operator for authorization") from None
        except OSError:
            raise ValueError("cannot access test policy, check ownership and permissions") from None
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            reason = str(error) if str(error) in ("wrong policy UID", "policy expired", "dedicated account required",
                                                  "invalid grant", "invalid test case policy") else "invalid policy format or trust"
            raise ValueError(reason + ", contact the policy operator") from None

    def __init__(self, path, data):
        require(data["uid"] == UID, "wrong policy UID")
        require(data["dedicated"] is True, "dedicated account required")
        require(data["expires"] > time.time(), "policy expired")
        require(set(data) == {"schema", "uid", "id", "dedicated", "expires", "cases"}
                and type(data["schema"]) is int and data["schema"] == 1
                and type(data["uid"]) is int and data["uid"] == UID == os.geteuid() != 0
                and data["dedicated"] is True and PUBLIC_ID.fullmatch(data["id"])
                and type(data["expires"]) is int and time.time() < data["expires"] < 2**63,
                "invalid test policy")
        self.path = path
        self.identifier = data["id"]
        self.expires = data["expires"]
        self.started = time.monotonic()
        self.wall = time.time()
        self.grants, self.equipment = {}, {}
        for label, item in data["cases"].items():
            package, key = label.split("/")
            require(NAME.fullmatch(package) and NAME.fullmatch(key)
                    and {"scopes", "expires"} <= set(item) <= {"scopes", "expires", "equipment"}
                    and type(item["expires"]) is int and item["expires"] >= 0, "invalid test case policy")
            expires = min(self.expires, item["expires"])
            for scope, target in item["scopes"].items():
                grant = Authorization(scope, target, expires, expires > self.wall)
                require(re.fullmatch(NAME, scope) and valid_grant(grant, scope), "invalid grant")
                self.grants[package, key, scope] = grant
            equipment = item.get("equipment", {})
            require(all(re.fullmatch("[a-z][a-z0-9_]*", name) and type(value) in (str, int)
                        for name, value in equipment.items()), "invalid equipment")
            self.equipment[package, key] = equipment

    def now(self):
        return max(time.time(), self.wall + (time.monotonic() - self.started))

    def watch(self, plan):
        self.permissions = Permissions(plan, self)

    def check(self, phase="installation"):
        history = self.permissions
        require(not history.lost, "dedicated host permission lost")
        try:
            current = self.load()
        except ValueError:
            history.lose_host(phase, self.now())
            raise
        now = self.now()
        history.observe(current, phase, now)
        return current, now

    def selection(self, plan):
        handlers = registry()
        require(all(case["fixture"] in handlers and validate_case(name, case) == fixture
                    for name, _, case, fixture, _ in plan.cases), "unsupported test handler")
        # Public labels alone do not distinguish two configurations of the same endpoint.
        equipment = {f"{name}/{key}": self.equipment.get((name, key), {}) for name, key, *_ in plan.cases}
        evidence = {}
        if plan.level == "acceptance":
            # Include unselected entries and empty scope maps, without exposing equipment.
            authority = {f"{pkg}/{key}": {} for pkg, key in self.equipment}
            for (pkg, key, scope), grant in self.grants.items():
                authority[f"{pkg}/{key}"][scope] = (grant.target, grant.granted, grant.expires)
            denials = {}
            for (pkg, key), loss in self.permissions.first.items():
                require(loss["phase"] == "planning" and loss["checked"] == self.permissions.planned_at,
                        "inconsistent planning observation")
                denials[f"{pkg}/{key}"] = dict(reason=loss["reason"], phase=loss["phase"], policy=loss["policy"],
                                               initial=dict(loss["initial"]), current=dict(loss["current"]))
            evidence = dict(authority_digest=identity_hash(authority), denials=denials)
        return {"schema": 2 if evidence else 1, **evidence, **plan.selection(), "policy": self.identifier,
                "policy_source": "system" if self.path == SYSTEM_POLICY else "user",
                "equipment_digest": identity_hash(equipment),
                "uid": UID, "expires": self.expires, "limits": dict(LIMITS)}


def registry():
    from test_native import HANDLERS as native
    from test_probes import HANDLERS as other
    require(not native.keys() & other.keys() and native.keys() | other.keys() == FIXTURES.keys(),
            "incomplete or ambiguous fixture registry")
    return {**native, **other}


INPUT_FILES = {
    "git-ssh": ("key", "known_hosts", "wrong_hosts"),
    "ssh-sftp": ("key",),
    "mc-sftp": ("key", "known_hosts"),
    "repo-verified-init": ("release_keys",),
    "wget-https": ("ca", "wrong_ca"),
    "cmake-https": ("ca",),
    "git-https": ("ca",),
    "curl-https": ("ca",),
}


def bind_equipment(runtime, equipment):
    """Read authorized inputs once. No controller reopens an operator's key or CA."""
    file_fields = {field for fields in INPUT_FILES.values() for field in fields}
    bound = {field: value for field, value in equipment.items() if field not in file_fields}
    for name in INPUT_FILES.get(runtime.fixture, ()):
        if name not in equipment:
            continue
        try:
            runtime.authorize()
            path = Path(equipment[name])
            runtime.attempt()
            content = equipment_file(path, name)
            runtime.authorize()
            dest = runtime.home.parent / ("input-" + name)
            with os.fdopen(os.open(dest.name, os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL,
                                   0o600, dir_fd=runtime.fd), "wb") as copy:
                copy.write(content)
                copy.flush()
                runtime.inputs[dest] = os.fstat(copy.fileno())
            bound[name] = str(dest)
        except (FileNotFoundError, PermissionError) as error:
            raise Unavailable("inaccessible test equipment file") from error
        except (ValueError, TypeError) as error:
            raise Unsafe("untrusted test equipment path") from error
    return freeze(bound)


def line(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True) + "\n").encode("ascii")


def reference(installation):
    if installation is None:
        return {"build_id": None, "missing": "no verified successful installation"}
    _, version, build_id = installation.build
    return {"build_id": build_id, "version": version, "prefix": str(installation.prefix)}


class Permissions:
    def __init__(self, plan, policy):
        self.policy, self.journal = policy, None
        self.pending = {case[:2]: case for case in plan.cases}
        self.blocked, self.reasons, self.first = set(), {}, {}
        self.lost = False
        self.grant_expiry = None
        self.host_expires = policy.expires
        self.case_expires = {}
        self.denials = set()
        self.planned_at = policy.now()
        self.observe(policy, "planning", self.planned_at)

    def block(self, key, reason, phase, now, current=None):
        self.blocked.add(key)
        self.reasons.setdefault(key, reason)
        if key not in self.first:
            case = self.pending[key]
            # Only public identifiers from validated grants, never equipment.
            targets = {}
            if current is not None:
                for scope in case[3].scopes:
                    grant = current.grants.get((*key, scope))
                    targets[scope] = grant.target if grant else None
            self.first[key] = dict(reason=reason, phase=phase, checked=now, policy=self.policy.identifier,
                                   initial={g.scope: g.target for g in case[4]}, current=targets)

    def lose_host(self, phase, now, current=None):
        self.lost = True
        for key in self.pending:
            self.block(key, "dedicated host permission lost", phase, now, current)
        if self.journal is not None:
            self.journal.fail("dedicated host permission lost")

    def check_host(self, current, phase, now):
        if (self.lost or current.path != self.policy.path or current.identifier != self.policy.identifier
                or now >= self.host_expires or now >= current.expires):
            self.lose_host(phase, now, current)
            raise ValueError("dedicated host permission lost")

    def pin_authority(self):
        # Keep observing the entire integrated authority after cases leave pending.
        self.grant_expiry = {key: grant.expires for key, grant in self.policy.grants.items()}

    def renew(self, current, phase, now):
        policy = self.policy
        try:
            require(current.grants.keys() == policy.grants.keys() and current.equipment == policy.equipment,
                    "authorization keys or equipment changed")
            for key, initial in policy.grants.items():
                latest = current.grants[key]
                require(latest.scope == initial.scope and latest.target == initial.target
                        and latest.granted is initial.granted, "authorization identity changed")
                if initial.granted:
                    require(now < self.grant_expiry[key] and now < latest.expires, "authorization lapsed")
                    self.grant_expiry[key] = min(initial.expires, latest.expires)
                else:
                    require(latest == initial, "initial denial changed")
        except ValueError:
            self.lose_host(phase, now, current)
            raise

    def observe(self, current, phase, now):
        policy = self.policy
        # Only a still-live authorization can be renewed.
        self.check_host(current, phase, now)
        if self.grant_expiry is not None:
            self.renew(current, phase, now)
        self.host_expires = min(policy.expires, current.expires)
        for key, case in self.pending.items():
            if key in self.blocked:
                continue
            try:
                require(current.equipment.get(key, {}) == policy.equipment.get(key, {}), "equipment changed")
                require(key not in self.case_expires or now < self.case_expires[key], "authorization expired")
                grants, _ = intersect_permissions(case, current.grants, now, LIMITS["seconds"], blocked=self.blocked)
                self.case_expires[key] = min((grant.expires for grant in grants), default=self.host_expires)
            except ValueError as error:
                self.block(key, str(error), phase, now, current)

    def authorize(self, case, phase, remaining, *, bind=None):
        key = case[:2]
        policy = self.policy

        def deny():
            loss = self.first[key]
            if key not in self.denials:
                self.denials.add(key)
                self.journal.emit("authorization", case, granted=False, **loss)
            raise Denied(loss["reason"])

        try:
            current, now = policy.check(phase)
        except ValueError:
            deny()
        if remaining <= 0:
            raise TimeoutError("case deadline exceeded")
        # Schedule within both the case budget and the current host authorization.
        remaining = min(remaining, self.host_expires - now)
        event = {"policy": policy.identifier, "phase": phase, "checked": now,
                 "initial": [g.target for g in case[4]],
                 "current": [g.target for g in (current.grants.get((*key, s)) for s in case[3].scopes) if g]}
        try:
            require(key not in self.blocked, "authorization already blocked")
            if bind:
                result = TestContext.bind(case, *bind, current.grants, now, remaining, blocked=self.blocked)
            else:
                result = intersect_permissions(case, current.grants, now, remaining, blocked=self.blocked)
        except ValueError as error:
            self.block(key, str(error), phase, now, current)
            deny()
        self.journal.emit("authorization", case, **event, granted=True)
        grants = result.permissions if bind else result[0]
        expires = min((grant.expires for grant in grants), default=self.host_expires)

        def check_expiry():
            checked = policy.now()
            try:
                self.check_host(current, phase, checked)
            except ValueError:
                deny()
            if checked >= expires:
                self.block(key, "authorization expired", phase, checked, current)
                deny()

        check_expiry()
        if phase == "use":
            return result, check_expiry
        return result


def remember_failure(errors, reason):
    if reason not in errors:
        errors.append(reason)
    return errors[0]


class Journal:
    def __init__(self, run, fd, events):
        self.run, self.fd, self.events = run, fd, events
        self.expected, self.logs, self.tools = [], {}, []
        self.refs = {}
        self.errors = []
        self.error = None
        self.stamp = None
        self.directories = {}

    def validate_directories(self):
        require(same_directory(self.environment / "tests", self.work_fd), "case parent changed")
        root = os.fstat(self.fd)
        require(same_directory(self.run / "tests", self.fd) and root.st_uid == UID
                and not root.st_mode & 0o7077, "test directory changed")
        for name, fd in self.directories.items():
            info = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
            require(os.path.samestat(info, os.fstat(fd)) and info.st_uid == UID
                    and not info.st_mode & 0o7077, "test package directory changed")

    def inspect_files(self):
        def unchanged(fd, name, expected):
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            require(os.path.samestat(info, expected) and info.st_size == expected.st_size
                    and info.st_ctime_ns == expected.st_ctime_ns and info.st_mtime_ns == expected.st_mtime_ns,
                    "test evidence changed")

        self.validate_directories()
        unchanged(self.fd, "events.jsonl", self.stamp)
        for (package, key), (info, _) in self.logs.items():
            unchanged(self.directories[package], key + ".log", info)

    def fail(self, reason):
        self.error = remember_failure(self.errors, reason)

    def emit(self, kind, case=None, **fields):
        event = {"schema": 1, "run_id": self.run.name, "event": kind, "time": time.time(), **fields}
        if case:
            event.update(package=case[0], id=case[1], level=case[2]["level"])
        try:
            self.inspect_files()
            file_info(self.fd, "events.jsonl", self.events)
            data = line(event)
            guard(len(data) <= LIMITS["log"], "oversized journal entry")
            self.events.write(data)
            self.events.flush()
            current = os.fstat(self.events.fileno())
            guard(current.st_size == self.stamp.st_size + len(data), "event file length changed")
            self.stamp = current
            self.expected.append(data)
        except (OSError, ValueError, Unsafe) as error:
            self.fail("cannot publish test event")
            raise Unsafe(self.error) from error

    def log(self, case, evidence):
        package, key = case[:2]
        data = line(evidence)
        guard(len(data) <= LIMITS["log"], "case log exceeded limit")
        self.validate_directories()
        fd = self.directories[package]
        with exclusive_file(fd, key + ".log", tracker=self.tracker, relative=f"tests/{package}/{key}.log") as stream:
            guard(stream.write(data) == len(data), "short case log")
            stream.flush()
            file_info(fd, key + ".log", stream)
            info = os.fstat(stream.fileno())
        self.logs[package, key] = info, data

    def check_log(self, package, key):
        self.validate_directories()
        fd = self.directories[package]
        info, data = self.logs[package, key]
        with regular_file(fd, key + ".log", info) as stream:
            file_info(fd, key + ".log", stream)
            guard(data == stream.read(LIMITS["log"] + 1), "invalid case evidence")

    def reconcile(self, plan):
        """Count only unique, matching terminal records read after writer close."""
        expected = {case[:2]: case[2]["level"] for case in plan.cases}
        rows, invalid, starts, cleanups = {}, set(), {}, {}
        written = set(self.expected)
        observed_tools = []
        guard(same_directory(self.run / "tests", self.fd), "test journal replaced")
        with regular_file(self.fd, "events.jsonl", self.stamp) as source:
            file_info(self.fd, "events.jsonl", source)
            for index in range(len(self.expected) + 1):
                encoded = source.readline(LIMITS["log"] + 1)
                if not encoded:
                    break
                if index >= len(self.expected) or encoded != self.expected[index]:
                    self.fail("test event stream changed")
                key = None
                try:
                    item = json.loads(encoded, object_pairs_hook=unique_pairs)
                    guard(isinstance(item, dict) and item["run_id"] == self.run.name and item["schema"] == 1,
                          "foreign event")
                    kind = item["event"]
                    if kind == "tool":
                        guard(encoded in written, "unknown tool record")
                        observed_tools.append({k: v for k, v in item.items()
                                               if k not in ("schema", "run_id", "event", "time")})
                        continue
                    pair = item["package"], item["id"]
                    guard(expected.get(pair) == item["level"] and pair in expected, "unplanned event")
                    key = pair
                    guard(encoded in written and key not in rows, "unknown or duplicate event")
                    if kind == "start":
                        guard(key not in starts and item["installation"] == self.refs[key[0]], "invalid start")
                        starts[key] = index
                    elif kind == "cleanup":
                        guard(key in starts and key not in cleanups, "invalid cleanup")
                        cleanups[key] = item["confirmed"]
                    elif kind == "terminal":
                        guard(item["installation"] == self.refs[key[0]] and item["status"] in STATES,
                              "invalid terminal record")
                        if item["status"] == "PASS":
                            guard(key in starts and cleanups.get(key) and item["cleanup"]
                                  and item["installation"]["build_id"], "unconfirmed pass")
                        else:
                            guard(item["reason"], "missing diagnostic")
                        if key in starts and not cleanups.get(key):
                            self.fail("unconfirmed cleanup")
                        self.check_log(*key)
                        rows[key] = item
                    else:
                        guard(kind == "authorization", "unknown test event")
                except (KeyError, ValueError, TypeError, OSError, Unsafe, RecursionError):
                    self.fail("invalid test evidence")
                    if key is not None:
                        invalid.add(key)
            if source.tell() != sum(map(len, self.expected)) or source.read(1):
                self.fail("incomplete event stream")
        if observed_tools != self.tools:
            self.fail("tool evidence mismatch")
        return self.summary(plan, {k: v for k, v in rows.items() if k not in invalid})

    def summary(self, plan, rows):
        cases, counts = [], {}
        for case in plan.cases:
            package, key, declaration = case[:3]
            level = declaration["level"]
            total = counts.setdefault(level, {**dict.fromkeys(STATES, 0), "unresolved": 0, "planned": 0})
            total["planned"] += 1
            item = rows.get((package, key))
            if item is None:
                self.fail("missing or unverified terminal record")
                item = {"package": package, "id": key, "level": level, "run_id": self.run.name,
                        "status": None, "reason": "unresolved test result",
                        "installation": self.refs[package]}
            cases.append(item)
            total[item["status"] or "unresolved"] += 1
        passed = sum(group["PASS"] for group in counts.values())
        return {"schema": 2 if plan.level == "acceptance" else 1, "level": plan.level, "cases": cases, "counts": counts,
                "tools": self.tools, "runner_error": self.error, "runner_errors": list(self.errors),
                "passed": passed, "planned": len(cases),
                "success": not self.error and passed == len(cases) > 0}


def prepare_tools(plan, primary, installed, install_aux, permissions, validate, stop):
    tools = {}
    journal = permissions.journal
    for name in plan.tools:
        stop.check()
        if journal.error:
            break
        result = {"name": name, "installation": reference(None), "available": False}
        try:
            validate()
            if name in primary:
                tool = installed.get(name)
                result["reason"] = "verified primary installation" if tool else "primary installation failed"
            else:
                def authorize():
                    stop.check()
                    for case in plan.cases:
                        if name in case[3].tools and case[0] in installed:
                            try:
                                permissions.authorize(case, "preparation", LIMITS["seconds"])
                                return
                            except Denied:
                                if journal.error:
                                    raise
                    raise Denied("no authorized installed consumer")

                authorize()
                tool = install_aux(name, authorize, result)
                result["reason"] = "verified auxiliary installation" if tool else "auxiliary installation failed"
            if tool:
                guard(tool.build[0] == name, "wrong managed test tool")
                inputs = tool.record["identity"]
                result.update(installation=reference(tool), source=inputs["source"], patches=inputs["patches"],
                              available=True)
                tools[name] = tool
        except Denied as error:
            result["reason"] = failure(error)
        except KeyboardInterrupt:
            result["reason"] = "tool preparation interrupted"
            if stop.signal is None:
                journal.fail("unexpected tool preparation interruption")
            raise
        except Exception as error:
            result["reason"] = result.get("failure", "tool preparation error: " + failure(error))
            journal.fail(result["reason"])
            raise
        finally:
            journal.tools.append(result)
            try:
                journal.emit("tool", **result)
            except (Exception, KeyboardInterrupt):
                # Never retry a possibly partial write or mask an earlier exception.
                journal.fail("tool evidence publication failed")
    return tools


def execute(runtime, declaration):
    registry()[runtime.fixture](runtime)
    expected = declaration.get("expect")
    if expected:
        result = runtime.last
        check(result is not None and result.returncode == expected.get("exit_code", 0),
              "additional exit condition not satisfied")
        if "stdout" in expected:
            check(result.stdout == expected["stdout"].encode(), "additional stdout condition not satisfied")
        runtime.record(expectation_matched=True)
    runtime.checkpoint(force=True)


def failure(error):
    # Report only registered diagnostics. Avoid copying command output,
    # policy values, paths from OSError, or arbitrary parser exceptions.
    if type(error) is TimeoutError and error.args == ("case deadline exceeded",):
        return "case deadline exceeded"
    if type(error) in (Mismatch, Unavailable, Unsafe, Denied):
        return redact(str(error))[:256] or type(error).__name__
    return type(error).__name__


def run_case(case, installed, tools, permissions, verify, validate, stop):
    journal = permissions.journal
    package, key, declaration, fixture, _ = case
    installation = installed.get(package)
    identity = journal.refs[package]
    started = time.monotonic()
    status, reason, phase = "NOT_RUN", None, "selection"
    active, cleaned = False, True
    post_audit = "NOT_RUN"
    observations = []
    runtime = None
    tool_refs = {name: reference(tools.get(name)) for name in fixture.tools}
    path = journal.environment / "tests" / (".case-" + secrets.token_hex(8))

    def recheck():
        boundary = "after" if active else "before"
        if installation:
            guard(installation.build[0] == package, "wrong test installation")
            verify(installation, boundary)
        else:
            validate()
        for name in fixture.tools:
            if name in tools:
                verify(tools[name], boundary)

    def before_use(left):
        try:
            validate()
        except (OSError, ValueError, RuntimeError) as error:
            raise Unsafe("test inputs changed before resource use") from error
        return permissions.authorize(case, "use", left)

    try:
        if stop.signal is not None:
            reason = "interrupted before case"
        elif journal.error:
            reason = "runner stopped"
        elif not installation:
            reason = "target installation failed"
        elif case[:2] in permissions.blocked:
            reason = permissions.reasons[case[:2]]
        elif any(name not in tools for name in fixture.tools):
            reason = "required managed tool not installed"
        else:
            phase = "integrity"
            recheck()
            stop.check()
            programs = {name: command(tools[name], name) for name in fixture.tools}
            deadline = time.monotonic() + LIMITS["seconds"]
            phase = "authorization"
            context = permissions.authorize(case, phase, deadline - time.monotonic(),
                                            bind=(installation.build, programs, path))
            equipment = permissions.policy.equipment.get(case[:2], {})
            phase = "setup"
            journal.emit("start", case, installation=identity, tools=tool_refs, fixture=declaration["fixture"])
            active, cleaned = True, False
            with workspace(journal.work_fd, path) as (fd, anchors, inputs):
                runtime = Runtime(context, installation, declaration["fixture"], equipment, fd,
                                  anchors, inputs, deadline, before_use, stop)
                observations = runtime.observations
                try:
                    phase = "prerequisites"
                    runtime.authorize()
                    info = os.fstat(fd)
                    runtime.record(platform=runtime.system, arch=runtime.arch, workspace=path,
                                   device=info.st_dev, inode=info.st_ino)
                    runtime.equipment = bind_equipment(runtime, equipment)
                    phase = "execution"
                    execute(runtime, declaration)
                    status = "PASS"
                except Denied as error:
                    status = "FAIL" if runtime.attempted else "NOT_RUN"
                    reason = failure(error)
                except Unavailable as error:
                    status, reason = "UNAVAILABLE", failure(error)
                except Unsafe as error:
                    status, reason = "FAIL", failure(error)
                    journal.fail(reason)
                except Exception as error:
                    status, reason = "FAIL", failure(error)
                finally:
                    runtime.close()
            cleaned = True
    except Denied as error:
        reason = failure(error)
    except KeyboardInterrupt:
        reason = reason or "interrupted"
        cleaned = not active or not path.exists()
    except Exception as error:
        detail = failure(error)
        reason = reason or detail
        journal.fail(f"{phase} or cleanup failure: {detail}")
        status = "FAIL" if active else "NOT_RUN"
    finally:
        if active:
            try:
                recheck()
                post_audit = "PASS"
            except KeyboardInterrupt:
                post_audit = "INTERRUPTED"
                if stop.signal is None:
                    journal.fail("unexpected post-test audit interruption")
                    status, reason = "FAIL", reason or journal.error
            except Exception:
                post_audit = "FAIL"
                journal.fail("post-test integrity check failed")
                status, reason = "FAIL", reason or journal.error
            if stop.signal is not None:
                status, reason = "INTERRUPTED", reason or "interrupted during case"
        if not cleaned:
            journal.fail("unconfirmed case cleanup")
            if active and status != "INTERRUPTED":
                status = "FAIL"
            reason = reason or "unconfirmed cleanup"

    evidence = {"attempted": runtime is not None and runtime.attempted,
                "installation": identity, "tools": tool_refs, "reason": reason, "phase": phase,
                "cleanup": cleaned, "post_audit": post_audit,
                "elapsed": round(time.monotonic() - started, 3), "status": status,
                "fixture": declaration["fixture"], "expected": fixture.checks}
    journal.log(case, {"run_id": journal.run.name, "package": package, "id": key, **evidence,
                       "observations": observations})
    if active:
        journal.emit("cleanup", case, confirmed=cleaned)
    journal.emit("terminal", case, **evidence, first_denial=permissions.first.get(case[:2]), log=f"tests/{package}/{key}.log")


def run_tests(run, run_fd, plan, policy, installed, primary, verify, install_aux, validate, stop, runner_error,
              results, handles, journals, environment, environment_fd):
    journal = Journal(run, None, None)
    journal.refs = {name: reference(installed.get(name)) for name in plan.targets}
    # Receipts were validated at child exit. On a global stop, retain them
    # even if the subsequent profile audit could not be repeated.
    for row in results:
        name = row["package"]
        if name not in journal.refs or name in installed or row["status"] != "PASS":
            continue
        if row.get("build") and row.get("prefix"):
            journal.refs[name] = {"build_id": row["build"][2], "version": row["build"][1],
                                  "prefix": row["prefix"], "audit": "recheck incomplete"}
        else:
            journal.refs[name]["missing"] = "installation passed without a verified receipt"
        if stop.signal is None or runner_error:
            journal.fail("missing final installation audit")
    try:
        # Finish path checks inside the reporting boundary. Only descriptor
        # closure may remain after finalize_run has selected the exit code.
        with child_directory(run_fd, "tests", create=True, private=True) as original:
            fd = os.dup(original)
            handles.callback(os.close, fd)
        journal.fd = fd
        journal.environment = environment
        with child_directory(environment_fd, "tests", create=True, private=True) as work:
            journal.work_fd = os.dup(work)
            handles.callback(os.close, journal.work_fd)
        try:
            with exclusive_file(fd, "events.jsonl", tracker=stop.command, relative="tests/events.jsonl") as events:
                journal.tracker = stop.command
                journal.events = events
                journal.stamp = os.fstat(events.fileno())
                for name in plan.targets:
                    journal.validate_directories()
                    with child_directory(fd, name, create=True, private=True) as package_fd:
                        held = os.dup(package_fd)
                        handles.callback(os.close, held)
                        journal.directories[name] = held
                journals.append(journal)
                dispatch(journal, plan, policy, installed, primary, verify, install_aux, validate, stop, runner_error)
        except (Exception, KeyboardInterrupt):
            journal.fail("test event publication failed")
        if journal.events is not None and journal.events.closed:
            return journal.reconcile(plan)
    except (Exception, KeyboardInterrupt):
        journal.fail("cannot reconcile test evidence")
    return journal.summary(plan, {})


def dispatch(journal, plan, policy, installed, primary, verify, install_aux, validate, stop, runner_error):
    if runner_error:
        journal.fail("stopped during installation")
    permissions = policy.permissions
    permissions.journal = journal
    for case in plan.cases:
        loss = permissions.first.get(case[:2])
        reason = loss["reason"] if loss and loss["phase"] == "planning" else None
        journal.emit("authorization", case, phase="planning", policy=policy.identifier,
                     checked=permissions.planned_at if plan.level == "acceptance" else policy.wall,
                     granted=not reason, reason=reason, initial=[g.target for g in case[4]])
    tools = {}
    if not journal.error and stop.signal is None:
        try:
            tools = prepare_tools(plan, primary, installed, install_aux, permissions, validate, stop)
        except KeyboardInterrupt:
            if stop.signal is None:
                journal.fail("unexpected tool preparation interruption")
        except Exception as error:
            if not journal.error:
                journal.fail("tool preparation error: " + failure(error))
    for ordinal, case in enumerate(plan.cases, 1):
        try:
            stop.progress(case[2]["level"] + " " + case[0] + "/" + case[1], ordinal, len(plan.cases))
            run_case(case, installed, tools, permissions, verify, validate, stop)
            permissions.pending.pop(case[:2])
        except (Exception, KeyboardInterrupt):
            journal.fail("test evidence publication failed")


def describe(tests):
    lines = []
    for item in tests["cases"]:
        label = item["package"] + "/" + item["id"]
        lines.append(f"{item['level'].upper():12} {label:32} {item['status'] or 'UNRESOLVED':13} "
                     f"{item['reason'] or ''}".rstrip())
    for level, group in tests.get("counts", {}).items():
        lines.append(f"{level.upper()} {group['PASS']}/{group['planned']}")
    if "policy_result" in tests:
        policy = tests["policy_result"]
        full = tests["full_acceptance"]
        extra = tests["counts"].get("acceptance", {})
        passed = extra.get("PASS", 0)
        required = extra.get("planned", 0) - policy["excluded"]
        lines.append(f"Additional acceptance (policy) {passed}/{required}")
        if policy["excluded"]:
            omitted = tests["confirmed_exclusions"]
            lines.append(f"Initial policy exclusions NOT_RUN {omitted}/{policy['excluded']} expected")
        lines.append(f"Policy {policy['status']} {policy['passed']}/{policy['required']}")
        total = f" {full['passed']}/{full['required']}" if "required" in full else ""
        lines.append(f"Full acceptance {full['status']}{total}")
    return lines
