"""Kervlo command dispatch and build planning."""

# Both the shell launcher and dev build children arrive here with -E -s -S -B.
import sys

if sys.version_info[0] != 3 or sys.version_info[:2] < (3, 11):
    sys.exit("kervlo: Python 3.11+ required. Run unset KERVLO_PYTHON if set. "
             "From the original checkout, run ./bin/kervlo setup.")

import argparse
import contextlib
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sysconfig
import tarfile
import time
from pathlib import Path

# Record the exact bytes compiled for developer runs, even with stale bytecode
# caches. Other commands keep the normal importer.
# The initial interpreter pass is only a bootstrap. Re-enter through
# get_code before any project import so the dispatcher itself is pinned.
LOADED = globals().get("LOADED", {})
if sys.argv[1:2] == ["dev"] or (sys.argv[1:2] == ["install"] and "KERVLO_DEV_SOCKET" in os.environ):
    import hashlib
    import importlib.machinery as machinery

    class EngineLoader(machinery.SourceFileLoader):
        def get_code(self, fullname):
            data = self.get_data(self.path)
            LOADED["lib/" + Path(self.path).name] = hashlib.sha256(data).hexdigest()
            return self.source_to_code(data, self.path)

    class EngineFinder:
        @staticmethod
        def find_spec(fullname, path, target=None):
            if path is None:
                spec = machinery.PathFinder.find_spec(fullname, [str(Path(__file__).parent)])
                if spec and isinstance(spec.loader, machinery.SourcelessFileLoader):
                    raise ImportError("developer module has no source")
                if spec and isinstance(spec.loader, machinery.SourceFileLoader):
                    spec.loader = EngineLoader(fullname, spec.origin)
                    return spec
            return None

    if __name__ == "__main__" and not LOADED:
        try:
            EngineLoader(__name__, __file__).exec_module(sys.modules[__name__])
        except (ImportError, OSError, SyntaxError, ValueError):
            sys.exit("kervlo: cannot load developer entry point")
        sys.exit("kervlo: developer entry point returned")
    sys.meta_path.insert(sys.meta_path.index(machinery.PathFinder), EngineFinder)

import console
import cli_help
import events
import tool_output
from dev_progress import Sink
from source import audit_checkpoint
from apple_server import select_server
from build_profiles import finish_install
from adapters import before_command, check_openssl_directory, commands, operation_path
from planner import MissingRecipe, Catalog, artifact_contract, offline, resolve
from engine import PYTHON_COMMANDS, shared_tools, reserved_commands
from engine import LLVM_STAGES, BuildContext, BuildIdentity, Paths, freeze, providers
from audit import (LLVM_TARGET_READELF, READELF_REQUIRED, Audit, VerifiedBuild, audit_policy, check_readelf, output,
                   interpreter_warnings, readelf_common, readelf_missing, readelf_tool)
from build_diagnostics import ERRORS as DIAGNOSTIC_ERRORS, UNCHANGED, FailureDiagnostics, redact
from dev_runs import history, retain_home, run_id, worker_leases
from dev_candidate import Candidate
from dev_smoke import standalone
from dev_engine import Interruption, discard_failed_output, report_warning, run_engine
from dev_records import failure_detail, safe
from test_install import child_channel, prepare
from test_runner import Policy
from test_verdicts import LOCAL_ID
from gcc_tools import check_gcc_inputs, gcc_development
from host_tools import (SYSTEM_PATH, capture_runtime, check_fingerprint, checked_tool_digest, embedding_abi, fingerprint,
                        host_directory, host_file,
                        openssl_directory, perl_version, probe, probe_stderr, python_library,
                        runtime_context, verify_external)
from llvm_profile import driver_configs, finish_stage
from removal import Ambiguous, display_ids, PRIVATE_NOTICE, clean, exact_build, release_history, remove_installations, select_exact
from resources import DEFAULT_LINK_JOBS, MAX_JOBS, detect_resources, parallelism, print_parallelism, stage_settings
from rust_tools import RUST_TOOLS, check_cargo_config, rust_toolchain
from source import archive, digest, engine_digests, extract, metadata, patch_path
from store import (
    ID, NAME, RECORD, VERSION, CommonError, Store, StoreBoundary, store_snapshot, checked, claim_exports, confined, directory, exists,
    export_destinations, external_requirements, inventory, lookup, matches,
    mode_safe_home, public, public_paths, ref, require, token, writable_directory, write_data,
)


ROOT = Path(__file__).resolve().parent.parent
EXPORT_FIELDS = ("bin", "man", "helpers", "wrappers")
# Commands that take package targets, and the commands among them that select every target with --all.
TARGET_COMMANDS = ("install", "upgrade", "activate", "deactivate", "rollback", "remove", "verify", "doctor")
NAME_COMMANDS = ("install", "upgrade", "deactivate", "rollback", "doctor")
ALL_COMMANDS = ("install", "upgrade", "deactivate", "remove", "verify")
VERIFY_ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
SHELLS = ("sh", "bash", "zsh")
# Evaluated by the caller's shell. It prepends each public path only when no component equals it exactly.
# `test` string equality and prefix/suffix removal stay case-sensitive under Bash nocasematch, unlike `case`.
# Pattern operands hold the path unquoted so the leading `*` remains a wildcard; shellenv() rejects any
# path character that is special in POSIX, Bash or Zsh patterns.
SHELLENV = """\
if [ -z "${{PATH-}}" ] || {{
    [ "$PATH" != {path} ] &&
    [ "$PATH" = "${{PATH#{path_pattern}:}}" ] &&
    [ "$PATH" = "${{PATH%:{path_pattern}}}" ] &&
    [ "$PATH" = "${{PATH#*:{path_pattern}:}}" ]
}}; then
    PATH={path}${{PATH:+":$PATH"}}
fi

if [ -z "${{MANPATH-}}" ] || {{
    [ "$MANPATH" != {manual} ] &&
    [ "$MANPATH" = "${{MANPATH#{manual_pattern}:}}" ] &&
    [ "$MANPATH" = "${{MANPATH%:{manual_pattern}}}" ] &&
    [ "$MANPATH" = "${{MANPATH#*:{manual_pattern}:}}" ]
}}; then
    MANPATH={manual_prefix}"${{MANPATH-}}"
fi

export PATH MANPATH
"""


def system_tool(name):
    path = shutil.which(name, path=SYSTEM_PATH)
    if path is None:
        raise CommonError(f"missing host tool {name}; provision it on the system PATH")
    try:
        host_file(Path(path), executable=True)
    except (OSError, ValueError) as error:
        raise CommonError(f"host tool check failed for {name} at {path}: {error}") from error
    return path


def host_platform():
    os_name = platform.system()
    arch = {"aarch64": "arm64"}.get(platform.machine(), platform.machine())
    require(os_name in ("Darwin", "Linux") and arch in ("arm64", "x86_64"),
            f"unsupported host: {os_name} {arch}")
    if os_name == "Darwin" and arch == "x86_64":
        translated = subprocess.run(["/usr/sbin/sysctl", "-in", "sysctl.proc_translated"],
                                    capture_output=True, text=True, check=False)
        require(translated.stdout.strip() != "1", "Rosetta is active; use a native ARM64 shell")
    return {"os": os_name, "arch": arch}


def toolchain(host, *, fingerprint=True, timeout=None, env=None):
    def inspect(*command):
        return subprocess.check_output(command, text=True, encoding="utf-8", errors="replace",
                                       timeout=timeout, env=env, stderr=probe_stderr()).strip()

    if host["os"] == "Darwin":
        xcrun = system_tool("xcrun")
        tools = {name: inspect(xcrun, "--sdk", "macosx", "--find", tool)
                 for name, tool in (("cc", "clang"), ("cxx", "clang++"), ("ld", "ld"),
                                    ("ar", "ar"), ("ranlib", "ranlib"), ("nm", "nm"))}
        sdk = inspect(xcrun, "--sdk", "macosx", "--show-sdk-path")
        sdk_version = inspect(xcrun, "--sdk", "macosx", "--show-sdk-version")
        require((Path(sdk) / "usr" / "include" / "stdio.h").is_file(), f"incomplete Apple SDK: {sdk}")
        abi = "Apple SDK libc++ and libSystem"
    else:
        tools = {key: system_tool(name) for key, name in
                 (("cc", "gcc"), ("cxx", "g++"), ("ld", "ld"),
                  ("ar", "ar"), ("ranlib", "ranlib"), ("nm", "nm"))}
        from audit import ELF_LOADERS

        require(Path(ELF_LOADERS[host["arch"]]).is_file(), "native glibc loader is required")
        abi = inspect(system_tool("getconf"), "GNU_LIBC_VERSION")
        require(abi.startswith("glibc "), "glibc-based Linux is required")
        sdk, sdk_version = "", ""
        require(Path("/usr/include/stdio.h").is_file(), "missing Linux libc development headers")
    for path in tools.values():
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", path), f"unsupported host tool path: {path}")
        host_file(Path(path), executable=True)
    triple = inspect(tools["cc"], "-dumpmachine")
    target = triple.split("-", 1)[0]
    require({"aarch64": "arm64"}.get(target, target) == host["arch"], f"non-native compiler: {triple}")
    cxx_triple = inspect(tools["cxx"], "-dumpmachine")
    require(cxx_triple == triple, f"C and C++ targets disagree: {tools['cc']} ({triple}), "
            f"{tools['cxx']} ({cxx_triple}). Provide a matching native compiler pair.")
    return {**host, "tools": tools, "sdk": sdk, "sdk_version": sdk_version, "abi": abi,
            "host_release": platform.release(), "compiler_target": triple,
            "compiler": [inspect(tools[key], "--version") for key in ("cc", "cxx")],
            "tool_digests": {name: digest(Path(path)) for name, path in tools.items()} if fingerprint else {},
            "python": [sys.executable, platform.python_version()]}


def developer_host(host, overrides, plan, environment, checkpoint, resources_by_name):
    details = {**host, "kernel_version": platform.release(), "python": [sys.executable, platform.python_version()],
               "os_version": None, "toolchain": None, "linker_version": None, "native_job_settings": None,
               "warnings": []}

    def observe(key, probe):
        checkpoint()
        try:
            details[key] = probe()
            if details[key] is None:
                details["warnings"].append(f"{key} unavailable")
        except DIAGNOSTIC_ERRORS as error:
            details["warnings"].append(f"{key} unavailable: {redact(str(error))[:512]}")

    def distribution():
        path = host_file(Path("/etc/os-release"))
        with path.open("rb") as stream:
            os_release = stream.read(16 * 1024).decode("utf-8", "replace")
        fields = dict(re.findall(r"^(ID|VERSION_ID|PRETTY_NAME)=(.*)$", os_release, re.M))
        require(fields, "no distribution identifiers in os-release")
        return {key: value.strip('\"\'') for key, value in fields.items()}

    def job_settings():
        resources = detect_resources(host["os"])
        settings = {}
        for name in plan:
            policy = resources_by_name[name]
            value = parallelism(resources, policy, overrides)
            settings[name] = {"jobs": value.jobs, "link_jobs": value.link_jobs, "nested_jobs": value.nested_jobs,
                              "jobs_source": value.jobs_source, "link_source": value.link_source}
        return settings

    linux = host["os"] == "Linux"
    observe("os_version", distribution if linux else lambda: platform.mac_ver()[0] or None)
    observe("native_job_settings", job_settings)
    observe("toolchain", lambda: toolchain(host, fingerprint=False, timeout=3, env=environment))
    if details["toolchain"]:
        tools = details["toolchain"]["tools"]

        def version(*command):
            return subprocess.check_output(command, stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT,
                                           timeout=3, text=True, errors="replace", env=environment).strip() or None

        observe("linker_version", lambda: version(tools["ld"], "--version" if linux else "-v"))
        if linux:
            observe("native_gcc_libgcc", lambda: version(tools["cc"], "-print-libgcc-file-name"))
    return details


class Packages(dict):
    """Keep declarations, validated plans and their pinned sources together."""

    def __init__(self, index, plans, names):
        super().__init__((name, plans[name].recipe.declaration) for name in names)
        self.index = index
        self.plans = plans


def catalog(host, roots=(), extra_target="", index=None, *, allow_empty=False):
    index = index or Catalog(ROOT)
    target = ("macos" if host["os"] == "Darwin" else "linux", host["arch"])
    if not roots:
        require((allow_empty or index.entries) and len(index.names()) == len(index.entries), "empty or malformed catalog")
    graph = resolve(index, target, roots or index.names(), validate=not roots, extra_target=extra_target)
    index.recheck()
    return Packages(index, graph.nodes, graph.primary if roots else index.names())


def dependency_order(names, lookup):
    ordered = {}
    stack = []

    def visit(name):
        require(name not in stack, f"dependency cycle: {' -> '.join([*stack, name])}")
        if name in ordered:
            return
        package = lookup(name)
        chain = f" (required by {' -> '.join(stack)})" if stack else ""
        require(package is not None, f"missing recipe: {name}{chain}")
        require("disabled" not in package, f"{name} unavailable: {package.get('disabled', '')}{chain}")
        stack.append(name)
        for dependency in package["build"] + package["runtime"]:
            visit(dependency)
        stack.pop()
        ordered[name] = package

    for name in names:
        visit(name)
    return ordered


def parse_selector(value):
    """Parse NAME or NAME:BUILD-ID from the token alone, independent of the catalog and the store."""
    if "@" in value:
        raise ValueError(f"unsupported version selector {value!r}: NAME@VERSION is reserved for future "
                         "version management")
    name, separator, build_id = value.partition(":")
    if separator:
        if not (matches(NAME, name) and re.fullmatch("[a-f0-9]{4,64}", build_id)):
            raise ValueError("Use NAME:BUILD-ID with 4-64 lowercase hexadecimal digits")
        return name, build_id
    if matches(ID, value):
        raise ValueError(f"invalid selector {value!r}: a build ID alone is not a package name; use NAME:BUILD-ID")
    if not matches(NAME, value):
        raise ValueError(f"invalid package name: {value!r}")
    return value, None


def selector_text(selector):
    return ":".join(part for part in selector if part)


def exact(build):
    """The user-facing exact selector of an installed build reference."""
    return f"{build[0]}:{build[2]}"


