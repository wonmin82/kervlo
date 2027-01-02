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


def conjuncts(test):
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        for part in test.values:
            yield from conjuncts(part)
    else:
        yield ast.unparse(test)


def guard_terms(nodes):
    # Only direct checks impose requirements. Keep disjunctions and negations intact.
    terms = set()
    for stmt in nodes:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            if ast.unparse(call.func) in ("require", "guard", "check") and call.args:
                terms.update(conjuncts(call.args[0]))
    return terms


def guards(owner, *operands, statements=None):
    terms = guard_terms(ast.walk(function(owner)) if statements is None else statements)
    for operand in operands:
        expected = ast.unparse(ast.parse(operand, mode="eval").body)
        check(expected in terms, f"{owner}: missing mandatory guard for {operand}")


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


def handler_table(module):
    tree = modules[module]
    declarations = [s for s in tree.body if isinstance(s, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "HANDLERS" for t in s.targets)]
    check(len(declarations) == 1 and isinstance(declarations[0].value, ast.Dict),
          f"{module}: missing or ambiguous HANDLERS declaration")
    declaration = declarations[0]
    aliases = {"HANDLERS"}
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    # Follow simple aliases of the table itself. Copies and individual entries are independent.
    for stmt in tree.body[tree.body.index(declaration):]:
        for n in ast.walk(stmt):
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                if n is declaration or isinstance(n.value, ast.Name) and n.value.id in aliases:
                    check(all(isinstance(t, ast.Name) for t in targets), f"{module}: unknown HANDLERS alias")
                    aliases.update(t.id for t in targets)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler,
                              ast.MatchAs, ast.MatchStar)):
                check(n.name not in aliases, f"{module}: HANDLERS rebound")
            if isinstance(n, ast.alias):
                check((n.asname or n.name.split(".")[0]) not in aliases, f"{module}: HANDLERS rebound")
            if not isinstance(n, ast.Name) or n.id not in aliases:
                continue
            parent = parents[n]
            if parent is declaration or isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and (
                    parent.value is n or isinstance(parent.value, ast.Name) and parent.value.id in aliases):
                continue
            read = (isinstance(parent, ast.Subscript) and isinstance(parent.ctx, ast.Load)
                    or isinstance(parent, ast.Attribute) and parent.attr in ("get", "keys", "values", "items", "copy")
                    or isinstance(parent, ast.Call) and ast.unparse(parent.func) in ("len", "dict", "list", "tuple", "set", "sorted", "bool", "repr", "print")
                    or isinstance(parent, (ast.Compare, ast.For, ast.comprehension, ast.BinOp, ast.Starred, ast.Assert))
                    or isinstance(parent, (ast.If, ast.While)) and parent.test is n
                    or isinstance(parent, ast.Dict) and any(k is None and v is n for k, v in zip(parent.keys, parent.values)))
            check(isinstance(n.ctx, ast.Load) and read, f"{module}: HANDLERS modified or escaped after declaration")
    return declaration.value


def registrations(module):
    handlers = handler_table(module)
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
       "all(valid_grant(permissions[i], scope) for i, scope in enumerate(fixture.scopes))")
plan = function("test_contracts.test_plan")
check(any(isinstance(n, ast.GeneratorExp) and ast.unparse(n.generators[0].iter) == "LEVELS"
          and any(isinstance(g.iter, ast.Subscript) and ast.unparse(g.iter.slice) == ast.unparse(n.generators[0].target)
                  for g in n.generators[1:]) for n in ast.walk(plan)), "emit functional cases before acceptance")
guards("test_contracts.TestContext.bind", "ref(list(build))[0] == package", "set(tools) == set(fixture.tools)",
       "directory.is_absolute()", '".." not in directory.parts')


def single(items, reason):
    matches = list(items)
    check(len(matches) == 1, f"missing or ambiguous {reason}")
    return matches[0]


def assignments(block):
    for stmt in block:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            yield stmt.targets[0], stmt.value


