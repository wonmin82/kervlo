"""Review test registration, authorization and evidence without loading the engine."""

import ast
from collections import Counter
import json
from pathlib import Path
import re


def check(value, message):
    if not value:
        raise SystemExit(message)


modules = {p.stem: ast.parse(p.read_bytes(), filename=str(p), feature_version=(3, 11))
           for p in [*Path("lib").glob("*.py"), Path("tools/kervlo_policy.py")]}


def assignment(module, key):
    node, = (n for n in modules[module].body if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == key for t in n.targets))
    return node.value


def literal(module, key):
    node = assignment(module, key)
    value = ast.literal_eval(node)
    if isinstance(value, dict):
        check(len(value) == len(node.keys), f"duplicate {module}.{key} entry")
    return value


def function(owner):
    module, *classes, name = owner.split(".")
    scope = modules[module]
    for cls in classes:
        scope, = (n for n in scope.body if isinstance(n, ast.ClassDef) and n.name == cls)
    node, = (n for n in scope.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return node


def calls(node, name):
    return [c for c in ast.walk(node) if isinstance(c, ast.Call) and
            ast.unparse(c.func).split(".")[-1] == name]


def before(owner, *actions):
    node = function(owner)
    line = 0
    for name in actions:
        positions = [c.lineno for c in calls(node, name) if c.lineno > line]
        check(positions, f"{owner}: missing or misplaced {name}")
        line = min(positions)


def has(node, expression):
    expected = ast.unparse(ast.parse(expression, mode="eval").body)
    return any(ast.unparse(n) == expected for n in ast.walk(node) if isinstance(n, ast.expr))


def guards(owner, *operands):
    node = function(owner)
    tests = [call.args[0] for op in ("require", "guard", "check") for call in calls(node, op) if call.args]
    for operand in operands:
        check(any(has(test, operand) for test in tests), f"{owner}: missing guard for {operand}")


def strings(node):
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


# The saved-plan reader has a fixed phase boundary. IDs are public evidence keys.
functional = set("""
expat/parse libevent/timer libffi/integer-call pcre2/match pkgconf/lookup tmux/session utf8proc/normalize
libssh2/session wget/download zstd/roundtrip glib/hash ncurses/terminal-db zlib/roundtrip gettext/fallback
cppcheck/diagnostic meson/metadata repo/launcher lua/calculate openssl/digest ninja/build cmake/build
libcurl/url git/commit mc/viewer vim/edit llvm/compile-c llvm/compile-cxx
""".split())
equipment = {"cmake/https", "libcurl/transfer", "git/https", "git/ssh", "libssh2/sftp",
             "mc/sftp", "repo/client", "wget/tls", "wget/ftp"}
loopback = {"wget/download", "wget/archive"}


def reader(contracts, excluded, needed):
    labels = {f"{p}/{key}": (level, probe) for p, key, level, probe, _ in contracts.values()}
    check(len(labels) == len(contracts) == 65 and len({row[0] for row in contracts.values()}) == 26,
          "incomplete reader inventory or duplicate ID")
    check({label for label, (level, _) in labels.items() if level == "functional"} == functional
          and Counter(level for level, _ in labels.values()) == {"functional": 27, "acceptance": 38},
          "reader phase assignment")
    check({label for label, (_, probe) in labels.items() if probe == "transfer"} == equipment | loopback
          and excluded == set(needed) == equipment and not excluded & functional, "policy target substitution")


contracts = literal("test_contracts", "CONTRACTS")
needed = literal("kervlo_policy", "NEEDED")
reader(contracts, literal("test_verdicts", "LOCAL_EXCLUSIONS"), needed)
check(literal("local_report", "LOOPBACK") == loopback, "local transfer scope")
check(literal("test_contracts", "LEVELS") == ("functional", "acceptance"), "test phase order")
check(literal("test_contracts", "TOOLS") == {"meson-ninja": ("ninja",)}, "test-only tool")
files = literal("test_contracts", "INPUT_FILES")
file_fields = {"ca", "wrong_ca", "known_hosts", "wrong_hosts", "release_keys", "key"}
for key, (package, case, *_) in contracts.items():
    check(set(files.get(key, ())) == file_fields.intersection(needed.get(f"{package}/{case}", "").split()),
          f"{key}: equipment files disagree with authorization")
check(files.keys() <= contracts.keys(), "unregistered equipment input")
worksheet = json.loads(Path("tools/kervlo_equipment.example.json").read_bytes())
for label, fields in needed.items():
    for field in fields.split():
        check(worksheet[label][field] == (0 if field == "redirect_blocked" else None), "equipment placeholder")

guards("test_verdicts.selection_scope", "len(PACKAGES) == 26", "len(CASES) == 65", "len(FUNCTIONAL) == 27",
       'plan["denials"].keys() == denied', 'plan["authority_digest"] == identity_hash(expected)')
guards("test_verdicts.saved_exclusions", "len(targets) == 26", 'len(plan["cases"]) == 65',
       'list(plan["levels"]) == ["functional"] * 27 + ["acceptance"] * 38')
guards("test_verdicts.planned_cases", "FIXTURES[fixture].minimum == level", "CASES.get(label) == fixture",
       "planned.keys() == labels", "grants == expected", 'set(plan["tools"]) == helpers',
       'plan["levels"] == ["functional"] * functional + ["acceptance"] * (len(labels) - functional)')
check(has(function("test_verdicts.exclusions"), 'LOCAL_EXCLUSIONS - {"repo/client"}')
      and has(function("test_verdicts.selection_scope"), "denied if full_request(names) else set()")
      and has(function("test_verdicts.full_request"), "not names or set(names) == PACKAGES"),
      "focused and mirror policy exclusions")


# Resolve module-level definitions, imported aliases and simple local aliases.
# Read dictionary entries before collapsing duplicates, including native table spreads.
def resolve(module, reference, seen=()):
    if isinstance(reference, ast.Attribute) and isinstance(reference.value, ast.Name):
        origin, = (a.name for n in modules[module].body if isinstance(n, ast.Import)
                   for a in n.names if (a.asname or a.name) == reference.value.id)
        return resolve(origin, reference.attr, seen)
    name = reference.id if isinstance(reference, ast.Name) else reference
    check(isinstance(name, str) and module in modules, "unsupported handler reference")
    check((module, name) not in seen, "cyclic controller alias")
    bindings = []
    for n in modules[module].body:
        if isinstance(n, ast.FunctionDef) and n.name == name:
            bindings.append((module, n))
        if isinstance(n, ast.ImportFrom):
            bindings.extend((n.module, a.name) for a in n.names if (a.asname or a.name) == name)
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            bindings.append((module, n.value))
    check(len(bindings) == 1, f"missing or ambiguous handler {name}")
    origin, value = bindings[0]
    if isinstance(value, ast.FunctionDef):
        return origin, value
    return resolve(origin, value, (*seen, (module, name)))


def registrations(module):
    handlers = assignment(module, "HANDLERS")
    for key, value in zip(handlers.keys, handlers.values, strict=True):
        if key is None:
            check(isinstance(value, ast.Call) and ast.unparse(value.func) == "dict.fromkeys"
                  and not value.keywords, "unsupported handler spread")
            table, value = value.args
            keys = assignment(module, table.id).keys
        else:
            keys = [key]
        origin, handler = resolve(module, value)
        for item in keys:
            yield ast.literal_eval(item), origin, handler


def git_role(node):
    # A file-only repository transaction and a network clone have distinct
    # protocol operands and effects, even if all registration names change.
    data = strings(node)
    bindings = {t.id: stmt.value for stmt in node.body if isinstance(stmt, ast.Assign)
                for t in stmt.targets if isinstance(t, ast.Name)}
    environments = {kw.value.id for c in calls(node, "run") for kw in c.keywords
                    if kw.arg == "env" and isinstance(kw.value, ast.Name)}
    protocols = [c.args[1] for name, c in bindings.items() if name in environments
                 and isinstance(c, ast.Call) and len(c.args) > 1]
    local = (any(isinstance(p, ast.Constant) and p.value == "file" for p in protocols)
             and {"init", "commit", "--bare", "push", "clone", "git-bare"} <= data and calls(node, "write_bytes"))
    remote = False
    for protocol in protocols:
        choice = bindings.get(protocol.id) if isinstance(protocol, ast.Name) else None
        if not isinstance(choice, ast.IfExp):
            continue
        condition = bindings.get(choice.test.id) if isinstance(choice.test, ast.Name) else choice.test
        urls = {name for name, value in bindings.items() if isinstance(value, ast.JoinedStr)
                and has(value, protocol.id) and "://" in strings(value)}
        remote = (isinstance(condition, ast.Compare) and isinstance(condition.ops[0], ast.Eq)
                  and "git-ssh" in strings(condition) and ast.unparse(choice.body) == "'ssh'"
                  and ast.unparse(choice.orelse) == "'https'" and {"GIT_SSL_CAINFO", "fetch"} <= data
                  and any(k.arg == "GIT_SSH_COMMAND" for c in calls(node, "update") for k in c.keywords)
                  and any(c.args and "clone" in strings(c.args[0]) and any(has(c.args[0], url) for url in urls)
                          for c in calls(node, "run")))
    check(bool(local) != bool(remote), "ambiguous Git transport")
    return "cli" if local else "transfer"


def check_handlers():
    bindings = [*registrations("test_probes"), *registrations("test_native")]
    check(Counter(key for key, *_ in bindings) == Counter(contracts.keys()), "missing or duplicate fixture")
    native = {ast.literal_eval(k) for k in assignment("test_native", "CONSUMERS").keys}
    extended = literal("test_native", "EXTENDED")
    for key, origin, handler in bindings:
        package, _, _, probe, _ = contracts[key]
        data = strings(handler)
        if package == "git":
            valid = origin == "test_probes_transfer" and git_role(handler) == probe
        elif key in native or key in extended:
            base = extended.get(key, key)
            valid = (base in native and contracts[base][0] == package and calls(handler, "run")
                     and {"CONSUMERS", "EXTENDED"} <= {n.id for n in ast.walk(handler) if isinstance(n, ast.Name)})
        elif package == "llvm":
            if probe == "debugger":
                valid = "lldb" in data and calls(handler, "pty")
            elif key == "llvm-tools":
                valid = {"llvm-config", "opt", "llc"} <= data
            elif key == "llvm-runtimes":
                valid = {"-fsanitize=address", "-fsanitize=undefined"} <= data
            else:
                valid = {"clang", "clang++", "kervlo-clang-libc++", "llvm-openmp"} <= data
        elif package == "tmux":
            valid = "tmux-utf8" in data and origin == "test_probes_terminal"
        elif package in ("cmake", "repo"):
            network = any("TLS_VERIFY ON" in v or v == "release_keys" for v in data)
            valid = package in data and network == (probe == "transfer")
        else:
            valid = package in data and calls(handler, "command")
        check(valid, f"{key}: handler does not implement {package} {probe}")


check_handlers()

# Selection, live grants and the final handoff to a child.
before("test_install.prepare", "resolve", "test_plan", "watch", "snapshot", "compare")
guards("test_contracts.validate_case", 'fixture.probe == case["probe"]', "package in fixture.targets",
       'tuple(case.get("tools", ())) == fixture.tools')
guards("test_contracts.require_cases", "key not in actual", "declared.get(key) == (fixture, level)")
scope = function("test_contracts.contract")
check(has(scope, '("case",)') and has(scope, 'name == "gettext-catalog"') and has(scope, '("locale",)'),
      "missing case or locale authorization")
for targets, addition in (({"terminal", "transfer", "debugger"}, "(probe,)"),
                          ({"mc-sftp", "terminfo-lookup"}, '("terminal",)')):
    check(any(isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and isinstance(n.test.ops[0], ast.In)
              and strings(n.test.comparators[0]) == targets and any(has(s, addition) for s in n.body)
              for n in scope.body), "missing authorization scope")
grant = function("test_contracts.valid_grant")
check(all(has(grant, term) for term in ("grant.scope == scope", "type(grant.granted) is bool",
          "type(grant.expires) is int", "grant.expires >= 0", "not grant.granted and not grant.target")),
      "invalid grant fields")
guards("test_contracts.test_plan", "levels == set(LEVELS)", "key not in seen",
       "valid_grant(permissions[i], scope)")
plan = function("test_contracts.test_plan")
check(any(isinstance(n, ast.GeneratorExp) and ast.unparse(n.generators[0].iter) == "LEVELS"
          and any(isinstance(g.iter, ast.Subscript) and ast.unparse(g.iter.slice) == ast.unparse(n.generators[0].target)
                  for g in n.generators[1:]) for n in ast.walk(plan)), "emit functional cases before acceptance")
guards("test_contracts.TestContext.bind", "ref(list(build))[0] == package", "set(tools) == set(fixture.tools)",
       "directory.is_absolute()", '".." not in directory.parts')
guards("test_contracts.intersect_permissions", "case_id not in blocked", "len(initial) == len(fixture.scopes)",
       "valid_grant(grant, scope)", "valid_grant(latest, scope)", "grant.granted", "latest.granted",
       "grant.target == latest.target", "remaining > 0")
before("test_contracts.intersect_permissions", "add", "valid_grant", "min", "require", "remove")
check(has(function("test_contracts.intersect_permissions"), "min(grant.expires, latest.expires)"),
      "grant must not outlive either authorization")
guards("test_policy.account_policy_path", "UID == os.geteuid() != 0")
guards("test_policy.account_directory", "info.st_uid in owners", "stat.S_IMODE(info.st_mode) == 0o700")
guards("test_policy.read_policy", "expected.st_uid == owner", "expected.st_nlink == 1",
       "stat.S_ISREG(expected.st_mode)", "stat.S_IMODE(expected.st_mode) == 0o600",
       "os.path.samestat(expected, info)", "latest.st_ctime_ns == info.st_ctime_ns")
guards("test_policy.policy_bytes", "not system_policy_present()")
before("kervlo_policy.publish_policy", "fsync", "same_directory", "link")
guards("test_runner.Policy.__init__", 'data["dedicated"] is True', 'data["uid"] == UID == os.geteuid() != 0',
       'type(data["expires"]) is int', "valid_grant(grant, scope)")
before("test_runner.Policy.check", "load", "observe")
guards("test_runner.Policy.selection", 'loss["phase"] == "planning"', 'loss["checked"] == self.permissions.planned_at')
guards("test_runner.Permissions.renew", "current.equipment == policy.equipment",
       "latest.scope == initial.scope", "latest.target == initial.target", "latest.granted is initial.granted",
       "now < latest.expires", "latest == initial")
before("test_runner.Permissions.observe", "check_host", "renew", "intersect_permissions")
before("test_runner.Permissions.authorize", "check", "bind", "check_expiry")
guards("test_runner.Permissions.authorize", "key not in self.blocked")
before("test_runner.dispatch", "prepare_tools", "run_case")
before("test_runner.prepare_tools", "authorize", "install_aux")
guards("test_runner.prepare_tools", "tool.build[0] == name")
before("test_runner.run_case", "recheck", "authorize", "workspace", "authorize", "bind_equipment",
       "execute", "recheck", "log", "emit")
guards("test_runner.execute", 'result.returncode == expected.get("exit_code", 0)',
       'result.stdout == expected["stdout"].encode()')
check(any(isinstance(n.func, ast.Subscript) and calls(n.func.value, "registry")
          and isinstance(n.func.slice, ast.Attribute) and n.func.slice.attr == "fixture"
          for n in ast.walk(function("test_runner.execute")) if isinstance(n, ast.Call)), "dispatch by fixture")
guards("test_runtime.Runtime.pin_file", "path.parent.resolve(strict=True) == path.parent",
       "path.is_relative_to(self.home.parent)")
before("test_runtime.Runtime.pin_file", "authorize", "open", "fstat", "boundary")
check(all(has(function("test_runtime.Runtime.pin_file"), flag) for flag in ("os.O_CREAT", "os.O_EXCL", "os.O_NOFOLLOW")),
      "exclusive transport input")
before("test_runtime.Runtime.authorize", "boundary", "recheck", "boundary", "remaining", "check_expiry")
before("test_runtime.Runtime.start", "Popen", "recv", "checkpoint", "samestat", "check_expiry", "send")
guards("test_runtime.Runtime.start", "response == expected", "sent == 1")
guards("test_runtime.workspace", "shutil.rmtree.avoids_symlink_attacks")
before("test_runtime.workspace", "check_workspace", "usage", "check_workspace", "samestat", "rmtree")
guards("test_runtime.Runtime.close", "not failures")
launcher = ast.parse(literal("test_runtime", "_CHILD"))
gate, = (n for n in ast.walk(launcher) if isinstance(n, ast.If) and calls(n.test, "read"))
check(isinstance(gate.test, ast.BoolOp) and isinstance(gate.test.op, ast.Or)
      and any(isinstance(t, ast.Compare) and isinstance(t.ops[0], ast.NotEq) and calls(t.left, "read")
              and ast.literal_eval(t.comparators[0]) == b"G" for t in gate.test.values)
      and any(isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not) and calls(t, "select") for t in gate.test.values)
      and calls(gate, "exit") and calls(launcher, "execv")
      and all(c.lineno > gate.end_lineno for c in calls(launcher, "execv")), "permission required before exec")