def bounded(items, limit=16):
    """Join up to limit items and disclose how many were left out."""
    items = list(items)
    shown = ", ".join(items[:limit]) or "none"
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def declared_exports(package):
    return {key: list(package[key]) for key in EXPORT_FIELDS}


def dependents(packages, roots, name):
    """Requested roots whose build or runtime dependency graph in packages includes name."""
    result = []
    for root in roots:
        seen, stack = set(), [root]
        while stack:
            item = stack.pop()
            if item == name:
                result.append(root)
                break
            if item not in seen:
                seen.add(item)
                stack.extend(packages[item]["build"] + packages[item]["runtime"])
    return result


def check_updates(recipes, output):
    data_rows, failed = [], []
    for name, package in recipes.items():
        try:
            data = metadata(package["upstream"], name)
            if package["upstream"].startswith(("https://api.github.com/", "https://gitlab.gnome.org/api/")):
                release = json.loads(data)
                if isinstance(release, dict):
                    require(isinstance(release.get("tag_name"), str)
                            and not release.get("prerelease") and not release.get("draft"),
                            "upstream did not return a stable release")
                    data = release["tag_name"]
                else:
                    require(isinstance(release, list) and all(isinstance(tag, dict)
                            and isinstance(tag.get("name"), str) for tag in release),
                            "invalid upstream tag list")
                    data = "\n".join(tag["name"] for tag in release)
            versions = re.findall(package["tag_pattern"], data)
            require(versions and all(matches(VERSION, version) for version in versions),
                    "no stable version in upstream metadata")

            def version_key(version):
                return tuple((0, int(part)) if part.isdecimal() else (1, part)
                             for part in re.findall(r"[0-9]+|[a-zA-Z]+", version))

            latest = max(versions, key=version_key).replace("_", ".")
            available = "update available" if version_key(latest) > version_key(package["version"]) else "current"
            data_rows.append((name, package["version"], latest, available))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            failed.append((name, error))
    if output == "table":
        console.show_table("Upstream versions", ("Package", "Pinned", "Upstream", "Status"), data_rows,
                           "All queries failed" if failed else "No packages to check", upstream=True)
    else:
        for name, pin, latest, available in data_rows:
            print(f"{name}\tpinned {pin}\tupstream {latest}\t{available}")
    for name, error in failed:
        reason = "Upstream request failed" if isinstance(error, subprocess.SubprocessError) else redact(str(error))
        report_warning(console.screen("Checking " + name, [("Error", reason),
                       ("Impact", f"{len(data_rows)} checked   {len(failed)} unavailable"),
                       None, ("Next", "kervlo check", "copy")], sys.stderr))
    return int(bool(failed))


def job_count(value):
    if not re.fullmatch(r"[0-9]{1,4}", value) or not 1 <= int(value) <= MAX_JOBS:
        raise argparse.ArgumentTypeError(f"expected an integer from 1 to {MAX_JOBS}")
    return int(value)


def job_overrides(args):
    result = []
    for option, key in (("jobs", "KERVLO_JOBS"), ("link_jobs", "KERVLO_LINK_JOBS")):
        value = getattr(args, option)
        if value is not None:
            result.append((value, "command line"))
        elif value := os.environ.get(key):
            try:
                result.append((job_count(value), "environment"))
            except argparse.ArgumentTypeError as error:
                raise ValueError(f"invalid {key}: {error}") from error
        else:
            result.append((None, "auto"))
    return result


def llvm_extra_target(host):
    target = os.environ.get("KERVLO_LLVM_EXTRA_TARGET", "")
    require(target in ("", "X86", "AArch64"), "KERVLO_LLVM_EXTRA_TARGET must be X86 or AArch64")
    native = "X86" if host["arch"] == "x86_64" else "AArch64"
    return target if target != native else ""


def python_embedding(host):
    include = Path(sysconfig.get_path("include")) / "Python.h"
    platform_include = Path(sysconfig.get_path("platinclude")) / "pyconfig.h"
    config_dir = Path(sysconfig.get_config_var("LIBPL") or "")
    prefix = Path(sys.prefix)
    library = python_library()
    require(library is not None,
            f"Vim requires a shared CPython library in LIBDIR ({sysconfig.get_config_var('LIBDIR')})"
            " or a Python framework on macOS")
    require(config_dir.is_absolute() and (config_dir / "Makefile").is_file(),
            f"Vim requires a Python configuration Makefile in LIBPL ({config_dir})")
    require(include.is_file() and platform_include.is_file() and Path(sysconfig.get_path("stdlib")).is_dir(),
            "Vim requires host Python development headers and standard library")
    for path in (include, platform_include, config_dir, prefix, library):
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(path))
                and not any(part.startswith(("work-", "stage-", "bootstrap-")) for part in path.parts),
                f"unsupported Python development path: {path}")
    host_file(config_dir / "Makefile")
    host_directory(prefix)
    headers = freeze({"header": fingerprint(include), "platform_header": fingerprint(platform_include)})
    inspector = Audit(host, prefix, prefix, [], package_root=prefix)
    if host["os"] == "Linux":
        soname = sysconfig.get_config_var("INSTSONAME") or library.name
        abi = f"libpython{sys.version_info.major}.{sys.version_info.minor}{sys.abiflags}.so"
        require(re.fullmatch(re.escape(abi) + r"(?:\.[0-9]+)*", soname),
                f"Vim requires a shared {abi} for the selected interpreter, got {soname}")
        inspector.elf_library(library, soname)
    else:
        require(host["arch"] in output("lipo", "-archs", str(library)).split(),
                f"host Python library lacks the native architecture: {library}")
    return {"library": str(library), "checksum": digest(library),
            **{key: item["sha256"] for key, item in headers.items()},
            "config": str(config_dir), "prefix": str(prefix)}, headers


def external_inputs(name, package, host):
    embed, headers = None, None
    if "python-embed" in package["external"]:
        with runtime_context("python-embed", platform.python_version()):
            embed, headers = python_embedding(host)
    return embed, capture_runtime(name, package, host, embed), headers


DARWIN_STATE = rb"[RUSITH?Z][<NXEVLs+]*"
LINUX_STATE = rb"[DISRTtXZUWIKxP][<NLsl+]*"


def process_snapshot(target=None):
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


def live_sessions():
    # Build tools may create additional process groups in the worker
    # session. Observe these without sending signals to unpinned groups.
    sessions = set()
    seen_self = False
    for pid, _, _, state in process_snapshot():
        # Halted and unknown states still count as session members.
        if state.startswith(b"Z"):
            continue
        try:
            sessions.add(os.getsid(pid))
        except ProcessLookupError:
            continue
        seen_self |= pid == os.getpid()
    require(seen_self, "incomplete worker session snapshot")
    return sessions


def check_worker_support():
    try:
        require(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL, "cannot pin worker leader")
        require(hasattr(os, "getsid") and os.getsid(0) in live_sessions(), "cannot inspect worker sessions")
        if not (hasattr(os, "waitid") and hasattr(os, "WNOWAIT")):
            require(list(process_snapshot(os.getpid())), "missing targeted process snapshot")
        require(any(pid == os.getpid() and group == os.getpgrp()
                    for pid, _, group, _ in list(process_snapshot())), "incomplete process snapshot")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise CommonError(f"worker supervision requires compatible host ps: {error}") from error


def worker_state(child, *, leader_only=False):
    """Inspect a still-pinned session without consuming its exit status."""
    require(child.returncode is None, "worker already reaped")
    leader = None
    others = False
    for pid, parent, group, state in process_snapshot(child.pid if leader_only else None):
        if pid == child.pid:
            if parent != os.getpid() or group != child.pid:
                raise ChildProcessError("worker ownership lost")
            require(not state.startswith(b"?"), "unknown worker leader state")
            leader = state.startswith(b"Z")
        elif group == child.pid and not state.startswith(b"Z"):
            others = True
    require(leader is not None, "worker leader missing from process snapshot")
    return leader, others


def drain_worker(child, drain):
    # No other waiter. Even an exited session leader reserves the group ID
    # until the final wait, including on systems without WNOWAIT.
    for action, grace in ((signal.SIGTERM, 10), (signal.SIGKILL, 2)):
        if worker_state(child) == (True, False):
            return
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, action)
        until = time.monotonic() + grace
        while time.monotonic() < until:
            if worker_state(child) == (True, False):
                return
            drain.wait(.05)
    raise RuntimeError("live worker group after escalation")


def abort_pinned_worker(child):
    # Snapshot failure cannot establish success. Keep both scratch roots,
    # but still try to stop the session before releasing its leader PID.
    if child.returncode is not None:
        return
    for action in (signal.SIGTERM, signal.SIGKILL):
        try:
            # A failed snapshot is not proof of ownership. Reconfirm child
            # status through the kernel. On fallback platforms poll once,
            # before TERM, then keep the live leader pinned through KILL.
            if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
                os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
            elif action == signal.SIGTERM and child.poll() is not None:
                return
            if os.getpgid(child.pid) != child.pid:
                return
            os.killpg(child.pid, action)
        except OSError:
            break
        if action == signal.SIGTERM:
            time.sleep(.2)
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        child.wait(timeout=2)


def confirm_group_exit(group):
    # After reaping, only probe existence. A reused ID fails closed.
    until = time.monotonic() + 2
    while True:
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return
        require(time.monotonic() < until, "worker group disappearance not confirmed")
        time.sleep(.05)


class WorkerInterrupted(KeyboardInterrupt):
    """Keep a previously observed worker failure alongside CLI exit 130."""

    def __init__(self, status):
        self.returncode = status
        super().__init__(f"interrupted after worker exit {status}")


def spawn(command, environment, work, store, progress):
    deferred = False

    def defer_interruption(_signum, _frame):
        nonlocal deferred
        deferred = True

    with contextlib.ExitStack() as handlers:
        for signum in (signal.SIGINT, signal.SIGTERM):
            handlers.callback(signal.signal, signum, signal.getsignal(signum))
            signal.signal(signum, defer_interruption)
        if deferred:
            raise KeyboardInterrupt
        require(signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL, "cannot pin worker leader")
        drain = tool_output.Drain(progress, progress.ninja)
        handlers.callback(drain.close)
        child = subprocess.Popen(command, env=environment, cwd=work, start_new_session=True,
                                 pass_fds=worker_leases(store.home), **drain.options)
        exited = False
        try:
            drain.attach(child)
            if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
                while not deferred:
                    if os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                        exited = True
                        break
                    drain.wait(.05)
            else:
                while not deferred:
                    if worker_state(child, leader_only=True)[0]:
                        exited = True
                        break
                    drain.wait(.2)
            drain_worker(child, drain)
            drain.finish()
            require(child.pid not in live_sessions(), "live worker in a separate process group")
            status = child.wait(timeout=2)
            confirm_group_exit(child.pid)
            require(child.pid not in live_sessions(), "worker session disappearance not confirmed")
        except BaseException as error:
            progress.cleanup_confirmed = False
            store.reject()
            with contextlib.suppress(OSError, ValueError):
                print(f"kervlo: worker cleanup unconfirmed, retaining scratch: {error}", file=sys.stderr)
            if not isinstance(error, ChildProcessError):
                abort_pinned_worker(child)
            if deferred and exited and child.returncode:
                raise WorkerInterrupted(child.returncode) from error
            if child.returncode and (exited or (child.returncode > 0 and not deferred)):
                raise subprocess.CalledProcessError(child.returncode, command) from error
            if deferred:
                raise KeyboardInterrupt from error
            raise
    # A signal delivered while restoring handlers must still stop the build.
    if deferred:
        if exited and status:
            raise WorkerInterrupted(status)
        raise KeyboardInterrupt
    if status:
        raise subprocess.CalledProcessError(status, command)


