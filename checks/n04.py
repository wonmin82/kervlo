"""Check test registration and safety gates from source only. No Kervlo imports."""

import ast
from copy import deepcopy
import re
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path


def check(value, message):
    if not value:
        raise SystemExit(message)


modules = {p.stem: ast.parse(p.read_bytes(), filename=str(p), feature_version=(3, 11))
           for p in Path("lib").glob("*.py")}
tool = Path("tools/kervlo_policy.py")
modules["kervlo_policy"] = ast.parse(tool.read_bytes(), filename=str(tool), feature_version=(3, 11))


def assignment(module, key):
    node, = (n for n in modules[module].body if isinstance(n, ast.Assign)
             and ast.unparse(n.targets[0]) == key)
    return node.value


# Digest of sorted [package, id, level, probe, fixture] tuples from §9.3.
contracts = ast.literal_eval(assignment("test_contracts", "CONTRACTS"))
rows = sorted([p, i, level, probe, f] for f, (p, i, level, probe, _) in contracts.items())
check(sha256(json.dumps(rows).encode()).hexdigest() ==
      "e5bca52a4b268dc96e7c92ba9426ca310c35df2c6d98d70e1e99fa03b17955c5", "case contract drift")
check(Counter(r[2] for r in rows) == {"functional": 27, "acceptance": 38}, "level totals")
check(Counter(r[3] for r in rows) == {"consumer": 22, "cli": 13, "project": 12, "terminal": 5,
                                     "transfer": 11, "debugger": 2}, "probe totals")
check(ast.literal_eval(assignment("test_contracts", "TOOLS")) == {"meson-ninja": ("ninja",)},
      "test-only dependency changed")


# The operator worksheet is deliberately incomplete. Only Wget's two
# loopback fixtures can run without equipment among the transfer probes.
loopback = ast.literal_eval(assignment("local_report", "LOOPBACK"))
needed = ast.literal_eval(assignment("kervlo_policy", "NEEDED"))
worksheet = json.loads(Path("tools/kervlo_equipment.example.json").read_bytes())
transfers = {f"{p}/{i}" for p, i, _, probe, _ in rows if probe == "transfer"}
check(loopback == {"wget/download", "wget/archive"} and set(needed) == transfers - loopback,
      "local transfer authorization drift")
for label, fields in needed.items():
    for key in fields.split():
        placeholder = 0 if key == "redirect_blocked" else None
        check(key in worksheet[label] and worksheet[label][key] == placeholder,
              f"missing or populated equipment field: {label}.{key}")
local = [row for row in rows if "/".join(row[:2]) not in needed]
check(Counter(row[2] for row in local) == {"functional": 27, "acceptance": 29}, "local policy totals")


def registrations(module):
    handlers = assignment(module, "HANDLERS")
    functions = {n.name for n in modules[module].body if isinstance(n, ast.FunctionDef)}
    for node in modules[module].body:
        if isinstance(node, ast.ImportFrom) and node.module in modules:
            functions.update(alias.name for alias in node.names)
    for key, value in zip(handlers.keys, handlers.values, strict=True):
        if key is None:
            check(isinstance(value, ast.Call) and ast.unparse(value.func) == "dict.fromkeys"
                  and len(value.args) == 2 and not value.keywords and value.args[1].id in functions,
                  "unexpected controller spread")
            table = assignment(module, value.args[0].id)
            yield from ((ast.literal_eval(item), value.args[1].id) for item in table.keys)
            continue
        check(isinstance(value, ast.Name) and value.id in functions, f"unregistered controller in {module}")
        yield ast.literal_eval(key), value.id


def registry_valid(keys):
    return Counter(keys) == Counter(contracts.keys())


bindings = [*registrations("test_probes"), *registrations("test_native")]
keys = [key for key, _ in bindings]
check(registry_valid(keys), "missing, duplicate or unregistered handler")
for malformed in (keys[1:], [*keys, keys[0]], [*keys[1:], "unregistered"]):
    check(not registry_valid(malformed), "registry mutation accepted")


def correct_bindings(pairs):
    # Ordered independently of declaration order. The digest pins the reviewed
    # fixture to function associations, including both consumer table spreads.
    return sha256(json.dumps(sorted(pairs)).encode()).hexdigest() == "b7496621d6365120bb3eb2a2c710758c5299a20323ad275cb4672f9cbeeb1b14"


check(correct_bindings(bindings), "wrong fixture controller")
swapped = [(key, "git_local" if key == "git-ssh" else handler) for key, handler in bindings]
check(not correct_bindings(swapped), "wrong existing handler accepted")


def function(module, name):
    scopes = [modules[module], *(n for n in modules[module].body if isinstance(n, ast.ClassDef))]
    if "." in name:
        owner, name = name.split(".")
        scope, = (n for n in scopes if isinstance(n, ast.ClassDef) and n.name == owner)
        scopes = [scope]
    node, = (n for scope in scopes for n in scope.body if isinstance(n, ast.FunctionDef) and n.name == name
             and (module != "test_runtime" or name != "command" or scope == modules[module]))
    return node


# Match statement lists within their actual owner. An ellipsis allows
# intervening work, never a jump over a direct exit from that suite.
def exits(node):
    if isinstance(node, ast.If):
        if isinstance(node.test, ast.Constant):
            return any(map(exits, node.body if node.test.value else node.orelse))
        return any(map(exits, node.body)) and any(map(exits, node.orelse))
    return isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue))


def structure(actual, expected):
    if isinstance(expected, list):
        remaining = iter(actual)
        gap = False
        for item in expected:
            if isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant) and item.value.value is ...:
                gap = True
                continue
            for node in remaining:
                if structure(node, item):
                    break
                if not gap or exits(node):
                    return False
            else:
                return False
            gap = False
        return gap or not list(remaining)
    if isinstance(expected, ast.AST):
        return type(actual) is type(expected) and all(
            structure(getattr(actual, key), value) for key, value in ast.iter_fields(expected))
    return type(actual) is type(expected) and actual == expected


def suite(tree, source):
    return structure(tree.body, ast.parse(source).body)


def normalized(tree):
    result = deepcopy(tree)
    for node in ast.walk(result):
        for field, body in ast.iter_fields(node):
            if field in ("body", "orelse", "finalbody") and isinstance(body, list):
                body[:] = [s for s in body if not isinstance(s, ast.Pass) and not (
                    isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant) and isinstance(s.value.value, str))]
    return result


def calls_to(tree, name):
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name) and n.func.id == name]


def matches_in(tree, target):
    return [node for node in ast.walk(tree) if type(node) is type(target) and structure(node, target)]


def substitute(tree, before, after):
    # Select one complete statement or expression, including its context.
    target, = ast.parse(before).body
    replacement, = ast.parse(after).body
    if isinstance(target, ast.Expr) and isinstance(replacement, ast.Expr):
        target, replacement = target.value, replacement.value
    matches = matches_in(tree, target)
    check(len(matches) == 1, f"{before}: expected one mutation site, got {len(matches)}")

    replace_node(tree, matches[0], replacement)


def replace_node(tree, target, replacement):
    class Replace(ast.NodeTransformer):
        def visit(self, node):
            return replacement if node is target else super().visit(node)

    Replace().visit(tree)


# PR #30. Match real statements in their owning suites before the slower
# catalog checks. A new return, shadow function or disabled block cannot
# supply a missing call. Reuse the same patterns on mutated source copies.
def review(number, module, method, pattern, before, after, *additional):
    original = function(module, method)
    diagnostic = f"PR-R{number:02d} {module}.{method}"
    check(suite(normalized(original), pattern), diagnostic)
    for target, replacement in ((before, after), *additional):
        tree = deepcopy(original)
        substitute(tree, target, replacement)
        altered, = ast.parse(ast.unparse(tree), feature_version=(3, 11)).body
        check(not suite(normalized(altered), pattern), diagnostic + " accepted mutation of " + target)


review(1, "dev_runs", "recover", """
pair.remaining = {}
recheck(pair, plan)
if plan["operation"] == "clean" and pair.env_fd is None:
    retained_evidence(pair, plan)
elif plan["operation"] == "clean":
    check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    ...
    entries = inventory(fd, logs=path == pair.logs)
    pair.remaining[path] = entries
    if path == pair.environment and acquire:
        lock_remainders(pair, entries)
    check_scope(pair, fd, entries, path == pair.logs, retry=True, recovery=plan)
recheck(pair, plan)
""", "lock_remainders(pair, entries)", "pass")
review(1, "dev_runs", "lock_remainders", """
...
for home in sorted(homes, key=lambda path: (path != "home", path)):
    ...
    with contextlib.ExitStack() as handles:
        ...
        fd = os.open("lock", os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        pair.stack.callback(os.close, fd)
    ...
    lock(fd, True)
""", "lock(fd, True)", "lock(fd, False)")
review(2, "dev_runs", "check_scope", """
...
if logs or pair.legacy:
    directories.add("logs")
    if not pair.legacy:
        files.add("complete.json")
        if pair.marker["kind"] == "verify":
            files.update(("verify.log", "verify.json"))
        ...
...
for path, stamp in entries.items():
    if any(path.startswith(home + "/") for home in homes):
        continue
    require((path in directories and stamp[2] == stat.S_IFDIR)
            or (path in files and stamp[2] == stat.S_IFREG), "unmanaged run entry or wrong type")
for home in homes:
    if home in entries and not retry:
        check_store(root / home, pair.stack)
""", "stamp[2] == stat.S_IFREG", "True")
review(3, "local_report", "read_json", """
if expected is not UNBOUND:
    check_digest(expected, label)
...
if expected is not UNBOUND:
    require(digest(raw) == expected, f"{label}: published bytes changed")
...
""", "check_digest(expected, label)", "pass")
review(3, "dev_records", "validate_stages", """
...
for step in (engine, reader):
    number = step["code"]
    require((number is None or (type(number) is int and number in (0, 1, 130)))
            and (step["status"] != "NOT_RUN" or number is None)
            and step == stage(number, step["status"] != "NOT_RUN"), "inconsistent stage")
...
""", 'step["status"] != "NOT_RUN" or number is None', "True")
review(4, "dev_engine", "run_engine", """
...
def authorize():
    first = args.action == "verify" and not results[0]["child_started"]
    if first and not candidate:
        compare()
    current, now = request.policy.check()
    if first or candidate:
        policy = request.policy
        if first:
            require(current.expires == policy.expires and current.grants == policy.grants,
                    "initial authorization changed")
        require(now < selection["expires"] and current.equipment == policy.equipment
                and {"/".join(key) for key in policy.permissions.blocked} == selection["denials"].keys(),
                "standard authorization changed before installation")
...
""", "current.grants == policy.grants", "True")
review(5, "kervlo", "main", """
...
if command == "dev":
    args.loaded = LOADED
    if args.action == "smoke" or getattr(args, "with_smoke", False):
        args.candidate = Candidate(ROOT, args, stop.check, report_warning)
        args.engine = args.candidate.engine
        stop.check()
    else:
        args.engine = engine_digests(ROOT)
    require("lib/kervlo.py" in LOADED, "unmeasured developer entry point")
    require(LOADED and all(args.engine.get(name) == stamp for name, stamp in LOADED.items()),
            "loaded engine changed, start a new run")
    if args.action == "smoke":
        result = standalone(args.candidate)
        stop.check()
        return result
...
""", "args.engine.get(name) == stamp", "True")
review(6, "dev_engine", "run_engine", """
...
if args.action == "verify":
    standard_plan(dict(tests=selection, host=host, requested_names=args.names, policy_exclusions=exclusions), plan)
    require(request.policy.now() < selection["expires"], "expired verification plan")
...
with contextlib.ExitStack() as stack:
    ...
    if candidate:
        candidate.deadline = time.monotonic() + candidate.remaining
        candidate.recheck(compare)
        candidate.remaining = candidate.deadline - time.monotonic()
        candidate.deadline = None
    else:
        compare()
    stop.check()
    with new_run(home, args.action, candidate) as pair, contextlib.ExitStack() as diagnostic_dirs:
        ...
...
""", 'request.policy.now() < selection["expires"]', "True")
review(7, "dev_records", "publish_once", """
...
if sys.platform == "darwin":
    rename, flag = libc.renameatx_np, 4
else:
    rename, flag = libc.renameat2, 1
source, target = os.fsencode(private), os.fsencode(name)
if checkpoint:
    checkpoint()
if rename(fd, source, fd, target, flag) != 0:
    raise OSError(ctypes.get_errno(), "exclusive publication failed")
""", "rename, flag = libc.renameat2, 1", "rename, flag = libc.renameat2, 0")
review(8, "dev_records", "validate_result", """
...
created = completion["created"]
...
require(type(created) is dict and required_logs(raw.get("summary.json")) <= created.keys()
        and all(type(v) is list and all(type(n) is int for n in v) for v in created.values())
        and log_index(fd, created, guide) == completion["log_index"], "mandatory log evidence changed")
...
return raw
""", 'log_index(fd, created, guide) == completion["log_index"]', "True")
review(9, "local_report", "report_local", """
try:
    return read_report(directory, invocation=invocation, emit=emit)
except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
    return Review("FAIL", 1, "saved evidence is invalid, unavailable or inconsistent")
""", 'Review("FAIL", 1, "saved evidence is invalid, unavailable or inconsistent")', "None")
review(9, "kervlo_policy", "main", """
...
if args.profile == "report-local":
    ...
    review = report_local(args.run_directory)
    if review.reason and sys.stderr is not None:
        print(review.reason, file=sys.stderr)
    return review.code
...
""", "return review.code", "return 0")
review(10, "dev_records", "failures", """
...
for rows, role in ((report.get("results", []), "install"),
                   (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                   (tests.get("cases", []), "test")):
    ...
    for row in usable:
        ...
        if role == "test":
            target += "/" + row["id"]
            if target in confirmed:
                continue
            if target in uncertain:
                continue
            path = "tests/" + target + ".log"
        elif role == "auxiliary":
            path = "auxiliary-" + package + "/" + path
        ...
yield from deferred
""", "target in confirmed", "True")
review(11, "dev_runs", "show", """
...
try:
    if not pair.legacy and state == "INDETERMINATE":
        ...
        originals = validate_result(fd, pair.marker, complete, guide=guide, bound=bound)
        ...
        state = complete["status"]
    else:
        ...
        if pair.legacy and state == "INDETERMINATE":
            ...
            state = summary["status"]
except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
    ...
    detail = ("legacy originals" if pair.legacy else "complete.json") + " / " + damage(error)
    ...
...
""", 'pair.legacy and state == "INDETERMINATE"', "pair.legacy")
review(12, "test_verdicts", "registry_identity", """
fixtures = {label: (name, asdict(FIXTURES[name]), case_scopes(label)) for label, name in CASES.items()}
return dict(version=1, digest=identity_hash(fixtures))
""", "asdict(FIXTURES[name])", "name")
review(13, "dev_records", "display", """
output = sys.stdout
try:
    ...
    self.display_progress.finish()
    if output is None:
        raise OSError("standard output unavailable")
    identifier = self.pair.logs.name
    interactive = self.display_progress.stdout_tty
    print(("Run " if interactive else "RUN_ID=") + identifier, file=output, flush=True)
    lines = []
    ...
except (Exception, KeyboardInterrupt):
    self.discard(output)
    ...
finally:
    self.display_progress.sink.close()
""", '"Run " if interactive else "RUN_ID="', '"RUN_ID="')
review(14, "kervlo", "arguments", """
...
for execution in (build, verify):
    for option in ("--jobs", "--link-jobs", "--diagnostics"):
        prefixes = [option[:end] for end in range(3, len(option))]
        options = {"nargs": 0} if option == "--diagnostics" else {"type": job_count}
        execution.add_argument(*prefixes, dest=option[2:].replace("-", "_"), default=argparse.SUPPRESS,
                               help=argparse.SUPPRESS, action=ExecutionOption, **options)
    ...
...
""", "range(3, len(option))", "range(4, len(option))")
print("PR #30: PR-R01 through PR-R14 positive and negative AST controls")
# Independent re-review probes A, B and C. Keep these distinct from the
# membership, lock and type checks above.
review(17, "dev_records", "failure_lines", """
confirmed, resolved = None, None
uncertain = set()
stopped = set()
if report:
    try:
        confirmed, uncertain = saved_exclusions(run, report)
        ...
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
        ...
findings = list(failures(report, confirmed or set(), uncertain, stopped,
                         include_skips=confirmed is not None and (trusted or bound), live_plan=live_plan)) if report else []
...
for detail, path in findings[:3]:
    yield detail
...
""", "confirmed or set()", "set()")
review(19, "dev_runs", "remainder", """
try:
    ...
    pair.validate()
    cleaned = pair.cleaned()
    if plan:
        require(plan["operation"] == operation, "wrong recovery operation")
        if recovered is None:
            recheck(pair, plan)
    ...
    for path in paths:
        ...
        held = pair.fd if path == pair.logs else pair.env_fd
        if info:
            require(held is not None and os.path.samestat(info, os.fstat(held)), "unverified root")
            if plan:
                require(scope and inode(info) == scope["root"], "replaced root")
            ...
        else:
            require(held is None and (scope or cleaned or (plan and logs_only_purge(pair, plan))), "unexplained absence")
            ...
    ...
except (KeyError, TypeError, OSError, ValueError, AttributeError):
    ...
""", 'inode(info) == scope["root"]', "True")
review(15, "dev_runs", "check_scope", """
...
deleting_logs = recovery is not None and recovery["phase"] == "logs" and recovery["operation"] == "purge"
if pair.legacy:
    legacy_identity(record(evidence, "run.json"), root.name)
if logs and deleting_logs and "initial" in recovery["scopes"][LOGS]:
    ...
if logs and deleting_logs and "early" in recovery["scopes"][LOGS]:
    check_early_tail(pair, entries, recovery)
    return
...
if not pair.legacy and lookup(pair.logs / "complete.json"):
    complete = record(pair.fd, "complete.json")
    if not deleting_logs or not logs or not complete["originals"]:
        originals = validate_result(pair.fd, pair.marker, complete)
        if logs and ("host_entries" in complete or set(originals) == {"run.json"}):
            check_host_entries(complete, entries)
        if pair.marker["schema"] == 2:
            require(complete["smoke"]["recovered"] is True and complete["smoke"]["cleaned"] is True
                    and complete["installs"]["recovered"] is True and complete["workers_recovered"] is True, "worker or copy recovery unconfirmed")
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
...
""", 'empty_child(pair.fd, "logs")', "True")

review(15, "dev_runs", "check_early_tail", """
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
    ...
if "verify.log" in entries:
    check_log(pair.fd, complete["log"])
""", 'plan["phase"] == "logs"', "True")
review(16, "dev_records", "installation_logs", """
...
for name, row in auxiliary.items():
    ...
    prefix = f"auxiliary-{name}/"
    event = prefix + "results.jsonl"
    if event in created or "log" in row:
        require(row.get("events", "results.jsonl") == "results.jsonl", "wrong auxiliary event")
        paths.add(event)
    if "log" in row or row["child_started"]:
        require(row["log"] == f"logs/{name}.log" and event in paths, "wrong auxiliary log")
        paths.add(prefix + row["log"])
return paths
""", 'event in created or "log" in row', '"log" in row')
review(17, "test_verdicts", "saved_exclusions", """
...
verify_identity(run, report)
...
full = not names or len(names) == 26
excluded = exclusions(plan["policy"]) if full else set()
rejected = False
if failed_selection(report):
    excluded = set()
    rejected = run.get("kind", "build") == "build"
    if rejected:
        check_rejected_plan(run, report)
...
if excluded:
    ...
    if plan["schema"] == 2:
        require(plan["denials"].keys() == excluded, "inconsistent initial exclusions")
...
if plan["schema"] == 1:
    return legacy_exclusions(run, report, excluded, saved, installs)
contracts = {label: saved_contract(*saved[label]) for label in excluded}
labels = confirmed_labels(run, rows, excluded, contracts)
for label, row in zip(saved, rows, strict=True):
    if label in labels:
        check_saved_installation(row, installs[row["package"]])
require(integer(tests["confirmed_exclusions"], len(labels))
        and ("confirmed_labels" not in tests or tests["confirmed_labels"] == sorted(labels)),
        "unverified exclusion summary")
return labels, set()
""", 'exclusions(plan["policy"]) if full else set()', 'exclusions(plan["policy"])')
review(18, "test_verdicts", "verify_identity", """
...
require(plan["level"] == tests["level"] == "acceptance", "Expected acceptance evidence")
require(all("confirmed_labels" not in owner for owner in (run, report, plan))
        and (version == 2 or "confirmed_labels" not in tests), "Misplaced confirmed labels")
...
""", 'version == 2 or "confirmed_labels" not in tests', "True")
review(19, "dev_runs", "cleaned", """
if self.legacy or not lookup(self.logs / "clean.json"):
    return False
proof = record(self.fd, "clean.json")
require(self.env_fd is None and not lookup(self.environment) and proof.get("removed") is True
        and wire(proof) == wire(dict(self.marker, removed=True)), "contradictory removal record")
return True
""", 'self.env_fd is None and not lookup(self.environment) and proof.get("removed") is True '
     'and wire(proof) == wire(dict(self.marker, removed=True))',
     'self.env_fd is None and not lookup(self.environment) and proof == dict(self.marker, removed=True)')
review(20, "dev_records", "failures", """
...
for rows, role in ((report.get("results", []), "install"),
                   (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                   (tests.get("cases", []), "test")):
    ...
    for row in usable:
        ...
        if role != "test":
            reason = installation_detail(row, reason, live_plan=live_plan)
        label = failure_detail(f"{role} {target}")
        if role == "test" and reason == "missing or changed authorization: case":
            detail = "missing or changed authorization: case"
        else:
            detail = failure_detail(reason)
        finding = (label + " " + detail)[:240], path
        ...
yield from deferred
""", "reason = installation_detail(row, reason, live_plan=live_plan)", "pass")
review(20, "dev_records", "child_outcome", """
started, completion, code = row.get("child_started"), row.get("completion"), row.get("exit_code")
if started is False and completion is None and code is None:
    return "child not started"
if started is not True:
    return "child outcome unknown"
if completion == "user_interruption":
    return "child interrupted"
if completion == "normal_exit" and type(code) is int and child_code_in_range(code):
    return f"child signal {-code}" if code < 0 else f"child exit {code}"
return "no confirmed child return"
""", "type(code) is int", "True")
review(16, "dev_records", "required_logs", """
...
if report:
    ...
    for name, row in tests.get("auxiliary_installs", {}).items():
        if row["child_started"] or "log" in row:
            paths.add(f"auxiliary-{name}/logs/{name}.log")
        if "events" in row or "log" in row or row["child_started"]:
            paths.add(f"auxiliary-{name}/results.jsonl")
return paths
""", '"events" in row', "False")
review(18, "local_report", "read_report", """
...
scope = verify_plan(run, report)
computed = verify_evidence(run, report, scope)
fields = {"policy_result", "full_acceptance", "run_fingerprint", "confirmed_exclusions", "confirmed_labels"}
require(fields.isdisjoint(run) and fields.isdisjoint(report) and "evidence_error" not in tests
        and fields.isdisjoint(plan) and {"denials", "authority_digest"}.isdisjoint(tests)
        and tests["success"] is False, "Mixed report fields")
...
""", '"confirmed_labels"', '"unrecognized"')
review(19, "dev_runs", "show", """
...
try:
    cleaned = pair.cleaned()
    if cleaned:
        retention = "REMOVED"
except (ValueError, TypeError, KeyError, OSError, AttributeError):
    cleaned = None
    retention = "UNKNOWN (clean.json invalid or inconsistent)"
...
""", "cleaned = None", "raise")
review(20, "dev_records", "installation_detail", """
reason = failure_detail(reason)
if receipt_problem(row):
    status = "receipt " + row["receipt_status"]
    reason = f"{status} | {reason}" if live_plan is None and reason != "PASS" else status
diagnostics = row.get("diagnostics")
phase = diagnostics.get("failure_phase") if isinstance(diagnostics, dict) else None
...
prefix = f"{label} | " if known else ""
return f"{prefix}{child_outcome(row)} | {reason}"
""", 'diagnostics.get("failure_phase")', "None")
print("PR #30: PR-R15 through PR-R20, including probes A through C")


# Independent probes D, E and F exercise identity, anchor release and the displayed count.
review(26, "dev_records", "present", """
...
with contextlib.ExitStack() as handles:
    ...
    with regular_file(fd, parts[-1]) as stream:
        file_info(fd, parts[-1], stream)
        info = os.fstat(stream.fileno())
        require(expected is UNBOUND or inode(info) == expected, "replaced evidence file")
        return inode(info) + [info.st_ctime_ns, info.st_size]
""", "inode(info) == expected", "True")
review(24, "dev_runs", "remove_tree", """
def descend(fd, prefix, only=None):
    ...
    for child in sorted(os.listdir(fd), key=priority):
        ...
        checkpoint()
        ...
        if stat.S_ISDIR(before.st_mode):
            ...
            home = env_pair is not None and key == "home"
            ...
            os.rmdir(child, dir_fd=fd)
            if home:
                require(child not in os.listdir(fd), "home removal incomplete")
                env_pair.anchors.pop(env_pair.environment / "home", None)
                env_pair.home_removed = True
        else:
            if not prefix and child == ("run.json" if legacy else ROLE):
                require(set(os.listdir(fd)) == {child}, "identity must be last")
                check_removal_root(fd)
                defer_retirement_interrupts(final_stack if final_stack is not None else local)
            os.unlink(child, dir_fd=fd)
...
""", 'env_pair.anchors.pop(env_pair.environment / "home", None)', "pass")
review(22, "dev_records", "failure_lines", """
...
if resolved is None or uncertain:
    yield "Affected unknown (incomplete or inconsistent saved evidence)"
elif not resolved:
    yield "Affected unknown (unresolved results)"
else:
    yield f"Affected {len(findings)}"
if uncertain:
    yield "Some initial denials could not be verified"
for detail, path in findings[:3]:
    yield detail
...
""", 'yield f"Affected {len(findings)}"', 'yield "Affected 1"')

review(21, "build_diagnostics", "exclusive_file", """
...
raw = os.open(name, flags, 0o600, dir_fd=fd)
try:
    if tracker is not None:
        duplicate = relative in tracker.created
        tracker.created[relative] = None
        require(not duplicate, "duplicate evidence writer")
    stream = os.fdopen(raw, "wb", closefd=False)
    try:
        file_info(fd, name, stream)
        if tracker is not None:
            tracker.track(relative, stream)
        yield stream
    finally:
        try:
            stream.close()
        except (Exception, KeyboardInterrupt):
            if tracker is not None:
                tracker.created[relative] = None
            raise
finally:
    try:
        os.close(raw)
    except (Exception, KeyboardInterrupt):
        if tracker is not None:
            tracker.created[relative] = None
        raise
""", 'if tracker is not None:\n    duplicate = relative in tracker.created\n    tracker.created[relative] = None\n'
     '    require(not duplicate, "duplicate evidence writer")', "pass")
review(22, "test_verdicts", "history_level", """
...
require(integer(run["schema"], 1) and integer(report["schema"], 1)
        and ("tests" in run) == ("tests" in report), "inconsistent report layout")
level = "install"
if "tests" in run:
    plan, tests = run["tests"], report["tests"]
    require(type(plan) is dict and type(tests) in (dict, UnmeteredReceipts) and plan["level"] == tests["level"]
            and plan["level"] in ("functional", "acceptance"), "inconsistent test level")
    level = plan["level"]
    if level == "acceptance":
        return level
    ...
...
return level
""", 'plan["level"] == tests["level"]', "True")
review(23, "test_verdicts", "check_label_paths", """
require(depth <= 64, "excessive evidence depth")
if isinstance(value, dict):
    for key, item in value.items():
        if key == "confirmed_labels":
            require(allow_summary and depth == 1 and type(item) is list
                    and all(type(label) is str for label in item) and item == sorted(set(item)),
                    "misplaced or invalid confirmed labels")
        check_label_paths(item, allow_summary=allow_summary and depth == 0 and key == "tests", depth=depth + 1)
elif isinstance(value, (list, tuple)):
    for child in value:
        check_label_paths(child, depth=depth + 1)
""", "check_label_paths(child, depth=depth + 1)", "pass")
review(24, "dev_records", "cleanup", """
...
try:
    verify()
    automatic_clean(self.pair, self.stop.check, verify)
    self.removed = True
except (Exception, KeyboardInterrupt):
    message = "Optional cleanup incomplete. " + remainder(self.pair, "clean")
    self.warn(message)
    with contextlib.suppress(Exception, KeyboardInterrupt):
        self.pair.validate(logs_only=True)
        require(visible(self.pair.logs, self.fd), "log path replaced")
        self.append_warning(message)
""", "self.pair.validate(logs_only=True)", "self.pair.validate()")
review(25, "dev_runs", "logs_only_purge", """
if pair.legacy or RUNS in plan["scopes"]:
    return False
require(plan["schema"] == 3 and plan["operation"] == "purge" and set(plan["scopes"]) == {LOGS}
        and pair.env_fd is None and not lookup(pair.environment), "wrong logs-only scope")
scope = plan["scopes"][LOGS]
require(scope["clean"] == clean_binding(pair, scope["entries"])
        and (pair.cleaned() or plan["phase"] == "logs"), "unproven prior clean")
return True
""", 'scope["clean"] == clean_binding(pair, scope["entries"])', "True")
review(26, "dev_records", "check_outputs", """
for name, key in (("verify.log", "log"), ("summary.txt", "summary_text")):
    required = completion["kind"] == "verify" if name == "verify.log" else "summary.json" in completion["originals"]
    try:
        if key not in completion or (required and completion[key] is None):
            guide[name] = "identity unverified"
            continue
        if not required:
            require(completion[key] is None and name not in os.listdir(fd), "unexpected " + name)
            guide[name] = "not created"
            continue
        if name == "verify.log":
            check_log(fd, completion[key], exact=exact)
        else:
            check_text(fd, completion[key])
        guide[name] = "verified"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        guide[name] = damage_status(error)
""", "check_log(fd, completion[key], exact=exact)", "os.stat(name, dir_fd=fd)")
review(26, "dev_records", "check_text", """
check_digest(expected, "summary.txt")
with regular_file(fd, "summary.txt") as text:
    file_info(fd, "summary.txt", text)
    before = os.fstat(text.fileno())
    left = expected["length"]
    require(before.st_size == left <= 16 << 20, "summary.txt size mismatch")
    digest = hashlib.sha256()
    while left:
        block = text.read(min(left, 65536))
        require(block, "short summary.txt")
        digest.update(block)
        left -= len(block)
    after = os.fstat(text.fileno())
    file_info(fd, "summary.txt", text)
    require(after.st_size == before.st_size and after.st_ctime_ns == before.st_ctime_ns
            and dict(length=after.st_size, sha256=digest.hexdigest()) == expected, "summary.txt changed")
""", 'digest.hexdigest()', 'expected["sha256"]')
print("PR #30: PR-R21 through PR-R26, including probes D through F")


# The first three mutations are the independent review probes G, H and I.
review(27, "dev_engine", "attempt", """
...
try:
    ...
    with delivery(nodes, fingerprint) as (parent, child), exclusive_file(
            logs_fd, name, tracker=stop.command, relative=relative) as stream:
        ...
        log.write(b"\\n" + json_line(result))
        log.flush()
        stop.command.created[relative] = evidence.seal(logs_fd, name, log, writer)
        if start_recorded:
            ...
        stop.progress(result["package"] + " " + result["status"])
    if denial is not None:
        raise denial
except ATTEMPT_ERRORS as error:
    add_runner_error(result, error)
...
""", "stop.command.created[relative] = evidence.seal(logs_fd, name, log, writer)",
       "try:\n    stop.command.created[relative] = evidence.seal(logs_fd, name, log, writer)\nexcept ValueError:\n    pass")
review(28, "dev_records", "failures", """
...
for rows, role in ((report.get("results", []), "install"),
                   (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                   (tests.get("cases", []), "test")):
    if not isinstance(rows, list):
        continue
    usable = [item for item in rows if observed_row(item, role, stopped)]
    for row in usable:
        package = row["package"]
        if (row["status"] in ("PASS", "SKIPPED") and not row.get("runner_error")
                and row.get("cleanup", True) is True and (role == "test" or not receipt_problem(row))):
            continue
        ...
        label = failure_detail(f"{role} {target}")
        if role == "test" and reason == "missing or changed authorization: case":
            detail = "missing or changed authorization: case"
        else:
            detail = failure_detail(reason)
        finding = (label + " " + detail)[:240], path
        ...
yield from deferred
""", "observed_row(item, role, stopped)", 'observed_row(item, role, stopped) and item["status"] != "FAIL"')
review(29, "dev_records", "validate_result", """
...
if kind == "verify":
    final = record(fd, "verify.json", completion["verification"])
    require(wire(final) == wire({k: v for k, v in completion.items() if k != "verification"}),
            "verify.json mismatch")
    guide["verify.json"] = "verified"
else:
    require("verification" not in completion and completion["log"] is None, "mixed command records")
...
check_outputs(fd, completion, exact, guide)
for name in completion["absent"]:
    ...
...
""", "check_outputs(fd, completion, exact, guide)", "if exact:\n    check_outputs(fd, completion, exact, guide)")

# Exercise the underlying faults separately from the review probes.
review(27, "dev_engine", "attempt", """
...
try:
    ...
    with delivery(nodes, fingerprint) as (parent, child), exclusive_file(
            logs_fd, name, tracker=stop.command, relative=relative) as stream:
        writer = stop.command.created[relative]
        stop.command.created[relative] = None
        result.update(command=command, log=log_path)
        log = InstallLog(stream)
        ...
    if denial is not None:
        raise denial
except ATTEMPT_ERRORS as error:
    add_runner_error(result, error)
...
""", "stop.command.created[relative] = None", "stop.command.created[relative] = writer")
review(27, "dev_engine", "seal", """
stamp = os.fstat(log.fileno())
require(inode(stamp) == writer, "install log writer changed")
with regular_file(fd, name, stamp) as stream:
    file_info(fd, name, stream)
    require(hashlib.file_digest(stream, "sha256").digest() == log.digest.digest(), "install log content changed")
self.logs[name] = fd, stamp
return writer
""", 'hashlib.file_digest(stream, "sha256").digest() == log.digest.digest()', "True")
review(28, "dev_records", "failure_lines", """
confirmed, resolved = None, None
uncertain = set()
stopped = set()
if report:
    try:
        confirmed, uncertain = saved_exclusions(run, report)
        stopped = stopped_children(run, report)
        if trusted:
            resolved = history_resolved(run, report) and not stopped
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
        ...
findings = list(failures(report, confirmed or set(), uncertain, stopped,
                         include_skips=confirmed is not None and (trusted or bound), live_plan=live_plan)) if report else []
...
""", "resolved = history_resolved(run, report) and not stopped", "resolved = True")
review(28, "test_verdicts", "history_case_status", """
require(row["run_id"] == run["run_id"] and row["level"] == level
        and (row["package"], row["id"]) == tuple(entry[:2]), "wrong case identity")
if row["status"] is None:
    require(row["reason"] == "unresolved test result"
            and row.keys() == {"package", "id", "level", "run_id", "status", "reason", "installation"},
            "invalid unresolved case")
    return None
require(observed_row(row, "test") and integer(row["schema"], 1) and row["event"] == "terminal"
        and row["fixture"] == entry[3] and type(row["cleanup"]) is bool, "invalid terminal case")
require(row.get("runner_error") is None, "contradictory terminal error")
if row.get("attempted") is True:
    require(row["phase"] == "execution" or (row["phase"] == "prerequisites" and entry[2] == "transfer"
            and row["fixture"] in INPUT_FILES), "attempt before resource use")
if row["status"] == "PASS":
    require(row["phase"] == "execution" and row["post_audit"] == "PASS" and row["cleanup"] is True
            and row["reason"] is None and row["first_denial"] is None, "inconsistent historical pass")
if run["tests"]["schema"] == 2:
    require(type(row["attempted"]) is bool and
            (row["status"] != "PASS" or row["attempted"] is True) and
            (row["status"] != "NOT_RUN" or row["attempted"] is False), "invalid attempt history")
return row["status"]
""", """if row["status"] is None:
    require(row["reason"] == "unresolved test result"
            and row.keys() == {"package", "id", "level", "run_id", "status", "reason", "installation"},
            "invalid unresolved case")
    return None""", 'if "status" not in row:\n    return "PASS"')
review(29, "dev_records", "validate_result", """
...
originals = completion["originals"]
require(type(originals) is dict and set(originals) <= {"run.json", "summary.json"}, "unknown original")
require(completion["absent"] == {name: completion["reason"] for name in ("run.json", "summary.json")
                                 if name not in originals}, "unexplained absence")
check_outputs(fd, completion, exact, guide)
...
for name, stamp in originals.items():
    try:
        item = record(fd, name, stamp)
        ...
        raw[name] = item
        guide[name] = "verified"
    except (OSError, ValueError, KeyError, TypeError) as error:
        guide[name] = damage_status(error)
for name in originals:
    require(name in raw, name + " " + guide[name])
validate_stages(kind, completion, raw)
...
for name in ("verify.log", "summary.txt"):
    require(guide[name] in ("verified", "not created"), name + " " + guide[name])
guide["complete.json"] = "verified"
return raw
""", "type(originals) is dict", 'type(originals) is dict and record(fd, "run.json", originals["run.json"])')

for producer, key, states in (
        ("dev_engine", "INSTALL_STATES", ("NOT_RUN", "RUNNING", "PASS", "FAIL", "SKIPPED", "INTERRUPTED")),
        ("test_runner", "CASE_STATES", ("PASS", "FAIL", "NOT_RUN", "UNAVAILABLE", "INTERRUPTED"))):
    check(ast.literal_eval(assignment("test_verdicts", key)) == states and any(
        isinstance(node, ast.ImportFrom) and node.module == "test_verdicts"
        and any(alias.name == key and alias.asname == "STATES" for alias in node.names)
        for node in modules[producer].body), f"PR-R28 {producer} outcome vocabulary")
# J through L exercise presentation only. The reader keeps its own strict checks.
review(30, "test_verdicts", "observed_row", """
if (not isinstance(row, dict) or not isinstance(row.get("package"), str)
        or not re.fullmatch("[a-z][a-z0-9-]{0,47}", row["package"]) or "status" not in row):
    return False
status = row["status"]
if role == "test":
    return (isinstance(row.get("id"), str) and re.fullmatch("[a-z0-9-]{1,48}", row["id"]) is not None
            and status in CASE_STATES)
if status == "RUNNING":
    return (role, row["package"]) in stopped
return status in INSTALL_STATES and (role == "install" or status != "SKIPPED")
""", 'return (role, row["package"]) in stopped', "return False")
review(31, "test_verdicts", "check_legacy_attempts", """
plan = run["tests"]
terminal = [row for row, entry, level in zip(rows, plan["cases"], plan["levels"], strict=True)
            if history_case_status(run, row, entry, level) is not None]
...
""", "history_case_status(run, row, entry, level) is not None", "True")
review(32, "test_verdicts", "history_resolved", """
...
for level, group in counts.items():
    check_counts(tests["counts"][level], group, "summary.tests.counts." + level)
return all(group["unresolved"] == 0 for group in counts.values())
""", 'check_counts(tests["counts"][level], group, "summary.tests.counts." + level)', "pass")

review(30, "test_verdicts", "stopped_children", """
def check_stop(row):
    error = row.get("runner_error")
    require(report["status"] in ("FAIL", "INTERRUPTED") and row["child_started"] is True
            and row["completion"] == "unresolved" and isinstance(error, str) and error.strip()
            and re.fullmatch("[a-z][a-z0-9-]*", row["package"]), "unproven runner stop")
primary = run["planned_builds"]
skipped = run["policy_exclusions"]
rows = report["results"]
packages = {row["package"] for row in rows}
require(type(rows) is list and len(rows) == len(primary) + len(skipped)
        and len(packages) == len(rows), "incomplete installation history")
targets = set()
for index, (row, item) in enumerate(zip(rows, [*primary, *skipped], strict=True)):
    require(row["package"] == item["package"] and type(row["child_started"]) is bool
            and (row["status"] == "SKIPPED") == (index >= len(primary))
            and (index >= len(primary) or row["version"] == item["version"]), "wrong installation identity")
    if row["status"] == "RUNNING":
        check_stop(row)
        targets.add(("install", row["package"]))
    else:
        require(observed_row(row, "install"), "invalid installation status")
if "tests" not in run:
    return targets
plan, tests = run["tests"], report["tests"]
auxiliary = tests["auxiliary_installs"]
require(type(auxiliary) is dict and auxiliary.keys() <= set(plan["auxiliary"]) & set(plan["tools"]),
        "unexpected auxiliary history")
for name, row in auxiliary.items():
    require(name not in packages and row["package"] == name and type(row["child_started"]) is bool
            and matches(VERSION, row["version"]), "wrong auxiliary identity")
    if row["status"] == "RUNNING":
        check_stop(row)
        targets.add(("auxiliary", name))
    else:
        require(observed_row(row, "auxiliary"), "invalid auxiliary status")
return targets
""", 'row["child_started"] is True', "True")
review(30, "dev_records", "failures", """
deferred = []
...
for rows, role in ((report.get("results", []), "install"),
                   (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                   (tests.get("cases", []), "test")):
    ...
    for row in usable:
        ...
        if row["status"] == "RUNNING":
            reason = row["runner_error"]
        if role != "test":
            reason = installation_detail(row, reason, live_plan=live_plan)
        label = failure_detail(f"{role} {target}")
        if role == "test" and reason == "missing or changed authorization: case":
            detail = "missing or changed authorization: case"
        else:
            detail = failure_detail(reason)
        finding = (label + " " + detail)[:240], path
        if row["status"] == "NOT_RUN" and not row.get("runner_error"):
            deferred.append(finding)
        else:
            yield finding
yield from deferred
""", "deferred.append(finding)", "yield finding")
review(31, "test_verdicts", "check_legacy_attempts", """
...
if "generation" in run or any("attempted" in row for row in terminal):
    require(all(type(row.get("attempted")) is bool and
                (row["status"] != "PASS" or row["attempted"] is True) and
                (row["status"] != "NOT_RUN" or row["attempted"] is False) for row in terminal),
            "ambiguous historical attempts")
""", 'any("attempted" in row for row in terminal)', 'all("attempted" in row for row in terminal)')
review(32, "test_verdicts", "history_resolved", """
check_install_totals(run, report)
if "tests" not in run:
    return True
plan, tests = run["tests"], report["tests"]
require(type(tests["cases"]) is list and type(plan["cases"]) is list
        and len({tuple(entry[:2]) for entry in plan["cases"]}) == len(plan["cases"]), "invalid case history")
if plan["schema"] == 1:
    check_legacy_attempts(run, tests["cases"])
counts = {}
for row, entry, level in zip(tests["cases"], plan["cases"], plan["levels"], strict=True):
    require(level in ("functional", plan["level"]), "unexpected saved test level")
    status = history_case_status(run, row, entry, level)
    group = counts.setdefault(level, dict.fromkeys((*CASE_STATES, "planned", "unresolved"), 0))
    group["planned"] += 1
    group["unresolved" if status is None else status] += 1
require(integer(tests["planned"], len(plan["cases"]))
        and integer(tests["passed"], sum(group["PASS"] for group in counts.values()))
        and type(tests["counts"]) is dict and tests["counts"].keys() == counts.keys(),
        "inconsistent historical totals")
...
""", 'integer(tests["passed"], sum(group["PASS"] for group in counts.values()))', "True")
review(32, "test_verdicts", "integer", """
return type(value) is int and value == expected
""", "type(value) is int", "True")
check(suite(normalized(function("test_verdicts", "check_counts")), """
require(isinstance(actual, dict) and actual.keys() == expected.keys(), location + ": unexpected fields")
for key, count in expected.items():
    require(integer(actual[key], count), f"{location}.{key}: inconsistent count")
"""), "PR-R32 compare every raw count with strict integer types")
check(len(calls_to(modules["test_verdicts"], "check_legacy_attempts")) == 1,
      "PR-R33 check all legacy attempts only in history_resolved")
# M and N. Keep individually proven v1 denials through a later validation
# error, without extending that trust to an ambiguous attempt.
review(33, "dev_records", "failure_lines", """
...
if report:
    try:
        confirmed, uncertain = saved_exclusions(run, report)
        stopped = stopped_children(run, report)
        if trusted:
            resolved = history_resolved(run, report) and not stopped
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError, OSError):
        resolved = None
findings = list(failures(report, confirmed or set(), uncertain, stopped,
                         include_skips=confirmed is not None and (trusted or bound), live_plan=live_plan)) if report else []
...
""", "resolved = None", "confirmed, resolved = set(), None")
# S must fail on the traversal itself before the candidate checks below.
review(35, "test_verdicts", "legacy_exclusions", """
...
later = False
for label, row in zip(reversed(saved), reversed(rows), strict=True):
    if label not in excluded or "status" not in row or row["status"] != "NOT_RUN":
        if excluded and not later:
            later = legacy_execution(run, row, saved[label], explicit, installs, versions)
        continue
    ...
return confirmed, uncertain
""", "zip(reversed(saved), reversed(rows), strict=True)", "zip(saved, rows, strict=True)")
review(33, "test_verdicts", "legacy_exclusions", """
rows = report["tests"]["cases"]
explicit = any("attempted" in row for row in rows)
versions = {item["package"]: item.get("version") for item in run["planned_builds"]}
confirmed, uncertain = set(), set()
later = False
for label, row in zip(reversed(saved), reversed(rows), strict=True):
    if label not in excluded or "status" not in row or row["status"] != "NOT_RUN":
        if excluded and not later:
            later = legacy_execution(run, row, saved[label], explicit, installs, versions)
        continue
    try:
        require(not explicit or row.get("attempted") is False, "unproven legacy attempt")
        require(history_case_status(run, row, *saved[label]) == "NOT_RUN"
                and row["phase"] == "selection" and row["post_audit"] == "NOT_RUN"
                and row["cleanup"] is True and not row.get("runner_error"), "invalid legacy selection")
        item = installs[row["package"]]
        require(matches(VERSION, item["version"]) and item["version"] == versions[row["package"]],
                "invalid legacy installation version")
        if legacy_selection_stop(report, row, item):
            check_legacy_stop_timing(report, row, later)
            continue
        check_exclusion(run, label, row, {label: saved_contract(*saved[label])})
        require(matches(ID, item["build"][2]) and isinstance(item["prefix"], str) and item["prefix"],
                "invalid legacy installation")
        check_saved_installation(row, item)
    except (KeyError, IndexError, TypeError, ValueError):
        uncertain.add(label)
    else:
        confirmed.add(label)
return confirmed, uncertain
""", 'row.get("attempted") is False', "True")
# Check the supported branches before mutating the unique fallback. Probe P
# replaces the interruption return with a second False, which must fail here.
review(34, "test_verdicts", "legacy_selection_stop", """
reason = row["reason"]
if reason == "interrupted before case":
    return report["status"] == "INTERRUPTED" and report["interruption"] in ("SIGINT", "SIGTERM")
if reason == "runner stopped":
    tests = report["tests"]
    error, errors = tests["runner_error"], tests["runner_errors"]
    command_error = report["runner_error"]
    return (report["status"] in ("FAIL", "INTERRUPTED") and tests["success"] is False
            and isinstance(error, str) and bool(error) and not error.isspace()
            and isinstance(errors, list) and errors[:1] == [error]
            and isinstance(command_error, str) and bool(command_error) and not command_error.isspace()
            and report["reason"] == command_error
            and (command_error == error or "stopped during installation" in errors))
if reason == "target installation failed":
    return (report["status"] in ("FAIL", "INTERRUPTED")
            and item["package"] == row["package"] and item["status"] == "FAIL"
            and item["child_started"] is True and item["completion"] == "normal_exit"
            and type(item["exit_code"]) is int and child_code_in_range(item["exit_code"]) and item["exit_code"] != 0
            and row["installation"] == {"build_id": None, "missing": "no verified successful installation"})
...
""", 'return report["status"] == "INTERRUPTED" and report["interruption"] in ("SIGINT", "SIGTERM")', "return False")
# O restores the arbitrary-reason bypass.
review(34, "test_verdicts", "legacy_selection_stop", """
reason = row["reason"]
...
return False
""", "return False", 'return isinstance(reason, str) and bool(reason) and reason != "missing or changed authorization: case"')
# Execution requires a validated terminal at the saved position. Malformed
# rows cannot cancel a later observation or invalidate another candidate.
check(suite(normalized(function("test_verdicts", "legacy_execution")), """
try:
    status = history_case_status(run, row, *planned)
    if status in (None, "NOT_RUN") or (explicit and row.get("attempted") is not True):
        return False
    item = installs[row["package"]]
    check_saved_installation(row, item)
    require(matches(VERSION, item["version"]) and item["version"] == versions[row["package"]]
            and matches(ID, item["build"][2]) and isinstance(item["prefix"], str) and item["prefix"],
            "invalid legacy execution receipt")
    if status == "PASS":
        return (row["phase"] == "execution" and row["reason"] is None
                and row["post_audit"] == "PASS" and row["cleanup"] is True
                and row["first_denial"] is None)
    return (explicit and row["phase"] in ("prerequisites", "execution")
            and row["post_audit"] in ("PASS", "FAIL", "INTERRUPTED")
            and isinstance(row["reason"], str) and bool(row["reason"]))
except (KeyError, IndexError, TypeError, ValueError):
    return False
"""), "PR-R35 test_verdicts.legacy_execution")
# Q ignores later execution, R accepts a post-dispatch error, and T
# incorrectly treats a package failure as a global stop.
review(35, "test_verdicts", "check_legacy_stop_timing", """
reason = row["reason"]
if reason in ("interrupted before case", "runner stopped"):
    require(not later, "execution after global stop")
...
""", "not later", "True")
review(35, "test_verdicts", "check_legacy_stop_timing", """
...
if reason == "runner stopped":
    first = report["tests"]["runner_errors"][0]
    require(first not in ("test event stream changed", "unconfirmed cleanup", "invalid test evidence",
                          "incomplete event stream", "tool evidence mismatch", "cannot reconcile test evidence",
                          "missing or unverified terminal record", "test event publication failed")
            and not re.fullmatch("final (?:run evidence|installation store|source inputs|auxiliary store)"
                                 " validation failed: [a-zA-Z_][a-zA-Z0-9_]*", first),
            "journal error after dispatch")
""", 'not re.fullmatch("final (?:run evidence|installation store|source inputs|auxiliary store) validation failed: [a-zA-Z_][a-zA-Z0-9_]*", first)', "True")
review(35, "test_verdicts", "check_legacy_stop_timing", """
reason = row["reason"]
if reason in ("interrupted before case", "runner stopped"):
    require(not later, "execution after global stop")
...
""", 'reason in ("interrupted before case", "runner stopped")', "True")
check(suite(normalized(function("test_verdicts", "saved_exclusions")), """
level = history_level(run, report)
builds = [*run["planned_builds"], *run["policy_exclusions"]]
installs = {row["package"]: row for row in report["results"]}
require(len(installs) == len(report["results"]) and list(installs) == [item["package"] for item in builds],
        "inconsistent installation history")
if level != "acceptance":
    return set(), set()
verify_identity(run, report)
...
saved = {}
for entry, level in zip(plan["cases"], plan["levels"], strict=True):
    package, key, _, _, _ = entry
    label = package + "/" + key
    require(package in targets and label not in saved, "duplicate or unexpected selection")
    saved[label] = entry, level
rows = tests["cases"]
require(excluded <= saved.keys() and {label.split("/")[0] for label in saved} == set(targets)
        and [(row["package"], row["id"]) for row in rows] ==
        [tuple(entry[:2]) for entry, level in saved.values()], "ambiguous case history")
if plan["schema"] == 1:
    return legacy_exclusions(run, report, excluded, saved, installs)
...
"""), "PR-R33 bind the original plan and ordered cases before candidate checks")
check(suite(normalized(function("test_verdicts", "saved_contract")), """
_, _, probe, fixture, grants = entry
scopes = [grant[0] for grant in grants]
require(isinstance(fixture, str) and fixture and isinstance(probe, str) and probe
        and level == "acceptance" and "case" in scopes and len(set(scopes)) == len(scopes)
        and identity_hash(grants) == identity_hash([[scope, "", False, 0] for scope in scopes]),
        "unproven initial exclusion")
return fixture, level, scopes
"""), "PR-R33 bind denial scopes to saved grants")
check(suite(normalized(function("test_verdicts", "check_saved_installation")), """
name, version, build_id = item["build"]
require(item["status"] == "PASS" and name == row["package"] and version == item["version"]
        and row["installation"] == dict(build_id=build_id, version=version, prefix=item["prefix"]),
        "wrong exclusion installation")
"""), "PR-R33 require the matching installation for each candidate")

check(suite(normalized(function("dev_records", "finish")), """
...
try:
    self.commit(code)
except (Exception, KeyboardInterrupt) as failure:
    if (not self.integrated or code or self.stop.published or self.phase != "completion"
            or "verify.json" in os.listdir(self.fd)):
        raise
    ...
    self.commit(code)
if code == 0 and self.verify and not self.integrated and self.args.clean_on_success:
    self.cleanup()
""") and suite(normalized(function("dev_records", "__exit__")), """
try:
    self.finish(error)
except (Exception, KeyboardInterrupt) as failure:
    if not self.stop.published:
        self.code = 130 if self.stop.signal or isinstance(failure, KeyboardInterrupt) else 1
        ...
    ...
self.display()
return True
"""), "PR-R27 reject incomplete publication before cleanup and retain interrupt priority")
check(suite(normalized(function("dev_runs", "check_scope")), """
...
require(pair.legacy or complete is not None or deleting_logs, "missing completion proof")
run = record(evidence, "run.json")
...
"""), "PR-R27 require completion outside an authorized removal tail")
print("PR #30: PR-R27 through PR-R29, including probes G through I")


review(30, "dev_engine", "install_child", """
with selectors.DefaultSelector() as selector:
    ...
    result.update(status="RUNNING", child_started=True, started_at=timestamp())
    normal_exit = None
    interrupted = False
    with child.stdout as output:
        ...
        try:
            ...
            while True:
                normal_exit = child.poll()
                ...
                if selector.get_map():
                    pump(selector, mirror, 0.2)
                else:
                    time.sleep(0.2)
                stop.console(progress, None)
            ...
        except ATTEMPT_ERRORS as failure:
            normal_exit = child.poll()
            interrupted = normal_exit is None and isinstance(failure, KeyboardInterrupt)
            add_runner_error(result, failure)
            try:
                cleanup = stop_child(child, selector, log, stop, progress)
                ...
            except RUN_ERRORS as error:
                ...
        finally:
            result.update(exit_code=child.returncode, finished_at=timestamp(), duration_seconds=elapsed(start))
            if normal_exit is not None:
                result.update(status="PASS" if normal_exit == 0 else "FAIL", completion="normal_exit")
            elif interrupted:
                result.update(status="INTERRUPTED", completion="user_interruption")
            else:
                result["completion"] = "unresolved"
            stop.command.display_progress.end_child()
""", 'result["completion"] = "unresolved"', 'result["completion"] = "normal_exit"')
review(30, "dev_runs", "show", """
...
try:
    lock(fd, False)
except BlockingIOError:
    state = "RUNNING or removal in progress"
...
bound = {}
...
try:
    if not pair.legacy and state == "INDETERMINATE":
        complete = record(fd, "complete.json")
        originals = validate_result(fd, pair.marker, complete, guide=guide, bound=bound)
        ...
    else:
        ...
except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
    ...
    for value, name in ((run, "run.json"), (summary, "summary.json")):
        if name in bound:
            value.update(bound[name])
        else:
            ...
...
if operation != "list":
    ...
    try:
        if state != "RUNNING or removal in progress" and (
                (summary and summary.get("status") != "PASS") or complete.get("code") or detail):
            for line in failure_lines(fd, run, summary, complete.get("failed_phase"), complete.get("reason"),
                                      trusted=state in ("PASS", "FAIL", "INTERRUPTED"), guide=guide,
                                      bound=bool(bound), reader_hint=reader_hint):
                print(line)
        ...
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        ...
    ...
""", 'state != "RUNNING or removal in progress"', 'True')
check(suite(normalized(function("dev_records", "validate_result")), """
...
validate_stages(kind, completion, raw)
...
if "summary.json" in raw:
    summary = raw["summary.json"]
    ...
    if bound is not None:
        bound.update(raw)
created = completion["created"]
...
"""), "PR-R30 retain only command-bound inputs for diagnostics after log damage")
check(suite(normalized(function("dev_engine", "add_runner_error")), """
if not isinstance(error, KeyboardInterrupt):
    previous = result.get("runner_error")
    result["runner_error"] = f"{previous}; {error}" if previous else str(error)
""") and suite(normalized(function("dev_engine", "describe_report")), """
...
for result in report["results"]:
    ...
    code = result.get("exit_code") if result.get("completion") == "normal_exit" else None
    ...
    if result["status"] not in ("PASS", "SKIPPED") or receipt_problem(result):
        rows.append("  " + safe(redact(installation_detail(result, result["status"]))))
    ...
...
"""), "PR-R30 report runner errors separately from actual child exits")
check(suite(normalized(function("test_runner", "summary")), """
cases, counts = [], {}
for case in plan.cases:
    package, key, declaration = case[:3]
    level = declaration["level"]
    total = counts.setdefault(level, {**dict.fromkeys(STATES, 0), "unresolved": 0, "planned": 0})
    total["planned"] += 1
    item = rows.get((package, key))
    if item is None:
        ...
        item = {"package": package, "id": key, "level": level, "run_id": self.run.name,
                "status": None, "reason": "unresolved test result", "installation": self.refs[package]}
    cases.append(item)
    total[item["status"] or "unresolved"] += 1
passed = sum(group["PASS"] for group in counts.values())
return {"schema": 2 if plan.level == "acceptance" else 1, "level": plan.level, "cases": cases, "counts": counts,
        "tools": self.tools, "runner_error": self.error, "runner_errors": list(self.errors),
        "passed": passed, "planned": len(cases), "success": not self.error and passed == len(cases) > 0}
"""), "PR-R31/R32 journal placeholder and per-level raw totals")
print("PR #30: PR-R30 through PR-R35, including probes J through T")


# Issue #29 v1.4. Bind controls to the real branch and statement owner.
review(36, "dev_candidate", "check_idle", """
try:
    idle()
except (Exception, KeyboardInterrupt):
    self.recovered = False
    raise
""", "self.recovered = False", "pass")
review(36, "dev_records", "commit", """
...
if self.integrated:
    ...
    if code == 0:
        self.boundary()
    candidate = self.args.candidate
    with contextlib.suppress(Exception, KeyboardInterrupt):
        candidate.check_idle()
    value["workers_recovered"] = candidate.recovered
    require(code or candidate.recovered, "worker recovery unconfirmed")
...
""", 'value["workers_recovered"] = candidate.recovered', 'value["workers_recovered"] = True')
review(36, "dev_runs", "recheck", """
...
if not pair.legacy and pair.marker["schema"] == 2:
    ...
    if lookup(pair.logs / "complete.json"):
        complete = record(pair.fd, "complete.json")
        require(complete["workers_recovered"] is True and identity_hash(complete) in proofs,
                "unrecovered workers")
    else:
        ...
...
""", 'complete["workers_recovered"] is True', "True")
review(37, "dev_runs", "legacy_pair", """
for item in (run, summary):
    legacy_identity(item, identifier)
...
""", "for item in (run, summary): legacy_identity(item, identifier)", "legacy_identity(run, identifier)")
review(42, "kervlo", "arguments", """
...
args = parser.parse_args()
if args.command == "dev":
    ...
    if args.action == "verify" and args.with_smoke and len(supplied) != len(set(supplied)):
        verify.error("specify each execution option only once")
    ...
...
""", "len(supplied) != len(set(supplied))", "False")
review(43, "kervlo", "cli", """
...
try:
    if sys.argv[1:3] in (["dev", "smoke"], ["dev", "verify"]):
        signal.signal(signal.SIGINT, stop.receive)
        signal.signal(signal.SIGTERM, stop.receive)
    with interpreter_warnings():
        try:
            result = main(stop)
            if result == 0 and stop.published is False and sys.stdout is not None:
                sys.stdout.flush()
        finally:
            if stop.published is False:
                stop.check()
        ...
    ...
except (OSError, ValueError, KeyboardInterrupt):
    ...
...
""", '["dev", "verify"]', '["dev", "build"]')

review(38, "dev_smoke", "matches", r"""
...
if index == 1:
    ...
    expected = f"Python {version} tomllib PASS (26 roots, 4 targets)\n".encode()
    require(facts["catalog"] is exact(proc["stdout"], expected), "catalog stream mismatch")
    return facts["catalog"]
...
if index == 3:
    require(facts["diagnostic"] is exact(proc["stderr"], expected), "missing-recipe stream mismatch")
elif facts["diagnostic"]:
    minimum = len(BUILD_USAGE) if index >= 7 else len(ROOT_USAGE)
    require(proc["stderr"]["length"] >= len(expected) + minimum + 1,
            "missing usage or diagnostic")
...
""", 'exact(proc["stdout"], expected)', "True")
review(38, "dev_smoke", "exact", """
return stream["length"] == len(data) and stream["sha256"] == sha(data)
""", 'stream["sha256"] == sha(data)', "True")
review(39, "dev_records", "smoke_segment", """
validate_smoke(smoke)
...
for group, passed in enumerate(smoke["groups"], 1):
    ...
    for item in smoke["calls"]:
        if item["group"] == group:
            lines.append(wire(dict(event="N06_CALL", launcher="bin/kervlo", call=item,
                                   criteria=expectation(item["index"], arch, version, extra), reason=rejection(item))))
...
check_segment(data, smoke, stamp)
return data
""", "check_segment(data, smoke, stamp)", "pass")
review(40, "dev_smoke", "inspect_copy", """
...
try:
    ...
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
        if process_valid(proc.result()) and proc.returncode == code and not proc.out.data and not proc.err.data:
            smoke["frame_verified"] = True
            smoke["failure"] = "PROBES" if code else None
    ...
""", "proc.returncode == code", "True")
review(41, "dev_smoke", "matches", """
...
if index == 2:
    if "error" in facts:
        require(set(facts) == {"error"} and facts["error"] in PLAN_ERRORS, "unknown plan failure")
        return False
    ...
...
""", 'facts["error"] in PLAN_ERRORS', "True")

review(44, "dev_records", "failure_lines", """
...
if guide and guide.get("summary.txt") == "not created" and guide.get("verify.log") == "verified":
    first = "verify.log"
...
""", 'guide.get("verify.log") == "verified"', "True")
review(45, "dev_records", "history_logs", """
...
for row in rows(tests.get("cases")):
    if isinstance(row.get("id"), str) and re.fullmatch("[a-z0-9-]{1,48}", row["id"]):
        yield f"tests/{row['package']}/{row['id']}.log"
...
""", 'rows(tests.get("cases"))', 'tests["cases"]')
review(46, "test_verdicts", "check_legacy_attempts", """
...
if "generation" in run or any("attempted" in row for row in terminal):
    require(all(type(row.get("attempted")) is bool and
                (row["status"] != "PASS" or row["attempted"] is True) and
                (row["status"] != "NOT_RUN" or row["attempted"] is False) for row in terminal),
            "ambiguous historical attempts")
""", 'row["attempted"] is True', "True")
review(47, "dev_records", "failures", """
...
for rows, role in ((report.get("results", []), "install"),
                   (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                   (tests.get("cases", []), "test")):
    ...
    for row in usable:
        ...
        if row["status"] == "NOT_RUN" and not include_skips and not row.get("runner_error"):
            continue
        ...
...
""", "not include_skips", "False")

review(48, "test_verdicts", "saved_digest", """
version = 1
if "execution_version" in run or "execution_version" in report:
    require(all(integer(item["execution_version"], 2) and item["kind"] in ("build", "verify")
                for item in (run, report)), "mixed execution fingerprint versions")
    version = 2
return execution_digest(run["source_fingerprint"], run["requested_names"], run["planned_builds"],
                        run["policy_exclusions"], run["options"], run.get("tests"), version=version)
""", "version = 1", "version = 2")
review(49, "test_runner", "renew", """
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
""", "now < self.grant_expiry[key]", "True")
review(50, "dev_candidate", "recheck", """
...
if compare is None:
    self.check_engine()
else:
    compare()
    require(os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "") == self.request, "LLVM request changed")
...
""", "compare()", "self.check_engine()")

review(51, "dev_smoke", "validate_smoke", """
...
require(type(smoke["version"]) is int and smoke["version"] == 1, "unsupported smoke format")
...
""", 'smoke["version"] == 1', 'smoke["version"] == 2')
review(52, "dev_records", "display", """
...
try:
    ...
    if self.integrated and self.smoke:
        if self.code:
            lines.append(f"Mode with_smoke  Phase {self.phase}  Install entered {self.install_entered}  "
                         f"Children {len(self.children)}")
        ...
    ...
except (Exception, KeyboardInterrupt):
    ...
finally:
    self.display_progress.sink.close()
""", 'self.integrated and self.smoke', 'self.integrated')
review(53, "dev_process", "run", """
...
try:
    ...
except (Exception, KeyboardInterrupt):
    self.reason = self.reason or "IO"
    raise
finally:
    try:
        ...
    except (Exception, KeyboardInterrupt):
        self.reason = self.reason or "IO"
        raise
    finally:
        ...
        recovered = self.recovered
        self.recovered = False
        try:
            require(supervise(previous) == previous, "cannot restore supervision")
        except (Exception, KeyboardInterrupt):
            self.reason = self.reason or "IO"
            raise
        self.recovered = recovered
""", 'supervise(previous) == previous', "True")
review(54, "dev_records", "validate_result", """
...
if "run.json" in raw:
    run = raw["run.json"]
    check_registry(run, raw.get("summary.json", run))
    require(run["execution_fingerprint"] == saved_digest(run, raw.get("summary.json", run)),
            "wrong execution identity")
    ...
...
""", 'run["execution_fingerprint"] == saved_digest(run, raw.get("summary.json", run))', "True")

# Independent field inventories catch omissions even if writer and reader change together.
def segment_fields(tree):
    expected = {
        "N06_START": "event started_ns candidate host python_version request effective zip_sha256 zip_verified limits",
        "N06_GROUP": "event group passed",
        "N06_CALL": "event launcher call criteria reason",
        "N06_END": "event finished_ns elapsed_ms checker frame_received frame_verified copy_verified recovered "
                   "cleaned rechecked status failure checks_passed smoke_sha256",
    }
    seen = {}
    for call in calls_to(tree, "wire"):
        record, = call.args
        if not isinstance(record, ast.Call) or ast.unparse(record.func) != "dict" or record.args:
            return False
        fields = {arg.arg: arg.value for arg in record.keywords}
        event = fields.get("event")
        if not isinstance(event, ast.Constant) or event.value in seen:
            return False
        seen[event.value] = set(fields)
    return seen == {event: set(keys.split()) for event, keys in expected.items()}


segment = function("dev_records", "smoke_segment")
check(segment_fields(segment), "PR-R39 incomplete N06 log sections")
for position, record in enumerate(calls_to(segment, "wire")):
    for index, field in enumerate(record.args[0].keywords):
        altered = deepcopy(segment)
        calls_to(altered, "wire")[position].args[0].keywords.pop(index)
        check(not segment_fields(altered), f"PR-R39 missed omission of {field.arg}")
review(38, "dev_smoke", "validate_smoke", """
...
require(recovered or not smoke["cleaned"] and not smoke["recovered"], "unverified cleanup")
...
""", 'not smoke["cleaned"] and not smoke["recovered"]', "True")
review(36, "dev_candidate", "git", """
...
try:
    proc.run(["git", "--no-replace-objects", *args], self.root, env,
             min(end, self.deadline or end), self.checkpoint)
finally:
    self.recovered &= proc.recovered
...
""", "self.recovered &= proc.recovered", "self.recovered = proc.recovered")
review(37, "dev_runs", "legacy_identity", """
require(type(item["schema"]) is int and item["schema"] == 1 and item["run_id"] == identifier
        and {"generation", "kind", "verification_mode", "smoke_sha256", "candidate", "smoke",
             "first_log", "handoff", "workers_recovered", "installs", "summary_attempted",
             "execution_version", "registry"}.isdisjoint(item)
        and type(item["planned_builds"]) is list and item["planned_builds"]
        and all(re.fullmatch("[a-f0-9]{64}", item[key]) for key in
                ("execution_fingerprint", "source_fingerprint")), "ambiguous legacy original")
""", '"verification_mode"', '"mode"')
review(55, "dev_smoke", "validate_calls", """
...
stopped = False
for index, item in enumerate(calls, 1):
    ...
    require((expected["result"] == "NOT_RUN") is stopped, "unexplained probe sequence")
    if proc["reason"] or not proc["recovered"] or proc["status"] == "NOT_RUN":
        stopped = True
    ...
...
""", '(expected["result"] == "NOT_RUN") is stopped', "True")
review(56, "dev_records", "diagnostic_guide", """
if self.stop.published:
    return self.guide
guide = {}
if self.verify and (self.prefix or self.first):
    with contextlib.suppress(OSError, ValueError):
        self.pair.validate(logs_only=True)
        check_log(self.fd, self.prefix or self.first, exact=True)
        guide["verify.log"] = "verified"
        if "summary.txt" not in os.listdir(self.fd):
            guide["summary.txt"] = "not created"
return guide
""", "check_log(self.fd, self.prefix or self.first, exact=True)", "pass")
review(57, "dev_smoke", "usage_matches", r"""
text = b" ".join(line.strip() for line in lines)
if index >= 7:
    return text == BUILD_USAGE
return text == ROOT_USAGE
""", "text == BUILD_USAGE", "True")
review(58, "dev_engine", "run_engine", """
...
with contextlib.ExitStack() as stack:
    ...
    if candidate:
        candidate.deadline = time.monotonic() + candidate.remaining
        candidate.recheck(compare)
        candidate.remaining = candidate.deadline - time.monotonic()
        candidate.deadline = None
    else:
        compare()
    stop.check()
    with new_run(home, args.action, candidate) as pair, contextlib.ExitStack() as diagnostic_dirs:
        ...
""", "new_run(home, args.action, candidate)", "None")
review(59, "dev_process", "idle", """
require(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL, "unexpected child reaper")
require(len(os.listdir("/proc/self/task")) == 1 and not has_children() and not child_ids(),
        "verification requires a single thread and no existing children")
""", "signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL", "True")
review(59, "dev_process", "run", """
...
self.recovered = False
idle()
previous = supervise()
...
""", "previous = supervise()", "previous = 0")
review(60, "dev_smoke", "usage_matches", """
text = b" ".join(line.strip() for line in lines)
if index >= 7:
    return text == BUILD_USAGE
return text == ROOT_USAGE
""", "text == ROOT_USAGE", "True")
review(60, "dev_smoke", "matches", """
...
if index == 3:
    ...
elif facts["diagnostic"]:
    minimum = len(BUILD_USAGE) if index >= 7 else len(ROOT_USAGE)
    require(proc["stderr"]["length"] >= len(expected) + minimum + 1,
            "missing usage or diagnostic")
...
""", "len(ROOT_USAGE)", "1")
command_groups = [node.iter.func.value for node in function("kervlo", "arguments").body
                  if isinstance(node, ast.For) and ast.unparse(node.target) == "(command, help_text)"]
public_commands, = command_groups
usage_names = ["recipe", "plan", *ast.literal_eval(public_commands), "dev"]
check(ast.literal_eval(assignment("dev_smoke", "ROOT_USAGE")) ==
      ("usage: kervlo [-h] {" + ",".join(usage_names) + "} ...").encode(),
      "PR-R60 usage must name the actual root commands in order")
review(61, "dev_runs", "read_plan", """
...
with regular_file(parent, pair.recovery.name, expected) as stream:
    stamp = signature(os.fstat(stream.fileno()))
    require(pair.seals.setdefault(pair.recovery, stamp) == stamp, "removal record replaced")
    plan = read_json(pair.recovery.name, 512 << 20, "removal plan", fd=parent)
    require(signature(os.fstat(stream.fileno())) == stamp, "removal record changed")
return plan
""", "pair.seals.setdefault(pair.recovery, stamp) == stamp", "True")
review(61, "dev_runs", "persist", """
...
if plan["phase"] == "environment":
    publish_once(parent, temp, pair.recovery.name)
else:
    require(signature(os.stat(pair.recovery.name, dir_fd=parent, follow_symlinks=False))
            == pair.seals[pair.recovery], "removal record changed before transition")
    os.replace(temp, pair.recovery.name, src_dir_fd=parent, dst_dir_fd=parent)
    del pair.seals[pair.recovery]
require(read_plan(pair, written) == plan, "recovery record changed")
""", "pair.seals[pair.recovery]", "None")
review(61, "dev_runs", "apply", """
def after_homes():
    require(read_plan(pair) == plan, "removal plan changed before log deletion")
    if plan["phase"] == "environment":
        plan["phase"] = "logs"
        plan["binding"] = plan_binding(plan)
        persist(pair, plan)
...
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    if path == pair.logs:
        ...
        recheck(pair, plan, partial=resume)
        after_homes()
    ...
...
""", "after_homes()", "pass")
review(62, "dev_records", "diagnostic_guide", """
if self.stop.published:
    return self.guide
guide = {}
if self.verify and (self.prefix or self.first):
    with contextlib.suppress(OSError, ValueError):
        self.pair.validate(logs_only=True)
        check_log(self.fd, self.prefix or self.first, exact=True)
        guide["verify.log"] = "verified"
        ...
return guide
""", "self.verify", "self.integrated")
review(63, "dev_runs", "retain_home", """
require(all(not managed_id(root, LOGS) for root in (home, *home.parents)),
        "evidence cannot serve as an install home")
require(not managed_id(home, RUNS), "run root cannot serve as an install home")
for root in reversed(home.parents):
    if managed_id(root, RUNS):
        ...
        lock(fd, False)
        ...
""", "(home, *home.parents)", "home.parents")
review(64, "dev_runs", "managed_name", """
if path.name == name:
    return True
if path.name.casefold() != name.casefold():
    return False
canonical = lookup(path.with_name(name))
return canonical is not None and os.path.samestat(canonical, path.lstat())
""", "os.path.samestat(canonical, path.lstat())", "True")
review(64, "dev_runs", "managed_id", """
if not managed_name(root.parent, role):
    return False
name = root.name[:16].upper() + root.name[16:].lower()
return ID.fullmatch(name) is not None and managed_name(root, name)
""", "managed_name(root.parent, role)", "root.parent.name == role")
review(64, "dev_runs", "outside", """
require(not any(managed_name(path, name) for path in (home, *home.parents) for name in (LOGS, RUNS)),
        "HOME inside managed test data")
""", "managed_name(path, name)", "path.name == name")
review(65, "dev_runs", "retain_home", """
...
for root in reversed(home.parents):
    if managed_id(root, RUNS):
        relative = home.relative_to(root).as_posix()
        require(re.fullmatch(r"(?:auxiliary-[a-z][a-z0-9-]{0,47}/)?home", relative),
                "expected a primary or auxiliary install home")
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        lock(fd, False)
        ...
""", 're.fullmatch(r"(?:auxiliary-[a-z][a-z0-9-]{0,47}/)?home", relative)', "True")
print("PR #30: PR-R36 through PR-R65 and independent smoke segment field controls")

review(66, "dev_runs", "legacy_pair", """
...
if "tests" in run:
    ...
    if run["tests"]["schema"] == 2:
        check_run_binding(run, summary["tests"])
""", 'check_run_binding(run, summary["tests"])', "pass")
review(66, "dev_records", "validate_result", """
...
if "summary.json" in raw:
    summary = raw["summary.json"]
    ...
    if "tests" in run:
        ...
        if selected["test_schema"] == 2:
            check_run_binding(run, summary["tests"])
    ...
...
""", 'check_run_binding(run, summary["tests"])', "pass")
review(69, "dev_runs", "history", """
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
        ...
        code = 1
for identifier in sorted(ids, reverse=True):
    try:
        inspect_history(home, run_id(identifier), args)
    except (ValueError, OSError, OverflowError) as error:
        print(identifier, "unavailable", damage(error))
        code = 1
return code
""", "run_id(identifier)", "identifier")
review(70, "dev_runs", "manual", """
...
if not resume and cleaned and args.operation == "clean":
    lock(pair.fd, True)
    pair.validate()
    require(pair.cleaned() and not lookup(pair.recovery), "clean proof changed")
    check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True)
    pair.validate()
    require(pair.cleaned() and not lookup(pair.recovery), "clean proof changed during inspection")
    return 0
...
""", "check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True)", "pass")
review(74, "dev_records", "check_text", """
...
with regular_file(fd, "summary.txt") as text:
    ...
    require(before.st_size == left <= 16 << 20, "summary.txt size mismatch")
    digest = hashlib.sha256()
    while left:
        block = text.read(min(left, 65536))
        require(block, "short summary.txt")
        digest.update(block)
        left -= len(block)
    ...
""", "min(left, 65536)", "-1")
review(29, "dev_records", "log_status", """
...
if guide.get("complete.json") != "verified" and guide.get(name, "identity unverified") == "identity unverified":
    try:
        present(fd, name, UNBOUND)
        return "present (identity unverified)"
    except (ValueError, OSError) as error:
        return damage_status(error) + " (identity unverified)"
return guide.get(name, "not created")
""", 'guide.get("complete.json") != "verified"', "False")
review(44, "dev_records", "failure_lines", """
...
for name in dict.fromkeys((first, "summary.txt")):
    status = log_status(fd, name, guide)
    if status == "not created":
        continue
    ...
""", 'status == "not created"', "False")

review(67, "dev_records", "before_completion", """
if self.integrated and code == 0:
    self.publication_authority()
if {signal.SIGINT, signal.SIGTERM} & signal.sigpending():
    raise KeyboardInterrupt
self.stop.check()
""", "self.publication_authority()", "pass")
review(67, "dev_engine", "run_engine", """
...
def publication_authority():
    authorize()
    policy = request.policy
    history = policy.permissions
    limit = min((history.grant_expiry[key] for key, grant in policy.grants.items() if grant.granted),
                default=history.host_expires)
    require(not history.lost and policy.now() < min(history.host_expires, limit, selection["expires"]),
            "authorization expired before publication")
...
""", 'min(history.host_expires, limit, selection["expires"])', 'selection["expires"]')
review(50, "dev_records", "review", """
...
if not self.integrated:
    self.compare()
self.validate()
if self.integrated:
    self.confirm_first()
    self.boundary()
self.reading = True
...
""", "not self.integrated", "True")

review(68, "kervlo", "flush_outputs", """
for stream in (sys.stderr, sys.stdout):
    if stream is not None:
        try:
            stream.flush()
        except (OSError, ValueError, KeyboardInterrupt):
            discard_failed_output(stream)
""", "discard_failed_output(stream)", "pass")
review(71, "dev_engine", "console", r"""
if not draining and not data:
    self.check()
try:
    if data is None:
        mirror.tick()
    else:
        mirror.feed(data, final=final)
except (OSError, OverflowError, TypeError, ValueError, KeyError):
    self.command.display_progress.sink.disable()
if not draining:
    self.check()
""", "mirror.feed(data, final=final)", "report_warning(data.decode())",
       ("not draining and not data", "not draining"), ("if not draining: self.check()", "pass"),
       ("self.command.display_progress.sink.disable()", "report_warning(data.decode())"))
# PR-R132. Batch the entire read, including warning and reset records.
review(71, "dev_progress", "ProgressMirror.feed", r"""
with self.display.sink.batch():
    parts = data.split(b"\n")
    for index, part in enumerate(parts):
        if self.partial is not None:
            self.partial = self.partial + part if len(self.partial) + len(part) <= 4096 else None
        if index == len(parts) - 1:
            break
        if self.partial and self.partial.isascii():
            self.describe_line(self.partial.decode("ascii"))
        elif self.partial != b"":
            self.end_invocation()
        self.partial = b""
    if final:
        self.partial = b""
""", 'self.describe_line(self.partial.decode("ascii"))', 'self.display.line(self.partial.decode("ascii"))',
       ("self.display.sink.batch()", "contextlib.nullcontext()"),
       ("self.partial.isascii()", "True"), ("4096", "65536"),
       ("index == len(parts) - 1", "index == len(parts) - 1 and not final"))
review(71, "dev_engine", "install_child", """
with selectors.DefaultSelector() as selector:
    ...
    progress = stop.command.display_progress.child(result["package"], stop.ordinal, env["HOME"])
    stop.command.install_entered = True
    validate()
    stop.check()
    child = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, pass_fds=pass_fds,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    ...
    with child.stdout as output:
        def mirror(data):
            log.write(data)
            log.flush()
            stop.console(progress, data)
        try:
            channel.close()
            os.set_blocking(output.fileno(), False)
            selector.register(output, selectors.EVENT_READ)
            selector.register(reply.channel, selectors.EVENT_READ, lambda data: reply.feed(data, log))
            started()
            ...
            stop.console(progress, b"", final=True)
        except ATTEMPT_ERRORS as failure:
            ...
        finally:
            ...
            stop.command.display_progress.end_child()
""", "log.write(data)", "pass",
       ('env["HOME"]', 'os.environ["HOME"]'),
       ("log.flush()", "pass"),
       ("def mirror(data):\n    log.write(data)\n    log.flush()\n    stop.console(progress, data)",
        "def mirror(data):\n    stop.console(progress, data)\n    log.write(data)\n    log.flush()"),
       ("reply.feed(data, log)", "mirror(data)"), ("subprocess.STDOUT", "subprocess.PIPE"),
       ('stop.console(progress, b"", final=True)', "pass"))
review(72, "kervlo", "error", r"""
options = [arg for arg in sys.argv[1:] if arg.startswith("-") and arg != "--"]
sensitive = any(len(arg) > 1024 or not arg.isprintable() or re.search(CREDENTIAL_DETAIL, arg)
                for arg in options)
unknown = any(arg.partition("=")[0] not in self._option_string_actions for arg in options)
fixed = count_diagnostic(self, message)
if fixed is not None:
    message = fixed
elif (sensitive or (unknown and not message.startswith("unrecognized arguments: "))
        or len(message) > 1024 or not message.isprintable() or "RUN_ID=" in message
        or re.search(CREDENTIAL_DETAIL, message)
        or (message.startswith("unrecognized arguments: ") and not re.fullmatch(
            r"unrecognized arguments: --(?:al|fun|ac)", message))):
    message = "invalid arguments (unsafe or oversized detail omitted)"
report_warning(self.format_usage() + f"{self.prog}: error: {safe(redact(message))}\n")
self.exit(2)
""", "not message.isprintable()", "False")
review(76, "dev_records", "policy_expiry", """
try:
    expiry = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)
    return expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
except (OverflowError, OSError, ValueError):
    return f"{epoch} UTC epoch"
""", "OverflowError", "TypeError")

# The install ordinal must bind an in-plan dependency before its stage
# marker can open an invocation. PR-R127: check warnings before parsing
# installer prefixes. Prose cannot reset the target or LLVM stage sequence.
review(71, "dev_progress", "ProgressMirror.describe_line", r"""
if not line.isprintable():
    self.end_invocation()
    return
if re.search(r"(?i)\bwarning(?:\s|:|$)", line):
    message = "Warning: build diagnostic for " + (self.target or self.package)
    if self.full:
        self.display.line(message, self.ordinal)
    else:
        self.display.warning(message + "\n")
if line.startswith("reuse "):
    match = re.fullmatch(r"reuse ([a-z][a-z0-9-]*) ([^ ]+) [a-f0-9]{64}", line)
    if match:
        self.end_invocation()
        if self.total is None and match[1] in self.targets and match[2] == self.targets[match[1]]["version"]:
            self.display.line("Reuse " + match[1], self.ordinal)
    return
if line.startswith("Plan:"):
    plan = re.fullmatch(r"Plan: ([0-9]{1,4}) identities \| ([0-9]{1,4}) required \| "
                        r"([0-9]{1,4}) reusable \| ([0-9]{1,4}) new", line)
    if plan:
        self.end_invocation()
        identities, required, reused, new = map(int, plan.groups())
        if self.total is None and identities == len(self.targets) and 0 < required == reused + new <= identities:
            self.total = new
            if self.full:
                self.display.line(f"Plan: {identities} identities | {required} required | "
                                  f"{reused} reusable | {new} new", self.ordinal)
    return
header = re.fullmatch(r"\[([1-9][0-9]{0,3})/([1-9][0-9]{0,3})\] new build "
                      r"([a-z][a-z0-9-]*):([a-f0-9]{64}) \(([^ ]+)\)", line)
if header is not None:
    if (header[3] in self.targets and header[5] == self.targets[header[3]]["version"]
            and self.index + 1 == int(header[1]) <= int(header[2]) == self.total):
        self.reset()
        self.index += 1
        self.target, self.identity = header[3], header[4]
        self.label = "" if self.target == "llvm" else "Build"
        self.status(transition=True)
    else:
        self.end_invocation()
    return
marker = re.fullmatch(r"build ([a-z][a-z0-9-]*):([a-f0-9]{64}) stage ([a-z0-9-]+)", line)
if marker is not None:
    if (marker[1], marker[2]) != (self.target, self.identity):
        self.end_invocation()
        return
    build = self.targets[self.target]["config"]["build"]
    llvm = self.target == "llvm" and build.get("profile") == "llvm-bootstrap"
    stages = tuple(stage.name for stage in LLVM_STAGES) if llvm else ("build",)
    index = stages.index(self.stage) + 1 if self.stage else 0
    if index >= len(stages) or marker[3] != stages[index]:
        self.end_invocation()
        return
    self.stage = stages[index]
    self.label = f"Stage {index + 1}/{len(stages)}" if llvm else "Build"
    self.generator = build["system"] if build.get("generator") == "ninja" else None
    self.invocation = False
    self.count = self.shown = None
    self.status(transition=True)
    return
if self.stage:
    self.activity(line)
""", 'self.activity(line)', 'self.display.line(line)',
       ('marker is not None', 'line.startswith("build ") and " stage " in line'),
       ('header is not None', 'line.startswith("[") and "] new build " in line'),
       (r'self.display.warning(message + "\n")', 'pass'),
       ('self.display.line(message, self.ordinal)', 'self.display.line(line, self.ordinal)'),
       ('if (marker[1], marker[2]) != (self.target, self.identity): self.end_invocation(); return',
        'if (marker[1], marker[2]) != (self.target, self.identity): self.reset(); return'),
       ('"Reuse " + match[1]', 'line'), ('match[1] in self.targets', 'True'),
       ('header[3] in self.targets', 'True'), ('self.target, self.identity = header[3], header[4]',
                                             'self.target, self.identity = self.package, header[4]'),
       ('(marker[1], marker[2]) != (self.target, self.identity)', 'False'),
       ('marker[3] != stages[index]', 'False'),
       ('build.get("profile") == "llvm-bootstrap"', 'True'),
       ('build.get("generator") == "ninja"', 'self.target == "ninja"'),
       ('self.count = self.shown = None', 'pass'))
check(len(calls_to(function("kervlo", "arguments"), "CommandParser")) == 1, "PR-R72 parser dispatch")
check(len(calls_to(function("dev_records", "display"), "policy_expiry")) == 1, "PR-R76 expiry rendering")

review(73, "dev_candidate", "blob", r"""
algorithm = "sha1" if len(expected) == 40 else "sha256"
digest = hashlib.new(algorithm, f"blob {size}\0".encode())
left = size
while left:
    checkpoint()
    block = source.read(min(left, 65536))
    require(0 < len(block) <= left, "short or oversized candidate blob")
    digest.update(block)
    if content is not None:
        content.update(block)
        audit_checkpoint("hash", len(block))
    if target is not None:
        require(target.write(block) == len(block), "short ZIP write")
    left -= len(block)
checkpoint()
require(not source.read(1) and digest.hexdigest() == expected, "candidate blob mismatch")
""", "digest.hexdigest() == expected", "True")
review(73, "dev_candidate", "check_source", """
...
def scan(path):
    for entry in path.iterdir():
        ...
        with os.fdopen(os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            require(os.path.samestat(before, os.fstat(stream.fileno())), "candidate file replaced")
            blob(stream, size, oid, self.check_time)
            after = entry.lstat()
            require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns,
                    "candidate file changed")
scan(root)
require(seen == expected, "candidate files missing")
""", "blob(stream, size, oid, self.check_time)", "pass")
review(75, "dev_candidate", "check_source", r"""
...
def scan(path):
    for entry in path.iterdir():
        ...
        name = entry.relative_to(root).as_posix()
        if name not in expected or name in seen:
            if checkout:
                self.warning(f"Checkout entry outside the pinned inventory: {unexpected_path(name)}\n")
            raise ValueError("unexpected candidate entry, files preserved")
        ...
...
""", "unexpected_path(name)", "name")
review(75, "dev_candidate", "unexpected_path", """
parent, separator, leaf = name.rpartition("/")
if separator and not re.fullmatch(CHECKOUT_PARENT, parent):
    return "[path withheld]"
if len(name) <= 160 and re.fullmatch(CHECKOUT_ENTRY, leaf):
    return name
return (parent or ".") + "/[name withheld]"
""", 'return (parent or ".") + "/[name withheld]"', "return name")

# Check the literal patterns against independent examples without importing
# the candidate module or running its formatter.
checkout_parent = ast.literal_eval(assignment("dev_candidate", "CHECKOUT_PARENT"))
checkout_entry = ast.literal_eval(assignment("dev_candidate", "CHECKOUT_ENTRY"))
for directory in ("lib", "checks/examples", ".github/workflows", "patches/git/2.56.1"):
    check(re.fullmatch(checkout_parent, directory), "PR-R75 lost checkout location")
for entry in ("notes.txt", "ignored.tmp", "local-notes.md", "foo.pyc", "file.py.bak", "README.md~",
              "kervlo.py.bak", "kervlo_equipment.json", "work", "__pycache__", ".pytest_cache",
              ".cache", ".DS_Store", "Thumbs.db"):
    check(re.fullmatch(checkout_entry, entry), "PR-R75 lost ordinary checkout hint")
for unsafe in ("Bearer demo123", "passphrase demo123", "basic DEMO", "Bearer-demo123.txt",
               "pass_phrase.demo", "a.u.t.h", "token=demo", "demo:demo", "demo@host", ".env", ".netrc",
               "ghp_demo", "abc123", "Ab3qR7.txt", "qwxzprtk.log", "extra-abc123.tmp", "RUN_ID=demo",
               "notes .txt", "notes\t.txt", "notes.txt\n", "notes\r.txt", "\x1b[31mnotes.txt", "ｎotes.txt",
               "lib/../lib", "/lib", "lib//docs", "lib/Bearer demo123", "lib\\notes.txt", "x" * 161, "", ".", ".."):
    check(not re.fullmatch(checkout_entry, unsafe) and not re.fullmatch(checkout_parent, unsafe),
          "PR-R75 unsafe checkout label")
check(not re.fullmatch(checkout_parent, "notes.txt") and not re.fullmatch(checkout_entry, "lib/notes.txt"),
      "PR-R75 keep directory and leaf grammars separate")

review(38, "dev_smoke", "minimum_plan_bytes", """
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
""", "STAGES", "[]")
review(55, "dev_smoke", "checker", """
request, arch, extra, head, tree, end, descriptor = sys.argv[1:]
deadline = float(end) - 20
...
with os.fdopen(fd, "wb") as stream:
    require(stream.write(frame) == len(frame), "short frame")
return code
""", "float(end) - 20", "float(end)")
review(55, "dev_process", "drain", """
while True:
    checkpoint()
    left = deadline - time.monotonic()
    if left <= 0:
        self.reason = "TIMEOUT"
        return
    if child.poll() is not None:
        ...
        if not selector.get_map():
            self.reason = None if time.monotonic() < deadline else "TIMEOUT"
            return
    ...
""", "time.monotonic() < deadline", "True")

review(77, "dev_smoke", "standalone", r"""
...
if smoke["status"] != "PASS":
    candidate.warning(f"Linux smoke {smoke['status']} {smoke['failure']}\n")
    ...
    candidate.warning(f"Affected checks {len(rejected) if rejected else 'unknown'}\n")
    for item in rejected[:3]:
        candidate.warning(probe_detail(item, smoke) + "\n")
    return 1
...
""", r'candidate.warning(probe_detail(item, smoke) + "\n")', 'print(probe_detail(item, smoke), file=sys.stderr)')
review(77, "dev_runs", "manual", """
...
try:
    ...
    apply(pair, plan, lambda: None, resume)
except (Exception, KeyboardInterrupt):
    if sys.stderr is not None:
        with contextlib.suppress(OSError, ValueError, KeyboardInterrupt):
            print(remainder(pair, args.operation), file=sys.stderr, flush=True)
    raise
return 0
""", "contextlib.suppress(OSError, ValueError, KeyboardInterrupt)", "contextlib.nullcontext()")
review(78, "dev_records", "failure_detail", """
if not isinstance(text, str):
    return "Failure detail omitted (invalid type)"
if len(text) > 1024:
    return "Failure detail omitted (too long)"
if not text.isprintable() or re.search(CREDENTIAL_DETAIL, text):
    return "Failure detail omitted (unsafe content)"
return safe(redact(text))[:240]
""", "len(text) > 1024", "False")
review(78, "dev_records", "failure_lines", """
...
detail = reason or report.get("reason")
if isinstance(detail, str) and detail:
    yield failure_detail(f"{phase or 'engine'}: {detail}")
...
""", """failure_detail(f"{phase or 'engine'}: {detail}")""", "safe(redact(detail))")
review(79, "dev_runs", "recover", """
pair.remaining = {}
recheck(pair, plan)
if plan["operation"] == "clean" and pair.env_fd is None:
    retained_evidence(pair, plan)
elif plan["operation"] == "clean":
    check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)
...
""", "retained_evidence(pair, plan)", "pass")
review(79, "dev_runs", "retained_evidence", """
...
pair.validate()
check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)
pair.validate()
require(not lookup(pair.environment) and read_plan(pair) == plan, "clean recovery replaced")
""", "check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)", "pass")
review(79, "dev_runs", "apply", """
...
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    if path == pair.logs:
        ...
        if plan["operation"] == "clean":
            retained_evidence(pair, plan)
            if not lookup(pair.logs / "clean.json"):
                defer_retirement_interrupts(pair.stack)
                write_record(pair.fd, "clean.json", dict(pair.marker, removed=True))
            require(pair.cleaned(), "cannot prove removal")
            break
        ...
    ...
...
""", "retained_evidence(pair, plan)", "pass")
review(80, "kervlo", "cli", """
...
try:
    ...
    with interpreter_warnings():
        try:
            result = main(stop)
            if result == 0 and stop.published is False and sys.stdout is not None:
                sys.stdout.flush()
        finally:
            if stop.published is False:
                stop.check()
        ...
    ...
except (OSError, ValueError, KeyboardInterrupt):
    ...
return result
""", "sys.stdout.flush()", "pass")

review(81, "kervlo", "main", """
...
if command == "dev":
    args.loaded = LOADED
    if args.action == "smoke" or getattr(args, "with_smoke", False):
        args.candidate = Candidate(ROOT, args, stop.check, report_warning)
        args.engine = args.candidate.engine
        stop.check()
    else:
        args.engine = engine_digests(ROOT)
    ...
...
""", "args.engine = args.candidate.engine", "args.engine = engine_digests(ROOT)")
review(81, "dev_candidate", "__init__", """
...
self.items = self.inventory()
self.directories = parents(self.items)
self.check_source(root, checkout=True)
require(MISSING not in Catalog(root).entries, "negative smoke name is already registered")
self.engine = self.engine_snapshot()
self.remaining = self.deadline - time.monotonic()
...
""", "self.check_source(root, checkout=True)", "pass")
review(81, "dev_candidate", "engine_snapshot", """
self.check_time()
token = AUDIT_METER.set(lambda location, size: self.check_time())
try:
    snapshot = engine_digests(self.root, candidate=self)
except (OSError, ValueError):
    raise ValueError("candidate engine unavailable or changed") from None
finally:
    AUDIT_METER.reset(token)
self.check_time()
...
return snapshot
""", "lambda location, size: self.check_time()", "lambda location, size: None")

review(82, "dev_runs", "removal_plan", """
...
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    ...
    if not logs and not pair.legacy and operation == "clean":
        observed = inventory(pair.fd, logs=True)
        check_scope(pair, pair.fd, observed, True)
        if pair.marker["schema"] == 2:
            scope["evidence"] = identity_hash(observed)
    scopes[path.parent.name] = scope
...
""", 'not logs and not pair.legacy and operation == "clean"',
     'not logs and not pair.legacy and pair.marker["schema"] == 2 and operation == "clean"')
review(82, "dev_runs", "apply", """
...
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    ...
    if plan["operation"] == "clean":
        check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)
        pair.validate()
    if verify:
        verify()
    elif path == pair.environment and not pair.legacy:
        check_scope(pair, fd, inventory_names[path], False, retry=True, recovery=plan if resume else None)
    remove_tree(pair.parents[path.parent], path.name, scope["root"], scope["entries"], checkpoint,
                pair.legacy, after_homes, pair if path == pair.environment and not pair.legacy else None,
                modes=scope.get("modes"), resume=resume,
                final_stack=pair.stack if path == pair.logs or pair.legacy else None)
    ...
...
""", "check_scope(pair, pair.fd, inventory(pair.fd, logs=True), True, retry=True, recovery=plan)", "pass")
review(83, "dev_runs", "history", """
if args.operation not in ("clean", "purge"):
    require(sys.stdout is not None, "standard output unavailable")
...
""", "sys.stdout is not None", "True")
review(83, "dev_runs", "manual", """
...
require(sys.stdout is not None, "standard output unavailable")
...
sys.stdout.flush()
if args.dry_run:
    return 0
...
""", "sys.stdout.flush()", "pass")
review(83, "dev_smoke", "standalone", """
...
require(sys.stdout is not None, "standard output unavailable")
print("HEAD", candidate.head)
...
""", "sys.stdout is not None", "True")
review(84, "source", "engine_digests", """
...
def collect(path):
    ...
    if stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
        raise ValueError("unsafe engine input")
    ...
    if not valid_input_path(relative):
        raise ValueError("invalid engine input path")
    ...
try:
    for name in ("bin", "lib", "fixtures"):
        path = root / name
        if name != "fixtures" or os.path.lexists(path):
            collect(path)
except (OSError, RuntimeError):
    raise ValueError("cannot inspect engine input") from None
...
""", 'raise ValueError("unsafe engine input")', 'raise ValueError(f"unsafe engine input: {path}")')

handoff = Path("docs/dev-verification.md").read_text(encoding="utf-8")
latest = max(map(int, re.findall(r"^\| PR-R([0-9]+) \|", handoff, re.M)))
check(latest >= 120 and f"PR-R01–PR-R{latest} below" in handoff.split("###", 1)[0],
      "PR-R85 approval coverage")

review(86, "test_verdicts", "observed_row", """
if (not isinstance(row, dict) or not isinstance(row.get("package"), str)
        or not re.fullmatch("[a-z][a-z0-9-]{0,47}", row["package"]) or "status" not in row):
    return False
status = row["status"]
if role == "test":
    return (isinstance(row.get("id"), str) and re.fullmatch("[a-z0-9-]{1,48}", row["id"]) is not None
            and status in CASE_STATES)
...
""", '"[a-z][a-z0-9-]{0,47}"', '"[a-z][a-z0-9-]*"')
review(86, "dev_records", "validate_result", """
...
require(all(writer_path(name) for name in created), "invalid evidence writer path")
guide.update(dict.fromkeys(created, "identity unverified"))
...
""", "all(writer_path(name) for name in created)", "True")

review(87, "audit", "interpreter_warning", """
stream = sys.stderr
if stream is not None:
    try:
        print(message, file=stream, flush=True)
    except (OSError, ValueError):
        return
""", "return", "raise")
review(87, "test_install", "feed", r"""
...
while b"\n" in self.pending:
    ...
    log.write((warning_text(build, script, interpreter) + "\n").encode("utf-8"))
    log.flush()
    warn_interpreter(build, script, interpreter)
...
""", "log.flush()", "pass")

review(88, "dev_candidate", "check_catalog", """
expected = {path for path in self.items if path.startswith("packages/")}
actual = {"packages/" + name for group in entries.values() for name in group}
require(root == self.root and actual == expected, "candidate packages inventory changed, files preserved")
""", "actual == expected", "expected <= actual")
review(88, "dev_candidate", "catalog_bytes", """
def checkpoint():
    if self.deadline is not None:
        self.check_time()
_, oid, size = self.items[relative.as_posix()]
with io.BytesIO() as verified:
    blob(stream, size, oid, checkpoint, verified)
    return verified.getvalue()
""", "blob(stream, size, oid, checkpoint, verified)", "pass")
review(88, "planner", "__init__", """
...
for path in sorted((root / "packages").iterdir()):
    self.entries.setdefault(path.stem.casefold(), []).append(path.name)
self.candidate = candidate
if candidate is not None:
    candidate.check_catalog(root, self.entries)
self.inputs = {}
...
""", "candidate.check_catalog(root, self.entries)", "pass")
review(88, "planner", "read_input", """
if candidate is not None:
    require(root == candidate.root and relative.as_posix() in candidate.items, "unlisted candidate input")
...
with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
    ...
    raw = stream.read() if candidate is None else candidate.catalog_bytes(relative, stream)
    final = safe_entry(path)
    ...
return raw
""", "candidate.catalog_bytes(relative, stream)", "stream.read()")
review(88, "planner", "read", """
if path not in self.inputs:
    try:
        self.inputs[path] = read_input(self.root, path, candidate=self.candidate)
    except (OSError, ValueError, RuntimeError):
        if self.candidate is None:
            raise
        raise ValueError("candidate catalog input changed or unavailable") from None
return self.inputs[path]
""", "self.candidate is None", "True")
review(88, "kervlo", "doctor", """
...
package_plans = {}
if names:
    ...
else:
    recipes = catalog(host, index=Catalog(ROOT, candidate=candidate))
    ...
...
""", "Catalog(ROOT, candidate=candidate)", "Catalog(ROOT)")
review(88, "test_install", "prepare", """
candidate = getattr(args, "candidate", None)
index = Catalog(root, candidate=candidate)
...
request = Request(policy, tests, resources, auxiliary, nodes, snapshot(root, index, nodes), audit, candidate)
request.compare(root)
return primary, excluded, request
""", "Catalog(root, candidate=candidate)", "Catalog(root)")

review(89, "dev_records", "failure_detail", """
if not isinstance(text, str):
    return "Failure detail omitted (invalid type)"
if len(text) > 1024:
    return "Failure detail omitted (too long)"
if not text.isprintable() or re.search(CREDENTIAL_DETAIL, text):
    return "Failure detail omitted (unsafe content)"
return safe(redact(text))[:240]
""", "re.search(CREDENTIAL_DETAIL, text)", "False")
review(89, "kervlo", "error", r"""
options = [arg for arg in sys.argv[1:] if arg.startswith("-") and arg != "--"]
sensitive = any(len(arg) > 1024 or not arg.isprintable() or re.search(CREDENTIAL_DETAIL, arg)
                for arg in options)
unknown = any(arg.partition("=")[0] not in self._option_string_actions for arg in options)
fixed = count_diagnostic(self, message)
if fixed is not None:
    message = fixed
elif (sensitive or (unknown and not message.startswith("unrecognized arguments: "))
        or len(message) > 1024 or not message.isprintable() or "RUN_ID=" in message
        or re.search(CREDENTIAL_DETAIL, message)
        or (message.startswith("unrecognized arguments: ") and not re.fullmatch(
            r"unrecognized arguments: --(?:al|fun|ac)", message))):
    message = "invalid arguments (unsafe or oversized detail omitted)"
report_warning(self.format_usage() + f"{self.prog}: error: {safe(redact(message))}\n")
self.exit(2)
""", "re.search(CREDENTIAL_DETAIL, message)", "False")
credential_detail = ast.literal_eval(assignment("dev_records", "CREDENTIAL_DETAIL"))
for detail in ("{'Authorization': 'GreenRiver'}", "Authorization GreenRiver",
               "unrecognized arguments: --password demo123", "engine: Bearer demo123", "Basic DEMO",
               "--header demo", "passphrase demo", "API_KEY demo", "client-secret demo", "auth demo",
               "linux/x86_64 glpat-demo123 (request → packages/glpat-demo123.toml): missing TOML file",
               "tests/git/glpat-aaaaaaaaaaaaaaaaaaaa.log", "logs/glrt-a1-b2-c3.log",
               "auxiliary-xoxb-demo/logs/xoxb-demo.log", "argument ghp_demo", "logs/sk-live-demo.log",
               "tests/git/abcdefghijklmnopqrst.log", "logs/AKIA0000000000000000.log",
               "tests/git/token-demo123.log", "logs/authorization-demo.log", "auxiliary-bearer-demo/results.jsonl"):
    check(re.search(credential_detail, detail), "PR-R89 exposed credential argument")
for detail in ("unrecognized arguments: --al", "unrecognized arguments: --fun", "unrecognized arguments: --ac",
               "--all cannot be combined with names", "argument --acceptance: not allowed with argument --functional",
               "standard plan or authorization mismatch", "installation failed", "tests/git/https.log",
               "linux/x86_64 nija (request → packages/nija.toml): missing TOML file",
               "logs/llvm.log", "logs/glib-tools.log", "tests/git/task-status.log",
               "auxiliary-ninja/logs/ninja.log"):
    check(not re.search(credential_detail, detail), "PR-R89 lost ordinary diagnostic")

# A syntactically valid but unknown package reaches the operational error handler.
def filtered_operation(tree):
    entry = tree.body[-1]
    return (isinstance(entry, ast.If) and ast.unparse(entry.test) == "__name__ == '__main__'"
            and isinstance(entry.body[-1], ast.Try) and suite(entry.body[-1].handlers[-1], r"""
detail = failure_detail(str(error)) if sys.argv[1:2] == ["dev"] else str(error)
report_warning("kervlo: " + detail + "\n")
sys.exit(1)
"""))


operation = deepcopy(modules["kervlo"])
check(filtered_operation(operation), "PR-R89 missing developer exception filter")
substitute(operation, "failure_detail(str(error))", "safe(error)")
check(not filtered_operation(operation), "PR-R89 accepted unfiltered resolver error")

review(90, "dev_candidate", "catalog_bytes", """
def checkpoint():
    if self.deadline is not None:
        self.check_time()
...
with io.BytesIO() as verified:
    blob(stream, size, oid, checkpoint, verified)
    return verified.getvalue()
""", "self.deadline is not None", "True")
review(91, "dev_runs", "history_start", r"""
if isinstance(value, str) and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", value):
    with contextlib.suppress(ValueError):
        datetime.datetime.fromisoformat(value)
        return value
return "-"
""", 'return "-"', "return value")
review(91, "dev_runs", "history_verdict", """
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
""", "status not in labels", "False")
review(91, "dev_runs", "show", """
...
level = plan.get("level") if isinstance(plan, dict) else None
if level not in ("functional", "acceptance"):
    level = "unknown" if "tests" in run else "install"
...
started = history_start(run.get("started_at"))
print(safe(f"{root.name} {started} {kind} {level} {state} environment={retention}"))
...
if operation != "list":
    ...
    outcome = summary.get("status")
    print("Raw outcome", outcome if outcome in ("PASS", "FAIL", "INTERRUPTED") else "unavailable")
    ...
    if isinstance(tests, dict):
        print("Policy", history_verdict(tests.get("policy_result")),
              "Full", history_verdict(tests.get("full_acceptance"), full=True))
    ...
""", 'history_verdict(tests.get("policy_result"))', 'tests.get("policy_result")')

# The launcher writes usage before the error. Derive bytes from the actual
# parser declaration, independently of the checker's normalized grammar.
build_usage, = [ast.literal_eval(keyword.value) for call in ast.walk(function("kervlo", "arguments"))
                if isinstance(call, ast.Call) and ast.unparse(call.func) == "actions.add_parser"
                and ast.literal_eval(call.args[0]) == "build" for keyword in call.keywords if keyword.arg == "usage"]
build_bytes = ("usage: " + build_usage % {"prog": "kervlo dev build"} + "\n").encode()
build_messages = ("--all cannot be combined with names", "argument --acceptance: not allowed with argument --functional")
build_errors = [build_bytes + b"kervlo dev build: error: " + m.encode() + b"\n" for m in build_messages]
check(len(build_bytes) == 168 and [len(data) for data in build_errors] == [229, 255]
      and b" ".join(build_bytes.split()) == ast.literal_eval(assignment("dev_smoke", "BUILD_USAGE"))
      and [sha256(data).hexdigest() for data in build_errors] ==
      ["66d6afd355165902b1b79a32ca19e2d4de7f8b0078b0e2475514ad06a9144921",
       "5b1e82faa7f4ae138b693c6e6e2b8024bcf69d197532e8dec1281a301ef77697"], "PR-R38 build stderr bytes")
for suffix, lengths in (("\n              ...", [234, 235, 234]), (" ...", [220, 221, 220])):
    root_lines = "usage: kervlo [-h]\n              {" + ",".join(usage_names) + "}" + suffix + "\n"
    errors = [(root_lines + "kervlo: error: unrecognized arguments: " + flag + "\n").encode()
              for flag in ("--al", "--fun", "--ac")]
    check([len(data) for data in errors] == lengths and len({sha256(data).digest() for data in errors}) == 3,
          "PR-R38 abbreviation-specific stderr bytes")
review(38, "dev_smoke", "usage_bytes", r"""
if index >= 7:
    return BUILD_USAGE.replace(b") kervlo", b")\n       kervlo") + b"\n"
continuation = b"\n              "
root = ROOT_USAGE.replace(b" {", continuation + b"{")
if version.split(".")[1] in ("11", "12"):
    root = root.replace(b" ...", continuation + b"...")
return root + b"\n"
""", 'version.split(".")[1]', '"11"')
review(38, "dev_smoke", "matches", """
...
expected = (diagnostic(index, arch, PROBES[index - 1][1]) + "\\n").encode()
...
if index >= 4:
    require(facts["diagnostic"] is exact(proc["stderr"], usage_bytes(index, version) + expected),
            "usage or diagnostic mismatch")
return facts["diagnostic"] and proc["stdout"]["length"] == 0
""", 'exact(proc["stderr"], usage_bytes(index, version) + expected)', 'facts["diagnostic"]')
review(38, "dev_smoke", "diagnostic", """
...
if index <= 6:
    return "kervlo: error: unrecognized arguments: " + argv[-1]
if index == 7:
    return "kervlo dev build: error: --all cannot be combined with names"
return "kervlo dev build: error: argument --acceptance: not allowed with argument --functional"
""", "argv[-1]", '"--al"')

review(92, "test_verdicts", "copied_inputs", """
return (REPORT_FIELDS.isdisjoint(run) and report.keys() - run.keys() <= REPORT_FIELDS
        and ("tests" in run) == ("tests" in report)
        and all(key in report and identity_hash(run[key]) == identity_hash(report[key])
                for key in run if key != "tests"))
""", 'key != "tests"', 'key not in ("tests", "host")')
review(92, "dev_runs", "legacy_pair", """
for item in (run, summary):
    legacy_identity(item, identifier)
require(copied_inputs(run, summary), "legacy inputs differ")
...
""", "copied_inputs(run, summary)", "True")
review(93, "test_verdicts", "check_registry", """
stored = run["registry"]
require((matches(ID, stored) if type(stored) is str else
         type(stored) is dict and set(stored) == {"version", "digest"}
         and integer(stored["version"], 1) and matches(ID, stored["digest"]))
        and identity_hash(stored) == identity_hash(report["registry"]), "Invalid registry identity")
""", 'integer(stored["version"], 1)', 'stored["version"] == 1')
review(93, "test_verdicts", "verify_plan", """
verify_identity(run, report)
if "generation" in run:
    require(identity_hash(run["registry"]) == identity_hash(registry_identity())
            or run["registry"] == identity_hash(CASES), "Different case registry")
return selection_scope(run)
""", 'identity_hash(run["registry"]) == identity_hash(registry_identity())', 'run["registry"] == registry_identity()')
review(94, "test_verdicts", "check_install_totals", """
rows = report["results"]
counts = dict.fromkeys(INSTALL_STATES, 0)
...
for row in rows:
    check_child_result(row, interrupted, run["host"]["os"])
    check_child_receipt(run, row)
    counts[row["status"]] += 1
for row in report.get("tests", {}).get("auxiliary_installs", {}).values():
    check_child_result(row, interrupted, run["host"]["os"])
    check_child_receipt(run, row, auxiliary=True)
check_counts(report["counts"], counts, "summary.counts")
require(integer(report["planned"], len(run["planned_builds"]))
        and integer(report["attempted"], sum(row["child_started"] for row in rows))
        and report["failed_logs"] == [row["log"] for row in rows if row["status"] == "FAIL"],
        "inconsistent installation totals")
...
""", 'check_counts(report["counts"], counts, "summary.counts")', "pass")
review(94, "test_verdicts", "check_child_result", """
status = row["status"]
require(row["child_started"] is (status not in ("SKIPPED", "NOT_RUN")), "child activity mismatch")
if not row["child_started"]:
    require({"completion", "exit_code", "started_at", "finished_at", "cleanup_confirmed",
             "receipt_status", "prefix", "build", "duration_seconds", "new_builds", "completed_builds",
             "integrity_failed", "counts_error", "installed_provenance", "tool_inputs_digest"}.isdisjoint(row), "unstarted child returned")
    return
code = row["exit_code"]
require(code is None or type(code) is int and child_code_in_range(code, system), "invalid child return")
if status in ("PASS", "FAIL"):
    require(row["completion"] == "normal_exit" and type(code) is int
            and (code == 0) == (status == "PASS"), "child result mismatch")
else:
    require((code is None or type(code) is int) and (
        (status == "INTERRUPTED" and interrupted and row["completion"] == "user_interruption")
        or (status == "RUNNING" and row["completion"] == "unresolved" and row.get("runner_error"))),
        "invalid incomplete installation")
""", '(code == 0) == (status == "PASS")', "True")
review(96, "test_install", "prepare", """
...
graph = resolve(index, target, roots, validate=not args.names, extra_target=extra_target)
if getattr(args, "with_smoke", False):
    llvm = graph.primary.get("llvm")
    require(llvm is not None and isinstance(llvm.options, Mapping)
            and type(llvm.options.get("extra_target")) is str, "missing or invalid prepared LLVM target")
    args.prepared_target = llvm.options["extra_target"]
    require(args.prepared_target == args.candidate.effective, "prepared LLVM target changed")
...
""", 'llvm.options.get("extra_target")', 'llvm.options.get("extra_target", "")')
review(97, "test_verdicts", "check_exclusion", """
...
require(row.get("runner_error") is None and (plan["schema"] == 1 or row["log"] == f"tests/{label}.log"),
        "contradictory saved exclusion")
...
""", 'row.get("runner_error") is None', "True")
review(97, "test_verdicts", "terminal_results", """
...
for row in tests["cases"]:
    ...
    require(row.get("runner_error") is None, "Contradictory terminal error")
    ...
    if label in local:
        ...
    else:
        check_exclusion(run, label, row)
        omitted.add(label)
...
""", 'row.get("runner_error") is None', "True")

review(44, "dev_records", "validate_result", """
...
validate_stages(kind, completion, raw)
if not raw:
    require(completion["selection"] is None, "selection without a published plan")
...
if "run.json" in raw:
    ...
    selected = scope(run)
    require(wire(selected) == wire(completion["selection"]), "wrong run scope")
    ...
...
""", 'completion["selection"] is None', "True")
selection_site, = [kw.value for kw in ast.walk(function("dev_records", "commit"))
                   if isinstance(kw, ast.keyword) and kw.arg == "selection"]
check(ast.dump(selection_site) == ast.dump(ast.parse(
    'scope(self.initial) if "run.json" in self.originals else None', mode="eval").body),
    "PR-R44 missing publication must not imply install/all")
review(44, "dev_runs", "show", """
...
if not pair.legacy and pair.marker["schema"] == 2 and state in ("PASS", "FAIL", "INTERRUPTED"):
    activity = complete["installs"]
    ...
elif not pair.legacy and pair.marker["schema"] == 2:
    level = "unknown mode=with_smoke"
...
""", 'level = "unknown mode=with_smoke"', 'level = "install"')
check(ast.literal_eval(assignment("dev_records", "RAW_FILES")) == ("run.json", "summary.json", "summary.txt"),
      "PR-R95 fixed public names")
review(95, "dev_records", "raw_writer", """
self.publishing = name, "open"
closing = False
try:
    with exclusive_file(self.fd, path) as stream:
        self.writers[name] = inode(os.fstat(stream.fileno()))
        self.publishing = name, "write"
        yield stream
        closing = True
except (Exception, KeyboardInterrupt):
    if closing:
        self.publishing = name, "close"
    raise
""", 'self.publishing = name, "close"', 'self.publishing = path, "close"')
review(95, "dev_engine", "publish_reports", """
...
with contextlib.ExitStack() as stack:
    try:
        for name, payload in files.items():
            ...
            stream = stack.enter_context(command.raw_writer(name, temporary))
            ...
            require(stream.write(payload) == len(payload), "short report write")
            command.publishing = name, "flush"
            stream.flush()
        for name, temporary, stream in staged:
            ...
            command.publishing = name, "link"
            os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            published.append((name, stream))
        ...
    except ATTEMPT_ERRORS as error:
        if retain:
            raise
        ...
""", 'command.publishing = name, "link"', 'command.publishing = temporary, "link"')
review(95, "dev_records", "commit", """
...
if self.publication_failure:
    value.pop("absent")
    value.update(publication_failure=self.publication_failure, verification_mode=MODE,
                 smoke=self.smoke, smoke_sha256=self.smoke_hash, first_log=self.first)
    self.pair.validate(logs_only=True)
    write_record(self.fd, "verify.json", value)
    self.code = value["code"]
    return
self.validate()
...
""", 'value.pop("absent")', "pass")
review(95, "dev_records", "publication_state", """
try:
    ...
    if name in self.originals:
        record(self.fd, name, self.originals[name])
        return "confirmed"
    return "partial"
except FileNotFoundError:
    return "unknown" if name in self.originals else "not created"
except (OSError, ValueError):
    return "unknown"
""", 'return "partial"', 'return "not created"')
review(98, "kervlo", "cli", """
...
try:
    ...
except (OSError, ValueError, KeyboardInterrupt):
    if result is None and stop.published:
        ...
        return stop.command.code
    if result is None or not stop.published:
        stop.check()
        raise
    discard_failed_output(stream)
return result
""", "return stop.command.code", "return 1")
review(99, "dev_runs", "inventory", """
...
def visit(parent, prefix):
    for name in sorted(os.listdir(parent)):
        ...
        if stat.S_ISDIR(mode):
            ...
            with child_directory(parent, name, private=private_directory(path)) as child:
                require(os.path.samestat(info, os.fstat(child)), "replaced directory")
                visit(child, path + "/")
        elif stat.S_ISLNK(mode):
            ...
        else:
            ...
        ...
...
""", "private_directory(path)", "False")
directory_rule, = [ast.literal_eval(n.args[0]) for n in ast.walk(function("dev_runs", "private_directory"))
                   if isinstance(n, ast.Call) and ast.unparse(n.func) == "re.fullmatch"]
check(all(re.fullmatch(directory_rule, name) for name in ("auxiliary-ninja", "auxiliary-cmake"))
      and not any(re.fullmatch(directory_rule, name) for name in
                  ("auxiliary-", "auxiliary-ninja/logs", "home/bin/auxiliary-ninja")),
      "PR-R99 private auxiliary root before removing either home")
for home in ("home", "auxiliary-cmake/home"):
    check(all(re.fullmatch(directory_rule, home + suffix) for suffix in
              ("", "/.local/kervlo", "/.local/kervlo/state/staging", "/.local/kervlo/packages/llvm",
               "/.cache/kervlo/downloads", "/.local/kervlo/packages/llvm/id",
               "/.local/kervlo/state/staging/stage-abcd1234", "/.cache/kervlo/work/work-abcd1234")) and not re.fullmatch(directory_rule, home + "/.local/kervlo/packages/llvm/id/bin"),
          "PR-R99 private store boundaries and ordinary installed directories")
review(100, "kervlo", "job_count", """
if not re.fullmatch(r"[0-9]{1,4}", value) or not 1 <= int(value) <= MAX_JOBS:
    raise argparse.ArgumentTypeError(f"expected an integer from 1 to {MAX_JOBS}")
return int(value)
""", 'f"expected an integer from 1 to {MAX_JOBS}"', 'f"invalid {value!r}"')
review(101, "dev_candidate", "engine_entry", """
self.engine_checkpoint()
if stat.S_ISDIR(info.st_mode):
    require(relative in self.directories, "unexpected engine directory")
else:
    require(relative in self.items and self.items[relative][2] == info.st_size,
            "unexpected engine input")
""", "relative in self.items", "True")
review(101, "dev_candidate", "engine_digest", """
...
with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
    require(os.path.samestat(before, os.fstat(stream.fileno())), "engine input replaced")
    blob(stream, size, oid, self.engine_checkpoint, content=content)
    ...
return content.hexdigest()
""", "self.engine_checkpoint", "lambda: None")
review(101, "source", "engine_digests", """
...
def collect(path):
    ...
    if candidate is not None:
        candidate.engine_entry(relative, info)
    ...
    if stat.S_ISDIR(info.st_mode):
        ...
    else:
        ...
        files[relative] = digest(path) if candidate is None else candidate.engine_digest(path, relative, info)
        ...
...
""", "candidate.engine_digest(path, relative, info)", "digest(path)")
review(102, "dev_records", "check_log", """
...
with regular_file(fd, "verify.log") as stream:
    file_info(fd, "verify.log", stream)
    ...
    file_info(fd, "verify.log", stream)
    after = os.fstat(stream.fileno())
    require(after.st_size == info.st_size and after.st_ctime_ns == info.st_ctime_ns,
            "verification log changed while reading")
    return info
""", "after.st_ctime_ns == info.st_ctime_ns", "True")

review(95, "dev_engine", "append", """
...
require(stream.write(payload) == len(payload), "short evidence write")
if publication is not None:
    publication.publishing = name, "flush"
stream.flush()
data.extend(payload)
""", 'publication.publishing = name, "flush"', "pass")
review(99, "dev_runs", "check_directory_mode", """
if modes is None:
    return
mode = stat.S_IMODE(info.st_mode)
approved = modes[key]
require(type(approved) is int and (mode == approved or partial and mode == approved | stat.S_IWUSR),
        "directory permissions changed after approval")
""", "mode == approved", "True")
review(103, "test_verdicts", "check_report_activity", """
stopped = stopped_children(run, report)
if report["status"] != "PASS":
    if "tests" not in run:
        check_install_totals(run, report)
        history_level(run, report)
        return
    history_resolved(run, report)
    saved_exclusions(run, report)
    ...
    return
require(not stopped and history_resolved(run, report), "unresolved successful report")
...
if "tests" not in run:
    history_level(run, report)
    return
confirmed, uncertain = saved_exclusions(run, report)
tests = report["tests"]
require(tests.get("runner_error") is None and not uncertain
        and tests["passed"] + len(confirmed) == tests["planned"]
        and all(row["cleanup"] is True and row.get("runner_error") is None
                and row["status"] == ("NOT_RUN" if row["package"] + "/" + row["id"] in confirmed else "PASS")
                for row in tests["cases"]), "inconsistent successful cases")
...
""", "check_install_totals(run, report)", "pass")
review(103, "dev_runs", "legacy_pair", """
...
check_report_activity(run, summary)
if "tests" in run:
    ...
""", "check_report_activity(run, summary)", "pass")
review(103, "dev_records", "validate_result", """
...
if "summary.json" in raw:
    ...
    check_report_activity(run, summary)
    if bound is not None:
        bound.update(raw)
...
""", "check_report_activity(run, summary)", "pass")
review(104, "dev_runs", "damage", r"""
if isinstance(error, OSError):
    return type(error).__name__ + " checking evidence"
if isinstance(error, KeyError):
    return "missing required evidence field"
if isinstance(error, ValueError):
    if re.fullmatch(r"(?:run\.json|summary\.json|summary\.txt|verify\.log) (?:missing|changed or unsafe)", str(error)):
        return str(error)
    return "invalid or inconsistent evidence"
return type(error).__name__ + " while checking required evidence"
""", 'return "missing required evidence field"', "return str(error)")
review(105, "dev_runs", "check_host_entries", """
names = {"diagnostics", "diagnostics/host.json"}
saved = complete.get("host_entries", {})
require(type(saved) is dict and saved.keys() <= names and (not saved or "diagnostics" in saved)
        and wire(saved) == wire({key: entries[key] for key in names & entries.keys()}),
        "unverified host diagnostics")
""", "names & entries.keys()", "saved.keys()")
review(105, "dev_runs", "check_initial_only", """
...
if logs:
    files = files_for_early(pair, pair.cleaned()) | {"run.json"} | created.keys()
    require(entries.keys() == files | complete.get("host_entries", {}).keys()
            and all(info[2] == (stat.S_IFDIR if name in ("logs", "diagnostics") else stat.S_IFREG)
                    for name, info in entries.items()), "unrecognized initial evidence")
else:
    ...
""", 'complete.get("host_entries", {}).keys()', '{"diagnostics", "diagnostics/host.json"}')

# The result may extend the sealed inputs only with fields actually emitted
# by report_model or by the host diagnostic collection after publication.
report_fields = {"status", "reason", "runner_error", "interruption", "finished_at", "duration_seconds",
                 "counts", "planned", "attempted", "failed_logs", "results"}
report_value, = [statement.value for statement in function("dev_engine", "report_model").body
                 if isinstance(statement, ast.Assign) and ast.unparse(statement.targets[0]) == "report"]
check({key.value for key in report_value.keys if key is not None} == report_fields
      and ast.literal_eval(assignment("test_verdicts", "REPORT_FIELDS").args[0]) == report_fields | {"host_diagnostics"},
      "PR-R104 output-only fields must match the producer")
review(104, "test_verdicts", "copied_inputs", """
return (REPORT_FIELDS.isdisjoint(run) and report.keys() - run.keys() <= REPORT_FIELDS
        and ("tests" in run) == ("tests" in report)
        and all(key in report and identity_hash(run[key]) == identity_hash(report[key])
                for key in run if key != "tests"))
""", "report.keys() - run.keys() <= REPORT_FIELDS", "True")
review(103, "test_verdicts", "check_report_activity", """
...
require(tests["success"] is (not confirmed) and tests.get("runner_errors", []) == []
        and "evidence_error" not in tests, "contradictory test success")
if tests["schema"] == 1:
    require(tests["success"] and {"policy_result", "full_acceptance", "confirmed_exclusions",
            "confirmed_labels", "run_fingerprint"}.isdisjoint(tests), "invalid v1 success")
else:
    require(confirmed == historical_exclusions(run), "missing initial exclusions")
    expected = verdicts(run, tests["passed"], confirmed, True, historical=True)
    require(expected["policy_result"]["status"] == "PASS"
            and all(identity_hash(tests[key]) == identity_hash(value) for key, value in expected.items()),
            "inconsistent historical verdicts")
""", "expected.items()", '[("policy_result", expected["policy_result"])]')
review(103, "test_verdicts", "verdicts", """
names = run["requested_names"]
if historical:
    full = not names or len(names) == 26
    total = len(run["tests"]["cases"])
    if not valid:
        total = 65 if full else len({(entry[0], entry[3]) for entry in run["tests"]["cases"]})
    required = total - len(excluded)
else:
    full = full_request(names)
    total = len(CASES)
    required = sum(full or label.split("/")[0] in names for label in CASES) - len(excluded)
...
""", 'total = len(run["tests"]["cases"])', "total = len(CASES)")
review(18, "test_verdicts", "check_report_activity", """
stopped = stopped_children(run, report)
if report["status"] != "PASS":
    ...
    history_resolved(run, report)
    saved_exclusions(run, report)
    tests = report["tests"]
    if tests["schema"] == 1:
        require({"policy_result", "full_acceptance", "confirmed_exclusions",
                 "confirmed_labels", "run_fingerprint"}.isdisjoint(tests), "mixed v1 results")
    else:
        ...
    return
...
""", 'report["status"] != "PASS"', "False")
review(106, "dev_runs", "check_scope", """
...
if "tests" in run:
    cases = tests["cases"]
    require(len(cases) == len(run["tests"]["cases"]) and all(
        (row["package"], row["id"]) == tuple(case[:2]) and row.get("cleanup") is True
        for row, case in zip(cases, run["tests"]["cases"], strict=True)), "case cleanup unconfirmed")
...
""", 'len(cases) == len(run["tests"]["cases"])', "True")

review(103, "test_verdicts", "check_report_activity", """
...
if report["status"] != "PASS":
    ...
    if tests["schema"] == 1:
        ...
    else:
        excluded = historical_exclusions(run)
        if failed_selection(report):
            excluded = set()
        expected = verdicts(run, tests["passed"], excluded, False, historical=True)
        require(identity_hash({key: tests[key] for key in expected}) == identity_hash(expected),
                "inconsistent historical failure verdicts")
    return
...
""", 'identity_hash({key: tests[key] for key in expected}) == identity_hash(expected)', "True")

review(54, "test_verdicts", "check_report_activity", """
...
if "tests" not in run:
    history_level(run, report)
    return
confirmed, uncertain = saved_exclusions(run, report)
...
""", 'if "tests" not in run:\n    history_level(run, report)\n    return',
     'if "tests" not in run:\n    return')
review(103, "test_verdicts", "check_child_receipt", """
...
build = row["build"]
require(row["status"] == "PASS" and (isinstance(row, PreRecovery) or row["cleanup_confirmed"] is True)
        and type(build) is list and len(build) == 3 and build[:2] == [name, version]
        and matches(VERSION, version) and matches(ID, build[2])
        and row["installed_provenance"]["build_id"] == build[2]
        and type(row["new_builds"]) is int and row["new_builds"] >= (1 if auxiliary else 0)
        and integer(row["completed_builds"], row["new_builds"])
        and row.get("integrity_failed", False) is False and row.get("counts_error") is None
        and row.get("error") is None and row["log"] == f"logs/{name}.log", "invalid installation receipt")
...
""", 'row["installed_provenance"]["build_id"] == build[2]', 'matches(ID, row["installed_provenance"]["build_id"])')
review(103, "test_verdicts", "check_saved_receipts", """
...
for tool in tools:
    ...
    if plan["schema"] == 2:
        check_tool_inputs(tool, item)
        ...
    available[name] = reference
check_case_transitions(report, available, helpers)
referenced = set()
for row in tests["cases"]:
    if not success and row["status"] != "PASS":
        continue
    check_saved_installation(row, installed[row["package"]])
    ...
...
""", "check_tool_inputs(tool, item)", "pass")
review(103, "test_verdicts", "check_saved_receipts", """
...
for row in tests["cases"]:
    if not success and row["status"] != "PASS":
        continue
    check_saved_installation(row, installed[row["package"]])
    ...
...
""", 'not success and row["status"] != "PASS"', "not success")

# Derive the entire wire request independently of the checker and of
# diagnostic(index, argv). In particular probes four and six cannot alias.
missing = "n06-no-such-recipe"
check(ast.literal_eval(assignment("dev_candidate", "MISSING")) == missing, "PR-R38 negative package")
probe_plan = ((1, ["recipe", "validate", "--all"], 0), (2, ["plan", "llvm", "--json"], 0),
              (2, ["plan", missing, "--json"], 1),
              *((3, ["dev", "build", missing, *flags], 2) for flags in
                (("--al",), ("--fun",), ("--ac",), ("--all",), ("--functional", "--acceptance"))))
actual_probes = deepcopy(assignment("dev_smoke", "PROBES"))
for operand in list(ast.walk(actual_probes)):
    if isinstance(operand, ast.Name) and operand.id == "MISSING":
        replace_node(actual_probes, operand, ast.Constant(missing))
check(ast.dump(actual_probes) == ast.dump(ast.parse(repr(probe_plan), mode="eval").body),
      "PR-R38 eight distinct ordered probes, groups and strict codes")
review(38, "dev_process", "facts", """
return dict(length=len(self.data), sha256=hashlib.sha256(self.data).hexdigest(), eof=self.eof)
""", "hashlib.sha256(self.data)", "hashlib.sha256(self.data.strip())")
git_env = assignment("dev_candidate", "GIT")
git_settings = {ast.literal_eval(k) if k else "**": ast.unparse(v)
                for k, v in zip(git_env.keys, git_env.values, strict=True)}
git_required = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_ATTR_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
                "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "",
                "GIT_NO_REPLACE_OBJECTS": "1", "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.fsmonitor",
                "GIT_CONFIG_VALUE_0": "false", "GIT_CONFIG_KEY_1": "core.hooksPath"}
check(ast.literal_eval(assignment("dev_candidate", "ENV")) == {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
      and len(git_settings) == len(git_env.keys)
      and git_settings == {**{key: repr(value) for key, value in git_required.items()},
                           "**": "ENV", "GIT_CONFIG_GLOBAL": "os.devnull", "GIT_CONFIG_VALUE_1": "os.devnull"},
      "AD50 local Git authority")
review(103, "test_verdicts", "check_command_outcome", """
...
if tests is not None and status == "PASS":
    policy = tests["schema"] == 2
    passed = tests["policy_result"]["status"] == "PASS" if policy else tests["success"] is True
    if not passed:
        status = "FAIL"
        reason = ("required tests did not pass" if policy and "evidence_error" not in tests
                  and not isinstance(report, EarlyIncomplete)
                  else "required test evidence incomplete")
require(report["status"] == status and report["reason"] == reason, "contradictory command outcome")
""", 'tests["success"] is True', 'report["status"] == "PASS"')
review(103, "test_verdicts", "check_partial_audits", """
...
for phase, (minimum, maximum) in bounds.items():
    incomplete = {"auxiliary": stopped_audits, "after": stopped_after}.get(phase, 0)
    if phase not in meters:
        require(minimum + incomplete == 0 and (not phase.endswith("_receipt") or maximum == 0),
                "missing completed audits")
        continue
    meter = meters[phase]
    if "interrupted_at" in meter:
        require(report["interruption"] and type(meter["interrupted_at"]) is str
                and meter["interrupted_at"], "unproven audit signal")
    if phase.endswith("_receipt"):
        require(meter["attempts"] == maximum and meter["completed"] == minimum, "wrong receipt audits")
    require(all(type(meter[key]) is int and meter[key] >= 0
                for key in ("attempts", "completed", "elapsed_ns", "hashed_bytes"))
            and 0 < meter["attempts"] <= maximum and minimum <= meter["completed"] <= meter["attempts"]
            and meter["attempts"] - meter["completed"] <= 1
            and meter["completed"] + incomplete <= meter["attempts"]
            and ("interrupted_at" not in meter or meter["completed"] < meter["attempts"]),
            "inconsistent partial audit history")
""", 'minimum <= meter["completed"] <= meter["attempts"]', 'meter["completed"] <= meter["attempts"]')
review(106, "test_verdicts", "history_resolved", """
...
require(not {"unconfirmed case cleanup", "unconfirmed cleanup"}.intersection(errors)
        or any(row.get("cleanup") is not True for row in tests["cases"]), "contradictory case cleanup")
check_saved_receipts(run, report)
...
""", 'not {"unconfirmed case cleanup", "unconfirmed cleanup"}.intersection(errors)', "True")
review(106, "dev_runs", "check_scope", """
...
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
...
""", '"child worker cleanup unconfirmed"', '"other error"')
review(109, "dev_records", "commit", """
...
try:
    ...
    originals = validate_result(self.fd, marker, record(self.fd, private, expected), exact=True, guide=self.guide)
    if "summary.json" in originals:
        self.report = originals["summary.json"]
    ...
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    try:
        checkpoint = (lambda: self.before_completion(code)) if code != 130 else None
        publish_once(self.fd, private, "complete.json", checkpoint)
        self.stop.published = True
        self.code = code
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)
finally:
    ...
...
""", 'self.report = originals["summary.json"]', "pass")

review(103, "test_verdicts", "check_tool_receipt", """
item = auxiliary.get(tool["name"])
if "receipt" in tool:
    require(item is not None and item.get("receipt_status") == "PASS"
            and tool["receipt"] == saved_reference(item), "wrong auxiliary receipt")
...
""", 'tool["receipt"] == saved_reference(item)', "True")
review(103, "test_verdicts", "check_partial_audits", """
tests = report["tests"]
if plan["schema"] == 1 and "integrity_audits" not in tests:
    if isinstance(tests, UnmeteredReceipts):
        require(all(not item["child_started"] or isinstance(item, PreRecovery)
                    for item in [*report["results"], *auxiliary.values()]), "missing installation meters")
        return
    require("generation" not in report and not any("receipt_status" in row for row in
            [*report["results"], *auxiliary.values()]) and not any("attempted" in row for row in tests["cases"]),
            "missing historical audits")
    return
...
""", 'not any("receipt_status" in row for row in [*report["results"], *auxiliary.values()])', "True")
review(103, "test_verdicts", "check_partial_audits", """
...
for row in tests["cases"]:
    reference = row["installation"]
    if reference["build_id"] is not None and "audit" not in reference:
        used.add(row["package"])
    if row["status"] is None:
        ...
    if row["phase"] == "selection":
        continue
    ...
require(not auxiliary or used & attached & set(plan["targets"]), "missing auxiliary consumer")
bounds["attachment"] = len(used & attached), len(attached)
...
""", "len(used & attached)", "0")
review(103, "test_verdicts", "check_case_transitions", """
...
for row in tests["cases"]:
    ...
    if post == "INTERRUPTED":
        require(status == "INTERRUPTED" and report["interruption"] or
                status == "FAIL" and "unexpected post-test audit interruption" in errors,
                "unproven audit interruption")
    if post == "FAIL":
        require(status in ("FAIL", "INTERRUPTED") and "post-test integrity check failed" in errors,
                "unproven audit failure")
    ...
""", '"unexpected post-test audit interruption" in errors', "True")

review(103, "test_verdicts", "check_dispatch", """
...
names = [tool["name"] for tool in tests.get("tools", [])]
require(len(names) == len(set(names)) and auxiliary.keys() <= set(names), "missing auxiliary outcome")
ordered = [auxiliary[name] for name in names if name in auxiliary]
for row in [*report["results"], *ordered]:
    ...
    if stopped:
        require(not row["child_started"] and not error and "log" not in row and "command" not in row,
                "installation after a stop")
    if error:
        require(report["runner_error"], "missing installation runner error")
    if row.get("integrity_failed") is True or row.get("cleanup_confirmed") is False or "counts_error" in row:
        require(error, "missing failed child diagnostic")
    ...
    stopped = stopped or bool(error) or row["status"] in ("NOT_RUN", "RUNNING", "INTERRUPTED") or (
        row.get("receipt_status") == "INTERRUPTED")
""", "bool(error)", "False")
review(110, "test_verdicts", "implicit_receipt", """
return ({"generation", "kind", "entrypoint", "tests", "execution_version"}.isdisjoint(run)
        and "receipt_status" not in row and row["status"] == "PASS" and "build" in row)
""", '"receipt_status" not in row', 'not row.get("receipt_status")')
review(110, "dev_runs", "check_scope", """
...
if pair.legacy:
    legacy_pair(run, summary, root.name)
    require(retry and recovery is not None or not any(implicit_receipt(run, row) for row in summary["results"]),
            "implicit historical receipts are read-only")
    ...
else:
    ...
...
""", "retry and recovery is not None", "True")
review(111, "dev_runs", "apply", """
...
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    if path == pair.logs:
        ...
        if plan["operation"] == "clean":
            retained_evidence(pair, plan)
            if not lookup(pair.logs / "clean.json"):
                defer_retirement_interrupts(pair.stack)
                write_record(pair.fd, "clean.json", dict(pair.marker, removed=True))
            require(pair.cleaned(), "cannot prove removal")
            break
        ...
    ...
...
""", "defer_retirement_interrupts(pair.stack)", "pass")

review(103, "test_verdicts", "check_dispatch", """
...
require(len(names) == len(set(names)) and auxiliary.keys() <= set(names), "missing auxiliary outcome")
ordered = [auxiliary[name] for name in names if name in auxiliary]
for row in [*report["results"], *ordered]:
    ...
    if row.get("integrity_failed") is True:
        require("child observed changed or inaccessible inputs" in error, "missing child integrity error")
    if row["package"] in auxiliary and error:
        require(tests["runner_error"], "missing auxiliary runner error")
    ...
""", '[*report["results"], *ordered]', 'report["results"]')
review(103, "test_verdicts", "check_partial_audits", """
...
stopped_audits = sum(tool.get("interrupted_at") == "audit" or
                     tool.get("failure") == "auxiliary installation audit failed" for tool in tests["tools"])
...
for phase, (minimum, maximum) in bounds.items():
    incomplete = {"auxiliary": stopped_audits, "after": stopped_after}.get(phase, 0)
    if phase not in meters:
        require(minimum + incomplete == 0 and (not phase.endswith("_receipt") or maximum == 0),
                "missing completed audits")
        continue
    ...
""", "minimum + incomplete", "minimum")

review(29, "dev_runs", "show", """
...
reader_hint = bool(guide and guide.get("verify.json") == "verified" and complete.get("failed_phase") == "reader")
if detail:
    print("Evidence issue", detail)
    if not pair.legacy and pair.marker["schema"] == 2:
        complete = {}
...
""", 'guide.get("verify.json") == "verified"', 'True')
review(29, "dev_records", "failure_lines", """
...
first = "verify.log" if phase == "reader" or reader_hint else findings[0][1] if findings else "summary.txt"
...
""", 'phase == "reader" or reader_hint', 'phase == "reader"')
review(73, "dev_candidate", "archive", """
...
return self.git("archive", "--format=zip", "-0", self.head, env=env)
""", '"-0"', '"-9"')
review(73, "dev_candidate", "extract", """
...
with zipfile.ZipFile(io.BytesIO(raw)) as archive:
    ...
    for item in archive.infolist():
        ...
        require(item.orig_filename == item.filename and not item.flag_bits & 1
                and item.compress_type == zipfile.ZIP_STORED and item.compress_size == item.file_size,
                "unsafe ZIP record")
        if item.is_dir():
            require(item.file_size == item.CRC == 0 and (not mode or stat.S_ISDIR(mode)), "invalid ZIP directory")
            with archive.open(item) as source:
                require(not source.read(1), "nonempty ZIP directory")
            continue
        ...
...
""", "item.compress_size == item.file_size", "item.compress_size >= item.file_size")
review(94, "test_verdicts", "check_child_result", """
...
if not row["child_started"]:
    require({"completion", "exit_code", "started_at", "finished_at", "cleanup_confirmed",
             "receipt_status", "prefix", "build", "duration_seconds", "new_builds", "completed_builds",
             "integrity_failed", "counts_error", "installed_provenance", "tool_inputs_digest"}.isdisjoint(row),
            "unstarted child returned")
    return
...
""", '"completed_builds"', '"new_builds"')
review(94, "test_verdicts", "check_child_receipt", """
...
if not accepted:
    ...
    if row["child_started"] and "cleanup_confirmed" not in row:
        require(row["new_builds"] is None and row["completed_builds"] is None
                and "integrity_failed" not in row and (
                    "counts_error" not in row if row["status"] == "PASS"
                    else row["counts_error"] == "child build counts unavailable"), "incomplete child counts")
    ...
    return
...
""", 'row["completed_builds"] is None', "True")
review(97, "test_verdicts", "history_case_status", """
...
require(row.get("runner_error") is None, "contradictory terminal error")
...
""", 'row.get("runner_error") is None', 'row["status"] != "PASS" or row.get("runner_error") is None')
review(103, "test_verdicts", "check_partial_audits", """
...
stopped_after = sum(row.get("post_audit") == "INTERRUPTED" for row in tests["cases"])
...
for phase, (minimum, maximum) in bounds.items():
    incomplete = {"auxiliary": stopped_audits, "after": stopped_after}.get(phase, 0)
    ...
""", 'row.get("post_audit") == "INTERRUPTED"', "False")

review(97, "test_verdicts", "check_complete_denials", """
...
denied = set(plan["denials"])
require(report["runner_error"] is None and report["interruption"] is None
        and tests["runner_error"] is None and (report["status"] == "PASS") ==
        (denied == historical_exclusions(run)), "inconsistent completed selection")
contracts = {}
for entry, level, row in zip(plan["cases"], plan["levels"], tests["cases"], strict=True):
    label = entry[0] + "/" + entry[1]
    if label in denied:
        contracts[label] = saved_contract(entry, level)
        check_exclusion(run, label, row, contracts)
    else:
        require(row["status"] == "PASS", "unproven completed case")
require(contracts.keys() == denied, "missing planning denial")
""", "check_exclusion(run, label, row, contracts)", "pass")
review(103, "test_verdicts", "check_saved_receipts", """
...
success = report["status"] == "PASS"
check_denial_observations(run, report)
if plan["schema"] == 2 and "evidence_error" not in tests and not isinstance(report, EarlyIncomplete):
    check_complete_denials(run, report)
    success = True
...
if len(tools) < len(plan["tools"]):
    require((tests["runner_error"] or report["interruption"]) and all(
        row["status"] is None or row["phase"] == "selection"
        and row["reason"] in ("runner stopped", "interrupted before case")
        for row in tests["cases"]), "missing tool preparation")
...
""", 'len(tools) < len(plan["tools"])', 'False')
review(112, "dev_engine", "attempt", """
...
try:
    ...
    with delivery(nodes, fingerprint) as (parent, child), exclusive_file(
            logs_fd, name, tracker=stop.command, relative=relative) as stream:
        ...
        denial = None
        try:
            ...
            install_child(command, env, cwd, log, stop, check_paths, result, started, diagnostics_fd,
                          child, parent, authorize)
        except Denied as error:
            require(receipt_phase == "auxiliary_receipt" and not result["child_started"],
                    "unexpected installation denial")
            denial = error
        except ATTEMPT_ERRORS as error:
            add_runner_error(result, error)
        ...
        stop.command.created[relative] = evidence.seal(logs_fd, name, log, writer)
        ...
    if denial is not None:
        raise denial
except ATTEMPT_ERRORS as error:
    add_runner_error(result, error)
...
""", "raise denial", "pass")

review(73, "dev_candidate", "check_zip_layout", r"""
header = struct.Struct("<4s5H3I2H")
cursor = 0
for item in archive.infolist():
    checkpoint()
    require(cursor == item.header_offset and cursor + header.size <= archive.start_dir <= len(raw),
            "unexpected ZIP record boundary")
    magic, _, flags, method, _, _, crc, packed, size, name, extra = header.unpack_from(raw, cursor)
    require(magic == b"PK\x03\x04" and flags == item.flag_bits and not flags & ~0x800
            and method == item.compress_type == zipfile.ZIP_STORED
            and crc == item.CRC and packed == item.compress_size and size == item.file_size,
            "inconsistent local ZIP header")
    cursor += header.size + name + extra + packed
require(cursor == archive.start_dir, "unexpected ZIP payload")
""", "cursor == item.header_offset", "cursor <= item.header_offset")
review(73, "dev_candidate", "extract", """
...
with zipfile.ZipFile(io.BytesIO(raw)) as archive:
    ...
    check_zip_layout(raw, archive, self.check_time)
    for name in sorted(directories):
        ...
    ...
...
""", "check_zip_layout(raw, archive, self.check_time)", "pass")
review(97, "test_verdicts", "check_saved_receipts", """
...
success = report["status"] == "PASS"
check_denial_observations(run, report)
if plan["schema"] == 2 and "evidence_error" not in tests and not isinstance(report, EarlyIncomplete):
    check_complete_denials(run, report)
    success = True
...
""", "check_denial_observations(run, report)", "pass")
review(97, "test_verdicts", "check_denial_observations", """
...
for row, entry in zip(report["tests"]["cases"], plan["cases"], strict=True):
    if row["status"] is None:
        continue
    ...
    label = row["package"] + "/" + row["id"]
    if (isinstance(report["tests"], UnmeteredReceipts) and "integrity_audits" not in report["tests"]
            and "first_denial" not in row):
        continue
    check_denial_reason(row, report["tests"])
    loss = row["first_denial"]
    if (isinstance(report["tests"], UnmeteredReceipts) and type(loss) is dict
            and loss.keys() == {"phase", "checked", "reason"}):
        ...
        continue
    if legacy and loss is not None and loss["phase"] == "planning":
        check_denial_targets(loss, entry[4])
        require(row["phase"] == "selection" and row["status"] == "NOT_RUN"
                and loss["policy"] == plan["policy"] and type(loss["checked"]) in (float, int)
                and 0 < loss["checked"] and (reason == loss["reason"]
                or legacy_selection_stop(report, row, primary[row["package"]])), "wrong legacy planning denial")
    elif not legacy and label in plan["denials"]:
        require(row["status"] == "NOT_RUN" and row["phase"] == "selection"
                and type(loss) is dict and loss["phase"] == "planning"
                and matches_planning(run, label, loss), "changed planning denial")
        require(legacy_selection_stop(report, row, primary[row["package"]]) or (
                row["reason"] == loss["reason"] and row["installation"]["build_id"] is not None
                and "audit" not in row["installation"]), "unexplained planning denial")
    elif loss is not None:
        ...
    elif row["phase"] == "selection" and not legacy_selection_stop(report, row, primary[row["package"]]):
        require(reason == "required managed tool not installed" and any(
            ref.get("build_id") is None for ref in row["tools"].values()), "unexplained selection stop")
""", "matches_planning(run, label, loss)", "True")

review(97, "test_verdicts", "check_denial_observations", """
...
stopped = None
legacy = plan["schema"] == 1
if legacy and not any("attempted" in item or "first_denial" in item for item in report["tests"]["cases"]):
    return
for row, entry in zip(report["tests"]["cases"], plan["cases"], strict=True):
    if row["status"] is None:
        continue
    reason = row["reason"]
    if stopped:
        require(row["phase"] == "selection" and reason in (stopped, "interrupted before case"),
                "case dispatched after a global stop")
    if reason in ("interrupted before case", "runner stopped", "target installation failed"):
        require(row["phase"] == "selection" and legacy_selection_stop(report, row, primary[row["package"]]),
                "unproven selection stop")
        if reason != "target installation failed":
            check_legacy_stop_timing(report, row, False)
            stopped = reason
    if row["status"] == "INTERRUPTED":
        stopped = "interrupted before case"
    ...
""", "stopped = reason", "stopped = None")
review(113, "test_verdicts", "check_rejected_plan", """
...
if run["requested_names"]:
    require(not skipped, "disabled explicit target")
    expected = [name for name in packages if name in enabled]
else:
    expected = packages
require(targets and not plan["exclusions"] and targets == expected, "wrong rejected selection")
for item, row in zip(skipped, report["results"][len(packages):], strict=True):
    require(row["status"] == "SKIPPED" and row["child_started"] is False
            and row["package"] == item["package"] and row["reason"] == item["reason"]
            and type(item["reason"]) is str and item["reason"], "wrong skipped package")
groups = {"functional": [], "acceptance": []}
for entry, level in zip(plan["cases"], plan["levels"], strict=True):
    require(level in groups and not (level == "functional" and groups["acceptance"]),
            "wrong rejected phase order")
    if not groups[level] or groups[level][-1] != entry[0]:
        groups[level].append(entry[0])
require(all(group == targets for group in groups.values()), "incomplete rejected selection")
""", 'row["reason"] == item["reason"]', "True")
review(113, "test_verdicts", "saved_exclusions", """
...
rejected = False
if failed_selection(report):
    excluded = set()
    rejected = run.get("kind", "build") == "build"
    if rejected:
        check_rejected_plan(run, report)
if plan["schema"] == 1 and run["policy_exclusions"]:
    check_rejected_plan(run, report)
    excluded = set()
    rejected = True
if full and not rejected:
    require(len(targets) == 26 and [item["package"] for item in run["planned_builds"]] == list(targets)
            and not run["policy_exclusions"] and len(plan["cases"]) == 65
            and list(plan["levels"]) == ["functional"] * 27 + ["acceptance"] * 38,
            "incomplete saved full plan")
...
""", "full and not rejected", "full")
review(113, "test_verdicts", "verdicts", """
...
if historical:
    full = not names or len(names) == 26
    total = len(run["tests"]["cases"])
    if not valid:
        total = 65 if full else len({(entry[0], entry[3]) for entry in run["tests"]["cases"]})
    required = total - len(excluded)
else:
    ...
...
""", '65 if full else len({(entry[0], entry[3]) for entry in run["tests"]["cases"]})', 'total')

review(5, "test_install", "check_loaded_engine", """
require("lib/kervlo.py" in loaded, "unmeasured child entry point")
require(loaded and all(engine.get(name) == stamp for name, stamp in loaded.items()),
        "loaded child engine changed")
""", "engine.get(name) == stamp", "True")
review(89, "dev_records", "log_label", """
if len(name) > 256 or not name.isprintable() or re.search(CREDENTIAL_DETAIL, name):
    return None
return safe(name)
""", "re.search(CREDENTIAL_DETAIL, name)", "False")
review(89, "dev_runs", "show", """
...
if operation != "list":
    ...
    if operation == "logs":
        files.update(guide or {})
        files.update(history_logs(summary))
    for name in sorted(files):
        print(log_label(name) or "Log name withheld", log_status(fd, name, guide))
    ...
""", "log_label(name)", "safe(name)")
review(114, "test_verdicts", "check_planning", """
observation = run["planning"]
plan = run["tests"]
require(isinstance(observation, dict) and observation.keys() == {"checked", "start"}
        and (report is None or identity_hash(observation) == identity_hash(report["planning"])),
        "Invalid planning observation")
checked, start = observation["checked"], observation["start"]
require(type(checked) is float and type(start) is float and math.isfinite(checked) and math.isfinite(start)
        and 0 < checked <= start < plan["expires"], "Invalid planning time")
...
""", '0 < checked <= start < plan["expires"]', '0 < checked <= start <= plan["expires"]')

review(94, "test_verdicts", "check_child_receipt", """
...
build = row["build"]
require(row["status"] == "PASS" and (isinstance(row, PreRecovery) or row["cleanup_confirmed"] is True)
        and type(build) is list and len(build) == 3 and build[:2] == [name, version]
        and matches(VERSION, version) and matches(ID, build[2])
        and row["installed_provenance"]["build_id"] == build[2]
        and type(row["new_builds"]) is int and row["new_builds"] >= (1 if auxiliary else 0)
        and integer(row["completed_builds"], row["new_builds"])
        and row.get("integrity_failed", False) is False and row.get("counts_error") is None
        and row.get("error") is None and row["log"] == f"logs/{name}.log", "invalid installation receipt")
...
""", "1 if auxiliary else 0", "0")
review(103, "test_verdicts", "check_install_totals", """
...
check_primary_progress(rows)
roots = {Path(row["prefix"]).parents[5] for row in rows if "prefix" in row}
require(len(roots) <= 1, "inconsistent primary store")
for item in report.get("tests", {}).get("auxiliary_installs", {}).values():
    if "prefix" in item:
        require(Path(item["prefix"]).parents[6] in roots, "wrong auxiliary store")
...
""", 'Path(item["prefix"]).parents[6] in roots', "True")
review(110, "test_verdicts", "check_install_provenance", """
require(type(value) is dict and value.keys() == {"build_id", "jobs", "link_jobs", "rust"}
        and all(type(value[key]) is int and 1 <= value[key] <= 1024 for key in ("jobs", "link_jobs")),
        "invalid installation provenance")
rust = value["rust"]
require(type(rust) is dict and (not rust or rust.keys() == {"cargo", "rustc"}) and all(
    type(tool) is dict and tool.keys() == {"path", "version"} and type(tool["path"]) is str
    and Path(tool["path"]).is_absolute() and type(tool["version"]) is str and tool["version"]
    for tool in rust.values()), "invalid installation Rust tools")
""", "type(value[key]) is int", "isinstance(value[key], int)")
review(110, "test_verdicts", "check_child_receipt", """
...
if plan.get("schema") == 2:
    check_installation(run, row, name, set(plan["tools"]))
else:
    require("tool_inputs_digest" not in row, "unexpected installation input digest")
    if plan:
        build_provenance({key: value for key, value in row["installed_provenance"].items() if key != "build_id"})
    else:
        check_install_provenance(row["installed_provenance"])
    check_rust_pair(run, row, row["installed_provenance"]["tools" if plan else "rust"])
""", 'check_install_provenance(row["installed_provenance"])', "pass")
review(115, "dev_runs", "inspect_history", """
with contextlib.ExitStack() as stack:
    pair = Pair(home, identifier, stack)
    if args.operation in ("clean", "purge"):
        outside(home)
        try:
            return manual(pair, args)
        except (OSError, ValueError, RuntimeError) as error:
            if type(error) is ValueError and str(error) in (
                    "removal not approved", "legacy clean cannot preserve evidence",
                    "resume the original removal operation", "unexplained environment absence",
                    "worker cleanup unconfirmed", "case cleanup unconfirmed", "standard output unavailable",
                    "no verified run", "implicit historical receipts are read-only"):
                raise
            raise ValueError("removal failed: " + damage(error)) from None
        except (KeyError, TypeError, AttributeError, IndexError, EOFError, OverflowError) as error:
            raise ValueError("invalid removal evidence or missing approval") from error
    ...
return 0
""", "damage(error)", "str(error)")

# A later surplus cannot pay for the first receipt. An earlier surplus
# (including completed dependencies of a failed install) permits reuse.
review(94, "test_verdicts", "check_primary_progress", """
completed = receipts = 0
for position, row in enumerate(rows, 1):
    if row.get("new_builds") is not None:
        require(row["new_builds"] <= position, "build beyond primary plan prefix")
    if "unverified_reply" in row:
        require(row["unverified_reply"]["completed"] <= position, "reply beyond primary plan prefix")
    if row.get("completed_builds") is not None:
        completed += row["completed_builds"]
    if "prefix" in row:
        receipts += 1
        require(completed >= receipts, "unaccounted primary receipt")
""", "completed >= receipts", "completed >= 0")
review(94, "test_verdicts", "installations", """
...
check_primary_progress(report["results"])
...
""", 'check_primary_progress(report["results"])', "pass")
review(103, "test_verdicts", "check_available_tool", """
source = "auxiliary" if tool["name"] in auxiliary else "primary"
require(tool["reason"] == f"verified {source} installation" and "interrupted_at" not in tool
        and "failure" not in tool and (tool["receipt"] == reference
        if source == "auxiliary" else "receipt" not in tool), "invalid available tool evidence")
return source
""", '"interrupted_at" not in tool', "True")
review(103, "test_verdicts", "terminal_results", """
...
for item in tests["tools"]:
    ...
    source = check_available_tool(item, tests["auxiliary_installs"], builds[name])
    if tests["schema"] == 1:
        tool_input_digest(item)
    if tests["schema"] == 2:
        check_tool_inputs(item, receipts[name])
        require(plan["provisioning"][name] == source, "Invalid tool evidence")
    available.add(name)
...
""", 'check_available_tool(item, tests["auxiliary_installs"], builds[name])', '"primary"')
review(103, "test_verdicts", "check_saved_receipts", """
...
for tool in tools:
    ...
    source = check_available_tool(tool, auxiliary, reference)
    if plan["schema"] == 1:
        tool_input_digest(tool)
    if plan["schema"] == 2:
        check_tool_inputs(tool, item)
        require(plan["provisioning"][name] == source, "invalid tool provenance")
    available[name] = reference
...
""", 'check_available_tool(tool, auxiliary, reference)', '"primary"')

# Serial execution stops on its first unfinished build. The saved
# primary plan excludes helpers in independent auxiliary homes.
review(94, "test_verdicts", "check_build_counts", """
require(type(started) is int and type(completed) is int and 0 <= completed <= started <= limit
        and started - completed <= 1, "impossible serial build counts")
""", "started - completed <= 1", "completed <= started")
review(94, "test_verdicts", "check_saved_counts", """
require("unverified_reply" not in row or ("cleanup_confirmed" not in row and "build" not in row
        and row.get("receipt_status") != "PASS"), "conflicting receipt evidence")
if auxiliary:
    recipes = row["inputs"]["recipes"]
    require(type(recipes) is dict and row["package"] in recipes, "missing auxiliary catalog")
    nodes = run["tests"]["auxiliary"]
    require(type(nodes) is list and row["package"] in nodes and len(nodes) == len(set(nodes))
            and set(nodes) <= recipes.keys(), "invalid auxiliary plan")
    limit = len(nodes)
else:
    limit = len(run["planned_builds"])
check_build_counts(row["new_builds"], row["completed_builds"], limit)
""", 'len(run["planned_builds"])', 'row["new_builds"]')
review(94, "test_verdicts", "check_child_receipt", """
...
check_build_phase(row)
if row.get("new_builds") is not None:
    check_saved_counts(run, row, auxiliary)
accepted = row.get("receipt_status") == "PASS" or implicit_receipt(run, row)
...
""", 'row.get("new_builds") is not None', 'row["status"] == "PASS"')
review(103, "test_verdicts", "check_rust_pair", """
pair = {"cargo", "rustc"}
if not pair.intersection(tools):
    require((row["package"], row["version"]) != ("git", "2.56.1"), "missing Git Rust tools")
    return
require(pair <= tools.keys(), "incomplete Rust tool pair")
...
""", "pair <= tools.keys()", "bool(pair.intersection(tools))")

review(94, "test_verdicts", "check_build_phase", """
info = row.get("diagnostics")
phase = info.get("failure_phase") if type(info) is dict else None
if phase is None:
    return
require(type(phase) is str and phase, "invalid failure phase")
require(row["status"] in ("FAIL", "INTERRUPTED", "RUNNING"), "unexpected failure phase")
started = row.get("new_builds")
if started is None:
    return
if phase in ("store_setup", "build_planning", "build_resolution", "reuse_verification",
             "runtime_planning", "worker_preflight", "path_preflight", "build_prerequisite",
             "preflight", "export_conflicts", "cache_setup"):
    require(started == 0, "build before preflight completed")
elif phase == "scratch_cleanup":
    require(started > 0, "build phase without a start")
elif (phase in ("source_acquisition", "scratch_setup", "source_preparation", "worker_setup",
                "staging_validation", "staging_audit", "publication")
      or (phase == "runtime_requirements" and started)
      or re.match(r"(?:[a-zA-Z0-9_-]+/){3}[a-zA-Z0-9_-]+ ", phase)):
    require(started == row["completed_builds"] + 1, "missing in-progress build")
elif phase in ("input_revalidation", "store_revalidation", "activation_preparation",
               "runtime_revalidation", "activation"):
    require(started == row["completed_builds"], "unfinished build during revalidation")
""", "started == 0", "started <= 1")

# Exercise both the preflight and the in-flight count rules independently.
phase_tree = deepcopy(function("test_verdicts", "check_build_phase"))
active_guard = ast.parse('require(started == row["completed_builds"] + 1, "missing in-progress build")').body[0]
check(len(matches_in(phase_tree, active_guard)) == 1, "missing unfinished build control")
substitute(phase_tree, 'started == row["completed_builds"] + 1', "started > 0")
check(not matches_in(phase_tree, active_guard), "accepted a completed build during staging")
review(103, "test_verdicts", "check_rust_pair", """
...
directories = set()
for name in pair:
    ...
    directories.add(path.parent)
...
require(len(directories) == 1 and tools["rustc"]["version"].endswith(target), "inconsistent Rust toolchain")
try:
    check_rust_versions(tools["cargo"]["version"], tools["rustc"]["version"].removesuffix(target))
except ValueError:
    raise ValueError("invalid recorded Rust versions") from None
""", "len(directories) == 1", "True")
review(103, "rust_tools", "check_rust_versions", """
cargo_release, cargo_channel = tool_version("cargo", cargo_version)
rust_release, rust_channel = tool_version("rustc", rust_version)
require(cargo_release[:2] == rust_release[:2],
        f"Cargo and rustc release series differ: {cargo_version}; {rust_version}")
require(not (cargo_channel and rust_channel) or cargo_channel == rust_channel,
        f"Cargo and rustc release channels differ: {cargo_version}; {rust_version}")
""", "cargo_channel == rust_channel", "True")

review(103, "test_verdicts", "history_case_status", """
...
if row.get("attempted") is True:
    require(row["phase"] == "execution" or (row["phase"] == "prerequisites" and entry[2] == "transfer"
            and row["fixture"] in INPUT_FILES), "attempt before resource use")
...
""", 'row["phase"] == "execution" or (row["phase"] == "prerequisites" and entry[2] == "transfer" and row["fixture"] in INPUT_FILES)',
     'row["phase"] in ("setup", "prerequisites", "execution")')
review(103, "test_verdicts", "check_case_transitions", """
...
for row in tests["cases"]:
    ...
    if phase == "setup":
        require(status != "UNAVAILABLE" and (status != "FAIL" or errors), "unproven setup failure")
    if status == "UNAVAILABLE":
        require(row["cleanup"] is True and post == "PASS", "unconfirmed unavailable case")
    ...
""", 'status != "FAIL" or errors', "True")

# A normal child exit cannot erase a failed or interrupted receipt.
review(94, "dev_records", "receipt_problem", """
return row["status"] == "PASS" and row.get("receipt_status") in ("FAIL", "INTERRUPTED")
""", '("FAIL", "INTERRUPTED")', '("FAIL",)')
review(94, "dev_records", "failures", """
...
for rows, role in ((report.get("results", []), "install"),
                   (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                   (tests.get("cases", []), "test")):
    ...
    for row in usable:
        ...
        if (row["status"] in ("PASS", "SKIPPED") and not row.get("runner_error")
                and row.get("cleanup", True) is True and (role == "test" or not receipt_problem(row))):
            continue
        ...
yield from deferred
""", "not receipt_problem(row)", "True")
review(94, "test_verdicts", "check_dispatch", """
...
for row in [*report["results"], *ordered]:
    ...
    if row["status"] == "NOT_RUN" and row["package"] not in auxiliary:
        require(report["runner_error"] is not None or report["interruption"], "unexplained primary stop")
    unexpected = (error or "").partition("; ")[0] == "unexpected receipt interruption"
    if unexpected:
        require(row.get("receipt_status") == "INTERRUPTED", "wrong interrupted receipt")
    if row.get("receipt_status") == "FAIL":
        require(error is not None, "missing receipt error")
    ...
""", 'row["package"] not in auxiliary', "True")
review(103, "test_verdicts", "check_case_transitions", """
...
halted = preparation_stopped(report)
for row in tests["cases"]:
    ...
    if halted:
        require(phase == "selection" and row["reason"] in ("runner stopped", "interrupted before case"),
                "case after failed audit or cleanup")
    halted = halted or not row["cleanup"] or post in ("FAIL", "INTERRUPTED") or status == "INTERRUPTED"
    ...
""", 'post in ("FAIL", "INTERRUPTED")', 'post == "INTERRUPTED"')
review(97, "test_verdicts", "check_denial_observations", """
...
for row, entry in zip(report["tests"]["cases"], plan["cases"], strict=True):
    ...
    if (isinstance(report["tests"], UnmeteredReceipts) and type(loss) is dict
            and loss.keys() == {"phase", "checked", "reason"}):
        ...
        continue
    if legacy and loss is not None and loss["phase"] == "planning":
        check_denial_targets(loss, entry[4])
        require(row["phase"] == "selection" and row["status"] == "NOT_RUN"
                and loss["policy"] == plan["policy"] and type(loss["checked"]) in (float, int)
                and 0 < loss["checked"] and (reason == loss["reason"]
                or legacy_selection_stop(report, row, primary[row["package"]])), "wrong legacy planning denial")
    elif not legacy and label in plan["denials"]:
        ...
    elif loss is not None:
        ...
        if row["phase"] == "selection":
            require(legacy_selection_stop(report, row, primary[row["package"]]) or reason == loss["reason"],
                    "wrong saved denial reason")
        else:
            require((row["phase"] == "authorization" and loss["phase"] == "authorization")
                    or (row["phase"] in ("prerequisites", "execution") and loss["phase"] == "use"),
                    "case entered after authorization loss")
    elif row["phase"] == "selection" and not legacy_selection_stop(report, row, primary[row["package"]]):
        ...
""", 'loss["phase"] == "use"', "True")

# A one-node Ninja plan allows one build even with all 26 recipes pinned.
# The selection stores the same dependency closure used at child exit.
review(94, "test_install", "selection", """
return {**self.policy.selection(self.tests), "auxiliary": list(self.auxiliary),
        "levels": [case["level"] for _, _, case, _, _ in self.tests.cases],
        "provisioning": {name: "auxiliary" if name in self.auxiliary else "primary"
                         for name in self.tests.tools}}
""", "list(self.auxiliary)", 'list(self.inputs["recipes"])')
review(94, "test_verdicts", "check_saved_counts", """
require("unverified_reply" not in row or ("cleanup_confirmed" not in row and "build" not in row
        and row.get("receipt_status") != "PASS"), "conflicting receipt evidence")
if auxiliary:
    ...
    nodes = run["tests"]["auxiliary"]
    ...
    limit = len(nodes)
else:
    limit = len(run["planned_builds"])
check_build_counts(row["new_builds"], row["completed_builds"], limit)
""", "limit = len(nodes)", "limit = len(recipes)")
review(94, "test_verdicts", "check_dispatch", """
...
for row in [*report["results"], *ordered]:
    ...
    if row["status"] == "PASS" and not (row.get("receipt_status") == "PASS" or implicit_receipt(run, row)):
        require(error or row.get("receipt_status") == "INTERRUPTED", "missing receipt failure")
    if row.get("receipt_status") == "INTERRUPTED":
        require(unexpected or report["interruption"], "missing receipt interruption")
    ...
""", 'error or row.get("receipt_status") == "INTERRUPTED"', 'error or report["interruption"]')
review(94, "test_verdicts", "check_child_receipt", """
...
if not accepted:
    ...
    if row["status"] == "PASS":
        require(("receipt_status" not in row or row["receipt_status"] in ("FAIL", "INTERRUPTED"))
                and "cleanup_confirmed" not in row, "unverified receipt cleanup")
    else:
        require("receipt_status" not in row, "unexpected installation receipt")
    ...
    return
...
""", '"receipt_status" not in row or row["receipt_status"] in ("FAIL", "INTERRUPTED")',
     'row.get("receipt_status") in (None, "FAIL", "INTERRUPTED")')

# Compare the last primary result with the first dispatch of tools and cases.
review(103, "test_runner", "dispatch", """
if runner_error:
    journal.fail("stopped during installation")
...
if not journal.error and stop.signal is None:
    try:
        tools = prepare_tools(plan, primary, installed, install_aux, permissions, validate, stop)
    except KeyboardInterrupt:
        ...
    except Exception as error:
        ...
...
""", "not journal.error and stop.signal is None", "stop.signal is None")
review(103, "test_verdicts", "preparation_stopped", """
tests = report["tests"]
primary_stop = any(item.get("runner_error") or item["status"] in ("NOT_RUN", "RUNNING", "INTERRUPTED")
                   or item.get("receipt_status") == "INTERRUPTED" for item in report["results"])
if primary_stop:
    require(not tests["tools"] and "attachment" not in tests.get("integrity_audits", {})
            and all(isinstance(ref, UnrecordedReference) or ref["build_id"] is None
                    or ref.get("audit") == "recheck incomplete"
                    for ref in (row["installation"] for row in tests["cases"])),
            "activity after installation stop")
    return True
if "stopped during installation" in tests["runner_errors"]:
    require(not tests["tools"], "tools after attachment stop")
    return True
...
""", 'report["results"]', 'report["results"][:-1]')
review(103, "test_verdicts", "preparation_stopped", """
...
halted = False
for tool in tests["tools"]:
    require(not halted, "tool after preparation stop")
    item = tests["auxiliary_installs"].get(tool["name"], {})
    ...
    halted = bool(item.get("runner_error") or item.get("receipt_status") == "INTERRUPTED"
                  or item.get("status") in ("RUNNING", "INTERRUPTED") or "failure" in tool
                  or tool["reason"] == "tool preparation interrupted"
                  or tool["reason"].startswith("tool preparation error: "))
return halted
""", 'item.get("status") in ("RUNNING", "INTERRUPTED")', 'item.get("status") != "PASS"')
review(103, "test_verdicts", "check_case_transitions", """
...
halted = preparation_stopped(report)
for row in tests["cases"]:
    ...
    if halted:
        require(phase == "selection" and row["reason"] in ("runner stopped", "interrupted before case"),
                "case after failed audit or cleanup")
    ...
""", "preparation_stopped(report)", "False")
review(97, "test_verdicts", "check_denial_reason", """
reason, loss = row["reason"], row["first_denial"]
if (reason in ("dedicated host permission lost", "equipment changed", "authorization expired",
               "expired authorization or test budget")
        or isinstance(reason, str) and reason.startswith("missing or changed authorization: ")):
    require(type(loss) is dict and type(loss["reason"]) is str and (reason == loss["reason"] or (
        reason == "missing or changed authorization: [redacted]"
        and loss["reason"].startswith("missing or changed authorization: "))), "missing denial observation")
if loss is None and row["phase"] == "authorization":
    require(reason == "interrupted" or tests["runner_errors"], "unexplained authorization stop")
""", "type(loss) is dict", "True")
review(97, "test_verdicts", "check_denial_observations", """
...
for row, entry in zip(report["tests"]["cases"], plan["cases"], strict=True):
    ...
    if (isinstance(report["tests"], UnmeteredReceipts) and "integrity_audits" not in report["tests"]
            and "first_denial" not in row):
        continue
    check_denial_reason(row, report["tests"])
    loss = row["first_denial"]
    if (isinstance(report["tests"], UnmeteredReceipts) and type(loss) is dict
            and loss.keys() == {"phase", "checked", "reason"}):
        ...
        continue
    if legacy and loss is not None and loss["phase"] == "planning":
        check_denial_targets(loss, entry[4])
        require(row["phase"] == "selection" and row["status"] == "NOT_RUN"
                and loss["policy"] == plan["policy"] and type(loss["checked"]) in (float, int)
                and 0 < loss["checked"] and (reason == loss["reason"]
                or legacy_selection_stop(report, row, primary[row["package"]])), "wrong legacy planning denial")
    elif not legacy and label in plan["denials"]:
        ...
    elif loss is not None:
        require(type(loss) is dict and loss.keys() == {"phase", "policy", "checked", "reason", "initial", "current"}
                and loss["phase"] in ("installation", "preparation", "authorization", "use")
                and loss["policy"] == plan["policy"] and type(loss["checked"]) is float
                and math.isfinite(loss["checked"]) and loss["checked"] > 0
                and (legacy or loss["checked"] >= run["planning"]["checked"])
                and type(loss["reason"]) is str and loss["reason"]
                and loss["initial"] == {grant[0]: grant[1] for grant in entry[4]}
                and type(loss["current"]) is dict, "invalid later denial")
        check_denial_targets(loss, entry[4])
        ...
    elif row["phase"] == "selection" and not legacy_selection_stop(report, row, primary[row["package"]]):
        ...
""", 'loss["checked"] >= run["planning"]["checked"]', 'loss["checked"] > 0')

# Both focused targets must survive a fixed public denial. An appended
# credential must use the ordinary filter even on the same test.
for target in ("git/https", "git/ssh"):
    check(not re.search(credential_detail, "test " + target), "lost focused Git diagnostic")
check(re.search(credential_detail, "missing or changed authorization: case extra"), "unfiltered extended denial")
review(89, "dev_records", "failures", """
...
for rows, role in ((report.get("results", []), "install"),
                   (list(auxiliary.values()) if isinstance(auxiliary, dict) else [], "auxiliary"),
                   (tests.get("cases", []), "test")):
    ...
    for row in usable:
        ...
        label = failure_detail(f"{role} {target}")
        if role == "test" and reason == "missing or changed authorization: case":
            detail = "missing or changed authorization: case"
        else:
            detail = failure_detail(reason)
        finding = (label + " " + detail)[:240], path
        ...
yield from deferred
""", 'reason == "missing or changed authorization: case"', 'reason.startswith("missing or changed authorization:")')

# The first child in a dependency-first plan can request only itself.
review(94, "test_verdicts", "check_primary_progress", """
completed = receipts = 0
for position, row in enumerate(rows, 1):
    if row.get("new_builds") is not None:
        require(row["new_builds"] <= position, "build beyond primary plan prefix")
    if "unverified_reply" in row:
        require(row["unverified_reply"]["completed"] <= position, "reply beyond primary plan prefix")
    ...
""", 'row["new_builds"] <= position', 'row["new_builds"] <= len(rows)')
review(94, "dev_records", "installation_detail", r"""
reason = failure_detail(reason)
if receipt_problem(row):
    status = "receipt " + row["receipt_status"]
    reason = f"{status} | {reason}" if live_plan is None and reason != "PASS" else status
...
known = (len(label) <= 80 and re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+){0,4}", label)
         and not re.search(CREDENTIAL_DETAIL, label))
if known and live_plan is not None:
    known = public_phase(phase, label, live_plan)
prefix = f"{label} | " if known else ""
return f"{prefix}{child_outcome(row)} | {reason}"
""", "reason = failure_detail(reason)", "pass")

# An unknown option can leave just its value in an invalid-choice error.
for option in ("--password", "--token", "--api-key", "--header"):
    check(re.search(credential_detail, option), "unrecognized credential option")
for option in ("--al", "--fun", "--ac", "--all", "--functional", "--acceptance"):
    check(not re.search(credential_detail, option), "lost smoke option error")
review(89, "kervlo", "error", r"""
options = [arg for arg in sys.argv[1:] if arg.startswith("-") and arg != "--"]
sensitive = any(len(arg) > 1024 or not arg.isprintable() or re.search(CREDENTIAL_DETAIL, arg)
                for arg in options)
unknown = any(arg.partition("=")[0] not in self._option_string_actions for arg in options)
fixed = count_diagnostic(self, message)
if fixed is not None:
    message = fixed
elif (sensitive or (unknown and not message.startswith("unrecognized arguments: "))
        or len(message) > 1024 or not message.isprintable() or "RUN_ID=" in message
        or re.search(CREDENTIAL_DETAIL, message)
        or (message.startswith("unrecognized arguments: ") and not re.fullmatch(
            r"unrecognized arguments: --(?:al|fun|ac)", message))):
    message = "invalid arguments (unsafe or oversized detail omitted)"
...
""", "sys.argv[1:]", "[]")
review(97, "test_verdicts", "check_denial_observations", """
...
legacy = plan["schema"] == 1
if legacy and not any("attempted" in item or "first_denial" in item for item in report["tests"]["cases"]):
    return
for row, entry in zip(report["tests"]["cases"], plan["cases"], strict=True):
    ...
    if (isinstance(report["tests"], UnmeteredReceipts) and "integrity_audits" not in report["tests"]
            and "first_denial" not in row):
        continue
    check_denial_reason(row, report["tests"])
    ...
""", 'legacy and not any("attempted" in item or "first_denial" in item for item in report["tests"]["cases"])', "legacy")
review(113, "test_verdicts", "saved_exclusions", """
...
if plan["schema"] == 1 and run["policy_exclusions"]:
    check_rejected_plan(run, report)
    excluded = set()
    rejected = True
if full and not rejected:
    ...
...
""", 'plan["schema"] == 1 and run["policy_exclusions"]', 'plan["schema"] == 1')

# A bounded child message can precede a signal. No trust flags, installation
# or top-level counts can be inferred from an unverified observation.
review(116, "test_install", "observe_confirmation", """
with contextlib.suppress(ValueError, TypeError):
    _, count = confirmation(stream, result, package)
    check_build_counts(count, count, limit)
    if not auxiliary or count > 0:
        result["unverified_reply"] = dict(completed=count, cleanup_claimed=True)
""", 'result["unverified_reply"] = dict(completed=count, cleanup_claimed=True)', 'result["cleanup_confirmed"] = True')
review(116, "test_verdicts", "check_child_receipt", """
...
if "unverified_reply" in row:
    reply = row["unverified_reply"]
    require(not accepted and row["child_started"] and "cleanup_confirmed" not in row
            and type(reply) is dict and reply.keys() == {"completed", "cleanup_claimed"}
            and reply["cleanup_claimed"] is True and type(reply["completed"]) is int
            and (not auxiliary or reply["completed"] > 0), "invalid unverified reply")
    check_saved_counts(run, dict(row, new_builds=reply["completed"], completed_builds=reply["completed"]), auxiliary)
...
""", 'not accepted and row["child_started"] and "cleanup_confirmed" not in row and type(reply) is dict and reply.keys() == {"completed", "cleanup_claimed"} and reply["cleanup_claimed"] is True and type(reply["completed"]) is int and (not auxiliary or reply["completed"] > 0)', "True")

# A positional conversion error need not contain the unknown option.
review(89, "kervlo", "error", """
options = [arg for arg in sys.argv[1:] if arg.startswith("-") and arg != "--"]
...
unknown = any(arg.partition("=")[0] not in self._option_string_actions for arg in options)
fixed = count_diagnostic(self, message)
if fixed is not None:
    message = fixed
elif (sensitive or (unknown and not message.startswith("unrecognized arguments: "))
        or len(message) > 1024 or not message.isprintable() or "RUN_ID=" in message
        or re.search(CREDENTIAL_DETAIL, message)
        or (message.startswith("unrecognized arguments: ") and not re.fullmatch(
            r"unrecognized arguments: --(?:al|fun|ac)", message))):
    message = "invalid arguments (unsafe or oversized detail omitted)"
...
""", 'arg.partition("=")[0] not in self._option_string_actions', 'False')
review(116, "test_verdicts", "check_saved_counts", """
require("unverified_reply" not in row or ("cleanup_confirmed" not in row and "build" not in row
        and row.get("receipt_status") != "PASS"), "conflicting receipt evidence")
...
""", '"unverified_reply" not in row', 'True')
review(97, "test_verdicts", "check_denial_targets", r"""
initial = {grant[0]: grant[1] for grant in grants}
current = loss["current"]
require(initial and len(initial) == len(grants) and loss["initial"] == initial
        and type(current) is dict and (current.keys() == initial.keys()
        or not current and loss["reason"] == "dedicated host permission lost"),
        "wrong denial scopes")
require(all(value is None or type(value) is str and (
    not value or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}", value))
    for value in current.values()), "invalid public denial targets")
""", 'current.keys() == initial.keys()', "True")
review(106, "dev_runs", "check_scope", """
...
diagnostics = [summary.get("runner_error"), summary.get("reason"),
               tests.get("runner_error"), *tests.get("runner_errors", [])]
for row in [*summary["results"], *auxiliary.values()]:
    ...
    diagnostics.append(row.get("runner_error"))
for diagnostic in diagnostics:
    ...
...
""", 'summary.get("runner_error")', "None")
review(117, "test_verdicts", "historical_view", """
plan, tests = run.get("tests", {}), report.get("tests", {})
if (plan.get("schema") == 2 and "generation" not in run
        and {"confirmed_exclusions", "confirmed_labels"}.isdisjoint(tests)):
    excluded = historical_exclusions(run)
    contracts = {entry[0] + "/" + entry[1]: saved_contract(entry, level)
                 for entry, level in zip(plan["cases"], plan["levels"], strict=True)
                 if entry[0] + "/" + entry[1] in excluded}
    labels = confirmed_labels(run, tests["cases"], excluded, contracts)
    tests = dict(tests, confirmed_exclusions=len(labels))
    report = dict(report, tests=tests)
if (plan.get("schema") == 2 and "generation" not in run
        and {"confirmed_labels", "evidence_error"}.isdisjoint(tests)
        and report["status"] in ("FAIL", "INTERRUPTED") and tests["policy_result"]["status"] == "FAIL"):
    auxiliary = tests["auxiliary_installs"]
    if (any("installed_provenance" not in row for row in report["results"] if row["status"] != "SKIPPED")
            or any("installed_provenance" not in auxiliary.get(name, {}) for name in plan["auxiliary"])):
        return EarlyIncomplete(report)
if (plan.get("schema") != 1 or "policy_source" in plan or "entrypoint" in run
        or any("attempted" in item for item in tests.get("cases", []))):
    return report
...
if "runner_errors" not in tests:
    require(all("receipt_status" not in item for item in [*rows, *auxiliary.values()])
            and {"primary_receipt", "auxiliary_receipt"}.isdisjoint(tests.get("integrity_audits", {})),
            "mixed receipt generations")
    ...
else:
    tests = dict(tests)
    if (tests["runner_errors"] == [] and tests["runner_error"] and tests["success"] is False
            and report["runner_error"] == tests["runner_error"] and report["status"] != "PASS"
            and all("available" not in tool for tool in tools)):
        tests["runner_errors"] = [tests["runner_error"]]
if tools and all("available" not in tool for tool in tools):
    converted = []
    for tool in tools:
        ref = tool["installation"]
        available = ref["build_id"] is not None
        fields = {"name", "reason", "installation"}
        if available:
            fields.update(("source", "patches"))
        require(tool.keys() == fields, "mixed tool generations")
        item = dict(tool, available=available)
        if available and tool["name"] in auxiliary:
            item["receipt"] = ref
        converted.append(item)
    tests["tools"] = converted
if all("available" not in tool for tool in tools):
    stopped_tool(plan, report, tests, auxiliary)
return dict(report, results=rows, tests=tests)
""", 'tool.keys() == fields', "True")
review(117, "dev_runs", "show", """
...
try:
    if not pair.legacy and state == "INDETERMINATE":
        ...
    else:
        ...
        if pair.legacy and state == "INDETERMINATE":
            view = historical_view(run, summary)
            legacy_pair(run, view, root.name)
            summary = view
            state = summary["status"]
except (ValueError, OSError, TypeError, KeyError, AttributeError, IndexError, OverflowError) as error:
    ...
...
""", "historical_view(run, summary)", "summary")
uses = [(module, method.name) for module, tree in modules.items()
        for method in ast.walk(tree) if isinstance(method, ast.FunctionDef) and calls_to(method, "historical_view")]
check(uses == [("dev_runs", "show")], "PR-R117 compatibility view outside history")

review(100, "kervlo", "count_diagnostic", """
detail = f"expected an integer from 1 to {MAX_JOBS}"
for action in parser._actions:
    if action.type is job_count and message == str(argparse.ArgumentError(action, detail)):
        return f"argument --{action.dest.replace('_', '-')}: {detail}"
return None
""", "message == str(argparse.ArgumentError(action, detail))", "message.endswith(detail)")
review(117, "test_verdicts", "early_terminal", """
require("post_audit" not in row, "mixed post-test generations")
status = row["status"]
if status is None:
    return row
active = row["phase"] in ("prerequisites", "execution") or (row["phase"] == "setup" and status != "NOT_RUN")
post = "NOT_RUN" if not active else "UNOBSERVED" if status in ("FAIL", "INTERRUPTED") else "PASS"
return dict(row, post_audit=post)
""", 'status in ("FAIL", "INTERRUPTED")', 'status == "FAIL"')
review(117, "test_verdicts", "historical_view", """
...
if "runner_errors" not in tests:
    ...
    require(all("available" not in tool for tool in tools), "mixed tool availability")
    cases = [early_terminal(row) for row in tests["cases"]]
    ...
    tests = UnmeteredReceipts(tests, cases=cases, auxiliary_installs=auxiliary,
                               runner_errors=early_errors(report, cases, error))
else:
    tests = dict(tests)
    ...
...
""", "early_terminal(row)", "row")
review(117, "test_verdicts", "stopped_tool", """
...
name, = pending
errors = tests["runner_errors"]
require(name == plan["tools"][len(tools)] and (report["interruption"] or any(
    error.startswith("tool preparation error: ") or error in (
        "unexpected tool preparation interruption", "interrupted during tool preparation", "cannot publish test event")
    for error in errors)) and all(row["status"] is None or row["phase"] == "selection" and
    row["reason"] in ("runner stopped", "interrupted before case") for row in tests["cases"]),
    "unproven early tool stop")
...
""", 'row["phase"] == "selection"', "True")
review(118, "dev_runs", "check_diagnostic_entries", """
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
""", 'wire(manifest.get("entries", {}).get(relative)) == wire(entries[path])', "True")
review(118, "dev_runs", "removal_plan", """
...
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    ...
    early = check_scope(pair, fd, entries, logs)
    if operation == "purge" and (logs or pair.legacy):
        check_diagnostic_entries(fd, entries, pair.legacy)
    scope = dict(root=inode(os.fstat(fd)), entries=entries, modes=modes)
    ...
...
""", "logs or pair.legacy", "logs")
review(118, "build_diagnostics", "diagnostic_result", """
entries = {}
def observe(relative, opened):
    stamp = signature(os.fstat(opened))
    require(entries.setdefault(relative, stamp) == stamp, "changed diagnostic entry")
...
""", 'entries.setdefault(relative, stamp) == stamp', "True")

review(46, "test_verdicts", "check_legacy_attempts", """
...
if "generation" in run or any("attempted" in row for row in terminal):
    ...
""", '"generation" in run', "False")
review(117, "test_verdicts", "early_errors", """
if error is None:
    return []
errors = [error]
if (error == "missing final installation audit" and report["runner_error"] != error
        and any(row["installation"].get("audit") == "recheck incomplete"
                or row["installation"].get("missing") == "installation passed without a verified receipt"
                for row in cases)):
    errors.append("stopped during installation")
if error != "unconfirmed case cleanup" and any(row.get("cleanup") is False for row in cases):
    errors.append("unconfirmed case cleanup")
return errors
""", 'row.get("cleanup") is False', "True")
review(103, "test_verdicts", "check_attachment_prefix", """
completed = meter.get("completed", 0)
require(type(completed) is int and 0 <= meter.get("attempts", 0) - completed <= 1, "invalid attachment prefix")
order = [row["package"] for row in report["results"] if row["package"] in attached]
installed = set(order[:completed])
require(available.keys() & attached <= installed, "tool outside attachment prefix")
for row in report["tests"]["cases"]:
    if row["package"] in attached:
        require(("audit" not in row["installation"]) == (row["package"] in installed),
                "contradictory attachment history")
""", "order[:completed]", "order")
review(103, "test_verdicts", "check_partial_audits", """
...
bounds["attachment"] = len(used & attached), len(attached)
check_attachment_prefix(report, attached, meters.get("attachment", {}), available)
...
""", 'check_attachment_prefix(report, attached, meters.get("attachment", {}), available)', "pass")
review(118, "dev_runs", "check_diagnostic_entries", """
if "diagnostics/host.json" in entries:
    require(not legacy, "unverified legacy host diagnostics")
    check_host_entries(record(fd, "complete.json"), entries)
...
""", 'check_host_entries(record(fd, "complete.json"), entries)', "pass")
unknown_pattern, = [node.value for node in ast.walk(function("kervlo", "error"))
                    if isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and node.value.startswith("unrecognized arguments: --")]
for option in ("--al", "--fun", "--ac", "-pGreenRiver", "-uLocal", "--secret", "--ac\n"):
    check(bool(re.fullmatch(unknown_pattern, "unrecognized arguments: " + option))
          == (option in {"--al", "--fun", "--ac"}), "PR-R89 unknown argument boundary")

review(119, "dev_records", "history_logs", """
...
tests = report.get("tests")
if not isinstance(tests, dict):
    return
yield "tests/events.jsonl"
for row in rows(tests.get("cases")):
    ...
auxiliary = tests.get("auxiliary_installs")
if type(auxiliary) is dict:
    ...
""", "not isinstance(tests, dict)", "type(tests) is not dict")
review(103, "test_verdicts", "check_audit_stops", """
tools = tests["tools"]
early = any(isinstance(tool, UnreturnedTool) for tool in tools)
meter = meters.get("auxiliary", {})
if not early:
    require(meter.get("attempts", 0) - meter.get("completed", 0) == stopped_audits,
            "missing auxiliary audit outcome")
    if "interrupted_at" in meter:
        require(any(tool.get("interrupted_at") == "audit" for tool in tools),
                "missing interrupted auxiliary audit")
if "interrupted_at" in meters.get("after", {}):
    require(stopped_after or isinstance(tests, UnmeteredReceipts) or any(
        row["status"] is None for row in tests["cases"]), "missing interrupted post-test audit")
""", 'meter.get("attempts", 0) - meter.get("completed", 0) == stopped_audits', "True")
review(103, "test_verdicts", "check_tool_receipt", """
...
if item is not None and tool["reason"] == "tool preparation interrupted":
    if item.get("receipt_status") == "PASS":
        require("receipt" in tool, "missing retained auxiliary receipt")
    if item.get("receipt_status") == "INTERRUPTED":
        require(tool.get("interrupted_at") == "receipt", "missing auxiliary receipt interruption")
...
""", 'require("receipt" in tool, "missing retained auxiliary receipt")', "pass")
review(103, "test_verdicts", "check_partial_audits", """
...
require(meters.keys() <= bounds.keys(), "unexpected audit phase")
check_audit_stops(tests, meters, stopped_audits, stopped_after)
for phase, (minimum, maximum) in bounds.items():
    ...
""", "check_audit_stops(tests, meters, stopped_audits, stopped_after)", "pass")

review(120, "dev_smoke", "supported_python", r"""
match = re.fullmatch(r"3\.([1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:(?:a|b|rc)[0-9]+)?\+?", version)
return match is not None and int(match[1]) >= 11
""", "int(match[1]) >= 11", "True")
version_rule, = [
    node for node in ast.walk(function("dev_smoke", "supported_python"))
    if isinstance(node, ast.Call) and ast.unparse(node.func) == "re.fullmatch"]
for word, expected in (("3.10.18", False), ("3.11.0", True), ("3.15.0rc1", True),
                       ("3.15.3+", True), ("3.15.0a2+", True), ("3.11.00", False),
                       ("3.11.0..", False), ("3.11.0.4", False), ("3.11.0+..", False),
                       ("3.9.0", False), ("3.11.x", False), ("4.11.0", False)):
    parsed = re.fullmatch(ast.literal_eval(version_rule.args[0]), word)
    check((parsed is not None and int(parsed[1]) >= 11) == expected, "PR-R120 version boundary")
review(120, "dev_smoke", "validate_smoke", """
arch = smoke["host"]["arch"]
require(set(smoke) == {"version", "started_ns", "finished_ns", "frame_received", "candidate", "host", "python", "python_version", "request", "effective",
                       "zip_sha256", "zip_verified", "frame_verified", "copy_verified", "cleaned", "rechecked",
                       "calls", "failure", "groups", "checker", "recovered", "elapsed_ms", "status", "checks_passed"}
        and set(smoke["host"]) == {"os", "arch"}
        and supported_python(smoke["python_version"])
        and all(type(smoke[k]) is bool for k in ("zip_verified", "frame_received", "frame_verified", "copy_verified", "cleaned",
                                                  "rechecked", "recovered"))
        and (smoke["zip_sha256"] is None or valid_digest(smoke["zip_sha256"])), "invalid smoke fields")
...
""", 'supported_python(smoke["python_version"])', "True")
review(117, "test_verdicts", "historical_view", """
...
if "runner_errors" not in tests:
    ...
    children = [*rows, *auxiliary.values()]
    early = all("cleanup_confirmed" not in item for item in children)
    metered = "integrity_audits" in tests
    require(metered or early, "missing audits on a later journal")
    ...
else:
    ...
...
""", 'all("cleanup_confirmed" not in item for item in children)', "True")
review(89, "dev_records", "failure_detail", """
if not isinstance(text, str):
    return "Failure detail omitted (invalid type)"
...
""", "not isinstance(text, str)", "False")

review(117, "test_verdicts", "historical_view", """
...
if "runner_errors" not in tests:
    ...
    single_count = not metered and not any("completed_builds" in item for item in children)
    if single_count and tests["runner_error"]:
        cases = [dict(row, installation=UnrecordedReference())
                 if row["status"] is None and "installation" not in row else row for row in cases]
    def result(item):
        ...
        if "build" in item:
            ...
        elif single_count and item["status"] == "PASS":
            require("new_builds" not in item and item.get("runner_error"), "unproven early receipt failure")
            saved.update(new_builds=None, completed_builds=None)
        return saved
    ...
else:
    ...
...
""", 'single_count and tests["runner_error"]', "True")
review(103, "test_verdicts", "journal_tools", """
registry = report.get("registry")
if registry is None or registry == identity_hash(CASES):
    return {"meson-ninja": ("ninja",)}
if type(registry) is dict and identity_hash(registry) == identity_hash(registry_identity()):
    return {name: fixture.tools for name, fixture in FIXTURES.items() if fixture.tools}
return None
""", '{"meson-ninja": ("ninja",)}', '{}')
review(103, "test_verdicts", "check_case_transitions", """
...
required = journal_tools(report)
halted = preparation_stopped(report)
for row in tests["cases"]:
    ...
    require(type(row["tools"]) is dict, "invalid case tools")
    if required is not None:
        require(row["tools"].keys() == set(required.get(row["fixture"], ())), "wrong historical case tools")
    ...
""", 'row["tools"].keys() == set(required.get(row["fixture"], ()))', 'row["tools"].keys() <= helpers')
review(94, "test_verdicts", "check_dispatch", """
...
for row in [*report["results"], *ordered]:
    ...
    if row.get("receipt_status") == "INTERRUPTED":
        require(unexpected or report["interruption"], "missing receipt interruption")
    ...
""", 'unexpected or report["interruption"]', 'error or report["interruption"]')

review(17, "test_verdicts", "historical_view", """
...
if (plan.get("schema") == 2 and "generation" not in run
        and {"confirmed_labels", "evidence_error"}.isdisjoint(tests)
        and report["status"] in ("FAIL", "INTERRUPTED") and tests["policy_result"]["status"] == "FAIL"):
    auxiliary = tests["auxiliary_installs"]
    if (any("installed_provenance" not in row for row in report["results"] if row["status"] != "SKIPPED")
            or any("installed_provenance" not in auxiliary.get(name, {}) for name in plan["auxiliary"])):
        return EarlyIncomplete(report)
...
""", '{"confirmed_labels", "evidence_error"}.isdisjoint(tests)', "True")
review(103, "test_verdicts", "check_saved_receipts", """
...
if plan["schema"] == 2 and "evidence_error" not in tests and not isinstance(report, EarlyIncomplete):
    check_complete_denials(run, report)
    success = True
...
""", 'not isinstance(report, EarlyIncomplete)', "True")

# These are different from the PR-R controls and from external source copies.
freeze_controls = []


def freeze_case(number, module, method, pattern, before, after):
    tree = deepcopy(function(module, method))
    label = f"R{number:02d} {module}.{method}"
    check(suite(normalized(tree), pattern), label)
    substitute(tree, before, after)
    changed, = ast.parse(ast.unparse(tree), feature_version=(3, 11)).body
    check(not suite(normalized(changed), pattern), label + " accepted mutation")
    freeze_controls.append(label)


freeze_case(34, "kervlo", "arguments", """
...
smoke = actions.add_parser("smoke", allow_abbrev=False, help="check a clean local Linux candidate offline")
smoke.set_defaults(names=[])
verify = actions.add_parser("verify", allow_abbrev=False, help="verify the full standard local Linux plan")
verify.set_defaults(level="acceptance", names=[])
supplied = []
class ExecutionOption(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if self.dest == "progress" and namespace.progress not in (None, values):
            parser.error("conflicting --progress values")
        supplied.append(self.dest)
        setattr(namespace, self.dest, True if self.nargs == 0 else values)
mode = verify.add_mutually_exclusive_group()
mode.add_argument("--with-smoke", action="count", default=0,
                  help="require built-in Linux smoke before installation and retain both roots")
mode.add_argument("--clean-on-success", action="store_true", help="remove the routine environment after success")
for execution in (build, verify):
    ...
    execution.add_argument("--progress", metavar="{compact,full,raw}", type=progress_mode, action=ExecutionOption,
                           help="choose compact status, full filtered history or raw live install output on stderr "
                                "(default: raw when stdout and stderr are both TTYs, compact otherwise)")
    ...
...
args = parser.parse_args()
if args.command == "dev":
    ...
    if args.action == "verify" and args.with_smoke > 1:
        verify.error("specify --with-smoke only once")
    ...
...
""", "args.with_smoke > 1", "False")
freeze_case(30, "kervlo", "main", """
...
if command == "dev" and args.action == "build":
    # A rejected selector must never reach account or system policy lookup.
    require(not os.path.isfile(os.environ.get("HOME", "")), "invalid build home")
if command == "dev":
    args.loaded = LOADED
    if args.action == "smoke" or getattr(args, "with_smoke", False):
        args.candidate = Candidate(ROOT, args, stop.check, report_warning)
        args.engine = args.candidate.engine
        stop.check()
    else:
        args.engine = engine_digests(ROOT)
    require("lib/kervlo.py" in LOADED, "unmeasured developer entry point")
    require(LOADED and all(args.engine.get(name) == stamp for name, stamp in LOADED.items()),
            "loaded engine changed, start a new run")
    if args.action == "smoke":
        result = standalone(args.candidate)
        stop.check()
        return result
...
""", 'not os.path.isfile(os.environ.get("HOME", ""))', "True")
freeze_case(29, "dev_candidate", "recheck", """
require(self.object_store() == self.objects, "Git object store changed")
require(self.tree_id() == self.tree and self.inventory() == self.items, "pinned tree changed")
self.check_source(self.root, checkout=True)
if compare is None:
    self.check_engine()
else:
    compare()
    require(os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "") == self.request, "LLVM request changed")
...
""", "self.tree_id() == self.tree", "True")
freeze_case(29, "dev_candidate", "recheck", r"""
...
require(self.git("rev-parse", "--verify", "HEAD^{commit}") == self.head.encode() + b"\n",
        "HEAD changed during verification")
self.check_time()
""", r'self.git("rev-parse", "--verify", "HEAD^{commit}") == self.head.encode() + b"\n"', "True")
freeze_case(29, "dev_candidate", "inventory", """
...
items = listing(self.git("ls-tree", "-r", "-z", "-l", self.head), len(self.head))
index = self.git("ls-files", "--stage", "-v", "-z")
...
require(index == expected, "index differs from pinned tree or hides entries")
return items
""", "index == expected", "True")
freeze_case(29, "dev_candidate", "extract", """
...
with zipfile.ZipFile(io.BytesIO(raw)) as archive:
    names = archive.namelist()
    require(archive.comment == self.head.encode() and len(names) == len(expected)
            and set(names) == expected, "ZIP identity or inventory mismatch")
    ...
    for item in archive.infolist():
        ...
        with tempfile.NamedTemporaryFile(dir=root.parent) as target:
            with archive.open(item) as source:
                blob(source, size, oid, self.check_time, target)
            target.flush()
            os.fchmod(target.fileno(), 0o700 if wanted == "100755" else 0o600)
            staged = os.fstat(target.fileno())
            require(staged.st_nlink == 1 and staged.st_size == size
                    and os.path.samestat(staged, os.lstat(target.name)), "ZIP staging file changed")
            self.check_time()
            os.link(target.name, root / name, follow_symlinks=False)
        published = (root / name).lstat()
        require(os.path.samestat(staged, published) and published.st_nlink == 1, "ZIP entry replaced")
self.check_source(root)
""", "blob(source, size, oid, self.check_time, target)", "pass")
freeze_case(40, "dev_smoke", "observe", """
...
if index == 2:
    ...
    try:
        ...
        llvm = packages[-1]
        ...
        if "extra_target" not in llvm["options"]:
            return dict(error="TARGET_MISSING")
        extra = llvm["options"]["extra_target"]
        if type(extra) is not str:
            return dict(error="TARGET_TYPE")
        if extra not in TARGETS:
            return dict(error="TARGET_INVALID")
        ...
    except KeyError:
        return dict(error="FIELD_MISSING")
    except (TypeError, IndexError):
        return dict(error="FIELD_TYPE")
...
""", 'llvm["options"]["extra_target"]', 'llvm["options"].get("extra_target", "")')
freeze_case(40, "dev_smoke", "matches", """
...
if index == 2:
    ...
    return all(facts[k] for k in flags) and facts["extra_target"] == extra
...
""", 'facts["extra_target"] == extra', "True")
# PR-R38 also checks the return, so run R40 first to preserve its target diagnostic.
review(38, "dev_smoke", "matches", """
...
if index == 2:
    ...
    require(proc["stdout"]["length"] >= minimum_plan_bytes(facts, arch), "impossible plan length")
    return all(facts[k] for k in flags) and facts["extra_target"] == extra
...
""", "minimum_plan_bytes(facts, arch)", "100")
freeze_case(32, "dev_smoke", "observe", r"""
...
expected = diagnostic(index, arch, argv).encode()
lines = err.splitlines()
if index == 3:
    return dict(diagnostic=err == expected + b"\n")
usage = lines[:-1]
matched = bool(usage and lines[-1] == expected and err.endswith(b"\n")
               and sum(b": error:" in line for line in lines) == 1
               and usage[0].startswith(b"usage: kervlo ")
               and all(line.startswith(b" ") for line in usage[1:])
               and all(re.fullmatch(rb"[ -~]+", line) for line in usage)
               and usage_matches(index, usage)
               and err == usage_bytes(index, sys.version.split()[0]) + expected + b"\n")
return dict(diagnostic=matched)
""", "lines[-1] == expected", "True")
freeze_case(31, "dev_smoke", "validate_calls", """
require(type(calls) is list and len(calls) == 8, "incomplete smoke checks")
stopped = False
for index, item in enumerate(calls, 1):
    proc = item["process"]
    expected = row(index, proc, item["facts"], extra, arch, version)
    ...
    require(identity_hash(item) == identity_hash(expected), "inconsistent smoke result")
return [all(item["result"] == "PASS" for item in calls if item["group"] == group) for group in (1, 2, 3)]
""", "len(calls) == 8", "True")
freeze_case(31, "dev_smoke", "accept_frame", """
...
require(proc.control.eof and magic == b"N061" and HEADER.size + size == len(data) <= FRAME, "invalid frame")
value = decode(data[HEADER.size:])
calls = value["calls"]
groups = validate_calls(calls, candidate.effective, candidate.host["arch"], sys.version.split()[0])
...
code = 0 if all(groups) else 1
...
require(identity_hash(value) == identity_hash(expected), "invalid checker response")
return calls, code
""", "identity_hash(value) == identity_hash(expected)", "True")
freeze_case(41, "dev_smoke", "row", """
...
return dict(index=index, group=group, argv=argv, expected=expected, timeout_ms=60000,
            process=process, facts=facts, result=result)
""", "return dict(index=index, group=group, argv=argv, expected=expected, timeout_ms=60000,"
     "process=process, facts=facts, result=result)", 'return dict(excerpt="x" * 4097)')
freeze_case(42, "dev_process", "drain", """
while True:
    ...
    if child.poll() is not None:
        if has_children():
            self.reason = "RESIDUAL"
            return
        if not selector.get_map():
            self.reason = None if time.monotonic() < deadline else "TIMEOUT"
            return
    ...
""", "has_children()", "False")
freeze_case(42, "dev_process", "recover", """
for sig in (signal.SIGTERM, signal.SIGKILL):
    end = time.monotonic() + 5
    ...
    while has_children():
        ...
        for pid in child_ids():
            require(pid > 1, "unknown child")
            state = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            ...
        ...
    ...
return False
""", "os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)", "None")
freeze_case(22, "dev_engine", "run_engine", """
...
with contextlib.ExitStack() as stack:
    ...
    with new_run(home, args.action, candidate) as pair, contextlib.ExitStack() as diagnostic_dirs:
        ...
        with command_state:
            stack.enter_context(interpreter_warnings(forward=command_state.interpreter_warning))
            if candidate:
                command_state.publication_authority = publication_authority
                command_state.boundary = boundary
                command_state.begin_smoke(candidate)
                boundary()
            ...
        return command_state.code
""", "command_state.begin_smoke(candidate)", "pass")
freeze_case(37, "dev_records", "begin_smoke", """
self.phase = "smoke"
self.smoke = execute(candidate)
validate_smoke(self.smoke)
self.smoke_hash = fingerprint(dict(self.pair.marker, smoke=self.smoke))
if self.smoke["status"] == "PASS":
    self.phase = "handoff"
else:
    self.reason = "N06 " + self.smoke["failure"]
self.validate()
self.first = self.create_log(smoke_segment(self.smoke, self.smoke_hash))
require(self.phase == "handoff", "Linux smoke failed")
""", 'self.phase == "handoff"', "True")
freeze_case(37, "dev_records", "create_log", """
require(0 < len(data) <= 16 << 20, "invalid verification log length")
with exclusive_file(self.fd, "verify.log") as stream:
    require(stream.write(data) == len(data), "short verification log")
    stream.flush()
    file_info(self.fd, "verify.log", stream)
    stamp = inode(os.fstat(stream.fileno()))
prefix = dict(digest(data), inode=stamp)
check_log(self.fd, prefix, exact=True)
return prefix
""", "check_log(self.fd, prefix, exact=True)", "pass")
freeze_case(37, "dev_records", "close_log", """
...
if not self.integrated:
    self.prefix = self.create_log(data)
    return
self.confirm_first()
first = smoke_segment(self.smoke, self.smoke_hash)
require(len(first) + len(data) <= 16 << 20, "verification log too large")
...
with os.fdopen(os.open("verify.log", flags, dir_fd=self.fd), "ab") as stream:
    ...
    self.confirm_first()
    require(stream.write(data) == len(data), "short log suffix")
    stream.flush()
self.prefix = dict(digest(first + data), inode=self.first["inode"])
check_log(self.fd, self.first)
check_log(self.fd, self.prefix, exact=True)
""", "digest(first + data)", "digest(data)")
freeze_case(28, "dev_smoke", "fingerprint", """
return identity_hash({key: value[key] for key in ("verification_mode", "run_id", "generation", "smoke")})
""", '("verification_mode", "run_id", "generation", "smoke")', '("verification_mode", "smoke")')
freeze_case(25, "test_verdicts", "verify_identity", """
...
fields = {"verification_mode", "smoke_sha256"}
if fields.intersection(run) or fields.intersection(report):
    require(version == 2 and run["kind"] == "verify"
            and run["verification_mode"] == report["verification_mode"] == "with_smoke"
            and matches(ID, run["smoke_sha256"]) and run["smoke_sha256"] == report["smoke_sha256"],
            "Mixed integrated verification inputs")
...
""", 'run["smoke_sha256"] == report["smoke_sha256"]', "True")
freeze_case(39, "dev_records", "validate_stages", """
...
if code == 0:
    require(completion["reason"] is None and engine == stage(0, True)
            and (kind == "build" or reader == stage(0, True)), "incomplete success")
else:
    ...
    if engine["status"] == "NOT_RUN":
        ...
    elif engine["code"] == 0:
        require((kind == "verify" and phase == "reader" and (reader["code"] != 0 or code == 130))
                or (phase == "completion" and (kind == "build" or reader == stage(0, True) or
                                               code == 130 and reader == stage(None, False))),
                "invalid post-engine failure")
    else:
        ...
""", 'phase == "completion"', "True")
freeze_case(38, "dev_runs", "check_initial_only", """
activity = complete["installs"]
require(complete["summary_attempted"] is False and activity["recovered"] is True
        and complete["engine"] == dict(status="NO_RETURN", code=None)
        and complete["reader"] == dict(status="NOT_RUN", code=None)
        and complete["failed_phase"] == "engine" and complete["code"] in (1, 130),
        "unproven single original")
...
""", 'complete["summary_attempted"] is False', "True")
check(len(freeze_controls) == 22, "missing integrated source controls")
check(suite(modules["kervlo"], """
...
LOADED = globals().get("LOADED", {})
if sys.argv[1:2] == ["dev"] or (sys.argv[1:2] == ["install"] and "KERVLO_DEV_SOCKET" in os.environ):
    ...
    if __name__ == "__main__" and not LOADED:
        try:
            EngineLoader(__name__, __file__).exec_module(sys.modules[__name__])
        except (ImportError, OSError, SyntaxError, ValueError):
            sys.exit("kervlo: cannot load developer entry point")
        sys.exit("kervlo: developer entry point returned")
    sys.meta_path.insert(sys.meta_path.index(machinery.PathFinder), EngineFinder)
...
"""), "R30 load measured sources for all developer execution modes")
check(suite(normalized(function("dev_smoke", "checker")), """
...
for index, (_, argv, _) in enumerate(PROBES, 1):
    env = dict(ENV, HOME=str(home), KERVLO_PYTHON=sys.executable)
    if index == 2:
        env["KERVLO_LLVM_EXTRA_TARGET"] = extra
    ...
    try:
        process.run([str(root / "bin/kervlo"), *argv], root, env,
                    min(time.monotonic() + 60, deadline), lambda: None)
        if process.started:
            facts = observe(index, process, arch, argv)
    except Exception:
        ...
    ...
...
"""), "R30 fixed launcher and LLVM environment")
check(suite(normalized(function("dev_engine", "run_engine")), """
...
candidate = getattr(args, "candidate", None)
if candidate:
    request.policy.permissions.pin_authority()
def boundary():
    if candidate:
        candidate.recheck(compare)
        if command_state.first and not command_state.prefix:
            command_state.confirm_first()
        require(args.prepared_target == candidate.effective and options["llvm_extra_target"] == candidate.request,
                "LLVM inputs changed")
        standard_plan(dict(tests=selection, host=host, requested_names=args.names, policy_exclusions=exclusions), plan)
        authorize()
        ...
        candidate.check_idle()
        stop.check()
...
"""), "R22 revalidate original source, plan, permissions and worker state")
check(suite(normalized(function("dev_records", "finish")), """
if self.phase in ("smoke", "handoff"):
    self.reason = self.reason or ("handoff failed" if self.phase == "handoff" else "smoke unavailable")
elif error is not None:
    ...
elif self.engine is not None and self.engine != 0:
    ...
elif self.verify:
    try:
        self.review()
    except (Exception, KeyboardInterrupt) as failure:
        ...
...
"""), "R39 preserve early failures and keep the reader behind the engine")
check(all(sum(isinstance(node, ast.Call) and ast.unparse(node.func) == call for node in ast.walk(function(module, method))) == 1
          for module, method, call in (("dev_engine", "run_engine", "new_run"),
                                       ("dev_engine", "run_engine", "command_state.begin_smoke"),
                                       ("dev_engine", "run_engine", "extended"),
                                       ("dev_records", "review", "report_local"),
                                       ("dev_smoke", "inspect_copy", "proc.run"))), "R22 single invocation boundaries")
print("Issue #29 v1.4:", len(freeze_controls), "paired AST controls")


def sequence(module, name, *tokens):
    text = ast.unparse(function(module, name))
    for token in tokens:
        position = text.find(token)
        check(position >= 0, f"{module}.{name} missing or out of order: {token}")
        text = text[position + len(token):]


# Wait status uses eight exit bits. Linux and Darwin have different
# signal ceilings, independent of the host inspecting a saved report.
review(94, "test_verdicts", "child_code_in_range", """
return -(31 if system == "Darwin" else 64) <= code <= 255
""", "255", "256")
review(94, "dev_records", "child_outcome", """
...
if completion == "normal_exit" and type(code) is int and child_code_in_range(code):
    return f"child signal {-code}" if code < 0 else f"child exit {code}"
...
""", "child_code_in_range(code)", "True")
review(99, "dev_runs", "check_removal_root", """
info = os.fstat(fd)
require(info.st_uid == UID and stat.S_IMODE(info.st_mode) == 0o700, "unsafe run root permissions")
return info
""", "0o700", "0o500")
sequence("dev_runs", "inventory", "check_removal_root(fd)", "visit(fd, '')")
review(103, "test_verdicts", "history_case_status", """
...
if row["status"] == "PASS":
    require(row["phase"] == "execution" and row["post_audit"] == "PASS" and row["cleanup"] is True
            and row["reason"] is None and row["first_denial"] is None, "inconsistent historical pass")
...
""", 'row["post_audit"] == "PASS"', "True")
review(103, "test_verdicts", "history_resolved", """
...
error, errors = tests["runner_error"], tests["runner_errors"]
require(type(errors) is list and all(type(detail) is str and detail for detail in errors)
        and len(set(errors)) == len(errors) and (not error or report["runner_error"])
        and error == (errors[0] if errors else None)
        and tests["success"] is (not error and tests["passed"] == tests["planned"] > 0),
        "inconsistent test success")
...
""", 'tests["passed"] == tests["planned"] > 0', 'tests["passed"] > 0')
sequence("test_runner", "summary", "'passed': passed", "'success': not self.error and passed == len(cases) > 0")
sequence("test_runner", "run_case", "status = 'PASS'", "post_audit = 'PASS'", "post_audit = 'FAIL'",
         "status, reason = ('FAIL'", "'post_audit': post_audit")
sequence("test_verdicts", "history_resolved", "check_install_totals(run, report)", "check_saved_receipts(run, report)",
         "check_counts(")
sequence("test_verdicts", "check_saved_receipts", "installations(", "check_audits(", "historical=True",
         "check_tool_receipt(tool, auxiliary)", "if not tool['available']:", "tool['installation'] == reference",
         "check_tool_inputs(tool, item)", "check_case_transitions(report, available, helpers)",
         "check_saved_installation(row, installed[row['package']])")
sequence("test_verdicts", "check_saved_installation", "row['installation'] == dict(build_id=build_id",
         "version=version", "prefix=item['prefix']")
sequence("test_verdicts", "check_report_activity", "if 'tests' not in run:", "history_level(run, report)",
         "history_resolved(run, report)", "not stopped and history_resolved(", "if 'tests' not in run:",
         "history_level(run, report)", "saved_exclusions(")
review(107, "test_verdicts", "failed_selection", """
tests = report["tests"]
return (tests["schema"] == 2 and report["status"] in ("FAIL", "INTERRUPTED")
        and type(tests.get("evidence_error")) is str and bool(tests["evidence_error"])
        and tests["policy_result"]["status"] == "FAIL" and integer(tests["policy_result"]["excluded"], 0)
        and integer(tests["confirmed_exclusions"], 0) and "confirmed_labels" not in tests)
""", 'integer(tests["confirmed_exclusions"], 0)', "True")
review(107, "test_verdicts", "saved_exclusions", """
...
excluded = exclusions(plan["policy"]) if full else set()
rejected = False
if failed_selection(report):
    excluded = set()
    rejected = run.get("kind", "build") == "build"
    if rejected:
        check_rejected_plan(run, report)
...
""", "failed_selection(report)", "False")
sequence("dev_engine", "report_model", "['confirmed_exclusions'] = 0", "excluded = set()", "verify_plan(",
         "excluded = scope.excluded", "['confirmed_labels']", "['evidence_error']", "excluded, False)")
review(108, "dev_runs", "defer_retirement_interrupts", """
previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
stack.callback(signal.pthread_sigmask, signal.SIG_SETMASK, previous)
""", "signal.SIG_BLOCK", "signal.SIG_UNBLOCK")
sequence("dev_runs", "remove_tree", "if not prefix and child == ('run.json' if legacy else ROLE)",
         "set(os.listdir(fd)) == {child}", "check_removal_root(fd)", "defer_retirement_interrupts(",
         "os.unlink(child", "with contextlib.ExitStack() as local:", "inode(check_removal_root(fd))",
         "descend(fd, '')", "os.rmdir(name")

# Follow the checked values through their production and consumption sites.
check(suite(normalized(function("dev_records", "track")), """
require(self.created[path] is None, "writer registration conflict")
self.created[path] = inode(os.fstat(stream.fileno()))
"""), "PR-R21 confirm only the pending handle")
check(suite(normalized(function("dev_records", "log_index")), """
...
for relative, expected in created.items():
    require(type(expected) is list and len(expected) == 2 and all(type(n) is int for n in expected),
            "unconfirmed evidence writer")
    try:
        stamps[relative] = present(fd, relative, expected)
    except (OSError, ValueError) as error:
        if guide is None:
            raise
        guide[relative] = damage_status(error)
require(len(stamps) == len(created), "missing or unsafe evidence")
return identity_hash(stamps)
"""), "PR-R21/R26 incomplete or unbound writer index")
check(suite(normalized(function("test_verdicts", "saved_exclusions")), """
level = history_level(run, report)
...
if level != "acceptance":
    return set(), set()
verify_identity(run, report)
...
return labels, set()
"""), "PR-R22 history level before classification")
check(suite(normalized(function("test_verdicts", "verify_identity")), """
...
check_label_paths(run)
check_label_paths(report, allow_summary=version == 2)
...
"""), "PR-R23 check both evidence documents")
check(suite(normalized(function("dev_records", "append_warning")), """
stamp = check_log(self.fd, self.prefix, exact=True)
...
with os.fdopen(os.open("verify.log", flags, dir_fd=self.fd), "ab") as stream:
    file_info(self.fd, "verify.log", stream)
    current = os.fstat(stream.fileno())
    self.pair.validate(logs_only=True)
    require(os.path.samestat(stamp, current) and current.st_size == stamp.st_size
            and current.st_ctime_ns == stamp.st_ctime_ns, "log replaced")
    stream.write(("Warning: " + message + "\\n").encode())
"""), "PR-R24 independent warning destination")
check(suite(normalized(function("dev_runs", "recheck")), """
...
require(plan["scopes"].keys() <= {RUNS, LOGS} and (RUNS in plan["scopes"] or logs_only_purge(pair, plan)),
        "unknown recovery scope")
...
for path, fd in ((pair.environment, pair.env_fd), (pair.logs, pair.fd)):
    if fd is None:
        require(not lookup(path), "unexpected run entry")
    elif path.parent.name in plan["scopes"]:
        ...
        require(inode(os.fstat(fd)) == scope["root"] and all(wire(scope["entries"].get(k)) == wire(v)
                for k, v in current.items()), "unverified removal remainder")
"""), "PR-R25 verify inventory and prior cleanup")
check(suite(normalized(function("dev_records", "failure_lines")), """
...
first = "verify.log" if phase == "reader" or reader_hint else findings[0][1] if findings else "summary.txt"
if guide and guide.get("summary.txt") == "not created" and guide.get("verify.log") == "verified":
    first = "verify.log"
for name in dict.fromkeys((first, "summary.txt")):
    status = log_status(fd, name, guide)
    if status == "not created":
        continue
    label = log_label(name)
    if label is None:
        yield "Log name withheld (" + status + ")"
    else:
        yield ("See " + label) if status == "verified" else (label + " " + status)
"""), "PR-R26 require positive verification for hints")
sequence("dev_runs", "apply", "remove_tree(", "pair if path == pair.environment and (not pair.legacy) else None",
         "pair.env_fd = None", "pair.anchors.pop(pair.environment, None)", "checkpoint()")
sequence("dev_runs", "removal_plan", "if logs and pair.env_fd is None:", "pair.cleaned()", "clean_binding(", "plan_binding(")
sequence("dev_records", "validate_result", "check_outputs(", "eligible", "installation_logs(", "created.keys() <= eligible",
         "log_index(", "guide.update(dict.fromkeys(created, 'verified'))", "guide['complete.json'] = 'verified'")
sequence("dev_records", "log_status", "if guide is None:", "present(fd, name, UNBOUND)", "return guide.get(")
sequence("test_runner", "selection", "'policy_source': 'system' if self.path == SYSTEM_POLICY else 'user'")
sequence("kervlo_policy", "main", "add_mutually_exclusive_group()", "'--install'", "'--output'",
         "if args.install:", "install_policy(raw)", "else:", "os.open(out, flags,")
sequence("kervlo_policy", "install_policy", "not system_policy_present()", "account_directory(path, create=True)",
         "publish_policy(", "read_policy(", "not system_policy_present()")
sequence("kervlo_policy", "publish_policy", "os.O_EXCL", "os.O_NOFOLLOW", "os.fsync(",
         "not system_policy_present()", "os.link(", "os.unlink(")
sequence("kervlo", "arguments", "commands.add_parser('dev', allow_abbrev=False", "actions.add_parser('build', allow_abbrev=False",
         "'--all'", "add_mutually_exclusive_group", "('functional', 'acceptance')", "'--' + level",
         "actions.add_parser('verify', allow_abbrev=False", "'--clean-on-success'", "operations.add_parser(operation, allow_abbrev=False",
         "parser.parse_args()", "args.all and args.names")
sequence("kervlo", "main", "arguments()", "host_platform()", "doctor(host, [], overrides, candidate=getattr(args, 'candidate', None))", "Policy.load()", "prepare(", "run_engine(")
sequence("dev_engine", "run_engine", "if request is None:", "snapshot(root, recipes.index, plan)",
         "recipes.index.recheck()", "source_fingerprint = identity_hash(inputs)", "new_run(",
         "if request is not None:", "initial['tests'] = selection", "if request is not None:", "tests = extended(")
sequence("test_install", "prepare", "resolve(", "selected =", "test_plan(", "for name in tests.tools",
         "if name not in primary", "snapshot(", "request.compare(")
sequence("test_verdicts", "history_level", "check_registry(run, report)", "return level", "copied_inputs(run, report)")
sequence("test_verdicts", "verify_identity", "check_registry(run, report)", "copied_inputs(run, report)")
sequence("dev_records", "validate_result", "check_registry(", "copied_inputs(run, summary)", "check_run_binding(")
sequence("dev_records", "finish", "self.publication_state(key)", "publication_detail(self.publication_failure)",
         "self.close_log()", "self.commit(code)")
sequence("dev_runs", "show", "level = 'unknown mode=with_smoke'", "publication_detail(", "tests = None", "history_verdict(")
sequence("test_install", "snapshot", "index.source_inputs(nodes)", "engine_digests(root, candidate=index.candidate)")
sequence("dev_engine", "run_engine", "execution_digest(", "request.selection()", "execution_digest(", "new_run(",
         "initial['tests'] = selection",
         "'run.json'", "'results.jsonl'", "attempt(", "extended(", "finalize_run(")
sequence("dev_engine", "extended", "name not in plan", "name not in prepared", "attempt(", "audited(", "audited(",
         "run_tests(")
sequence("dev_engine", "install_child", "channel.fileno()", "check_paths(active=bool(active))",
         "authorize()", "validate()", "stop.check()", "Popen(")
sequence("kervlo", "update_packages", "store.locked(True)", "builder.execute(", "apply_selection(", "child.confirm(")
sequence("test_install", "confirmation", "stream.message()", "ref(", "return (build, count)")
sequence("test_install", "receipt", "confirmation(", "store.locked(False)", "verify=True", "fields = dict(", "return (fields,")
sequence("test_install", "read_installation", "store.locked(False)", "request.audit(", "store.active()",
         "build in store.profile(", "Installation(")
sequence("test_runner", "run_tests", "dispatch(", "journal.reconcile(")
sequence("test_install", "prepare", "test_plan(", "policy.watch(tests)", "Request(policy, tests")
sequence("test_runner", "watch", "self.permissions = Permissions(plan, self)")
sequence("dev_engine", "run_engine", "request.policy.check")
sequence("test_runner", "check", "self.load()", "history.observe(current, phase, now)", "return (current, now)")
sequence("test_runner", "observe", "self.pending.items()", "intersect_permissions(", "self.block(")
sequence("test_runner", "dispatch", "permissions = policy.permissions", "prepare_tools(", "for ordinal, case in enumerate(plan.cases, 1)", "run_case(", "permissions.pending.pop(")
sequence("test_runner", "prepare_tools", "for name in plan.tools", "if name in primary", "installed.get(name)",
         "permissions.authorize(", "install_aux(name, authorize, result)")
sequence("test_runner", "run_case", "recheck()", "permissions.authorize(", "workspace(", "execute(",
         "runtime.close()", "recheck()", "journal.log(", "'terminal'")
sequence("test_runtime", "start", "self.checkpoint(force=True)", "subprocess.Popen(", "start_new_session=True")
sequence("test_probes_terminal", "socket_length", "os.fsencode(path)", "104 if system == 'Darwin' else 108")
sequence("test_runtime", "close", "reversed(self.callbacks)", "release(child)", "guard(not failures")
sequence("test_runner", "summary", "for case in plan.cases", "['planned'] += 1", "rows.get(",
         "'unresolved'", "passed == len(cases) > 0")

# Remove each critical expression from an AST copy, then repeat the same predicate.
def contains(tree, expression):
    expected = ast.dump(ast.parse(expression, mode="eval").body)
    return any(ast.dump(n) == expected for n in ast.walk(tree) if isinstance(n, ast.expr))


sequence("test_native", "debugger", "process_audit_required=True", "if not rt.attempted:", "abort=abort", "attempt_step=begin",
         "while child.poll() is None:", "rt.checkpoint()", "child.returncode == 0")
sequence("test_runner", "run_case", "def before_use", "validate()", "return permissions.authorize", "before_use, stop")
sequence("test_runner", "bind_equipment", "runtime.authorize()", "equipment_file(path, name)", "runtime.authorize()",
         "os.O_EXCL", "runtime.inputs[dest]", "return freeze(bound)")
sequence("dev_engine", "run_engine", "evidence.check_files()", "evidence.append('run.json'",
         "evidence.append('results.jsonl'", "validate_run, storage", "validate_run()", "finalize_run(")
sequence("test_runtime", "authorize", "self.recheck(self.remaining())", "self.boundary()", "self.remaining()", "check_expiry()")
sequence("dev_engine", "attempt", "InstallLog(stream)", "install_child(", "log.flush()", "evidence.seal(")
sequence("test_probes", "repo_help", "run_launcher(", "run_launcher(")
sequence("test_probes_transfer", "repo_init", "run_launcher(")
sequence("test_runtime", "start", "subprocess.Popen(", "before_spawn()", "self.checkpoint(force=True)",
         "self.remaining()", "self.check_expiry()", "parent.send(")
sequence("test_install", "child_channel", "yield child", "child.incomplete(progress)")
sequence("dev_engine", "attempt", "if result['child_started']:", "if result['status'] == 'PASS' and", "not result.get('runner_error')",
         "with measured(", "receipt(", "receipt_status='PASS'", "except KeyboardInterrupt:",
         "result['receipt_status'] = 'INTERRUPTED'", "if stop.signal is None:", "result['receipt_status'] = 'FAIL'",
         "elif result['status'] != 'PASS':", "failed_counts(")
sequence("dev_engine", "describe_report", "receipt_problem(result)", "installation_detail(result,",
         "receipt_problem(item)", "installation_detail(item,")
sequence("dev_engine", "measured", "if stop.signal is not None:", "totals['interrupted_at'] = location",
         "stop.check()", "audit_checkpoint('start')", "audit_checkpoint('completion')")
sequence("test_runner", "run_case", "elif journal.error:", "elif not installation:", "in permissions.blocked:",
         "required managed tool not installed", "phase = 'integrity'", "phase = 'authorization'",
         "phase = 'setup'", "phase = 'prerequisites'", "phase = 'execution'", "post_audit = 'FAIL'",
         "journal.fail('post-test integrity check failed')", "journal.fail('unconfirmed case cleanup')")
sequence("dev_engine", "attempt", "len(request.auxiliary)", "len(stop.command.initial['planned_builds'])",
         "new_builds=None", "receipt(", "check_build_counts(", "failed_counts(")
sequence("rust_tools", "rust_toolchain", "check_rust_versions(cargo_version, rust_version)", "return RustToolchain(")
sequence("kervlo", "update_packages", "builder.preflight(", "builder.execute(", "progress.common('store_revalidation')")
sequence("kervlo", "preflight", "self.progress.common('worker_preflight')", "self.progress.common('path_preflight')",
         "self.progress.common('cache_setup')")
sequence("kervlo", "install", "self.progress.step('source_acquisition'", "self.progress.step('scratch_setup'",
         "self.build(", "self.progress.step('scratch_cleanup')")
sequence("kervlo", "build", "self.progress.step('source_preparation'", "self.progress.step('worker_setup'",
         "self.run_stage(", "self.progress.step('staging_validation')", "self.progress.step('staging_audit')",
         "self.progress.step('publication')", "self.store.publish(")
sequence("test_runner", "run_case", "phase = 'setup'", "runtime = Runtime(", "phase = 'prerequisites'",
         "bind_equipment(", "phase = 'execution'", "execute(runtime,", "'attempted': runtime is not None and runtime.attempted")
sequence("test_runner", "bind_equipment", "INPUT_FILES.get(runtime.fixture", "runtime.attempt()", "equipment_file(")
sequence("kervlo", "execute", "self.progress.new_builds += 1", "self.install(build,", "raise",
         "self.progress.completed.append(build)")
sequence("test_runner", "emit", "self.inspect_files()", "self.events.write(", "self.stamp = current")
sequence("dev_engine", "run_engine", "journal.inspect_files()", "extended(", "validate_run()", "finalize_run(")
sequence("test_install", "compare_inputs", "index.source_inputs(())", "engine_digests(root, candidate=candidate)",
         "sha256(index.read(Path(path))).hexdigest() == digest")
for kind, expressions in {
    "Request": ("compare_inputs(root, self.inputs, candidate=self.candidate)",),
    "Child": ("if self.inputs is None:", "snapshot(self.root, Catalog(self.root), self.nodes)",
              "identity_hash(current) == self.digest", "self.inputs = current", "compare_inputs(self.root, self.inputs)",
              "check_loaded_engine(self.loaded, self.inputs['engine'])"),
}.items():
    cls, = (n for n in modules["test_install"].body if isinstance(n, ast.ClassDef) and n.name == kind)
    method, = (n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "compare")
    remaining = ast.unparse(method)
    for expression in expressions:
        check(expression in remaining, "missing fingerprint gate " + expression)
        remaining = remaining.split(expression, 1)[1]

sequence("test_runner", "run_tests", "with child_directory(", "os.dup(original)", "handles.callback(os.close, fd)",
         "journals.append(journal)", "dispatch(", "journal.reconcile(plan)")
sequence("test_runtime", "workspace", "opened_directory(child", "os.fstat(handle)", "yield",
         "check_workspace(", "usage(fd, cleaning=True)", "check_workspace(", "shutil.rmtree(")
sequence("test_probes_transfer", "ssh_config", "required(rt, 'key')", "rt.pin_file(config", "rt.pin_file(wrapper")
sequence("test_probes_transfer", "git_remote", "ssh_config(", "count(marker)", "str(negative)", "count(wrong_marker)")
sequence("test_probes_terminal", "mc", "rt.pin_file(identity", "rt.pin_file(directory / 'known_hosts'")
sequence("test_runtime", "host", "'gpg' in self.equipment", "checked_tool_digest(", "self.pinned[path]", "return path")
sequence("test_runtime", "start", "self.home.parent.resolve(strict=True)", "'GIT_CEILING_DIRECTORIES': str(ceiling)",
         "subprocess.Popen(")
sequence("test_probes_transfer", "git_remote", "GIT_SSH_COMMAND=shlex.quote(str(wrapper))",
         "env['GIT_SSH_COMMAND'] = shlex.quote(str(negative))")
sequence("test_probes_transfer", "repo_init", "for directory in (client, manifest)", "'--git-dir', directory",
         "'--is-bare-repository'", "args = [git, '--git-dir', directory]", "verify(client, ref)", "verify(checkout, ref)")
sequence("test_probes_transfer", "git_remote", "https_helper(rt, env)", "'clone'", "'fetch'")
sequence("test_probes_transfer", "https_helper", "git-remote-https", "os.access(path, os.X_OK)",
         "digest(target)", "env['PATH'] = str(path.parent)", "rt.record(")
for owner in ("test_runner", "test_verdicts"):
    check(any(isinstance(node, ast.ImportFrom) and node.module == "test_contracts"
              and any(alias.name == "INPUT_FILES" and alias.asname is None for alias in node.names)
              for node in modules[owner].body), "unshared prerequisite bindings")
inputs = ast.literal_eval(assignment("test_contracts", "INPUT_FILES"))
check(inputs == {"git-ssh": ("key", "known_hosts", "wrong_hosts"), "mc-sftp": ("key", "known_hosts"),
                 "ssh-sftp": ("key",), "repo-verified-init": ("release_keys",), "wget-https": ("ca", "wrong_ca"),
                 "cmake-https": ("ca",), "git-https": ("ca",), "curl-https": ("ca",)}
      and all(contracts[key][3] == "transfer" for key in inputs), "unexpected equipment bindings")
sequence("test_runtime", "pin_file", "self.anchors[parent] = directory(", "self.inputs[path] = None",
         "os.open(path", "self.inputs[path] = os.fstat(")
sequence("test_probes_terminal", "confirm_server", "self.verify_socket()", "self.rt.cleanup_run if cleaning",
         "'display-message'", "'#{pid}'", "self.verify_socket()", "self.process.pid", "self.rejected = True")
sequence("test_probes_terminal", "call", "self.confirm_server(cleaning)", "run([*self.argv")
sequence("test_probes_terminal", "__init__", "verify_tmux_directory(root, stamp)", "lookup(self.socket) is None",
         "self.process = rt.spawn(", "rt.defer(self.close, label=", "tmux {label} server", "self.ready()")
sequence("store", "lookup", "os.stat(path.name, dir_fd=fd, follow_symlinks=False)", "except FileNotFoundError:", "return None")
sequence("store", "opened_directory", "os.O_DIRECTORY | os.O_NOFOLLOW", "os.path.samestat(info, opened)", "yield fd")
sequence("test_probes_terminal", "tmux", "target.confirm_server()", "rt.pty(")
check(ast.unparse(function("test_probes_terminal", "confirm_server")).count("self.rejected =") == 1,
      "do not reject before the read-only ownership verdict")
sequence("test_install", "child_channel", "Child(channel, root, single, loaded)", "child.compare()", "yield child", "child.incomplete(progress)")
sequence("kervlo", "check_inputs", "self.test_child.compare()", "self.test_child.integrity_failed = True", "raise")
sequence("dev_engine", "attempt", "failed_counts(", "if result['integrity_failed']:", "add_runner_error(")
sequence("test_runtime", "_pty", "self.authorize()", "os.write(master, reply)")
sequence("dev_engine", "publish_reports", "os.link(", "remove_own_file(", "validate()", "for name, writer in published",
         "regular_file(fd, name, os.fstat(writer.fileno()))", "expected = files[name]", "reader.read(", "checkpoint()")
sequence("test_probes_terminal", "tmux", "verify_tmux_directory(root, stamp)", "root.rmdir()",
         "rt.defer(remove, label='tmux socket directory')", "rt.record(socket_directory=root",
         "control = Server(rt, root, stamp, 'control', env)",
         "rt.defer(lambda: control.query(cleaning=True), label='tmux control session')",
         "target = Server(rt, root, stamp, 'target', env)")
sequence("test_probes_terminal", "verify_socket", "verify_tmux_directory(self.root, self.stamp)",
         "self.socket.lstat()", "stat.S_ISSOCK(info.st_mode)", "info.st_uid == os.getuid()", "info.st_nlink == 1",
         "os.path.samestat(info, self.identity)", "self.process.poll() is None", "socket_path=self.socket", "device=info.st_dev",
         "inode=info.st_ino", "expected_server=self.process.pid", "self.identity = info")
sequence("test_probes_terminal", "confirm_server", "raise Unsafe(", "verified_socket=self.socket",
         "owned_server=self.process.pid")
sequence("test_runtime", "_pty", "pty.openpty()", "terminal=os.ttyname(slave)", "self.foreground(")
sequence("test_native", "consumer", "remote_basename=env['REMOTE']", "def confirm_unlink()",
         "remote_cleanup_unconfirmed=True", "rt.defer(confirm_unlink, label='SFTP file')", "rt.run([program]")
sequence("test_probes_transfer", "loopback", "rt.defer(confirm_shutdown, label='HTTP listener')", "worker.start()")
sequence("test_runtime", "defer", "self.callbacks.append((label, callback))")
sequence("test_runtime", "close", "for label, cleanup in reversed(self.callbacks):", "cleanup()",
         "failures.append(cleanup_failure(label, error))", "failures.append(cleanup_failure('child process', error))",
         "failures.append(cleanup_failure('descendants', error))", "guard(not failures,")
sequence("test_runner", "run_tests", "for name in plan.targets", "os.dup(package_fd)", "journal.directories[name] = held",
         "journals.append(journal)", "dispatch(")
sequence("test_runner", "log", "self.validate_directories()", "self.directories[package]", "exclusive_file(", "stream.write(data)", "file_info(")
sequence("test_runner", "check_log", "self.validate_directories()", "self.directories[package]", "regular_file(")
sequence("kervlo", "build", "inspect_build(", "self.store.publish(")
sequence("kervlo", "verify_builds", "store.record(", "inspect_build(")
def absent_list_safe(branch):
    for index, statement in enumerate(branch.body):
        if isinstance(statement, ast.If) and ast.unparse(statement.test) == "not present":
            return ast.unparse(statement.body) == "return 0" and index > 0
        if any(isinstance(n, ast.Name) and n.id == "store" for n in ast.walk(statement)):
            return False
    return False


listing, = (n for n in ast.walk(function("kervlo", "operate"))
            if isinstance(n, ast.If) and ast.unparse(n.test) == "command == 'list'")
check(absent_list_safe(listing), "unguarded store lookup")
for read in ("store.active()", "store.builds()", "store.record(build)"):
    altered = deepcopy(listing)
    rows, = (n for n in altered.body if isinstance(n, ast.For) and ast.unparse(n.iter) == "recipes.items()")
    rows.body.extend(ast.parse(read).body)
    check(not absent_list_safe(altered), "unlocked read during TSV output")


sequence("kervlo", "operate", "recipes.items()", "if not present:", "return 0", "store.active()", "store.builds()")
sequence("kervlo", "spawn", "start_new_session=True", "os.WNOWAIT", "drain_worker(child)", "child.pid not in live_sessions()",
         "child.wait(", "confirm_group_exit(child.pid)", "child.pid not in live_sessions()", "store.reject()", "with contextlib.suppress(OSError, ValueError):", "print(",
         "CalledProcessError(child.returncode, command)")
sequence("dev_engine", "stop_child", "while time.monotonic()", "if child.poll() is None:", "os.killpg(")
sequence("kervlo", "confirm_group_exit", "os.killpg(group, 0)", "except ProcessLookupError:", "return")
shutdown = function("dev_engine", "stop_child")
signals = [n for n in ast.walk(shutdown) if isinstance(n, ast.Call) and ast.unparse(n.func) == "os.killpg"]
check(len(signals) == 1 and any(isinstance(n, ast.If) and ast.unparse(n.test) == "child.poll() is None"
      and not n.orelse and signals[0] in ast.walk(n) for n in shutdown.body), "reaped group signal")
sequence("kervlo", "drain_worker", "signal.SIGTERM", "signal.SIGKILL", "worker_state(child)", "os.killpg(",
         "worker_state(child)", "raise RuntimeError")
sequence("kervlo", "build", "detect_resources(", "parallelism(", "stage_settings(step.name, settings)",
         "KERVLO_JOBS=", "stage=step.name", "self.provenance(", "self.run_stage(")
sequence("dev_engine", "measured", "AUDIT_METER.set(", "yield", "audit_checkpoint('completion')",
         "totals['completed'] += 1", "AUDIT_METER.reset(")
sequence("dev_engine", "extended", "with measured(audits, stop, phase)", "read_installation(", "report['integrity_audits']")
sequence("test_runtime", "start", "socket.socketpair()", "pass_fds=(peer.fileno(),)", "peer.close()",
         "for expected in (b'R', b'')", "parent.recv(2)")
child_source = ast.literal_eval(assignment("test_runtime", "_CHILD"))
for expression in ("resource.getrlimit(resource.RLIMIT_FSIZE)",
                   "limit if hard == resource.RLIM_INFINITY else min(hard, limit)",
                   "hard if soft == resource.RLIM_INFINITY else min(soft, hard)",
                   "resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))",
                   "os.set_inheritable(ready, False)", "os.write(ready, b'E')"):
    child = ast.parse(child_source)
    check(contains(child, expression), expression)
    altered = deepcopy(child)
    substitute(altered, expression, "False")
    check(not contains(ast.parse(ast.unparse(altered)), expression), "embedded mutation survived")
sequence("test_native", "consumer", "rt.run([config, '--libs'])", "report ==", "'--vernum'", "flags += [search, library_flag]")
sequence("test_probes_terminal", "terminal_env", "get('term', 'xterm')", "re.fullmatch(pattern, term)",
         "terminal_entry(rt, term, wide)", "if not wide:", "return {'TERM': term, **extra}", "get('locale'",
         "env = {'LANG': name, 'LC_CTYPE': name, 'TERM': term}", "return {**env, **extra}")
observer_tree = ast.parse(ast.literal_eval(assignment("test_probes_transfer", "VERIFY_OBSERVER")))
for expression in ("os.path.samefile(provider, git)", "hashlib.sha256(payload + signature).hexdigest()",
                   "subprocess.run([gpg, *args], input=payload)", "os.getppid() != parent"):
    check(contains(observer_tree, expression), "missing verification observer check")
    altered = deepcopy(observer_tree)
    substitute(altered, expression, "False")
    check(not contains(ast.parse(ast.unparse(altered)), expression), "embedded mutation survived")
sequence("test_probes_transfer", "repo_init", "expected = verify(client, ref)", "run_launcher(",
         "verified_release(", "verify(checkout, ref) == expected", "'HEAD'")
sequence("audit", "inspection_command", "audit_checkpoint('tool wait')", "child.communicate(", "finally:",
         "child.poll() is None", "child.kill()", "child.wait(")
sequence("test_runtime", "start", "while not selector.select(", "if not cleanup:", "self.checkpoint()", "self.check_expiry()")
sequence("audit", "inspect", "try:", "self.inspect_files(", "self.artifacts(", "except CommonError", "raise AuditFailure(")
sequence("kervlo", "preflight", "if pending:", "check_worker_support()", "for build in pending:")
sequence("kervlo", "doctor", "check_worker_support()", "requirements(")
sequence("kervlo", "abort_pinned_worker", "if child.returncode is not None:", "return", "os.getpgid(",
         "os.killpg(", "child.wait(")
sequence("kervlo", "abort_pinned_worker", "os.waitid(", "os.WNOWAIT", "child.poll() is not None",
         "return", "os.getpgid(", "os.killpg(")
search_list = ast.literal_eval(assignment("test_probes_terminal", "TERMINFO_DIRS")).encode()
check(search_list == b"/usr/share/terminfo:/lib/terminfo:/etc/terminfo", "system database order")
needle = rb"(?<![ -~])" + re.escape(search_list) + b"\0"
for boundary in (b"", b"header\0", b"code\xc3"):
    for prefix in (b"", b"/opt", b"/other:", b"x"):
        sample = boundary + prefix + search_list + b"\0tail"
        check(bool(re.search(needle, sample)) == (not prefix), "database list start boundary")
check(not re.search(needle, b"\0" + search_list + b":/other\0"), "database list end boundary")
sequence("audit", "llvm_outputs", "commands = list(exports['bin'])", "commands.append('lldb-server')",
         "for command in commands:", "target = artifact(", "'executable'")

# Native acceptance regressions. Inspect the controllers and the literal
# debug source only. Never import a probe or run a tool under test.
sequence("test_probes", "cmake", "answer=42", "lookup(report) is None", "'--no-tests=error'",
         "'--output-junit', report", "check_ctest_report(report)", "ctest=1", "rt.command('cpack')",
         "'ZIP'", "archive.testzip() is None")
sequence("test_probes", "check_ctest_report", "evidence_bytes(", "not in data", "ET.fromstring(",
         "suite.tag", "case = suite[0]", "case.tag", "case.findtext(")
sequence("test_native", "debugger", "process_image(rt.system, pid)", "server_candidate(rt, selection[1]) != selection",
         "if rt.system == 'Linux':", "child = attach_target(rt, target, pid)", "process_image(rt.system, pid)",
         "process_image(rt.system, child.pid) == target", "process attach --pid", "process_audit_required=True",
         "scope_error", "path == candidate", "stages=stages", "detach not confirmed", "child.returncode == 0")
sequence("test_native", "attach_target", "if rt.system == 'Linux':", "'/proc/sys/kernel/yama/ptrace_scope'",
         "if scope == b'1':", "debugger_pid > 1", "args.append(str(debugger_pid))", "child = rt.spawn(args)",
         "rt.observe(child.pid)", "'ready'", "rt.checkpoint()")
debug = ast.literal_eval(assignment("test_native_sources", "DEBUG"))
check([debug.splitlines()[n-1].strip() for n in (7, 8, 11)] ==
      ["value=next_value(value);", "return value;", "int result=callee(7);"], "LLDB launch line drift")
check("PR_SET_PTRACER_ANY" not in debug and debug.count("prctl(") == 2
      and "errno || pid<=1 || pid>INT_MAX || *end" in debug
      and "prctl(PR_SET_PTRACER,pid,0L,0L,0L)" in debug
      and debug.index("if (argc==3) allow_debugger(argv[2]);") < debug.index("if (argc>1) wait_point();")
      < debug.index("argc==3 && prctl(PR_SET_PTRACER,0L,0L,0L,0L)"),
      "grant a single debugger PID only during the dedicated Linux attach target's wait")
debugger = function("test_native", "debugger")
scripts = [n for n in ast.walk(debugger) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
           and n.targets[0].id == "actions"]
labels = [n for n in ast.walk(debugger) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
          and n.targets[0].id == "stages"]
check([len(n.value.elts) + 1 for n in scripts] == [len(ast.literal_eval(n.value)) for n in labels] == [5, 12],
      "label every LLDB prompt and exit")

sequence("test_probes_terminal", "mc", "rt.command('mcedit')", "b'Save file'", "step_timeout=20",
         "MC editor bytes differ", "editor_bytes=", "rt.command('mc')", "b'contents', quit_key",
         "b'RenMov', quit_key", "step_timeout=20", "help='contents'")
sequence("test_probes_transfer", "wget", "'wget-warc'", "'plain'", "'--no-warc-compression'", "'packed'",
         "'--warc-file=' + stem", "archive=stem", "gzip.open(", "warc(data)", "seen.isdisjoint(ids)")
sequence("test_runtime", "start", "'TMPDIR': str(self.tmp)", "if work_tmp:", "directory == self.work",
         "directory in self.anchors", "values['TMPDIR'] = '.'", "self.checkpoint(force=True)", "subprocess.Popen(")
sequence("test_runtime", "run", "self._run(", "stage=stage", "work_tmp=work_tmp")
sequence("test_runtime", "_run", "stage_label(stage)", "self.foreground(", "work_tmp=work_tmp",
         "child.returncode in codes", "command_failure(", "failure_kind=failure", "check(failure is None")
sequence("test_runtime", "pty", "TerminalProgress(", "self._pty(", "progress.check_time()",
         "progress.record_step(True)", "except (Exception, KeyboardInterrupt):", "progress.record_step(False)")
sequence("test_runtime", "_pty", "self.checkpoint()", "progress.check_time()", "data.find(marker, search_from)",
         "stage_start = search_from = checked_end", "self.authorize()", "progress.check_time()", "os.write(master, reply)",
         "progress.record_step(True)", "step = next(pending, None)")
sequence("test_runtime", "record_step", "pty_stage=", "completed=completed", "last_completed=", "stage_seconds=")

# Only the WARC invocation can request the pinned working directory as TMPDIR.
requests = [(name, node.value) for name, module in modules.items() if name != "test_runtime"
            for node in ast.walk(module) if isinstance(node, ast.keyword) and node.arg == "work_tmp"]
check(len(requests) == 1 and requests[0][0] == "test_probes_transfer"
      and ast.unparse(requests[0][1]) == "archive is not None", "unexpected short TMPDIR selection")
short_tmp, = (n for n in function("test_runtime", "start").body
              if isinstance(n, ast.If) and ast.unparse(n.test) == "work_tmp")
check(suite(short_tmp, """
guard(directory == self.work and directory in self.anchors, "unverified temporary working directory")
values["TMPDIR"] = "."
"""), "keep short temporary files inside the case")
suffix = b"/wgetXXXXXX\0"
check(len(ast.literal_eval(short_tmp.body[-1].value).encode()) + len(suffix) <= 100 < 94 + len(suffix),
      "WARC must fit even with a 94-byte absolute TMPDIR")

# The only nonliteral command diagnostic is selected from a fixed table.
classifier = function("test_runtime", "command_failure")
table, = (ast.literal_eval(n.iter) for n in classifier.body if isinstance(n, ast.For))
check(all(isinstance(marker, bytes) and re.fullmatch("[a-z-]+", kind) for marker, kind in table)
      and (b"Could not open temporary WARC", "warc-temporary-file") in table
      and {ast.unparse(n.value) for n in ast.walk(classifier) if isinstance(n, ast.Return)}
      == {"'signal'", "'unexpected-success'", "category", "'nonzero-exit'"},
      "command diagnostics must never return arbitrary stderr")

controls = [
    ("test_probes", "cmake", "lookup(report) is None"),
    ("test_probes", "cmake", "check_ctest_report(report)"),
    ("test_probes", "check_ctest_report", "evidence_bytes(path, 64 << 10)"),
    ("test_probes", "check_ctest_report", r'b"<!" not in data and b"\0" not in data'),
    ("test_probes", "check_ctest_report", 'suite.get("tests") == "1"'),
    ("test_probes", "check_ctest_report", 'len(suite) == 1'),
    ("test_probes", "check_ctest_report", 'all(suite.get(key) == "0" for key in ("failures", "disabled", "skipped"))'),
    ("test_probes", "check_ctest_report", 'suite.get("errors", "0") == "0"'),
    ("test_probes", "check_ctest_report", 'case.get("name") == "value"'),
    ("test_probes", "check_ctest_report", 'case.get("status") == "run"'),
    ("test_probes", "check_ctest_report", 'child.tag in ("properties", "system-out") and len(child) == 0'),
    ("test_probes", "check_ctest_report", 'len(case.findall("system-out")) == 1'),
    ("test_probes", "check_ctest_report", 'case.findtext("system-out").strip() == "42"'),
    ("test_native", "attach_target", 'scope == b"1"'),
    ("test_native", "attach_target", 'type(debugger_pid) is int and debugger_pid > 1'),
    ("test_native", "attach_target", 'args.append(str(debugger_pid))'),
    ("test_native", "debugger", 'attach_target(rt, target, pid)'),
    ("test_native", "debugger", 'inferior == child.pid and child.poll() is None'),
    ("test_native", "debugger", 'check(path == candidate, "unexpected debug server")'),
    ("test_native", "debugger", 'line.lstrip().startswith(b"error:")'),
    ("test_probes_terminal", "mc", r'source.read_bytes() == b"XKervloData\n"'),
    ("test_probes_terminal", "mc", '(b"contents", quit_key)'),
    ("test_probes_terminal", "mc", '(b"RenMov", quit_key)'),
    ("test_probes_transfer", "wget", 'seen.isdisjoint(ids)'),
    ("test_probes_transfer", "loopback", 'archive is not None'),
    ("test_runtime", "start", "directory == self.work and directory in self.anchors"),
    ("test_runtime", "_run", 'None if child.returncode in codes else command_failure(child.returncode, err)'),
    ("test_runtime", "_run", 'failure is None'),
    ("test_runtime", "check_time", 'time.monotonic() - self.started < self.timeout'),
    ("test_runtime", "pty", 'progress.record_step(False)'),
    ("test_runtime", "_pty", 'data.find(marker, search_from)'),
    ("test_runtime", "_pty", 'step is None and failure is None'),
    ("audit", "llvm_outputs", "self.os == 'Darwin' and lookup(image / 'bin/lldb-server') is not None"),
    ("audit", "llvm_outputs", "commands.append('lldb-server')"),
    ("audit", "artifacts", "self.binary_types.get(target) != 'executable'"),
    ("kervlo", "spawn", "deferred and exited and child.returncode"),
    ("kervlo", "spawn", "WorkerInterrupted(child.returncode)"),
    ("kervlo", "spawn", "WorkerInterrupted(status)"),
    ("test_native", "consumer", "rb'(?<![ -~])' + re.escape(search.encode()) + b'\\0'"),
    ("test_native", "consumer", "check(re.search(report, archive), 'wrong terminfo search order')"),
    ("test_probes_terminal", "terminal_env", "{'TERM': term, **extra}"),
    ("test_probes_terminal", "terminal_env", "{'LANG': name, 'LC_CTYPE': name, 'TERM': term}"),
    ("test_probes_terminal", "entry_capabilities", "int.from_bytes(data[numeric:numeric + width], 'little', signed=True) <= 0"),
    ("test_probes_terminal", "entry_capabilities", "5 if wide else 10"),
    ("test_runner", "observe", "self.block(key, str(error), phase, now, current)"),
    ("test_runner", "block", "key not in self.first"),
    ("test_runner", "block", "grant.target if grant else None"),
    ("test_runner", "block", "{g.scope: g.target for g in case[4]}"),
    ("kervlo", "spawn", "child.pid not in live_sessions()"),
    ("kervlo", "live_sessions", "sessions.add(os.getsid(pid))"),
    ("kervlo", "check_worker_support", "os.getsid(0) in live_sessions()"),
    ("kervlo", "spawn", "not isinstance(error, ChildProcessError)"),
    ("kervlo", "spawn", "child.returncode and (exited or (child.returncode > 0 and not deferred))"),
    ("kervlo", "abort_pinned_worker", "action == signal.SIGTERM and child.poll() is not None"),
    ("test_native", "consumer", "config.resolve(strict=True) == config == rt.prefix / 'bin/curl-config'"),
    ("test_probes_terminal", "entry_capabilities", "not 0 <= offset < size"),
    ("kervlo", "spawn", "abort_pinned_worker(child)"),
    ("kervlo", "abort_pinned_worker", "os.getpgid(child.pid) != child.pid"),
    ("kervlo", "check_worker_support", "list(process_snapshot())"),
    ("kervlo", "spawn", "contextlib.suppress(OSError, ValueError)"),
    ("audit", "inspection_command", "child.communicate(timeout=0.2)"),
    ("audit", "inspection_command", "audit_checkpoint('tool wait')"),
    ("test_probes_transfer", "verified_release", "(device, inode, digest_seen) != (repo.st_dev, repo.st_ino, expected)"),
    ("test_probes_transfer", "verified_release", "event['argv'][0] != str(observer)"),
    ("test_probes_transfer", "verified_release", "event['child_id'] != child or event['pid'] != child_pid"),
    ("test_probes_transfer", "verified_release", "order in (required, required + ['atexit'])"),
    ("test_runtime", "evidence_bytes", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK"),
    ("test_probes_terminal", "terminal_entry", "TERMINFO_DIRS.split(':')"),
    ("test_probes_transfer", "repo_init", "verify(checkout, ref) == expected"),
    ("test_native", "consumer", """report == f'-L{lib} -lcurl\\n'.encode()"""),
    ("test_native", "consumer", """rt.run([config, '--vernum']).stdout == b'081800\\n'"""),
    ("test_native", "consumer", "terminal_env(rt, wide=fixture == 'ncurses-wide', consumer=True)"),
    ("test_probes_terminal", "terminal_env", "rt.equipment.get('term', 'xterm')"),
    ("test_probes", "ninja", "build((['one','two','final'],['two','one','final']), b'AB')"),
    ("test_probes", "ninja", "build(([],), b'AB')"),
    ("test_probes", "ninja", "build((['one','final'],), b'XB')"),
    ("test_probes", "ninja", "observed in expected and (rt.work / 'final').read_bytes() == body"),
    ("test_probes", "ninja", "rt.record(steps=observed)"),
    ("source", "stream_digest", "audit_checkpoint('hash', len(chunk))"),
    ("store", "walk", "audit_checkpoint('walk')"),
    ("dev_engine", "extended", "stop.check()"),
    ("test_runner", "run_case", "verify(installation, boundary)"),
    ("test_runtime", "start", "expected == b'' and response == b'E'"),
    ("test_runtime", "start", "Mismatch('test program exec failed')"),
    ("test_runtime", "start", "guard(response == expected, 'launcher setup or protocol failed')"),
    ("recipe", "validate_inputs", "source.get('kind') != 'file' or not source.get('patches')"),
    ("recipe", "validate_inputs", "python_launcher(name, config['build'].get('profile', 'default'))"),
    ("engine", "python_launcher", "system == 'files' and registered in ('python-app', 'python-launcher') and (profile is None or profile == registered)"),
    ("host_tools", "capture_runtime", "python_launcher(name, package['config']['build']['profile'])"),
    ("audit", "inspect_files", "python['launcher'] == python_launcher(self.package)"),
    ("build_diagnostics", "step", "self.identity.setdefault('stages', []).append(stage_settings(stage, settings))"),
    ("kervlo", "build", "stage_settings(step.name, settings)"),
    ("kervlo", "worker_state", "parent != os.getpid() or group != child.pid"),
    ("kervlo", "drain_worker", "worker_state(child) == (True, False)"),
    ("kervlo", "spawn", "store.reject()"),
    ("kervlo", "inspect_build", "artifact_contract(audit.package, declared, audit.os, audit.arch, audit.policy.llvm)"),
    ("kervlo", "inspect_build", "audit.inspect(image, forbidden_build_roots(store), declared, contract, diagnostics=diagnostics)"),
    ("audit", "inspect", "self.artifacts(image, contract)"),
    ("audit", "artifacts", "confined(path, image)"),
    ("audit", "artifacts", "checked(target, stat.S_ISREG)"),
    ("audit", "artifacts", "target.parent == image / 'lib'"),
    ("audit", "artifacts", "self.binary_types.get(target) == 'library'"),
    ("audit", "artifacts", "info.st_size > 68 and stream.read(8) == b'!<arch>\\n'"),
    ("audit", "artifacts", "relative in contract['optional'] and lookup(path) is None"),
    ("audit", "artifacts", "info.st_mode & 0o100 and os.access(path, os.X_OK)"),
    ("test_policy", "account_policy_path", "sys.platform == 'linux' and UID == os.geteuid() != 0"),
    ("test_policy", "account_policy_path", "pwd.getpwuid(UID).pw_dir"),
    ("test_policy", "system_policy_present", "info.st_uid == 0"),
    ("test_policy", "system_policy_present", "lookup(SYSTEM_POLICY) is not None"),
    ("test_policy", "account_directory", "os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW"),
    ("test_policy", "account_directory", "info.st_uid in owners and not info.st_mode & 0o7022"),
    ("test_policy", "account_directory", "stat.S_IMODE(info.st_mode) == 0o700"),
    ("test_policy", "read_policy", "expected.st_uid == owner"),
    ("test_policy", "read_policy", "expected.st_nlink == 1"),
    ("test_policy", "read_policy", "stat.S_IMODE(expected.st_mode) == 0o600"),
    ("test_policy", "read_policy", "latest.st_ctime_ns == info.st_ctime_ns"),
    ("kervlo_policy", "publish_policy", "os.link(temp, path.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)"),
    ("test_verdicts", "case_scopes", "FIXTURES[CASES[label]].scopes"),
    ("local_report", "local_cases", 'FIXTURES[fixture].probe != "transfer"'),
    ("test_runner", "check", "history.observe(current, phase, now)"),
    ("test_runner", "observe", "self.pending.items()"),
    ("test_runner", "authorize", "policy.check(phase)"),
    ("test_runner", "run_case", "permissions.first.get(case[:2])"),
    ("kervlo", "main", 'Policy.load() if args.level else None'),
    ("dev_engine", "run_engine", "compare_inputs(root, inputs)"),
    ("dev_engine", "run_engine", "request.nodes if request else tuple(plan)"),
    ("dev_engine", "attempt", "delivery(nodes, fingerprint)"),
    ("test_install", "delivery", "[nodes, fingerprint]"),
    ("test_contracts", "require_cases", '{case["level"] for case in cases} == set(LEVELS)'),
    ("test_contracts", "require_cases", 'declared.get(key) == (fixture, level)'),
    ("test_runner", "validate_directories", "os.path.samestat(info, os.fstat(fd))"),
    ("test_runner", "validate_directories", "not root.st_mode & 0o7077"),
    ("test_runtime", "boundary", "private_root(self.fd)"),
    ("test_native", "consumer", "(rt.work / 'pending').lstat()"),
    ("test_probes_transfer", "loopback", "not worker.is_alive() and listener.fileno() == -1"),
    ("test_probes_terminal", "verify_socket", "info.st_ino"),
    ("dev_engine", "publish_reports", "reader.read(len(expected) + 1) == expected"),
    ("test_runtime", "start", "self.check_expiry()"),
    ("test_runner", "authorize", "phase == 'use'"),
    ("test_install", "failed_counts", "type(message['integrity_failed']) is bool"),
    ("dev_engine", "attempt", "result['integrity_failed']"),
    ("test_probes_terminal", "confirm_server", "not self.rejected"),
    ("test_probes_terminal", "confirm_server", "reply.stdout.strip() != str(self.process.pid).encode()"),
    ("test_native", "transfer_environment", "endpoint(rt)"),
    ("test_probes_transfer", "endpoint", "address.is_unspecified"),
    ("test_probes_transfer", "endpoint", "address.is_multicast"),
    ("test_runtime", "check_workspace", "child.parent == path or child.parent in anchors"),
    ("test_runtime", "check_workspace", "info.st_ctime_ns == stamp.st_ctime_ns"),
    ("test_runner", "bind_equipment", "INPUT_FILES.get(runtime.fixture, ())"),
    ("test_runner", "bind_equipment", "field not in file_fields"),
    ("test_probes_transfer", "https_helper", "target.is_relative_to(rt.prefix)"),
    ("test_probes_transfer", "https_helper", "digest(target) == item[2]"),
    ("test_probes_transfer", "repo_init", 'bare.stdout.strip() != b"true"'),
    ("test_runtime", "start", "os.pathsep not in str(ceiling)"),
    ("test_probes_transfer", "git_remote", "shlex.quote(str(negative))"),
    ("test_runtime", "pin_file", "os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW"),
    ("test_runtime", "host", "Path(location).is_absolute()"),
    ("test_runtime", "boundary", "self.pinned.items()"),
    ("test_runtime", "check_workspace", "os.path.samestat(info, stamp) and not info.st_mode & 0o077"),
    ("test_runtime", "check_workspace", "set(os.listdir(fd)) == direct"),
    ("test_runner", "run_tests", "os.dup(original)"),
    ("test_probes_transfer", "run_launcher", "(root / '.repo').lstat()"),
    ("test_install", "failed_counts", "0 <= message['completed'] <= message['started']"),
    ("test_install", "prepare", "request.compare(root)"),
    ("test_runner", "inspect_files", "info.st_ctime_ns == expected.st_ctime_ns"),
    ("test_runner", "emit", "current.st_size == self.stamp.st_size + len(data)"),
    ("dev_engine", "seal", "hashlib.file_digest(stream, 'sha256').digest() == log.digest.digest()"),
    ("dev_engine", "check_files", "info.st_size == stamp.st_size"),
    ("dev_engine", "install_child", "active is None and authorize"),
    ("test_runner", "authorize", "checked >= expires"),
    ("test_runner", "authorize", "result.permissions if bind else result[0]"),
    ("test_runtime", "close", "self.descendants.finish()"),
    ("test_runtime", "finish", "account_processes() <= self.baseline"),
    ("test_runtime", "finish", "reap_adopted()"),
    ("test_runtime", "_pty", "abort_terminal(child, master, data, abort)"),
    ("host_tools", "equipment_file", "os.path.samestat(final, opened)"),
    ("test_runtime", "boundary", "info.st_ctime_ns == pinned.st_ctime_ns"),
    ("test_runner", "selection", "identity_hash(equipment)"),
    ("test_native", "debugger", "child.returncode == 0"),
    ("test_runner", "run_tests", "journal.summary(plan, {})"),
    ("dev_engine", "check_files", "stream.read(len(data) + 1) == data"),
    ("test_runner", "run_case", "permissions.authorize(case, 'use', left)"),
    ("test_install", "prepare", "name not in primary"),
    ("test_install", "read_installation", "identity['patches'] == expected"),
    ("test_install", "receipt", 'entry["identity"]["recipe"] == package["digest"]'),
    ("test_runner", "authorize", "key not in self.blocked"),
    ("test_runner", "observe", "current.equipment.get(key, {}) == policy.equipment.get(key, {})"),
    ("test_runner", "reconcile", "item['run_id'] == self.run.name"),
    ("test_runner", "reconcile", "key not in rows"),
    ("test_runner", "summary", "passed == len(cases) > 0"),
    ("test_runtime", "command", "target.is_relative_to(installation.prefix)"),
    ("test_runtime", "boundary", "same_directory(self.home.parent, self.fd)"),
    ("test_runtime", "checkpoint", "usage(self.fd) <= LIMITS['disk']"),
    ("test_runtime", "collect", "self.output <= LIMITS['output']"),
]

def case_boundaries(tree):
    return (len(calls_to(tree, "recheck")) == 2 and len(calls_to(tree, "validate")) == 2
            and len(calls_to(tree, "verify")) == 2 and suite(tree, """
...
installation = installed.get(package)
...
active, cleaned = False, True
...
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
        ...
        context = permissions.authorize(case, phase, deadline - time.monotonic(), bind=(installation.build, programs, path))
        ...
        active, cleaned = True, False
        with workspace(journal.work_fd, path) as (fd, anchors, inputs):
            runtime = Runtime(context, installation, declaration["fixture"], equipment, fd, anchors, inputs, deadline, before_use, stop)
            ...
            try:
                ...
                runtime.authorize()
                ...
                execute(runtime, declaration)
                status = "PASS"
            except Denied as error:
                status = "FAIL" if runtime.attempted else "NOT_RUN"
                reason = failure(error)
            except Unavailable as error:
                ...
            except Unsafe as error:
                status, reason = "FAIL", failure(error)
                journal.fail(reason)
            except Exception as error:
                ...
            finally:
                runtime.close()
        cleaned = True
except Denied as error:
    ...
except KeyboardInterrupt:
    ...
except Exception as error:
    ...
finally:
    if active:
        try:
            recheck()
            post_audit = "PASS"
        except KeyboardInterrupt:
            post_audit = "INTERRUPTED"
            if stop.signal is None:
                journal.fail("unexpected post-test audit interruption")
                ...
        except Exception:
            post_audit = "FAIL"
            journal.fail("post-test integrity check failed")
            ...
        if stop.signal is not None:
            status, reason = "INTERRUPTED", reason or "interrupted during case"
    if not cleaned:
        journal.fail("unconfirmed case cleanup")
        ...
...
"""))


def extended_checks(tree):
    if (len(calls_to(tree, "run_tests")) != 1 or len(calls_to(tree, "validate_all")) != 5
            or len(calls_to(tree, "validation_failure")) != 1):
        return False
    return suite(tree, """
...
def audited(home, build, phase):
    with measured(audits, stop, phase), parent_audit_warnings(stop.command.warning):
        return read_installation(home, build, host, request)
def validate_all(*, final_report=None):
    stage = "run evidence"
    try:
        validate()
        stage = "installation store"
        storage.validate()
        stage = "source inputs"
        compare()
        stage = "auxiliary store"
        validated = set()
        for path, fd, auxiliary in auxiliary_stores:
            directory(path, private=True)
            require(same_directory(path, fd), "auxiliary workspace changed")
            if auxiliary not in validated:
                auxiliary.validate()
                validated.add(auxiliary)
    except RUN_ERRORS as error:
        if final_report is None:
            raise
        validation_failure(final_report, stage, error)
def verify(item, phase):
    validate_all()
    require(audited(item.home, item.build, phase) == item, "verified test installation changed")
...
try:
    if not runner_error:
        for row in results:
            stop.check()
            if row["status"] == "PASS" and row["package"] in (*request.tests.targets, *request.tests.tools):
                validate_all()
                installed[row["package"]] = audited(storage.home, row["build"], "attachment")
except KeyboardInterrupt:
    ...
except RUN_ERRORS as error:
    ...
report = run_tests(run, run_fd, request.tests, request.policy, installed, tuple(plan), verify,
                   install_aux, validate_all, stop, runner_error, results, handles, journals, pair.environment, pair.env_fd)
report["integrity_audits"] = audits
report["auxiliary_installs"] = prepared
validate_all(final_report=report)
return report
""")


def forwarded(tree):
    return len(calls_to(tree, "dispatch")) == 1 and suite(tree, """
...
try:
    ...
    try:
        with exclusive_file(fd, "events.jsonl", tracker=stop.command, relative="tests/events.jsonl") as events:
            ...
            dispatch(journal, plan, policy, installed, primary, verify, install_aux, validate, stop, runner_error)
    except (Exception, KeyboardInterrupt):
        ...
    ...
except (Exception, KeyboardInterrupt):
    ...
return journal.summary(plan, {})
""")


def dispatched(tree):
    return len(calls_to(tree, "run_case")) == 1 and suite(tree, """
...
for ordinal, case in enumerate(plan.cases, 1):
    try:
        stop.progress(case[2]["level"] + " " + case[0] + "/" + case[1], ordinal, len(plan.cases))
        run_case(case, installed, tools, permissions, verify, validate, stop)
        permissions.pending.pop(case[:2])
    except (Exception, KeyboardInterrupt):
        journal.fail("test evidence publication failed")
""")


def nested(tree, name):
    child, = (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return child


def reject(original, predicate, change, label):
    altered = deepcopy(original)
    change(altered)
    check(ast.dump(original) != ast.dump(altered), f"ineffective mutation: {label}")
    # Require a syntactically valid round trip. Never count an exception as rejection.
    parsed, = ast.parse(ast.unparse(altered), feature_version=(3, 11)).body
    check(ast.dump(normalized(original)) != ast.dump(normalized(parsed)), f"unchanged contract input: {label}")
    check(not predicate(normalized(parsed)), f"accepted mutation: {label}")


def miswire_validation(tree):
    call, = calls_to(tree, "run_tests")
    argument, = (n for n in call.args if isinstance(n, ast.Name) and n.id == "validate_all")
    argument.id = "validate"


def case_call(tree, post):
    outer, = (n for n in tree.body if isinstance(n, ast.Try))
    scope = outer.finalbody if post else outer.body
    call, = calls_to(ast.Module(body=scope, type_ignores=[]), "recheck")
    call.func.id = "omitted"


boundaries = [
    ("test_runner", "run_case", case_boundaries, (
        lambda t: nested(t, "recheck").body.insert(0, ast.parse("validate()").body[0]),
        lambda t: substitute(nested(t, "recheck"), "validate()", "pass"),
        lambda t: substitute(nested(t, "recheck"), "verify(installation, boundary)", "pass"),
        lambda t: substitute(nested(t, "recheck"), "verify(tools[name], boundary)", "pass"),
        lambda t: substitute(nested(t, "before_use"), "validate()", "pass"),
        lambda t: substitute(t, 'status = "FAIL" if runtime.attempted else "NOT_RUN"', 'status = "NOT_RUN"'),
        lambda t: case_call(t, False),
        lambda t: case_call(t, True),
        lambda t: substitute(t, "not installation", "False"),
        lambda t: substitute(t, "installation.build[0] == package", "True"),
    )),
    ("dev_engine", "extended", extended_checks, (
        lambda t: substitute(nested(t, "verify"), "validate_all()", "pass"),
        lambda t: substitute(nested(t, "verify"), "audited(item.home, item.build, phase)", "item"),
        lambda t: substitute(nested(t, "validate_all"), "compare()", "pass"),
        # Issue #25 R07. Check every anchor even on a shared store.
        lambda t: substitute(nested(t, "validate_all"), "same_directory(path, fd)", "True"),
        lambda t: substitute(nested(t, "validate_all"), "auxiliary not in validated", "True"),
        lambda t: substitute(nested(t, "validate_all"), "validated.add(auxiliary)", "pass"),
        miswire_validation,
    )),
    ("test_runner", "run_tests", forwarded, (
        lambda t: substitute(t, "dispatch(journal, plan, policy, installed, primary, verify, install_aux, validate, stop, runner_error)", "pass"),
    )),
    ("test_runner", "dispatch", dispatched, (
        lambda t: substitute(t, "run_case(case, installed, tools, permissions, verify, validate, stop)", "pass"),
    )),
]
for method, parameters in (
    ("run_tests", "run run_fd plan policy installed primary verify install_aux validate stop runner_error results handles journals environment environment_fd"),
    ("dispatch", "journal plan policy installed primary verify install_aux validate stop runner_error"),
    ("run_case", "case installed tools permissions verify validate stop"),
):
    args = function("test_runner", method).args
    check([a.arg for a in args.posonlyargs + args.args] == parameters.split(), f"miswired {method}")


request, = (n for n in modules["test_install"].body if isinstance(n, ast.ClassDef) and n.name == "Request")
check(suite(normalized(nested(request, "compare")), "compare_inputs(root, self.inputs, candidate=self.candidate)"), "wrong input callback")
check(suite(normalized(nested(modules["test_install"], "compare_inputs")), """
index = Catalog(root, candidate=candidate)
recipes, _ = index.source_inputs(())
require(recipes == inputs["recipes"] and engine_digests(root, candidate=candidate) == inputs["engine"], "dev build inputs changed")
for path, digest in inputs["patches"].items():
    require(sha256(index.read(Path(path))).hexdigest() == digest, "dev build patch changed")
"""), "incomplete input comparison")

boundary_count = 0
for module, method, predicate, changes in boundaries:
    original = nested(modules[module], method)
    check(predicate(normalized(original)), f"invalid boundary: {method}")
    for change in changes:
        reject(original, predicate, change, method)
        boundary_count += 1
print(f"N04: {boundary_count} case boundary mutations")


# A few guards recur intentionally at distinct boundaries. Mutate each
# occurrence on its own copy, checking both the original and remaining count.
repeated = {
    ("kervlo", "spawn", "child.pid not in live_sessions()"): 2,
    ("dev_engine", "extended", "stop.check()"): 3,
    ("kervlo", "drain_worker", "worker_state(child) == (True, False)"): 2,
    ("test_runtime", "start", "self.check_expiry()"): 2,
    ("test_runtime", "check_workspace", "child.parent == path or child.parent in anchors"): 2,
}


# Each operand below is removed in turn. Keep examples data-only, without
# importing the engine or opening live equipment, reports, children or PTYs.
revision_controls = [
    ("audit", "check_host_interpreter", "optional and optional_host_absent(interpreter)"),
    ("audit", "check_host_interpreter", "host_file(interpreter, executable=True)"),
    ("audit", "interpreter_warnings", "Counter()"),
    ("audit", "interpreter_warnings", "(tuple(build), script, interpreter)"),
    ("audit", "interpreter_warnings", "counts[key] == 1"),
    ("audit", "interpreter_warnings", "count - 1"),
    ("audit", "interpreter_warnings", "WARNING_SINK.reset(token)"),
    ("test_install", "feed", "optional_interpreters({script: interpreter}, {'bin': [], 'helpers': []})"),
    ("test_install", "feed", "warn_interpreter(build, script, interpreter)"),
    ("dev_engine", "install_child", "reply.feed(data, log)"),
    ("test_verdicts", "installations", 'integer(report["attempted"], attempted)'),
    ("test_verdicts", "installations", 'integer(report["planned"], len(builds) - counts["SKIPPED"])'),
    ("test_verdicts", "installations", 'check_counts(report["counts"], counts, "summary.counts")'),
    ("test_verdicts", "installations", 'row["child_started"] is True'),
    ("test_verdicts", "installations", 'integer(row["exit_code"], 0)'),
    ("test_verdicts", "installations", '("completion", "normal_exit")'),
    ("test_verdicts", "installations", '("receipt_status", "PASS")'),
    ("test_verdicts", "installations", 'row["cleanup_confirmed"] is True'),
    ("test_verdicts", "installations", 'row.get("integrity_failed", False) is False'),
    ("test_verdicts", "installations", 'row.get("runner_error") is None'),
    ("test_verdicts", "installations", "name not in builds"),
    ("test_verdicts", "installations", "builds.keys() == packages"),
    ("test_verdicts", "installations", "build[:2] == [name, versions[name]]"),
    ("test_verdicts", "integer", "type(value) is int"),
    ("test_verdicts", "check_counts", "integer(actual[key], count)"),
    ("test_verdicts", "verify_identity", 'run["execution_fingerprint"] == digest'),
    ("test_verdicts", "verify_evidence", 'tests["runner_errors"] == []'),
    ("test_verdicts", "planned_cases", "grants == expected"),
    ("test_verdicts", "terminal_results", 'row["installation"] == builds[row["package"]]'),
    ("test_verdicts", "terminal_results", 'row["post_audit"] == "PASS"'),
    ("test_verdicts", "check_exclusion", 'denial["phase"] == "planning"'),
    ("test_verdicts", "terminal_results", 'row["first_denial"] is None'),
    ("test_verdicts", "terminal_results", "passed == local and omitted == denied"),
    ("test_verdicts", "check_audits", 'integer(meter["completed"], expected_count)'),
    ("host_tools", "equipment_file", "host_file(path) == path"),
    ("host_tools", "equipment_file", "info.st_uid == os.getuid()"),
    ("host_tools", "equipment_file", "stat.S_IMODE(info.st_mode) == 0o600"),
    ("host_tools", "equipment_gpg_digest", "host_file(path, executable=True) == path"),
    ("host_tools", "mirror_directories", "host_directory(path) == path"),
    ("host_tools", "resolve_host_path", "check_host_directory(entry, info, selected=path)"),
    ("kervlo_policy", "load_equipment", "equipment_file(p, k)"),
    ("kervlo_policy", "load_equipment", "mirror_directories(p)"),
    ("kervlo_policy", "load_equipment", "equipment_gpg_digest(p)"),
    ("local_report", "read_json", "before.st_size <= limit"),
    ("local_report", "read_json", "stat.S_ISREG(before.st_mode)"),
    ("local_report", "read_json", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK"),
    ("local_report", "read_json", "stamp(opened) == stamp(before)"),
    ("local_report", "read_json", "stream.read(limit + 1)"),
    ("local_report", "read_json", "len(raw) == opened.st_size <= limit"),
    ("local_report", "read_json", "stamp(os.stat(path, dir_fd=fd, follow_symlinks=False)) == stamp(opened)"),
    ("local_report", "read_json", 'raw.decode("utf-8")'),
    ("local_report", "read_json", "depth <= 64"),
    ("kervlo_policy", "load_equipment", 'read_json(path, 1 << 20, "equipment")'),
    ("local_report", "read_report", 'read_json(directory / "run.json", 16 << 20, "run.json")'),
    ("local_report", "read_report", 'read_json(directory / "summary.json", 16 << 20, "summary.json")'),
    ("local_report", "read_report", 'tests["success"] is False'),
    ("test_verdicts", "verify_evidence", 'report["interruption"] is None'),
    ("test_verdicts", "verify_evidence", 'tests["runner_error"] is None'),
    ("test_verdicts", "verify_evidence", 'report["runner_error"] is None'),
    ("test_verdicts", "terminal_results", 'row["run_id"] == run_id'),
    ("test_verdicts", "terminal_results", 'row["cleanup"] is True'),
    ("test_verdicts", "terminal_results", 'label not in passed'),
    ("test_verdicts", "terminal_results", 'label not in omitted'),
    ("test_verdicts", "terminal_results", 'row["fixture"] == fixture'),
    ("test_verdicts", "planned_cases", 'type(grant[2]) is bool'),
    ("test_verdicts", "planned_cases", 'type(grant[3]) is int'),
    ("test_verdicts", "planned_cases", 'planned.keys() == labels'),
    ("test_install", "child_channel", 'interpreter_warnings(forward=child.warning)'),
    ("test_install", "message", 'self.closed and len(self.pending) <= 4096'),
    ("test_runtime", "_pty", "len(data) > checked_end"),
    ("test_runtime", "_pty", "max(stage_start, checked_end - len(marker) + 1)"),
    ("test_runtime", "_pty", "bytes(memoryview(data)[stage_start:match])"),
]
controls.extend(revision_controls)
repeated["host_tools", "equipment_file", "host_file(path) == path"] = 2
sequence("local_report", "read_report", "verify_plan(", "verify_evidence(", "LOCAL CHECK COMPLETE")
sequence("test_verdicts", "verify_plan", "return selection_scope(run)")
sequence("test_verdicts", "selection_scope", "planned_cases(")
sequence("test_verdicts", "verify_evidence", "installations(", "terminal_results(", "check_audits(",
         "check_counts(", "verdicts(")
sequence("local_report", "read_json", "os.stat(path, dir_fd=fd, follow_symlinks=False)", "stat.S_ISREG(", "os.open(", "os.fstat(", "stream.read(",
         "stamp(os.stat(path, dir_fd=fd, follow_symlinks=False))", "digest(raw) == expected", "json.loads(", "object_pairs_hook=unique_pairs", "except (ValueError, RecursionError)")
sequence("test_install", "feed", "build = ref(build)", "optional_interpreters(", "log.write(", "warn_interpreter(")
sequence("audit", "check_host_interpreter", "optional_host_absent(", "self.script_tools.discard(",
         "warn_interpreter(", "return", "host_file(", "self.script_tools.add(")

# Use only the literal patterns extracted from the stopped callback. An echo
# or a reference in a filename cannot classify a failure from another command.
stopped = nested(function("test_native", "debugger"), "stopped")
patterns = {"fullmatch": [], "search": []}
for call in ast.walk(stopped):
    if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
        if call.func.value.id == "re":
            patterns[call.func.attr].append(ast.literal_eval(call.args[0]))
stop_pid, denied = patterns["search"]
scope, = patterns["fullmatch"]
check(re.search(stop_pid, b"Process 127 stopped") and re.search(denied, b"error: attach failed: Operation not permitted")
      and re.search(denied, b"error: Permission denied") and not re.search(denied, b"error: denied/file is missing")
      and not re.search(denied, b"error: Cannot launch '/tmp/permission denied'")
      and re.fullmatch(scope, b"error: attach failed: The current value of ptrace_scope is 1, which prevents attaching")
      and re.fullmatch(scope, b"error: attach failed: ptrace_scope=1 prevents attaching")
      and not re.fullmatch(scope, b"error: attach failed: The current value of ptrace_scope is 1, which can cause ptrace to fail to attach")
      and not re.match(scope, b"error: no such file: ptrace_scope"), "LLDB literal diagnostic categories")
check((len(local), len(contracts) - len(local)) == (56, 9) and "repo/client" in needed
      and (len(local) + 1, len(needed) - 1) == (57, 8), "standard and mirror partitions")
# Exhaust the split positions of a multi-byte prompt with an earlier identical
# screen, idle polls and a long mismatch. The source guards above pin both
# cursors and the exclusive response boundary used by this arithmetic.
marker = b"(lldb) "
old = b"error: Permission denied\n" + marker + marker
for split in range(len(marker) + 1):
    screen = bytearray(old)
    start = resume = end = len(screen)
    scanned = []
    for chunk in (b"", b"x" * 65536, marker[:split], b"", marker[split:]):
        screen.extend(chunk)
        if len(screen) == end:
            continue
        end = len(screen)
        scanned.append(resume)
        hit = screen.find(marker, resume)
        if hit >= 0:
            break
        resume = max(start, end - len(marker) + 1)
    check(hit == len(old) + 65536 and len(scanned) <= 3 and b"permission" not in screen[start:hit].lower()
          and all(offset >= start for offset in scanned), "split marker, duplicate prompt or stale response")
sequence("test_runtime", "_pty", "while selector.get_map() or waiting(child)", "self.checkpoint()", "progress.check_time()",
         "checked_end = len(data)", "if match >= 0", "stage_start = search_from = checked_end", "self.authorize()",
         "step = next(pending, None)", "search_from = max(", "errno.EIO", "selector.unregister(master)",
         "self.collect(data, chunk)", "return bytes(data)")
sequence("audit", "interpreter_warnings", "counts = Counter()", "key = (tuple(build), script, interpreter)",
         "counts[key] += 1", "if counts[key] == 1", "yield", "finally:", "WARNING_SINK.reset(token)",
         "if count > 1", "count - 1")
guard_count = 0
for module, method, expression in controls:
    tree = function(module, method)
    target = ast.parse(expression, mode="eval").body
    count = repeated.get((module, method, expression), 1)
    check(len(matches_in(tree, target)) == count, f"{module}.{method}: wrong count for {expression}")
    for occurrence in range(count):
        altered = deepcopy(tree)
        replace_node(altered, matches_in(altered, target)[occurrence], ast.Constant(value=False))
        parsed, = ast.parse(ast.unparse(altered), feature_version=(3, 11)).body
        check(len(matches_in(parsed, target)) == count - 1, f"ineffective mutation: {expression}")
        guard_count += 1


follow_up = []
predicates = {}


def contract(module, method, pattern, changes, *, extra=None):
    owners = {"Permissions": {"observe", "check_host", "lose_host", "authorize"},
              "Journal": {"reconcile", "fail"}, "Child": {"confirm", "incomplete"}}
    if module == "kervlo":
        owners["Builder"] = {"provenance"}
    if module == "test_runner":
        owners["Policy"] = {"selection"}
        owners["Permissions"].add("__init__")
    if module == "dev_records":
        owners["Command"] = {"commit", "display", "review", "finish", "cleanup"}
    if module == "dev_engine":
        owners["Interruption"] = {"restore", "receive"}
    if module == "test_runtime":
        owners["Runtime"] = {"attempt", "start", "abandon"}
    if module == "test_probes_terminal":
        owners["Server"] = {"close"}
    owner = next((name for name, methods in owners.items() if method in methods), None)
    scope = modules[module]
    if owner:
        scope, = (n for n in scope.body if isinstance(n, ast.ClassDef) and n.name == owner)
    original = function(module, method) if "." in method else nested(scope, method)

    expected = ast.parse(pattern, feature_version=(3, 11)).body

    def predicate(tree):
        return structure(tree.body, expected) and (extra is None or extra(tree))

    predicates[module, method] = predicate
    check(predicate(normalized(original)), f"invalid {module}.{method} contract")
    padded = deepcopy(original)
    for node in list(ast.walk(padded)):
        if isinstance(node, ast.FunctionDef):
            node.body[:0] = ast.parse('"""Documentation."""\n# comment\n\npass').body
        for field, body in ast.iter_fields(node):
            if field in ("body", "orelse", "finalbody") and isinstance(body, list) and body:
                body[:] = [item for stmt in body for item in (stmt, ast.Pass())]
    documented, = ast.parse("# comment\n\n" + ast.unparse(padded), feature_version=(3, 11)).body
    check(predicate(normalized(documented)), f"rejected harmless edits to {method}")
    for change in changes:
        if callable(change):
            mutate = change
            label = change.__name__
        else:
            before, after = change
            label = before
            def mutate(tree):
                substitute(tree, before, after)
        reject(original, predicate, mutate, f"{method}: {label}")
        follow_up.append((method, label))


# Tie the success path to the actual accumulator operands. A saved total
# cannot replace the observed count, even if both are individually plausible.
contract("test_verdicts", "installations", """
...
roots = set()
completed = 0
counts = dict.fromkeys(INSTALL_STATES, 0)
attempted = 0
for row in report["results"]:
    ...
    if run["tests"]["schema"] == 2:
        check_installation(run, row, name, helpers)
    else:
        require("tool_inputs_digest" not in row, "Unexpected legacy tool digest")
        provenance = row["installed_provenance"]
        build_provenance({key: value for key, value in provenance.items() if key != "build_id"})
        check_rust_pair(run, row, provenance["tools"])
    check_build_phase(row)
    check_saved_counts(run, row, False)
    for key, value in (("version", versions[name]), ("completion", "normal_exit"), ("status", "PASS"),
                       ("receipt_status", "PASS")):
        require(row[key] == value, f"results.{name}.{key}: inconsistent installation")
    ...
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
check_primary_progress(report["results"])
require(builds.keys() == packages, "results.package: missing installation")
require(len(roots) == 1 and completed >= len(builds), "Inconsistent fresh store or build total")
check_counts(report["counts"], counts, "summary.counts")
require(integer(report["planned"], len(builds) - counts["SKIPPED"]) and integer(report["attempted"], attempted)
        and report["failed_logs"] == [], "summary.planned, attempted or failed_logs")
return builds
""", [
    ('integer(report["attempted"], attempted)', 'integer(report["attempted"], 25)'),
    ('check_counts(report["counts"], counts, "summary.counts")', 'pass'),
    ('counts[row["status"]] += 1', 'counts["PASS"] += 1'),
    ('row[key] == value', 'True'),
    ('builds.keys() == packages', 'True'),
    # Issue #25 R03. Reject foreign roots, ambiguous paths and false build counts.
    ('run["run_id"]', 'path.parts[-7]'),
    ('len(roots) == 1', 'True'),
    ('str(path) == prefix', 'True'),
    ('".." not in path.parts', 'True'),
    ('completed >= len(builds)', 'completed == len(builds)'),
    ('completed += row["completed_builds"]', 'completed += 1'),
    ('row["new_builds"] >= 0', 'row["new_builds"] == 1'),
])
contract("test_verdicts", "check_counts", """
require(isinstance(actual, dict) and actual.keys() == expected.keys(), location + ": unexpected fields")
for key, count in expected.items():
    require(integer(actual[key], count), f"{location}.{key}: inconsistent count")
""", [('integer(actual[key], count)', 'key == "FAIL" or integer(actual[key], count)')])
contract("test_verdicts", "integer", """
return type(value) is int and value == expected
""", [('type(value) is int', 'isinstance(value, int)')])

# Seven observations of a missing interpreter give one warning and six
# repeats. A different build or another invocation starts a new count.
contract("audit", "interpreter_warnings", """
counts = Counter()
def observe(build, script, interpreter):
    key = (tuple(build), script, interpreter)
    counts[key] += 1
    if counts[key] == 1:
        interpreter_warning(warning_text(*key))
token = WARNING_SINK.set(forward or observe)
try:
    yield
finally:
    WARNING_SINK.reset(token)
    for (build, script, interpreter), count in counts.items():
        if count > 1:
            interpreter_warning(f"kervlo: {build[0]}:{build[2]} {script}: {interpreter} unavailable "
                                f"({count - 1} additional observations)")
""", [
    ("Counter()", "shared_counts"),
    ("tuple(build)", "build[0]"),
    ("count - 1", "count"),
    ("counts[key] == 1", "True"),
    ("WARNING_SINK.reset(token)", "pass"),
])
revision_mutations = len(follow_up)
check(revision_mutations == 19, "missing report or warning mutations")

contract("kervlo", "spawn", """
...
with contextlib.ExitStack() as handlers:
    ...
    try:
        if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
            ...
        else:
            while not deferred:
                if worker_state(child, leader_only=True)[0]:
                    exited = True
                    break
                time.sleep(.2)
        drain_worker(child)
        ...
    except BaseException as error:
        progress.cleanup_confirmed = False
        store.reject()
        ...
if deferred:
    if exited and status:
        raise WorkerInterrupted(status)
    raise KeyboardInterrupt
if status:
    raise subprocess.CalledProcessError(status, command)
""", [
    ("progress.cleanup_confirmed = False", "pass"),
    ("worker_state(child, leader_only=True)", "worker_state(child, leader_only=False)"),
])
contract("test_install", "incomplete", """
if not self.sent:
    require(type(progress.cleanup_confirmed) is bool, "invalid worker cleanup state")
    counts = {"started": progress.new_builds, "completed": len(progress.completed),
              "integrity_failed": self.integrity_failed, "cleanup_confirmed": progress.cleanup_confirmed}
    self.channel.sendall(json.dumps(counts).encode("ascii"))
    ...
""", [
    ("type(progress.cleanup_confirmed) is bool", "True"),
    ("{'started': progress.new_builds, 'completed': len(progress.completed), "
     "'integrity_failed': self.integrity_failed, 'cleanup_confirmed': progress.cleanup_confirmed}",
     "{'started': progress.new_builds, 'completed': len(progress.completed), 'integrity_failed': self.integrity_failed}"),
])
contract("test_install", "failed_counts", """
message = stream.message()
require(isinstance(message, dict) and set(message) == {"started", "completed", "integrity_failed", "cleanup_confirmed"}
        and type(message["cleanup_confirmed"]) is bool and type(message["integrity_failed"]) is bool
        and type(message["started"]) is int and type(message["completed"]) is int
        and 0 <= message["completed"] <= message["started"], "invalid failed installation counts")
check_build_counts(message["started"], message["completed"], limit)
result.update(new_builds=message["started"], completed_builds=message["completed"],
              integrity_failed=message["integrity_failed"], cleanup_confirmed=message["cleanup_confirmed"])
""", [("type(message['cleanup_confirmed']) is bool", "True"),
      ('check_build_counts(message["started"], message["completed"], limit)', "pass")])
contract("test_install", "confirm", """
require(progress.cleanup_confirmed is True, "worker cleanup unconfirmed")
self.compare()
...
""", [("progress.cleanup_confirmed is True", "True")])
contract("test_install", "confirmation", """
message = stream.message()
require(isinstance(message, list) and len(message) == 3 and message[2] is True,
        "invalid child receipt or unconfirmed cleanup")
build, count = ref(message[0]), message[1]
require(build[:2] == (result["package"], package["version"]) and type(count) is int and count >= 0,
        "wrong child receipt")
return build, count
""", [("message[2] is True", "True")])
contract("test_install", "receipt", """
build, count = confirmation(stream, result, package)
store = Store(home)
with store.locked(False) as present:
    ...
    entry = store.record(build, verify=True)
    ...
    if request is not None and request.tests.level == "acceptance" and build[0] in request.tests.tools:
        identity = entry["identity"]
        fields["tool_inputs_digest"] = identity_hash([identity["source"], identity["patches"]])
    return fields, {"build_id": build[2], **entry["provenance"]}
""", [("confirmation(stream, result, package)", "stream.message()")])

contract("dev_engine", "attempt", """
...
try:
    ...
    relative = log_path if receipt_phase == "primary_receipt" else "auxiliary-" + result["package"] + "/" + log_path
    with delivery(nodes, fingerprint) as (parent, child), exclusive_file(
            logs_fd, name, tracker=stop.command, relative=relative) as stream:
        writer = stop.command.created[relative]
        stop.command.created[relative] = None
        result.update(command=command, log=log_path)
        log = InstallLog(stream)
        ...
        if result["child_started"]:
            ...
            limit = (len(request.auxiliary) if receipt_phase == "auxiliary_receipt"
                     else min(stop.ordinal[0], len(stop.command.initial["planned_builds"])))
            result.update(new_builds=None, completed_builds=None)
            if result["status"] == "PASS" and not result.get("runner_error"):
                try:
                    with measured(audits, stop, receipt_phase):
                        fields, observed = receipt(parent, storage.home, result, package, request)
                        check_build_counts(fields["new_builds"], fields["completed_builds"], limit)
                        require(receipt_phase != "auxiliary_receipt" or fields["new_builds"] > 0,
                                "empty auxiliary installation")
                    result.update(fields, receipt_status="PASS")
                    if request is None:
                        ...
                    result["installed_provenance"] = observed
                except KeyboardInterrupt:
                    result["receipt_status"] = "INTERRUPTED"
                    if stop.signal is None:
                        add_runner_error(result, "unexpected receipt interruption")
                except RUN_ERRORS as error:
                    result["receipt_status"] = "FAIL"
                    add_runner_error(result, error)
            elif result["status"] != "PASS":
                try:
                    failed_counts(parent, result, limit)
                    if not result["cleanup_confirmed"]:
                        add_runner_error(result, "child worker cleanup unconfirmed")
                    ...
                except RUN_ERRORS:
                    ...
            if "cleanup_confirmed" not in result:
                observe_confirmation(parent, result, package, limit, receipt_phase == "auxiliary_receipt")
        ...
        if start_recorded:
            ...
            record_event(events, run_fd, result, "finish", evidence, **details)
        ...
    if denial is not None:
        raise denial
except ATTEMPT_ERRORS as error:
    add_runner_error(result, error)
if result["diagnostics"]["status"] in ("failed", "unavailable", "partial"):
    stop.command.warn("Incomplete failure diagnostics for " + result["package"])
return result.get("runner_error")
""", [
    ('check_build_counts(fields["new_builds"], fields["completed_builds"], limit)', "pass"),
    ('observe_confirmation(parent, result, package, limit, receipt_phase == "auxiliary_receipt")', "pass"),
    ('stop.ordinal[0]', 'stop.ordinal[1]'),
    ("not result['cleanup_confirmed']", "False"),
    ("measured(audits, stop, receipt_phase)", "contextlib.nullcontext()"),
    ("result['receipt_status'] = 'INTERRUPTED'", "return"),
    ("start_recorded", "False"),
])
contract("dev_engine", "measured", """
...
token = AUDIT_METER.set(checkpoint)
try:
    audit_checkpoint("start")
    yield
    audit_checkpoint("completion")
    totals["completed"] += 1
finally:
    AUDIT_METER.reset(token)
    ...
""", [("AUDIT_METER.reset(token)", "pass")])

contract("dev_engine", "run_engine", """
...
if request is None:
    execution_fingerprint = execution_digest(source_fingerprint, args.names, planned_builds, exclusions, options)
else:
    selection = json.loads(json_line(request.selection()))
    execution_fingerprint = execution_digest(source_fingerprint, args.names, planned_builds, exclusions, options, selection)
def compare():
    require(inputs["engine"] == args.engine and all(args.engine.get(name) == stamp
            for name, stamp in args.loaded.items()), "engine changed, start a new run")
    if request is not None:
        request.compare(root)
    else:
        compare_inputs(root, inputs)
flags = install_flags(options)
...
with contextlib.ExitStack() as stack:
    for signum in (signal.SIGINT, signal.SIGTERM):
        stack.callback(stop.restore, signum, signal.signal(signum, stop.receive))
    ...
    with new_run(home, args.action, candidate) as pair, contextlib.ExitStack() as diagnostic_dirs:
        ...
        display_plan = {**plan, **(request.auxiliary if request else {})}
        command_state = Command(pair, args, stop, compare, started, discard_failed_output, display_plan)
        stop.command = command_state
        stop.progress = command_state.progress
        with command_state:
            stack.enter_context(interpreter_warnings(forward=command_state.interpreter_warning))
            if candidate:
                command_state.publication_authority = publication_authority
                command_state.boundary = boundary
                command_state.begin_smoke(candidate)
                boundary()
            ...
            initial = {"schema": 1, "run_id": run.name, "started_at": timestamp(), "host": host,
                       "python": sys.executable, "source_fingerprint": source_fingerprint, "source_revision": candidate.revision if candidate else revision(root),
                       "entrypoint": str(root / "lib/kervlo.py"), "kind": args.action,
                       "generation": pair.generation, "registry": registry_identity(),
                       "execution_fingerprint": execution_fingerprint, "execution_version": 2, "options": options,
                       "requested_names": args.names, "planned_builds": planned_builds, "policy_exclusions": exclusions,
                       "available_bytes": available}
            if candidate:
                initial.update(verification_mode=pair.marker["verification_mode"], smoke_sha256=command_state.smoke_hash)
            if request is not None:
                initial["tests"] = selection
                if request.tests.level == "acceptance":
                    start = request.policy.now()
                    initial["planning"] = dict(checked=request.policy.permissions.planned_at, start=start)
                    initial["started_at"] = datetime.datetime.fromtimestamp(
                        start, datetime.timezone.utc).isoformat(timespec="milliseconds")
                    if args.action == "build":
                        check_planning(initial)
                run_fingerprint = identity_hash(initial)
            ...
            command_state.validate = validate_run
            if candidate:
                validate_run()
                boundary()
                command_state.confirm_first()
                command_state.handoff = True
            command_state.phase = "publication"
            with command_state.raw_writer("run.json", "run.json") as stream:
                evidence.append("run.json", stream, json_line(initial), publication=command_state)
            command_state.publishing = "run.json", "recheck"
            stamp = digest(json_line(initial))
            record(run_fd, "run.json", stamp)
            evidence.check_files()
            command_state.originals["run.json"] = stamp
            command_state.publishing = None
            command_state.phase = "engine"
            command_state.engine_started = True
            if candidate:
                boundary()
            try:
                ...
                with exclusive_file(run_fd, "results.jsonl", tracker=command_state, relative="results.jsonl") as events:
                    ...
                    for result in results[:len(plan)]:
                        ...
                        command = [sys.executable, "-E", "-s", "-S", "-B", str(root / "lib/kervlo.py"), "install", name, *flags]
                        runner_error = attempt(command, env, cwd, run, run_fd, logs_fd, validate_run, storage, events,
                                               result, plan[name], stop, compare, diagnostics_fd, diagnostic_warning,
                                               evidence, request, boundary if candidate and not command_state.children
                                               else authorize if request else None,
                                               audits=audits, receipt_phase="primary_receipt",
                                               nodes=request.nodes if request else tuple(plan), fingerprint=source_fingerprint)
                        if runner_error or stop.signal is not None:
                            break
                ...
            except KeyboardInterrupt:
                ...
            except RUN_ERRORS as error:
                runner_error = str(error)
            if candidate:
                candidate.check_idle()
            if request is not None:
                tests = extended(root, home, host, run, run_fd, validate_run, storage, compare, request, results,
                                 plan, flags, stop, runner_error, diagnostic_dirs, auxiliary_evidence, journals, audits, pair)
                if request.tests.level == "acceptance":
                    tests["run_fingerprint"] = run_fingerprint
                runner_error = runner_error or tests.get("runner_error")
            try:
                validate_run()
            except RUN_ERRORS as error:
                if request is not None:
                    validation_failure(tests, "run evidence", error)
                    runner_error = runner_error or tests["runner_error"]
                else:
                    runner_error = runner_error or str(error)
            command_state.phase = "publication"
            command_state.engine = finalize_run(run, run_fd, initial, results, started, runner_error, stop,
                                validate if runner_error else validate_run, tests)
        return command_state.code
""", [
    ("runner_error or stop.signal is not None", "stop.signal is not None"),
    ("'primary_receipt'", "'attachment'"),
    ("validation_failure(tests, 'run evidence', error)", "pass"),
])
contract("dev_engine", "extended", """
...
def install_aux(name, authorize, outcome):
    ...
    command = [sys.executable, "-E", "-s", "-S", "-B", str(root / "lib/kervlo.py"), "install", name, *flags]
    ...
    with exclusive_file(fd, "results.jsonl", tracker=stop.command,
                        relative="auxiliary-" + name + "/results.jsonl") as events:
        result["events"] = "results.jsonl"
        pins.append("results.jsonl", events, b"")
        error = attempt(command, env, Path.cwd(), run, fd, child_fd, check_auxiliary, local, events,
                        result, item, stop, compare, pair.diagnostics_fd, None, pins, request, authorize,
                        audits=audits, receipt_phase="auxiliary_receipt",
                        nodes=request.nodes, fingerprint=identity_hash(request.inputs))
    if result.get("receipt_status") == "INTERRUPTED":
        outcome["interrupted_at"] = "receipt"
    if result.get("receipt_status") == "PASS":
        outcome["receipt"] = dict(build_id=result["build"][2], version=result["version"], prefix=result["prefix"])
    ...
    require(not error, error)
    stop.check()
    validate_all()
    if result["status"] != "PASS":
        return None
    try:
        return audited(local.home, result["build"], "auxiliary")
    except KeyboardInterrupt:
        outcome["interrupted_at"] = "audit"
        raise
    except Exception:
        ...
        raise
...
""", [
    ("require(not error, error)", "pass"),
    ("'auxiliary_receipt'", "'attachment'"),
    ("pair.diagnostics_fd", "None"),
    ("validation_failure(final_report, stage, error)", "pass"),
    ("validate_all(final_report=report)", "validate_all()"),
    ("outcome['receipt'] = dict(build_id=result['build'][2], version=result['version'], prefix=result['prefix'])", "pass"),
    ("outcome['interrupted_at'] = 'receipt'", "pass"),
    ("outcome['interrupted_at'] = 'audit'", "pass"),
], extra=extended_checks)

contract("test_runner", "run_case", "...", [
    ("post_audit = 'INTERRUPTED'", "journal.fail('post-test integrity check failed')"),
], extra=case_boundaries)
contract("test_runner", "run_tests", """
...
for row in results:
    ...
    if stop.signal is None or runner_error:
        journal.fail("missing final installation audit")
...
""", [("stop.signal is None or runner_error", "True")], extra=forwarded)

contract("test_runner", "observe", """
policy = self.policy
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
""", [
    ("min(policy.expires, current.expires)", "min(self.host_expires, current.expires)"),
    ("min(policy.expires, current.expires)", "current.expires"),
    ("self.check_host(current, phase, now)", "pass"),
    ("now < self.case_expires[key]", "True"),
])
contract("test_policy", "policy_bytes", """
if system_policy_present():
    return SYSTEM_POLICY, read_policy(SYSTEM_POLICY, 0)
path = account_policy_path()
with account_directory(path) as fd:
    content = read_policy(path, UID, fd=fd)
    require(same_directory(path.parent, fd) and not system_policy_present(), "policy source changed")
    return path, content
""", [
    ("return SYSTEM_POLICY, read_policy(SYSTEM_POLICY, 0)", "pass"),
    ("read_policy(path, UID, fd=fd)", "read_policy(path, 0, fd=fd)"),
    ("not system_policy_present()", "True"),
])
contract("test_runner", "check_host", """
if (self.lost or current.path != self.policy.path or current.identifier != self.policy.identifier
        or now >= self.host_expires or now >= current.expires):
    self.lose_host(phase, now, current)
    raise ValueError("dedicated host permission lost")
""", [
    ("current.path != self.policy.path", "False"),
    ("now >= self.host_expires", "now > self.host_expires"),
    ("now >= current.expires", "now > current.expires"),
])
contract("test_runner", "lose_host", """
self.lost = True
for key in self.pending:
    self.block(key, "dedicated host permission lost", phase, now, current)
...
""", [("self.pending", "self.blocked")])
contract("test_runner", "authorize", """
...
try:
    current, now = policy.check(phase)
except ValueError:
    deny()
if remaining <= 0:
    raise TimeoutError("case deadline exceeded")
remaining = min(remaining, self.host_expires - now)
...
try:
    require(key not in self.blocked, "authorization already blocked")
    if bind:
        result = TestContext.bind(case, *bind, current.grants, now, remaining, blocked=self.blocked)
    else:
        result = intersect_permissions(case, current.grants, now, remaining, blocked=self.blocked)
except ValueError as error:
    self.block(key, str(error), phase, now, current)
    deny()
...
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
""", [
    ("self.check_host(current, phase, checked)", "pass"),
    ("min(remaining, self.host_expires - now)", "remaining"),
])

contract("test_runner", "prepare_tools", """
...
for name in plan.tools:
    ...
    result = {"name": name, "installation": reference(None), "available": False}
    try:
        validate()
        if name in primary:
            tool = installed.get(name)
            ...
        else:
            ...
            authorize()
            tool = install_aux(name, authorize, result)
            ...
        if tool:
            guard(tool.build[0] == name, "wrong managed test tool")
            ...
            tools[name] = tool
    except Denied as error:
        ...
    except KeyboardInterrupt:
        ...
        raise
    except Exception as error:
        ...
        raise
    finally:
        journal.tools.append(result)
        try:
            journal.emit("tool", **result)
        except (Exception, KeyboardInterrupt):
            journal.fail("tool evidence publication failed")
...
""", [
    ("journal.tools.append(result)", "pass"),
    ("journal.emit('tool', **result)", "pass"),
    ("journal.fail('tool evidence publication failed')", "pass"),
    ("install_aux(name, authorize, result)", "install_aux(name, authorize, {})"),
    ("{'name': name, 'installation': reference(None), 'available': False}",
     "{'name': name, 'installation': reference(None), 'available': True}"),
], extra=lambda t: sum(isinstance(n, ast.Call) and structure(n.func, ast.parse("journal.emit", mode="eval").body)
                       for n in ast.walk(t)) == 1)
contract("test_runner", "reconcile", """
...
if observed_tools != self.tools:
    self.fail("tool evidence mismatch")
return self.summary(plan, {k: v for k, v in rows.items() if k not in invalid})
""", [("observed_tools != self.tools", "False")])
contract("test_runner", "remember_failure", """
if reason not in errors:
    errors.append(reason)
return errors[0]
""", [("reason not in errors", "True")])
contract("test_runner", "fail", "self.error = remember_failure(self.errors, reason)",
         [("remember_failure(self.errors, reason)", "reason")])
contract("dev_engine", "validation_failure", """
report["success"] = False
reason = f"final {stage} validation failed: {type(error).__name__}"
report["runner_error"] = remember_failure(report["runner_errors"], reason)
""", [
    ("remember_failure(report['runner_errors'], reason)", "str(error)"),
    ("stage", "'test'"),
])
contract("test_runner", "failure", """
if type(error) is TimeoutError and error.args == ("case deadline exceeded",):
    return "case deadline exceeded"
if type(error) in (Mismatch, Unavailable, Unsafe, Denied):
    return redact(str(error))[:256] or type(error).__name__
return type(error).__name__
""", [("error.args == ('case deadline exceeded',)", "True"),
      ("redact(str(error))[:256]", "type(error).__name__")])

contract("kervlo", "process_snapshot", """
selection = ["-ax"] if target is None else ["-p", str(target)]
table = subprocess.check_output([system_tool("ps"), *selection, "-o", "uid=,pid=,ppid=,pgid=,stat="],
                                env={"LC_ALL": "C", "PATH": SYSTEM_PATH}, timeout=2, stderr=probe_stderr())
seen = set()
for row in table.splitlines():
    uid, pid, parent, group, state = row.split()
    require(all(field.isdigit() for field in (uid, pid, parent, group)), "malformed process snapshot")
    require(int(pid) not in seen, "duplicate process in snapshot")
    seen.add(int(pid))
    if target is not None and (int(pid) != target or int(uid) != os.getuid()):
        raise ChildProcessError("unexpected worker identity")
    if int(uid) != os.getuid():
        continue
    pattern = DARWIN_STATE if sys.platform == "darwin" else LINUX_STATE
    require(re.fullmatch(pattern, state), "invalid process state")
    if target is not None:
        require(not state.startswith(b"?"), "unknown targeted process state")
    yield int(pid), int(parent), int(group), state
""", [
    ("['-p', str(target)]", "['-ax']"),
    ("re.fullmatch", "re.match"),
    ("require(re.fullmatch(pattern, state), 'invalid process state')", "re.fullmatch(pattern, state)"),
    ("continue", "pass"), ("int(pid) != target", "False"),
    ("int(pid) not in seen", "True"), ("not state.startswith(b'?')", "True"),
])
contract("kervlo", "worker_state", """
...
for pid, parent, group, state in process_snapshot(child.pid if leader_only else None):
    if pid == child.pid:
        ...
        require(not state.startswith(b"?"), "unknown worker leader state")
        leader = state.startswith(b"Z")
    elif group == child.pid and not state.startswith(b"Z"):
        others = True
...
""", [
    ("child.pid if leader_only else None", "None"),
    ("not state.startswith(b'?')", "True"),
])
for field, valid, invalid in (
    ("DARWIN_STATE", (b"H", b"?", b"HE", b"?E", b"Z+", b"R<s+", b"UE"), (b"Q", b"EH", b"Zbad")),
    ("LINUX_STATE", (b"Ssl+", b"R<", b"Z", b"t", b"I"), (b"H", b"?E", b"ZR", b"Zbad")),
):
    pattern = ast.literal_eval(assignment("kervlo", field))
    check(all(re.fullmatch(pattern, value) for value in valid), "valid process state rejected")
    check(not any(re.fullmatch(pattern, value) for value in (*invalid, b"", b"+")), "invalid process state")


def native_terminal_contract(source):
    # Check the literal fixture only. Keep lookup and screen checks in their
    # respective preprocessor branches and reject commented-out comparisons.
    helper, _, branches = source.partition("#ifdef EXTENDED")
    screen, _, lookup = branches.partition("#else")
    lookup = lookup.partition("#endif")[0]
    return ("/*" not in source and "//" not in source
            and 'const char *expected = getenv("EXPECTED_CAP");' in helper
            and "assert(*expected++ == digits[*value >> 4]);" in helper
            and "assert(*expected++ == digits[*value & 15]);" in helper
            and 'verify_cap("clear");' in screen
            and "use_env(FALSE);" in lookup and "setupterm(NULL,1,&status)" in lookup
            and 'tigetnum("cols")==atoi(getenv("EXPECTED_COLS"))' in lookup
            and 'verify_cap("cup");' in lookup)


fixture_source = ast.literal_eval(assignment("test_native_sources", "CURSES"))
check(native_terminal_contract(fixture_source), "native terminfo comparison missing")
for comparison in ('verify_cap("clear");', 'verify_cap("cup");', 'tigetnum("cols")==atoi(getenv("EXPECTED_COLS"))',
                   "assert(*expected++ == digits[*value >> 4]);", "assert(*expected++ == digits[*value & 15]);"):
    check(fixture_source.count(comparison) == 1, "ambiguous native terminal control")
    check(not native_terminal_contract(fixture_source.replace(comparison, "1")), "native terminal mutation accepted")
    follow_up.append(("CURSES", comparison))

# Check inclusive ceilings in source together with the declared boundaries.
for key, limit in (("ENTRY_LIMIT", 32768), ("LEGACY_LIMIT", 4096), ("NAME_LIMIT", 128)):
    check(ast.literal_eval(assignment("test_probes_terminal", key)) == limit, f"wrong terminfo {key}")


contract("audit", "readelf_query", """
...
try:
    result = inspection_command([path, option], cwd="/", env=PROBE_ENV, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=20)
except (OSError, subprocess.SubprocessError) as error:
    ...
...
""", [("inspection_command", "subprocess.run")])
contract("host_tools", "resolve_host_path", """
...
while remaining:
    ...
    if stat.S_ISLNK(info.st_mode):
        ...
        try:
            target = Path(os.readlink(entry))
        except OSError as error:
            if observe is not None:
                reason = "observed host alias changed"
                raise HostPathError(reason, reason) from error
            raise
        ...
    elif remaining:
        ...
    else:
        return entry
...
""", [("raise HostPathError(reason, reason) from error", "raise error"),
      ('reason = "observed host alias changed"', "reason = str(error)")])
contract("host_tools", "host_file", """
try:
    resolved = resolve_host_path(path, observe=observe, check_link=check_link)
    try:
        info = resolved.lstat()
    except FileNotFoundError as error:
        if observe is not None:
            reason = "host file disappeared after resolution"
            raise HostPathError(reason, reason) from error
        raise
except FileNotFoundError as error:
    ...
check_host_permissions(resolved, info, selected=path)
...
""", [("raise HostPathError(reason, reason) from error", "raise error"),
      ('reason = "host file disappeared after resolution"', 'reason = "observed host alias changed"')])

contract("test_runtime", "cleanup_failure", """
if type(error) in (Unsafe, Mismatch):
    detail = str(error)
elif isinstance(error, OSError):
    detail = errno.errorcode.get(error.errno, "OSError")
else:
    detail = type(error).__name__
return f"{label}: {detail}"
""", [
    ("type(error) in (Unsafe, Mismatch)", "isinstance(error, ValueError)"),
    ("errno.errorcode.get(error.errno, 'OSError')", "str(error)"),
    ("type(error).__name__", "repr(error)"),
    ('return f"{label}: {detail}"', "return detail"),
])
contract("test_probes_terminal", "verify_tmux_directory", """
info = root.lstat()
guard(os.path.samestat(stamp, info) and stat.S_ISDIR(info.st_mode)
      and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
      "unsafe tmux directory")
""", [
    ("root.lstat()", "root.stat()"),
    ("os.path.samestat(stamp, info)", "True"),
    ("stat.S_ISDIR(info.st_mode)", "True"),
    ("info.st_uid == os.getuid()", "True"),
    ("stat.S_IMODE(info.st_mode) == 0o700", "True"),
])
contract("test_probes_terminal", "close", """
guard(self.process.poll() is None, "dedicated server exited before shutdown")
if self.identity is None:
    self.ready(cleaning=True)
self.call("kill-server", cleaning=True)
check(self.process.wait(timeout=5) == 0, "tmux shutdown failed")
with opened_directory(self.root, expected=self.stamp) as fd:
    verify_tmux_directory(self.root, self.stamp)
    info = lookup(self.socket, fd)
    stale = info is not None
    if stale:
        guard(self.identity is not None and stat.S_ISSOCK(info.st_mode)
              and info.st_uid == os.getuid() and info.st_nlink == 1
              and os.path.samestat(info, self.identity), "tmux socket changed before removal")
        os.unlink(self.socket.name, dir_fd=fd)
    verify_tmux_directory(self.root, self.stamp)
    guard(lookup(self.socket, fd) is None, "tmux socket not released")
self.rt.record(server_stopped=self.process.pid, socket_removed=True, socket_unlinked=stale)
""", [
    ("self.process.poll() is None", "True"),
    ("self.call('kill-server', cleaning=True)", "pass"),
    ("self.process.wait(timeout=5) == 0", "True"),
    ("opened_directory(self.root, expected=self.stamp)", "opened_directory(self.root)"),
    ("info = lookup(self.socket, fd)", "info = None"),
    ("info is not None", "True"),
    ("self.identity is not None", "True"),
    ("stat.S_ISSOCK(info.st_mode)", "True"),
    ("info.st_uid == os.getuid()", "True"),
    ("info.st_nlink == 1", "True"),
    ("os.path.samestat(info, self.identity)", "True"),
    ("os.unlink(self.socket.name, dir_fd=fd)", "pass"),
    ("os.unlink(self.socket.name, dir_fd=fd)", "os.unlink(self.socket)"),
    ("lookup(self.socket, fd) is None", "True"),
])
contract("test_probes_terminal", "terminal_env", """
...
rt.authorize()
rt.attempt()
try:
    expected = terminal_entry(rt, term, wide)
except PermissionError as error:
    ...
except ValueError as error:
    ...
extra = expected if consumer else {}
...
""", [("expected if consumer else {}", "{}")])
contract("test_probes_terminal", "terminal_entry", """
...
for directory in TERMINFO_DIRS.split(":"):
    ...
    for leaf in (term[0], f"{ord(term[0]):02x}"):
        ...
        try:
            path = host_file(candidate, observe=observe)
        except FileNotFoundError:
            ...
            continue
        ...
        guard(base in (root, aliases.get(directory)) and path.is_relative_to(base),
              "terminal entry escaped system database")
        entries[candidate] = path
    ...
    data = read_terminal(rt, root, base, entries, observed)
    values = entry_capabilities(data, wide)
    if values is None:
        raise Unavailable("required system terminal capabilities unavailable")
    rt.record(terminal_database=directory)
    return values
raise Unavailable("system terminal entry unavailable")
""", [
    ("path.is_relative_to(base)", "True"),
    ("raise Unavailable('required system terminal capabilities unavailable')", "continue"),
    ("aliases.get(directory)", "base"),
], extra=lambda t: not any(isinstance(n, ast.Call) and structure(n.func, ast.parse("rt.run", mode="eval").body)
                           for n in ast.walk(t)))


def omit_pre_read(tree):
    # Select the descriptor check by its relation to the read, not by its index.
    check_call, = ast.parse("validate(fd)").body
    read, = ast.parse("data = os.read(fd, ENTRY_LIMIT + 1)").body
    block, = (n for n in ast.walk(tree) if isinstance(n, ast.Try) and any(structure(s, read) for s in n.body))
    operation, = (s for s in block.body if structure(s, read))
    first, = (s for s in block.body if structure(s, check_call) and s.lineno < operation.lineno)
    replace_node(block, first, ast.Pass())


contract("test_probes_terminal", "read_terminal", """
path = next(iter(entries.values()))
expected = observed[path]
def validate(fd=None):
    guard(resolve_host_path(root) == base and all(host_file(alias) == target for alias, target in entries.items()),
          "terminal database alias changed")
    for component, stamp in observed.items():
        guard(terminal_stamp(component.lstat()) == terminal_stamp(stamp), "terminal database path changed")
    if fd is not None:
        actual = os.fstat(fd)
        check_host_permissions(path, actual)
        guard(terminal_stamp(actual) == terminal_stamp(expected), "terminal database file changed")
rt.authorize()
try:
    validate()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except PermissionError as error:
        validate()
        raise Unavailable("system terminal entry inaccessible") from error
    try:
        validate(fd)
        data = os.read(fd, ENTRY_LIMIT + 1)
        guard(len(data) == min(expected.st_size, ENTRY_LIMIT + 1), "short terminal database read")
        validate(fd)
    finally:
        os.close(fd)
    for component, stamp in observed.items():
        prior = rt.pinned.setdefault(component, stamp)
        guard(terminal_stamp(prior) == terminal_stamp(stamp), "changed terminal input")
    rt.boundary()
    return data
except (ValueError, OSError) as error:
    raise Unsafe("terminal database changed during verification") from error
""", [
    ("os.O_NOFOLLOW", "0"), ("os.O_NONBLOCK", "0"), omit_pre_read,
    ("host_file(alias) == target", "True"), ("terminal_stamp(component.lstat())", "terminal_stamp(stamp)"),
    ("check_host_permissions(path, actual)", "pass"), ("terminal_stamp(actual)", "terminal_stamp(expected)"),
    ("os.close(fd)", "pass"), ("rt.pinned.setdefault(component, stamp)", "stamp"),
    ("os.read(fd, ENTRY_LIMIT + 1)", "os.read(fd, ENTRY_LIMIT)"),
])
contract("test_probes_terminal", "entry_capabilities", r"""
if not 12 <= len(data) <= ENTRY_LIMIT:
    return None
...
if magic not in (282, 542) or not 2 <= names <= NAME_LIMIT or min(flags, numbers, strings, size) < 0:
    return None
start = 12 + names
if start > len(data) or data.find(b"\0", 12, start) != start - 1:
    return None
width = 2 if magic == 282 else 4
...
if table + size > len(data) or strings <= index:
    return None
base_end = table + size
if base_end == len(data):
    if magic == 282 and base_end > LEGACY_LIMIT:
        return None
elif not valid_extension(data, base_end, width):
    return None
...
if any(value < -2 or value >= size for value, in struct.iter_unpack("<h", data[offsets:table])):
    return None
...
if end <= table + offset:
    return None
values = {"EXPECTED_CAP": data[table + offset:end].hex()}
...
return values
""", [
    ("strings <= index", "False"), ("end <= table + offset", "False"),
    ("base_end > LEGACY_LIMIT", "base_end >= LEGACY_LIMIT"),
    ("base_end == len(data)", "magic == 282"),
    ("not valid_extension(data, base_end, width)", "False"),
    ("2 if magic == 282 else 4", "2"),
    ("12 <= len(data) <= ENTRY_LIMIT", "12 <= len(data) < ENTRY_LIMIT"),
    ("2 <= names <= NAME_LIMIT", "2 <= names < NAME_LIMIT"),
    (r"data.find(b'\0', 12, start) != start - 1", r"data.find(b'\0', 12, start) > start - 1"),
    ("value >= size", "value > size"),
])
contract("test_probes_terminal", "valid_fields", """
...
if numeric + numbers * width > len(data) or any(data[start + flags:numeric]):
    return False
if any(flag not in (0, 1, 254) for flag in data[start:start + flags]):
    return False
...
""", [
    ("(0, 1, 254)", "(0, 1, 254, 255)"),
    ("any(data[start + flags:numeric])", "False"),
])
contract("test_probes_terminal", "valid_extension", r"""
...
if start + 10 > len(data) or any(data[end:start]):
    return False
...
if table + size != len(data) or not valid_fields(data, start, flags, numbers, width):
    return False
...
for offset, in struct.iter_unpack("<h", data[offsets:offsets + 2 * strings]):
    if offset in (-1, -2):
        continue
    if offset != cursor - table:
        return False
    ...
if items != count + used:
    return False
names = cursor
for offset, in struct.iter_unpack("<h", data[offsets + 2 * strings:table]):
    if offset != cursor - names:
        return False
    end = data.find(b"\0", cursor)
    if end <= cursor:
        return False
    cursor = end + 1
return cursor == len(data)
""", [
    ("start + 10", "start + 8"), ("table + size != len(data)", "table + size > len(data)"),
    ("count + used", "count"), ("offset != cursor - table", "False"),
    ("offset != cursor - names", "False"), ("end <= cursor", "end < cursor"),
    ("cursor == len(data)", "True"),
])


def move_statement(tree, source, destination):
    statement, = ast.parse(source).body
    match, = (n for n in tree.body if structure(n, statement))
    tree.body.remove(match)
    if destination == "after return":
        tree.body.append(match)
    else:
        check(destination in ("def decoy():", "if False:", "string"), "unknown destination")
        decoy = repr(source) if destination == "string" else f"{destination}\n    {source}"
        tree.body[:0] = ast.parse(decoy).body


def reverse_renewal(tree):
    check_host, = ast.parse("self.check_host(current, phase, now)").body
    renew, = ast.parse("self.host_expires = min(policy.expires, current.expires)").body
    first, = (i for i, n in enumerate(tree.body) if structure(n, check_host))
    second, = (i for i, n in enumerate(tree.body) if structure(n, renew))
    tree.body[first], tree.body[second] = tree.body[second], tree.body[first]


final_check = "validate_all(final_report=report)"
ordering = [
    ("test_runner", "observe", reverse_renewal),
    ("test_runner", "observe", lambda t: move_statement(t, "self.check_host(current, phase, now)", "def decoy():")),
    ("test_runner", "remember_failure", lambda t: substitute(t, "errors.append(reason)", "pass")),
    ("dev_engine", "validation_failure", lambda t: substitute(
        t, "report['runner_error'] = remember_failure(report['runner_errors'], reason)", "pass")),
    ("dev_engine", "extended", lambda t: substitute(t, final_check, "pass")),
    ("dev_engine", "extended", lambda t: move_statement(t, final_check, "after return")),
    ("dev_engine", "extended", lambda t: move_statement(t, final_check, "def decoy():")),
    ("dev_engine", "extended", lambda t: move_statement(t, final_check, "if False:")),
    ("dev_engine", "extended", lambda t: move_statement(t, final_check, "string")),
    ("dev_engine", "extended", lambda t: t.body.insert(0, ast.parse("if True: return None").body[0])),
    ("test_runner", "observe", lambda t: t.body.extend(ast.parse("self.check_host(current, phase, now)").body)),
]
for module, method, change in ordering:
    reject(function(module, method), predicates[module, method], change, method)

check(len(revision_controls) == 72 and len(controls) == 194 + len(revision_controls)
      and len(follow_up) == 130 + revision_mutations, "missing regression controls")
print(f"N04: {len(keys)} registrations, 6 probes, 3 invalid registries, 1 wrong binding, "
      f"{len(controls)} guards ({guard_count} mutations), {len(follow_up)} PR follow-up mutations, "
      f"{len(ordering)} ordering and scope mutations, {len(predicates)} positive controls")

# Issue #25 R01. Only exhausted trusted searches signal absence.
check(suite(function("apple_server", "candidate"), """
...
second = candidate_path(developer, "Library/PrivateFrameworks" / suffix)
if second:
    ...
    return f"{provider} PrivateFrameworks", *second
raise MissingServer(f"missing Apple debugserver for {developer} (SDK {sdk})")
"""), "#25 R01: missing server classification")


path_error, = (n for n in modules["host_tools"].body if isinstance(n, ast.ClassDef) and n.name == "HostPathError")
check(suite(nested(path_error, "__init__"), """
super().__init__(message)
self.reason = reason
"""), "R14: keep the safe reason independent of the full error message")


def swallow_integrity_error(tree):
    outer, = (stmt for stmt in tree.body if isinstance(stmt, ast.Try))
    outer.handlers[0].type = ast.Name(id="ValueError", ctx=ast.Load())


contract("test_native", "server_candidate", """
if rt.system == "Linux":
    return rt.command("lldb-server").resolve(strict=True), None
...
selected = False
...
try:
    ...
    requested = developer, sdk
    expected = previous.anchors if previous is not None else None
    developer, sdk, anchors = server_roots(*requested, expected=expected)
    stage = "candidate path or link"
    try:
        provider, chosen, path, walk = candidate(developer, sdk)
    except MissingServer:
        if server_roots(*requested, expected=anchors) != (developer, sdk, anchors):
            raise Unsafe("Apple developer or SDK changed during search")
        if previous is not None:
            confirm_absence(previous)
        raise
    selected = True
    paths = developer, sdk, chosen, path
    before = tuple(map(file_identity, paths))
    ...
    digest = checked_tool_digest(path, {})
    if (server_roots(*requested, expected=anchors) != (developer, sdk, anchors)
                or tuple(map(file_identity, paths)) != before
                or candidate(developer, sdk) != (provider, chosen, path, walk)):
        raise Unsafe("Apple debugserver changed during verification")
except MissingServer as error:
    if selected:
        raise Unsafe("Apple debugserver disappeared during verification") from error
    raise Unavailable("Apple debugserver absent") from error
except Mismatch as error:
    raise Unsafe(f"Apple debugserver {stage} check failed") from error
except HostPathError as error:
    raise Unsafe(f"Apple debugserver {stage}: {error.reason}") from error
except (OSError, ValueError, RuntimeError, Unavailable) as error:
    raise Unsafe(f"Apple debugserver {stage} failed: {type(error).__name__}") from error
...
return path, AppleServer(developer, sdk, provider, chosen, path, rt.arch, before, digest, walk, anchors)
""", [swallow_integrity_error, ("previous.anchors", "None"), ("confirm_absence(previous)", "pass"),
      ("selected", "False"),
      ('raise Unavailable("Apple debugserver absent") from error', 'raise Unsafe("changed") from error'),
      ("(provider, chosen, path, walk)", "(provider, chosen, path, ())"),
      ("AppleServer(developer, sdk, provider, chosen, path, rt.arch, before, digest, walk, anchors)", "path"),
      ("error.reason", "str(error)"), ("error.reason", "type(error).__name__"),
      ('raise Unsafe(f"Apple debugserver {stage}: {error.reason}") from error',
       'raise Unavailable("Apple debugserver absent") from error')])
contract("apple_server", "server_roots", """
seen = {}
if expected is not None:
    prior_developer, prior_sdk, entries, _, _ = expected
    boundary((developer, sdk) == (prior_developer, prior_sdk), "developer or SDK selection changed")
    pinned = dict(entries)
def observe(entry, info):
    stamp = trust(info) if stat.S_ISDIR(info.st_mode) else identity(info)
    if expected is not None:
        boundary(pinned.get(entry) == stamp, "developer or SDK path changed")
    boundary(seen.setdefault(entry, stamp) == stamp, "developer or SDK component replaced")
tools = host_directory(developer, observe=observe)
platform = host_directory(sdk, observe=observe)
anchors = developer, sdk, tuple(seen.items()), file_identity(tools), file_identity(platform)
boundary(expected is None or anchors == expected, "developer or SDK identity changed")
return tools, platform, anchors
""", [("identity(info)", "trust(info)"), ("tuple(seen.items())", "()"), ("anchors == expected", "True")])
server, = (n for n in modules["apple_server"].body if isinstance(n, ast.ClassDef) and n.name == "AppleServer")
check(structure(server.decorator_list, ast.parse("@dataclass(frozen=True)\nclass Server: pass").body[0].decorator_list)
      and [n.target.id for n in server.body if isinstance(n, ast.AnnAssign)] ==
      ["developer", "sdk", "provider", "candidate", "path", "arch", "identity", "sha256", "walk", "anchors"]
      and all(n.value is None or isinstance(n.value, ast.Tuple) for n in server.body if isinstance(n, ast.AnnAssign))
      and not any(isinstance(n, ast.FunctionDef) and n.name == "__eq__" for n in server.body),
      "R13: preserve value comparison of the complete immutable selection")
debugger = function("test_native", "debugger")


def repeats_selection(tree):
    return len(calls_to(tree, "server_candidate")) == 2 and suite(tree, """
...
selection = server_candidate(rt)
candidate = selection[0]
...
if attach:
    actions = [begin, stopped, b"process detach\\n", b"quit\\n"]
    ...
else:
    actions = [b"target create ./debug\\n", b"breakpoint set --name caller\\n", begin, stopped,
               b"thread step-in\\n", b"frame variable value\\n", b"thread backtrace\\n", b"thread step-over\\n",
               b"frame variable value\\n", b"continue\\n", b"quit\\n"]
    ...
output = rt.pty([lldb, "-x", "--no-use-colors"], env={"TERM": "dumb"},
                steps=[(prompt, action) for action in actions], stages=stages, abort=abort, attempt_step=begin)
...
""") and suite(nested(tree, "begin"), """
...
if not os.path.samestat(original, target.lstat()):
    raise Unsafe("debug input changed")
if server_candidate(rt, selection[1]) != selection:
    raise Unsafe("debug server selection changed")
...
""")


check(repeats_selection(debugger), "#25 R01: repeat and compare the entire selection before launch or attach")
reject(debugger, repeats_selection, lambda t: substitute(t, "server_candidate(rt, selection[1]) != selection", "False"),
       "R08: missing second selection")
reject(debugger, repeats_selection, lambda t: substitute(t, "server_candidate(rt, selection[1])", "server_candidate(rt)"),
       "R13: previous selection not passed to the second lookup")
reject(debugger, repeats_selection, lambda t: substitute(t, "server_candidate(rt, selection[1]) != selection",
                                                         "server_candidate(rt, selection[1])[0] != candidate"),
       "R13: second lookup compared only paths")
abort_handler, = (node for node in ast.walk(function("test_runtime", "_pty"))
                  if isinstance(node, ast.FunctionDef) and node.name == "on_abort")
check(suite(abort_handler, """
if error is not None:
    try:
        abort_terminal(child, master, data, abort)
    except (Exception, KeyboardInterrupt) as failure:
        if isinstance(error, Unsafe):
            self.launch_failures.append("terminal abort failed")
        else:
            raise Unsafe("terminal abort failed") from failure
"""), "R13: preserve the first integrity error if PTY cleanup also fails")
contract("apple_server", "candidate_path", """
...
for part in relative.parts:
    path /= part
    entry = resolved / part
    try:
        info = entry.lstat()
    except FileNotFoundError:
        recheck()
        return None
    observe(entry, info)
    if path == chosen:
        resolved = host_file(path, executable=True, observe=observe, check_link=check_link)
    else:
        resolved = host_directory(path, observe=observe, check_link=check_link)
    boundary(inside(resolved, root), "search root escape")
recheck()
return path, resolved, tuple(seen.items())
""", [("observe(entry, info)", "pass"), ("inside(resolved, root)", "True")])
check(suite(function("apple_server", "boundary"), """
if not valid:
    raise HostPathError(f"Apple debugserver: {reason}", reason)
"""), "R08: pass a fixed boundary reason without private paths")


# Issue #25 R04. A launcher or workspace alone cannot establish use.
contract("test_runtime", "attempt", """
self.remaining()
self.check_expiry()
self.attempted = True
""", [("self.check_expiry()", "pass"), ("self.attempted = True", "pass")])
check(suite(function("test_runner", "execute"), """
registry()[runtime.fixture](runtime)
...
runtime.checkpoint(force=True)
"""), "#25 R04: final required checkpoint")
check(any(suite(n, """
...
self.authorize()
progress.check_time()
check(len(reply) <= 1024, "oversized PTY input")
self.remaining()
self.check_expiry()
written = os.write(master, reply)
if written and step[1] is attempt_step:
    self.attempted = True
check(written == len(reply), "PTY input incomplete")
...
""") for n in ast.walk(function("test_runtime", "_pty")) if isinstance(n, ast.If)),
      "#25 R04: defer debugger attempt until the authorized PTY write")
for method in ("server_candidate", "debugger"):
    commands = [call for call in ast.walk(function("test_native", method))
                if isinstance(call, ast.Call) and ast.unparse(call.func) == "rt.run"]
    check(commands and all(any(kw.arg == "setup" and ast.literal_eval(kw.value) is True for kw in call.keywords)
                           for call in commands), "#25 R04: distinguish debugger preparation")
sequence("test_runner", "bind_equipment", "runtime.authorize()", "runtime.attempt()", "equipment_file(path, name)")
sequence("test_probes_transfer", "loopback", "rt.authorize()", "rt.attempt()", "socket.socket()")
sequence("test_probes_transfer", "repo_init", "rt.authorize()", "rt.attempt()", "mirror_directories(mirror)")
print("Issue #25: Apple server trust, fresh receipts, authorization attempts and auxiliary validation")

terminal = function("test_verdicts", "terminal_results")
check(contains(terminal, "check_tool_inputs(item, receipts[name])"), "PR #28: missing tool input check")
check(contains(terminal, 'tests["schema"] == 2 or any("attempted" in row for row in tests["cases"])'),
      "PR #28: v2 cannot omit all attempts")

# PR #26 R12. Identity with a bool excludes absent keys, null, numbers and strings.
contract("test_verdicts", "terminal_results", """
...
for item in tests["tools"]:
    ...
    if tests["schema"] == 2:
        check_tool_inputs(item, receipts[name])
        ...
    available.add(name)
...
has_attempts = tests["schema"] == 2 or any("attempted" in row for row in tests["cases"])
passed, omitted = set(), set()
for row in tests["cases"]:
    label = row["package"] + "/" + row["id"]
    ...
    if has_attempts:
        require(row.get("attempted") is (label in local), f"summary.tests.{label}: inconsistent attempt")
    if label in local:
        ...
        passed.add(label)
    else:
        ...
        check_exclusion(run, label, row)
        omitted.add(label)
...
require(passed == local and omitted == denied, "Incomplete terminal results")
return passed, omitted
""", [
    ("check_tool_inputs(item, receipts[name])", "pass"),
    ('any("attempted" in row for row in tests["cases"])', 'all("attempted" in row for row in tests["cases"])'),
    ('tests["schema"] == 2 or any("attempted" in row for row in tests["cases"])',
     'any("attempted" in row for row in tests["cases"])'),
    ('has_attempts = tests["schema"] == 2 or any("attempted" in row for row in tests["cases"])', 'has_attempts = False'),
    ('row.get("attempted") is (label in local)', 'row.get("attempted") == (label in local)'),
    ('row.get("attempted")', 'row.get("attempted", False)'),
    ('row.get("attempted") is (label in local)', 'True'),
])
check(contains(function("local_report", "read_report"), 'local_cases(plan["policy"] == LOCAL_MIRROR_ID)')
      and suite(function("local_report", "local_cases"), """
...
if mirror:
    allowed.add("repo/client")
return allowed
""") and contains(function("test_runner", "run_case"), "runtime is not None and runtime.attempted"),
      "R12: preserve the selected policy partition and real case attempts")

# PR #26 R09. Inspect the isolated launcher as data. No exec path may
# bypass the ready/permission exchange, even on a timeout or EOF.
def gated_child(tree):
    return len(matches_in(tree, ast.parse("os.execv", mode="eval").body)) == 1 and suite(tree, """
...
ready = int(sys.argv[3])
os.set_inheritable(ready, False)
cwd = os.stat(".")
if (cwd.st_dev, cwd.st_ino) != (int(sys.argv[4]), int(sys.argv[5])):
    sys.exit(125)
with selectors.DefaultSelector() as selector:
    selector.register(ready, selectors.EVENT_READ)
    os.write(ready, b"R")
    if not selector.select(10) or os.read(ready, 1) != b"G":
        sys.exit(125)
try:
    os.execv(sys.argv[6], sys.argv[6:])
except BaseException:
    os.write(ready, b"E")
    raise
""")


launcher = ast.parse(child_source)
check(gated_child(launcher), "R09: child must await an explicit grant")
for before, after in (
    ('os.read(ready, 1) != b"G"', "False"),
    ("not selector.select(10)", "False"),
    ('if not selector.select(10) or os.read(ready, 1) != b"G": sys.exit(125)', "pass"),
    ('os.write(ready, b"R")', 'os.execv(sys.argv[6], sys.argv[6:])'),
):
    altered = deepcopy(launcher)
    substitute(altered, before, after)
    check(not gated_child(ast.parse(ast.unparse(altered))), "R09: accepted unsafe launcher")


def single_handoff(tree):
    writes = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute)
              and n.attr == "attempted" and isinstance(n.ctx, ast.Store)]
    calls = Counter(ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call))
    return (len(writes) == 1 and not calls["self.attempt"] and calls["parent.send"] == 1
            and calls["subprocess.Popen"] == calls["before_spawn"] == 1)


def early_attempt(tree):
    tree.body.insert(0, ast.parse("self.attempted = True").body[0])


def bypass_final(tree):
    permission, = (node for node in ast.walk(tree) if isinstance(node, ast.If)
                   and ast.unparse(node.test) == "expected == b'R'")
    substitute(permission, "self.checkpoint(force=True)", "pass")


contract("test_runtime", "start", """
guard(cleanup == self.cleaning, "command outside its execution or cleanup phase")
...
child = None
try:
    parent, peer = socket.socketpair()
    with parent, peer, selectors.DefaultSelector() as selector:
        parent.setblocking(False)
        selector.register(parent, selectors.EVENT_READ)
        child = subprocess.Popen([sys.executable, "-I", "-S", "-B", "-c", _CHILD,
                                  "tty" if tty else "pipe", str(LIMITS["disk"]), str(peer.fileno()),
                                  str(stamp.st_dev), str(stamp.st_ino), *argv],
                                 cwd=directory, env=values, start_new_session=True, umask=0o077,
                                 pass_fds=(peer.fileno(),), **streams)
        self.children.append(child)
        peer.close()
        end = time.monotonic() + 5
        for expected in (b"R", b""):
            while not selector.select(.05):
                guard(time.monotonic() < end, "launcher setup timeout")
                if not cleanup:
                    self.checkpoint()
                    self.check_expiry()
            response = parent.recv(2)
            if expected == b"" and response == b"E":
                raise Mismatch("test program exec failed")
            guard(response == expected, "launcher setup or protocol failed")
            if expected == b"R":
                if before_spawn:
                    before_spawn()
                if cleanup:
                    self.boundary()
                else:
                    self.checkpoint(force=True)
                guard(requested.resolve(strict=True) == directory and os.path.samestat(stamp, directory.lstat()),
                      "command directory replaced")
                guard(time.monotonic() < end, "launcher permission timeout")
                if not cleanup:
                    self.remaining()
                    self.check_expiry()
                    self.stop.check()
                try:
                    sent = parent.send(b"G")
                except OSError as error:
                    raise Unsafe("launcher permission send failed") from error
                guard(sent == 1, "launcher permission not delivered")
                if not cleanup and not setup:
                    self.attempted = True
                if not cleanup:
                    self.stop.check()
    self.record(pid=child.pid, program=Path(argv[0]).name, pty=tty, cleanup=cleanup)
    return child
except BaseException:
    if child is not None:
        self.abandon(child)
    raise
""", [
    early_attempt,
    ('expected == b"R"', "True"),
    ("response == expected", "True"),
    bypass_final,
    ("os.path.samestat(stamp, directory.lstat())", "True"),
    ("sent == 1", "True"),
    ("not cleanup and not setup", "True"),
    ("self.abandon(child)", "pass"),
], extra=single_handoff)
contract("test_runtime", "abandon", """
try:
    release(child)
    self.children.remove(child)
except (Exception, KeyboardInterrupt) as error:
    self.launch_failures.append(cleanup_failure("launcher", error))
for stream in (child.stdout, child.stderr):
    ...
""", [("release(child)", "pass"), ("self.children.remove(child)", "pass")])
check(suite(function("test_runtime", "close"), """
self.cleaning = True
failures = self.launch_failures
...
guard(not failures, "resource cleanup failed: " + ", ".join(failures))
self.boundary()
""") and contains(function("test_probes_transfer", "wget"), 'rt.run([*args, f"ftp://{host}:{port}/fixture"])')
      and "wget-ftp" not in ast.literal_eval(assignment("test_contracts", "INPUT_FILES")),
      "R09: retain cleanup failures and start FTP without prior equipment access")
print("PR #26: checked launcher, execution handoff, failed startup cleanup and terminal attempt flags")


# Issue #27. Count the independent registry partitions, then pin the
# decisions and both callers to the guards that make those counts meaningful.
fixed = ast.literal_eval(assignment("test_verdicts", "LOCAL_EXCLUSIONS"))
registered = ast.literal_eval(assignment("test_contracts", "CONTRACTS")).values()
catalog = {f"{p}/{key}" for p, key, *_ in registered}
packages = sorted({p for p, *_ in registered})
git_cases = {label for label in catalog if label.startswith("git/")}
mirror = fixed - {"repo/client"}
check(fixed == set(needed) and len(packages) == 26 and len(catalog) == 65
      and len(catalog - fixed) == 56 and len(catalog - mirror) == 57
      and "repo/client" in catalog - mirror and len(git_cases) == 4
      and git_cases - fixed == {"git/commit", "git/roundtrip"}, "wrong coverage partitions")
check(fixed != mirror | {"git/commit"} and len(fixed) == len(mirror | {"git/commit"}),
      "same-size substitution control")
for profile, value in (("LOCAL_ID", "n07-linux-local"), ("LOCAL_MIRROR_ID", "n07-linux-local-mirror"),
                       ("ALL_ID", "n07-linux-all")):
    check(ast.literal_eval(assignment("test_verdicts", profile)) == value, "profile drift")
sequence("test_install", "prepare", "roots = args.names or index.names()", "if name in roots",
         "test_plan(selected,", "policy.watch(tests)")
sequence("test_runner", "selection", "if plan.level == 'acceptance':", "in self.equipment}",
         "in self.grants.items()", "grant.target, grant.granted, grant.expires", "self.permissions.first.items()",
         "identity_hash(authority)", "'schema': 2 if evidence else 1")
sequence("test_runner", "summary", "if item is None:", "'status': None", "cases.append(item)",
         "'schema': 2 if plan.level == 'acceptance' else 1")
sequence("dev_engine", "run_engine", "selection = json.loads(json_line(request.selection()))",
         "options, selection)", "initial['tests'] = selection", "run_fingerprint = identity_hash(initial)",
         "evidence.append('run.json', stream, json_line(initial), publication=command_state)", "tests = extended(", "finalize_run(")

start = len(follow_up)
contract("test_verdicts", "full_request", "return not names or set(names) == PACKAGES", [
    ("not names", "False"), ("set(names) == PACKAGES", "len(names) == 26"),
    ("set(names) == PACKAGES", "names == sorted(PACKAGES)"),
])
contract("test_verdicts", "exclusions", """
if profile == LOCAL_ID:
    return LOCAL_EXCLUSIONS
if profile == LOCAL_MIRROR_ID:
    return LOCAL_EXCLUSIONS - {"repo/client"}
return set()
""", [
    ('LOCAL_EXCLUSIONS - {"repo/client"}', "LOCAL_EXCLUSIONS"),
    ('LOCAL_EXCLUSIONS - {"repo/client"}', 'LOCAL_EXCLUSIONS - {"git/ssh"}'),
    ('return set()', 'return LOCAL_EXCLUSIONS'),
])
contract("test_verdicts", "verdicts", """
names = run["requested_names"]
if historical:
    full = not names or len(names) == 26
    total = len(run["tests"]["cases"])
    if not valid:
        total = 65 if full else len({(entry[0], entry[3]) for entry in run["tests"]["cases"]})
    required = total - len(excluded)
else:
    full = full_request(names)
    total = len(CASES)
    required = sum(full or label.split("/")[0] in names for label in CASES) - len(excluded)
success = valid and passed == required > 0
policy = dict(status="PASS" if success else "FAIL", required=required, passed=passed, excluded=len(excluded))
if not full:
    acceptance = dict(status="NOT_EVALUATED")
else:
    status = "FAIL"
    if success and excluded:
        status = "INCOMPLETE"
    elif success and run["tests"]["policy"] == ALL_ID and passed == total:
        status = "PASS"
    acceptance = dict(status=status, required=total, passed=passed)
return dict(policy_result=policy, full_acceptance=acceptance)
""", [
    ("full_request(names)", "True"), ("passed == required > 0", "passed == required"),
    ("valid and passed == required > 0", "passed > 0"), ("success and excluded", "excluded"),
    ('run["tests"]["policy"] == ALL_ID', "True"), ("passed == total", "True"),
    ('dict(status="NOT_EVALUATED")', 'dict(status="PASS")'),
])
contract("dev_engine", "report_model", """
...
if tests is None:
    return report
report["tests"] = dict(tests)
if initial["tests"]["level"] == "acceptance":
    ...
    try:
        scope = verify_plan(run, wire)
        excluded = scope.excluded
        labels = confirmed_labels(run, wire["tests"]["cases"], excluded)
        report["tests"]["confirmed_labels"] = wire["tests"]["confirmed_labels"] = sorted(labels)
        confirmed = len(labels)
        report["tests"]["confirmed_exclusions"] = confirmed
        wire["tests"]["confirmed_exclusions"] = confirmed
        computed = verify_evidence(run, wire, scope)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        report["tests"]["evidence_error"] = str(error) if isinstance(error, ValueError) else "Malformed test evidence"
        computed = verdicts(run, tests["passed"], excluded, False)
    report["tests"].update(computed)
    success = computed["policy_result"]["status"] == "PASS"
else:
    success = tests.get("success")
if not success and status == "PASS":
    unmet = "policy_result" in report["tests"] and "evidence_error" not in report["tests"]
    report.update(status="FAIL", reason="required tests did not pass" if unmet else "required test evidence incomplete")
return report
""", [
    ("verify_plan(run, wire)", "None"), ("verify_evidence(run, wire, scope)", "tests"),
    ('verdicts(run, tests["passed"], excluded, False)', 'verdicts(run, tests["passed"], excluded, True)'),
    ('computed["policy_result"]["status"] == "PASS"', 'tests["success"]'),
    ('tests.get("success")', "True"), ('not success and status == "PASS"', "not success"),
])
contract("local_report", "read_report", """
...
require(plan["policy"] in (LOCAL_ID, LOCAL_MIRROR_ID) and full_request(run["requested_names"]),
        "Expected a full local Linux acceptance run")
...
scope = verify_plan(run, report)
computed = verify_evidence(run, report, scope)
...
if plan["schema"] == 1:
    require(fields.isdisjoint(tests) and {"denials", "authority_digest"}.isdisjoint(plan)
            and report["status"] == "FAIL" and report["reason"] == "required test evidence incomplete",
            "Invalid legacy result")
    ...
else:
    require(report["status"] == "PASS" and report["reason"] is None
            and all(identity_hash(tests[key]) == identity_hash(value) for key, value in computed.items()),
            "Contradictory verdict")
    ...
...
""", [
    ("verify_evidence(run, report, scope)", "{}"), ('plan["schema"] == 1', "True"),
    ("fields.isdisjoint(tests)", "True"), ('report["status"] == "FAIL"', "True"),
    ('report["reason"] is None', "True"), ("identity_hash(tests[key]) == identity_hash(value)", "True"),
])
contract("dev_engine", "finalize_run", """
stop.command.summary_attempted = True
stop.command.publishing = "summary.json", "prepare"
for retry in (False, True):
    signum = stop.signal
    ...
    stop.command.report = report
    ...
    try:
        publish_reports(run_fd, files, validate, stop.check if signum is None else lambda: None, stop.command, retain=stop.command.integrated)
    except KeyboardInterrupt:
        if stop.command.integrated or retry or stop.signal is None:
            raise
        continue
    break
stop.command.originals["summary.json"] = digest(files["summary.json"])
stop.command.text_identity = digest(files["summary.txt"])
stop.command.publishing = None
if report["interruption"]:
    return 130
return 0 if report["status"] == "PASS" else 1
""", [
    ("stop.check if signum is None else lambda: None", "lambda: None"),
    ('return 130', 'return 1'), ('report["status"] == "PASS"', "True"),
    ('digest(files["summary.json"])', '{}'),
])
contract("dev_records", "commit", """
...
if self.verify:
    value["verification"] = write_record(self.fd, "verify.json", value)
...
expected = write_record(self.fd, private, value)
...
try:
    if code == 0:
        self.compare()
    self.validate()
    self.pair.validate()
    originals = validate_result(self.fd, marker, record(self.fd, private, expected), exact=True, guide=self.guide)
    if "summary.json" in originals:
        self.report = originals["summary.json"]
    ...
    if code == 0 and self.integrated:
        self.boundary()
        self.validate()
        self.pair.validate()
        validate_result(self.fd, marker, record(self.fd, private, expected), exact=True)
        current = os.stat(private, dir_fd=self.fd, follow_symlinks=False)
        require(os.path.samestat(stamp, current) and stamp.st_ctime_ns == current.st_ctime_ns,
                "completion replaced during final checks")
    if code != 130:
        self.stop.check()
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    try:
        checkpoint = (lambda: self.before_completion(code)) if code != 130 else None
        publish_once(self.fd, private, "complete.json", checkpoint)
        self.stop.published = True
        self.code = code
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)
finally:
    ...
...
""", [
    ("self.stop.published = True", "pass"), ("self.stop.check()", "pass"),
    ("signal.SIG_BLOCK", "signal.SIG_UNBLOCK"), ("signal.SIG_SETMASK", "signal.SIG_BLOCK"),
    ("self.compare()", "pass"), (lambda tree: replace_node(tree, next(n for n in tree.body if isinstance(n, ast.Try)).body[1], ast.Pass())),
    ("self.code = code", "self.code = 0"),
])


def single_summary(tree):
    # On integrated success omit the failure, routine policy and removal
    # branches. Include both test levels and the ID. Wraps need a real TTY.
    append = ast.parse("lines.append", mode="eval").body
    sites = len(matches_in(tree, append))
    # PR-R126. Never replace the assembled lines with clipped copies.
    writes = [node for node in ast.walk(tree)
              if isinstance(node, ast.Name) and node.id == "lines" and isinstance(node.ctx, ast.Store)]
    return len(writes) == 1 and len(calls_to(tree, "print")) == 2 and sites - 3 + 1 + 1 == 16


contract("dev_records", "display", """
output = sys.stdout
try:
    for (build, _, _), count in self.observations.items():
        package = build[0] if build[0] in self.display_progress.plan else "a helper"
        self.warning(f"Warning: optional interpreter unavailable for {package}\\n")
        if count > 1:
            self.warning(f"  {count - 1} additional observations\\n")
    if self.publication_failure:
        self.warning(publication_detail(self.publication_failure) + "\\n")
    self.display_progress.finish()
    if output is None:
        raise OSError("standard output unavailable")
    identifier = self.pair.logs.name
    interactive = self.display_progress.stdout_tty
    print(("Run " if interactive else "RUN_ID=") + identifier, file=output, flush=True)
    lines = []
    ...
    report = self.report or {}
    if self.code:
        run = {key: value for key, value in (self.initial or {}).items() if key != "host_diagnostics"}
        for line in failure_lines(self.fd, run, report, self.phase, self.reason,
                                  trusted=self.stop.published, guide=self.diagnostic_guide(),
                                  live_plan=self.display_progress.plan):
            self.warning(line + "\\n")
    if self.integrated and self.smoke:
        ...
        if self.initial:
            lines.append("Policy expiry  " + policy_expiry(self.initial["tests"]["expires"]))
        ...
        groups = sum(self.smoke["groups"])
        checks = sum(item["result"] == "PASS" for item in self.smoke["calls"])
        lines.append(f"N06  {groups}/3 groups  {checks}/8 checks  LINUX SMOKE {self.smoke['status']}")
    if report and not self.publication_failure:
        ...
        if tests:
            ...
            if not self.integrated:
                lines.append(safe(f"Policy {plan['policy']}  expires {plan['expires']} UTC epoch"))
            ...
            if "policy_result" in tests:
                policy, full = tests["policy_result"], tests["full_acceptance"]
                lines.append(f"Initial exclusions {tests['confirmed_exclusions']}/{policy['excluded']}")
                lines.append(f"Policy {policy['status']} {policy['passed']}/{policy['required']}")
                lines.append(f"Full {full['status']} {full.get('passed','-')}/{full.get('required','-')}")
    if self.verify:
        lines.append("Saved report " + stage(self.reader, self.reading)["status"])
    if self.integrated and not self.code:
        lines.append("Post-clean check  PENDING")
    if visible(self.pair.logs, self.fd):
        lines.append("Logs ~/kervlo-test-logs/<Run>")
    if self.removed:
        lines.append("Environment REMOVED")
    elif visible(self.pair.environment, self.pair.env_fd):
        lines.append("Environment ~/kervlo-test-runs/<Run>")
    self.display_progress.finish()
    print("\\n".join(lines), file=output, flush=True)
except (Exception, KeyboardInterrupt):
    self.discard(output)
    ...
finally:
    self.display_progress.sink.close()
""", [("self.discard(output)", "pass"), ("output is None", "False")],
         extra=single_summary)

# Each expression must be a condition of an actual require call.
guards = {
    "check_run_binding": ['tests["run_fingerprint"] == identity_hash(run)'],
    "verify_identity": [
        'integer(tests["schema"], version)', 'version in (1, 2)',
        '0 < started.timestamp() < plan["expires"]',
    ],
    "selection_scope": [
        'len(names) == len(set(names))',
        'set(plan["targets"]) == targets', 'plan["authority_digest"] == identity_hash(expected)',
        'plan["denials"].keys() == denied',
        'run["host"]["arch"] in ("x86_64", "arm64")',
        'matches(ID, plan["equipment_digest"])', 'run["host"]["os"] == "Linux"',
        'plan["policy_source"] in ("user", "system")',
    ],
    "planned_cases": ['planned.keys() == labels', 'grants == expected', 'label not in planned'],
    "terminal_results": [
        'item["installation"] == builds[name]', 'row["run_id"] == run_id', 'row["cleanup"] is True',
        'row["post_audit"] == "PASS"', 'passed == local and omitted == denied',
    ],
    "check_exclusion": [
        'row["phase"] == "selection"', 'denial["phase"] == "planning"',
        'matches_planning(run, label, denial)',
        'denial["current"] == dict.fromkeys(scopes)', 'denial["initial"] == dict.fromkeys(scopes, "")',
        'row["status"] == "NOT_RUN"', 'row.get("attempted") is False',
        'row["post_audit"] == "NOT_RUN"', 'row["cleanup"] is True', 'denial["policy"] == plan["policy"]',
        'row["reason"] == denial["reason"] == "missing or changed authorization: case"',
    ],
    "check_audits": ['integer(meter["attempts"], expected_count)', 'integer(meter["completed"], expected_count)'],
    "verify_evidence": ['packages == PACKAGES', 'tests["success"] is (not omitted)', 'tests["runner_errors"] == []'],
}
for method, expressions in guards.items():
    tree = function("test_verdicts", method)
    for expr in expressions:
        def guarded(node):
            return any(contains(call.args[0], expr) for call in calls_to(node, "require"))

        check(guarded(tree), f"{method}: missing guard {expr}")
        reject(tree, guarded, lambda t: substitute(t, expr, "True"), f"{method}: {expr}")
contract("test_verdicts", "verify_identity", """
...
if layout.intersection(run) or layout.intersection(report):
    check_registry(run, report)
    require(version == 2 and run["kind"] in ("build", "verify")
            and re.fullmatch("[0-9a-f]{32}", run["generation"])
            and all(run[key] == report[key] for key in layout), "Inconsistent developer run")
    ...
...
if version == 2:
    check_planning(run, report)
    require(run["entrypoint"] == report["entrypoint"], "Inconsistent entry point")
    check_run_binding(run, tests)
    ...
""", [('all(run[key] == report[key] for key in layout)', "True"), ("check_run_binding(run, tests)", "pass")])
contract("test_verdicts", "verify_plan", """
verify_identity(run, report)
if "generation" in run:
    require(identity_hash(run["registry"]) == identity_hash(registry_identity())
            or run["registry"] == identity_hash(CASES), "Different case registry")
return selection_scope(run)
""", [("selection_scope(run)", "None"), ("verify_identity(run, report)", "pass")])
contract("test_verdicts", "selection_scope", """
...
known = profile in (LOCAL_ID, LOCAL_MIRROR_ID, ALL_ID)
if known:
    ...
allowed = set(CASES) - exclusions(profile)
denied = labels & exclusions(profile)
...
if version == 2:
    if known:
        ...
        require(plan["authority_digest"] == identity_hash(expected), "Unexpected policy authority")
    require(plan["denials"].keys() == denied, "Unexpected planning denials")
planned, helpers = planned_cases(plan, allowed if known else None, labels)
excluded = denied if full_request(names) else set()
return VerifiedPlan(planned, helpers, denied, excluded)
""", [
    ("full_request(names)", "True"), ("denied if full_request(names) else set()", "set()"),
    ("allowed if known else None", "None"), ("version == 2", "False"),
    ('plan["denials"].keys() == denied', 'len(plan["denials"]) == len(denied)'),
])
contract("test_verdicts", "verify_evidence", """
plan, tests = run["tests"], report["tests"]
planned, helpers, denied, excluded = scope
local = set(planned) - denied
...
builds = installations(run, report, packages, helpers)
...
receipts = {row["package"]: row for row in report["results"]}
for name in plan["auxiliary"]:
    row = tests["auxiliary_installs"][name]
    check_installation(run, row, name, helpers)
    check_build_phase(row)
    check_saved_counts(run, row, True)
    receipts[name] = row
    ...
...
passed, omitted = terminal_results(run, plan, tests, planned, helpers, builds, receipts, local, denied)
if plan["schema"] == 2:
    if "confirmed_labels" in tests:
        require(tests["confirmed_labels"] == sorted(omitted & excluded), "Incorrect confirmed labels")
    require(integer(tests["confirmed_exclusions"], len(omitted & excluded)), "Inconsistent confirmed exclusions")
check_audits(tests, len(packages), len((targets | helpers) & packages), planned, passed)
require(tests["success"] is (not omitted) and integer(tests["passed"], len(passed))
        and integer(tests["planned"], len(planned)), "Unexpected aggregate result")
...
for level, labels in (("functional", FUNCTIONAL & planned.keys()), ("acceptance", planned.keys() - FUNCTIONAL)):
    check_counts(tests["counts"][level], dict(planned=len(labels), PASS=len(labels & passed),
                 NOT_RUN=len(labels & omitted), FAIL=0, UNAVAILABLE=0, INTERRUPTED=0, unresolved=0),
                 f"summary.tests.counts.{level}")
return verdicts(run, len(passed), excluded, True)
""", [
    ("installations(run, report, packages, helpers)", "{}"),
    ("check_installation(run, row, name, helpers)", "pass"),
    ('integer(tests["confirmed_exclusions"], len(omitted & excluded))', "True"),
    ("check_audits(tests, len(packages), len((targets | helpers) & packages), planned, passed)", "pass"),
    ("verdicts(run, len(passed), excluded, True)", "tests"),
], extra=lambda tree: sum(isinstance(n, (ast.Return, ast.Raise)) for n in ast.walk(tree)) == 1)
print("Issue #27: static policy partitions and verdict paths,", len(follow_up) - start + sum(map(len, guards.values())),
      "additional mutations")


# PR #28 R01-R05. Exercise the same predicates on isolated AST mutations.
review_start = len(follow_up)
contract("test_runner", "dispatch", """
...
permissions = policy.permissions
permissions.journal = journal
for case in plan.cases:
    loss = permissions.first.get(case[:2])
    reason = loss["reason"] if loss and loss["phase"] == "planning" else None
    journal.emit("authorization", case, phase="planning", policy=policy.identifier,
                 checked=permissions.planned_at if plan.level == "acceptance" else policy.wall,
                 granted=not reason, reason=reason, initial=[g.target for g in case[4]])
...
""", [('permissions.planned_at if plan.level == "acceptance" else policy.wall', 'policy.wall')])
contract("test_runner", "__init__", """
...
self.planned_at = policy.now()
self.observe(policy, "planning", self.planned_at)
""", [('self.observe(policy, "planning", self.planned_at)', 'self.observe(policy, "planning", policy.now())')])
contract("test_runner", "selection", """
...
if plan.level == "acceptance":
    ...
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
""", [
    ('dict(reason=loss["reason"], phase=loss["phase"], policy=loss["policy"], '
     'initial=dict(loss["initial"]), current=dict(loss["current"]))', "loss"),
    ('loss["checked"] == self.permissions.planned_at', "True"),
    ("identity_hash(equipment)", "equipment"),
])
contract("test_verdicts", "matches_planning", """
expected = dict(run["tests"]["denials"][label], checked=run["planning"]["checked"])
return identity_hash(denial) == identity_hash(expected)
""", [
    ('run["planning"]["checked"]', 'denial["checked"]'),
    ("identity_hash(denial) == identity_hash(expected)", "True"),
])
contract("test_verdicts", "check_planning", """
...
checked, start = observation["checked"], observation["start"]
require(type(checked) is float and type(start) is float and math.isfinite(checked) and math.isfinite(start)
        and 0 < checked <= start < plan["expires"], "Invalid planning time")
require(datetime.fromtimestamp(start, timezone.utc).isoformat(timespec="milliseconds") == run["started_at"],
        "Inconsistent run start")
...
""", [
    ('0 < checked <= start < plan["expires"]', '0 < checked < plan["expires"]'),
    ("type(checked) is float", "True"), ("math.isfinite(start)", "True"),
    ('run["started_at"]', 'report["finished_at"]'),
])
contract("test_verdicts", "check_installation", r"""
if name in helpers:
    require(matches(ID, row.get("tool_inputs_digest")), "Missing or invalid managed tool digest")
else:
    require("tool_inputs_digest" not in row, "Unexpected non-tool digest")
provenance = row["installed_provenance"]
build = row["build"]
...
build_provenance({key: value for key, value in provenance.items() if key != "build_id"})
check_rust_pair(run, row, provenance["tools"])
python, entry = run["python"], run["entrypoint"]
...
interpreter = provenance["tools"]["python"]
require(Path(interpreter["path"]) == Path(python), "Inconsistent installation Python path")
version = re.fullmatch(r"3\.([1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:(?:a|b|rc)[0-9]+)?\+?", interpreter["version"])
require(version is not None and int(version[1]) >= 11, "Unsupported installation Python version")
flags = install_flags(run["options"])
require(row["command"] == [python, "-E", "-s", "-S", "-B", entry, "install", name, *flags]
        and row["log"] == f"logs/{name}.log", "Inconsistent installation command or log")
""", [
    ('build_provenance({key: value for key, value in provenance.items() if key != "build_id"})', "pass"),
    ('check_rust_pair(run, row, provenance["tools"])', "pass"),
    ('install_flags(run["options"])', "[]"), ('f"logs/{name}.log"', '"logs/git.log"'),
    ('[python, "-E", "-s", "-S", "-B", entry, "install", name, *flags]', 'row["command"]'),
])
contract("test_verdicts", "tool_input_digest", """
sources, patches = item["source"], item["patches"]
require(isinstance(sources, list) and sources, "Missing tool sources")
for source in sources:
    require(isinstance(source, list) and len(source) == 2 and matches(ID, source[1]), "Invalid tool source")
    https(source[0], "tool source")
require(isinstance(patches, dict) and all(valid_input_path(path) and matches(ID, digest)
                                          for path, digest in patches.items()), "Invalid tool patches")
return identity_hash([sources, patches])
""", [
    ("isinstance(source, list)", "True"), ("len(source) == 2", "True"),
    ('https(source[0], "tool source")', "pass"), ("matches(ID, source[1])", "True"),
    ("valid_input_path(path)", "True"), ("matches(ID, digest)", "True"),
    ('identity_hash([sources, patches])', "None"),
])
contract("test_verdicts", "check_tool_inputs", """
require(receipt["tool_inputs_digest"] == tool_input_digest(item), "Tool inputs differ from receipt")
""", [
    ('receipt["tool_inputs_digest"] == tool_input_digest(item)', "True"),
])
contract("test_verdicts", "confirmed_labels", """
candidates = {}
for row in rows:
    ...
    label = f"{row.get('package')}/{row.get('id')}"
    if label in excluded:
        candidates[label] = None if label in candidates else row
confirmed = set()
for label, row in candidates.items():
    if row is None:
        continue
    try:
        check_exclusion(run, label, row, saved)
    except (KeyError, TypeError, ValueError):
        continue
    confirmed.add(label)
return confirmed
""", [
    ("label in excluded", "True"), ("None if label in candidates else row", "row"),
    ("check_exclusion(run, label, row, saved)", "pass"), ("return confirmed", "return excluded"),
])
contract("dev_engine", "publish_reports", """
...
with contextlib.ExitStack() as stack:
    try:
        ...
        validate()
        for name, writer in published:
            command.publishing = name, "recheck"
            with regular_file(fd, name, os.fstat(writer.fileno())) as reader:
                file_info(fd, name, reader)
                expected = files[name]
                require(reader.read(len(expected) + 1) == expected, f"published report changed: {name}")
        command.publishing = name, "checkpoint"
        checkpoint()
    except ATTEMPT_ERRORS as error:
        ...
        raise
""", [
    ("reader.read(len(expected) + 1) == expected", "True"),
    ("file_info(fd, name, reader)", "pass"),
])
contract("dev_engine", "restore", """
if not self.published:
    signal.signal(signum, previous)
""", [("not self.published", "True")])
# PR-R124. The handler must not unwind a partial write or decoder update.
# Delivery belongs to the explicit interruption checkpoints.
contract("dev_engine", "receive", """
if self.signal is None:
    self.signal = signum
""", [lambda tree: tree.body[0].body.append(ast.parse("raise KeyboardInterrupt").body[0])])
contract("dev_engine", "report_warning", """
if sys.argv[1:3] in (["dev", "build"], ["dev", "verify"]):
    with contextlib.closing(Sink()) as sink:
        sink.write(message)
    return
stream = sys.stderr
if stream is None:
    return
try:
    print(message, end="", file=stream, flush=True)
except (OSError, ValueError, KeyboardInterrupt):
    discard_failed_output(stream)
""", [("discard_failed_output(stream)", "raise")])
contract("dev_engine", "discard_failed_output", """
if stream is None:
    return
try:
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), stream.fileno())
except (OSError, ValueError, KeyboardInterrupt):
    with contextlib.suppress(OSError, ValueError, KeyboardInterrupt):
        stream.close()
""", [("stream.fileno()", "sys.stdout.fileno()"), ("stream.close()", "raise")])
contract("kervlo", "cli", """
stop = Interruption()
result = None
try:
    if sys.argv[1:3] in (["dev", "smoke"], ["dev", "verify"]):
        signal.signal(signal.SIGINT, stop.receive)
        signal.signal(signal.SIGTERM, stop.receive)
    with interpreter_warnings():
        try:
            result = main(stop)
            if result == 0 and stop.published is False and sys.stdout is not None:
                sys.stdout.flush()
        finally:
            if stop.published is False:
                stop.check()
        stream = sys.stderr
    if stop.published and stream is not None:
        stream.flush()
except (OSError, ValueError, KeyboardInterrupt):
    if result is None and stop.published:
        report_warning("kervlo: post-completion resource cleanup failed\\n")
        return stop.command.code
    if result is None or not stop.published:
        stop.check()
        raise
    discard_failed_output(stream)
return result
""", [
    ("result is None or not stop.published", "True"), ("not stop.published", "False"),
    ("discard_failed_output(stream)", "raise"), ("return result", "return 0"),
    ("sys.stdout.flush()", "pass"), ("result == 0", "False"),
])
check(suite(modules["kervlo"], """
...
if __name__ == "__main__":
    ...
    try:
        sys.exit(cli())
    except KeyboardInterrupt:
        report_warning("kervlo: interrupted\\n")
        sys.exit(130)
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError, RuntimeError) as error:
        ...
        report_warning("kervlo: " + detail + "\\n")
        sys.exit(1)
    finally:
        flush_outputs()
"""), "CLI must exit with the protected command result")
dispatches = calls_to(function("kervlo", "main"), "run_engine")
check(len(dispatches) == 2 and all(any(k.arg == "stop" and ast.unparse(k.value) == "stop"
                                       for k in call.keywords) for call in dispatches), "missing CLI signal latch")

for module, method, before, after in [
    ("dev_engine", "run_engine", 'initial["tests"] = selection', 'initial["tests"] = request.selection()'),
    ("dev_engine", "run_engine", 'request.policy.permissions.planned_at', "start"),
    ("dev_engine", "run_engine", 'run_fingerprint = identity_hash(initial)', 'run_fingerprint = identity_hash(selection)'),
    ("test_verdicts", "verify_identity", "check_planning(run, report)", "pass"),
    ("test_verdicts", "installations", "check_installation(run, row, name, helpers)", "pass"),
]:
    reject(function(module, method), predicates[module, method],
           lambda t: substitute(t, before, after), f"{method}: {before}")
    follow_up.append((method, before))

for module, method, operands in [
    ("store", "build_provenance", [
        'set(value) == {"tools", "sdk", "jobs", "link_jobs"}', '"python" in value["tools"]',
        'Path(entry["path"]).is_absolute()', 'isinstance(entry["version"], str)',
        'type(value[key]) is int', '1 <= value[key] <= 1024', 'set(sdk) == {"path", "version"}',
    ]),
    ("test_verdicts", "check_installation", [
        'provenance["build_id"] == build[2]', 'Path(entry).parts[-2:] == ("lib", "kervlo.py")',
    ]),
]:
    tree = function(module, method)
    for operand in operands:
        def required(node):
            return any(contains(call.args[0], operand) for call in calls_to(node, "require"))

        check(required(tree), f"{method}: missing {operand}")
        reject(tree, required, lambda t: substitute(t, operand, "True"), f"{method}: {operand}")
        follow_up.append((method, operand))

contract("test_verdicts", "install_flags", """
flags = []
for key, flag in (("jobs", "--jobs"), ("link_jobs", "--link-jobs")):
    value = options[key]
    if value is not None:
        ...
        flags.extend((flag, str(value)))
...
if options["diagnostics"]:
    flags.append("--diagnostics")
return flags
""", [('options[key]', 'None'), ('flags.append("--diagnostics")', 'pass')])
contract("test_runner", "describe", """
lines = []
for item in tests["cases"]:
    label = item["package"] + "/" + item["id"]
    lines.append(f"{item['level'].upper():12} {label:32} {item['status'] or 'UNRESOLVED':13} "
                 f"{item['reason'] or ''}".rstrip())
...
if "policy_result" in tests:
    policy = tests["policy_result"]
    ...
    required = extra.get("planned", 0) - policy["excluded"]
    ...
    if policy["excluded"]:
        omitted = tests["confirmed_exclusions"]
        lines.append(f"Initial policy exclusions NOT_RUN {omitted}/{policy['excluded']} expected")
    ...
return lines
""", [
    ('tests["confirmed_exclusions"]', 'policy["excluded"]'),
    ('extra.get("planned", 0) - policy["excluded"]', 'extra.get("planned", 0) - tests["confirmed_exclusions"]'),
])


def omit_last_checkpoint(tree):
    block, = (node for node in ast.walk(tree) if isinstance(node, ast.Try)
              and calls_to(node, "checkpoint"))
    check(ast.unparse(block.body[-1]) == "checkpoint()", "missing final report checkpoint")
    block.body.pop()


def premature_publication(tree):
    block, = (node for node in ast.walk(tree) if isinstance(node, ast.Try)
              and any(ast.unparse(statement) == "self.stop.published = True" for statement in node.body))
    boundary = block.body.pop(-2)
    check(ast.unparse(boundary) == "self.stop.published = True", "missing publication latch")
    tree.body.insert(0, boundary)


for module, method, change in (("dev_engine", "publish_reports", omit_last_checkpoint),
                               ("dev_records", "commit", premature_publication)):
    reject(function(module, method), predicates[module, method], change, change.__name__)
    follow_up.append((method, change.__name__))

print("PR #28: planning identity, receipts, actual exclusions and publication,", len(follow_up) - review_start,
      "additional mutations")


# PR #28 R06-R09. Trace the producers and both consumers of v2 evidence.
review_start = len(follow_up)
check(suite(modules["kervlo"], """
...
if sys.version_info[0] != 3 or sys.version_info[:2] < (3, 11):
    ...
...
"""), "PR #28: installation Python version gate changed")
contract("kervlo", "provenance", """
host = identity["host"]
tools = {"python": {"path": sys.executable, "version": platform.python_version()}}
...
return {"tools": tools, "sdk": sdk, "jobs": settings.jobs, "link_jobs": settings.link_jobs}
""", [("sys.executable", "paths['python']"), ("platform.python_version()", "''")])
contract("test_contracts", "test_plan", """
...
cases = tuple(case for name in LEVELS for case in groups[name])
tools = tuple(dict.fromkeys(tool for _, _, _, fixture, _ in cases for tool in fixture.tools))
return TestPlan(tuple(targets), level, cases, tools, tuple(exclusions))
""", [("fixture.tools", "targets")])
contract("test_verdicts", "planned_cases", """
...
helpers = {tool for fixture in planned.values() for tool in FIXTURES[fixture].tools}
require(plan["exclusions"] == [] and isinstance(plan["tools"], list)
        and set(plan["tools"]) == helpers
        and len(plan["tools"]) == len(helpers) and plan["provisioning"] == {
            name: "auxiliary" if name in plan["auxiliary"] else "primary" for name in helpers},
        "run.tests: inconsistent tool plan or exclusions")
return planned, helpers
""", [('set(plan["tools"]) == helpers', 'True'), ('FIXTURES[fixture].tools', 'plan["tools"]')])
contract("audit", "interpreter_warning", """
stream = sys.stderr
if stream is not None:
    try:
        print(message, file=stream, flush=True)
    except (OSError, ValueError):
        return
""", [("stream is not None", "True"), ("sys.stderr", "sys.stdout"), ("True", "False")])
contract("audit", "warn_interpreter", """
sink = WARNING_SINK.get()
if sink is None:
    interpreter_warning(warning_text(build, script, interpreter))
else:
    sink(build, script, interpreter)
""", [("sink is None", "True"), ("sink(build, script, interpreter)", "pass")])
contract("test_verdicts", "check_audits", """
if historical:
    case_audits = sum(1 + len(row["tools"]) for row in tests["cases"] if row["status"] == "PASS")
else:
    case_audits = sum(1 + len(FIXTURES[planned[label]].tools) for label in passed)
expected_audits = dict(primary_receipt=primary, attachment=attached, before=case_audits, after=case_audits)
...
""", [("passed", "planned")])

# An unexpected direct return can skip the audit even when all its calls remain.
def skip_denied_audits(tree):
    tree.body.insert(3, ast.parse("if denied: return {}").body[0])


reject(function("test_verdicts", "verify_evidence"), predicates["test_verdicts", "verify_evidence"],
       skip_denied_audits, "PR #28: denial must not bypass evidence checks")
follow_up.append(("verify_evidence", "denial bypass"))
for module, method, before, after in [
    ("local_report", "read_report", 'full_request(run["requested_names"])', 'True'),
    ("test_verdicts", "selection_scope", 'plan["denials"].keys() == denied', 'not denied'),
    ("test_verdicts", "verify_evidence", 'tests["success"] is (not omitted)', 'tests["success"] is (not excluded)'),
    ("dev_engine", "attempt", 'result["installed_provenance"] = observed', "pass"),
    ("test_verdicts", "check_installation", 'Path(interpreter["path"]) == Path(python)', "True"),
    ("test_verdicts", "check_installation", 'version is not None and int(version[1]) >= 11', "True"),
    ("test_verdicts", "check_installation", 'int(version[1]) >= 11', 'int(version[1]) >= 10'),
    ("test_install", "receipt", 'build[0] in request.tests.tools', 'True'),
    ("test_install", "receipt", 'request.tests.level == "acceptance"', 'True'),
    ("test_verdicts", "installations", '"tool_inputs_digest" not in row', 'True'),
    ("test_verdicts", "check_installation", '"tool_inputs_digest" not in row', 'row.get("tool_inputs_digest") is None'),
    ("test_verdicts", "check_installation", 'matches(ID, row.get("tool_inputs_digest"))', 'True'),
    ("test_verdicts", "check_installation", 'name in helpers', '"tool_inputs_digest" in row'),
    ("audit", "interpreter_warnings", 'interpreter_warning(warning_text(*key))', 'print(warning_text(*key))'),
    ("audit", "interpreter_warnings", 'count > 1', 'False'),
    ("dev_engine", "report_warning", 'stream is None', 'False'),
    ("dev_engine", "report_warning", 'discard_failed_output(stream)', 'discard_failed_output(sys.stdout)'),
    ("dev_records", "display", 'self.discard(output)', 'self.discard(sys.stderr)'),
    ("kervlo", "cli", 'discard_failed_output(stream)', 'discard_failed_output(sys.stdout)'),
    ("kervlo", "cli", 'stream.flush()', 'pass'),
    ("test_verdicts", "selection_scope", 'labels & exclusions(profile)', 'exclusions(profile)'),
    ("test_verdicts", "selection_scope", 'denied if full_request(names) else set()', 'denied'),
    ("test_verdicts", "verify_evidence", 'set(planned) - denied', 'set(planned) - excluded'),
    ("test_verdicts", "verify_evidence", 'len(omitted & excluded)', 'len(omitted)'),
    ("test_verdicts", "verify_evidence", 'len(labels & omitted)', 'len(labels & excluded)'),
    ("dev_engine", "report_model", 'scope.excluded', 'scope.denied'),
    ("dev_engine", "report_model", 'computed = verify_evidence(run, wire, scope)', 'raise ValueError()'),
    ("test_runner", "describe", 'item["reason"] or ""', '""'),
]:
    reject(function(module, method), predicates[module, method],
           lambda t: substitute(t, before, after), f"{method}: {before}")
    follow_up.append((method, before))
print("PR #28 R06-R09: Python, tool roles, warning streams and focused denials,",
      len(follow_up) - review_start, "additional mutations")

# Issue #29. Follow the live dispatch, descriptor split and completion boundary.
for path in [*Path("lib").glob("*.py"), Path("bin/kervlo")]:
    source = path.read_text().replace("build-test.json", "")
    for retired in ("build-test", "build_test", "KERVLO_BUILD_TEST_"):
        check(retired not in source, f"{path}: retired developer interface")
check(not Path("lib/build_test.py").exists(), "retired module")
check(assignment("test_install", "CHANNEL").value == "KERVLO_DEV_SOCKET"
      and assignment("build_diagnostics", "FD_KEY").value == "KERVLO_DEV_DIAGNOSTICS_FD", "private channels")
sequence("dev_engine", "install_child", "FD_KEY: str(diagnostics_fd)", "CHANNEL: str(channel.fileno())", "pass_fds=pass_fds")
sequence("test_install", "child_channel", "os.environ.pop(CHANNEL, None)", "channel.family == socket.AF_UNIX")
diagnostics = next(node for node in modules["build_diagnostics"].body
                   if isinstance(node, ast.ClassDef) and node.name == "FailureDiagnostics")
initializer = nested(diagnostics, "__init__")
check(contains(initializer, "os.environ.pop(FD_KEY, None)") and contains(initializer, "self.validate(fd)")
      and contains(initializer, "run.parent.parent / 'kervlo-test-logs' / run.name / 'diagnostics'"), "diagnostic handoff")
sequence("kervlo", "arguments", "build.add_argument('names'", "build.add_argument('--all'",
         "verify.set_defaults(level='acceptance', names=[])", "for execution in (build, verify):",
         "'--jobs'", "'--link-jobs'", "'--diagnostics'", "execution.add_argument('--progress'",
         "('list', 'show', 'logs', 'clean', 'purge')", "type=run_id", "'--dry-run'", "'--yes'",
         "parser.parse_args()", "parser.exit()", "args.all and args.names", "name in seen")
sequence("kervlo", "main", "args.action == 'runs'", "return history(", "engine_digests(ROOT)", "host_platform()",
         "retain_home(home)", "store_snapshot(", "args.action == 'verify'", "doctor(host, [], overrides, candidate=getattr(args, 'candidate', None))", "Policy.load()",
         "prepare(", "return run_engine(", "dependency_order(", "return run_engine(")
sequence("dev_engine", "run_engine", "standard_plan(", "with new_run(home, args.action, candidate)", "with command_state:",
         "run_fingerprint = identity_hash(initial)", "verify_plan(initial, dict(", "test_environment(home, environment / 'home')",
         "evidence.append('run.json'", "attempt(", "extended(", "command_state.engine = finalize_run(", "return command_state.code")
sequence("test_verdicts", "standard_plan", "plan['policy'] == LOCAL_ID", "plan['targets'] == list(packages)",
         "selection_scope(run)", "list(scope.planned) == ordered", "plan['denials'][label] == dict(")
sequence("test_runner", "run_tests", "child_directory(run_fd, 'tests'", "child_directory(environment_fd, 'tests'",
         "journal.work_fd = os.dup(work)", "exclusive_file(fd, 'events.jsonl', tracker=stop.command, relative='tests/events.jsonl')")
sequence("dev_engine", "extended", "workspace = pair.environment / path.name", "local = TestStorePaths(workspace / 'home')",
         "test_environment(home, local.home)", "return audited(local.home", "pair.environment, pair.env_fd")
sequence("kervlo_policy", "main", "args.profile == 'report-local'", "report_local(args.run_directory)")
sequence("local_report", "read_report", 'invocation is None', "fd=directory, expected=originals['run.json']",
         "fd=directory, expected=originals['summary.json']", "run['kind'] == 'verify'", "run['tests']['schema'] == 2",
         "run['tests']['policy'] == LOCAL_ID", "verify_plan(", "verify_evidence(", "return Review('PASS', 0, None)")
contract("dev_records", "review", """
self.phase = "reader"
self.progress("Reading saved evidence", 1, 1)
self.stop.check()
if not self.integrated:
    self.compare()
self.validate()
if self.integrated:
    self.confirm_first()
    self.boundary()
self.reading = True
review = report_local(self.fd, invocation=(self.pair.logs.name, self.pair.generation, self.originals),
                           emit=self.notes.append)
self.reader = review.code
self.reason = review.reason
require(review.status == stage(self.reader, True)["status"] and (review.reason is None) == (self.reader == 0),
        "invalid reader response")
""", [("self.compare()", "pass"), ("self.originals", "{}"), ("review.code", "0")])
sequence("dev_records", "finish", "self.engine != 0", "elif self.verify:", "self.review()", "self.close_log()",
         "self.commit(code)", "code == 0 and self.verify and (not self.integrated) and self.args.clean_on_success", "self.cleanup()")
sequence("dev_records", "create_log", "exclusive_file(", "stream.write(data)", "stream.flush()", "file_info(",
         "inode(os.fstat(", "digest(data)", "check_log(")
sequence("dev_records", "check_log", "inode(info) == prefix['inode']", "digest(stream.read(length))")
sequence("dev_records", "validate_result", "completion['verification']", "check_outputs(fd, completion, exact, guide)",
         "record(fd, name, stamp)", "validate_stages(kind, completion, raw)", "log_index(fd, created, guide) == completion['log_index']")
sequence("dev_records", "validate_stages", "engine == stage(0, True)", "reader == stage(0, True)")
sequence("dev_records", "cleanup", "self.compare()", "self.completion", "validate_result(", "self.stop.check()",
         "automatic_clean(", "self.removed = True", "self.append_warning(")
sequence("dev_runs", "new_run", "outside(home)", "pair.make(pair.logs", "lock(pair.fd, True)", "pair.make(pair.environment",
         "lock(pair.env_fd, False)", "write_record(pair.fd", "write_record(pair.env_fd", "pair.validate()", "yield pair")
sequence("dev_runs", "manual", "pair.inspect()", "pair.cleaned()", "lock(pair.fd, True)", "lock(pair.env_fd, True)",
         "removal_plan(", "if args.dry_run:", "return 0", "if not args.yes:", "sys.stdin.isatty()", "apply(")
sequence("dev_runs", "apply", "recheck(", "persist(", "recheck(", "(pair.environment, pair.env_fd)", "(pair.logs, pair.fd)",
         "not lookup(pair.environment)", "plan['operation'] == 'clean'", "write_record(", "break", "remove_tree(")
sequence("dev_runs", "remove_tree", "signature(before)", "child_directory(fd, child, private=private_directory(key))",
         "os.path.samestat(", "os.fchmod(", "private_directory(key)",
         "os.rmdir(", "os.unlink(")
sequence("dev_runs", "retain_home", "os.O_NOFOLLOW", "lock(fd, False)", "same_directory(root, fd)", "'.removal'")
sequence("kervlo", "spawn", "pass_fds=worker_leases(store.home)", "drain_worker(")
sequence("dev_records", "display", "self.display_progress.stdout_tty", "'RUN_ID='", "file=output, flush=True")
print("Issue #29: developer dispatch, dual roots, reader, commit, output and removal guards")

# Connect the PR #30 contracts to their callers and the final outcome.
for method, statement, change in (
        ("attempt", "exclusive_file(logs_fd, name, tracker=stop.command, relative=relative)", "exclusive_file(logs_fd, name)"),
        ("extended", 'result["events"] = "results.jsonl"', "pass")):
    reject(function("dev_engine", method), predicates["dev_engine", method],
           lambda tree: substitute(tree, statement, change), "PR-R16 " + method)
sequence("dev_runs", "manual", "lock(pair.env_fd, True)", "read_plan(pair)", "recover(pair, plan, acquire=True)",
         "if args.dry_run:", "if not args.yes:", "apply(pair, plan,")
sequence("dev_runs", "check_store", "stack.enter_context(store.locked(True))", "store.active()", "cleanup_plan(store)")
sequence("dev_runs", "removal_plan", "capture=modes", "check_scope(", "modes=modes", "plan_binding(plan)")
sequence("dev_runs", "recheck", "approved=scope.get('modes')", "partial=partial")
sequence("dev_runs", "remove_tree", "check_directory_mode(os.fstat(held)", "os.fchmod(", "check_directory_mode(current")
sequence("dev_engine", "attempt", "diagnostic_result(diagnostics_fd,", "signature=signature", "validate_diagnostics(")
sequence("build_diagnostics", "diagnostic_result", "observe('.', child)", "observe('metadata.json', stream.fileno())",
         "data = stream.read(", "observe('metadata.json', stream.fileno())", "observe=observe",
         "observe(relative, stream.fileno())", "result['collected_files'].append(relative)")
sequence("dev_engine", "run_engine", "command_state.host_entries['diagnostics']", "saved = save_file(",
         "command_state.host_entries['diagnostics/host.json'] = signature(saved)")
sequence("build_diagnostics", "save_file", "file_info(fd, name, stream)", "return os.fstat(stream.fileno())")
sequence("dev_records", "commit", "host_entries=self.host_entries", "validate_result(")
sequence("dev_runs", "apply", "recheck(", "inventory(fd", "checkpoint()", "persist(", "recheck(",
         "inventory(fd", "== inventory_names[path]", "verify()", "remove_tree(")
sequence("dev_runs", "remove_tree", "item == 'lock'", "return 6", "signature(before)", "os.unlink(")
sequence("dev_runs", "check_scope", "validate_result(", "if not originals:", "== 'NOT_RUN'", "not complete['created']",
         "empty_child(", "files_for_early(", "empty_child(", "return", "record(evidence, 'run.json')")
sequence("local_report", "check_digest", "type(value.get('length')) is int", "value['length'] > 0",
         "len(value['sha256']) == 64", "for c in value['sha256']")
sequence("dev_records", "commit", "self.validate()", "log_index(self.fd, self.created)", "if self.verify:",
         "validate_result(", "self.stop.check()", "publish_once(", "self.stop.published = True", "self.code = code")
sequence("dev_engine", "attempt", "tracker=stop.command, relative=relative", "install_child(", "evidence.seal(")
sequence("dev_engine", "extended", "tracker=stop.command", "pins.append(", "attempt(")
sequence("test_runner", "run_tests", "tracker=stop.command", "journal.tracker = stop.command", "dispatch(")
sequence("test_runner", "log", "exclusive_file(", "tracker=self.tracker", "file_info(", "self.logs[package, key]")
check(contains(modules["kervlo_policy"].body[-1], "sys.exit(main())"), "reader exit must reach the process")
sequence("dev_records", "validate_result", "installation_logs(run, summary, created)", "required_logs(", "log_index(")
sequence("dev_runs", "check_scope", "files.update(installation_logs(", "complete['created']", "for path, stamp")
sequence("dev_runs", "apply", "plan_binding(plan)", "persist(", "check_early_tail(", "remove_tree(")
sequence("dev_records", "display", "failure_lines(self.fd, run, report,", "trusted=self.stop.published")
sequence("dev_runs", "show", "failure_lines(fd, run, summary,", "trusted=state in")
sequence("dev_records", "failure_lines", "failures(report, confirmed or set(), uncertain, stopped, include_skips=", "findings[:3]",
         "'verify.log'", "phase == 'reader'", "findings[0][1]", "log_status(fd, name, guide)")
sequence("dev_runs", "show", "recover(pair, plan, acquire=False)", "remainder(", "validate_result(",
         "compatibility(", "failure_lines(", "history_logs(", "log_status(fd, name, guide)")
sequence("dev_records", "cleanup", "automatic_clean(", "remainder(", "self.warn(", "self.append_warning(")
sequence("dev_runs", "compatibility", "'tests' not in run", "'functional'", "'acceptance'", "full_request(",
         "wire(stored) != wire(registry_identity())")
sequence("dev_records", "display", "'RUN_ID='", "failure_lines(", "self.display_progress.finish()")

# Issue #32 D01, D09. Check the one shared option independently of the
# integrated duplicate check (PR-R42) and the old N06 byte checks (PR-R38).
output_start = len(follow_up)
contract("kervlo", "progress_mode", """
if value not in ("compact", "full", "raw"):
    raise argparse.ArgumentTypeError("expected compact, full or raw")
return value
""", [
    ('("compact", "full", "raw")', '("compact", "full", "raw", "auto")'),
    ('return value', 'return "raw" if value == "full" else value'),
    ('raise argparse.ArgumentTypeError("expected compact, full or raw")', 'return value'),
])


def shared_progress(tree):
    options = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
               and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument"
               and any(isinstance(arg, ast.Constant) and arg.value == "--progress" for arg in node.args)]
    if len(options) != 1:
        return False
    option, = options
    kwargs = {kw.arg: kw.value for kw in option.keywords}
    return (structure(option.func, ast.parse("execution.add_argument", mode="eval").body)
            and len(option.args) == 1
            and kwargs.keys() == {"metavar", "action", "type", "help"}
            and structure(kwargs["action"], ast.parse("ExecutionOption", mode="eval").body)
            and structure(kwargs["type"], ast.parse("progress_mode", mode="eval").body)
            and any(isinstance(loop, ast.For) and structure(loop.iter, ast.parse("(build, verify)", mode="eval").body)
                    and any(isinstance(stmt, ast.Expr) and stmt.value is option for stmt in loop.body)
                    for loop in tree.body))


contract("kervlo", "arguments", """
...
supplied = []
class ExecutionOption(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if self.dest == "progress" and namespace.progress not in (None, values):
            parser.error("conflicting --progress values")
        supplied.append(self.dest)
        setattr(namespace, self.dest, True if self.nargs == 0 else values)
...
if sys.argv[1:3] == ["dev", "smoke"] and sys.argv[3:] not in ([], ["-h"], ["--help"]):
    smoke.error("dev smoke accepts only -h or --help")
args = parser.parse_args()
if args.command == "dev":
    ...
    if args.action == "verify" and args.with_smoke and len(supplied) != len(set(supplied)):
        verify.error("specify each execution option only once")
    ...
...
""", [
    ("namespace.progress not in (None, values)", "False"),
    ("namespace.progress not in (None, values)", "namespace.progress is not None"),
    ("supplied.append(self.dest)", "pass"),
    ("progress_mode", "str"),
    ("(build, verify)", "(verify,)"),
    ('sys.argv[1:3] == ["dev", "smoke"]', "False"),
], extra=shared_progress)

# D10, D13. The combined pipe is the only source for live install
# output. The private channel takes a separate path, even at EOF.
contract("dev_engine", "pump", """
for key, _ in selector.select(timeout):
    try:
        data = os.read(key.fd, CHUNK_SIZE)
    except BlockingIOError:
        continue
    if key.data is not None:
        try:
            key.data(data)
        except RUN_ERRORS:
            selector.unregister(key.fd)
            raise
    elif data:
        sink(data)
    if not data:
        selector.unregister(key.fd)
""", [("key.data(data)", "sink(data)"), ("sink(data)", "pass")])
contract("dev_engine", "InstallLog.write", """
require(self.stream.write(data) == len(data), "short install log write")
self.digest.update(data)
""", [("self.stream.write(data)", "self.stream.write(data.strip())"),
      ("self.digest.update(data)", "self.digest.update(data.strip())")])
contract("dev_engine", "InstallLog.flush", """
self.stream.flush()
""", [("self.stream.flush()", "pass")])

# PR-R122, PR-R124. Continue the same display after termination. A
# latched signal may interrupt ordinary control flow but cannot replay a
# decoder fragment or cause private log failures to be ignored.
contract("dev_engine", "Interruption.check", """
if self.signal is not None:
    raise KeyboardInterrupt
""", [("self.signal is not None", "False")])
contract("dev_engine", "stop_child", """
if child.poll() is None:
    with contextlib.suppress(ProcessLookupError):
        child.terminate()
deadline = time.monotonic() + CLEANUP_GRACE
exit_deadline = None
log_error = pump_error = None
def outcome(timeout=None):
    failures = [error for error in (pump_error, log_error, timeout) if error is not None]
    return RuntimeError("; ".join(map(str, failures))) if failures else None
def save(data):
    nonlocal log_error
    if log_error is None:
        try:
            log.write(data)
            log.flush()
        except RUN_ERRORS as error:
            log_error = error
        else:
            stop.console(progress, data, draining=True)
while time.monotonic() < deadline:
    if child.poll() is not None:
        if not selector.get_map():
            return outcome()
        if exit_deadline is None:
            exit_deadline = time.monotonic() + OUTPUT_GRACE
        if time.monotonic() >= exit_deadline:
            break
    if selector.get_map():
        try:
            pump(selector, save, 0.2)
        except RUN_ERRORS as error:
            pump_error = pump_error or error
    else:
        time.sleep(0.2)
...
return outcome("child shutdown or output drain timed out; worker cleanup may be incomplete")
""", [
    ("stop.console(progress, data, draining=True)", "pass"),
    ("stop.console(progress, data, draining=True)", "stop.console(progress, data)"),
    ("log.flush()", "stop.console(progress, data, draining=True)"), ("log.write(data)", "pass"),
    ("pump(selector, save, 0.2)", "pump(selector, log.write, 0.2)"),
    ("time.monotonic() < deadline", "True"), ("return outcome()", "return None"),
    ("pump_error = pump_error or error", "log_error = log_error or error"),
    ("log_error is None", "log_error is None and pump_error is None"),
    ("(pump_error, log_error, timeout)", "(pump_error, timeout)"),
    ("(pump_error, log_error, timeout)", "(log_error, timeout)"),
])

# PR-R123. Restrict fixed-label diagnostics to the parent audit and keep
# stderr captured whenever the inspection itself must validate it.
reject(function("dev_engine", "extended"), extended_checks,
       lambda tree: substitute(tree, "parent_audit_warnings(stop.command.warning)", "contextlib.nullcontext()"),
       "PR-R123 unfiltered parent audit")
contract("audit", "parent_audit_warnings", """
token = PARENT_AUDIT.set(forward)
try:
    yield
finally:
    PARENT_AUDIT.reset(token)
""", [("PARENT_AUDIT.set(forward)", "PARENT_AUDIT.set(None)"), ("PARENT_AUDIT.reset(token)", "pass")])
contract("audit", "audit_warning", r"""
forward = PARENT_AUDIT.get()
if forward is None:
    print(message, file=sys.stderr)
else:
    forward(f"Warning: {label}\n")
""", [("forward is None", "True"), (r'forward(f"Warning: {label}\n")', "forward(message)")])
# Python stream redirection does not cover inherited file descriptor 2.
# Apply the parent choice even before the command's metered audit context.
contract("host_tools", "probe_stderr", """
return subprocess.DEVNULL if sys.argv[1:3] in (["dev", "build"], ["dev", "verify"]) else None
""", [
    ('(["dev", "build"], ["dev", "verify"])', '(["dev", "verify"],)'),
    ('subprocess.DEVNULL', 'None'), ('None', 'subprocess.DEVNULL'),
])


def probe_redirected(tree):
    check_output = ast.parse("subprocess.check_output", mode="eval").body
    redirect = ast.parse("probe_stderr()", mode="eval").body
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and structure(node.func, check_output)]
    return len(calls) == 1 and any(kw.arg == "stderr" and structure(kw.value, redirect) for kw in calls[0].keywords)


for module, method in (("host_tools", "probe"), ("gcc_tools", "cxx_headers"),
                       ("kervlo", "toolchain"), ("kervlo", "process_snapshot")):
    original = function(module, method)
    label = f"PR-R123 {module}.{method}"
    check(probe_redirected(original), label)
    reject(original, probe_redirected, lambda tree: substitute(tree, "probe_stderr()", "None"), label)
    follow_up.append((method, "probe_stderr()"))

contract("audit", "inspection_command", """
stderr = subprocess.PIPE if capture_output else probe_stderr()
if AUDIT_METER.get() is None:
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=stderr, **options)
audit_checkpoint("tool launch")
timeout = options.pop("timeout", None)
deadline = time.monotonic() + timeout if timeout is not None else None
child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr, **options)
...
""", [("capture_output", "False"), ("probe_stderr()", "None"),
      ("subprocess.run(command, stdout=subprocess.PIPE, stderr=stderr, **options)",
       "subprocess.run(command, stdout=subprocess.PIPE, **options)"),
      ("subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr, **options)",
       "subprocess.Popen(command, stdout=subprocess.PIPE, **options)")])
contract("audit", "Audit.elf", """
...
for needed in dependencies:
    ...
    if needed in versions:
        ...
        for name, weak in versions[needed].items():
            ...
            if weak:
                audit_warning("unmet weak ELF version requirement", f"kervlo: weak requirement: {problem}")
            else:
                raise ValueError(problem)
""", [('"unmet weak ELF version requirement"', "problem")], extra=lambda tree: not calls_to(tree, "print"))
contract("audit", "Audit.shebang", """
...
if via_env:
    if re.fullmatch(r"[A-Za-z0-9_.+-]+", command) and (path := shutil.which(command, path=SYSTEM_PATH)):
        ...
    else:
        audit_warning("script interpreter depends on PATH or options",
                      f"kervlo: /usr/bin/env interpreter depends on the user's PATH or options: {file}")
""", [('"script interpreter depends on PATH or options"', 'str(file)')], extra=lambda tree: not calls_to(tree, "print"))

contract("dev_progress", "is_terminal", """
try:
    return stream.isatty() is True
except STREAM_ERRORS:
    return False
""", [("stream.isatty() is True", "bool(stream.isatty())"), ("return False", "return True")])
contract("dev_progress", "columns", """
try:
    return max(1, os.get_terminal_size(stream.fileno()).columns - 1)
except STREAM_ERRORS:
    return 79
""", [("return 79", "raise")])
sink_class, = (node for node in modules["dev_progress"].body if isinstance(node, ast.ClassDef) and node.name == "Sink")
check(suite(normalized(sink_class), "LIMIT = 1 << 20\n...")
      and structure(assignment("dev_engine", "CHUNK_SIZE"), ast.parse("64 * 1024", mode="eval").body)
      and structure(assignment("dev_progress", "STREAM_ERRORS"), ast.parse(
          "(AttributeError, OSError, OverflowError, RuntimeError, TypeError, ValueError)", mode="eval").body),
      "D13 bounded reads, pending writes and stream exceptions")
# PR-R125. On an inherited blocking pipe or terminal, a competing writer
# can consume the available capacity between the poll and the write.
contract("dev_progress", "timed_write", """
def write():
    return os.write(fd, block)
def timeout(_signum, frame):
    if frame is not None and frame.f_code is write.__code__:
        raise TimeoutError("progress output stalled")
alarm = signal.SIGALRM
previous = signal.pthread_sigmask(signal.SIG_BLOCK, {alarm, signal.SIGINT, signal.SIGTERM})
try:
    disposition = signal.getsignal(alarm)
    if (disposition not in (signal.SIG_DFL, signal.SIG_IGN)
            or signal.getitimer(signal.ITIMER_REAL) != (0, 0) or alarm in signal.sigpending()):
        raise OSError("progress timeout unavailable")
    signal.signal(alarm, timeout)
    try:
        signal.setitimer(signal.ITIMER_REAL, 0.01, 0.01)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {alarm})
        return write()
    finally:
        signal.pthread_sigmask(signal.SIG_BLOCK, {alarm})
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
        except OSError:
            signal.alarm(0)
        signal.signal(alarm, signal.SIG_IGN)
        signal.signal(alarm, disposition)
finally:
    signal.pthread_sigmask(signal.SIG_SETMASK, previous)
""", [
    ("frame.f_code is write.__code__", "True"),
    ("disposition not in (signal.SIG_DFL, signal.SIG_IGN)", "disposition != signal.SIG_DFL"),
    ("disposition not in (signal.SIG_DFL, signal.SIG_IGN)", "False"),
    ("alarm in signal.sigpending()", "alarm in previous or alarm in signal.sigpending()"),
    ("alarm in signal.sigpending()", "False"),
    ("signal.getitimer(signal.ITIMER_REAL) != (0, 0)", "False"),
    ("signal.setitimer(signal.ITIMER_REAL, 0.01, 0.01)", "signal.setitimer(signal.ITIMER_REAL, 0.01)"),
    ("signal.pthread_sigmask(signal.SIG_UNBLOCK, {alarm})", "pass"),
    ("signal.setitimer(signal.ITIMER_REAL, 0)", "pass"), ("signal.alarm(0)", "pass"),
    ("signal.signal(alarm, signal.SIG_IGN)", "pass"), ("signal.signal(alarm, disposition)", "pass"),
    ("signal.signal(alarm, disposition)", "signal.signal(alarm, signal.SIG_DFL)"),
    ("signal.pthread_sigmask(signal.SIG_SETMASK, previous)", "pass"),
])


def propagate_stream_error(tree):
    # Keep the exception guard independent of the invalid reopen cleanup.
    handler, = (node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler))
    handler.body = ast.parse("raise").body


# PR-R132 and PR-R125. Check each timed write path independently.
def untimed_regular_file(tree):
    regular, _ = matches_in(tree, ast.parse("self.timed = True").body[0])
    replace_node(tree, regular, ast.Pass())


def untimed_fallback(tree):
    _, fallback = matches_in(tree, ast.parse("self.timed = True").body[0])
    replace_node(tree, fallback, ast.Pass())


# PR-R133. Check access on inherited stderr before attempting any reopen.
contract("dev_progress", "Sink.__init__", """
self.pending = bytearray()
self.batching = False
self.fd = self.owned = self.socket = None
self.block = 65536
self.timed = False
try:
    fd = sys.stderr.fileno()
    access = fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE
    if access not in (os.O_WRONLY, os.O_RDWR):
        return
    info = os.fstat(fd)
    if stat.S_ISSOCK(info.st_mode):
        ...
    elif stat.S_ISREG(info.st_mode):
        self.timed = True
        self.fd = fd
    elif not os.get_blocking(fd):
        self.fd = fd
    elif stat.S_ISFIFO(info.st_mode) or os.isatty(fd):
        if not stat.S_ISFIFO(info.st_mode) or sys.platform == "linux":
            with contextlib.suppress(OSError, ValueError):
                path = f"/proc/self/fd/{fd}" if sys.platform == "linux" else os.ttyname(fd)
                self.owned = os.open(path, os.O_WRONLY | os.O_NONBLOCK | os.O_NOCTTY)
                if os.path.samestat(info, os.fstat(self.owned)) and not os.get_blocking(self.owned):
                    self.fd = self.owned
        if self.fd is None:
            if self.owned is not None:
                self.disable()
            self.timed = True
            self.block = select.PIPE_BUF
            self.fd = fd
    if self.fd is not None:
        self.ready = select.poll()
        self.ready.register(self.fd, select.POLLOUT)
except STREAM_ERRORS:
    self.disable()
""", [("sys.stderr", "sys.stdout"), propagate_stream_error, ("os.O_NONBLOCK", "0"),
      ("fcntl.F_GETFL", "fcntl.F_GETFD"), ("os.O_ACCMODE", "os.O_WRONLY"),
      ("access not in (os.O_WRONLY, os.O_RDWR)", "False"), ("os.O_RDWR", "os.O_RDONLY"),
      untimed_regular_file, untimed_fallback, ("contextlib.suppress(OSError, ValueError)", "contextlib.nullcontext()"),
      ("os.isatty(fd)", "False"), ("self.fd is None", "self.fd is None and stat.S_ISFIFO(info.st_mode)"),
      ("self.owned is not None", "False"), ("os.path.samestat(info, os.fstat(self.owned))", "True"),
      ("select.PIPE_BUF", "65536"), ("os.get_blocking(self.owned)", "False")])
contract("dev_progress", "Sink.disable", """
self.fd = None
self.pending.clear()
with contextlib.suppress(OSError):
    ...
""", [("self.fd = None", "pass"), ("self.pending.clear()", "pass")])
# PR-R132. Even an overflowing batch cannot spend a drain budget per line.
contract("dev_progress", "Sink.batch", """
self.batching = True
try:
    yield
finally:
    self.batching = False
    self.drain()
""", [("self.batching = True", "pass"), ("self.batching = False", "pass"), ("self.drain()", "pass"),
      ("contextlib.contextmanager", "contextlib.nullcontext")],
         extra=lambda tree: structure(tree.decorator_list, [ast.parse("contextlib.contextmanager", mode="eval").body]))
contract("dev_progress", "Sink.write", """
if self.fd is None or not text:
    return
data = text.encode("utf-8", "replace")
if len(self.pending) + len(data) > self.LIMIT:
    self.disable()
    return
self.pending.extend(data)
if not self.batching:
    self.drain()
""", [("self.disable()", "pass"), ("self.pending.extend(data)", "self.pending.extend(data[:1])"),
      ("not self.batching", "True"), ("self.disable()", "self.drain()")])
contract("dev_progress", "Sink.drain", """
if self.fd is None or not self.pending:
    return
deadline = time.monotonic() + (0.2 if final else 0.005)
try:
    while self.pending and time.monotonic() < deadline:
        ready = self.ready.poll(10 if final else 0)
        if not ready:
            if final:
                continue
            return
        if not ready[0][1] & select.POLLOUT:
            raise OSError("progress output unavailable")
        block = self.pending[:self.block]
        try:
            if self.timed:
                written = timed_write(self.fd, block)
            elif self.socket is None:
                written = os.write(self.fd, block)
            else:
                written = self.socket.send(block, socket.MSG_DONTWAIT)
        except BlockingIOError:
            if final:
                continue
            return
        if written <= 0:
            raise OSError("progress output closed")
        del self.pending[:written]
except STREAM_ERRORS:
    self.disable()
""", [
    ("time.monotonic() < deadline", "True"), ("self.ready.poll(10 if final else 0)", "self.ready.poll()"),
    ("timed_write(self.fd, block)", "os.write(self.fd, block)"), ("not ready[0][1] & select.POLLOUT", "False"),
    ("socket.MSG_DONTWAIT", "0"), ("del self.pending[:written]", "self.pending.clear()"),
    ("self.disable()", "raise"),
])
contract("dev_progress", "Sink.close", """
try:
    self.drain(final=True)
finally:
    self.disable()
""", [("self.drain(final=True)", "pass")])

# D02, D05, D07-D10. The decision is per command. Both filtered modes
# construct a new recognizer for each child, independent of diagnostics.
contract("dev_progress", "Progress.__init__", """
self.started = started
self.plan = plan
self.stdout_tty = is_terminal(sys.stdout)
self.terminal = self.stdout_tty and is_terminal(sys.stderr)
self.mode = selection or ("raw" if self.terminal else "compact")
self.sink = Sink()
self.next_counter = 0
self.overwrite = False
self.raw = None
""", [
    ("is_terminal(sys.stdout)", "is_terminal(sys.stderr)"),
    ("self.next_counter = 0", "pass"),
    ("self.stdout_tty and is_terminal(sys.stderr)", "self.stdout_tty or is_terminal(sys.stderr)"),
    ('"raw" if self.terminal else "compact"', '"compact"'),
    ('selection or ("raw" if self.terminal else "compact")', '"raw" if self.terminal else selection or "compact"'),
])
contract("dev_progress", "Progress.child", """
if self.mode == "raw":
    self.raw = RawMirror(self.sink)
    return self.raw
return ProgressMirror(self, package, ordinal, home)
""", [
    ('self.mode == "raw"', 'self.mode != "compact"'),
    ('return ProgressMirror(self, package, ordinal, home)', 'return RawMirror(self.sink)'),
    ('return self.raw', 'return ProgressMirror(self, package, ordinal, home)'),
])
contract("dev_progress", "Progress.line", r"""
seconds = int(time.monotonic() - self.started)
clock = f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
prefix = f"[{ordinal[0]}/{ordinal[1]}] " if ordinal else ""
line = f"{prefix}{text} | {clock}"
if self.terminal and self.mode == "compact":
    width = columns(sys.stderr)
    if len(line) > width and short:
        line = short + " " + clock if len(short) + len(clock) < width else short
    self.sink.write("\r" + line[:width].ljust(width))
    self.overwrite = True
else:
    self.sink.write(line + "\n")
""", [
    ("time.monotonic()", "time.time()"), ("seconds // 60 % 60", "seconds // 60"),
    ('self.terminal and self.mode == "compact"', 'self.mode == "compact"'),
    ('line[:width]', 'line'), (r'line + "\n"', r'line + "\r"'),
])
contract("dev_progress", "Progress.parent", """
if self.mode != "full" and number is None and not text.startswith("Policy "):
    return
if text.startswith("Installing ") and self.mode == "raw":
    return
self.line(text, (number, total) if number else None, short=text.removeprefix("Installing "))
""", [('self.mode != "full"', 'True'), ('self.mode == "raw"', 'False')])
contract("dev_progress", "Progress.finish", """
self.clear()
self.sink.drain(final=True)
if self.sink.pending:
    self.sink.disable()
""", [("self.clear()", "pass"), ("self.sink.drain(final=True)", "pass"), ("self.sink.disable()", "pass")])
contract("dev_progress", "Progress.end_child", """
if self.raw is not None:
    self.raw.feed(b"", final=True)
    self.raw = None
self.clear()
""", [('self.raw.feed(b"", final=True)', "pass")])
contract("dev_progress", "Progress.clear", r"""
if self.overwrite:
    self.sink.write("\r" + " " * columns(sys.stderr) + "\r")
    self.overwrite = False
""", [("self.overwrite", "True")])
contract("dev_progress", "Progress.warning", """
self.clear()
self.sink.write(message)
""", [("self.clear()", "pass")])

# D03-D06, D11, PR-R121. Keep the actual target and stage separate from the
# enclosing installation ordinal, and never round incomplete work up to 100%.
contract("dev_progress", "ProgressMirror.__init__", """
self.work = re.escape(home + "/.cache/kervlo/work/") + r"(work-[a-z0-9_]{8})/"
self.display, self.package, self.ordinal = display, package, ordinal
self.full = display.mode == "full"
self.partial = b""
self.targets = {}
pending = [package]
while pending:
    name = pending.pop()
    if name not in self.targets:
        item = self.targets[name] = display.plan[name]
        pending.extend(item["build"] + item["runtime"])
self.index = 0
self.total = None
self.target = None
self.reset()
""", [('display.mode == "full"', 'False'), ('item["build"] + item["runtime"]', 'item["runtime"]'),
      ('re.escape(home + "/.cache/kervlo/work/")', '".*/"'), ('"(work-[a-z0-9_]{8})/"', '"(.+)/"')])
contract("dev_progress", "ProgressMirror.reset", """
if self.target:
    self.display.clear()
self.target = self.identity = self.stage = self.generator = None
self.scratch = None
self.label = ""
self.invocation = False
self.count = self.shown = None
self.refresh = 0
""", [('self.count = self.shown = None', 'pass'), ('self.invocation = False', 'pass'),
      ('self.scratch = None', 'pass'), ('self.refresh = 0', 'self.display.next_counter = 0')])
# PR-R131. Targets and stages transition immediately. Only a redirected
# compact count advances the command-wide deadline shared across children.
contract("dev_progress", "ProgressMirror.status", """
now = time.monotonic()
if not self.full and not transition:
    if self.display.terminal:
        if now < self.refresh:
            return
    elif self.count is None or self.shown == self.count or now < self.display.next_counter:
        return
target = self.target or self.package
short = target
text = "Installing " + target
if self.label:
    text += " | " + self.label
    short += " " + self.label
if self.count:
    done, total = self.count
    tenths = min(1000 if done == total else 999, (done * 1000 + total // 2) // total)
    value = f"{done}/{total} ({tenths // 10}.{tenths % 10}%)"
    text += " | Ninja " + value
    short += " " + value
if detail:
    text += " | " + detail
self.display.line(text, self.ordinal, short=short)
self.shown = self.count
if self.display.terminal:
    self.refresh = now + 0.25
elif not self.full and self.count is not None:
    self.display.next_counter = now + 30
""", [
    ("not self.full and not transition", "not transition"), ("not transition", "True"),
    ("self.count is None", "False"), ("self.shown == self.count", "False"),
    ("now < self.display.next_counter", "now < self.refresh"), ("self.count is not None", "True"),
    ("self.display.next_counter = now + 30", "self.refresh = now + 30"),
    ("self.target or self.package", "self.package"), ("999", "1000"),
    ("0.25", "0.01"), ("30", "1"),
])
contract("dev_progress", "ProgressMirror.end_invocation", """
self.invocation = False
self.count = None
if self.shown and not self.full and self.display.terminal:
    self.status(transition=True)
""", [("self.count = None", "pass"), ("self.invocation = False", "pass")])
# PR-R130. Check both command positions and distinguish objects and prose
# using the literal patterns as data, without importing the recognizer.
def nested_patterns(tree):
    patterns = {call.func.attr: re.compile(ast.literal_eval(call.args[0])) for call in ast.walk(tree)
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)}
    for line in ("cmake --build /other/nested", 'env X=1 "/usr/bin/cmake" --build .',
                 "cd /tmp && ninja -C other", "-- Performing build step for 'nested'", "meson compile -C sub",
                 "env LOG_LEVEL=warning cmake --build /other/nested", "cd /tmp/warning && ninja"):
        if patterns["match"].match(line) or not patterns["match"].match("build warning: " + line):
            return False
        if not any(patterns["search"].search(patterns["sub"].sub("", part))
                   for part in patterns["split"].split(line)):
            return False
    return not patterns["search"].search("Building CXX object dir/ninja.cc.o")


contract("dev_progress", "nested_build", r'''
if re.match(r"(?i)^ *(?:(?:build|cmake|meson|ninja) +|[^ ]+: +)?warning(?: *:| +at )", line):
    return False
for part in re.split(r"[;&|]+", line):
    part = re.sub(r"""\\?['"]""", "", part)
    if re.search(
            r"(?i)^ *(?:-- +)?Performing +(?:configure|build|install) +step\b"
            r"|(?:^|[ /\x60(])(?:ninja(?:-build)?|cmake3? +--(?:build|install)"
            r"|meson +compile)(?=$|[ \x60)<>])", part):
        return True
return False
''', [("return True", "return False"), ('re.split(r"[;&|]+", line)', '[line]'),
      (r'r"(?i)^ *(?:(?:build|cmake|meson|ninja) +|[^ ]+: +)?warning(?: *:| +at )"',
       r'r"(?i).*\bwarning\b"')], extra=nested_patterns)
contract("dev_progress", "ProgressMirror.activity", r"""
cmake = line.startswith("-- Build files have been written to: ")
meson = line.startswith("ninja: Entering directory ")
if cmake or meson:
    self.end_invocation()
    prefix = "-- Build files have been written to: " if cmake else "ninja: Entering directory `"
    notice = re.fullmatch(re.escape(prefix) + self.work + re.escape(self.stage) + ("" if cmake else "'"), line)
    if (notice and self.generator == ("cmake" if cmake else "meson")
            and self.scratch in (None, notice[1])):
        self.scratch = notice[1]
        self.invocation = True
        self.generator = None
    if self.full:
        self.status("Configure" if cmake else "Compile")
    return
if line.startswith("ninja: warning: "):
    return
if line.startswith(("ninja:", "-- Install", "Installing ", "FAILED:", "-- Configuring ")):
    self.end_invocation()
if self.invocation and re.match(r"\[[0-9]+/[0-9]+\]", line):
    match = re.fullmatch(r"\[([1-9][0-9]{0,6})/([1-9][0-9]{0,6})\] (.+)", line)
    if not match:
        self.end_invocation()
        return
    done, total = int(match[1]), int(match[2])
    if (done > total or (self.count and (done <= self.count[0] or total != self.count[1]))
            or (not self.count and done != 1)):
        self.end_invocation()
        return
    self.count = done, total
    activity = match[3]
    detail = "Compile" if activity.startswith(("Building ", "Compiling ")) else (
        "Link" if activity.startswith("Linking ") else "")
    self.status(detail if self.full else "")
    if done == total or nested_build(activity):
        self.end_invocation()
elif self.invocation and nested_build(line):
    self.end_invocation()
elif self.full:
    for prefix, label in (("-- Configuring ", "Configure"), ("checking ", "Configure"),
                          ("Compiling ", "Compile"), ("Building C", "Compile"), ("Linking ", "Link")):
        if line.startswith(prefix):
            self.status(label)
            break
""", [
    ('self.generator == ("cmake" if cmake else "meson")', 'True'),
    ('self.work', '".*/"'), ('re.escape(self.stage)', '"build"'),
    ('self.scratch in (None, notice[1])', 'True'), ('self.scratch = notice[1]', 'pass'),
    ('self.generator = None', 'pass'),
    ('if line.startswith("ninja: warning: "): return', 'pass'),
    ('line.startswith("ninja: warning: ")', 'line.startswith("ninja:")'),
    ('"ninja:"', '"ninja: warning:"'),
    (r'self.invocation and re.match(r"\[[0-9]+/[0-9]+\]", line)', r're.match(r"\[[0-9]+/[0-9]+\]", line)'),
    ('nested_build(activity)', 'False'), ('nested_build(line)', 'False'),
    (r're.match(r"\[[0-9]+/[0-9]+\]", line)', 'line.startswith("[")'),
    ('done > total', 'False'), ('done <= self.count[0]', 'False'), ('total != self.count[1]', 'False'),
    ('done != 1', 'False'), ('detail if self.full else ""', 'activity'),
    ('self.status(label)', 'self.status(line)'),
])
contract("dev_progress", "ProgressMirror.tick", """
with self.display.sink.batch():
    if not self.full and self.stage:
        self.status()
""", [("not self.full", "True"), ("self.display.sink.batch()", "contextlib.nullcontext()")])


# PR-R127. Exercise the literal grammars as data, without running the
# recognizer. A real installer header matches both grammars, so the AST
# control above also requires its branch to return before Ninja activity.
def check_marker_patterns():
    describe = function("dev_progress", "ProgressMirror.describe_line")
    activity = function("dev_progress", "ProgressMirror.activity")
    patterns = {node.targets[0].id: re.compile(ast.literal_eval(node.value.args[0]))
                for tree, names in ((describe, ("header", "marker")), (activity, ("match",)))
                for node in ast.walk(tree) if isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names}
    prefix, = [re.compile(ast.literal_eval(call.args[0])) for call in ast.walk(activity)
               if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "match"]
    warning, = [ast.literal_eval(branch.test.args[0]) for branch in activity.body
                if isinstance(branch, ast.If) and isinstance(branch.test, ast.Call)
                and isinstance(branch.body[0], ast.Return)]
    check("ninja: warning: premature end of file; recovering".startswith(warning)
          and not "ninja: error: loading build.ninja".startswith(warning)
          and not "ninja: Entering directory ".startswith(warning),
          "PR-R127 preserve the invocation only for Ninja warnings")
    selector = "llvm:" + "a" * 64
    header = f"[2/5] new build {selector} (23.1.7)"
    action = "[2/5] new build metadata"
    check(patterns["header"].fullmatch(header) and patterns["match"].fullmatch(header)
          and patterns["marker"].fullmatch(f"build {selector} stage stage-2")
          and not patterns["marker"].fullmatch("build warning: second stage uses fallback")
          and not patterns["header"].fullmatch(action) and patterns["match"].fullmatch(action)
          and not prefix.match("[note] new build requested") and prefix.match(action)
          and prefix.match("[0/5] invalid") and not patterns["match"].fullmatch("[0/5] invalid"),
          "PR-R127 distinguish installer records, warnings and Ninja counters")


check_marker_patterns()

# D12. Exercise the final ID route and the parent sanitization boundary.
contract("dev_records", "Command.__init__", """
...
self.display_progress = Progress(started, getattr(args, "progress", None), plan)
self.warning = self.display_progress.warning
self.observations = {}
""", [('getattr(args, "progress", None)', '"raw" if args.diagnostics else None')])
contract("dev_records", "Command.progress", """
self.display_progress.parent(safe(text), number, total)
""", [("safe(text)", "text")])
for before, after in [
        ("self.display_progress.stdout_tty", "self.display_progress.terminal"),
        ("failure_lines(self.fd, run, report, self.phase, self.reason, trusted=self.stop.published, "
         "guide=self.diagnostic_guide(), live_plan=self.display_progress.plan)",
         "failure_lines(self.fd, run, report, self.phase, self.reason, trusted=self.stop.published, "
         "guide=self.diagnostic_guide())"),
        ("self.pair.logs.name", '"20260101T000000Z-000000000000"'),
        ('"RUN_ID="', '"RUN="'), ('"Post-clean check  PENDING"', '"PASS"'),
        ('plan["expires"]', 'str(plan["expires"])[:4]'),
        ('report = self.report or {}', 'lines = [line[:79] for line in lines]'),
        ('lines.append("Logs ~/kervlo-test-logs/<Run>")', 'lines.append("RUN_ID=" + identifier)'),
        ('report = self.report or {}', 'lines.append("RUN_ID=" + identifier)'),
        ('report = self.report or {}', 'print("RUN_ID=" + identifier, file=output)')]:
    reject(function("dev_records", "display"), predicates["dev_records", "display"],
           lambda tree: substitute(tree, before, after), "D12 " + before)
    follow_up.append(("display", before))

# PR-R128. Compare the live fixed vocabulary to installer step literals,
# excluding dynamic command, workspace and metadata text.
fixed_phases = {call.args[0].value for call in ast.walk(modules["kervlo"])
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr in ("common", "step") and call.args
                and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)}
check(ast.literal_eval(assignment("dev_records", "INSTALL_PHASES")) == fixed_phases
      and "DIAGNOSTIC_ONLY" not in fixed_phases, "PR-R128 installer phase vocabulary")
contract("dev_records", "public_phase", """
if phase in INSTALL_PHASES:
    return True
parts = label.split("/")
if len(parts) != 4:
    return False
package, profile, stage, operation = parts
if package not in plan or package not in TOML_PROFILES:
    return False
system, _, registered = TOML_PROFILES[package]
stages = tuple(item.name for item in LLVM_STAGES) if registered == "llvm-bootstrap" else ("build",)
if profile != (registered or system) or stage not in stages:
    return False
if operation in ("setup", "prepare", "postprocess", "install"):
    return True
if operation == "build":
    return system != "files" and registered != "ninja-bootstrap"
if operation == "configure":
    return system in ("autotools", "cmake", "meson")
return ((operation == "bootstrap" and system == "bootstrap")
        or (operation == "Configure" and registered == "openssl")
        or (operation == "curl-config" and registered == "git"))
""", [("phase in INSTALL_PHASES", 'phase in INSTALL_PHASES or phase == "DIAGNOSTIC_ONLY"'),
      ("phase in INSTALL_PHASES", "False"), ("package not in plan", "False"),
      ("profile != (registered or system)", "False"), ("stage not in stages", "False"),
      ('operation == "configure"', 'operation != "configure"')])
contract("dev_records", "installation_detail", r"""
reason = failure_detail(reason)
if receipt_problem(row):
    status = "receipt " + row["receipt_status"]
    reason = f"{status} | {reason}" if live_plan is None and reason != "PASS" else status
diagnostics = row.get("diagnostics")
phase = diagnostics.get("failure_phase") if isinstance(diagnostics, dict) else None
label = phase.partition(" ")[0] if isinstance(phase, str) else ""
known = (len(label) <= 80 and re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+){0,4}", label)
         and not re.search(CREDENTIAL_DETAIL, label))
if known and live_plan is not None:
    known = public_phase(phase, label, live_plan)
prefix = f"{label} | " if known else ""
return f"{prefix}{child_outcome(row)} | {reason}"
""", [("public_phase(phase, label, live_plan)", "True"),
      ('live_plan is None and reason != "PASS"', 'reason != "PASS"'),
      ('live_plan is None and reason != "PASS"', 'False'),
      ("live_plan is not None", "live_plan is None"),
      ('f"{label} | "', 'f"{phase} | "')])

# PR-R129. The runner error may also be the command-level report reason.
contract("dev_records", "finish", """
if self.phase in ("smoke", "handoff"):
    ...
elif error is not None:
    ...
elif self.engine is not None and self.engine != 0:
    self.phase = "engine"
    report = self.report or {}
    if report.get("runner_error"):
        self.reason = "runner error, inspect summary.txt"
    elif report.get("counts", {}).get("FAIL"):
        self.reason = "installation failed"
    else:
        self.reason = report.get("reason") or "required evidence incomplete"
elif self.verify:
    ...
...
""", [('"runner error, inspect summary.txt"', 'report["runner_error"]'),
      ('report.get("runner_error")', 'False')])

# The lookahead covers the longest incomplete human Run line (32
# characters). The decoder, CR and ID fragments all survive split reads.
contract("dev_progress", "RawMirror.__init__", """
self.sink = sink
self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
self.tail = ""
self.cr = self.unfinished = False
""", [('"replace"', '"strict"')])
contract("dev_progress", "RawMirror.feed", r"""
text = self.decoder.decode(data, final)
if self.cr:
    text = "\r" + text
self.cr = not final and text.endswith("\r")
if self.cr:
    text = text[:-1]
text = text.replace("\r\n", "\n").replace("\r", "\n")
text = self.tail + "".join(c if c == "\n" or c.isprintable() else ascii(c)[1:-1] for c in text)
text = text.replace("RUN_ID=", "RUN ID ")
text = re.sub(r"Run (?=[0-9]{8}T[0-9]{6}Z-[a-f0-9]{12})", "ID: ", text)
end = len(text) if final else max(text.rfind("\n") + 1, len(text) - 32)
self.tail = text[end:]
output = text[:end]
if end:
    self.unfinished = text[end - 1] != "\n"
if final and self.unfinished:
    output += "\n"
    self.unfinished = False
self.sink.write(output)
""", [
    ('self.decoder.decode(data, final)', 'data.decode("utf-8", "replace")'),
    ('c.isprintable()', 'True'), ('text.replace("RUN_ID=", "RUN ID ")', 'text'),
    ('"ID: "', '"Run "'), ('len(text) - 32', 'len(text) - 4'), ('self.tail = text[end:]', 'self.tail = ""'),
    ('output = text[:end]', 'output = text[:4096]'), ('self.sink.write(output)', 'pass'),
    (r'output += "\n"', r'self.sink.write("\n")'),
    ('final and self.unfinished', 'False'),
])

# D14. Both build paths feed exactly the same execution options into the
# fingerprint. Do not turn progress into another excluded option on read.
contract("dev_engine", "run_engine", """
require(Path(sys.executable).is_absolute(), "dev build requires the selected absolute Python path")
options = {"jobs": args.jobs, "link_jobs": args.link_jobs, "diagnostics": args.diagnostics,
           "requested_limits": dict(zip(("jobs", "link_jobs"), overrides)),
           "llvm_extra_target": os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")}
if request is None:
    inputs = snapshot(root, recipes.index, plan)
    recipes.index.recheck()
else:
    inputs = request.inputs
planned_builds = [{"package": name, "version": item["version"]} for name, item in plan.items()]
exclusions = [{"package": name, "reason": item["disabled"]} for name, item in excluded.items()]
source_fingerprint = identity_hash(inputs)
if request is None:
    execution_fingerprint = execution_digest(source_fingerprint, args.names, planned_builds, exclusions, options)
else:
    selection = json.loads(json_line(request.selection()))
    execution_fingerprint = execution_digest(source_fingerprint, args.names, planned_builds, exclusions, options,
                                             selection)
...
""", [
    ("args.diagnostics", "args.progress"),
    ("identity_hash(inputs)", "identity_hash([inputs, args.progress])"),
    ("execution_digest(source_fingerprint, args.names, planned_builds, exclusions, options)",
     "execution_digest(source_fingerprint, args.names, planned_builds, exclusions, dict(options, progress=args.progress))"),
    ("json_line(request.selection())", "json_line(dict(request.selection(), progress=args.progress))"),
])
contract("test_verdicts", "execution_digest", """
require(type(version) is int and version in (1, 2), "unknown execution fingerprint")
if version == 2:
    require(type(options["diagnostics"]) is bool, "invalid diagnostics option")
    options = {key: value for key, value in options.items() if key != "diagnostics"}
inputs = {"source": source, "names": names, "plan": planned, "exclusions": exclusions, "options": options}
if tests is not None:
    inputs["selection"] = tests
return identity_hash(inputs)
""", [('key != "diagnostics"', 'key not in ("diagnostics", "progress")'),
      ("identity_hash(inputs)", "identity_hash([inputs, sys.stderr.isatty()])")])

# Check additional reads outside the matched suites as well. A correct
# digest call is insufficient if the caller inserts the mode afterwards.
def presentation_reads(tree):
    return Counter(node.attr if isinstance(node, ast.Attribute) else node.value
                   for node in ast.walk(tree)
                   if (isinstance(node, ast.Attribute)
                       and (node.attr == "display_progress" or node.attr == "progress"
                            and isinstance(node.value, ast.Name) and node.value.id == "args"))
                   or isinstance(node, ast.Constant) and node.value == "progress")


for name, module in modules.items():
    expected = {"dev_engine": {"display_progress": 3}, "dev_records": {"display_progress": 9, "progress": 1},
                "kervlo": {"progress": 1}}.get(name, {})
    check(presentation_reads(module) == expected, "D14 unexpected presentation access in " + name)
reject(function("dev_engine", "run_engine"), lambda tree: not presentation_reads(tree),
       lambda tree: substitute(tree, "command_state.initial = initial",
                               'initial["mode"] = command_state.display_progress.mode'),
       "D14 presentation in run metadata")
print("Issue #32: output routing, filtering, stages, counters, summaries and identities,",
      len(follow_up) - output_start, "additional mutations plus PR-R71 controls")