# Verify the installation and terminal record, including post-use audit and cleanup.
before("test_install.read_installation", "locked", "audit", "record", "active")
guards("test_install.read_installation", "build in verified", 'identity["patches"] == expected',
       'identity["engine"] == request.inputs["engine"]')
guards("test_install.confirmation", "message[2] is True", 'build[:2] == (result["package"], package["version"])')
before("test_install.receipt", "confirmation", "locked", "record", "identity_hash")
guards("test_install.receipt", 'entry["identity"]["recipe"] == package["digest"]',
       'entry["identity"]["engine"] == request.inputs["engine"]')
guards("test_runner.Journal.reconcile", 'item["run_id"] == self.run.name', "key not in rows",
       "encoded in written", "key in starts", "cleanups.get(key)", 'item["installation"] == self.refs[key[0]]')
before("test_runner.Journal.reconcile", "check_log", "summary")
guards("test_verdicts.terminal_results", "available == helpers", "label not in passed", "label not in omitted",
       'row["run_id"] == run_id', 'row["fixture"] == fixture', 'row["cleanup"] is True',
       'row["installation"] == builds[row["package"]]', 'row["log"] == f"tests/{label}.log"',
       'row["status"] == "PASS"', 'row["post_audit"] == "PASS"', 'row["first_denial"] is None',
       'row.get("attempted") is (label in local)', "passed == local", "omitted == denied")