def permissions():
    owner = "test_contracts.intersect_permissions"
    node = function(owner)
    check(len(node.args.args) == 4 and len(node.args.kwonlyargs) == 1, "unknown permission inputs")
    case, current, now, budget = (a.arg for a in node.args.args)
    blocked = node.args.kwonlyargs[0].arg
    unpack = single((s.targets[0] for s in node.body if isinstance(s, ast.Assign)
                     and ast.unparse(s.value) == case and isinstance(s.targets[0], ast.Tuple)), "initial grants")
    check(len(unpack.elts) == 5 and all(isinstance(t, ast.Name) for t in unpack.elts), "case binding")
    package, key, _, fixture, initial = (t.id for t in unpack.elts)
    pair = single((t.id for t, v in assignments(node.body) if ast.unparse(v) == f"({package}, {key})"), "case ID")
    loop = single((s for s in node.body if isinstance(s, ast.For)
                   and ast.unparse(s.iter) == f"enumerate({fixture}.scopes)"), "permission scope loop")
    check(isinstance(loop.target, ast.Tuple) and len(loop.target.elts) == 2
          and all(isinstance(t, ast.Name) for t in loop.target.elts), "scope binding")
    index, scope = (t.id for t in loop.target.elts)
    first, latest = [single((t for t, v in assignments(loop.body) if ast.unparse(v) == source), source)
                     for source in (f"{initial}[{index}]", f"{current}.get(({package}, {key}, {scope}))")]
    check(first.id != latest.id and not any(
        isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load) and n.id in (first.id, latest.id, initial, current)
        and n not in (first, latest, unpack.elts[-1]) for n in ast.walk(node)), "permission input rebound")
    start, end = node.body[:node.body.index(loop)], node.body[node.body.index(loop) + 1:]
    guards(owner, f"{pair} not in {blocked}", f"len({initial}) == len({fixture}.scopes)", statements=start)
    guards(owner, f"{budget} > 0", statements=end)
    a, b = first.id, latest.id
    expiry, limit = single(((t.id, v) for t, v in assignments(loop.body)
                            if isinstance(v, ast.Call) and ast.unparse(v.func) == "min" and not v.keywords
                            and {ast.unparse(arg) for arg in v.args} == {f"{a}.expires", f"{b}.expires"}),
                           "intersection of grant expirations")
    check(any(t.id == budget and v.lineno > limit.lineno and isinstance(v, ast.Call)
              and ast.unparse(v.func) == "min" and not v.keywords
              and {ast.unparse(arg) for arg in v.args} == {budget, f"{expiry} - {now}"}
              for t, v in assignments(loop.body)), "permission budget must honor both expirations")
    checks = [s for s in loop.body if max(first.lineno, latest.lineno) < s.lineno < limit.lineno]
    guards(owner, f"valid_grant({a}, {scope})", f"valid_grant({b}, {scope})", f"{a}.granted", f"{b}.granted",
           f"{a}.target == {b}.target", statements=checks)
    before(owner, "add", "valid_grant", "min", "require", "remove")


permissions()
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
guards("test_verdicts.check_exclusion", 'row["status"] == "NOT_RUN"', 'plan["schema"] == 1 or row.get("attempted") is False',
       'denial["phase"] == "planning"', 'plan["schema"] == 1 or matches_planning(run, label, denial)', 'row["cleanup"] is True')
guards("test_verdicts.check_audits", 'integer(meter["completed"], expected_count)',
       'integer(meter["attempts"], expected_count)', '"interrupted_at" not in meter')
guards("test_verdicts.verify_evidence", 'report["runner_error"] is None', 'report["interruption"] is None',
       'tests["runner_error"] is None', 'row["cleanup_confirmed"] is True', 'row["status"] == row["receipt_status"] == "PASS"',
       'tests["confirmed_labels"] == sorted(omitted & excluded)', 'integer(tests["passed"], len(passed))')
before("test_verdicts.verify_plan", "verify_identity", "selection_scope")
guards("test_verdicts.verify_plan", 'identity_hash(run["registry"]) == identity_hash(registry_identity()) or '
       'run["registry"] == identity_hash(CASES)')
lost_host = single((c.args[1].value for c in calls(function("test_runner.Permissions.lose_host"), "block")
                    if len(c.args) > 1 and isinstance(c.args[1], ast.Constant)), "host loss reason")
guards("test_verdicts.check_denial_targets", 'loss["initial"] == initial',
       f'current.keys() == initial.keys() or (not current and loss["reason"] == {lost_host!r})',
       "len(initial) == len(grants)")
guards("test_verdicts.check_saved_installation", 'item["status"] == "PASS"', 'name == row["package"]',
       'version == item["version"]', 'row["installation"] == dict(build_id=build_id, version=version, prefix=item["prefix"])')
