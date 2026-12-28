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
    node, = (n for scope in scopes for n in scope.body if isinstance(n, ast.FunctionDef) and n.name == name
             and (module != "test_runtime" or name != "command" or scope == modules[module]))
    return node


def sequence(module, name, *tokens):
    text = ast.unparse(function(module, name))
    for token in tokens:
        position = text.find(token)
        check(position >= 0, f"{module}.{name} missing or out of order: {token}")
        text = text[position + len(token):]


sequence("kervlo", "arguments", "'--all'", "add_mutually_exclusive_group", "'--functional'",
         "'--acceptance'", "new.startswith(option)", "parser.parse_args()", "args.all and args.names")
sequence("kervlo", "main", "arguments()", "Policy.load()", "host_platform()", "prepare(", "run_build_test(")
sequence("build_test", "run_build_test", "if request is None:", "snapshot(root, recipes.index, plan)",
         "recipes.index.recheck()", "source_fingerprint = identity_hash(inputs)", "new_run(",
         "if request is not None:", "request.selection()", "if request is not None:", "tests = extended(")
sequence("test_install", "prepare", "resolve(", "selected =", "test_plan(", "for name in tests.tools",
         "if name not in primary", "snapshot(", "request.compare(")
sequence("test_install", "snapshot", "index.source_inputs(nodes)", "engine_digests(root)")
sequence("build_test", "run_build_test", "execution_digest(", "execution_digest(", "new_run(", "request.selection()",
         "'run.json'", "'results.jsonl'", "attempt(", "extended(", "finalize_run(")
sequence("build_test", "extended", "name not in plan", "name not in prepared", "attempt(", "audited(", "audited(",
         "run_tests(")
sequence("build_test", "install_child", "channel.fileno()", "check_paths(active=bool(active))",
         "authorize()", "validate()", "stop.check()", "Popen(")
sequence("kervlo", "update_packages", "store.locked(True)", "builder.execute(", "apply_selection(", "child.confirm(")
sequence("test_install", "receipt", "receive(", "ref(", "store.locked(False)", "verify=True", "fields = dict(", "return (fields,")
sequence("test_install", "read_installation", "store.locked(False)", "request.audit(", "store.active()",
         "build in store.profile(", "Installation(")
sequence("test_runner", "run_tests", "dispatch(", "journal.reconcile(")
sequence("test_install", "prepare", "test_plan(", "policy.watch(tests)", "Request(policy, tests")
sequence("test_runner", "watch", "self.permissions = Permissions(plan, self)")
sequence("build_test", "run_build_test", "request.policy.check")
sequence("test_runner", "check", "self.load()", "history.observe(current, phase, now)", "return (current, now)")
sequence("test_runner", "observe", "self.pending.items()", "intersect_permissions(", "self.block(")
sequence("test_runner", "dispatch", "permissions = policy.permissions", "prepare_tools(", "for case in plan.cases", "run_case(", "permissions.pending.pop(")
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


sequence("test_native", "debugger", "attempting = True", "process_audit_required=True", "abort=abort",
         "while child.poll() is None:", "rt.checkpoint()", "child.returncode == 0")
sequence("test_runner", "run_case", "def before_use", "validate()", "return permissions.authorize", "before_use, stop")
sequence("test_runner", "bind_equipment", "runtime.authorize()", "os.open(path", "runtime.authorize()",
         "os.O_EXCL", "runtime.inputs[dest]", "return freeze(bound)")
sequence("build_test", "run_build_test", "evidence.check_files()", "evidence.append('run.json'",
         "evidence.append('results.jsonl'", "validate_run, storage", "validate_run()", "finalize_run(")
sequence("test_runtime", "authorize", "self.recheck(self.remaining())", "self.boundary()", "self.remaining()", "check_expiry()")
sequence("build_test", "attempt", "InstallLog(stream)", "install_child(", "log.flush()", "evidence.seal(")
sequence("test_probes", "repo_help", "run_launcher(", "run_launcher(")
sequence("test_probes_transfer", "repo_init", "run_launcher(")
sequence("test_runtime", "start", "before_spawn()", "self.remaining()", "self.check_expiry()", "subprocess.Popen(")
sequence("test_install", "child_channel", "yield child", "child.incomplete(progress)")
sequence("build_test", "attempt", "new_builds=None", "receipt(", "failed_counts(")
sequence("test_runner", "emit", "self.inspect_files()", "self.events.write(", "self.stamp = current")
sequence("build_test", "run_build_test", "journal.inspect_files()", "extended(", "validate_run()", "finalize_run(")
sequence("test_install", "compare_inputs", "index.source_inputs(())", "engine_digests(root)",
         "sha256(index.read(Path(path))).hexdigest() == digest")