guards("test_verdicts.check_exclusion", 'row["status"] == "NOT_RUN"', 'row.get("attempted") is False',
       'denial["phase"] == "planning"', "matches_planning(run, label, denial)", 'row["cleanup"] is True')
guards("test_verdicts.check_audits", 'integer(meter["completed"], expected_count)',
       'integer(meter["attempts"], expected_count)', '"interrupted_at" not in meter')
guards("test_verdicts.verify_evidence", 'report["runner_error"] is None', 'report["interruption"] is None',
       'tests["runner_error"] is None', 'row["cleanup_confirmed"] is True', 'row["status"] == row["receipt_status"] == "PASS"',
       'tests["confirmed_labels"] == sorted(omitted & excluded)', 'integer(tests["passed"], len(passed))')
before("test_verdicts.verify_plan", "verify_identity", "selection_scope")
guards("test_verdicts.verify_plan", 'identity_hash(run["registry"]) == identity_hash(registry_identity())',
       'run["registry"] == identity_hash(CASES)')
guards("test_verdicts.check_denial_targets", 'loss["initial"] == initial', "current.keys() == initial.keys()",
       "len(initial) == len(grants)")
guards("test_verdicts.check_saved_installation", 'item["status"] == "PASS"', 'name == row["package"]',
       'version == item["version"]', 'row["installation"] == dict(build_id=build_id, version=version, prefix=item["prefix"])')
