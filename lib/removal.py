"""Plan and execute removal and cleanup under the store lock."""

import contextlib
from graphlib import CycleError, TopologicalSorter
import os
import re
import stat
import sys

from console import confirm, deliver, rows, screen, width
from store import (
    GENERATION,
    ID, MARKER, checked, directory, exists, inspect_scratch, lookup, matches, public, purge, ref, require,
    require_cleaner, writable_directory,
)


PRIVATE_NOTICE = "Unreferenced private builds can include packages you installed explicitly."


class Ambiguous(ValueError):
    def __init__(self, name, candidates, short):
        self.name = name
        self.items = [("Error", f"Ambiguous build ID for {name}")]
        for i, build in enumerate(candidates[:16]):
            self.items.append(("Match" if not i else "", f"{name}:{short[build]}  {build[1]}"))
        if len(candidates) > 16:
            self.items.append(("", f"{len(candidates) - 16} more"))
        self.items.extend([None, ("Next", "Specify a longer build ID."), ("", "kervlo list", "copy")])
        super().__init__(f"Ambiguous build ID for {name}")


def display_ids(builds):
    ordered = sorted(builds, key=lambda b: (b[0], b[2]))
    sizes = dict.fromkeys(ordered, 7)
    for left, right in zip(ordered, ordered[1:]):
        if left[0] != right[0]:
            continue
        common = len(os.path.commonprefix((left[2], right[2])))
        require(common < 64, f"Corrupt installation records for {left[0]} with duplicate full ID")
        for build in (left, right):
            sizes[build] = max(sizes[build], common + 1)
    return {build: build[2][:n] for build, n in sizes.items()}


def select_exact(builds, name, build_id):
    """Resolve once, using all validated records for this name."""
    short = display_ids(build for build in builds if build[0] == name)
    candidates = [build for build in short if build[2].startswith(build_id)]
    require(candidates, f"No installed build {name}:{build_id}")
    if len(candidates) > 1:
        raise Ambiguous(name, candidates, short)
    return candidates[0]


def exact_build(store, name, build_id):
    # Reading every record of this package keeps its integrity and ambiguity checks; other packages are not read.
    return select_exact([build for build, _ in store.builds(name)], name, build_id)


def exact(build):
    return f"{build[0]}:{build[2]}"


def presence(path):
    """True or False for an observed entry, or None when the lookup itself failed."""
    try:
        return lookup(path) is not None
    except OSError:
        return None


def retained(store):
    profiles = {path.name: store.profile(path.name) for path in sorted(store.profiles.iterdir())}
    # A previous profile can be absent after an explicit history release.
    try:
        tuple(TopologicalSorter({key: (entry["previous"],) if entry["previous"] in profiles else ()
                                 for key, (entry, _) in profiles.items()}).static_order())
    except CycleError as error:
        raise ValueError(f"cycle in retained profile history: {error.args[1]}") from error
    return profiles


@contextlib.contextmanager
def removal_scratch(store, path, outcomes=None):
    scratch = None
    try:
        with store.scratch(store.state / "staging", "stage") as scratch:
            yield scratch
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt):
        if scratch is not None:
            original, staged = presence(path), presence(scratch)
            if original is None or staged is None:
                outcome = f"unknown; inspect {path} and {scratch}"
            elif original:
                outcome = f"still in the store at {path}"
            elif staged:
                outcome = f"moved out of the store; cleanup pending at {scratch}"
            else:
                outcome = "removed from the store"
            if outcomes is not None:
                outcomes[path] = outcome
            if not original:
                print(f"{path}: {outcome}", file=sys.stderr)
        raise


@contextlib.contextmanager
def removal_step(label, path, index, total):
    try:
        yield
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt):
        with contextlib.suppress(OSError):
            print(f"{label}: {index} completed, interrupted at {path} (inspect for partial changes), "
                  f"{total - index - 1} not attempted", file=sys.stderr)
        raise


