"""Static fixture contracts for the post-installation runner in #13."""

from dataclasses import dataclass
from pathlib import Path
import re
from collections.abc import Mapping
from types import MappingProxyType

from engine import freeze
from store import NAME, ref, require, token


PROBES = ("consumer", "cli", "project", "terminal", "transfer", "debugger")
LEVELS = ("functional", "acceptance")


@dataclass(frozen=True)
class Fixture:
    probe: str
    targets: tuple
    minimum: str
    inputs: tuple
    outputs: tuple
    checks: tuple
    tools: tuple = ()
    scopes: tuple = ()
    allow_expect: bool = False


# Registration belongs to reviewed engine source, never the catalog. These two
# contracts are for the isolated compression example in section 5.6 only.
EXAMPLE = MappingProxyType({
    "compress": Fixture("cli", ("compression-tool",), "functional", ("text",), ("archive",),
                        ("exit-zero", "archive-format")),
    "round-trip": Fixture("cli", ("compression-tool",), "acceptance", ("binary",), ("restored",),
                          ("exit-zero", "byte-equality", "exact-provider", "reject-corrupt-input")),
})
# package, required ID, level, probe and mandatory outcome. Keys dispatch
# only to reviewed engine procedures. No recipe supplies a path or module.
CONTRACTS = {
    "xml-events": ("expat", "parse", "functional", "consumer",
                    "Read elements and attributes and check callback order"),
    "xml-chunks": ("expat", "incremental", "acceptance", "consumer",
                    "Verify identical results for chunked input and check the error location for malformed XML"),
    "event-timer": ("libevent", "timer", "functional", "consumer",
                     "Check the callback count and termination of a one-shot timer"),
    "event-socket-pair": ("libevent", "io", "acceptance", "consumer",
                           "Read and write over a local socket pair, release the events, and exit"),
    "ffi-add": ("libffi", "integer-call", "functional", "consumer",
                 "Check integer arguments and the return value of ffi_call"),
    "ffi-mixed-abi": ("libffi", "abi", "acceptance", "consumer",
                       "Compare mixed arguments and a structure return value against a direct call to the same function"),
    "pcre2-match": ("pcre2", "match", "functional", "consumer",
                     "Check match positions and nonmatches for an 8-bit pattern"),
    "pcre2-jit": ("pcre2", "jit", "acceptance", "consumer",
                   "Confirm JIT code generation and compare captures from the JIT and regular execution paths"),
    "pc-library": ("pkgconf", "lookup", "functional", "cli",
                    "Check the version, header search arguments, and link arguments from an isolated .pc file"),
    "pc-deps": ("pkgconf", "resolution", "acceptance", "cli",
                 "Verify transitive dependencies, version constraints, and rejection of unmet constraints"),
    "tmux-session": ("tmux", "session", "functional", "terminal",
                      "Create a detached session on a dedicated test socket, query it, and terminate it"),
    "tmux-utf8": ("tmux", "panes", "acceptance", "terminal",
                   "Split a window, capture Unicode output, and confirm shutdown of the dedicated server"),
    "unicode-nfc": ("utf8proc", "normalize", "functional", "consumer",
                     "Convert a decomposed string to NFC and compare the bytes"),
    "unicode-boundaries": ("utf8proc", "boundaries", "acceptance", "consumer",
                            "Check combining character boundaries and rejection of invalid UTF-8"),
    "ssh-session": ("libssh2", "session", "functional", "consumer",
                     "Initialize a session, query its options, and free it"),
    "ssh-sftp": ("libssh2", "sftp", "acceptance", "transfer",
                  "Transfer a file to and from the test server over SFTP and check its bytes and the exit status"),
    "wget-http": ("wget", "download", "functional", "transfer",
                   "Compare the bytes of a file downloaded over loopback HTTP"),
    "wget-https": ("wget", "tls", "acceptance", "transfer",
                    "Verify HTTPS success with the test CA and rejection of an untrusted chain"),
    "wget-ftp": ("wget", "ftp", "acceptance", "transfer",
                  "Compare the file downloaded from a dedicated FTP server with the original"),
    "wget-warc": ("wget", "archive", "acceptance", "transfer",
                   "Check WARC bodies and record identifiers in compressed and uncompressed archives"),
    "zstd-buffer": ("zstd", "roundtrip", "functional", "consumer",
                     "Compress and decompress using the static library and compare the entire result with the original"),
    "zstd-stream": ("zstd", "stream", "acceptance", "consumer",
                     "Reconstruct a chunked stream and flag early termination as incomplete"),
    "glib-hash": ("glib", "hash", "functional", "consumer",
                   "Insert, look up, and delete table entries using UTF-8 string keys"),
    "glib-signals": ("glib", "events", "acceptance", "consumer",
                      "Verify GObject signals in GMainLoop and confirm loop termination"),
    "terminfo-lookup": ("ncurses", "terminal-db", "functional", "consumer",
                         "Use the static wide-character library to query capabilities in the specified system terminfo database"),
    "ncurses-wide": ("ncurses", "wide-screen", "acceptance", "terminal",
                      "Verify wide-character output and cursor position in an isolated virtual terminal"),
    "zlib-buffer": ("zlib", "roundtrip", "functional", "consumer",
                     "Compress and decompress using the static library and compare the entire result with the original"),
    "zlib-stream": ("zlib", "stream", "acceptance", "consumer",
                     "Reconstruct chunked input and ensure truncated input is never marked complete"),
    "gettext-fallback": ("gettext", "fallback", "functional", "cli",
                          "Verify that the private runtime tool returns the original text for an unregistered message"),
    "gettext-catalog": ("gettext", "translate", "acceptance", "cli",
                         "Verify singular and plural translations using a fixed .mo file and the specified locale"),
    "cppcheck-sample": ("cppcheck", "diagnostic", "functional", "cli",
                         "Check the diagnostic ID and exit code for a defective sample and verify the clean control"),
    "cppcheck-rules": ("cppcheck", "rules", "acceptance", "cli",
                        "Verify PCRE2 rules, data discovery, and actual behavior of the macOS wrapper"),
    "meson-projectinfo": ("meson", "metadata", "functional", "project",
                           "Use the installed launcher to query the name and version of a small source project"),
    "meson-ninja": ("meson", "build", "acceptance", "project",
                     "Configure, build, and test with the specified Ninja and check the output value"),
    "repo-help": ("repo", "launcher", "functional", "cli",
                   "Check help in an empty working directory and argument errors offline"),
    "repo-verified-init": ("repo", "client", "acceptance", "transfer",
                            "Initialize from a dedicated mirror using managed Git and the recorded Python interpreter and confirm that the client release is verified"),
    "lua-arithmetic": ("lua", "calculate", "functional", "cli",
                        "Check the result of a fixed calculation with the private interpreter"),
    "lua-embed": ("lua", "embed", "acceptance", "consumer",
                   "Embed Lua in a C program and verify the dedicated module search path"),
    "openssl-digest": ("openssl", "digest", "functional", "consumer",
                        "Use static libcrypto to compare the digest of a known input with the standard value"),
    "openssl-tls": ("openssl", "tls", "acceptance", "consumer",
                     "Verify acceptance of the test chain and rejection of an untrusted chain in an in-memory TLS exchange"),
    "ninja-graph": ("ninja", "build", "functional", "project",
                     "Check the final artifact and executed steps of a small build graph"),
    "ninja-incremental": ("ninja", "incremental", "acceptance", "project",
                           "Run zero steps when nothing has changed and only affected steps after an input changes"),
    "cmake-c": ("cmake", "build", "functional", "project",
                 "Configure, build, and run a small C project and compare the results"),
    "cmake-tools": ("cmake", "package", "acceptance", "project",
                     "Check the CTest outcome and file list in the CPack archive"),
    "cmake-https": ("cmake", "https", "acceptance", "transfer",
                     "Use managed CMake to download a file from a dedicated HTTPS endpoint and verify the bytes and certificate check result"),
    "curl-url": ("libcurl", "url", "functional", "consumer",
                  "Parse and reassemble URL components using the shared library"),
    "curl-https": ("libcurl", "transfer", "acceptance", "transfer",
                    "Check link inputs from managed curl-config and the actual provider, then verify the HTTPS body"),
    "git-local": ("git", "commit", "functional", "cli",
                   "Commit to an empty repository with a test identity and compare file contents"),
    "git-bare": ("git", "roundtrip", "acceptance", "cli",
                  "Push to a local bare repository, clone it, and compare trees"),
    "git-https": ("git", "https", "acceptance", "transfer",
                   "Clone and fetch from a dedicated HTTPS remote and compare commits"),
    "git-ssh": ("git", "ssh", "acceptance", "transfer",
                 "Transfer data over SSH using a test remote with a pinned server identity and compare trees"),
    "mc-view": ("mc", "viewer", "functional", "terminal",
                 "Verify fixed text in mcview in an isolated virtual terminal"),
    "mc-edit": ("mc", "editor", "acceptance", "terminal",
                 "Check the bytes of the file saved by mcedit and the display of MC help"),
    "mc-sftp": ("mc", "sftp", "acceptance", "transfer",
                 "Copy and compare a test file using the MC SFTP virtual file system"),
    "vim-batch": ("vim", "edit", "functional", "cli",
                   "Edit in batch mode without startup configuration and compare the saved file"),
    "vim-embed": ("vim", "embed", "acceptance", "cli",
                   "Invoke Lua and the recorded Python 3 interpreter and verify buffer changes"),
    "vim-diff": ("vim", "diff", "acceptance", "cli",
                  "Check the invocation name, diff mode, and runtime file discovery of the exported vimdiff command"),
    "clang-add": ("llvm", "compile-c", "functional", "project",
                   "Compile and link the C example with the installed Clang and check for output of 30"),
    "clang-cxx": ("llvm", "compile-cxx", "functional", "project",
                   "Run the example with the default C++ ABI and verify the actual runtime"),
    "llvm-private-cxx": ("llvm", "private-cxx", "acceptance", "project",
                          "Select private libc++ with the dedicated driver and distinguish it from the default ABI"),
    "llvm-openmp": ("llvm", "openmp", "acceptance", "project",
                     "Check CPU OpenMP calculations and library selection with the default and dedicated drivers"),
    "llvm-tools": ("llvm", "toolchain", "acceptance", "project",
                    "Verify resource discovery and results from llvm-config, LLD, Polly, and LLVM tools"),
    "llvm-runtimes": ("llvm", "runtimes", "acceptance", "project",
                       "Run a valid example with native compiler-rt and CRT, ASan, and UBSan"),
    "lldb-break-step": ("llvm", "lldb-launch", "acceptance", "debugger",
                         "Identify the actual server and verify launch, breakpoints, Step Into/Over, variables, the stack, and normal exit"),
    "lldb-attach-detach": ("llvm", "lldb-attach", "acceptance", "debugger",
                            "Attach to a separate authorized test process, inspect the stack, detach, and confirm continued execution"),
}
# Only these fixtures can use an input before execution starts.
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