guards("test_verdicts.check_tool_receipt", 'item.get("receipt_status") == "PASS"', 'tool["receipt"] == saved_reference(item)')
guards("test_verdicts.check_case_transitions", 'row["cleanup"] is True', 'post == "PASS"',
       'row["tools"].keys() == set(required.get(row["fixture"], ()))', 'reference == expected')
guards("test_verdicts.check_report_activity", "not stopped", "history_resolved(run, report)",
       'report["runner_error"] is None',
       'all(row.get("runner_error") is None and (row["status"] == "SKIPPED" or '
       '(row["status"] == "PASS" and (isinstance(row, PreRecovery) or row["cleanup_confirmed"] is True) '
       'and (row.get("receipt_status") == "PASS" or implicit_receipt(run, row)))) '
       'for row in [*report["results"], *auxiliary.values()])',
       "not uncertain", 'tests["passed"] + len(confirmed) == tests["planned"]',
       '"evidence_error" not in tests', 'confirmed == historical_exclusions(run)',
       'identity_hash({key: tests[key] for key in expected}) == identity_hash(expected)',
       'expected["policy_result"]["status"] == "PASS"')
guards("test_verdicts.check_child_receipt", 'row["installed_provenance"]["build_id"] == build[2]',
       'row.get("integrity_failed", False) is False', 'isinstance(row, PreRecovery) or row["cleanup_confirmed"] is True',
       'integer(row["completed_builds"], row["new_builds"])')
guards("test_verdicts.check_tool_inputs", 'receipt["tool_inputs_digest"] == tool_input_digest(item)')
guards("host_tools.equipment_file", "info.st_uid == os.getuid()", "stat.S_IMODE(info.st_mode) == 0o600",
       "os.path.samestat(final, opened)")
before("test_verdicts.verify_evidence", "installations", "terminal_results", "check_audits", "verdicts")


def verdict_fields(value):
    if isinstance(value, ast.Dict):
        items = [(k.value, v) for k, v in zip(value.keys, value.values) if isinstance(k, ast.Constant)]
        check(len(items) == len(value.keys), "dynamic verdict fields")
    else:
        check(isinstance(value, ast.Call) and ast.unparse(value.func) == "dict" and not value.args
              and all(k.arg for k in value.keywords), "unknown verdict record")
        items = [(k.arg, k.value) for k in value.keywords]
    check(len(dict(items)) == len(items), "duplicate verdict field")
    return dict(items)