def release_history(store, active, profiles=None, *, report=False):
    if profiles is None:
        profiles = retained(store)
    inactive = [profile for profile in profiles if profile != active]
    for index, profile in enumerate(inactive):
        with removal_step("rollback history", profile, index, len(inactive)):
            store.guard_write()
            require(store.active() == active, "active profile changed while releasing rollback history")
            store.profile(profile)
            path = store.profiles / profile
            with removal_scratch(store, path) as scratch:
                store.guard_write()
                path.rename(scratch / "profile")
            if report:
                print(f"released rollback profile {profile}", flush=True)
    print(rows([("Done", f"Released {len(inactive)} inactive rollback profiles")], sys.stdout))


def cleanup_plan(store):
    store.structure()
    targets = []
    preserved = []
    scopes = [(store.state / "staging", "stage")]
    if store.cache_state is not None and store.cache_state[1] is not None:
        preserved.extend(path for path in sorted(store.cache.iterdir())
                         if path.name not in (MARKER, "downloads", "work"))
        scopes += [(store.cache / "downloads", None), (store.cache / "work", "work")]
    for parent, role in scopes:
        if not exists(parent):
            continue
        directory(parent, private=True)
        for item in sorted(parent.iterdir()):
            if role is None:
                managed = matches(ID, item.name) or re.fullmatch(r"\.part-[a-z0-9_]{8}", item.name)
            else:
                managed = re.fullmatch(rf"{role}-[a-z0-9_]{{8}}", item.name)
            if not managed:
                preserved.append(item)
                continue
            if role is None:
                info = checked(item, stat.S_ISREG, private=True)
                writable_directory(parent, info.st_dev)
            else:
                info = inspect_scratch(item, role)
            targets.append((item, role, info))
    return targets, preserved


def clear_cleanup_targets(store, targets, *, report=False):
    for index, (path, role, expected) in enumerate(targets):
        with removal_step("cleanup", path, index, len(targets)):
            writable_directory(path.parent, expected.st_dev)
            info = checked(path, stat.S_ISREG if role is None else stat.S_ISDIR, private=True)
            require(os.path.samestat(info, expected), f"cleanup target changed after planning: {path}")
            store.guard_write()
            if role is None:
                path.unlink()
            else:
                purge(store, path, role, expected)
            if report:
                print(f"cleared {path}", flush=True)


def clean(store):
    targets, preserved = cleanup_plan(store)
    for item in preserved:
        print(rows([("Warn", "Unrecognized entry preserved"), ("Path", item)], sys.stderr), file=sys.stderr)
    clear_cleanup_targets(store, targets)
    print(rows([("Done", f"Cleared {len(targets)} managed entries"), ("Keep", "Profiles and installations")], sys.stdout))


def removal_order(records):
    graph = {build: tuple(ref(item) for item in record["identity"]["runtime"])
             for build, record in records.items()}
    require(len({(build[0], build[2]) for build in graph}) == len(graph), "ambiguous installed build IDs")
    missing = [f"{' '.join(build)} requires missing {' '.join(dep)}"
               for build, deps in graph.items() for dep in deps if dep not in graph]
    require(not missing, "invalid installed runtime graph:\n  " + "\n  ".join(missing))
    try:
        return graph, tuple(reversed(tuple(TopologicalSorter(graph).static_order())))
    except CycleError as error:
        raise ValueError(f"cycle in installed runtime dependencies: {error.args[1]}") from error


def runtime_closure(roots, graph, order):
    protected = set(roots)
    for build in order:
        if build in protected:
            protected.update(graph[build])
    return protected