guards("test_verdicts.check_tool_receipt", 'item.get("receipt_status") == "PASS"', 'tool["receipt"] == saved_reference(item)')
guards("test_verdicts.check_case_transitions", 'row["cleanup"] is True', 'post == "PASS"',
       'row["tools"].keys() == set(required.get(row["fixture"], ()))', 'reference == expected')
guards("test_verdicts.check_report_activity", "not stopped", "history_resolved(run, report)",
       'report["runner_error"] is None', 'row["cleanup_confirmed"] is True', 'row.get("receipt_status") == "PASS"',
       "not uncertain", 'tests["passed"] + len(confirmed) == tests["planned"]',
       '"evidence_error" not in tests', 'confirmed == historical_exclusions(run)',
       'identity_hash({key: tests[key] for key in expected}) == identity_hash(expected)',
       'expected["policy_result"]["status"] == "PASS"')
guards("test_verdicts.check_child_receipt", 'row["installed_provenance"]["build_id"] == build[2]',
       'row.get("integrity_failed", False) is False', 'row["cleanup_confirmed"] is True',
       'integer(row["completed_builds"], row["new_builds"])')
guards("test_verdicts.check_tool_inputs", 'receipt["tool_inputs_digest"] == tool_input_digest(item)')
guards("host_tools.equipment_file", "info.st_uid == os.getuid()", "stat.S_IMODE(info.st_mode) == 0o600",
       "os.path.samestat(final, opened)")