TOOLS = {"meson-ninja": ("ninja",)}
EXPECTED = {"zstd-buffer": "roundtrip-ok\n", "zlib-buffer": "roundtrip-ok\n", "clang-add": "30\n"}


def contract(name, package, level, probe, outcome):
    tools = TOOLS.get(name, ())
    # All extended runs need case authorization. Equipment scopes are
    # checked in addition to the grant for this installation and case.
    scopes = ("case",)
    if probe in ("terminal", "transfer", "debugger"):
        scopes += (probe,)
    if name in ("mc-sftp", "terminfo-lookup"):
        scopes += ("terminal",)
    if name == "gettext-catalog":
        scopes += ("locale",)
    return Fixture(probe, (package,), level, (name,), ("evidence",), (outcome,),
                   tools, scopes, name in EXPECTED)


FIXTURES = MappingProxyType({name: contract(name, package, level, probe, outcome)
                            for name, (package, _, level, probe, outcome) in CONTRACTS.items()})


@dataclass(frozen=True)
class Authorization:
    scope: str
    target: str
    expires: int
    granted: bool


def valid_grant(grant, scope):
    # Only public resource identifiers belong here. Credentials stay with the runner.
    return (type(grant) is Authorization and grant.scope == scope
            and type(grant.granted) is bool and type(grant.expires) is int and grant.expires >= 0
            and isinstance(grant.target, str)
            and (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}", grant.target)
                 or (not grant.granted and not grant.target)))