class Progress:
    """Operation-scoped console progress, kept apart from the FD-backed FailureDiagnostics evidence.

    It records the stage and phase, the build being checked or built (current) and the actual build of the latest
    step (build) whether or not diagnostics are enabled, and forwards each step to the evidence collector.
    """

    def __init__(self, diagnostics, mode, sink):
        self.events = events.Sender()
        self.internal = "KERVLO_DEV_SOCKET" in os.environ
        self.compact = not self.internal and mode == "compact"
        self.reminders = self.compact and console.INTERACTIVE
        self.started = time.monotonic()
        self.sink = sink
        self.ninja = self.invoking = False
        self.serial = 0
        self.diagnostics = diagnostics
        self.stage = "setup"
        self.phase = None
        self.build = None
        self.current = None
        self.roots = []
        self.needs = {}
        self.plan = {}
        self.pending = []
        # Verified reusable builds, recorded when each verification succeeds. A dict keeps the order.
        self.reused = {}
        self.completed = []
        self.new_builds = 0
        self.cleanup_confirmed = True
        self.preflight_failed = {}
        self.outcome = None
        # Requested packages whose required builds were fully resolved. Others in needs are partly analyzed.
        self.analyzed = set()

    def notice(self, label, text):
        self.output(console.rows([(label, text)], sys.stderr) + "\n")

    def output(self, text):
        if self.internal:
            console.deliver(sys.stderr, text)
        else:
            self.sink.write(text)

    def remind(self):
        self.notice(self.activity, f"{self.current[0]}   Elapsed {console.elapsed(time.monotonic() - self.started)}")

    def event(self, kind, **fields):
        self.events.send(kind, self.current[0], **fields)

    def end_invocation(self):
        if self.invoking:
            self.event("end", stage=self.stage_name, invocation=self.serial)
            self.invoking = False

    def step(self, phase, build=UNCHANGED, identity=None, env=None, *, settings=None, stage=None):
        self.phase = phase
        labels = {"reuse_verification": "Verify", "source_acquisition": "Fetch", "source_preparation": "Extract",
                  "staging_validation": "Verify", "staging_audit": "Audit", "publication": "Publish",
                  "installed_integrity": "Verify", "installed_audit": "Audit", "scratch_cleanup": "Cleanup",
                  "activation_preparation": "Prepare", "activation": "Switch"}
        if not self.internal and phase in labels:
            item = self.build if build is UNCHANGED else build
            name = item[0] if item else ""
            self.notice(labels[phase], (name + "   " + phase.replace("_", " ")).strip())
        if build is not UNCHANGED:
            self.build = build
        if self.diagnostics is not None:
            self.diagnostics.step(phase, build, identity, env, settings=settings, stage=stage)

    def common(self, phase):
        """Record a step shared by the whole request. It has no current or failing build."""
        self.current = None
        self.outcome = None
        self.step(phase, None)

    def note_audit(self, inspector, image, error):
        if self.diagnostics is not None:
            self.diagnostics.note_audit(inspector, image, error)

    def report_failure(self, error=None):
        """Describe what an install or upgrade completed before it stopped. The caller reports the error itself.

        A CommonError belongs to the whole request, so it is never counted as the failure of the build in progress.
        """
        if self.stage == "setup":
            # Request, store and upgrade validation failures precede planning and change nothing.
            return
        common = isinstance(error, CommonError)
        build, current = self.build, self.current
        lines = [f"stopped during {self.stage} ({self.phase})"]
        if build:
            lines[0] += f" {'while checking' if common else 'at'} {exact(build) if build[2] else build[0]} ({build[1]})"
        if current and current != build:
            lines.append(f"  while processing {exact(current)}")
        if self.reused:
            lines.append(f"  reused after verification: {len(self.reused)}")
        failed = set(self.preflight_failed)
        if self.preflight_failed:
            lines.append(f"  preflight failed: {bounded(map(exact, self.preflight_failed))}")
        if isinstance(error, (subprocess.CalledProcessError, WorkerInterrupted)):
            lines[0] += f" exit={error.returncode}"
        if self.stage == "execution" and current in self.pending and current not in self.completed:
            state = self.outcome or "unknown"
            lines.append(f"  new build {exact(current)}: {state}")
            # A verified build, a common failure or an interruption does not make the build itself a failed build.
            if (state in ("build failed, not published", "published, not verified")
                    and not common and not isinstance(error, KeyboardInterrupt)):
                failed.add(current)
        if self.pending:
            lines.append(f"  new builds completed: {len(self.completed)} of {len(self.pending)}"
                         + (f" ({bounded(map(exact, self.completed))})" if self.completed else ""))
            blocked = set(failed)
            for item in self.pending:
                identity = self.plan[item[0]].record()
                if any(ref(list(dependency)) in blocked for dependency in identity["build_only"] + identity["runtime"]):
                    blocked.add(item)
            rest = [item for item in self.pending if item not in self.completed and item not in failed
                    and item != current]
            if any(item in blocked for item in rest):
                lines.append(f"  blocked by a failed build: {bounded(exact(item) for item in rest if item in blocked)}")
            if any(item not in blocked for item in rest):
                lines.append(f"  not attempted: {bounded(exact(item) for item in rest if item not in blocked)}")
        # The scope follows the actual failing build when it is known, not the parent being processed.
        actual = build if build and build[2] and not common and not isinstance(error, KeyboardInterrupt) else None
        targets = failed or ({actual} if actual else {current} if current and not common else set())
        affected = [root for root in self.roots if targets & self.needs.get(root, set())]
        if affected:
            lines.append(f"  requested packages affected: {bounded(affected)}")
        if common or (not affected and build is None and current is None and self.roots):
            lines.append(f"  the failure is common to the request ({bounded(self.roots)})")
        if self.stage == "resolution":
            # Packages outside the analyzed set may need the failed build too; their scope is not known.
            partial = [root for root in self.roots if root in self.needs and root not in self.analyzed]
            unanalyzed = [root for root in self.roots if root not in self.needs]
            if partial:
                lines.append(f"  requested packages partly analyzed: {bounded(partial)}")
            if unanalyzed:
                lines.append(f"  requested packages not yet analyzed: {bounded(unanalyzed)}")
        if self.phase != "activation":
            lines.append("  no profile switch was attempted; the active profile is unchanged")
        if self.completed or self.reused:
            lines.append("  completed and verified builds remain installed; rerun the command to reuse them")
        interrupted = isinstance(error, KeyboardInterrupt)
        reason = "Build stopped" if interrupted else redact(str(error))
        if isinstance(error, subprocess.CalledProcessError):
            reason = f"Build tool exited with {error.returncode}"
        phase = (self.phase or self.stage).partition(" ")[0]
        items = [("Interrupted" if interrupted else "Error", reason), ("Phase", phase)]
        if build and build[2]:
            items.append(("", exact(build), "alone"))
        if self.stage == "preflight" and not self.new_builds:
            items.append(("Impact", "No builds started"))
        items.extend(("Impact" if not i else "", line.strip()) for i, line in enumerate(lines[1:]))
        hint = "kervlo list"
        if self.stage == "preflight" and self.roots:
            hint = "kervlo doctor " + " ".join(self.roots)
        elif isinstance(error, subprocess.CalledProcessError) and self.outcome == "build failed, not published":
            hint = f"kervlo {self.command} " + " ".join(self.roots) + " --progress=full"
        items.extend([None, ("Next", hint, "copy")])
        report_warning(console.screen("Building" if self.stage == "execution" else "Checking", items, sys.stderr))
        if error is not None:
            error.reported = True


def check_build_python():
    require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", sys.executable),
            "build Python interpreter path must use portable path characters")