before("test_verdicts.verify_evidence", "installations", "terminal_results", "check_audits", "verdicts")


def outcomes():
    summary = function("test_runner.Journal.summary")
    check(any(isinstance(n, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "success"
              and has(v, "not self.error and passed == len(cases) > 0") for k, v in zip(n.keys, n.values))
              for n in ast.walk(summary)), "journal success requires every case")
    verdict = function("test_verdicts.verdicts")

    def sets(branch, status):
        return any(isinstance(s, ast.Assign) and isinstance(s.value, ast.Constant)
                   and s.value.value == status for s in branch.body)

    criteria = [ast.unparse(n.targets[0]) for n in verdict.body if isinstance(n, ast.Assign)
                and ast.unparse(n.value) == "valid and passed == required > 0"]
    check(criteria, "invalid evidence cannot establish success")
    success = criteria[0]
    full = ast.parse(f"{success} and run['tests']['policy'] == ALL_ID and passed == total", mode="eval").body
    check(has(verdict, f'"PASS" if {success} else "FAIL"')
          and any(isinstance(n, ast.If) and ast.unparse(n.test) == f"{success} and excluded"
                  and sets(n, "INCOMPLETE")
                  and any(isinstance(s, ast.If) and ast.dump(s.test) == ast.dump(full) and sets(s, "PASS")
                          for s in n.orelse) for n in ast.walk(verdict))
          and {"NOT_EVALUATED", "INCOMPLETE"} <= strings(verdict), "policy or full acceptance promoted")
    model = function("dev_engine.report_model")
    check(has(model, '"FAIL" if runner_error or counts["PASS"] + counts["SKIPPED"] != len(results) else "PASS"')
          and has(model, 'computed["policy_result"]["status"] == "PASS"')
          and any(isinstance(n, ast.ExceptHandler) and any(c.args and ast.unparse(c.args[-1]) == "False"
                  for c in calls(n, "verdicts")) for n in ast.walk(model)), "invalid evidence must fail")
    check(any(isinstance(n, ast.If) and has(n.test, 'not success and status == "PASS"')
              and any(k.arg == "status" and ast.unparse(k.value) == "'FAIL'"
                      for call in calls(n, "update") for k in call.keywords) for n in model.body),
          "failed tests must override successful installation")
    exits = {ast.unparse(n.value) for n in ast.walk(function("dev_engine.finalize_run")) if isinstance(n, ast.Return)}
    check(has(function("dev_engine.install_child"), '"PASS" if normal_exit == 0 else "FAIL"')
          and exits == {"130", "0 if report['status'] == 'PASS' else 1"},
          "child or report failure lost")
    guards("test_verdicts.check_command_outcome", 'report["status"] == status', 'report["reason"] == reason')
    guards("dev_records.validate_stages", 'raw["summary.json"]["status"] == engine["status"]',
           "engine == stage(0, True)", 'kind == "build" or reader == stage(0, True)')
    guards("dev_records.validate_result", 'completion["status"] == stage(code, True)["status"]',
           '(completion["failed_phase"] is None) == (code == 0)', '"publication_failure" not in completion')
    check(has(function("dev_records.Command.finish"), "1 if self.reason else 0")
          and any(isinstance(n, ast.IfExp) and ast.unparse(n.test) == "code == 0"
                  and ast.unparse(n.body) == "'PASS'" and "PASS" not in strings(n.orelse)
                  for n in ast.walk(function("dev_records.stage"))), "completion must reflect failure")