@dataclass(frozen=True)
class TestPlan:
    targets: tuple
    level: str
    cases: tuple
    tools: tuple
    exclusions: tuple

    def selection(self):
        return {"targets": self.targets, "level": self.level, "tools": self.tools, "exclusions": self.exclusions,
                "cases": [(package, key, case["probe"], case["fixture"],
                           [(g.scope, g.target, g.granted, g.expires) for g in initial])
                          for package, key, case, _, initial in self.cases]}


def test_plan(targets, level, declarations, grants, *, example=False):
    registry = EXAMPLE if example else FIXTURES
    require(level in LEVELS and targets and len(set(targets)) == len(targets), "invalid test selection")
    groups = {name: [] for name in LEVELS}
    exclusions = []
    for package in targets:
        token(NAME, package, "test package")
        require_cases(package, declarations[package],
                      tuple(f"tests[{i}]" for i in range(len(declarations[package]))), False, registry)
        seen, levels = set(), set()
        for case in declarations[package]:
            require({"id", "probe", "fixture", "level"} <= case.keys() <=
                    {"id", "probe", "fixture", "level", "tools", "expect"}, "invalid test declaration")
            key = token(NAME, case["id"], "case ID")
            require(key not in seen, f"duplicate case {package}/{key}")
            seen.add(key)
            fixture = validate_case(package, case, registry)
            levels.add(case["level"])
            if level == "functional" and level != case["level"]:
                exclusions.append((package, key, "acceptance only"))
                continue
            permissions = tuple(grants.get((package, key, scope), Authorization(scope, "", 0, False))
                                for scope in fixture.scopes)
            require(len(set(fixture.scopes)) == len(fixture.scopes)
                    and all(valid_grant(permissions[i], scope) for i, scope in enumerate(fixture.scopes)),
                    f"invalid initial authorization for {package}/{key}")
            groups[case["level"]].append((package, key, freeze(case), fixture, permissions))
        require(levels == set(LEVELS), f"{package}: both test levels required")
    # Preserve dependency and declaration order within each level, including first use of helpers.
    cases = tuple(case for name in LEVELS for case in groups[name])
    tools = tuple(dict.fromkeys(tool for _, _, _, fixture, _ in cases for tool in fixture.tools))
    return TestPlan(tuple(targets), level, cases, tools, tuple(exclusions))