class Builder:
    def __init__(self, store, host, recipes, overrides, *, diagnostics=False, failure, progress):
        check_build_python()
        self.store = store
        self.host = host
        self.native_host = None
        self.recipes = recipes
        self.overrides = overrides
        self.diagnostics = diagnostics
        self.failure = failure
        self.progress = progress
        self.engine = engine_digests(ROOT)
        self.plans = {}
        self.headers = {}
        self.plan = {}
        self.verified = set()
        self.servers = {}
        self.test_child = None

    def plan_roots(self, roots):
        """Plan exact identities for every root and dependency in one graph, dependencies first."""
        self.progress.stage = "planning"
        self.progress.common("build_planning")
        packages = dependency_order(roots, self.recipes.get)
        for name, package in packages.items():
            self.progress.step("build_planning", (name, package["version"], None))
            try:
                self.plan_build(name, package)
            except ValueError as error:
                users = dependents(packages, roots, name)
                if name in roots:
                    label = name
                elif len(users) == 1:
                    label = f"{users[0]} dependency {name}"
                else:
                    label = f"dependency {name} of {bounded(users)}"
                if isinstance(error, CommonError):
                    # A common host or interpreter failure keeps its classification and names no build.
                    self.progress.common("build_planning")
                    raise CommonError(f"{label} build planning: {error}") from error
                raise ValueError(f"{label} build planning: {error}") from error
        self.progress.plan = self.plan
        return packages

    def plan_build(self, name, package):
        plan = self.recipes.plans[name]
        self.plans[name] = plan
        dependencies = {kind: [self.plan[item].build for item in package[kind]]
                        for kind in ("build", "runtime")}
        patches = dict(package["patch_digests"])
        sources = [(package["url"], package["sha256"]), *(item.rsplit(" ", 1) for item in package["extra"])]
        build_host = {**self.host, "python": [sys.executable, platform.python_version()]}
        if needs_native(package):
            if self.native_host is None:
                self.native_host = toolchain(self.host)
            build_host = self.native_host
        if plan.host_rule == "linux-certificate-directory":
            build_host = {**build_host, "openssldir": openssl_directory()}
        if plan.host_rule == "linux-gcc":
            build_host = {**build_host, "gcc_installation": gcc_development(build_host, system_tool("readelf"))}
        embed, captured, headers = external_inputs(name, package, self.host)
        if embed:
            self.headers[name] = headers
            build_host = {**build_host, "python_embed": embed}
        external = external_requirements(captured)
        build_options = dict(plan.options)
        identity = {"schema": 4, "external": external, "optional_interpreters": dict(package["optional_interpreters"]),
                    "name": name, "version": package["version"], "source": sources,
                    "recipe": package["digest"], "patches": patches,
                    "engine": self.engine, "host": build_host, "options": build_options,
                    "runtime": dependencies["runtime"], "build_only": dependencies["build"],
                    "prefix_root": str(self.store.root), "signature": None,
                    "exports": declared_exports(package)}
        self.plan[name] = BuildIdentity.capture(identity)
        return self.plan[name].build

    def plan_configurations(self, roots):
        # Use planned identities for pending builds and locked records for
        # retained installations. These observations never enter a Build ID.
        known = {item.build: {"identity": item.record()} for item in self.plan.values()}
        configurations = {}
        for build, record in self.store.dependencies(roots, known=known).items():
            identity = record["identity"]
            spec = identity["external"].get("python-embed")
            if spec is not None:
                self.progress.step("runtime_planning", build, identity)
                abi, source = embedding_abi(spec, inspect_source=True)
                require(abi == spec["abi"] and source is not None, "unverified planned CPython configuration")
                configurations[build] = source
        return configurations

    def resolve(self, roots):
        """Return the required, reusable and pending builds and the exact builds each root needs.

        An exact reuse needs its recorded runtime closure, even if its former build tools were removed, so each
        root's needs include that closure. A build-only dependency is needed only by a pending build or a request.
        The identity plan stays separate: it can hold planned builds that no root needs.
        """
        self.progress.stage = "resolution"
        exists_now = {}
        closures = {}
        needs = self.progress.needs = {}

        def include(build, needed):
            if build in needed:
                return
            needed.add(build)
            if build not in exists_now:
                # A permission or lookup error is not absence. An existing prefix must verify, never be replaced.
                self.progress.current = build
                self.progress.step("build_resolution", build, self.plan[build[0]].record())
                exists_now[build] = lookup(self.store.prefix(build)) is not None
                self.progress.current = None
            if not exists_now[build]:
                identity = self.plan[build[0]].record()
                for dependency in identity["build_only"] + identity["runtime"]:
                    include(ref(list(dependency)), needed)
                return
            if build in closures:
                needed.update(closures[build])
                return
            self.progress.current = build
            self.progress.step("reuse_verification", build, self.plan[build[0]].record())
            # The recorded closure is needed as soon as it is read, before and whatever its verification result.
            # A failed read adds nothing, so unread dependencies are never assumed.
            records = self.store.dependencies([build])
            closures[build] = tuple(records)
            needed.update(closures[build])
            try:
                verify_builds(self.store, [build], self.host, self.verified, diagnostics=self.diagnostics,
                              failure=self.progress, records=records)
            finally:
                # Record each verified build at once, so a later failure still reports it. A record that was only
                # read, or whose check failed, never enters verified, so it is never recorded here.
                for item in records:
                    if item in self.verified:
                        self.progress.reused.setdefault(item)
            self.progress.current = None
            if not self.progress.compact:
                self.progress.notice("Reuse", f"{build[0]} {build[1]} {build[2]}")

        for root in roots:
            include(self.plan[root].build, needs.setdefault(root, set()))
            self.progress.analyzed.add(root)
        wanted = set().union(*needs.values())
        planned = [value.build for value in self.plan.values() if value.build in wanted]
        # Recorded runtime dependencies of a reused build can be exact builds outside the current plan.
        required = planned + sorted(wanted - set(planned))
        # A planned build that entered only through a reused closure exists and was verified with it.
        pending = [build for build in planned if not exists_now.get(build, True)]
        return required, [build for build in required if build not in pending], pending, needs

    def preflight(self, pending, declarations):
        """Check every pending build, its installation path and definite export conflicts before any build starts.

        Failures of one pending build are collected for all of them. A common failure stops at once. Artifact
        audits, publication and the final export checks need the built files and still run during execution.
        """
        self.progress.stage = "preflight"
        prepared = {}
        failed = self.progress.preflight_failed
        phases = {}
        device = None
        if pending:
            # A build is staged here and renamed into its package directory on the same filesystem.
            self.progress.common("worker_preflight")
            check_worker_support()
            self.progress.common("path_preflight")
            device = writable_directory(self.store.state / "staging").st_dev
            if any(lookup(self.store.prefix(build).parent) is None for build in pending):
                writable_directory(self.store.packages, device)
        for build in pending:
            identity, package = self.plan[build[0]].record(), self.plans[build[0]].recipe.declaration
            self.progress.current = build
            check = "build prerequisite"
            try:
                self.progress.step("build_prerequisite", build, identity)
                prepared[build] = requirements(build[0], package, self.host, self.plans[build[0]])
                if self.plans[build[0]].host_rule == "apple-debugserver":
                    self.servers[build] = select_server(identity["host"])
                    print(self.servers[build].report(), file=sys.stderr)
                for dependency in identity["build_only"]:
                    tool_build = ref(dependency)
                    if tool_build not in pending:
                        require(tool_build in self.verified, f"unverified managed tool: {dependency[0]}")
                        managed_tool(self.store.prefix(tool_build), dependency[0])
                check = "external runtime prerequisite"
                self.progress.step("runtime_requirements", build, identity)
                self.check_development_inputs(identity)
                check = "installation path"
                self.progress.step("path_preflight", build, identity)
                parent = self.store.prefix(build).parent
                # Check an existing package directory without creating a missing one.
                if lookup(parent) is not None:
                    writable_directory(parent, device)
            except CommonError as error:
                self.progress.common(self.progress.phase)
                earlier = "".join(f"\n  earlier preflight failure: {message}" for message in failed.values())
                raise CommonError(f"{check}: {error}{earlier}") from error
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                failed[build] = f"{build[0]} {check}: {error}"
                phases[build] = self.progress.phase
        self.progress.current = None
        if failed:
            if len(failed) == 1:
                # Keep a single failure attributed to its build and check, as the evidence of a single install expects.
                build = next(iter(failed))
                self.progress.step(phases[build], build, self.plan[build[0]].record())
            else:
                self.progress.common("preflight")
            raise ValueError("preflight failed; no new build was started:\n  " + "\n  ".join(failed.values()))
        self.progress.common("export_conflicts")
        owners = {}
        for package, declared in declarations:
            claim_exports(owners, package, export_destinations(declared))
        if pending:
            self.progress.common("cache_setup")
            system_tool("curl")
            # The cache is created only after every other check passed.
            self.store.prepare_cache()
        return prepared

    def installation_state(self, build):
        """Classify a failed new build from the store state. Lookup problems make it unknown, never hide errors."""
        prefix = self.store.prefix(build)
        if self.store.rejected:
            return f"unknown after boundary failure, possible prefix {prefix}"
        try:
            self.store.structure()
            if lookup(prefix) is None:
                return "build failed, not published"
            self.store.record(build)
        except StoreBoundary:
            raise
        except (OSError, ValueError, RuntimeError):
            return "unknown"
        return "verified, cleanup failed" if build in self.verified else "published, not verified"

    def check_development_inputs(self, identity):
        """Only a pending build needs development files, even on a host with reusable installations."""
        host = identity["host"]
        if "gcc_installation" in host:
            check_gcc_inputs(host["gcc_installation"])
        if "python_embed" in host:
            headers = self.headers[identity["name"]]
            for key, item in headers.items():
                require(item["sha256"] == host["python_embed"][key], f"incorrect Python header pin: {key}")
                check_fingerprint(item)
        verify_external(identity["external"], self.host)

    def check_inputs(self):
        tool_cache = {}
        try:
            if self.test_child:
                self.test_child.compare()
            require(self.engine == engine_digests(ROOT), "engine changed after planning")
            self.recipes.index.recheck()
            for value in self.plan.values():
                _, digest_pin, patches = self.recipes.index.load(value.build[0])
                require(digest_pin == value.recipe_digest and tuple(patches.items()) == value.patch_digests,
                        f"identity input mismatch: {value.build[0]}")
                for tool, selected, checksum in value.tool_digests:
                    require(checked_tool_digest(Path(selected), tool_cache) == checksum,
                            f"compiler tool changed after planning: {tool}")
        except (OSError, ValueError, RuntimeError):
            if self.test_child:
                self.test_child.integrity_failed = True
            raise

    def execute(self, pending, prepared):
        """Build pending installations one at a time in plan order. Each one verifies before the next starts."""
        self.progress.stage = "execution"
        for index, build in enumerate(pending, 1):
            self.progress.common("input_revalidation")
            self.check_inputs()
            self.progress.current = build
            self.progress.step("build_start", build)
            started = time.monotonic()
            self.progress.event("start", index=index)
            title = f"[{index}/{len(pending)}] {build[0]} {build[1]}"
            self.progress.notice("Build", title if self.progress.compact else title + "   " + build[2])
            try:
                self.progress.new_builds += 1
                self.install(build, *prepared[build])
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, tarfile.TarError, KeyboardInterrupt) as original:
                # The normal and evidence-collecting paths both report the observed store state and the shared
                # verification result, whatever order they verified and cleaned up in.
                try:
                    self.progress.outcome = self.installation_state(build)
                except StoreBoundary as violation:
                    with contextlib.suppress(OSError):
                        print(f"cannot inspect {self.store.prefix(build)}: {violation}", file=sys.stderr)
                    raise original from violation
                if self.progress.outcome in ("published, not verified", "verified, cleanup failed"):
                    with contextlib.suppress(OSError):
                        print(f"installation already published at {self.store.prefix(build)}", file=sys.stderr)
                raise
            self.progress.completed.append(build)
            duration = console.elapsed(time.monotonic() - started)
            if console.cells(title) + 13 <= (console.width(sys.stderr) or 80) - 15:
                title += "     " + duration
            self.progress.notice("Built", title)
        self.progress.current = None

    def check_server(self, build, host):
        if self.plans[build[0]].host_rule == "apple-debugserver":
            require(select_server(host) == self.servers.get(build),
                    "Apple developer tools or debugserver changed after preflight")

    def install(self, build, tools, rust):
        identity, package = self.plan[build[0]].record(), self.plans[build[0]].recipe.declaration
        self.progress.step("runtime_requirements", build, identity)
        self.check_server(build, identity["host"])
        verify_external(identity["external"], self.host)
        direct = [ref(list(item)) for item in identity["runtime"]]
        used = direct + [ref(list(item)) for item in identity["build_only"]]
        verify_builds(self.store, used, self.host, self.verified, diagnostics=self.diagnostics,
                      failure=self.progress)
        self.progress.step("source_acquisition", build, identity)
        runtime = [self.store.prefix(item) for item in self.store.dependencies(direct)]
        prefix = self.store.prefix(build)
        self.store.guard_write()
        directory(prefix.parent, True, private=True)
        inputs = [archive(self.store, url, sha, f"{build[0]}.source[{index}]")
                  for index, (url, sha) in enumerate(identity["source"])]

        def verify_published():
            # Staging checks cannot establish the integrity of a published build.
            verify_builds(self.store, [build], self.host, self.verified, diagnostics=self.diagnostics,
                          failure=self.progress)

        self.progress.step("scratch_setup", build, identity)
        with self.store.scratch(self.store.cache / "work", "work") as work:
            with self.failure.capture(work):
                with self.store.scratch(self.store.state / "staging", "stage") as stage:
                    self.build(build, identity, package, prefix, runtime, inputs, work, stage, tools, rust)
                    self.progress.step("scratch_cleanup")
                if self.failure.enabled:
                    # Evidence collection needs the workspace, so verification precedes its cleanup here.
                    verify_published()
            self.progress.step("scratch_cleanup")
        if not self.failure.enabled:
            verify_published()

    def build(self, build, identity, package, prefix, runtime, inputs, work, stage, tools, rust):
        self.progress.step("source_preparation", build, identity)
        for path, (_, expected) in zip(inputs, identity["source"]):
            self.store.guard_write()
            checked(path, stat.S_ISREG, private=True)
            require(digest(path) == expected, f"source changed after acquisition: {path}")
        dest = stage / "dest"
        dest.mkdir()
        image = dest / prefix.relative_to("/")
        unpack = work / "source"
        unpack.mkdir()
        plan = self.plans[build[0]]
        source = inputs[0] if plan.recipe.source_kind == "file" else extract(inputs[0], unpack)
        self.failure.search_roots = tuple(step.output for step in plan.stages)
        completed = {}
        dependencies = freeze({item[0]: self.store.prefix(item)
                               for item in identity["runtime"] + identity["build_only"]})
        for step in plan.stages:
            self.progress.step(f"{build[0]}/{plan.recipe.profile or plan.recipe.system}/{step.name}/setup {work}")
            self.check_inputs()
            location = work if step.final else work / f"worker-{step.name}"
            if not step.final:
                location.mkdir(mode=0o700)
            logical = prefix if step.final else work / step.private_prefix
            src = confined(source / step.source, source) if step.source else source
            paths = Paths(location, src, work / step.output, logical, dest if step.final else location,
                          image if step.final else logical)
            compilers = {}
            if step.toolchain:
                previous = completed[step.toolchain.stage]
                directory(previous)
                require(previous.resolve(strict=True) == previous, f"replaced stage prefix: {previous}")
                directory(previous / "bin")
                for key, binary in (("CC", "clang"), ("CXX", "clang++")):
                    invocation = previous / "bin" / binary
                    target = confined(invocation, previous)
                    require(checked(target, stat.S_ISREG).st_mode & 0o100 and os.access(invocation, os.X_OK),
                            f"invalid stage compiler: {invocation}")
                    # Clang selects the C++ driver using the invocation name.
                    compilers[key.lower()] = str(invocation)
            env = self.environment(identity, logical, runtime, location, tools, compilers, work)
            if step.toolchain:
                env["LDFLAGS"] += f" -fuse-ld={env['LD']}"
            if rust:
                env.update(CARGO_HOME=str(location / "home" / ".cargo"), CARGO_NET_OFFLINE="true",
                           RUSTC=tools["rustc"])
            env.update(KERVLO_SOURCE=str(src), KERVLO_DESTDIR=str(paths.dest),
                       KERVLO_IMAGE=str(paths.image), KERVLO_PREFIX=str(logical), KERVLO_WORK=str(location))
            if "openssldir" in identity["host"]:
                env["KERVLO_OPENSSLDIR"] = identity["host"]["openssldir"]
            if not completed:
                for index, extra in enumerate(inputs[1:]):
                    target = work / f"extra{index}"
                    target.mkdir()
                    env[f"KERVLO_EXTRA_{index}"] = str(extract(extra, target, single_root=False))
                for patch, expected in identity["patches"].items():
                    path = patch_path(ROOT, build[0], build[1], patch)
                    require(digest(path) == expected, f"patch changed during planning: {path}")
                    with path.open("rb") as stream:
                        self.progress.activity = "Patch"
                        self.progress.notice("Patch", build[0])
                        tool_output.patch([tools["patch"], "-p1", "-f"], self.progress, stdin=stream, cwd=source, env=env)
            self.progress.stage_name = step.name
            self.progress.notice("Stage", f"{build[0]}   {step.name}")
            resources = detect_resources(self.host["os"])
            settings = parallelism(resources, plan.policy, self.overrides)
            self.progress.event("stage", stage=step.name, jobs=settings.jobs, link_jobs=settings.link_jobs)
            if not self.progress.compact:
                self.progress.notice("Jobs", f"{settings.jobs} ({settings.jobs_source})   "
                                     f"Link {settings.link_jobs} ({settings.link_source})")
                if self.progress.internal and plan.recipe.profile == "llvm-bootstrap":
                    print("LLVM_STAGE " + json.dumps(stage_settings(step.name, settings), sort_keys=True),
                          file=sys.stderr, flush=True)
            for message in (*settings.warnings, *resources.diagnostics):
                self.progress.notice("Warn", message)
                self.progress.event("warning", type="resource", count=1)
            env.update(KERVLO_JOBS=str(settings.jobs), KERVLO_LINK_JOBS=str(settings.link_jobs))
            if settings.nested_jobs is not None:
                env["CMAKE_BUILD_PARALLEL_LEVEL"] = str(settings.nested_jobs)
            self.progress.step("worker_setup", build, identity, env, settings=settings, stage=step.name)
            provenance = self.provenance(identity, tools, settings, rust)
            context = BuildContext(self.plan[build[0]], plan, step, paths, dependencies, tuple(runtime),
                                   freeze(env), freeze(tools), settings)
            self.run_stage(context)
            self.progress.event("end", stage=step.name, invocation=0)
            directory(paths.image)
            completed[step.name] = paths.image
        self.progress.step("staging_validation")
        verify_external(identity["external"], self.host)
        # A DESTDIR image may only contain the path to the final prefix and its descendants.
        cursor = dest
        for component in prefix.relative_to("/").parts:
            require(sorted(path.name for path in cursor.iterdir()) == [component],
                    f"unexpected path in staged installation: {cursor}")
            cursor /= component
            directory(cursor)
        require(not exists(image / RECORD), f"upstream wrote reserved metadata: {image}")
        declared = identity["exports"]
        files = inventory(image, sealing_store=self.store)
        self.store.export_targets(image, declared, package=build[0])
        if plan.recipe.profile == "ncurses":
            metadata = [image / key for key, value in files.items() if key.endswith(".pc") and value[0] == "file"]
            require(metadata, "missing ncurses pkg-config metadata")
            for path in metadata:
                content = path.read_bytes()
                require(not any(os.fsencode(root) in content for root in forbidden_build_roots(self.store)),
                        f"temporary path in {path}")
        if plan.recipe.profile == "llvm-bootstrap":
            driver_configs(context, image, verify=True)
        self.progress.step("staging_audit")
        audit = Audit(self.host, image, prefix, runtime, package_root=self.store.packages, external=identity["external"],
                      build=build, package=build[0], version=build[1], optional=identity["optional_interpreters"], workspace=work)
        inspect_build(audit, image, self.store, declared, failure=self.progress)
        self.progress.step("publication")
        self.store.structure()
        self.check_inputs()
        self.check_development_inputs(identity)
        check_openssl_directory(plan, identity["host"])
        self.store.guard_write()
        write_data(image / RECORD, {"schema": 2, "build": build, "identity": identity,
                                    "exports": declared, "files": files, "provenance": provenance})
        self.store.guard_write()
        (image / RECORD).chmod(0o400)
        check_openssl_directory(plan, identity["host"])
        self.check_server(build, identity["host"])
        self.store.publish(image, build)

    def run_stage(self, context):
        plan = context.plan
        recipe = plan.recipe
        operations = commands(context)
        label = f"{recipe.name}/{recipe.profile or recipe.system}/{context.stage.name}"
        self.progress.step(f"{label}/prepare {context.paths.work}")
        bootstrap = recipe.profile == "llvm-bootstrap"
        if bootstrap:
            require(plan.stages == LLVM_STAGES, "unregistered LLVM bootstrap")
            context.paths.output.mkdir()
            driver_configs(context, context.paths.output)
        for command in operations:
            location = operation_path(context, command)
            self.progress.step(f"{label}/{command.operation} cwd={command.cwd} output={location}")
            self.check_inputs()
            self.check_development_inputs(context.identity.record())
            if bootstrap:
                driver_configs(context, context.paths.output, verify=True)
                if context.stage.toolchain:
                    driver_configs(context, Path(context.environment["CC"]).parent.parent, verify=True)
                self.check_server(context.identity.build, context.identity.record()["host"])
            before_command(context, command)
            environment = {**context.environment, **dict(command.environment)}
            self.failure.checkpoint(command.operation, location, environment)
            phase = {"configure": "configure", "Configure": "configure", "build": "build",
                     "install": "install"}.get(command.operation, "prepare")
            progress = self.progress
            progress.ninja = phase == "build" and recipe.generator == "ninja"
            progress.serial += 1
            progress.invoking = True
            progress.activity = phase.capitalize()
            progress.notice(progress.activity, recipe.name)
            progress.event("invocation", stage=context.stage.name, invocation=progress.serial,
                           tool="ninja" if progress.ninja else "adapter", phase=phase)
            try:
                spawn(command.argv, environment, command.cwd, self.store, progress)
            finally:
                progress.end_invocation()
        self.progress.step(f"{label}/postprocess {context.paths.image}")
        self.check_inputs()
        self.check_development_inputs(context.identity.record())
        if bootstrap:
            finish_stage(context)
        else:
            finish_install(context)

    def provenance(self, identity, paths, settings, rust):
        host = identity["host"]
        tools = {"python": {"path": sys.executable, "version": platform.python_version()}}
        if rust:
            tools.update(rust.tools)
        native_tools = dict(host.get("tools", {}))
        if "as" in paths:
            native_tools["as"] = paths["as"]
        for tool, path in native_tools.items():
            version = ""
            if tool in ("cc", "cxx"):
                version = host["compiler"][0 if tool == "cc" else 1].splitlines()[0]
            elif self.host["os"] == "Linux":
                try:
                    version = probe(path, "--version").splitlines()[0]
                except (subprocess.CalledProcessError, IndexError):
                    pass
            tools[tool] = {"path": path, "version": version}
        if "make" in paths:
            tools["make"] = {"path": paths["make"], "version": probe(paths["make"], "--version").splitlines()[0]}
        if "perl" in paths:
            runtime_perl = identity["external"].get("perl")
            require(not runtime_perl or paths["perl"] == runtime_perl["file"]["path"],
                    "Git build Perl differs from the recorded runtime Perl")
            tools["perl"] = {"path": paths["perl"],
                             "version": runtime_perl["version"] if runtime_perl else perl_version(paths["perl"])}
        if gcc := host.get("gcc_installation"):
            tools["gcc_installation"] = {
                "path": gcc["directory"],
                "version": (f"{gcc['release']} ({host['compiler_target']}). Bootstrap and installed Clang "
                            f"use --gcc-install-dir via {gcc['driver_target']}.cfg"),
            }
            for name, item in gcc["inputs"].items():
                tools[f"gcc_{name}"] = {"path": item["path"], "version": ""}
        sdk = {"path": host["sdk"], "version": host["sdk_version"]} if host.get("sdk") else None
        return {"tools": tools, "sdk": sdk, "jobs": settings.jobs, "link_jobs": settings.link_jobs}

    def environment(self, identity, prefix, runtime, work, paths, compilers, workspace):
        home, temporary, tools = (work / name for name in ("home", "tmp", "tools"))
        for path in (home, temporary, tools):
            path.mkdir()
        build_host = identity["host"]
        native_tools = {**build_host.get("tools", {}), **compilers}
        if "cxx" in native_tools:
            native_tools["c++"] = native_tools.pop("cxx")
        paths = {**paths, **native_tools}
        for tool, path in paths.items():
            (tools / tool).symlink_to(path)
        for command in PYTHON_COMMANDS:
            (tools / command).symlink_to(sys.executable)
        env = {f"KERVLO_HOST_{name.upper()}": path for name, path in paths.items()
               if name in ("awk", "make", "perl")}
        env.update({name.upper(): path for name, path in {**build_host.get("tools", {}), **compilers}.items()})
        for kind in ("build_only", "runtime"):
            for dep in identity[kind]:
                path = self.store.prefix(ref(list(dep)))
                env["KERVLO_DEP_" + dep[0].upper().replace("-", "_")] = str(path)
                if kind == "build_only":
                    tool = managed_tool(path, dep[0])
                    (tools / dep[0]).symlink_to(tool)
        # Link using only the installation itself and its declared runtime closure.
        lib_dirs = [prefix / "lib"]
        pc_dirs = []
        include = []
        for dependency in runtime:
            for subdirectory in ("lib", "lib64"):
                directory_path = dependency / subdirectory
                if directory_path.is_dir():
                    lib_dirs.append(directory_path)
                    pc_dirs.append(str(directory_path / "pkgconfig"))
            include_path = dependency / "include"
            if include_path.is_dir():
                include.append(f"-I{include_path}")
            pc_dirs.append(str(dependency / "share/pkgconfig"))
        env["KERVLO_INSTALL_RPATH"] = ";".join(map(str, lib_dirs))
        ldflags = [flag for path in lib_dirs for flag in (f"-L{path}", f"-Wl,-rpath,{path}")]
        cflags = ["-O2", f"-ffile-prefix-map={workspace}=.", *include]
        pkgconf = env.get("KERVLO_DEP_PKGCONF") if any(dep[0] == "pkgconf" for dep in identity["build_only"]) else None
        env.update(PATH=str(tools), LC_ALL="C",
                   HOME=str(home), TMPDIR=str(temporary), PYTHONNOUSERSITE="1",
                   CONFIG_SITE="/dev/null", SHELL="/bin/sh",
                   CFLAGS=" ".join(cflags), CXXFLAGS=" ".join(cflags),
                   CPPFLAGS=" ".join(include), LDFLAGS=" ".join(ldflags),
                   PKG_CONFIG=f"{pkgconf}/bin/pkgconf" if pkgconf else "/usr/bin/false",
                   PKG_CONFIG_LIBDIR=os.pathsep.join(pc_dirs) or str(work / "empty-pc"),
                   PKG_CONFIG_PATH="", KERVLO_CMAKE_PREFIXES=";".join(map(str, runtime)),
                   KERVLO_LLVM_EXTRA_TARGET=identity["options"].get("extra_target", ""),
                   KERVLO_ARCH=self.host["arch"], KERVLO_OS=self.host["os"],
                   KERVLO_PYTHON=sys.executable)
        if build_host.get("sdk"):
            env["SDKROOT"] = build_host["sdk"]
        if gcc := build_host.get("gcc_installation"):
            env.update(KERVLO_LLVM_GCC_INSTALL_DIR=gcc["directory"], KERVLO_LLVM_GCC_TARGET=gcc["driver_target"])
        if embed := build_host.get("python_embed"):
            env.update(KERVLO_PYTHON_LIBRARY=embed["library"], KERVLO_PYTHON_CONFIG=embed["config"])
        return env