outcomes()
before("dev_engine.report_model", "verify_plan", "confirmed_labels", "verify_evidence")
before("dev_engine.finalize_run", "report_model", "publish_reports", "digest")
before("local_report.read_report", "verify_plan", "verify_evidence", "Review")
guards("local_report.read_report", 'run["run_id"] == run_id', 'run["generation"] == generation',
       'report["status"] == "PASS"', "identity_hash(tests[key]) == identity_hash(value)")
guards("local_report.read_json", "digest(raw) == expected", "stamp(opened) == stamp(before)",
       "stamp(os.fstat(stream.fileno())) == stamp(opened)")
guards("test_verdicts.check_run_binding", 'tests["run_fingerprint"] == identity_hash(run)')
guards("test_verdicts.verify_identity", "copied_inputs(run, report)", 'run["execution_fingerprint"] == digest',
       'run["smoke_sha256"] == report["smoke_sha256"]')
before("test_verdicts.verify_identity", "check_registry", "saved_digest", "check_planning", "check_run_binding")
before("dev_engine.run_engine", "standard_plan", "new_run", "verify_plan", "attempt", "extended", "finalize_run")
before("dev_engine.publish_reports", "validate", "raw_writer", "flush", "validate", "file_info", "link",
       "remove_own_file", "regular_file", "read", "checkpoint")
guards("dev_engine.publish_reports", "reader.read(len(expected) + 1) == expected")
guards("dev_engine.run_engine", 'inputs["engine"] == args.engine', "current.grants == policy.grants", "not history.lost",
       'now < selection["expires"]', 'policy.now() < min(history.host_expires, limit, selection["expires"])')
