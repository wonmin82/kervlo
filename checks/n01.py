"""Inspect engine files, input integrity and managed store boundaries without imports."""

import ast
from pathlib import Path
import re
import subprocess
import sys


def check(condition, reason):
    if not condition:
        raise SystemExit(reason)


tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "bin", "lib", "fixtures"]).split(b"\0")
paths = {Path(raw.decode()) for raw in tracked if raw}
check({Path("bin/kervlo"), Path("lib/kervlo.py"), Path("lib/build.sh")} <= paths, "missing engine input")
for path in paths:
    check(path.is_file() and path.resolve() == Path.cwd() / path and path.stat().st_nlink == 1
          and all(re.fullmatch("[A-Za-z0-9_+.-]+", part) for part in path.parts), f"unsafe engine path {path}")

modules = {p.stem: ast.parse(p.read_bytes(), filename=str(p), feature_version=(3, 11))
           for p in paths if p.parent == Path("lib") and p.suffix == ".py"}
for name, module in modules.items():
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            check(not node.level and node.module, f"{name}: unsupported relative import")
            names = [node.module]
        else:
            continue
        for target in names:
            check(target in modules or target.split(".")[0] in sys.stdlib_module_names,
                  f"{name}: unknown import {target}")
        if isinstance(node, ast.ImportFrom) and node.module in modules:
            declared = set()
            for item in modules[node.module].body:
                if isinstance(item, (ast.FunctionDef, ast.ClassDef)):
                    declared.add(item.name)
                elif isinstance(item, (ast.Assign, ast.AnnAssign)):
                    declared.update(n.id for n in ast.walk(item) if isinstance(n, ast.Name)
                                    and isinstance(n.ctx, ast.Store))
                elif isinstance(item, (ast.ImportFrom, ast.Import)):
                    declared.update(a.asname or a.name for a in item.names)
            for alias in node.names:
                check(alias.name in declared, f"{name}: missing {node.module}.{alias.name}")


def function(name):
    module, method = name.split(".")
    found = [n for n in ast.walk(modules[module]) if isinstance(n, ast.FunctionDef) and n.name == method]
    check(len(found) == 1, f"ambiguous or missing function {name}")
    return found[0]


def expression(text):
    return ast.dump(ast.parse(text, mode="eval", feature_version=(3, 11)).body)


def contains(node, text):
    expected = expression(text)
    return any(ast.dump(n) == expected for n in ast.walk(node) if isinstance(n, ast.expr))


def calls(node, name):
    return sorted((n for n in ast.walk(node) if isinstance(n, ast.Call) and ast.unparse(n.func) == name),
                  key=lambda n: (n.lineno, n.col_offset))


def requires(name, *conditions):
    guards = [call.args[0] for call in calls(function(name), "require")]
    for condition in conditions:
        check(any(contains(g, condition) for g in guards), f"{name}: missing guard operand {condition}")


def sequence(name, *sites):
    node = function(name)
    position = (0, 0)
    for site in sites:
        match = next((c for c in calls(node, site) if (c.lineno, c.col_offset) > position), None)
        check(match, f"{name}: expected call to {site} after {position}")
        position = (match.lineno, match.col_offset)


def plain_call(statement):
    if isinstance(statement, (ast.Expr, ast.Assign, ast.AnnAssign)) and isinstance(statement.value, ast.Call):
        return statement.value


def direct(block, method):
    return [(stmt, call) for stmt in block if (call := plain_call(stmt)) and
            ast.unparse(call.func).split(".")[-1] == method]


def result(stmt):
    target, = stmt.targets
    return ast.unparse(target)


def arguments(call):
    return [ast.unparse(arg) for arg in call.args]


def stable(call):
    return any(k.arg == "stable" and isinstance(k.value, ast.Constant) and k.value.value is True
               for k in call.keywords)