for kind, expressions in {
    "Request": ("compare_inputs(root, self.inputs)",),
    "Child": ("if self.inputs is None:", "snapshot(self.root, Catalog(self.root), self.nodes)",
              "identity_hash(current) == self.digest", "self.inputs = current", "compare_inputs(self.root, self.inputs)"),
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
inputs = ast.literal_eval(assignment("test_runner", "INPUT_FILES"))
check(inputs == {"git-ssh": ("key", "known_hosts", "wrong_hosts"), "mc-sftp": ("key", "known_hosts"),
                 "ssh-sftp": ("key",), "repo-verified-init": ("release_keys",), "wget-https": ("ca", "wrong_ca"),
                 "cmake-https": ("ca",), "git-https": ("ca",), "curl-https": ("ca",)}
      and all(contracts[key][3] == "transfer" for key in inputs), "unexpected equipment bindings")
sequence("test_runtime", "pin_file", "self.anchors[parent] = directory(", "self.inputs[path] = None",
         "os.open(path", "self.inputs[path] = os.fstat(")
sequence("test_probes_terminal", "confirm_server", "self.verify_socket()", "self.rt.cleanup_run if cleaning",
         "'display-message'", "'#{pid}'", "self.verify_socket()", "self.process.pid", "self.rejected = True")
sequence("test_probes_terminal", "call", "self.confirm_server(cleaning)", "run([*self.argv")
sequence("test_probes_terminal", "close", "self.call('kill-server', cleaning=True)")
sequence("test_probes_terminal", "tmux", "target.confirm_server()", "rt.pty(")
check(ast.unparse(function("test_probes_terminal", "confirm_server")).count("self.rejected =") == 1,
      "do not reject before the read-only ownership verdict")
sequence("test_install", "child_channel", "child.compare()", "yield child", "child.incomplete(progress)")
sequence("kervlo", "check_inputs", "self.test_child.compare()", "self.test_child.integrity_failed = True", "raise")
sequence("build_test", "attempt", "failed_counts(", "if result['integrity_failed']:", "add_runner_error(")
sequence("test_runtime", "pty", "self.authorize()", "os.write(master, reply)")
sequence("build_test", "publish_reports", "os.link(", "remove_own_file(", "validate()", "for name, writer in published",
         "regular_file(fd, name, os.fstat(writer.fileno()))", "expected = files[name]", "reader.read(", "checkpoint()")
sequence("test_probes_terminal", "tmux", "rt.defer(remove)", "rt.record(socket_directory=root", "Server(")
sequence("test_probes_terminal", "verify_socket", "socket_path=self.socket", "device=info.st_dev",
         "inode=info.st_ino", "expected_server=self.process.pid", "self.identity = info")
sequence("test_probes_terminal", "confirm_server", "raise Unsafe(", "verified_socket=self.socket",
         "owned_server=self.process.pid")
sequence("test_runtime", "pty", "pty.openpty()", "terminal=os.ttyname(slave)", "self.foreground(")
sequence("test_native", "consumer", "remote_basename=env['REMOTE']", "def confirm_unlink()",
         "remote_cleanup_unconfirmed=True", "rt.defer(confirm_unlink)", "rt.run([program]")
sequence("test_probes_transfer", "loopback", "rt.defer(confirm_shutdown)", "worker.start()")
sequence("test_runner", "run_tests", "for name in plan.targets", "os.dup(package_fd)", "journal.directories[name] = held",
         "journals.append(journal)", "dispatch(")
sequence("test_runner", "log", "self.validate_directories()", "self.directories[package]", "save_file(")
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
    altered = ast.parse(ast.unparse(listing)).body[0]
    altered.body[0].body.append(ast.parse(read).body[0])
    check(not absent_list_safe(altered), "unlocked read during TSV output")


sequence("kervlo", "operate", "recipes.items()", "if not present:", "return 0", "store.active()", "store.builds()")
sequence("kervlo", "spawn", "start_new_session=True", "os.WNOWAIT", "drain_worker(child)", "child.pid not in live_sessions()",
         "child.wait(", "confirm_group_exit(child.pid)", "child.pid not in live_sessions()", "store.reject()", "with contextlib.suppress(OSError, ValueError):", "print(",
         "CalledProcessError(child.returncode, command)")
sequence("build_test", "stop_child", "while time.monotonic()", "if child.poll() is None:", "os.killpg(")
sequence("kervlo", "confirm_group_exit", "os.killpg(group, 0)", "except ProcessLookupError:", "return")
shutdown = function("build_test", "stop_child")
signals = [n for n in ast.walk(shutdown) if isinstance(n, ast.Call) and ast.unparse(n.func) == "os.killpg"]
check(len(signals) == 1 and any(isinstance(n, ast.If) and ast.unparse(n.test) == "child.poll() is None"
      and not n.orelse and signals[0] in ast.walk(n) for n in shutdown.body), "reaped group signal")
sequence("kervlo", "drain_worker", "signal.SIGTERM", "signal.SIGKILL", "worker_state(child)", "os.killpg(",
         "worker_state(child)", "raise RuntimeError")
sequence("kervlo", "build", "detect_resources(", "parallelism(", "stage_settings(step.name, settings)",
         "KERVLO_JOBS=", "stage=step.name", "self.provenance(", "self.run_stage(")
sequence("build_test", "measured", "AUDIT_METER.set(", "yield", "audit_checkpoint('completion')",
         "totals['completed'] += 1", "AUDIT_METER.reset(")
sequence("build_test", "extended", "with measured(audits, stop, phase)", "read_installation(", "report['integrity_audits']")
sequence("test_runtime", "start", "os.pipe()", "pass_fds=(writer,)", "os.close(writer)", "for expected in (b'R', b'')", "os.read(reader, 1)")
child_source = ast.literal_eval(assignment("test_runtime", "_CHILD"))
for expression in ("resource.getrlimit(resource.RLIMIT_FSIZE)",
                   "limit if hard == resource.RLIM_INFINITY else min(hard, limit)",
                   "hard if soft == resource.RLIM_INFINITY else min(soft, hard)",
                   "resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))",
                   "os.set_inheritable(ready, False)", "os.write(ready, b'E')"):
    child = ast.parse(child_source)
    check(contains(child, expression), expression)
    altered = ast.unparse(child).replace(ast.unparse(ast.parse(expression, mode="eval")), "False")
    check(not contains(ast.parse(altered), expression), "launcher mutation survived")
sequence("test_native", "consumer", "rt.run([config, '--libs'])", "report ==", "'--vernum'", "flags += [search, library_flag]")
sequence("test_probes_terminal", "terminal_env", "get('term', 'xterm')", "re.fullmatch(pattern, term)",
         "terminal_entry(rt, term, wide)", "if not wide:", "return {'TERM': term, **extra}", "get('locale'",
         "env = {'LANG': name, 'LC_CTYPE': name, 'TERM': term}", "return {**env, **extra}")
observer_tree = ast.parse(ast.literal_eval(assignment("test_probes_transfer", "VERIFY_OBSERVER")))
for expression in ("os.path.samefile(provider, git)", "hashlib.sha256(payload + signature).hexdigest()",
                   "subprocess.run([gpg, *args], input=payload)", "os.getppid() != parent"):
    check(contains(observer_tree, expression), "missing verification observer check")
    altered = ast.unparse(observer_tree).replace(ast.unparse(ast.parse(expression, mode="eval")), "False")
    check(not contains(ast.parse(altered), expression), "observer mutation survived")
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
spawn_tail = function("kervlo", "spawn").body[-3:]
check(isinstance(spawn_tail[0], ast.With) and isinstance(spawn_tail[1], ast.If)
      and ast.unparse(spawn_tail[1].test) == "deferred"
      and contains(spawn_tail[1], "WorkerInterrupted(status)"), "interrupt lost during signal restoration")
sequence("audit", "llvm_outputs", "commands = list(exports['bin'])", "commands.append('lldb-server')",
         "for command in commands:", "target = artifact(", "'executable'")
controls = [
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
    ("test_probes_transfer", "evidence_bytes", "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK"),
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
    ("build_test", "extended", "stop.check()"),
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
    ("test_runner", "check", "history.observe(current, phase, now)"),
    ("test_runner", "observe", "self.pending.items()"),
    ("test_runner", "authorize", "policy.check(phase)"),
    ("test_runner", "run_case", "permissions.first.get(case[:2])"),
    ("kervlo", "main", 'Policy.load() if command == "build-test" and args.level else None'),
    ("build_test", "run_build_test", "compare_inputs(root, inputs)"),
    ("build_test", "run_build_test", "request.nodes if request else tuple(plan)"),
    ("build_test", "attempt", "delivery(nodes, fingerprint)"),
    ("test_install", "delivery", "[nodes, fingerprint]"),
    ("test_contracts", "require_cases", '{case["level"] for case in cases} == set(LEVELS)'),
    ("test_contracts", "require_cases", 'declared.get(key) == (fixture, level)'),
    ("test_runner", "validate_directories", "os.path.samestat(info, os.fstat(fd))"),
    ("test_runner", "validate_directories", "not root.st_mode & 0o7077"),
    ("test_runtime", "boundary", "private_root(self.fd)"),
    ("test_native", "consumer", "(rt.work / 'pending').lstat()"),
    ("test_probes_transfer", "loopback", "not worker.is_alive() and listener.fileno() == -1"),
    ("test_probes_terminal", "verify_socket", "info.st_ino"),
    ("build_test", "publish_reports", "reader.read(len(expected) + 1) == expected"),
    ("test_runtime", "start", "self.check_expiry()"),
    ("test_runner", "authorize", "phase == 'use'"),
    ("test_install", "failed_counts", "type(message['integrity_failed']) is bool"),
    ("build_test", "attempt", "result['integrity_failed']"),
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
    ("build_test", "seal", "hashlib.file_digest(stream, 'sha256').digest() == log.digest.digest()"),
    ("build_test", "check_files", "info.st_size == stamp.st_size"),
    ("build_test", "install_child", "active is None and authorize"),
    ("test_runner", "authorize", "checked >= expires"),
    ("test_runner", "authorize", "result.permissions if bind else result[0]"),
    ("test_runtime", "close", "self.descendants.finish()"),
    ("test_runtime", "finish", "account_processes() <= self.baseline"),
    ("test_runtime", "finish", "reap_adopted()"),
    ("test_runtime", "pty", "abort_terminal(child, master, data, abort)"),
    ("test_runner", "bind_equipment", "os.path.samestat(final, opened)"),
    ("test_runtime", "boundary", "info.st_ctime_ns == pinned.st_ctime_ns"),
    ("test_runner", "selection", "identity_hash(equipment)"),
    ("test_native", "debugger", "child.returncode == 0"),
    ("test_runner", "run_tests", "journal.summary(plan, {})"),
    ("build_test", "check_files", "stream.read(len(data) + 1) == data"),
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
for module, method, expression in controls:
    tree = function(module, method)
    check(contains(tree, expression), f"missing {module}.{method} guard: {expression}")
    original = ast.unparse(tree)
    target = ast.unparse(ast.parse(expression, mode="eval").body)
    mutated = ast.parse(original.replace(target, "False"))
    check(not contains(mutated, expression), f"mutation undetected: {expression}")


# Match statement lists within their actual owner. An ellipsis allows
# intervening work, never a jump over a direct exit from that suite.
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
                if not gap or isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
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
        with workspace(journal.fd, path) as (fd, anchors, inputs):
            runtime = Runtime(context, installation, declaration["fixture"], equipment, fd, anchors, inputs, deadline, before_use, stop)
            ...
            try:
                ...
                runtime.authorize()
                ...
                execute(runtime, declaration)
                status = "PASS"
            except Denied as error:
                ...
            except Unavailable as error:
                ...
            except Unsafe as error:
                ...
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
    return len(calls_to(tree, "run_tests")) == 1 and suite(tree, """
...
def audited(home, build, phase):
    with measured(audits, stop, phase):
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
        for path, fd, auxiliary in auxiliary_stores:
            directory(path, private=True)
            require(same_directory(path, fd), "auxiliary workspace changed")
            auxiliary.validate()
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
                installed[row["package"]] = audited(run / "home", row["build"], "attachment")
except KeyboardInterrupt:
    ...
except RUN_ERRORS as error:
    ...
report = run_tests(run, run_fd, request.tests, request.policy, installed, tuple(plan), verify,
                   install_aux, validate_all, stop, runner_error, results, handles, journals)
report["integrity_audits"] = audits
report["auxiliary_installs"] = prepared
validate_all(final_report=report)
return report
""")


def forwarded(tree):
    return suite(tree, """
...
try:
    ...
    try:
        with exclusive_file(fd, "events.jsonl") as events:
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
    return suite(tree, """
...
for case in plan.cases:
    try:
        run_case(case, installed, tools, permissions, verify, validate, stop)
        permissions.pending.pop(case[:2])
    except (Exception, KeyboardInterrupt):
        journal.fail("test evidence publication failed")
""")


def nested(tree, name):
    child, = (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    return child


def substitute(tree, before, after):
    # Select one complete statement or expression, including its context.
    target, = ast.parse(before).body
    replacement, = ast.parse(after).body
    if isinstance(target, ast.Expr) and isinstance(replacement, ast.Expr):
        target, replacement = target.value, replacement.value
    matches = [n for n in ast.walk(tree) if type(n) is type(target) and structure(n, target)]
    check(len(matches) == 1, f"{before}: expected one mutation site, got {len(matches)}")

    class Replace(ast.NodeTransformer):
        def visit(self, node):
            return replacement if node is matches[0] else super().visit(node)

    Replace().visit(tree)


def reject(original, predicate, change, label):
    altered = deepcopy(original)
    change(altered)
    check(ast.dump(original) != ast.dump(altered), f"ineffective mutation: {label}")
    # Require a syntactically valid round trip. Never count an exception as rejection.
    parsed, = ast.parse(ast.unparse(altered), feature_version=(3, 11)).body
    check(not predicate(normalized(parsed)), f"accepted mutation: {label}")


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
        lambda t: case_call(t, False),
        lambda t: case_call(t, True),
        lambda t: substitute(t, "not installation", "False"),
        lambda t: substitute(t, "installation.build[0] == package", "True"),
    )),
    ("build_test", "extended", extended_checks, (
        lambda t: substitute(nested(t, "verify"), "validate_all()", "pass"),
        lambda t: substitute(nested(t, "verify"), "audited(item.home, item.build, phase)", "item"),
        lambda t: substitute(nested(t, "validate_all"), "compare()", "pass"),
        lambda t: setattr(calls_to(t, "run_tests")[0].args[8], "id", "validate"),
    )),
    ("test_runner", "run_tests", forwarded, (
        lambda t: substitute(t, "dispatch(journal, plan, policy, installed, primary, verify, install_aux, validate, stop, runner_error)", "pass"),
    )),
    ("test_runner", "dispatch", dispatched, (
        lambda t: substitute(t, "run_case(case, installed, tools, permissions, verify, validate, stop)", "pass"),
    )),
]
for method, parameters in (
    ("run_tests", "run run_fd plan policy installed primary verify install_aux validate stop runner_error results handles journals"),
    ("dispatch", "journal plan policy installed primary verify install_aux validate stop runner_error"),
    ("run_case", "case installed tools permissions verify validate stop"),
):
    args = function("test_runner", method).args
    check([a.arg for a in args.posonlyargs + args.args] == parameters.split(), f"miswired {method}")


boundary_count = 0
for module, method, predicate, changes in boundaries:
    original = function(module, method)
    check(predicate(normalized(original)), f"invalid boundary: {method}")
    for change in changes:
        reject(original, predicate, change, method)
        boundary_count += 1
print(f"N04: {boundary_count} case boundary mutations")


# PR 23 follow-up. Check actual statement ownership, including negative
# controls that remove or move a guard without running product code.
def matches_statement(node, source):
    return ast.dump(node) == ast.dump(ast.parse(source).body[0])


follow_up = []


def contract(module, method, before, after, predicate):
    follow_up.append((method, before))
    original = function(module, method)
    check(predicate(original), f"{method}: invalid {before}")
    text = ast.unparse(original)
    check(before in text, f"{method}: missing mutation target {before}")
    altered = ast.parse(text.replace(before, after, 1)).body[0]
    check(not predicate(altered), f"{method}: accepted mutation of {before}")


def branch_has(tree, test, statement):
    return any(isinstance(n, ast.If) and ast.dump(n.test) == ast.dump(ast.parse(test, mode="eval").body)
               and any(matches_statement(s, statement) for s in n.body) for n in ast.walk(tree))


contract("kervlo", "spawn", "progress.cleanup_confirmed = False", "pass",
         lambda tree: any(isinstance(n, ast.ExceptHandler) and ast.unparse(n.type) == "BaseException"
                          and matches_statement(n.body[0], "progress.cleanup_confirmed = False")
                          and matches_statement(n.body[1], "store.reject()") for n in ast.walk(tree)))
contract("test_install", "incomplete", ", 'cleanup_confirmed': progress.cleanup_confirmed", "",
         lambda tree: contains(tree, """{'started': progress.new_builds, 'completed': len(progress.completed),
                                        'integrity_failed': self.integrity_failed, 'cleanup_confirmed': progress.cleanup_confirmed}"""))
contract("test_install", "failed_counts", "type(message['cleanup_confirmed']) is bool", "True",
         lambda tree: any(isinstance(n, ast.Call) and ast.unparse(n.func) == "require"
                          and contains(n.args[0], "type(message['cleanup_confirmed']) is bool") for n in ast.walk(tree)))
contract("build_test", "attempt", "if not result['cleanup_confirmed']:", "if False:",
         lambda tree: branch_has(tree, "not result['cleanup_confirmed']",
                                 "add_runner_error(result, 'child worker cleanup unconfirmed')"))
contract("build_test", "run_build_test", "runner_error or stop.signal is not None", "stop.signal is not None",
         lambda tree: branch_has(tree, "runner_error or stop.signal is not None", "break"))
contract("test_install", "confirm", "progress.cleanup_confirmed is True", "True",
         lambda tree: matches_statement(tree.body[0], 'require(progress.cleanup_confirmed is True, "worker cleanup unconfirmed")'))
contract("test_install", "receipt", "message[2] is True", "True",
         lambda tree: contains(tree.body[1], "message[2] is True"))
contract("build_test", "extended", "require(not error, error)", "pass",
         lambda tree: any(isinstance(n, ast.FunctionDef) and n.name == "install_aux"
                          and any(matches_statement(s, "require(not error, error)") for s in n.body)
                          for n in ast.walk(tree)))
contract("kervlo", "spawn", "leader_only=True", "leader_only=False",
         lambda tree: any(isinstance(n, ast.While) and contains(n, "time.sleep(0.2)")
                          and contains(n, "worker_state(child, leader_only=True)[0]")
                          and not any(contains(n, call) for call in ("worker_state(child)", "process_snapshot()",
                                                                     "child.poll()", "child.wait()"))
                          for n in ast.walk(tree)))
contract("kervlo", "worker_state", "child.pid if leader_only else None", "None",
         lambda tree: any(isinstance(n, ast.For) and ast.unparse(n.iter) ==
                          "process_snapshot(child.pid if leader_only else None)" for n in ast.walk(tree)))
contract("kervlo", "process_snapshot", "['-p', str(target)]", "['-ax']",
         lambda tree: matches_statement(tree.body[0], "selection = ['-ax'] if target is None else ['-p', str(target)]")
         and contains(tree, "[system_tool('ps'), *selection, '-o', 'uid=,pid=,ppid=,pgid=,stat=']"))
def timely_renewal(tree):
    return (matches_statement(tree.body[1], "self.check_host(current, phase, now)")
            and matches_statement(tree.body[2], "self.host_expires = min(policy.expires, current.expires)"))


for replacement in ("min(self.host_expires, current.expires)", "current.expires"):
    contract("test_runner", "observe", "min(policy.expires, current.expires)", replacement, timely_renewal)
contract("test_runner", "observe", "self.check_host(current, phase, now)", "pass", timely_renewal)
for deadline in ("self.host_expires", "current.expires"):
    contract("test_runner", "check_host", f"now >= {deadline}", f"now > {deadline}",
             lambda tree: branch_has(tree, "self.lost or current.identifier != self.policy.identifier "
                                     "or now >= self.host_expires or now >= current.expires",
                                     "self.lose_host(phase, now, current)"))
contract("test_runner", "lose_host", "self.pending:", "self.blocked:",
         lambda tree: matches_statement(tree.body[0], "self.lost = True") and any(
             isinstance(n, ast.For) and ast.unparse(n.iter) == "self.pending"
             and contains(n, "self.block(key, 'dedicated host permission lost', phase, now, current)") for n in tree.body))
contract("test_runner", "authorize", "self.check_host(current, phase, checked)", "pass",
         lambda tree: any(isinstance(n, ast.FunctionDef) and n.name == "check_expiry"
                          and matches_statement(n.body[0], "checked = policy.now()")
                          and contains(n.body[1], "self.check_host(current, phase, checked)")
                          and branch_has(n, "checked >= expires",
                                         "self.block(key, 'authorization expired before use', phase, checked, current)")
                          for n in tree.body))


def receipt_boundary(tree):
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try) or not isinstance(node.body[0], ast.With):
            continue
        block = node.body[0]
        if ast.unparse(block.items[0].context_expr) != "measured(audits, stop, receipt_phase)":
            continue
        return (matches_statement(block.body[0], "fields, observed = receipt(parent, run / 'home', result, package, request)")
                and matches_statement(node.body[1], "result.update(fields, receipt_status='PASS')")
                and any(ast.unparse(handler.type) == "KeyboardInterrupt"
                        and matches_statement(handler.body[0], "result['receipt_status'] = 'INTERRUPTED'")
                        and not any(isinstance(item, (ast.Return, ast.Raise)) for item in ast.walk(handler))
                        for handler in node.handlers))
    return False


contract("build_test", "attempt", "measured(audits, stop, receipt_phase)", "contextlib.nullcontext()", receipt_boundary)
contract("build_test", "attempt", "result['receipt_status'] = 'INTERRUPTED'", "return", receipt_boundary)
contract("build_test", "attempt", "if start_recorded:", "if False:",
         lambda tree: branch_has(tree, "start_recorded", "record_event(events, run_fd, result, 'finish', evidence, **details)"))
contract("build_test", "measured", "AUDIT_METER.reset(token)", "pass",
         lambda tree: any(isinstance(n, ast.Try) and matches_statement(n.finalbody[0], "AUDIT_METER.reset(token)")
                          and contains(n, "audit_checkpoint('completion')") for n in tree.body))
for method, phase in (("run_build_test", "primary_receipt"), ("extended", "auxiliary_receipt")):
    contract("build_test", method, repr(phase), "'attachment'",
             lambda tree: any(isinstance(n, ast.Call) and ast.unparse(n.func) == "attempt"
                              and dict((kw.arg, ast.unparse(kw.value)) for kw in n.keywords).items()
                              >= {"audits": "audits", "receipt_phase": repr(phase)}.items() for n in ast.walk(tree)))
contract("test_runner", "run_case", "post_audit = 'INTERRUPTED'", "journal.fail('post-test integrity check failed')",
         lambda tree: any(isinstance(n, ast.Try) and len(n.handlers) == 2
                          and matches_statement(n.body[0], "recheck()")
                          and ast.unparse(n.handlers[0].type) == "KeyboardInterrupt"
                          and matches_statement(n.handlers[0].body[0], "post_audit = 'INTERRUPTED'")
                          and not contains(n.handlers[0], "journal.fail('post-test integrity check failed')")
                          and contains(n.handlers[1], "journal.fail('post-test integrity check failed')")
                          for n in ast.walk(tree)))
contract("test_runner", "run_tests", "stop.signal is None or runner_error", "True",
         lambda tree: branch_has(tree, "stop.signal is None or runner_error", "journal.fail('missing final installation audit')"))


def confined_entry(tree):
    loop = next(n for n in tree.body if isinstance(n, ast.For))
    return (contains(loop, "host_file(candidate, observe=observe)") and contains(loop, "path.is_relative_to(base)")
            and branch_has(loop, "values is None",
                           "raise Unavailable('required system terminal capabilities unavailable')")
            and isinstance(loop.body[-1], ast.Return)
            and not any(isinstance(n, ast.Call) and ast.unparse(n.func) == "rt.run" for n in ast.walk(tree)))


contract("test_probes_terminal", "terminal_entry", "path.is_relative_to(base)", "True", confined_entry)
contract("test_probes_terminal", "terminal_entry",
         "raise Unavailable('required system terminal capabilities unavailable')", "continue", confined_entry)
contract("test_probes_terminal", "entry_capabilities", "strings <= index", "False",
         lambda tree: branch_has(tree, "table + size > len(data) or strings <= index", "return None"))

contract("audit", "readelf_query", "inspection_command(", "subprocess.run(",
         lambda tree: any(isinstance(n, ast.Call) and ast.unparse(n.func) == "inspection_command"
                          and ast.unparse(n.args[0]) == "[path, option]"
                          and any(k.arg == "timeout" and ast.unparse(k.value) == "20" for k in n.keywords)
                          for n in ast.walk(tree)))

contract("test_probes_terminal", "entry_capabilities", "end <= table + offset", "False",
         lambda tree: branch_has(tree, "end <= table + offset", "return None")
         and contains(tree, "data[table + offset:end].hex()"))
contract("test_probes_terminal", "terminal_env", "expected if consumer else {}", "{}",
         lambda tree: contains(tree, "expected if consumer else {}")
         and contains(tree, "terminal_entry(rt, term, wide)"))

for field, valid, invalid in (
    ("DARWIN_STATE", (b"H", b"?", b"HE", b"?E", b"Z+", b"R<s+", b"UE"), (b"Q", b"EH", b"Zbad")),
    ("LINUX_STATE", (b"Ssl+", b"R<", b"Z", b"t", b"I"), (b"H", b"?E", b"ZR", b"Zbad")),
):
    pattern = ast.literal_eval(assignment("kervlo", field))
    check(all(re.fullmatch(pattern, value) for value in valid), "valid process state rejected")
    check(not any(re.fullmatch(pattern, value) for value in (*invalid, b"", b"+")), "invalid process state")


def scoped_snapshot(tree):
    loop = next(n for n in tree.body if isinstance(n, ast.For))
    return (contains(loop.body[1], "all(field.isdigit() for field in (uid, pid, parent, group))")
            and contains(loop.body[2], "int(pid) not in seen")
            and branch_has(loop.body[4], "target is not None and (int(pid) != target or int(uid) != os.getuid())",
                           "raise ChildProcessError('unexpected worker identity')")
            and branch_has(loop.body[5], "int(uid) != os.getuid()", "continue")
            and matches_statement(loop.body[6], "pattern = DARWIN_STATE if sys.platform == 'darwin' else LINUX_STATE")
            and matches_statement(loop.body[7], "require(re.fullmatch(pattern, state), 'invalid process state')")
            and branch_has(loop.body[8], "target is not None",
                           "require(not state.startswith(b'?'), 'unknown targeted process state')"))


for original, mutation in (("re.fullmatch(", "re.match("),
                           ("require(re.fullmatch(pattern, state), 'invalid process state')", "re.fullmatch(pattern, state)"),
                           ("continue", "pass"), ("int(pid) != target", "False"),
                           ("int(pid) not in seen", "True"), ("not state.startswith(b'?')", "True")):
    contract("kervlo", "process_snapshot", original, mutation, scoped_snapshot)
contract("kervlo", "worker_state", "not state.startswith(b'?')", "True",
         lambda tree: branch_has(tree, "pid == child.pid",
                                 "require(not state.startswith(b'?'), 'unknown worker leader state')")
         and branch_has(tree, "pid == child.pid", "leader = state.startswith(b'Z')"))

contract("test_runner", "observe", "now < self.case_expires[key]", "True",
         lambda tree: any(isinstance(n, ast.Try)
                          and contains(n.body[1], "key not in self.case_expires or now < self.case_expires[key]")
                          and contains(n.body[2], "intersect_permissions(case, current.grants, now, LIMITS['seconds'], blocked=self.blocked)")
                          and matches_statement(n.body[3], "self.case_expires[key] = min((grant.expires for grant in grants), default=self.host_expires)")
                          for n in ast.walk(tree)))

contract("test_install", "incomplete", "type(progress.cleanup_confirmed) is bool", "True",
         lambda tree: branch_has(tree, "not self.sent",
                                 "require(type(progress.cleanup_confirmed) is bool, 'invalid worker cleanup state')"))

contract("test_runner", "authorize", "min(remaining, self.host_expires - now)", "remaining",
         lambda tree: any(matches_statement(n, "remaining = min(remaining, self.host_expires - now)") for n in tree.body)
         and contains(tree, "intersect_permissions(case, current.grants, now, remaining, blocked=self.blocked)")
         and contains(tree, "TestContext.bind(case, *bind, current.grants, now, remaining, blocked=self.blocked)"))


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
    check(not native_terminal_contract(fixture_source.replace(comparison, "1")), "native terminal mutation accepted")
    follow_up.append(("CURSES", comparison))

def recorded_tool(tree):
    loop = next(n for n in tree.body if isinstance(n, ast.For))
    scope = loop.body[-1]
    return (isinstance(scope, ast.Try)
            and contains(scope.body[1], "install_aux(name, authorize, result)")
            and all(isinstance(h.body[-1], ast.Raise) for h in scope.handlers
                    if ast.unparse(h.type) in ("KeyboardInterrupt", "Exception"))
            and matches_statement(scope.finalbody[0], "journal.tools.append(result)")
            and matches_statement(scope.finalbody[1].body[0], "journal.emit('tool', **result)")
            and contains(scope.finalbody[1].handlers[0], "journal.fail('tool evidence publication failed')")
            and sum(isinstance(n, ast.Call) and ast.unparse(n.func) == "journal.emit" for n in ast.walk(tree)) == 1)


for statement in ("journal.tools.append(result)", "journal.emit('tool', **result)",
                  "journal.fail('tool evidence publication failed')"):
    contract("test_runner", "prepare_tools", statement, "pass", recorded_tool)
contract("test_runner", "prepare_tools", "install_aux(name, authorize, result)", "install_aux(name, authorize, {})",
         recorded_tool)
contract("test_runner", "reconcile", "observed_tools != self.tools", "False",
         lambda tree: branch_has(tree, "observed_tools != self.tools", "self.fail('tool evidence mismatch')"))
contract("test_runner", "remember_failure", "reason not in errors", "True",
         lambda tree: branch_has(tree, "reason not in errors", "errors.append(reason)")
         and matches_statement(tree.body[-1], "return errors[0]"))
contract("test_runner", "fail", "remember_failure(self.errors, reason)", "reason",
         lambda tree: matches_statement(tree.body[0], "self.error = remember_failure(self.errors, reason)"))
contract("build_test", "validation_failure", "remember_failure(report['runner_errors'], reason)", "str(error)",
         lambda tree: matches_statement(tree.body[0], "report['success'] = False")
         and matches_statement(tree.body[-1], "report['runner_error'] = remember_failure(report['runner_errors'], reason)"))
for owner, call, validator in (("extended", "validation_failure(final_report, stage, error)", "validate()"),
                               ("run_build_test", "validation_failure(tests, 'run evidence', error)", "validate_run()")):
    contract("build_test", owner, call, "pass",
             lambda tree: any(isinstance(n, ast.Try) and matches_statement(n.body[0], validator)
                              and any(ast.unparse(h.type) == "RUN_ERRORS" and contains(h, call)
                                      for h in n.handlers) for n in ast.walk(tree)))
contract("build_test", "extended", "validate_all(final_report=report)", "validate_all()",
         lambda tree: matches_statement(tree.body[-2], "validate_all(final_report=report)")
         and branch_has(tree, "final_report is None", "raise"))
contract("build_test", "validation_failure", "{stage}", "test",
         lambda tree: matches_statement(tree.body[1], "reason = f'final {stage} validation failed: {type(error).__name__}'"))

contract("test_runner", "failure", "error.args == ('case deadline exceeded',)", "True",
         lambda tree: branch_has(tree, "type(error) is TimeoutError and error.args == ('case deadline exceeded',)",
                                 "return 'case deadline exceeded'")
         and matches_statement(tree.body[-1], "return type(error).__name__"))

def auxiliary_outcome(tree):
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "install_aux")
    return (branch_has(fn, "result.get('receipt_status') == 'PASS'",
                       "outcome['receipt'] = dict(build_id=result['build'][2], version=result['version'], prefix=result['prefix'])")
            and branch_has(fn, "result.get('receipt_status') == 'INTERRUPTED'", "outcome['interrupted_at'] = 'receipt'")
            and any(isinstance(n, ast.Try) and contains(n, "audited(path / 'home', result['build'], 'auxiliary')")
                    and ast.unparse(n.handlers[0].type) == "KeyboardInterrupt"
                    and matches_statement(n.handlers[0].body[0], "outcome['interrupted_at'] = 'audit'")
                    and isinstance(n.handlers[0].body[-1], ast.Raise) for n in fn.body))


for field in ("outcome['receipt']", "outcome['interrupted_at'] = 'receipt'", "outcome['interrupted_at'] = 'audit'"):
    contract("build_test", "extended", field, "ignored", auxiliary_outcome)
contract("test_runner", "prepare_tools", "'available': False", "'available': True",
         lambda tree: contains(tree, "{'name': name, 'installation': reference(None), 'available': False}")
         and branch_has(tree, "tool", "tools[name] = tool"))

def terminal_descriptor(tree):
    scope = next(n for n in tree.body if isinstance(n, ast.Try))
    verification = next(n for n in tree.body if isinstance(n, ast.FunctionDef))
    read = scope.body[2]
    return (matches_statement(tree.body[3], "rt.authorize()")
            and matches_statement(scope.body[0], "validate()")
            and matches_statement(scope.body[1].body[0], "fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)")
            and contains(verification, "host_file(alias) == target")
            and contains(verification, "terminal_stamp(component.lstat()) == terminal_stamp(stamp)")
            and contains(verification, "check_host_permissions(path, actual)")
            and contains(verification, "terminal_stamp(actual) == terminal_stamp(expected)")
            and matches_statement(read.body[0], "validate(fd)")
            and matches_statement(read.body[1], "data = os.read(fd, ENTRY_LIMIT + 1)")
            and matches_statement(read.body[-1], "validate(fd)")
            and matches_statement(read.finalbody[0], "os.close(fd)")
            and contains(scope.body[3], "rt.pinned.setdefault(component, stamp)")
            and contains(scope.body[4], "rt.boundary()"))


for original, replacement in (("os.O_NOFOLLOW", "0"), ("os.O_NONBLOCK", "0"), ("validate(fd)\n            data", "pass\n            data"),
                              ("host_file(alias) == target", "True"), ("terminal_stamp(component.lstat())", "terminal_stamp(stamp)"),
                              ("check_host_permissions(path, actual)", "pass"), ("terminal_stamp(actual)", "terminal_stamp(expected)"),
                              ("os.close(fd)", "pass"), ("rt.pinned.setdefault(component, stamp)", "stamp")):
    contract("test_probes_terminal", "read_terminal", original, replacement, terminal_descriptor)

# Check inclusive ceilings in source together with the declared boundaries.
for key, limit in (("ENTRY_LIMIT", 32768), ("LEGACY_LIMIT", 4096), ("NAME_LIMIT", 128)):
    check(ast.literal_eval(assignment("test_probes_terminal", key)) == limit, f"wrong terminfo {key}")


def storage_kind(tree):
    return any(isinstance(node, ast.If) and ast.unparse(node.test) == "base_end == len(data)"
               and branch_has(node.body[0], "magic == 282 and base_end > LEGACY_LIMIT", "return None")
               and branch_has(node.orelse[0], "not valid_extension(data, base_end, width)", "return None")
               for node in tree.body)


for original, changed in (("base_end > LEGACY_LIMIT", "base_end >= LEGACY_LIMIT"),
                          ("base_end == len(data)", "magic == 282"),
                          ("not valid_extension(data, base_end, width)", "False")):
    contract("test_probes_terminal", "entry_capabilities", original, changed, storage_kind)
contract("test_probes_terminal", "entry_capabilities", "2 if magic == 282 else 4", "2",
         lambda tree: any(matches_statement(n, "width = 2 if magic == 0x011A else 4") for n in tree.body))
for method, condition, token, change in (
    ("entry_capabilities", "not 12 <= len(data) <= ENTRY_LIMIT", "<= ENTRY_LIMIT", "< ENTRY_LIMIT"),
    ("entry_capabilities", "magic not in (282, 542) or not 2 <= names <= NAME_LIMIT or min(flags, numbers, strings, size) < 0",
     "<= NAME_LIMIT", "< NAME_LIMIT"),
    ("entry_capabilities", "start > len(data) or data.find(b'\\0', 12, start) != start - 1", "!= start - 1", "> start - 1"),
    ("entry_capabilities", "any(value < -2 or value >= size for value, in struct.iter_unpack('<h', data[offsets:table]))",
     "value >= size", "value > size"),
    ("valid_fields", "any(flag not in (0, 1, 254) for flag in data[start:start + flags])",
     "(0, 1, 254)", "(0, 1, 254, 255)"),
    ("valid_fields", "numeric + numbers * width > len(data) or any(data[start + flags:numeric])",
     "any(data[start + flags:numeric])", "False"),
    ("valid_extension", "start + 10 > len(data) or any(data[end:start])", "start + 10", "start + 8"),
    ("valid_extension", "table + size != len(data) or not valid_fields(data, start, flags, numbers, width)",
     "table + size != len(data)", "table + size > len(data)"),
    ("valid_extension", "items != count + used", "count + used", "count"),
    ("valid_extension", "offset != cursor - table", "offset != cursor - table", "False"),
    ("valid_extension", "offset != cursor - names", "offset != cursor - names", "False"),
    ("valid_extension", "end <= cursor", "end <= cursor", "end < cursor"),
):
    contract("test_probes_terminal", method, token, change,
             lambda tree: branch_has(tree, condition, "return None" if method == "entry_capabilities" else "return False"))
contract("test_probes_terminal", "valid_extension", "cursor == len(data)", "True",
         lambda tree: matches_statement(tree.body[-1], "return cursor == len(data)"))
contract("test_probes_terminal", "read_terminal", "os.read(fd, ENTRY_LIMIT + 1)", "os.read(fd, ENTRY_LIMIT)",
         terminal_descriptor)

contract("host_tools", "resolve_host_path", "raise ValueError('observed host alias changed') from error", "pass",
         lambda tree: any(isinstance(n, ast.Try) and contains(n.body[0], "os.readlink(entry)")
                          and branch_has(n.handlers[0], "observe is not None",
                                         "raise ValueError('observed host alias changed') from error")
                          for n in ast.walk(tree)))
contract("test_probes_terminal", "terminal_entry", "aliases.get(directory)", "base",
         lambda tree: contains(tree, "base in (root, aliases.get(directory)) and path.is_relative_to(base)"))

print(f"N04: {len(keys)} registrations, 6 probes, 3 invalid registries, 1 wrong binding, "
      f"{len(controls)} guard mutations and {len(follow_up)} PR follow-up mutations")