def managed_tool(prefix, name):
    tool = prefix / "bin" / name
    info = checked(confined(tool, prefix), stat.S_ISREG)
    require(info.st_mode & 0o100, f"build tool is not executable: {tool}")
    return tool


def forbidden_build_roots(store):
    return [store.state / "staging", store.root.parent.parent / ".cache/kervlo/work"]


def inspect_build(audit, image, store, declared, *, diagnostics=False, failure=None):
    try:
        contract = artifact_contract(audit.package, declared, audit.os, audit.arch, audit.policy.llvm)
        audit.inspect(image, forbidden_build_roots(store), declared, contract, diagnostics=diagnostics)
    except DIAGNOSTIC_ERRORS as error:
        if failure is not None:
            failure.note_audit(audit, image, error)
        raise


def verify_builds(store, builds, host, verified=None, *, diagnostics=False, failure=None, records=None):
    """Verify builds and their exact runtime closures, adding each success to verified.

    records may supply the closure that store.dependencies() already read under the same lock. Each build's
    record and inventory are still verified again from the store. Return references for fresh audits only.
    """
    if verified is None:
        verified = set()
    dependencies = records if records is not None else \
        store.dependencies(build for build in builds if build not in verified)
    references = {}
    for build, record in dependencies.items():
        audit_checkpoint("closure")
        if build in verified:
            continue
        prefix = store.prefix(build)
        identity = record["identity"]
        if failure is not None:
            failure.step("installed_integrity", build, identity)
        require(all(identity["host"].get(key) == value for key, value in host.items()),
                f"installation platform differs from current host: {prefix}")
        if host["os"] == "Linux" and identity["host"].get("abi"):
            recorded = identity["host"]["abi"]
            require(isinstance(recorded, str), f"invalid installed glibc ABI record: {prefix}")
            pattern = r"glibc ([0-9]+)\.([0-9]+)"
            # The host query is shared by every build. Only the comparison with this record is build-specific.
            try:
                current = output(system_tool("getconf"), "GNU_LIBC_VERSION").strip()
            except subprocess.CalledProcessError as error:
                raise CommonError(f"host glibc version query failed: {error}") from error
            new = re.fullmatch(pattern, current)
            if not new:
                raise CommonError(f"unrecognized host glibc version: {current!r}")
            old = re.fullmatch(pattern, recorded)
            require(old and old[1] == new[1] and int(old[2]) <= int(new[2]),
                    f"installed build requires {recorded}, current host reports {current}: {prefix}")
        try:
            verify_external(identity["external"], host)
        except (OSError, ValueError, RuntimeError) as error:
            raise ValueError(
                f"external runtime check failed for {prefix}: {error}. "
                "If multiple active packages are affected, pass all affected active package names "
                "to one 'kervlo deactivate' command before reinstalling."
            ) from error
        require(store.record(build, verify=True) == record, f"installation changed during verification: {prefix}")
        direct = [ref(item) for item in identity["runtime"]]
        runtime = [store.prefix(item) for item in store.dependencies(direct, known=dependencies)]
        if failure is not None:
            failure.step("installed_audit")
        audit = Audit(host, prefix, prefix, runtime, package_root=store.packages, external=identity.get("external"),
                      build=build, package=build[0], version=build[1], optional=identity.get("optional_interpreters"))
        inspect_build(audit, prefix, store, record["exports"], diagnostics=diagnostics, failure=failure)
        verified.add(build)
        references[build] = VerifiedBuild(*build, prefix)
    return references


def active_builds(store, active):
    return {build[0]: build for build in store.profile(active)[1]} if active else {}


def shell_literal(value):
    return "'" + value.replace("'", "'\\''") + "'"


def write_stdout(data):
    """Write directly to the descriptor so a failed write is not retried by buffered flushing at exit."""
    require(sys.stdout is not None, "standard output is unavailable")
    fd = sys.stdout.fileno()
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        require(written > 0, "standard output accepted no data")
        view = view[written:]


def shellenv(home):
    """Return the same POSIX code for every supported shell after the read-only public path check."""
    executable, manual = (str(path) for path in public_paths(home))
    for path in (executable, manual):
        # The validated HOME characters are literal in every supported shell's patterns.
        require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", path), f"unsupported characters for shell pattern matching: {path}")
    return SHELLENV.format(path=shell_literal(executable), path_pattern=executable,
                           manual=shell_literal(manual), manual_pattern=manual,
                           manual_prefix=shell_literal(f"{manual}:"))


def needs_native(package):
    return package["config"]["build"]["system"] != "files"


def requirements(name, package, host, plan):
    require(plan.recipe.profile != "llvm-bootstrap" or (plan.stages == LLVM_STAGES),
            "LLVM requires the registered three-stage plan")
    require(plan.recipe.name == name, "mismatched prerequisite plan")
    if plan.host_rule == "linux-certificate-directory":
        openssl_directory()
    if "python_min" in package:
        minimum = tuple(map(int, package["python_min"].split(".")))
        require(sys.version_info[:2] >= minimum, f"{name} requires Python {package['python_min']}+; set KERVLO_PYTHON")
    # Every build of this kind needs the shared tools, so their failure stays common. A tool that the recipe,
    # its adapter or its patches add affects only this package.
    shared = shared_tools(needs_native(package), host["os"], bool(package["patch"]))
    reserved = reserved_commands(needs_native(package))
    if needs_native(package) and host["os"] == "Darwin":
        for tool in ("lipo", "otool"):
            system_tool(tool)
    tools = providers(plan, shared, reserved)
    if package["patch"]:
        shared.discard("patch")  # A missing patch tool affects only the declaring package.
    rust = None
    paths = {}
    for tool in sorted(tools - RUST_TOOLS):
        try:
            paths[tool] = system_tool(tool)
        except CommonError as error:
            if tool in shared:
                raise
            raise ValueError(f"{name} requires a host tool: {error}") from error
    if needs_native(package) and host["os"] == "Linux":
        # Find a missing audit capability before a long build. Each audit checks the tool again.
        check_readelf(audit_policy(name, package["version"], host).i386)
    if tools & RUST_TOOLS:
        require(RUST_TOOLS <= tools, f"{name} must declare Cargo and rustc together")
        check_cargo_config()
        inspection_tool = paths["lipo" if host["os"] == "Darwin" else "readelf"]
        rust = rust_toolchain(host, inspection_tool)
        paths.update({tool: info["path"] for tool, info in rust.tools.items()})
    if "make" in paths:
        try:
            version = output(paths["make"], "--version")
        except CommonError as error:
            # make is an adapter tool, so a make that cannot start affects only this package.
            raise ValueError(f"{name} requires GNU Make: {error}") from error
        require(version.startswith("GNU Make"), f"{name} requires GNU Make")
    if "bison" in paths:
        require(probe(paths["bison"], "--version").startswith("bison (GNU Bison)"),
                f"{name} requires GNU Bison")
    return paths, rust