def local_nodes(node):
    # Comprehension targets and nested locals do not bind in the enclosing function.
    yield node
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        yield from (n for n in ast.walk(node) if isinstance(n, ast.Nonlocal))
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.stmt) and child is not node.body:
                yield from local_nodes(child)
        return
    for child in ast.iter_child_nodes(node):
        if isinstance(node, ast.comprehension) and child is node.target:
            continue
        if isinstance(node, ast.AnnAssign) and node.value is None and child is node.target:
            continue
        yield from local_nodes(child)


def rebinds(statement, names):
    for node in local_nodes(statement):
        if isinstance(node, ast.Name) and node.id in names and isinstance(node.ctx, (ast.Store, ast.Del)):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler,
                             ast.MatchAs, ast.MatchStar)) and node.name in names:
            return True
        if isinstance(node, ast.alias) and (node.asname or node.name.split(".")[0]) in names:
            return True
        if isinstance(node, ast.MatchMapping) and node.rest in names:
            return True
        if isinstance(node, ast.Nonlocal) and names.intersection(node.names):
            return True
    return False


def verification(node):
    # Follow the descriptor and the snapshot returned by each check, not local spellings.
    check(len(node.args.args) == 5, "unknown download verification inputs")
    _, path, stream, expected, checksum = [a.arg for a in node.args.args]
    hashes = direct(node.body, "stream_digest")
    check(len(hashes) == 1, "missing or ambiguous stream digest")
    hashed, digest = hashes[0]
    check(ast.unparse(digest.func) == "stream_digest" and arguments(digest) == [stream] and not digest.keywords,
          "digest must read the checked stream")
    check(isinstance(hashed, ast.Assign) and len(hashed.targets) == 1 and isinstance(hashed.targets[0], ast.Name),
          "unknown digest binding")
    actual = result(hashed)
    check(actual != checksum, "digest overwrites expected checksum")
    snapshots = direct(node.body, "check_download")
    before = [s for s, c in snapshots if s.lineno < hashed.lineno and arguments(c) == [path, stream, expected]]
    check(before, "missing initial descriptor check")
    before = before[-1]
    check(any(before.lineno < s.lineno < hashed.lineno and ast.unparse(c.func.value) == stream
              and arguments(c) == ["0"] for s, c in direct(node.body, "seek")), "rewind checked stream")
    after = [s for s, c in snapshots if s.lineno > hashed.lineno and stable(c)
             and arguments(c) == [path, stream, result(before)]]
    check(after, "missing stable descriptor check after hashing")
    after = after[0]
    mismatch = [s for s in node.body if isinstance(s, ast.If) and s.lineno > hashed.lineno
                and isinstance(s.test, ast.Compare) and isinstance(s.test.ops[0], ast.NotEq)
                and len(s.test.ops) == 1 and {ast.unparse(s.test.left), ast.unparse(s.test.comparators[0])}
                == {actual, checksum} and any(isinstance(n, ast.Raise) for n in s.body)]
    check(mismatch, "reject mismatched bytes before returning")
    protected = {checksum, stream, "stream_digest"}
    for statement in node.body:
        if statement is mismatch[0]:
            break
        check(not rebinds(statement, protected), "stream, checksum or digest rebound before comparison")
        if statement is hashed:
            protected.add(actual)
    returns = [n for s in node.body for n in local_nodes(s) if isinstance(n, ast.Return)]
    check(returns and all(n.lineno > max(mismatch[0].end_lineno, after.lineno) and n.value
          and ast.unparse(n.value) == result(after) for n in returns), "reject mismatched bytes before returning")