def verdicts(node):
    # Work backwards from the public result fields to the values used by each decision.
    check(len(node.args.args) == 4, "unknown verdict inputs")
    run, passed, excluded, valid = (a.arg for a in node.args.args)
    result = verdict_fields(single((s.value for s in ast.walk(node) if isinstance(s, ast.Return)), "verdict return"))

    def local(fields, key):
        check(isinstance(fields.get(key), ast.Name), f"missing verdict binding for {key}")
        return fields[key].id

    bindings = set()

    def value(block, name):
        target, expr = single(((t, v) for t, v in assignments(block) if t.id == name),
                              f"verdict assignment to {name}")
        bindings.add(target)
        return expr

    policy = local(result, "policy_result")
    acceptance = local(result, "full_acceptance")
    fields = verdict_fields(value(node.body, policy))
    required = local(fields, "required")
    status = fields.get("status")
    check(local(fields, "passed") == passed and isinstance(status, ast.IfExp) and isinstance(status.test, ast.Name)
          and ast.unparse(status.body) == "'PASS'" and ast.unparse(status.orelse) == "'FAIL'", "policy verdict")
    success = status.test.id
    decision = value(node.body, success)
    check(set(conjuncts(decision)) == {valid, f"{passed} == {required} > 0"},
          "invalid evidence or empty test scope cannot establish success")
    check(len(node.args.kwonlyargs) == 1, "unknown verdict selection")
    history = single((n for n in node.body if isinstance(n, ast.If)
                      and ast.unparse(n.test) == node.args.kwonlyargs[0].arg), "historical verdict selection")

    scope = single((n for n in node.body if isinstance(n, ast.If)
                    and any(t.id == acceptance for t, _ in assignments(n.body))), "full acceptance scope")
    focused = verdict_fields(value(scope.body, acceptance))
    full = verdict_fields(value(scope.orelse, acceptance))
    total, state = local(full, "required"), local(full, "status")
    saved, live = (value(block, required) for block in (history.body, history.orelse))
    check(all(isinstance(count, ast.BinOp) and isinstance(count.op, ast.Sub)
              and ast.unparse(count.right) == f"len({excluded})" and count.lineno < decision.lineno
              for count in (saved, live)) and ast.unparse(saved.left) == total
          and isinstance(live.left, ast.Call) and ast.unparse(live.left.func) == "sum"
          and any(isinstance(n, ast.comprehension) and ast.unparse(n.iter) == "CASES" for n in ast.walk(live.left)),
          "required count must account for selected cases and exclusions")
    check(isinstance(scope.test, ast.UnaryOp) and isinstance(scope.test.op, ast.Not)
          and "status" in focused and ast.unparse(focused["status"]) == "'NOT_EVALUATED'"
          and local(full, "passed") == passed and ast.unparse(value(scope.orelse, state)) == "'FAIL'",
          "full acceptance must default to failure")
    partial = single((n for n in scope.orelse if isinstance(n, ast.If)
                      and set(conjuncts(n.test)) == {success, excluded}), "exclusion decision")
    complete = single((n for n in partial.orelse if isinstance(n, ast.If)
                       and set(conjuncts(n.test)) == {success, f"{run}['tests']['policy'] == ALL_ID",
                                                      f"{passed} == {total}"}), "full acceptance decision")
    check(ast.unparse(value(partial.body, state)) == "'INCOMPLETE'"
          and ast.unparse(value(complete.body, state)) == "'PASS'", "policy or full acceptance promoted")
    protected = {passed, excluded, valid, required, success, policy, acceptance, state}
    check(decision.lineno < status.lineno and decision.lineno < scope.lineno
          and not any(isinstance(n, ast.Name) and n.id in protected and not isinstance(n.ctx, ast.Load)
                      and n not in bindings for n in ast.walk(node)), "verdict input or result rebound")
    for n in ast.walk(node):
        if isinstance(n, (ast.Subscript, ast.Attribute)) and isinstance(n.value, ast.Name):
            check(n.value.id not in (policy, acceptance) or isinstance(n.ctx, ast.Load)
                  and (isinstance(n, ast.Subscript) or n.attr in ("get", "items", "keys", "values", "copy")),
                  "verdict changed after construction")


def outcomes():
    summary = function("test_runner.Journal.summary")
    row = verdict_fields(single((s.value for s in summary.body if isinstance(s, ast.Return)), "journal result"))
    check({"cases", "passed", "planned", "success"} <= row.keys()
          and ast.unparse(row["planned"]) == f"len({ast.unparse(row['cases'])})"
          and set(conjuncts(row["success"])) == {"not self.error",
              f"{ast.unparse(row['passed'])} == {ast.unparse(row['planned'])} > 0"},
          "journal success requires every case")
    verdicts(function("test_verdicts.verdicts"))
    model = function("dev_engine.report_model")
    status = single((t.id for t, v in assignments(model.body) if has(v,
                     '"FAIL" if runner_error or counts["PASS"] + counts["SKIPPED"] != len(results) else "PASS"')),
                    "installation status")
    computed = single((t.id for block in ast.walk(model) if isinstance(block, ast.Try)
                       for t, v in assignments(block.body) if isinstance(v, ast.Call)
                       and ast.unparse(v.func) == "verify_evidence"), "verified result")
    check(any(t.id == computed and isinstance(v, ast.Call) and ast.unparse(v.func) == "verdicts"
              and v.args and ast.unparse(v.args[-1]) == "False" for n in ast.walk(model)
              if isinstance(n, ast.ExceptHandler) for t, v in assignments(n.body)), "invalid evidence must fail")
    success = single((t.id for branch in model.body if isinstance(branch, ast.If)
                      for t, v in assignments(branch.body)
                      if ast.unparse(v) == f"{computed}['policy_result']['status'] == 'PASS'"), "policy result use")
    check(any(isinstance(n, ast.If) and set(conjuncts(n.test)) == {f"not {success}", f"{status} == 'PASS'"}
              and any(k.arg == "status" and ast.unparse(k.value) == "'FAIL'"
                      for s in n.body for call in calls(s, "update") for k in call.keywords) for n in model.body),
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
       'report["status"] == "PASS"', "all(identity_hash(tests[key]) == identity_hash(value) for key, value in computed.items())")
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
# A verification record may be the only surviving evidence. Its format
# errors must remain observable even when completion verification fails.
for block in ast.walk(modules["dev_runs"]):
    if isinstance(block, ast.With) and "verify.json" in strings(block):
        for item in block.items:
            for suppression in calls(item.context_expr, "suppress"):
                check(not any(ast.unparse(arg) in {"ValueError", "Exception", "BaseException"}
                              for arg in suppression.args), "verification evidence errors silently suppressed")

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
       'all(wire(item[key]) == wire(marker[key]) for key in ("kind", "generation", "run_id"))', "copied_inputs(run, summary)",
       "installed == installation_logs(run, summary, created)", "created.keys() <= eligible | installed",
       'required_logs(raw.get("summary.json")) <= created.keys()', 'log_index(fd, created, guide) == completion["log_index"]')