def doctor(host, names, overrides, *, candidate=None, mode="full"):
    """Report prerequisites for the catalog, or for the named packages and their dependencies only.

    A root whose plan is invalid fails without blocking independent roots. A failed check marks every root
    that needs it. A failure of a common trust check stops the command.
    """
    status = 0
    passed = failed = disabled = 0
    root_graphs = {}
    failures = {name: [] for name in names}

    def fail(reason, roots):
        nonlocal status, failed
        status = 1
        failed += 1
        for root in roots:
            if reason not in failures[root]:
                failures[root].append(reason)

    def needing(item_name):
        return [root for root, graph in root_graphs.items() if item_name in graph]

    def label(item_name):
        users = needing(item_name)
        if not names or users == [item_name]:
            return item_name
        if len(users) == 1:
            return f"{users[0]} dependency {item_name}"
        return f"{item_name}, needed by {bounded(users)}"

    def detail(text, *, file=None, label="Check"):
        stream = file if file is not None else sys.stdout
        if file is not None or mode == "full" or label != "Check":
            console.deliver(stream, console.rows([("Error" if file else label, str(text).strip())], stream) + "\n")

    console.deliver(sys.stdout, console.heading("Checking prerequisites") + "\n\n")
    try:
        check_worker_support()
        passed += 1
    except CommonError as error:
        detail(f"Core worker prerequisite: {error}", file=sys.stderr)
        fail("core worker prerequisite", names)
    detail(f"{host['os']} {host['arch']}   Bash 3.2+   Python {platform.python_version()}", label="Host")
    try:
        system_tool("curl")
        passed += 1
    except ValueError as error:
        detail(f"Core download prerequisite: {error}", file=sys.stderr)
        fail("core download prerequisite", names)
    try:
        mode_safe_home()
        passed += 1
    except (OSError, ValueError, RuntimeError) as error:
        detail(f"Core storage prerequisite: {error}", file=sys.stderr)
        fail("core storage prerequisite", names)
    package_plans = {}
    if names:
        index = Catalog(ROOT)
        for root in names:
            try:
                graph = catalog(host, [root], index=index)
                root_graphs[root] = graph
                passed += 1
                package_plans.update((name, graph.plans[name]) for name in graph)
            except CommonError:
                raise
            except ValueError as error:
                detail(f"Dependency plan ({root}): {error}", file=sys.stderr)
                fail("invalid dependency plan", [root])
        selected = {}
        for graph in root_graphs.values():
            selected.update(graph)
    else:
        recipes = catalog(host, index=Catalog(ROOT, candidate=candidate))
        roots = []
        for item_name, item in recipes.items():
            if "disabled" in item:
                disabled += 1
                detail(f"{item_name}   {item['disabled']}", label="Disabled")
            else:
                roots.append(item_name)
        selected = dependency_order(roots, recipes.get)
        package_plans = {name: recipes.plans[name] for name in selected}
    native = [root for root, graph in root_graphs.items()
              if any(needs_native(item) for item in graph.values())]
    resources = detect_resources(host["os"])
    detail(f"System resources ({host['os']} {host['arch']})")
    detail(f"  Logical CPUs: {resources.logical or 'unavailable'}")
    if host["os"] == "Linux":
        detail(f"  CPU affinity: {resources.affinity or 'unavailable'}")
        quota = f"{float(resources.quota):.2f} CPUs" if resources.quota is not None else None
        for controller, label_text, value in (("cpuset", "CPU set", resources.cpuset), ("cpu", "CPU quota", quota)):
            incomplete = controller in resources.incomplete_controllers
            if value is None:
                value = "unavailable" if incomplete else "no visible limit"
            elif incomplete:
                value = f"{value} (partial)"
            detail(f"  cgroup {label_text}: {value}")
    detail(f"{resources.cpus or 'unavailable'} effective", label="CPUs")
    for message in resources.diagnostics:
        detail(message, label="Warn")
    detail("Automatic build parallelism")
    detail(f"  Build jobs: {resources.auto_jobs}")
    detail(f"  LLVM link jobs: {DEFAULT_LINK_JOBS}")
    detail("Effective build parallelism for selected recipes")
    groups = {}
    for name, plan in package_plans.items():
        groups.setdefault(plan.policy, []).append(name)
    for policy, group in groups.items():
        limits = parallelism(resources, policy, overrides)
        if mode == "full":
            print_parallelism(", ".join(group), limits, sys.stdout)
        else:
            values = f"{limits.jobs} compile"
            if policy.links:
                values += f"   {limits.link_jobs} link"
            detail(f"{bounded(group, 4)}   {values}", label="Jobs")
            for warning in limits.warnings:
                report_warning(console.rows([("Warn", warning)], sys.stderr) + "\n")
    gcc_packages = [name for name, plan in package_plans.items() if plan.host_rule == "linux-gcc"]
    if any(needs_native(item) for item in selected.values()):
        try:
            current = toolchain(host)
            passed += 1
            detail(f"{current['abi']}   {current['compiler_target']}", label="Native")
            if current["sdk"]:
                detail(f"Apple {current['sdk_version']}   {current['sdk']}", label="SDK")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            detail(f"Native adapter prerequisite: {error}", file=sys.stderr)
            fail("native adapter prerequisite", native)
        else:
            for name, plan in package_plans.items():
                if plan.host_rule == "apple-debugserver":
                    try:
                        detail(select_server(current).report())
                        passed += 1
                    except ValueError as error:
                        detail(f"{name}: {error}", file=sys.stderr)
                        fail("Apple debugserver prerequisite", needing(name))
            if gcc_packages:
                try:
                    gcc = gcc_development(current, system_tool("readelf"))
                    passed += 1
                    detail(f"LLVM native GCC {gcc['release']} | {current['compiler_target']}")
                    detail(f"  GCC: {current['tools']['cc']}")
                    detail(f"  G++: {current['tools']['cxx']}")
                    detail(f"  Installation: {gcc['directory']}")
                    detail(f"  libstdc++ development input: {gcc['inputs']['libstdc++.so']['path']}")
                    detail("  C++ headers and native startup objects: found by read-only checks")
                    detail(f"  Bootstrap and installed drivers: {gcc['driver_target']}.cfg")
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    detail(error, file=sys.stderr)
                    fail("LLVM native GCC prerequisite", needing(gcc_packages[0]))
    if host["os"] == "Linux" and any(needs_native(item) for item in selected.values()):
        target_audit = [name for name, item in selected.items() if audit_policy(name, item["version"], host).i386]
        detail("Native ELF inspection")
        try:
            path, version, supported = readelf_tool()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            detail(f"Native ELF inspection prerequisite: {error}", file=sys.stderr)
            fail("native ELF inspection prerequisite", native)
        else:
            missing = readelf_missing(supported, READELF_REQUIRED)
            target = readelf_missing(supported, LLVM_TARGET_READELF) if target_audit else []
            detail(f"  GNU readelf: {path} | {version}")
            detail(f"  Common options: {' '.join(readelf_common(supported))}")
            detail("  Separate debug-file discovery: " + ("disabled with -wN" if "-wN" in supported else
                                                         "tool default (--help does not list -wN)"))
            detail(f"  Required inspection options: {'missing ' + ', '.join(missing) if missing else 'listed'}")
            if target_audit:
                detail(f"  LLVM target-object audit options: {'missing ' + ', '.join(target) if target else 'listed'}")
            passed += int(not missing) + int(bool(target_audit) and not target)
            if missing:
                detail("Missing readelf options " + ", ".join(missing), file=sys.stderr)
                fail("native ELF inspection options", native)
            if target:
                detail("Missing LLVM inspection options " + ", ".join(target), file=sys.stderr)
                fail("LLVM ELF inspection options", needing(target_audit[0]))
            # Listed options do not establish that every artifact inspection will pass.
            detail("  Status: " + ("required options missing" if missing or target else "options available"
                                  + ("" if "-wN" in supported else " (compatibility mode)")))
    for item_name, item in selected.items():
        try:
            plan = package_plans[item_name]
            _, rust = requirements(item_name, item, host, plan=plan)
            passed += 1
            adapter = plan.recipe.profile or plan.recipe.system
            if mode == "full":
                detail(f"Build prerequisites ({item_name}, {adapter}): available")
            if rust:
                detail(f"  Rust toolchain ({rust.origin}) | {rust.target}")
                for info in rust.tools.values():
                    detail(f"    {info['version']} at {info['path']}")
                detail(f"    Sysroot {rust.sysroot}")
                detail("    Cargo uses a fresh private home and offline mode")
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            detail(f"Build prerequisite ({label(item_name)}): {error}", file=sys.stderr)
            fail(f"build prerequisite of {item_name}", needing(item_name))
        if item["external"]:
            try:
                _, external, _ = external_inputs(item_name, item, host)
                verify_external(external, host)
                passed += 1
                detail(f"External runtime prerequisites ({item_name}): " +
                      ", ".join(f"{kind} {spec['version']} at {spec['file']['path']}"
                                for kind, spec in external.items()))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                detail(f"External runtime prerequisite ({label(item_name)}): {error}", file=sys.stderr)
                fail(f"external runtime of {item_name}", needing(item_name))
    if names:
        for root in names:
            reasons = failures[root]
            if reasons:
                report_warning(console.rows([("Failed", f"{root}   {bounded(reasons, 8)}")], sys.stderr) + "\n")
            else:
                detail(f"{root}   No failed prerequisite check")
    print(console.rows([("Failed" if status else "Pass",
                         f"{passed} passed   {failed} failed   {disabled} disabled")], sys.stdout))
    return status


def validate_targets(parser, args):
    """Apply the command's selector, --all and duplicate rules before any catalog or store access."""
    command = args.command
    targets = []
    for index, value in enumerate(args.targets, 1):
        try:
            targets.append(parse_selector(value))
        except ValueError:
            parser.error(f"Invalid selector at argument {index}")
    every = getattr(args, "all", False)
    names = [selector_text(target) for target in targets if target[1] is None]
    exact_targets = [selector_text(target) for target in targets if target[1] is not None]
    if command in NAME_COMMANDS and exact_targets:
        parser.error(f"{command} accepts package names, not exact build selectors: {bounded(exact_targets, 4)}")
    if command == "activate" and names:
        position = next(i for i, (_, value) in enumerate(targets, 1) if value is None)
        parser.error(f"Expected NAME:BUILD-ID at argument {position}")
    if command == "remove":
        if args.yes and not args.dry_run and any(value and len(value) < 64 for _, value in targets):
            parser.error("Use full build IDs with --yes")
        if names and exact_targets:
            parser.error("remove accepts exact build selectors or package names with --all, not both")
        if exact_targets and every:
            parser.error("remove --all does not accept exact build selectors")
        if names and not every:
            parser.error("removing every build of a package requires --all: remove NAME [NAME ...] --all")
        if not targets and not every:
            parser.error("use remove NAME:BUILD-ID [NAME:BUILD-ID ...], remove NAME [NAME ...] --all or remove --all")
    elif every and targets:
        parser.error(f"{command} --all does not accept package targets")
    elif not targets and not every and command != "doctor":
        parser.error(f"{command} requires at least one target" + (" or --all" if command in ALL_COMMANDS else ""))
    seen = set()
    for target in targets:
        # Activation selects one build per package. Other commands reject only a repeated identical selector.
        key = target[0] if command == "activate" else target
        if key in seen:
            kind = "package name" if command == "activate" or target[1] is None else "build selector"
            parser.error(f"duplicate {kind}: {target[0] if command == 'activate' else selector_text(target)!r}")
        seen.add(key)
    args.targets = targets


def count_diagnostic(parser, message):
    """Reconstruct only a registered limit error, never a piece of argv."""
    detail = f"expected an integer from 1 to {MAX_JOBS}"
    for action in parser._actions:
        if action.type is job_count and message == str(argparse.ArgumentError(action, detail)):
            return f"argument --{action.dest.replace('_', '-')}: {detail}"
    return None


class CommandParser(argparse.ArgumentParser):
    def _get_option_tuples(self, option_string):
        # argparse consults this hook for abbreviations, after exact and equals matches.
        return [entry for entry in super()._get_option_tuples(option_string)
                if entry[1] not in ("--progress", "--format")]

    def print_help(self, file=None):
        stream = sys.stdout if file is None else file
        console.deliver(stream, cli_help.render_help(self, stream))

    def error(self, message):
        fixed = count_diagnostic(self, message)
        report_warning(cli_help.command_error(fixed or redact(message[:1024])))
        self.exit(2)


class DisplayOption(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) not in (None, values):
            parser.error(f"conflicting {option_string} values")
        setattr(namespace, self.dest, values)


def arguments():
    parser = CommandParser(prog="kervlo")
    commands = parser.add_subparsers(dest="command", required=True)
    recipe_parser = commands.add_parser("recipe", help="validate TOML recipes offline", allow_abbrev=False)
    validate = recipe_parser.add_subparsers(required=True).add_parser("validate", allow_abbrev=False)
    validate.add_argument("--all", action="store_true")
    validate.add_argument("names", metavar="NAME", nargs="*")
    static = commands.add_parser("plan", help="show the static installation plan", allow_abbrev=False)
    static.add_argument("--json", action="store_true")
    static.add_argument("names", metavar="NAME", nargs="+")
    children = {"recipe": validate, "plan": static}
    metavars = {"activate": "NAME:BUILD-ID", "remove": "TARGET", "verify": "SELECTOR"}
    for command, help_text in {
        "list": "list recipe, installed and active versions",
        "doctor": "inspect build and runtime prerequisites for the catalog or the named packages",
        "check": "read upstream release metadata without changing Kervlo state",
        "install": "build or reuse reviewed pins in one plan, then activate the requested public packages once",
        "upgrade": "build reviewed pins for active public packages and switch their exports once",
        "activate": "activate exact installed builds in one profile switch",
        "deactivate": "remove packages' exports, or every export with --all, in one profile switch",
        "rollback": "activate each package's previous retained build in one profile switch",
        "remove": "remove exact builds, every build of the named packages, or every installation",
        "autoremove": "remove unreferenced private builds",
        "purge": "reset profiles, installations and managed caches",
        "verify": "check selected installed builds, or every build, with their runtime dependencies",
        "clean": "clear managed cache and interrupted scratch data",
        "setup": "configure Python and link this checkout at ~/.local/bin/kervlo",
        "shellenv": "print shell code that adds the active public paths to PATH and MANPATH",
    }.items():
        child = commands.add_parser(command, help=help_text, description=help_text)
        children[command] = child
        if command == "setup":
            child.allow_abbrev = False
            child.add_argument("--python", metavar="PATH", help="register a stable absolute Python path")
        if command == "shellenv":
            child.add_argument("shell", metavar="SHELL", nargs="?", default="sh", choices=SHELLS,
                               help="target shell: sh (default), bash or zsh; each receives the same POSIX code")
        if command in ("list", "check"):
            child.add_argument("--format", choices=("auto", "tsv", "table"), metavar="FORMAT", action=DisplayOption)
        if command in ("install", "upgrade", "doctor", "verify"):
            child.add_argument("--progress", choices=("auto", "compact", "full"), metavar="MODE", action=DisplayOption)
        if command in TARGET_COMMANDS:
            child.add_argument("targets", metavar=metavars.get(command, "NAME"), nargs="*")
        if command in ALL_COMMANDS:
            child.add_argument("--all", action="store_true", help={
                "install": "select every enabled recipe with public exports and the dependencies it requires",
                "upgrade": "select every active package",
                "deactivate": "deactivate every active package",
                "remove": "with NAME, remove every build of each package; alone, reset all installations",
                "verify": "verify every installed build",
            }[command])
        if command in ("install", "upgrade", "verify", "activate", "rollback", "deactivate"):
            child.add_argument("--diagnostics", action="store_true",
                               help="scan native binaries for advisory path references")
        if command in ("install", "upgrade", "doctor"):
            child.add_argument("-j", "--jobs", metavar="N", type=job_count,
                               help="override general compile jobs or LLVM's total stage job limit")
            child.add_argument("--link-jobs", metavar="N", type=job_count,
                               help="override the LLVM stage link pool limit")
        if command == "clean":
            child.add_argument("--release-rollback", action="store_true", help="release inactive rollback history instead of cleaning caches")
        if command == "autoremove":
            child.epilog = PRIVATE_NOTICE
        if command in ("remove", "autoremove", "purge"):
            child.add_argument("--dry-run", action="store_true", help="print the read-only removal plan and stop")
            child.add_argument("-y", "--yes", action="store_true",
                               help="skip the confirmation of a removal of several builds or a reset")
    dev = commands.add_parser("dev", allow_abbrev=False, description="Developer tools")
    actions = dev.add_subparsers(dest="action")
    build = actions.add_parser("build", allow_abbrev=False)
    build.add_argument("names", metavar="NAME", nargs="*")
    build.add_argument("--all", action="store_true")
    levels = build.add_mutually_exclusive_group()
    for level in ("functional", "acceptance"):
        levels.add_argument("--" + level, dest="level", action="store_const", const=level)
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
    # Only the inherited resource and diagnostic flags accepted unique prefixes.
    for execution in (build, verify):
        for option in ("--jobs", "--link-jobs", "--diagnostics"):
            prefixes = [option[:end] for end in range(3, len(option))]
            options = {"nargs": 0} if option == "--diagnostics" else {"type": job_count}
            execution.add_argument(*prefixes, dest=option[2:].replace("-", "_"), default=argparse.SUPPRESS,
                                   help=argparse.SUPPRESS, action=ExecutionOption, **options)
        execution.add_argument("-j", "--jobs", metavar="N", type=job_count, action=ExecutionOption)
        execution.add_argument("--link-jobs", metavar="N", type=job_count, action=ExecutionOption)
        execution.add_argument("--diagnostics", action=ExecutionOption, nargs=0, default=False,
                               help="add advisory binary path scans")
        execution.add_argument("--progress", metavar="MODE", choices=("auto", "compact", "full", "raw"),
                               action=ExecutionOption)
    runs = actions.add_parser("runs", allow_abbrev=False, help="inspect or remove a retained run")
    operations = runs.add_subparsers(dest="operation")
    for operation in ("list", "show", "logs", "clean", "purge"):
        sub = operations.add_parser(operation, allow_abbrev=False)
        if operation != "list":
            sub.add_argument("id", type=run_id)
        if operation in ("clean", "purge"):
            sub.add_argument("--dry-run", action="store_true")
            sub.add_argument("-y", "--yes", action="store_true")
    # Help exits during parsing, even if other, unsupported arguments are present.
    if sys.argv[1:3] == ["dev", "smoke"] and sys.argv[3:] not in ([], ["-h"], ["--help"]):
        smoke.error("dev smoke accepts only -h or --help")
    args = parser.parse_args()
    if args.command == "dev":
        if not args.action or (args.action == "runs" and not args.operation):
            (runs if args.action else dev).print_help()
            parser.exit()
        if args.action == "runs":
            if any(re.fullmatch("-y{2,}", value) for value in sys.argv[3:]):
                runs.error("use exactly -y or --yes")
            return args
        if args.action == "verify" and args.with_smoke > 1:
            verify.error("specify --with-smoke only once")
        if args.action == "verify" and args.with_smoke and len(supplied) != len(set(supplied)):
            verify.error("specify each execution option only once")
        children["dev"] = build
        if args.action == "build" and args.all and args.names:
            build.error("--all cannot be combined with names")
    if args.command in TARGET_COMMANDS:
        validate_targets(children[args.command], args)
    if args.command == "recipe" and bool(args.names) == args.all:
        validate.error("specify names or --all")
    if args.command in ("recipe", "plan", "dev"):
        seen = set()
        for name in args.names:
            if not matches(NAME, name):
                children[args.command].error(f"invalid name: {name!r}")
            if name in seen:
                children[args.command].error(f"duplicate package name: {name!r}")
            seen.add(name)
    return args