def publication(node):
    checksum = node.args.args[-1].arg
    scopes = [(n, item) for n in ast.walk(node) if isinstance(n, ast.With) for item in n.items
              if isinstance(item.context_expr, ast.Call) and ast.unparse(item.context_expr.func) == "download_stream"]
    cached, item = next((n, i) for n, i in scopes if arguments(i.context_expr)[-1] == "'rb'")
    handle, target, _ = arguments(item.context_expr)
    hit_branch, = (s for s in node.body if isinstance(s, ast.If) and cached in s.body)
    hits = direct(cached.body, "verify_download")
    check(any(result(s) == handle and arguments(c)[0] == target + ".name"
              for b in hit_branch.body if isinstance(b, ast.With) and b.lineno < cached.lineno
              for s, c in direct(b.body, "open")), "open cached file")
    check(hits and any(arguments(hits[0][1]) == [target, ast.unparse(item.optional_vars), result(s), checksum]
                       for b in hit_branch.body if isinstance(b, ast.With) and b.lineno < cached.lineno
                       for s, c in direct(b.body, "checked") if arguments(c)[0] == target),
          "verify cache hit on its open stream")
    yields = [n for n in ast.walk(hit_branch) if isinstance(n, ast.Yield)]
    check(yields and all(n.lineno > cached.end_lineno and ast.unparse(n.value) == f"({target}, None)" for n in yields)
          and not any(calls(hit_branch, action) for action in ("os.unlink", "os.replace", "os.rename")),
          "preserve and verify existing cache entry")

    scope, item = next((n, i) for n, i in scopes if calls(n, "os.link"))
    handle, temporary, mode = arguments(item.context_expr)
    stream = ast.unparse(item.optional_vars)
    opened, = (c for s, c in direct(node.body, "open") if result(s) == handle and s.lineno < scope.lineno)
    directory, = [ast.unparse(k.value) for k in opened.keywords if k.arg == "dir_fd"]
    check(mode == "'r+b'" and arguments(opened)[0] == temporary + ".name"
          and contains(opened, "os.O_EXCL") and contains(opened, "os.O_CREAT"),
          "exclusive transfer file")
    attempt, = (n for n in scope.body if isinstance(n, ast.Try) and direct(n.body, "link"))
    start, initial = direct(attempt.body, "check_download")[0]
    (verified, verify), = direct(attempt.body, "verify_download")
    (link, publish), = direct(attempt.body, "link")
    transfer, = (s for s in attempt.body if isinstance(s, ast.Expr) and isinstance(s.value, ast.Yield))
    check(start.lineno < transfer.lineno < verified.lineno < link.lineno
          and any(arguments(initial) == [temporary, stream, result(s)] and arguments(c) == [handle]
                  for b in scope.body if isinstance(b, ast.With) and b.lineno < attempt.lineno
                  for s, c in direct(b.body, "fstat"))
          and ast.unparse(transfer.value.value) == f"({target}, {stream})"
          and arguments(verify) == [*arguments(initial), checksum], "verify the transferred file before publication")
    check(any(verified.lineno < s.lineno < link.lineno and stable(c)
              and arguments(c) == [temporary, stream, result(verified)]
              for s, c in direct(attempt.body, "check_download")), "stable file required immediately before link")
    options = {k.arg: ast.unparse(k.value) for k in publish.keywords}
    check(calls(node, "os.link") == [publish] and arguments(publish) == [temporary + ".name", target + ".name"]
          and not calls(node, "os.replace") and not calls(node, "os.rename")
          and options.get("follow_symlinks") == "False" and options.get("src_dir_fd") == options.get("dst_dir_fd") == directory,
          "publish only by exclusive link")
    failure, = (h for h in attempt.handlers if ast.unparse(h.type) == "BaseException")
    check(any(ast.unparse(h.type) == "StoreBoundary" and h.lineno < failure.lineno for h in attempt.handlers)
          and calls(failure, "os.unlink"), "preserve untrusted files on boundary failure")
    for unlink in calls(node, "os.unlink"):
        check(arguments(unlink) == [temporary + ".name"] and unlink.lineno > link.lineno
              and any(k.arg == "dir_fd" and ast.unparse(k.value) == directory for k in unlink.keywords)
              and any(isinstance(n, ast.Try) and any(c is unlink for _, c in direct(n.body, "unlink"))
                      and any(c.lineno < unlink.lineno and arguments(c) == arguments(initial)
                              for _, c in direct(n.body, "check_download")) for n in ast.walk(failure)),
              "recheck temporary file before failure cleanup")
    check(all(any(isinstance(s, ast.Raise) for s in h.body) for h in attempt.handlers),
          "failed transfer must propagate")
    check(any(c.lineno > link.lineno and arguments(c) == [temporary, target, stream, result(verified)]
              for c in calls(scope, "self.finish_download")), "verify published link pair")