before("dev_records.validate_result", "check_outputs", "validate_stages", "saved_digest", "check_run_binding", "check_report_activity")


def inline_with(body):
    for stmt in body:
        if isinstance(stmt, ast.With) and not any(calls(i.context_expr, "suppress") for i in stmt.items):
            yield from inline_with(stmt.body)
        elif not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield stmt


def exits(node, jumps):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return False
    if isinstance(node, (ast.For, ast.While)):
        jumps = ast.Return  # A nested loop handles its own break and continue.
    return isinstance(node, jumps) or any(exits(child, jumps) for child in ast.iter_child_nodes(node))


def block(body, *, scope=False):
    # Keep only statements on this path before a possible normal return.
    # Select child branches separately for operations specific to those branches.
    result = []
    jumps = (ast.Return, ast.Continue, ast.Break) if scope else ast.Return
    for stmt in inline_with(body):
        result.append(stmt)
        if isinstance(stmt, (ast.Raise, ast.Continue, ast.Break)) or exits(stmt, jumps):
            break
    return result


def branch(body, condition):
    expected = set(conjuncts(ast.parse(condition, mode="eval").body))
    return single((s for s in body if isinstance(s, ast.If) and set(conjuncts(s.test)) == expected), condition)


def call_index(body, name):
    return single((i for i, s in enumerate(body) if isinstance(s, ast.Expr)
                   and isinstance(s.value, ast.Call) and ast.unparse(s.value.func) == name), name)


def binding_index(body, name, source):
    return single((i for i, s in enumerate(body) if isinstance(s, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == name for t in s.targets)
                   and ast.unparse(s.value) == source), f"{name} from {source}")


def log_guards():
    owner = "dev_records.check_log"
    body = block(function(owner).body)
    first = binding_index(body, "info", "os.fstat(stream.fileno())")
    last = binding_index(body, "after", "os.fstat(stream.fileno())")
    reading = body[first + 1:last]
    guards(owner, 'inode(info) == prefix["inode"]', "dict(digest(stream.read(length)), inode=inode(info)) == prefix",
           statements=reading)
    guards(owner, "after.st_size == info.st_size", "after.st_ctime_ns == info.st_ctime_ns", statements=body[last + 1:])
    if "not exact or info.st_size == length" not in guard_terms(reading):
        guards(owner, "info.st_size == length", statements=block(branch(reading, "exact").body))


def removal_scopes(owner):
    body = block(function(owner).body)
    targets = {"(pair.environment, pair.env_fd)", "(pair.logs, pair.fd)"}
    loop = single((s for s in body if isinstance(s, ast.For) and ast.unparse(s.target) == "(path, fd)"
                   and isinstance(s.iter, (ast.Tuple, ast.List))
                   and {ast.unparse(item) for item in s.iter.elts} == targets), "removal scopes")
    return body, loop