def intersect_permissions(case, current, now, remaining, *, blocked):
    """Share one blocked set across preparation and use for the entire run."""
    package, key, _, fixture, initial = case
    case_id = (package, key)
    require(case_id not in blocked, f"authorization already blocked for {package}/{key}")
    blocked.add(case_id)
    require(len(initial) == len(fixture.scopes), "incomplete initial authorization")
    effective = []
    for index, scope in enumerate(fixture.scopes):
        grant = initial[index]
        latest = current.get((package, key, scope))
        require(valid_grant(grant, scope) and valid_grant(latest, scope)
                and grant.granted and latest.granted and grant.target == latest.target,
                f"missing or changed authorization: {scope}")
        expires = min(grant.expires, latest.expires)
        remaining = min(remaining, expires - now)
        effective.append(Authorization(scope, grant.target, expires, True))
    require(remaining > 0, "expired authorization or test budget")
    blocked.remove(case_id)
    return tuple(effective), remaining


@dataclass(frozen=True)
class TestContext:
    build: tuple
    case_id: str
    tools: object
    fixture: Fixture
    home: Path
    temporary: Path
    permissions: tuple
    remaining: int

    @classmethod
    def bind(cls, case, build, tools, directory, current, now, remaining, *, blocked):
        package, key, _, fixture, _ = case
        require(ref(list(build))[0] == package, "wrong installation")
        require(set(tools) == set(fixture.tools) and all(Path(path).is_absolute() for path in tools.values()),
                "unexpected test tools")
        require(directory.is_absolute() and ".." not in directory.parts, "unsafe test workspace")
        permissions, remaining = intersect_permissions(case, current, now, remaining, blocked=blocked)
        return cls(tuple(build), key, freeze(tools), fixture, directory / "home", directory / "tmp",
                   permissions, remaining)


def validate_case(package, case, registry=FIXTURES):
    key = case["id"]
    fixture = registry.get(case["fixture"])
    require(fixture and fixture.probe in PROBES and fixture.probe == case["probe"]
            and package in fixture.targets and fixture.inputs and fixture.outputs and fixture.checks
            and case["level"] in LEVELS and LEVELS.index(case["level"]) >= LEVELS.index(fixture.minimum)
            and tuple(case.get("tools", ())) == fixture.tools, f"unsupported contract {package}/{key}")
    if "expect" in case:
        expect = case["expect"]
        require(fixture.allow_expect and isinstance(expect, Mapping) and expect
                and set(expect) <= {"exit_code", "stdout"}
                and type(expect.get("exit_code", 0)) is int and expect.get("exit_code", 0) == 0
                and ("stdout" not in expect or expect["stdout"] == EXPECTED[case["fixture"]]),
                "unsupported additional expectation")
    return fixture


def require_cases(package, cases, locations, disabled, registry=FIXTURES):
    actual = {}
    for case, location in zip(cases, locations, strict=True):
        key = case["id"]
        require(key not in actual, f"{location}.id duplicates {actual.get(key)}")
        actual[key] = location
    for case, location in zip(cases, locations, strict=True):
        try:
            validate_case(package, case, registry)
        except ValueError as error:
            raise ValueError(f"{location}: {error}") from error
    declared = {case["id"]: (case["fixture"], case["level"]) for case in cases}
    for fixture, (target, key, level, _, _) in CONTRACTS.items():
        if target == package and (not disabled or key in declared):
            require(declared.get(key) == (fixture, level),
                    f"{actual.get(key, 'tests')}: need {package}/{key} = {fixture} ({level})")
    if not disabled and registry is EXAMPLE:
        require(set(registry) <= {case["fixture"] for case in cases}, "tests: missing compression behavior")
    if not disabled:
        require({case["level"] for case in cases} == set(LEVELS), "tests: both test levels required")