guards("dev_smoke.validate_smoke", 'checker["code"] == 0', "all(groups)", 'smoke["failure"] == failure')
guards("dev_candidate.Candidate.check_source", "root.resolve(strict=True) == root", "before.st_nlink == 1",
       "os.path.samestat(before, os.fstat(stream.fileno()))", "os.path.samestat(before, after)",
       "before.st_ctime_ns == after.st_ctime_ns", "seen == expected")
guards("dev_candidate.Candidate.recheck", "self.tree_id() == self.tree", "self.inventory() == self.items")
before("dev_candidate.Candidate.extract", "open", "blob", "flush", "fchmod", "link", "samestat")
before("dev_records.Command.review", "validate", "report_local")
before("dev_records.Command.before_completion", "publication_authority", "sigpending", "check")
before("dev_records.Command.commit", "compare", "validate", "validate_result", "check", "publish_once")
guards("dev_records.Command.commit", "code or candidate.recovered", "stamp.st_ctime_ns == current.st_ctime_ns")
before("dev_records.publish_once", "checkpoint", "rename")
guards("dev_records.validate_result", "wire(completion[key]) == wire(marker[key])",
       "wire(item[key]) == wire(marker[key])", "copied_inputs(run, summary)",
       "installed == installation_logs(run, summary, created)", "created.keys() <= eligible | installed",
       'required_logs(raw.get("summary.json")) <= created.keys()', 'log_index(fd, created, guide) == completion["log_index"]')
before("dev_records.validate_result", "check_outputs", "validate_stages", "saved_digest", "check_run_binding", "check_report_activity")
guards("dev_records.check_log", 'inode(info) == prefix["inode"]', "after.st_ctime_ns == info.st_ctime_ns",
       "dict(digest(stream.read(length)), inode=inode(info)) == prefix")
guards("dev_records.check_text", "after.st_ctime_ns == before.st_ctime_ns",
       "dict(length=after.st_size, sha256=digest.hexdigest()) == expected")
guards("build_diagnostics.file_info", "found.st_uid == UID", "found.st_nlink == 1",
       "stat.S_IMODE(found.st_mode) == 0o600", "os.path.samestat(found, os.fstat(stream.fileno()))")

# A recovery journal binds the same generation, operation and remaining entries.
before("dev_runs.new_run", "lock", "token_hex", "write_record", "validate")
guards("dev_runs.Pair.validate", "same_directory(path, fd)", "self.seals.setdefault(role, seal) == seal",
       "wire(inode(os.fstat(fd))) == wire(self.marker[role])")
guards("dev_runs.Pair.inspect", 'self.marker["run_id"] == self.logs.name', 'self.marker["role"] == "logs"')
guards("dev_runs.Pair.cleaned", "self.env_fd is None", "not lookup(self.environment)",
       "wire(proof) == wire(dict(self.marker, removed=True))")
guards("dev_runs.legacy_pair", "copied_inputs(run, summary)", "wire(run[key]) == wire(summary[key])",
       'run["tests"][key] == summary["tests"][key]')
before("dev_runs.legacy_pair", "legacy_identity", "check_report_activity", "check_run_binding")
guards("dev_runs.logs_only_purge", 'plan["operation"] == "purge"', 'set(plan["scopes"]) == {LOGS}',
       "pair.env_fd is None", "not lookup(pair.environment)", 'scope["clean"] == clean_binding(pair, scope["entries"])')
guards("dev_runs.retained_evidence", "not pair.legacy", "not lookup(pair.environment)", "read_plan(pair) == plan")
before("dev_runs.check_store", "locked", "active", "retained", "record", "cleanup_plan")
guards("dev_runs.check_store", "not preserved")
guards("dev_runs.inventory", "info.st_uid == UID", "info.st_dev == device", "info.st_nlink == 1",
       "not mode & 0o7022", "os.path.samestat(info, os.fstat(child))")
guards("dev_runs.check_scope", 'row.get("cleanup_confirmed") is True',
       'run["run_id"] == summary["run_id"] == root.name', "item[key] == pair.marker[key]")
guards("dev_runs.removal_plan", 'complete["workers_recovered"] is True', "pair.cleaned()")
before("dev_runs.manual", "lock", "removal_plan", "input", "apply")
guards("dev_runs.manual", "sys.stdin.isatty()", 'plan["operation"] == args.operation')
before("dev_runs.automatic_clean", "lock", "removal_plan", "verify", "apply")
before("dev_runs.persist", "exclusive_file", "fsync", "read_json", "publish_once", "read_plan")
guards("dev_runs.recheck", 'plan["binding"] == plan_binding(plan)', 'plan["run_id"] == pair.logs.name',
       'wire(plan["marker"]) == wire(pair.marker)', 'inode(os.fstat(fd)) == scope["root"]',
       'complete["workers_recovered"] is True', 'current == scope["entries"]')