def recheck_guards():
    owner = "dev_runs.recheck"
    body, loop = removal_scopes(owner)
    start = body[:body.index(loop)]
    guards(owner, 'plan["binding"] == plan_binding(plan)', 'plan["run_id"] == pair.logs.name',
           'wire(plan["marker"]) == wire(pair.marker)', statements=start)
    recovery = branch(start, 'not pair.legacy and pair.marker["schema"] == 2')
    completed = branch(block(recovery.body), 'lookup(pair.logs / "complete.json")')
    guards(owner, 'complete["workers_recovered"] is True', 'identity_hash(complete) in proofs',
           statements=block(completed.body))

    missing = branch(block(loop.body, scope=True), "fd is None")
    selected = branch(block(missing.orelse, scope=True), 'path.parent.name in plan["scopes"]')
    scope = block(selected.body, scope=True)
    inventory = single((i for i, s in enumerate(scope) if isinstance(s, ast.Assign)
                        and ast.unparse(s.targets[0]) == "current" and isinstance(s.value, ast.Call)
                        and ast.unparse(s.value.func) == "inventory" and s.value.args
                        and ast.unparse(s.value.args[0]) == "fd"), "removal inventory")
    checks = scope[inventory + 1:]
    evidence = branch(checks, 'path == pair.logs and plan["phase"] == "environment"')
    guards(owner, 'current == scope["entries"]', statements=block(evidence.body, scope=True))
    guards(owner, 'partial or current == scope["entries"]', 'inode(os.fstat(fd)) == scope["root"]',
           'all(wire(scope["entries"].get(k)) == wire(v) for k, v in current.items())', statements=checks)


def apply_guards():
    owner = "dev_runs.apply"
    body, loop = removal_scopes(owner)
    entries = block(loop.body)
    prior = entries[:call_index(entries, "remove_tree")]
    guards(owner, "not lookup(pair.environment)", statements=block(branch(prior, "path == pair.logs").body))
    guards(owner, "read_plan(pair) == plan", "inventory(fd, logs=path == pair.logs) == inventory_names[path]",
           statements=prior)
    guards(owner, "read_plan(pair) == plan", statements=body[body.index(loop) + 1:call_index(body, "os.unlink")])


def removal_guards():
    owner = "dev_runs.remove_tree"
    node = function(owner)
    root = block(node.body)
    # Identify the recursive worker by its actual invocation on the pinned root.
    worker = single((n for n in node.body if isinstance(n, ast.FunctionDef)
                     and any(isinstance(s, ast.Expr) and ast.unparse(s.value) == f"{n.name}(fd, '')"
                             for s in root)), "root traversal")
    visit = call_index(root, worker.name)
    end = call_index(root, "os.rmdir")
    first_visit = next(i for i, stmt in enumerate(root) if calls(stmt, worker.name))
    guards(owner, "inode(check_removal_root(fd)) == expected", statements=root[:first_visit])
    guards(owner, "inode(os.stat(name, dir_fd=parent, follow_symlinks=False)) == expected",
           statements=root[visit + 1:end])

    loop = single((s for s in block(worker.body) if isinstance(s, ast.For) and has(s.iter, "os.listdir(fd)")),
                  "directory traversal")
    entries = block(loop.body)
    kind = branch(entries, "stat.S_ISDIR(before.st_mode)")
    stat = "os.stat(child, dir_fd=fd, follow_symlinks=False)"
    first = binding_index(entries, "before", stat)
    guards(owner, "signature(before) == entries.get(key)", "before.st_uid == UID",
           statements=entries[first + 1:entries.index(kind)])
    directories, files = block(kind.body), block(kind.orelse)
    recurse = call_index(directories, worker.name)
    refreshed = binding_index(directories, "current", stat)
    check(recurse < refreshed, "refresh directory identity after recursion")
    guards(owner, "os.path.samestat(before, os.fstat(held))", statements=directories[:recurse])
    rmdir, unlink = call_index(directories, "os.rmdir"), call_index(files, "os.unlink")
    guards(owner, "os.path.samestat(before, current)", "current.st_uid == UID",
           statements=directories[refreshed + 1:rmdir])
    marker = branch(files[:unlink], 'not prefix and child == ("run.json" if legacy else ROLE)')
    guards(owner, "set(os.listdir(fd)) == {child}", statements=block(marker.body))

    targets = {root[end].value: ("name", "parent"), directories[rmdir].value: ("child", "fd"),
               files[unlink].value: ("child", "fd")}
    for call in calls(node, "rmdir") + calls(node, "unlink"):
        check(call in targets, "removal outside verified block")
        name, fd = targets[call]
        check(call.args and ast.unparse(call.args[0]) == name
              and any(k.arg == "dir_fd" and ast.unparse(k.value) == fd for k in call.keywords), "unanchored removal")


