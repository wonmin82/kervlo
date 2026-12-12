"""Plan and execute removal and cleanup under the store lock."""

import contextlib
from graphlib import CycleError, TopologicalSorter
import os
import re
import stat
import sys

from store import (
    ID, MARKER, checked, directory, exists, matches, purge, ref, require, require_cleaner, scratch_directories,
    writable_directory,
)


PRIVATE_NOTICE = "Unreferenced private builds can include packages you installed explicitly."


def exact_build(store, name, build_id):
    candidates = [build for build, _ in store.builds(name) if build[2] == build_id]
    require(candidates, f"no installed build of {name} with ID {build_id}")
    require(len(candidates) == 1, f"multiple installed builds of {name} with ID {build_id}")
    return candidates[0]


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
def removal_scratch(store, path):
    scratch = None
    try:
        with store.scratch(store.state / "staging", "stage") as scratch:
            yield scratch
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt):
        if scratch is not None and not exists(path):
            if exists(scratch):
                print(f"moved {path}; cleanup pending at {scratch}", file=sys.stderr)
            else:
                print(f"removed from store: {path}", file=sys.stderr)
        raise


def release_history(store, active, profiles=None, *, report=False):
    if profiles is None:
        profiles = retained(store)
    for profile in profiles:
        if profile == active:
            continue
        require(store.active() == active, "active profile changed while releasing rollback history")
        store.profile(profile)
        path = store.profiles / profile
        with removal_scratch(store, path) as scratch:
            path.rename(scratch / "profile")
        if report:
            print(f"released rollback profile {profile}", flush=True)
    print("released inactive rollback profiles")


def cleanup_plan(store):
    targets = []
    preserved = []
    scopes = [(store.state / "staging", "stage")]
    if store.cache is not None and exists(store.cache):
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
                scratch_directories(item, role)
                info = directory(item, private=True)
                writable_directory(parent, info.st_dev)
            targets.append((item, role, info))
    return targets, preserved


def clear_cleanup_targets(targets, *, report=False):
    for path, role, expected in targets:
        writable_directory(path.parent, expected.st_dev)
        info = checked(path, stat.S_ISREG if role is None else stat.S_ISDIR, private=True)
        require(os.path.samestat(info, expected), f"cleanup target changed after planning: {path}")
        if role is None:
            path.unlink()
        else:
            purge(path, role)
        if report:
            print(f"cleared {path}", flush=True)


def clean(store):
    targets, preserved = cleanup_plan(store)
    for item in preserved:
        print(f"preserved unrecognized cleanup entry: {item}", file=sys.stderr)
    clear_cleanup_targets(targets)
    print("cleaned verified scratch data and download cache")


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


def print_plan(operation, builds, deactivate, history, cleanup, blocked):
    print(f"Removal plan: {operation}")
    print(f"  Packages: {len({build[0] for build in builds})} | Installed builds: {len(builds)}")
    print(f"  Switch to an empty active profile: {'yes' if deactivate else 'no'}")
    print(f"  Release inactive rollback profiles: {len(history)}")
    print(f"  Clear managed downloads, work and staging: {'yes' if operation == 'purge' else 'no'} "
          f"({len(cleanup)} entries)")
    print("  Preserve store and cache roots, markers, lock inode, CLI, checkout and unmanaged data")
    if operation == "autoremove":
        print(f"  {PRIVATE_NOTICE}")
    for index, build in enumerate(builds, 1):
        print(f"  {index}. {' '.join(build)}")
    for path, _, _ in cleanup:
        print(f"  cleanup {path}")
    for problem in blocked:
        print(f"  blocked: {problem}")
    sys.stdout.flush()


def confirm_removal(operation):
    require(sys.stdin.isatty(), "non-interactive removal requires --yes")
    notice = f" {PRIVATE_NOTICE}" if operation == "autoremove" else ""
    try:
        answer = input(f"Proceed with {operation}?{notice} [y/N] ")
    except EOFError:
        answer = ""
    return answer.strip().lower() in ("y", "yes")


def require_empty_activation(store, active):
    profiles = retained(store)
    require(store.active() == active and set(profiles) == ({active} if active else set())
            and (active is None or not profiles[active][1]),
            "unexpected activation or rollback history after reset")