def removal_plan(operation, mode, targets, builds, deactivate, history, cleanup, blocked, unresolved=(), resolved=None):
    def render(stream):
        w = width(stream) or 80
        count = len(builds)
        title = "Checking removal" if blocked or unresolved else (
            f"Remove {count} installed build" + ("s" if count != 1 else ""))
        items = []
        if blocked or unresolved:
            items.append(("Error", (blocked or unresolved)[0]))
        if operation != "remove":
            items.extend([("Request", operation, "copy"), ("Scope", mode)])
        if operation == "remove" and (blocked or unresolved):
            items.extend(("Request", request, "copy") for request in targets)
        for index, build in enumerate(builds, 1):
            if index > 1:
                items.append(None)
            if operation == "remove" and resolved and not (blocked or unresolved):
                items.append(("Request", resolved[build], "copy"))
            number = f"{index}. " if count > 1 else ""
            items.extend([("Target", f"{number}{build[0]} {build[1]}"), ("", exact(build), "alone")])
        items.extend(("Blocked", problem) for problem in blocked)
        items.extend(("Unresolved", problem) for problem in unresolved)
        items.append(None)
        if operation in ("purge", "remove --all"):
            items.extend([("Switch", "Empty profile" if deactivate else "No switch"),
                          ("Release", f"{len(history)} inactive rollback profiles"),
                          ("Cache", "Clear managed downloads, work and staging" if operation == "purge" else "Keep")])
        else:
            if not blocked and not unresolved:
                items.append(("Checks", "No profile or runtime refs" if w < 43 else "No profile or runtime references"))
            items.append(("Keep", "Profile, history and cache"))
        if operation == "autoremove":
            items.append(("Warn", PRIVATE_NOTICE))
        items.extend(("Path", path) for path, _, _ in cleanup)
        if blocked or unresolved:
            items.extend([("Blocked", "No builds removed"), None, ("Next", "kervlo list", "copy")])
        return screen(title, items, stream)
    deliver(sys.stdout, render(sys.stdout))
    return render


def confirm_removal(plan):
    return confirm(plan, "Proceed with removal?")


def require_empty_activation(store, active):
    profiles = retained(store)
    require(store.active() == active and set(profiles) == ({active} if active else set())
            and (active is None or not profiles[active][1]),
            "unexpected activation or rollback history after reset")


def resolve_targets(builds, names, exact_targets, resolved=None):
    """Match explicit removal targets against trusted build references and return candidates and failures."""
    if names:
        return ({build for build in builds if build[0] in names},
                [f"no installed builds of {name}" for name in names if not any(build[0] == name for build in builds)])
    candidates, unresolved = set(), []
    for name, build_id in exact_targets:
        try:
            match = select_exact(builds, name, build_id)
            require(match not in candidates, f"Multiple requests resolve to {exact(match)}")
            candidates.add(match)
            if resolved is not None:
                resolved[match] = f"{name}:{build_id}"
        except Ambiguous as error:
            deliver(sys.stderr, screen("Resolving " + name, error.items, sys.stderr))
            unresolved.append(f"{name}:{build_id} is ambiguous")
        except ValueError as error:
            unresolved.append(str(error))
    return candidates, unresolved


def target_texts(names, exact_targets):
    return [f"{name}:{build_id}" for name, build_id in exact_targets] or list(names)