log_guards()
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
guards("dev_runs.legacy_pair", "copied_inputs(run, summary)",
       'all(wire(run[key]) == wire(summary[key]) for key in '
       '("execution_fingerprint", "source_fingerprint", "started_at", "planned_builds"))',
       'all(run["tests"][key] == summary["tests"][key] for key in ("level", "schema"))')
before("dev_runs.legacy_pair", "legacy_identity", "check_report_activity", "check_run_binding")
guards("dev_runs.logs_only_purge", 'plan["operation"] == "purge"', 'set(plan["scopes"]) == {LOGS}',
       "pair.env_fd is None", "not lookup(pair.environment)", 'scope["clean"] == clean_binding(pair, scope["entries"])')
guards("dev_runs.retained_evidence", "not pair.legacy", "not lookup(pair.environment)", "read_plan(pair) == plan")
before("dev_runs.check_store", "locked", "active", "retained", "record", "cleanup_plan")
guards("dev_runs.check_store", "not preserved")
guards("dev_runs.inventory", "info.st_uid == UID", "info.st_dev == device", "info.st_nlink == 1",
       "not mode & 0o7022", "os.path.samestat(info, os.fstat(child))")
guards("dev_runs.check_scope", 'not row["child_started"] or row.get("cleanup_confirmed") is True',
       'run["run_id"] == summary["run_id"] == root.name',
       'all(item[key] == pair.marker[key] for item in (run, summary) for key in ("generation", "kind"))')
guards("dev_runs.removal_plan", 'complete["workers_recovered"] is True', "pair.cleaned()")
before("dev_runs.manual", "lock", "removal_plan", "deliver", "confirm", "apply")
before("console.confirm", "terminal", "fstat", "samestat", "deliver", "readline")
guards("dev_runs.manual", 'plan["operation"] == args.operation')
before("dev_runs.automatic_clean", "lock", "removal_plan", "verify", "apply")
before("dev_runs.persist", "exclusive_file", "fsync", "read_json", "publish_once", "read_plan")
recheck_guards()
before("dev_runs.recover", "recheck", "inventory", "lock_remainders", "check_scope", "recheck")
before("dev_runs.apply", "recheck", "persist", "recheck", "inventory", "check_scope", "remove_tree",
       "read_plan", "unlink")
apply_guards()
removal_guards()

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
automatic = function("console.progress_mode")
check({"auto", "compact", "full"} <= strings(automatic) and "raw" not in strings(automatic)
      and calls(function("dev_progress.Progress.__init__"), "progress_mode")
      and all(has(assignment("console", "INTERACTIVE"), item) for item in ("OUT", "ERR", "USABLE")),
      "automatic progress must depend on both terminals and never select raw")
mirror = function("dev_progress.Progress.child")
check(any(isinstance(n, ast.If) and "raw" in strings(n.test) and calls(n, "RawMirror")
          for n in ast.walk(mirror)) and len(calls(mirror, "RawMirror")) == 1,
      "only explicit raw may mirror the installer")
check("| " in strings(function("dev_progress.RawMirror.feed"))
      and "RUN_ID=" in strings(function("dev_records.safe"))
      and not calls(function("dev_progress.ProgressMirror.feed"), "decode"),
      "protect raw line boundaries and ignore combined text for filtered progress")
before("events.Receiver.__call__", "loads", "accept", "event")
before("events.Sender.send", "accept", "dumps", "flush")
before("dev_engine.stop_child", "write", "flush", "console")
check(literal("dev_smoke", "SMOKE_VERSION") == 3 and calls(function("dev_smoke.matches"), "expected_bytes")
      and calls(function("dev_smoke.matches"), "usage_bytes"), "new and archived smoke contracts")
# A historical read must opt in. No publisher may request an archived contract.
before("dev_records.Command.commit", "check_smoke_version", "write_record")
for module in ("dev_runs", "dev_records"):
    reads = calls(modules[module], "validate_result")
    check(reads and all(any(k.arg == "archived" and isinstance(k.value, ast.Constant)
                            and k.value.value is True for k in call.keywords) == (module == "dev_runs")
                        for call in reads), f"{module}: new and historical evidence must be distinguished")
check(not calls(function("dev_smoke.expected_bytes"), "screen")
      and not calls(function("dev_smoke.expected_bytes"), "rows")
      and calls(function("dev_smoke.observe"), "expected_bytes"),
      "smoke byte expectations must remain independent of CLI rendering")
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