verification(function("store.verify_download"))
publication(function("store.download"))
digest = function("source.stream_digest")
(creation, _), = direct(digest.body, "sha256")
state = result(creation)
sequence("source.stream_digest", "hashlib.sha256", digest.args.args[0].arg + ".read", state + ".update",
         state + ".hexdigest")
check(all(ast.unparse(n.value) == state + ".hexdigest()" for n in ast.walk(digest) if isinstance(n, ast.Return))
      and any(isinstance(n, ast.Return) for n in digest.body), "return SHA-256 of transferred bytes")
sequence("source.archive", "store.download", "transfer")
archive = function("source.archive")
check(any(isinstance(s, ast.With) and contains(s, "store.download(checksum)")
          and any(arguments(c)[:2] == ["url", ast.unparse(s.items[0].optional_vars.elts[1])]
                  for c in calls(s, "transfer")) for s in archive.body), "write into the checked transfer stream")
requires("store.check_download", "same_entry(expected, current)", "same_entry(current, named)")
snapshot = function("store.check_download")
check(contains(snapshot, "os.fstat(stream.fileno())") and any(
    isinstance(n, ast.If) and ast.unparse(n.test) == "stable" and any(
        all(contains(c.args[0], f"current.{field} == expected.{field}")
            for field in ("st_size", "st_mtime_ns", "st_ctime_ns"))
        for s in n.body for c in calls(s, "require")) for n in ast.walk(snapshot)), "stable descriptor snapshot")
sequence("store.check_download", "self.download_boundary", "entry_policy", "os.fstat", "checked")
sequence("store.download_boundary", "self.guard_write", "self.reject")
sequence("store.download", "self.guard_write", "self.verify_download", "self.guard_write", "os.fstat",
         "self.verify_download", "defer_download_interrupts", "self.check_download", "os.link")
sequence("store.download_stream", "os.fdopen", "os.close")
requires("store.finish_download", "same_entry(verified, current)", "current.st_nlink == 2",
         "named.st_nlink == 2", "same_entry(current, named)", "current.st_size == verified.st_size")
sequence("store.finish_download", "self.download_boundary", "os.fstat", "lookup", "os.unlink", "self.check_download")
requires("store.structure", "same_entry(pinned, named)", "same_entry(named, os.fstat(downloads_fd))")
sequence("store.prepare_cache", "self.guard_write", "cache_snapshot", "opened_directory", "self.guard_write")
for method in ("store.download", "store.locked", "planner.read_input", "host_tools.read_configuration"):
    check(contains(function(method), "os.O_NOFOLLOW") and contains(function(method), "os.O_NONBLOCK"),
          f"{method}: unsafe open flags")

# Boundaries shared by the cache, activation profiles and removal.
requires("store.check_root", "observed_entry(parent) == parent_id", "observed_entry(named) == root_id",
         "generation(root, fd) == stamp", "same_entry(named, os.fstat(fd))")
requires("store.structure", "current.st_nlink == 1",
         "same_entry(expected, current)", "same_entry(current, named)", "initial == entries")
sequence("store.locked", "self.structure", "checked", "os.open", "os.fstat", "fcntl.flock", "self.structure")
requires("store.locked", "stat.S_IMODE(expected.st_mode) == 0o600")
requires("store._read_installation", 'entry["schema"] == 2', 'identity["schema"] == 4',
         'ref(entry["build"]) == build', 'identity["prefix_root"] == str(self.root)',
         "identity_hash(identity) == build[2]", 'exports(entry["exports"]) == identity["exports"]')
sequence("store.structure", "self.check_root", "os.fstat", "checked", "same_entry")
sequence("removal.release_history", "store.guard_write", "path.rename")
requires("store.store_snapshot", "empty == (expected[2] is None)", "expected[2] == stamp")
check(any(isinstance(n, ast.If) and contains(n.test, "empty and create") and calls(n, "initialize_store")
          for n in ast.walk(function("store.store_snapshot"))), "initialize only an empty store")