def remove_installations(store, args):
    reset = args.command == "purge" or (args.command == "remove" and args.all and args.name is None)
    bulk = reset or args.command == "autoremove" or args.all
    operation = args.command
    if args.command == "remove" and args.all:
        operation = f"remove {args.name} --all" if args.name else "remove --all"
    if not exists(store.root):
        require(store.cache is None or not exists(store.cache),
                "managed cache exists without a store lock; see usage.md for cache recovery")
        if args.command == "remove" and args.name is not None:
            raise ValueError(f"no installed builds of {args.name}")
        print("nothing to remove; install store missing")
        return 0

    with store.locked(not args.dry_run, create=False):
        return execute_removal(store, args, operation, bulk, reset)


def execute_removal(store, args, operation, bulk, reset):
    active = store.active()
    profiles = retained(store)
    records = dict(store.builds())
    graph, order = removal_order(records)
    roots = {build for _, builds in profiles.values() for build in builds}
    blocked = []
    if reset:
        candidates = set(records)
    elif args.command == "autoremove":
        roots.update(build for build, entry in records.items() if any(entry["exports"].values()))
        candidates = records.keys() - runtime_closure(roots, graph, order)
    else:
        if args.all:
            candidates = {build for build in records if build[0] == args.name}
            require(candidates, f"no installed builds of {args.name}")
        else:
            candidates = {exact_build(store, args.name, args.build_id)}
        for build in sorted(candidates & runtime_closure(roots, graph, order)):
            blocked.append(f"{' '.join(build)} is protected by a retained profile; deactivate the active "
                           "package if needed and review clean --release-rollback (all inactive profiles)")
        for consumer in sorted(records.keys() - candidates):
            for build in sorted(candidates.intersection(graph[consumer])):
                blocked.append(f"{' '.join(build)} is required by {' '.join(consumer)}")

    deactivate = reset and active is not None and bool(profiles[active][1])
    history = tuple(key for key in profiles if reset and (deactivate or key != active))
    cleanup = []
    if args.command == "purge":
        cleanup, preserved = cleanup_plan(store)
        for parent, expected in ((store.root, {MARKER, "active", "packages", "profiles", "state"}),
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
                blocked.append(f"{' '.join(build)}: {error}")

    if bulk:
        print_plan(operation, builds, deactivate, history, cleanup, blocked)
    require(not blocked, "removal blocked; no changes made" if bulk else "\n".join(blocked))
    if args.dry_run:
        print("dry run; no changes made")
        return 0
    if not (needs_staging or cleanup):
        print("nothing to remove")
        return 0
    if bulk and not args.yes and not confirm_removal(operation):
        print("removal cancelled; no changes made", file=sys.stderr)
        return 1

    step = "profile switch"
    try:
        if deactivate:
            active = store.activate([], active)
            print(f"active profile {active} is empty", flush=True)
        if history:
            step = "rollback history release"
            release_history(store, active, history, report=True)
        if reset:
            step = "empty activation verification"
            require_empty_activation(store, active)
        for build in builds:
            prefix = store.prefix(build)
            step = f"remove {' '.join(build)} at {prefix}"
            store.record(build)
            with removal_scratch(store, prefix) as scratch:
                store.stage_removal(build, scratch, expected_roots[build])
            print(f"removed {build[0]} {build[2]}", flush=True)
        if args.command == "purge":
            step = "cache and scratch cleanup"
            clear_cleanup_targets(cleanup, report=True)
            remaining, preserved = cleanup_plan(store)
            require(not (remaining or preserved), "cache or scratch entries remain after purge")
        if reset:
            step = "final store verification"
            require_empty_activation(store, active)
            require(not list(store.builds()), "installed builds remain after reset")
    except (OSError, ValueError, RuntimeError, KeyboardInterrupt):
        if bulk:
            print(f"removal stopped during {step}. Completed changes remain in effect.", file=sys.stderr)
            if deactivate:
                with contextlib.suppress(OSError, ValueError, RuntimeError):
                    current = store.active()
                    if current and not store.profile(current)[1]:
                        print(f"active profile {current} is empty", file=sys.stderr)
            remaining = [build for build in builds if exists(store.prefix(build))]
            if remaining:
                print("builds still in the store:", file=sys.stderr)
                for build in remaining:
                    print(f"  {' '.join(build)}", file=sys.stderr)
            print("Review the error, then retry or see usage.md for recovery of marked staging data.",
                  file=sys.stderr)
        raise
    if bulk:
        print(f"completed {operation}; removed {len(builds)} installed build(s)")
    return 0