def main(stop):
    args = arguments()
    require(os.geteuid() != 0 and os.geteuid() == os.getuid(), "run as an ordinary user")
    command = args.command
    if command == "dev" and args.action == "runs":
        return history(mode_safe_home(), args)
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
    if command in ("recipe", "plan"):
        write_stdout(offline(ROOT, args).encode("utf-8"))
        return 0
    if command == "shellenv":
        # Validate and build the complete code before writing it, without host, Store or toolchain probes.
        write_stdout(shellenv(mode_safe_home()).encode("ascii"))
        return 0
    host = host_platform()
    overrides = job_overrides(args) if command in ("install", "upgrade", "doctor", "dev") else None
    if command == "doctor":
        return doctor(host, [name for name, _ in args.targets], overrides, mode=console.progress_mode(args.progress))
    if command == "check":
        return check_updates(catalog(host, allow_empty=True), console.query_format(args.format))
    home = mode_safe_home()
    if command == "setup":
        from cli_setup import setup

        setup(ROOT, home, host, args.python, shellenv)
        return 0
    if command != "dev":
        retain_home(home)
        args.store_snapshot = store_snapshot(home / ".local", allow_empty=command == "install")
    if command == "dev":
        if args.action == "verify":
            require(host["os"] == "Linux" and host["arch"] in ("arm64", "x86_64"),
                    "verify requires Linux and the standard local policy")
            with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                require(doctor(host, [], overrides, candidate=getattr(args, "candidate", None)) == 0,
                        "host preflight failed, inspect kervlo doctor")

        stop.check()
        policy = Policy.load() if args.level else None
        if policy is not None:
            require(args.action != "verify" or policy.identifier == LOCAL_ID, "standard local policy required")
            plan, excluded, request = prepare(ROOT, host, args, policy, llvm_extra_target(host), verify_builds)
            stop.check()
            return run_engine(ROOT, home, host, args, overrides, None, plan, excluded,
                                  lambda env, checkpoint: developer_host(host, overrides, plan, env, checkpoint,
                                                                          request.resources), stop=stop, request=request)
        recipes = catalog(host, args.names, llvm_extra_target(host))
        excluded = {name: item for name, item in recipes.items() if "disabled" in item} if not args.names else {}
        targets = args.names or [name for name in recipes if name not in excluded]
        plan = dependency_order(targets, recipes.get)
        require(plan, "dev build has no executable targets")
        return run_engine(ROOT, home, host, args, overrides, recipes, plan, excluded,
                              lambda env, checkpoint: developer_host(host, overrides, plan, env, checkpoint,
                                  {name: recipes.plans[name].policy for name in plan}), stop=stop)
    if command in ("remove", "autoremove", "purge"):
        return remove_installations(Store(home, cache=command == "purge", expected=args.store_snapshot), args)
    if command in ("install", "upgrade"):
        return install_packages(args, home, host, overrides)
    return operate(args, home, host)


def public_roots(recipes):
    """Select enabled recipes with public exports for install --all and report every disabled recipe.

    Only disabled recipes are excluded. A disabled private recipe was never a root; a required one still fails the
    dependency plan. Other prerequisite failures are errors, not exclusions.
    """
    roots = []
    for name, package in recipes.items():
        exported = public(declared_exports(package))
        if "disabled" in package:
            kind = "public recipe, excluded from the roots" if exported else \
                "private recipe, never a root; the request fails if a root requires it"
            print(f"Disabled {kind}: {name}: {package['disabled']}", file=sys.stderr)
        elif exported:
            roots.append(name)
    require(roots, "install --all found no enabled recipe with public exports")
    return roots


def available(recipes, names, label="no trusted recipe for"):
    problems = [f"{label} {name}" if name not in recipes else f"{name} unavailable: {recipes[name]['disabled']}"
                for name in names if name not in recipes or "disabled" in recipes[name]]
    require(not problems, "; ".join(problems))


def install_packages(args, home, host, overrides):
    command = args.command
    roots = [name for name, _ in args.targets]
    recipes = {}
    if command == "install" or not args.all:
        # Resolve and reject unavailable requests before creating any managed directories.
        recipes = catalog(host, roots, llvm_extra_target(host))
        if args.all:
            roots = public_roots(recipes)
        else:
            available(recipes, roots)
    # Developer build evidence belongs to one explicitly named install. Other requests keep console reports only.
    single = not args.all and len(roots) == 1
    failure = FailureDiagnostics(home, roots[0] if single else None, recipes[roots[0]]["version"] if single else None,
                                 install=command == "install" and single)
    with contextlib.ExitStack() as stack:
        sink = contextlib.nullcontext() if "KERVLO_DEV_SOCKET" in os.environ else contextlib.closing(Sink())
        progress = Progress(failure, console.progress_mode(args.progress), stack.enter_context(sink))
        stack.callback(progress.events.close)
        progress.command = command
        progress.step("store_setup")
        stack.enter_context(failure.capture())
        if command == "install":
            # Reject an invalid dependency graph or build setting before a new store can be created.
            dependency_order(roots, recipes.get)
            check_build_python()
        try:
            child_target = roots[0] if command == "install" and single else None
            with child_channel(ROOT, child_target, progress, LOADED) as child:
                return update_packages(args, home, host, recipes, roots, overrides, failure, progress, child)
        except (KeyboardInterrupt, *DIAGNOSTIC_ERRORS) as error:
            progress.report_failure(error)
            raise


def update_packages(args, home, host, recipes, roots, overrides, failure, progress, child=None):
    command = args.command
    store = Store(home, create=command == "install", expected=args.store_snapshot)
    with store.locked(True) as present:
        if not present:
            require(command == "upgrade" and args.all, "install store missing")
            print(console.rows([("Unchanged", "No active packages to upgrade")], sys.stdout))
            return 0
        active = store.active()
        selected = active_builds(store, active)
        if command == "upgrade":
            if args.all:
                roots = sorted(selected)
                if not roots:
                    # An empty selection needs no catalog, cache, download tool or build tool.
                    print(console.rows([("Unchanged", "No active packages to upgrade")], sys.stdout))
                    return 0
                recipes = catalog(host, roots, llvm_extra_target(host))
                available(recipes, roots, "no current recipe for active package")
            inactive = [name for name in roots if name not in selected]
            require(not inactive, f"{bounded(inactive)} {'is' if len(inactive) == 1 else 'are'} not active; "
                                  "use install first")
            private = [name for name in roots if not public(declared_exports(recipes[name]))]
            require(not private, (
                f"upgrade rejected before any build: the current recipe for {bounded(private)} declares no public "
                "exports, so the upgrade would replace an active public build with a private one. Nothing was "
                f"built or switched. Run 'kervlo install {' '.join(private)}' to install the private build while "
                "the current build stays active, and deactivate separately if intended."))
        progress.roots = roots
        title = (roots[0] + " " + recipes[roots[0]]["version"]) if len(roots) == 1 else bounded(roots, 64)
        if console.cells(title) + 16 >= (console.width(sys.stderr) or 80):
            title = f"{len(roots)} requested package" + ("s" if len(roots) != 1 else "")
        progress.output(console.heading(("Installing " if command == "install" else "Upgrading ") + title) + "\n")
        recipes.index.recheck()
        builder = Builder(store, host, recipes, overrides, diagnostics=args.diagnostics, failure=failure,
                          progress=progress)
        builder.test_child = child
        builder.plan_roots(roots)
        required, reusable, pending, _ = builder.resolve(roots)
        progress.pending = pending
        # The required dependencies exclude identity-plan nodes that no root needs, such as former build tools.
        root_builds = {builder.plan[name].build for name in roots}
        dependencies = [exact(build) for build in required if build not in root_builds]
        progress.events.begin(roots[0], recipes, graph=len(builder.plan), required=len(required),
                              reused=len(reusable), new=len(pending))
        for item in reusable:
            if item[0] in builder.plan and builder.plan[item[0]].build == item:
                progress.events.send("reuse", item[0])
        w = console.width(sys.stderr) or 80
        totals = f"{len(pending)} new   {len(reusable)} reused"
        progress.notice("Plan", (f"{len(required)} required   " if w >= 60 else "") + totals)
        if len(roots) > 1 or not progress.compact:
            progress.notice("Request", f"{len(roots)} requested   {len(dependencies)} dependencies")
        if not progress.compact:
            progress.notice("Graph", f"{len(builder.plan)} identities")
            for dependency in dependencies:
                progress.notice("Dependency", dependency)
        elif reusable and w >= 60:
            names = [item[0] for item in reusable]
            for count in range(min(16, len(names)), -1, -1):
                text = ", ".join(names[:count])
                if count < len(names):
                    text += f" +{len(names)-count} more" if count else f"{len(names)} builds"
                if len(text) <= w - 15:
                    progress.notice("Reuse", text)
                    break
        progress.output("\n")
        # Only requested public packages are activated. Dependencies and private packages stay inactive.
        changes = {}
        declarations = []
        for name in roots:
            planned = builder.plan[name]
            exports = planned.record()["exports"]
            if public(exports):
                changes[name] = planned.build
                declarations.append((name, exports))
        declarations += [(name, store.record(build)["exports"]) for name, build in selected.items()
                         if name not in changes]
        progress.common("runtime_planning")
        result = {**selected, **changes}
        scope = root_builds if result == selected else result.values()
        configurations = builder.plan_configurations(scope)
        prepared = builder.preflight(pending, declarations)
        builder.execute(pending, prepared)
        progress.common("input_revalidation")
        builder.check_inputs()
        progress.common("store_revalidation")
        store.structure()
        progress.stage = "activation"
        progress.common("activation_preparation")
        for name in roots:
            build = builder.plan[name].build
            require(public(store.record(build)["exports"]) == (name in changes),
                    f"installed exports differ from the planned exports: {exact(build)}")
            if name not in changes:
                value = f"{name} {build[1]}" if progress.compact else exact(build)
                print(console.rows([("Installed", value, "copy"), ("Scope", "Private")], sys.stdout))
        status = apply_selection(store, host, active, selected, changes, verified=builder.verified, requested=root_builds,
                                 configurations=configurations, diagnostics=args.diagnostics, failure=progress)
        if child and status == 0:
            child.confirm(builder.plan[roots[0]].build, progress)
        return status