sequence("store.public_paths", "store_snapshot", "public_snapshot", "store_snapshot", "check_public_generation")
requires("store.check_public_generation", "snapshot[2] == stamp")
requires("store.generation", "stream.read(64) == FORMAT", "same_entry(info, os.fstat(stream.fileno()))")
requires("store.entry_policy", "info.st_uid == UID", "not info.st_mode & 0o7022", "info.st_nlink == 1")
requires("store.guard_write", "self._held is not None", "self._held[3]")
sequence("store.guard_write", "self.structure")
init = function("store.initialize_store")
requires("store.initialize_store", "set(os.listdir(fd)) == set(created)", "same_directory(root, fd)")
sequence("store.initialize_store", "fcntl.flock", "flag", "os.mkdir", "os.open", "complete", "flag", "complete")
check(contains(init, "flag(GENERATION, FORMAT)") and any(arguments(c)[0] == "MARKER" for c in calls(init, "flag"))
      and all(contains(c, "os.O_EXCL") and contains(c, "os.O_NOFOLLOW") for c in calls(init, "os.open")),
      "exclusive ownership and generation markers")
requires("store.check_root", "lookup(root.parent) is None", "lookup(root) is None",
         'marker_stamp(marker(root, "cache", fd=fd)) == stamp')
requires("store.structure", "not self.rejected")
requires("store.locked", "same_entry(expected, info)", "info.st_nlink == 1")
check(contains(function("store.locked"), "fcntl.LOCK_EX if write else fcntl.LOCK_SH"), "store lock mode")
requires("store.activate", "self.active() == previous", "not exists(self.profiles / profile_id)")
sequence("store.activate", "self.profile_entries", "write_data", "self._read_profile", "self.active",
         "self.guard_write", "path.rename", "self.guard_write", "os.replace")
requires("store.check_target", "same_entry(directory(path), os.fstat(fd))", "lookup(destination) is None")
sequence("store.publish", "check_target", "os.fchmod", "self._read_installation", "check_target", "image.rename",
         "same_directory", "self._read_installation", "check_target", "os.fchmod", "self.record")
sequence("store.stage_removal", "os.path.samestat", "self.guard_write", "os.fchmod", "same_directory", "self.guard_write", "prefix.rename")
remove = function("removal.remove_installations")
check(any(isinstance(n, ast.With) and contains(n, "store.locked(not args.dry_run)")
          and calls(n, "execute_removal") for n in ast.walk(remove)), "require store lock for removal")
sequence("removal.confirm_removal", "confirm")
sequence("console.confirm", "terminal", "os.fstat", "os.path.samestat", "deliver", "deliver", "sys.stdin.readline")
sequence("console.deliver", "stream.write", "stream.flush")
requires("removal.execute_removal", "not (blocked or unresolved)", "dict(store.builds()) == records")
requires("removal.remove_installations", "args.dry_run", "not args.yes")
requires("removal.resolve_targets", "match not in candidates")
remove_body = function("removal.execute_removal")
write = calls(remove_body, "store.guard_write")[0]
for guard in ("dry_run", "yes"):
    check(any(isinstance(n, ast.If) and n.end_lineno < write.lineno
              and any(isinstance(x, ast.Attribute) and x.attr == guard for x in ast.walk(n.test))
              and (guard == "dry_run" or calls(n.test, "confirm_removal"))
              and any(isinstance(s, ast.Return) for s in n.body)
              for n in remove_body.body), "stop before removal or on refused confirmation")
sequence("removal.execute_removal", "retained", "runtime_closure", "store.record", "confirm_removal",
         "store.guard_write", "store.activate", "release_history", "require_empty_activation",
         "store.guard_write", "store.record", "store.stage_removal", "clear_cleanup_targets")
sequence("removal.clear_cleanup_targets", "checked", "os.path.samestat", "store.guard_write", "path.unlink", "purge")
requires("store.scratch_entry", "info.st_uid == UID", "info.st_dev == device", "os.path.samestat(info, expected)")
requires("store.scratch_contents", "names == planned.keys()")
sequence("store.scratch_contents", "scratch_entry", "opened_directory", "scratch_entry", "store.guard_write",
         "os.rmdir", "store.guard_write", "os.unlink")