def remove_installations(store, args):
    targets = getattr(args, "targets", [])
    select_all = getattr(args, "all", False)
    names = [name for name, build_id in targets if build_id is None]
    exact_targets = [target for target in targets if target[1] is not None]
    reset = args.command == "purge" or (args.command == "remove" and select_all and not targets)
    # A single exact build keeps its prompt-free removal. Every other mode is bulk and confirms once.
    bulk = reset or args.command == "autoremove" or bool(names) or len(exact_targets) > 1
    abbreviated = any(len(value) < 64 for _, value in exact_targets)
    require(not abbreviated or args.dry_run or not args.yes, "Explicit approval required for prefixes")
    bulk = bulk or abbreviated
    if args.command == "remove":
        if reset:
            operation, mode = "remove --all", "full reset"
        elif names:
            operation, mode = f"remove {' '.join(names)} --all", "every build of the named packages"
        else:
            operation, mode = "remove", "exact builds"
    else:
        operation = args.command
        mode = "unreferenced private builds" if operation == "autoremove" else "full reset"
    if lookup(store.root) is None:
        # Only a missing entry counts as absent: Store() and lookup() raise on unsafe or unreadable paths.
        require(store.cache is None or not exists(store.cache),
                "managed cache exists without a store lock; see usage.md for cache recovery")
        if names or exact_targets:
            # Nothing is installed, so every explicit target is unresolved. Nothing is created or changed.
            _, unresolved = resolve_targets((), names, exact_targets)
            show_plan = bulk or args.dry_run
            if show_plan:
                removal_plan(operation, mode, target_texts(names, exact_targets), [], False, (), [], [], unresolved)
            raise ValueError("removal blocked; no changes made" if show_plan else "\n".join(unresolved))
        print(rows([("Unchanged", "No installation store")], sys.stdout))
        return 0

    with store.locked(not args.dry_run) as present:
        require(present, f"install store disappeared: {store.root}")
        return execute_removal(store, args, operation, mode, bulk, reset, names, exact_targets)


def execute_removal(store, args, operation, mode, bulk, reset, names, exact_targets):
    active = store.active()
    profiles = retained(store)
    records = dict(store.builds())
    display_ids(records)
    graph, order = removal_order(records)
    roots = {build for _, builds in profiles.values() for build in builds}
    blocked = []
    unresolved = []
    resolved = {}
    if reset:
        candidates = set(records)
    elif args.command == "autoremove":
        roots.update(build for build, entry in records.items() if public(entry["exports"]))
        candidates = records.keys() - runtime_closure(roots, graph, order)
    else:
        # Every explicit target must resolve. The inventory and graph above are trusted, so an unresolved target
        # blocks the plan instead of stopping before it; the resolved part is still checked and reported.
        candidates, unresolved = resolve_targets(records, names, exact_targets, resolved)
        # References are checked against the whole candidate set, so internal references allow removal.
        for build in sorted(candidates & runtime_closure(roots, graph, order)):
            blocked.append(f"{exact(build)} is protected by a retained profile; deactivate the active "
                           "package if needed and review clean --release-rollback (all inactive profiles)")
        for consumer in sorted(records.keys() - candidates):
            for build in sorted(candidates.intersection(graph[consumer])):
                blocked.append(f"{exact(build)} is required by {exact(consumer)}")

    deactivate = reset and active is not None and bool(profiles[active][1])
    history = tuple(key for key in profiles if reset and (deactivate or key != active))
    cleanup = []
    if args.command == "purge":
        cleanup, preserved = cleanup_plan(store)
        for parent, expected in ((store.root, {MARKER, GENERATION, "active", "packages", "profiles", "state"}),
                                 (store.state, {"lock", "staging"})):
            preserved.extend(path for path in sorted(parent.iterdir()) if path.name not in expected)
        blocked.extend(f"unrecognized entry will be preserved: {path}; see usage.md for recovery"
                       for path in preserved)
    builds = [build for build in order if build in candidates]
    expected_roots = {}
    needs_staging = bool(builds or history or deactivate)
    if needs_staging:
        device = writable_directory(store.state / "staging").st_dev
        require_cleaner()
        if deactivate:
            writable_directory(store.root, device)
        if deactivate or history:
            writable_directory(store.profiles, device)
        for profile in history:
            writable_directory(store.profiles / profile, device)
        for build in builds:
            try:
                prefix = store.prefix(build)
                root_info = directory(prefix)
                require(root_info.st_dev == device, f"staging move crosses filesystems: {prefix}")
                writable_directory(prefix.parent, device)
                store.record(build, verify=True)
                expected_roots[build] = root_info
            except (OSError, ValueError, RuntimeError) as error:
                blocked.append(f"{exact(build)}: {error}")

    # Plan output, confirmation and execution are separate decisions.
    show_plan = bulk or args.dry_run
    if show_plan:
        plan = removal_plan(operation, mode, target_texts(names, exact_targets), builds, deactivate,
                            history, cleanup, blocked, unresolved, resolved)
    require(not (blocked or unresolved), "removal blocked; no changes made" if show_plan
            else "\n".join(unresolved + blocked))
    if args.dry_run:
        print(rows([("Unchanged", "Preview only")], sys.stdout))
        return 0
    if not (needs_staging or cleanup):
        print(rows([("Unchanged", "Nothing to remove")], sys.stdout))
        return 0
    if bulk and not args.yes and not confirm_removal(plan):
        print("\n" + rows([("Cancelled", "No builds removed")], sys.stderr), file=sys.stderr)
        return 1

    step = "post-confirmation store check"
    removed = []
    current = None
    outcomes = {}
    try:
        store.guard_write()
        require(store.active() == active and retained(store) == profiles and dict(store.builds()) == records,
                "Removal scope changed. Review a new plan.")
        if deactivate:
            step = "profile switch"
            active = store.activate([], active)
            print(f"active profile {active} is empty", flush=True)
        if history:
            step = "rollback history release"
            release_history(store, active, history, report=True)
        if reset:
            step = "empty activation verification"
            require_empty_activation(store, active)
        for build in builds:
            current = build
            prefix = store.prefix(build)
            step = f"remove {exact(build)} at {prefix}"
            store.guard_write()
            store.record(build, verify=True)
            with removal_scratch(store, prefix, outcomes) as scratch:
                store.stage_removal(build, scratch, expected_roots[build])
            removed.append(build)
            current = None
            deliver(sys.stdout, rows([("Done", "Removed"), ("Target", exact(build), "copy")], sys.stdout) + "\n")
        if args.command == "purge":
            step = "cache and scratch cleanup"
            clear_cleanup_targets(store, cleanup, report=True)
            remaining, preserved = cleanup_plan(store)
            require(not (remaining or preserved), "cache or scratch entries remain after purge")
        if reset:
            step = "final store verification"
            require_empty_activation(store, active)
            require(not list(store.builds()), "installed builds remain after reset")
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt):
        report_removal_failure(store, step, builds, removed, current, outcomes, deactivate)
        raise
    if bulk:
        print(rows([("Done", f"Removed {len(builds)} installed build(s)")], sys.stdout))
    return 0