before("dev_runs.recover", "recheck", "inventory", "lock_remainders", "check_scope", "recheck")
before("dev_runs.apply", "recheck", "persist", "recheck", "inventory", "check_scope", "remove_tree",
       "read_plan", "unlink")
guards("dev_runs.apply", "not lookup(pair.environment)", "read_plan(pair) == plan",
       "inventory(fd, logs=path == pair.logs) == inventory_names[path]")
guards("dev_runs.remove_tree", "signature(before) == entries.get(key)", "before.st_uid == UID",
       "os.path.samestat(before, current)", "current.st_uid == UID", "set(os.listdir(fd)) == {child}",
       "inode(check_removal_root(fd)) == expected",
       "inode(os.stat(name, dir_fd=parent, follow_symlinks=False)) == expected")
for c in calls(function("dev_runs.remove_tree"), "unlink") + calls(function("dev_runs.remove_tree"), "rmdir"):
    check(any(k.arg == "dir_fd" for k in c.keywords), "unanchored removal")

# Private receipts stay separate from the combined installation stream.
before("kervlo.abort_pinned_worker", "getpgid", "killpg", "wait")
check(any(isinstance(n, ast.If) and has(n.test, "os.getpgid(child.pid) != child.pid")
          and any(isinstance(s, ast.Return) for s in n.body)
          for n in ast.walk(function("kervlo.abort_pinned_worker"))), "signal only the pinned worker group")
before("dev_engine.install_child", "validate", "check", "Popen", "write", "flush", "console")
spawn, = calls(function("dev_engine.install_child"), "Popen")
streams = {k.arg: ast.unparse(k.value) for k in spawn.keywords}
check(streams.get("stdout") == "subprocess.PIPE" and streams.get("stderr") == "subprocess.STDOUT"
      and streams.get("start_new_session") == "True", "install output capture or process isolation")
before("dev_progress.RawMirror.feed", "decode", "isprintable", "write")
check("RUN_ID=" in strings(function("dev_progress.RawMirror.feed"))
      and "RUN_ID=" in strings(function("dev_records.safe"))
      and has(function("dev_progress.Progress.__init__"), "self.stdout_tty and is_terminal(sys.stderr)")
      and has(function("dev_progress.Progress.__init__"), '"raw" if self.terminal else "compact"'),
      "terminal controls and raw output selection")
before("dev_progress.Sink.drain", "poll", "timed_write")
before("dev_records.Command.display", "finish", "print")
check(has(function("dev_records.Command.display"), "sys.stdout")
      and has(function("dev_progress.Sink.__init__"), "sys.stderr"), "summary and progress streams")
for owner in ("build_diagnostics.json_payload", "build_diagnostics.clean_artifact", "test_runner.failure",
              "kervlo.CommandParser.error", "dev_engine.describe_report"):
    check(calls(function(owner), "redact"), f"{owner}: unsanitized diagnostic")
check(has(function("test_runner.failure"), "type(error) in (Mismatch, Unavailable, Unsafe, Denied)")
      and not any(isinstance(n, ast.Return) and has(n, "stderr")
                  for n in ast.walk(function("test_runtime.command_failure"))), "private failure detail")
secret = literal("build_diagnostics", "SECRET")
check(all(re.fullmatch(secret, key, re.I) for key in ("password", "access_token", "secret", "api-key")),
      "sensitive option coverage")

# Progress is presentation only. The versioned digest still binds limits,
# targets and test selection while omitting diagnostic display in version 2.
for owner in ("dev_engine.run_engine", "test_verdicts.execution_digest", "kervlo.Builder.plan_build"):
    node = function(owner)
    check("progress" not in strings(node) and not any(isinstance(n, ast.Attribute) and n.attr == "progress"
          and isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Name) and n.value.id == "args"
          for n in ast.walk(node)), f"{owner}: progress entered execution identity")
digest = function("test_verdicts.execution_digest")
check({"source", "names", "plan", "exclusions", "options", "selection"} <= strings(digest)
      and any(isinstance(n, ast.If) and has(n.test, "version == 2") and has(n, 'key != "diagnostics"')
              for n in digest.body) and calls(digest, "identity_hash"), "execution fingerprint scope")
check({"--progress", "--diagnostics", "--jobs", "--link-jobs"} <= strings(function("kervlo.arguments")),
      "developer command options")
print("N04 fixture roles, authorization, evidence, recovery and output passed")