sequence("store.purge", "opened_scratch", "scratch_contents", "scratch_entry", "scratch_contents",
         "scratch_entry", "os.listdir", "store.guard_write", "os.unlink", "store.guard_write", "os.rmdir")
cleanup = function("removal.cleanup_plan")
check(any(isinstance(n, ast.If) and contains(n.test, "not managed") and calls(n, "preserved.append")
          and any(isinstance(s, ast.Continue) for s in n.body) for n in ast.walk(cleanup)), "preserve unmanaged entries")

# Validate archive names and link targets before writes, then create symlinks last.
sequence("source.extract", "components", "archive_links", "archive_file.extractfile", "shutil.copyfileobj")
for method, expressions in {
    "source.extract": ('".." in name', "member.mode & 0o7000", "name in members", "path.open('xb')"),
    "source.archive_links": ("len(target) <= int(single_root)", '".." in target', "members[target].isfile()"),
    "source.engine_digests": ('("bin", "lib", "fixtures")', "info.st_nlink != 1", "os.path.samestat(info, path.lstat())"),
    "source.https": ('parts.scheme != "https"', "parts.username is not None", "port not in (443, None)", "parts.fragment"),
    "source.transfer": ("subprocess.DEVNULL", "subprocess.CalledProcessError"),
}.items():
    for operand in expressions:
        check(contains(function(method), operand), f"{method}: missing {operand}")
sequence("planner.read_input", "safe_entry", "os.open", "os.fstat", "os.path.samestat", "safe_entry")
sequence("kervlo.check_inputs", "engine_digests", "self.recipes.index.recheck")
sequence("kervlo.update_packages", "store.locked", "builder.resolve", "builder.plan_configurations",
         "builder.preflight", "builder.execute", "builder.check_inputs", "store.structure", "apply_selection")
sequence("kervlo.apply_selection", "verify_builds", "store.dependencies", "verify_external", "store.activate")
requires("planner.read_input", "os.path.samestat(opened, final)", "before.st_ctime_ns == final.st_ctime_ns")
sequence("host_tools.checked_tool_digest", "host_file", "os.open", "check_host_permissions", "stream_digest",
         "host_file", "os.fstat", "resolved.lstat")
requires("host_tools.checked_tool_digest", "key(os.fstat(fd)) == expected", "key(resolved.lstat()) == expected")
sequence("test_install.snapshot", "index.source_inputs", "engine_digests")
requires("test_install.check_loaded_engine", '"lib/kervlo.py" in loaded', "engine.get(name) == stamp")
sequence("source.curl", "https")
check(contains(function("source.curl"), '"=https"') and contains(function("source.curl"), '"--proto-redir"'),
      "HTTPS-only redirects")
sequence("store.defer_download_interrupts", "restore.callback", "signal.signal")
requires("build_profiles.vim_version_flags", "makefile.is_relative_to(paths.work)",
         "makefile.resolve(strict=True) == makefile")
sequence("kervlo.get_code", "self.get_data", "hashlib.sha256", "self.source_to_code")
build = function("kervlo.build")
sequence("kervlo.build", "inspect_build", "self.check_inputs", "self.check_development_inputs",
         "check_openssl_directory", "write_data", "check_openssl_directory", "self.store.publish")
requires("adapters.check_openssl_directory", 'openssl_directory() == host["openssldir"]')
check(contains(function("adapters.check_openssl_directory"), 'plan.host_rule == "linux-certificate-directory"'),
      "certificate selection must be profile-specific")
sequence("kervlo.preflight", "requirements", "self.check_development_inputs", "self.store.prepare_cache")
sequence("kervlo.run_stage", "self.check_inputs", "self.check_development_inputs", "before_command", "spawn")
sequence("kervlo.check_development_inputs", "check_gcc_inputs", "check_fingerprint", "verify_external")
requires("kervlo.check_development_inputs", 'item["sha256"] == host["python_embed"][key]')
gcc = function("gcc_tools.check_gcc_inputs")
check(any(isinstance(n, ast.For) and contains(n.iter, 'installation["inputs"].items()')
          and contains(n, 'development_input(item["path"], name, executable=name in FRONTENDS)')
          for n in ast.walk(gcc)), "recheck every GCC pin")