def report_removal_failure(store, step, builds, removed, current, outcomes, deactivate):
    """Report completed, partial and unattempted removals after an execution failure, without restoring."""
    lines = [f"removal stopped during {step}. Completed changes remain in effect."]
    if deactivate:
        with contextlib.suppress(OSError, ValueError, RuntimeError):
            store.guard_write()
            active = store.active()
            if active and not store.profile(active)[1]:
                lines.append(f"  active profile {active} is empty")
    if builds:
        lines.append(f"  removed: {len(removed)} of {len(builds)}"
                     + (f" ({', '.join(map(exact, removed[:16]))}{' and more' if len(removed) > 16 else ''})"
                        if removed else ""))
    if current is not None:
        prefix = store.prefix(current)
        state = outcomes.get(prefix)
        if state is None:
            state = f"still in the store at {prefix}" if presence(prefix) else f"unknown; inspect {prefix}"
        lines.append(f"  {exact(current)}: {state}")
    if current in builds:
        rest = builds[builds.index(current) + 1:]
    else:
        rest = [build for build in builds if build not in removed]
    if rest:
        shown = ", ".join(map(exact, rest[:16])) + (f" and {len(rest) - 16} more" if len(rest) > 16 else "")
        lines.append(f"  not attempted: {shown}")
    lines.append("  Review the error, then retry from the current store state or see usage.md for recovery of "
                 "marked staging data.")
    with contextlib.suppress(OSError):
        print(screen("Removal stopped", [("Impact", line.strip()) for line in lines[:-1]] +
                     [None, ("Next", lines[-1].strip())], sys.stderr), file=sys.stderr, end="")