def apply_selection(store, host, active, selected, changes=None, removed=(), *, verified=None, diagnostics=False,
                    failure=None, requested=None, configurations=None):
    """Verify the scope a request needs and switch the active profile at most once."""
    changes = changes or {}
    result = {name: build for name, build in selected.items() if name not in removed}
    result.update(changes)
    scope = changes.values() if result == selected else result.values()
    verify_builds(store, scope, host, verified, diagnostics=diagnostics, failure=failure)
    if requested is not None:
        # Installation audits can predate a long build. Refresh only external
        # pins, including private requests when no profile switch is needed.
        failure.common("runtime_revalidation")
        roots = requested if result == selected else result.values()
        for build, record in store.dependencies(roots).items():
            identity = record["identity"]
            failure.step("runtime_revalidation", build, identity)
            external = identity["external"]
            if "python-embed" in external:
                require(build in configurations, "missing planned CPython configuration")
            verify_external(external, host, expected_config=configurations.get(build))
    switched = result != selected
    profile = None
    if switched:
        if failure is not None:
            failure.step("activation", None)
        profile = store.activate(result.values(), active)
    try:
        items = []
        for name in (*changes, *removed):
            before, after = selected.get(name), result.get(name)
            if before == after:
                items.append(("Unchanged", f"Already active   {name} {after[1]}"))
            else:
                same_version = before and after and before[1] == after[1]
                if before:
                    items.append(("From", f"{name} {before[1]}"))
                    if same_version:
                        items.append(("", exact(before), "alone"))
                if after:
                    items.append(("To" if before else "Active", f"{name} {after[1]}"))
                    if same_version or not failure or not failure.compact:
                        items.append(("", exact(after), "alone"))
                else:
                    items.append(("To", "Exports removed   Installation retained"))
        if profile:
            items.append(("Profile", profile, "copy"))
        state = "Profile switched" if switched else "Profile unchanged"
        if failure:
            clock = console.elapsed(time.monotonic() - failure.started)
            fields = [f"{len(failure.completed)} built", f"{len(failure.reused)} reused", state, clock]
            w = console.width(sys.stdout) or 80
            budget = w - (15 if w >= 60 else 11)
            variants = [sep.join(fields) for sep in ("   ", "  ", " ")]
            variants.extend("   ".join(group) for group in (fields[:2] + [state], fields[:2]))
            total = next((value for value in variants if len(value) <= budget), variants[-1])
            if state not in total:
                items.append(("Profile", state))
            state = total
        items.append(("Done" if switched else "Unchanged", state))
        console.deliver(sys.stdout, "\n" + console.rows(items, sys.stdout) + "\n")
    except console.DeliveryError:
        if not switched:
            raise
        report_warning(console.screen("Switching profile", [("Error", "Result delivery failed"),
                       ("Impact", "Profile switched"), None, ("Next", "kervlo list", "copy")], sys.stderr))
        return 1
    return 0


def rollback_candidates(store, active, selected, names):
    """Choose, per package, the newest retained build that differs from the build active at command start."""
    candidates = {}
    seen = set()
    profile = active
    while profile:
        require(profile not in seen, "cycle in profile history")
        seen.add(profile)
        record, builds = store.profile(profile)
        for build in builds:
            if build[0] in names and build[0] not in candidates and build != selected.get(build[0]):
                candidates[build[0]] = build
        if len(candidates) == len(names):
            # Older profiles are not needed, so their state cannot fail the request.
            break
        profile = record["previous"]
        # A released or lost previous profile ends the history. Lookup and permission errors still fail.
        if profile and lookup(store.profiles / profile) is None:
            break
    missing = [name for name in names if name not in candidates]
    require(not missing, f"no retained previous installation of {bounded(missing)}; activate an installed build "
                         "with NAME:BUILD-ID")
    return {name: candidates[name] for name in names}


def operate(args, home, host):
    command = args.command
    recipes = catalog(host) if command == "list" else {}
    store = Store(home, cache=command == "clean" and not args.release_rollback, expected=args.store_snapshot)
    if command == "clean" and lookup(store.root) is None:
        print(console.rows([("Unchanged", "No installation store")], sys.stdout))
        return 0
    with store.locked(command not in ("list", "verify")) as present:
        if command == "verify":
            return verify_selection(store, args, host, present)
        if command == "list":
            table = console.query_format(args.format) == "table"
            pins = [(name, item["version"], item.get("disabled", "available")) for name, item in recipes.items()]
            if table:
                console.show_table("Recipes", ("Package", "Version", "Status"), pins, "No recipes")
            else:
                for row in pins:
                    print("recipe", *row, sep="\t")
            list_status = 0
            try:
                selected = active_builds(store, store.active()) if present else {}
            except (OSError, ValueError, RuntimeError):
                report_warning(console.screen("Reading profile", [("Error", "Cannot read active profile"),
                               ("Impact", "Active status unknown"), None,
                               ("Next", "Check profile permissions.")], sys.stderr))
                selected = {}
                list_status = 1
            builds = [build for build, _ in store.builds()] if present else []
            short = display_ids(builds)
            if table:
                builds.sort(key=lambda b: (b[0], b != selected.get(b[0])))
                data = [(b[0], b[1], short[b], "unknown" if list_status else
                         "active" if b == selected.get(b[0]) else "installed") for b in builds]
                print()
                console.show_table("Installed builds", ("Package", "Version", "Build", "Status"),
                                   data, "No installed builds")
            else:
                for build in builds:
                    print("\t".join(["active" if selected.get(build[0]) == build else "installed", *build]))
            return list_status
        if not present:
            require(command == "deactivate" and args.all, "install store missing")
            print(console.rows([("Unchanged", "No active packages   Profile unchanged")], sys.stdout))
            return 0
        active = store.active()
        selected = active_builds(store, active)
        if command == "clean":
            if args.release_rollback:
                release_history(store, active)
            else:
                clean(store)
            return 0
        names = [name for name, _ in args.targets]
        if command == "deactivate":
            names = sorted(selected) if args.all else names
            inactive = [name for name in names if name not in selected]
            require(not inactive, f"{bounded(inactive)} {'is' if len(inactive) == 1 else 'are'} not active")
            return apply_selection(store, host, active, selected, removed=names, diagnostics=args.diagnostics)
        if command == "activate":
            changes = {name: exact_build(store, name, build_id) for name, build_id in args.targets}
        else:
            changes = rollback_candidates(store, active, selected, names)
        for name, build in changes.items():
            require(public(store.record(build)["exports"]), f"{name} has no public exports")
        return apply_selection(store, host, active, selected, changes, diagnostics=args.diagnostics)


def verify_selection(store, args, host, present):
    """Verify selected installed builds, continuing only past failures scoped to one selector or build."""
    detailed = console.progress_mode(args.progress) == "full"
    stored = store.package_names() if present else []
    if args.all:
        for name in stored:
            token(NAME, name, "stored package name")
        selectors = [(name, None) for name in stored]
    else:
        selectors = args.targets
    inventories = {}
    selected = {}
    resolved = []
    failed_selectors = []

    def resolve(name, build_id):
        # Read only this package's inventory, once per command, with the exact_build() integrity checks.
        require(name in stored, f"no installed builds of {name}" if build_id is None
                else f"no installed build {name}:{build_id}")
        if name not in inventories:
            try:
                inventories[name] = [build for build, _ in store.builds(name)]
            except CommonError:
                raise
            except (OSError, ValueError, RuntimeError) as error:
                inventories[name] = f"cannot read the installations of {name}: {error}"
        found = inventories[name]
        require(not isinstance(found, str), found)
        if build_id is None:
            display_ids(found)
        if build_id is not None:
            return [select_exact(found, name, build_id)]
        require(found or args.all, f"no installed builds of {name}")
        return found

    results = {}
    failed_builds = {}
    verified = set()
    # Runtime closure records read under this lock, shared by exact build reference. They are not verification
    # results: verify_builds() still verifies each record and inventory, and only successes enter verified.
    records = {}

    def outcome(build):
        """The actual result of a build, whether the loop checked it directly or as another build's dependency.

        A recorded failure wins over a success, so a conflict is never counted as a pass. verified holds a build
        only after its whole runtime closure passed, because verify_builds() checks dependencies first.
        """
        if build in failed_builds or results.get(build) is not None:
            return "failed"
        return "passed" if build in verified else "not checked"

    def summary():
        outcomes = [outcome(build) for build in selected]
        passed, failed = outcomes.count("passed"), outcomes.count("failed")
        unresolved = len(selectors) - len(resolved) - len(failed_selectors)
        kind = "packages" if args.all else "selectors"
        # A failed selector contributes no guessed build count.
        dependencies = (set(records) | verified | set(failed_builds)) - set(selected)
        dep_failed = len(dependencies.intersection(failed_builds))
        dep_passed = len(dependencies.intersection(verified) - set(failed_builds))
        stream = sys.stderr if failed or failed_selectors or unresolved or dep_failed else sys.stdout
        return console.rows([
            (kind.capitalize(), f"{len(resolved)} resolved   {len(failed_selectors)} failed   {unresolved} unchecked"),
            ("Selected", f"{passed} passed   {failed} failed   {len(selected)-passed-failed} unchecked"),
            ("Dependencies", f"{dep_passed} passed   {dep_failed} failed   "
                             f"{len(dependencies)-dep_passed-dep_failed} unchecked")], stream)

    def recheck():
        # Continue after a scoped failure only while the shared store structure is still intact.
        if present:
            try:
                store.structure()
            except (OSError, ValueError) as error:
                print(f"kervlo: verification stopped by a common store failure: {summary()}", file=sys.stderr)
                raise ValueError(f"store check after a failed target: {error}") from error

    for name, build_id in selectors:
        try:
            matched = resolve(name, build_id)
        except CommonError:
            print(f"kervlo: verification stopped by a common failure: {summary()}", file=sys.stderr)
            raise
        except ValueError as error:
            failed_selectors.append(selector_text((name, build_id)))
            details = error.items if isinstance(error, Ambiguous) else [
                ("Error", str(error)), None, ("Next", "kervlo list", "copy")]
            report_warning(console.screen("Resolving " + name, details, sys.stderr))
            recheck()
            continue
        resolved.append((name, build_id))
        for build in matched:
            # Overlapping selectors name the same exact build reference once.
            selected.setdefault(build, None)
    if args.all and not selected and not failed_selectors:
        print(console.rows([("Unchanged", "No installed builds to verify")], sys.stdout))
        return 0
    for build in list(selected):
        try:
            closure = store.dependencies([build], known=records)
            records.update(closure)
            blocked = next((item for item in closure if item in failed_builds), None)
            if blocked == build:
                results[build] = failed_builds[build]
            elif blocked is not None:
                results[build] = f"runtime dependency {exact(blocked)} failed verification"
            else:
                try:
                    verify_builds(store, [build], host, verified, diagnostics=args.diagnostics, records=closure)
                    results[build] = None
                except CommonError:
                    raise
                except VERIFY_ERRORS as error:
                    # verify_builds() checks the closure in this order, so the first unverified build failed.
                    culprit = next((item for item in closure if item not in verified), build)
                    failed_builds[culprit] = str(error)
                    results[build] = str(error) if culprit == build else \
                        f"runtime dependency {exact(culprit)} failed verification: {error}"
        except CommonError:
            print(f"kervlo: verification stopped by a common failure: {summary()}", file=sys.stderr)
            raise
        except VERIFY_ERRORS as error:
            results[build] = f"cannot read the runtime closure: {error}"
        if results[build] is None:
            if detailed and (len(selectors) > 1 or args.all):
                print(console.rows([("Pass", exact(build), "copy")], sys.stdout))
            continue
        report_warning(console.screen("Verifying " + build[0], [
            ("Error", results[build]), ("Target", exact(build), "copy"), None,
            ("Next", "kervlo list", "copy")], sys.stderr))
        recheck()
    if failed_selectors or failed_builds or any(outcome(build) != "passed" for build in selected):
        report_warning(console.heading("Verification failed") + "\n" + summary() + "\n")
        return 1
    if len(selectors) == 1 and not args.all:
        name, build_id = selectors[0]
        value = exact(next(iter(selected))) if build_id else f"{len(selected)} installation(s) of {name}"
        print(console.rows([("Pass", value, "copy")], sys.stdout))
    else:
        print(console.heading("Verification"))
        print(summary())
    return 0


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


def cli():
    stop = Interruption()
    result = None
    try:
        if sys.argv[1:3] in (["dev", "smoke"], ["dev", "verify"]):
            signal.signal(signal.SIGINT, stop.receive)
            signal.signal(signal.SIGTERM, stop.receive)
        with interpreter_warnings():
            try:
                result = main(stop)
                if result == 0 and stop.published is False:
                    console.deliver(sys.stdout, "")
            finally:
                if stop.published is False:
                    stop.check()
            # Keep the stream used while leaving the warning context.
            stream = sys.stderr
        if stop.published and stream is not None:
            stream.flush()
    except (OSError, ValueError, KeyboardInterrupt):
        # Directory and lock contexts can fail after the command published
        # its result but before main returned to this frame.
        if result is None and stop.published:
            report_warning("kervlo: post-completion resource cleanup failed\n")
            return stop.command.code
        if result is None or not stop.published:
            stop.check()
            raise
        discard_failed_output(stream)
    return result


def flush_outputs():
    # A second failed flush at interpreter shutdown would replace the exit with 120.
    for stream in (sys.stderr, sys.stdout):
        if stream is not None:
            try:
                stream.flush()
            except (OSError, ValueError, KeyboardInterrupt):
                discard_failed_output(stream)


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, interrupted)
    try:
        sys.exit(cli())
    except Ambiguous as error:
        report_warning(console.screen("Resolving " + error.name, error.items, sys.stderr))
        sys.exit(1)
    except MissingRecipe as error:
        report_warning(console.screen("Planning", error.items, sys.stderr))
        sys.exit(1)
    except KeyboardInterrupt as error:
        if not getattr(error, "reported", False):
            report_warning(console.rows([("Interrupted", "Operation stopped")], sys.stderr) + "\n")
        sys.exit(130)
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError, RuntimeError) as error:
        detail = failure_detail(str(error)) if sys.argv[1:2] == ["dev"] else str(error)
        if not getattr(error, "reported", False):
            if isinstance(error, subprocess.CalledProcessError):
                detail = f"Tool exited with {error.returncode}"
            command = sys.argv[1] if len(sys.argv) > 1 else ""
            hint = {"setup": "Inspect the destination and retry ./bin/kervlo setup from the original checkout.",
                    "dev": "kervlo doctor", "plan": "kervlo list", "recipe": "kervlo recipe validate --help",
                    "doctor": "kervlo doctor --help", "shellenv": "kervlo shellenv --help"}.get(command, "kervlo list")
            report_warning(console.screen("Operation failed", [("Error", safe(redact(detail))),
                           None, ("Next", hint, "copy")], sys.stderr))
        sys.exit(1)
    finally:
        flush_outputs()