requires("gcc_tools.check_gcc_inputs", "current == item")
requires("host_tools.verify_external", 'abi == spec["abi"]')
sequence("host_tools.verify_external", "check_fingerprint", "embedding_abi")
abi = function("host_tools.embedding_abi")
check(contains(abi, 'os.path.samefile(sys.executable, spec["file"]["resolved"])') and
      contains(function("host_tools.read_configuration"), "literal_abi(data, version)")
      and contains(function("host_tools.literal_abi"), "ast.parse(data)")
      and not any(calls(node, fn) for node in (abi, function("host_tools.literal_abi"),
                   function("host_tools.live_configuration"), function("host_tools.read_configuration"))
                  for fn in ("exec", "eval", "probe")),
      "pinned Python aliases and static metadata")

sequence("source.engine_digests", "stat.S_ISLNK", "path.name.endswith", "valid_input_path", "digest")
requires("store.validate_identity", "valid_input_path(key)")
check(contains(function("source.valid_input_path"), 're.fullmatch(r"[A-Za-z0-9_+.-]+", part)') and
      contains(function("source.valid_input_path"), 'part not in (".", "..")'), "unsafe input grammar")
check(contains(build, '(("CC", "clang"), ("CXX", "clang++"))')
      and contains(build, "confined(invocation, previous)") and contains(build, "checked(target, stat.S_ISREG)")
      and contains(build, "os.access(invocation, os.X_OK)") and any(
          isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "compilers[key.lower()]"
          and ast.dump(n.value) == expression("str(invocation)") for n in ast.walk(build)),
      "stage driver invocation must survive validation")
requires("kervlo.requirements", 'plan.recipe.profile != "llvm-bootstrap" or (plan.stages == LLVM_STAGES)')
check(contains(function("adapters.commands"), '("CXX_COMPILER", "CXX")'), "missing CMake C++ binding")
requires("kervlo.run_stage", "plan.stages == LLVM_STAGES")

for operation in ("plan", "validate_stages", "create_plan", "resolve_options"):
    for call in ast.walk(function("engine." + operation)):
        if isinstance(call, ast.Call):
            check(ast.unparse(call.func).split(".")[-1] not in {
                "open", "stat", "exists", "resolve", "run", "Popen", "eval", "exec", "system",
            }, f"unexpected planning side effect in {operation}")
sequence("engine.plan", "validate_arguments", "Profile.create_plan")
sequence("adapters.commands", "validate_arguments", "resolve")
requires("engine.validate_arguments", "flag in PREFIX_OPTIONS", "ref.name == PREFIX_OPTIONS[flag]",
         "type(ref) is DependencyPrefix", 'ref.path == ""', "ref.tool is False",
         'ref.name in recipe.declaration["runtime"]', "flag not in seen")
check(contains(modules["engine"], '{"--with-libssl-prefix": "openssl", "--with-libz-prefix": "zlib"}')
      and contains(function("adapters.commands"), 'f"{v[0]}={resolve(context, v[1])}"'),
      "prefix flag bindings and argv")
requires("kervlo.python_embedding", "library is not None", "config_dir.is_absolute()",
         '(config_dir / "Makefile").is_file()', "include.is_file()", "platform_include.is_file()",
         r're.fullmatch(re.escape(abi) + r"(?:\.[0-9]+)*", soname)')
sequence("kervlo.python_embedding", "python_library", "host_file", "inspector.elf_library", "digest")
requires("host_tools.live_configuration", "stdlib in resolved.parents", "disk_abi == abi", 'f".{abi}.so" in suffixes')
requires("host_tools.read_configuration", "host_file(path) == resolved", "os.path.samestat(info, current)",
         "info.st_ctime_ns == current.st_ctime_ns")
print("N01 engine inputs, verified publication and managed store boundaries passed")
