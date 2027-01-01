"""Acceptance evidence shared by the live runner and the saved-report reader."""

from dataclasses import asdict
from datetime import datetime, timezone
import math
from pathlib import Path
import re
from typing import NamedTuple

from rust_tools import check_rust_versions
from source import https, valid_input_path
from store import ID, VERSION, build_provenance, identity_hash, matches, require
from test_contracts import CONTRACTS, FIXTURES, INPUT_FILES


INSTALL_STATES = ("NOT_RUN", "RUNNING", "PASS", "FAIL", "SKIPPED", "INTERRUPTED")
CASE_STATES = ("PASS", "FAIL", "NOT_RUN", "UNAVAILABLE", "INTERRUPTED")
CASES = {f"{package}/{key}": fixture for fixture, (package, key, *_) in CONTRACTS.items()}
FUNCTIONAL = {label for label, fixture in CASES.items() if FIXTURES[fixture].minimum == "functional"}
LOCAL_ID = "n07-linux-local"
LOCAL_MIRROR_ID = "n07-linux-local-mirror"
ALL_ID = "n07-linux-all"
PACKAGES = {label.split("/")[0] for label in CASES}
LOCAL_EXCLUSIONS = {
    "cmake/https", "libcurl/transfer", "git/https", "git/ssh", "libssh2/sftp",
    "mc/sftp", "repo/client", "wget/tls", "wget/ftp",
}


def registry_identity():
    fixtures = {label: (name, asdict(FIXTURES[name]), case_scopes(label)) for label, name in CASES.items()}
    return dict(version=1, digest=identity_hash(fixtures))


def exclusions(profile):
    if profile == LOCAL_ID:
        return LOCAL_EXCLUSIONS
    if profile == LOCAL_MIRROR_ID:
        return LOCAL_EXCLUSIONS - {"repo/client"}
    return set()


def case_scopes(label):
    target = label.replace("/", ".")
    return {scope: ("local" if scope == "case" else scope) + "-" + target
            for scope in FIXTURES[CASES[label]].scopes}


def integer(value, expected):
    return type(value) is int and value == expected


def check_counts(actual, expected, location):
    require(isinstance(actual, dict) and actual.keys() == expected.keys(), location + ": unexpected fields")
    for key, count in expected.items():
        require(integer(actual[key], count), f"{location}.{key}: inconsistent count")


def install_flags(options):
    flags = []
    for key, flag in (("jobs", "--jobs"), ("link_jobs", "--link-jobs")):
        value = options[key]
        if value is not None:
            require(type(value) is int and 1 <= value <= 1024, "Invalid job option")
            flags.extend((flag, str(value)))
    require(type(options["diagnostics"]) is bool, "Invalid diagnostics option")
    if options["diagnostics"]:
        flags.append("--diagnostics")
    return flags


def check_rust_pair(run, row, tools):
    """Read recorded native Rust tools without resolving any host paths."""
    pair = {"cargo", "rustc"}
    if not pair.intersection(tools):
        require((row["package"], row["version"]) != ("git", "2.56.1"), "missing Git Rust tools")
        return
    require(pair <= tools.keys(), "incomplete Rust tool pair")
    directories = set()
    for name in pair:
        tool = tools[name]
        path = Path(tool["path"])
        require(path.anchor == "/" and str(path) == tool["path"] and "\0" not in tool["path"]
                and ".." not in path.parts and "shims" not in path.parts
                and re.fullmatch(rf"{name}(?:[-.][0-9][0-9.]*)?", path.name)
                and "\n" not in tool["version"] and "\0" not in tool["version"], "invalid Rust tool")
        directories.add(path.parent)
    arch = "aarch64" if run["host"]["arch"] == "arm64" else "x86_64"
    platform = "apple-darwin" if run["host"]["os"] == "Darwin" else "unknown-linux-gnu"
    target = f" ({arch}-{platform})"
    require(len(directories) == 1 and tools["rustc"]["version"].endswith(target), "inconsistent Rust toolchain")
    try:
        check_rust_versions(tools["cargo"]["version"], tools["rustc"]["version"].removesuffix(target))
    except ValueError:
        # Live probe errors can contain raw tool output. Do not copy it into saved evidence.
        raise ValueError("invalid recorded Rust versions") from None


def check_installation(run, row, name, helpers):
    """Check recorded paths lexically, even when the original checkout is gone."""
    if name in helpers:
        require(matches(ID, row.get("tool_inputs_digest")), "Missing or invalid managed tool digest")
    else:
        require("tool_inputs_digest" not in row, "Unexpected non-tool digest")
    provenance = row["installed_provenance"]
    build = row["build"]
    require(isinstance(build, list) and len(build) == 3 and build[:2] == [name, row["version"]]
            and matches(VERSION, row["version"]) and matches(ID, build[2])
            and isinstance(provenance, dict) and provenance["build_id"] == build[2], "Invalid build reference")
    build_provenance({key: value for key, value in provenance.items() if key != "build_id"})
    check_rust_pair(run, row, provenance["tools"])
    python, entry = run["python"], run["entrypoint"]
    require(isinstance(python, str) and Path(python).is_absolute() and "\0" not in python
            and isinstance(entry, str) and Path(entry).anchor == "/" and str(Path(entry)) == entry
            and "\0" not in entry and ".." not in Path(entry).parts and Path(entry).parts[-2:] == ("lib", "kervlo.py"),
            "Invalid recorded command paths")
    interpreter = provenance["tools"]["python"]
    # Compare recorded aliases lexically. The original host may be unavailable.
    require(Path(interpreter["path"]) == Path(python), "Inconsistent installation Python path")
    version = re.fullmatch(r"3\.([1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:(?:a|b|rc)[0-9]+)?\+?", interpreter["version"])
    require(version is not None and int(version[1]) >= 11, "Unsupported installation Python version")
    flags = install_flags(run["options"])
    require(row["command"] == [python, "-E", "-s", "-S", "-B", entry, "install", name, *flags]
            and row["log"] == f"logs/{name}.log", "Inconsistent installation command or log")


def tool_input_digest(item):
    sources, patches = item["source"], item["patches"]
    require(isinstance(sources, list) and sources, "Missing tool sources")
    for source in sources:
        require(isinstance(source, list) and len(source) == 2 and matches(ID, source[1]), "Invalid tool source")
        https(source[0], "tool source")
    require(isinstance(patches, dict) and all(valid_input_path(path) and matches(ID, digest)
                                              for path, digest in patches.items()), "Invalid tool patches")
    return identity_hash([sources, patches])


def check_tool_inputs(item, receipt):
    require(receipt["tool_inputs_digest"] == tool_input_digest(item), "Tool inputs differ from receipt")


def check_build_counts(started, completed, limit):
    """Each node runs at most once per child. A failed build stops the loop."""
    require(type(started) is int and type(completed) is int and 0 <= completed <= started <= limit
            and started - completed <= 1, "impossible serial build counts")


def check_build_phase(row):
    """A missing diagnostic proves nothing. Compare only unambiguous phase observations."""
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
        # The last cleanup marker may survive until after the completion increment.
        require(started > 0, "build phase without a start")
    elif (phase in ("source_acquisition", "scratch_setup", "source_preparation", "worker_setup",
                    "staging_validation", "staging_audit", "publication")
          or (phase == "runtime_requirements" and started)
          or re.match(r"(?:[a-zA-Z0-9_-]+/){3}[a-zA-Z0-9_-]+ ", phase)):
        require(started == row["completed_builds"] + 1, "missing in-progress build")
    elif phase in ("input_revalidation", "store_revalidation", "activation_preparation",
                   "runtime_revalidation", "activation"):
        require(started == row["completed_builds"], "unfinished build during revalidation")


def check_saved_counts(run, row, auxiliary):
    # Shared by the independent reader and history for both stores.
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


def check_primary_progress(rows):
    """Later builds cannot justify earlier receipts in a fresh serial store."""
    completed = receipts = 0
    for position, row in enumerate(rows, 1):
        # Each child requests one root. All its dependencies precede it.
        if row.get("new_builds") is not None:
            require(row["new_builds"] <= position, "build beyond primary plan prefix")
        if "unverified_reply" in row:
            require(row["unverified_reply"]["completed"] <= position, "reply beyond primary plan prefix")
        # A failed install can still have built reusable dependencies.
        if row.get("completed_builds") is not None:
            completed += row["completed_builds"]
        if "prefix" in row:
            receipts += 1
            require(completed >= receipts, "unaccounted primary receipt")


def installations(run, report, packages, helpers):
    require(isinstance(run["planned_builds"], list) and isinstance(report["results"], list),
            "Expected planned_builds and results arrays")
    versions = {}
    for row in run["planned_builds"]:
        name = row["package"]
        require(name in packages and name not in versions and matches(VERSION, row["version"]),
                "planned_builds: unexpected package or version")
        versions[name] = row["version"]
    require(versions.keys() == packages and run["policy_exclusions"] == [], "Incomplete installation plan")

    builds = {}
    roots = set()
    completed = 0
    counts = dict.fromkeys(INSTALL_STATES, 0)
    attempted = 0
    for row in report["results"]:
        name = row["package"]
        require(name in versions and name not in builds, "results.package: unexpected or duplicate installation")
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
        require(row["child_started"] is True and integer(row["exit_code"], 0)
                and row["cleanup_confirmed"] is True, f"results.{name}: child_started, exit_code or cleanup")
        require(row.get("integrity_failed", False) is False and row.get("runner_error") is None
                and row.get("counts_error") is None and row.get("error") is None, f"results.{name}: integrity or runner error")
        build = row["build"]
        require(isinstance(build, list) and len(build) == 3 and build[:2] == [name, versions[name]]
                and matches(ID, build[2]) and row["installed_provenance"]["build_id"] == build[2],
                f"results.{name}.build: inconsistent receipt")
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


def planned_cases(plan, local, labels):
    require(isinstance(plan["cases"], list) and isinstance(plan["levels"], list)
            and len(plan["cases"]) == len(plan["levels"]) == len(labels), "run.tests: incomplete cases or levels")
    planned = {}
    for entry, level in zip(plan["cases"], plan["levels"], strict=True):
        require(isinstance(entry, list) and len(entry) == 5, "run.tests.cases: invalid entry")
        pkg, key, probe, fixture, grants = entry
        label = pkg + "/" + key
        require(label not in planned and CASES.get(label) == fixture and fixture in FIXTURES
                and FIXTURES[fixture].probe == probe and FIXTURES[fixture].minimum == level,
                "run.tests.cases: unexpected or duplicate case")
        require(isinstance(grants, list) and all(isinstance(g, list) and len(g) == 4 for g in grants),
                "Invalid grant records")
        if local is not None:
            expected = [[scope, target, True, plan["expires"]] if label in local else [scope, "", False, 0]
                        for scope, target in case_scopes(label).items()]
        else:
            require([g[0] for g in grants] == list(case_scopes(label))
                    and all(g[1] and g[2] is True and 0 < g[3] <= plan["expires"] for g in grants),
                    "Invalid strict grant")
            expected = grants
        require(grants == expected and all(type(grant[2]) is bool and type(grant[3]) is int for grant in grants),
                f"run.tests.{label}: initial grants")
        planned[label] = fixture
    require(planned.keys() == labels, "Incomplete initial plan")
    functional = len(labels & FUNCTIONAL)
    require(plan["levels"] == ["functional"] * functional + ["acceptance"] * (len(labels) - functional),
            "Wrong test phase order")
    helpers = {tool for fixture in planned.values() for tool in FIXTURES[fixture].tools}
    require(plan["exclusions"] == [] and isinstance(plan["tools"], list)
            and set(plan["tools"]) == helpers
            and len(plan["tools"]) == len(helpers) and plan["provisioning"] == {
                name: "auxiliary" if name in plan["auxiliary"] else "primary" for name in helpers},
            "run.tests: inconsistent tool plan or exclusions")
    return planned, helpers


def matches_planning(run, label, denial):
    expected = dict(run["tests"]["denials"][label], checked=run["planning"]["checked"])
    return identity_hash(denial) == identity_hash(expected)


def check_exclusion(run, label, row, saved=None):
    plan = run["tests"]
    if saved is None:
        fixture = CASES[label]
        level, scopes = FIXTURES[fixture].minimum, case_scopes(label)
    else:
        fixture, level, scopes = saved[label]
    require(row.get("runner_error") is None and (plan["schema"] == 1 or row["log"] == f"tests/{label}.log"),
            "contradictory saved exclusion")
    require(row["package"] + "/" + row["id"] == label and row["fixture"] == fixture
            and row["level"] == level and integer(row["schema"], 1)
            and row["event"] == "terminal" and row["run_id"] == run["run_id"] and row["cleanup"] is True
            and (plan["schema"] == 1 or row.get("attempted") is False), "Invalid exclusion record")
    denial = row["first_denial"]
    require(isinstance(denial, dict) and row["status"] == "NOT_RUN" and row["phase"] == "selection"
            and row["post_audit"] == "NOT_RUN"
            and row["reason"] == denial["reason"] == "missing or changed authorization: case"
            and denial["phase"] == "planning" and denial["policy"] == plan["policy"]
            and type(denial["checked"]) in (float, int) and 0 < denial["checked"] < plan["expires"]
            and (plan["schema"] == 1 or matches_planning(run, label, denial))
            and denial["initial"] == dict.fromkeys(scopes, "") and denial["current"] == dict.fromkeys(scopes),
            f"summary.tests.{label}: unexpected exclusion")


def confirmed_labels(run, rows, excluded, saved=None):
    """Count unique, confirmed exclusions even if other evidence fails."""
    candidates = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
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


def execution_digest(source, names, planned, exclusions, options, tests=None, *, version=2):
    require(type(version) is int and version in (1, 2), "unknown execution fingerprint")
    if version == 2:
        require(type(options["diagnostics"]) is bool, "invalid diagnostics option")
        options = {key: value for key, value in options.items() if key != "diagnostics"}
    inputs = {"source": source, "names": names, "plan": planned, "exclusions": exclusions, "options": options}
    if tests is not None:
        inputs["selection"] = tests
    return identity_hash(inputs)


def saved_digest(run, report):
    version = 1
    if "execution_version" in run or "execution_version" in report:
        require(all(integer(item["execution_version"], 2) and item["kind"] in ("build", "verify")
                    for item in (run, report)), "mixed execution fingerprint versions")
        version = 2
    return execution_digest(run["source_fingerprint"], run["requested_names"], run["planned_builds"],
                            run["policy_exclusions"], run["options"], run.get("tests"), version=version)


# report_model adds the result fields after sealing the initial inputs.
# host_diagnostics is collected after that seal and may be absent.
REPORT_FIELDS = frozenset({"host_diagnostics", "status", "reason", "runner_error", "interruption",
                           "finished_at", "duration_seconds", "counts", "planned", "attempted",
                           "failed_logs", "results"})


def copied_inputs(run, report):
    # Only the test plan is replaced by a result. Other inputs are copied
    # unchanged, including fields added by a later producer.
    return (REPORT_FIELDS.isdisjoint(run) and report.keys() - run.keys() <= REPORT_FIELDS
            and ("tests" in run) == ("tests" in report)
            and all(key in report and identity_hash(run[key]) == identity_hash(report[key])
                    for key in run if key != "tests"))


def check_registry(run, report):
    stored = run["registry"]
    require((matches(ID, stored) if type(stored) is str else
             type(stored) is dict and set(stored) == {"version", "digest"}
             and integer(stored["version"], 1) and matches(ID, stored["digest"]))
            and identity_hash(stored) == identity_hash(report["registry"]), "Invalid registry identity")


def history_level(run, report):
    """Validate the pair before selecting any counting rules."""
    layout = {"kind", "generation", "registry"}
    if layout.intersection(run) or layout.intersection(report):
        check_registry(run, report)
        require(run["kind"] in ("build", "verify") and re.fullmatch("[0-9a-f]{32}", run["generation"])
                and all(run[key] == report[key] for key in (*layout, "entrypoint")), "mixed run layout")
    require(integer(run["schema"], 1) and integer(report["schema"], 1)
            and ("tests" in run) == ("tests" in report), "inconsistent report layout")
    level = "install"
    if "tests" in run:
        plan, tests = run["tests"], report["tests"]
        require(type(plan) is dict and type(tests) in (dict, UnmeteredReceipts) and plan["level"] == tests["level"]
                and plan["level"] in ("functional", "acceptance"), "inconsistent test level")
        level = plan["level"]
        if level == "acceptance":
            return level  # verify_identity checks both acceptance versions.
        require(integer(plan["schema"], 1) and integer(tests["schema"], 1)
                and [list(entry[:2]) for entry in plan["cases"]] == [[row["package"], row["id"]] for row in tests["cases"]]
                and integer(tests["planned"], len(plan["cases"])), "inconsistent functional history")
    require(run.get("kind", "build") == "build" and run["run_id"] == report["run_id"]
            and matches(ID, run["source_fingerprint"]), "inconsistent build history")
    check_label_paths(run)
    check_label_paths(report)
    require(run["execution_fingerprint"] == report["execution_fingerprint"] == saved_digest(run, report)
            and copied_inputs(run, report),
            "inconsistent build inputs")
    return level


def history_case_status(run, row, entry, level):
    """Recognize the journal's explicit placeholder only at its planned position."""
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


def check_legacy_attempts(run, rows):
    # Older acceptance journals omitted attempted on every terminal event.
    plan = run["tests"]
    terminal = [row for row, entry, level in zip(rows, plan["cases"], plan["levels"], strict=True)
                if history_case_status(run, row, entry, level) is not None]
    if "generation" in run or any("attempted" in row for row in terminal):
        require(all(type(row.get("attempted")) is bool and
                    (row["status"] != "PASS" or row["attempted"] is True) and
                    (row["status"] != "NOT_RUN" or row["attempted"] is False) for row in terminal),
                "ambiguous historical attempts")


def saved_contract(entry, level):
    _, _, probe, fixture, grants = entry
    scopes = [grant[0] for grant in grants]
    require(isinstance(fixture, str) and fixture and isinstance(probe, str) and probe
            and level == "acceptance" and "case" in scopes and len(set(scopes)) == len(scopes)
            and identity_hash(grants) == identity_hash([[scope, "", False, 0] for scope in scopes]),
            "unproven initial exclusion")
    return fixture, level, scopes


def check_saved_installation(row, item):
    name, version, build_id = item["build"]
    require(item["status"] == "PASS" and name == row["package"] and version == item["version"]
            and row["installation"] == dict(build_id=build_id, version=version, prefix=item["prefix"]),
            "wrong exclusion installation")


def legacy_selection_stop(report, row, item):
    """Corroborate the recorded branch. A later stop can also affect the final summary."""
    reason = row["reason"]
    if reason == "interrupted before case":
        return report["status"] == "INTERRUPTED" and report["interruption"] in ("SIGINT", "SIGTERM")
    if reason == "runner stopped":
        tests = report["tests"]
        error, errors = tests["runner_error"], tests["runner_errors"]
        # An earlier installation error can take precedence in the command summary.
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
    return False


def legacy_execution(run, row, planned, explicit, installs, versions):
    """Only a bound terminal can contradict a stop earlier in the serial plan."""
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
        # The full history check still reports damage independently.
        return False


def check_legacy_stop_timing(report, row, later):
    reason = row["reason"]
    if reason in ("interrupted before case", "runner stopped"):
        require(not later, "execution after global stop")
    if reason == "runner stopped":
        # The journal keeps the first error. Reconciliation and final validation
        # run after dispatch and can append errors to an earlier genuine stop.
        first = report["tests"]["runner_errors"][0]
        require(first not in ("test event stream changed", "unconfirmed cleanup", "invalid test evidence",
                              "incomplete event stream", "tool evidence mismatch", "cannot reconcile test evidence",
                              "missing or unverified terminal record", "test event publication failed")
                and not re.fullmatch("final (?:run evidence|installation store|source inputs|auxiliary store)"
                                     " validation failed: [a-zA-Z_][a-zA-Z0-9_]*", first),
                "journal error after dispatch")


def legacy_exclusions(run, report, excluded, saved, installs):
    rows = report["tests"]["cases"]
    # Any recorded flag rules out the older flagless format, even on a damaged row.
    explicit = any("attempted" in row for row in rows)
    versions = {item["package"]: item.get("version") for item in run["planned_builds"]}
    confirmed, uncertain = set(), set()
    # The plan and rows are already paired in producer order. Only the
    # evidence scan runs backwards. Examples still use the original order.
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


def failed_selection(report):
    """A rejected v2 plan cannot grant even one exemption."""
    tests = report["tests"]
    return (tests["schema"] == 2 and report["status"] in ("FAIL", "INTERRUPTED")
            and type(tests.get("evidence_error")) is str and bool(tests["evidence_error"])
            and tests["policy_result"]["status"] == "FAIL" and integer(tests["policy_result"]["excluded"], 0)
            and integer(tests["confirmed_exclusions"], 0) and "confirmed_labels" not in tests)


def check_rejected_plan(run, report):
    """Validate the enabled plan independently of full-catalog eligibility."""
    plan = run["tests"]
    targets = plan["targets"]
    packages = [item["package"] for item in run["planned_builds"]]
    skipped = run["policy_exclusions"]
    enabled = set(targets)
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
    # Both phases cover each enabled target in dependency order.
    groups = {"functional": [], "acceptance": []}
    for entry, level in zip(plan["cases"], plan["levels"], strict=True):
        require(level in groups and not (level == "functional" and groups["acceptance"]),
                "wrong rejected phase order")
        if not groups[level] or groups[level][-1] != entry[0]:
            groups[level].append(entry[0])
    require(all(group == targets for group in groups.values()), "incomplete rejected selection")


def saved_exclusions(run, report):
    """Bind the saved selection before assessing individual initial denials."""
    level = history_level(run, report)
    builds = [*run["planned_builds"], *run["policy_exclusions"]]
    installs = {row["package"]: row for row in report["results"]}
    require(len(installs) == len(report["results"]) and list(installs) == [item["package"] for item in builds],
            "inconsistent installation history")
    if level != "acceptance":
        return set(), set()
    verify_identity(run, report)
    tests = report["tests"]
    plan = run["tests"]
    names, targets = run["requested_names"], plan["targets"]
    require(type(names) is list and len(names) == len(set(names)) and (not names or set(names) == set(targets))
            and len(targets) == len(set(targets)), "ambiguous saved selection")
    full = not names or len(names) == 26
    excluded = exclusions(plan["policy"]) if full else set()
    rejected = False
    if failed_selection(report):
        excluded = set()
        rejected = run.get("kind", "build") == "build"
        if rejected:
            check_rejected_plan(run, report)
    if plan["schema"] == 1 and run["policy_exclusions"]:
        # The original all-enabled writer had no v2 policy verdict.
        # A skipped root disqualifies the plan from full-plan exemptions.
        check_rejected_plan(run, report)
        excluded = set()
        rejected = True
    if full and not rejected:
        require(len(targets) == 26 and [item["package"] for item in run["planned_builds"]] == list(targets)
                and not run["policy_exclusions"] and len(plan["cases"]) == 65
                and list(plan["levels"]) == ["functional"] * 27 + ["acceptance"] * 38,
                "incomplete saved full plan")
    if excluded:
        require(run["host"]["os"] == "Linux" and run["host"]["arch"] in ("x86_64", "arm64")
                and plan["policy_source"] in ("user", "system") and type(plan["uid"]) is int and plan["uid"] > 0
                and type(plan["expires"]) is int and not plan["exclusions"], "unknown saved policy")
        if plan["schema"] == 2:
            require(plan["denials"].keys() == excluded, "inconsistent initial exclusions")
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

    contracts = {label: saved_contract(*saved[label]) for label in excluded}
    labels = confirmed_labels(run, rows, excluded, contracts)
    for label, row in zip(saved, rows, strict=True):
        if label in labels:
            check_saved_installation(row, installs[row["package"]])
    require(integer(tests["confirmed_exclusions"], len(labels))
            and ("confirmed_labels" not in tests or tests["confirmed_labels"] == sorted(labels)),
            "unverified exclusion summary")
    return labels, set()


def observed_row(row, role, stopped=()):
    """Include confirmed runner diagnostics only when selecting examples."""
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


def stopped_children(run, report):
    """Return diagnostic targets, never child outcomes, from a finished report."""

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
        require(name not in packages and row["package"] == name
                and type(row["child_started"]) is bool
                and matches(VERSION, row["version"]), "wrong auxiliary identity")
        if row["status"] == "RUNNING":
            check_stop(row)
            targets.add(("auxiliary", name))
        else:
            require(observed_row(row, "auxiliary"), "invalid auxiliary status")
    return targets


def child_code_in_range(code, system=None):
    # POSIX wait status encodes an eight-bit exit or a signal. A standalone
    # diagnostic may not have a verified host, so use the supported union.
    return -(31 if system == "Darwin" else 64) <= code <= 255


def check_child_result(row, interrupted, system):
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
        # A negative return code records a signal observed by poll().
        require(row["completion"] == "normal_exit" and type(code) is int
                and (code == 0) == (status == "PASS"), "child result mismatch")
    else:
        require((code is None or type(code) is int) and (
            (status == "INTERRUPTED" and interrupted and row["completion"] == "user_interruption")
            or (status == "RUNNING" and row["completion"] == "unresolved" and row.get("runner_error"))),
            "invalid incomplete installation")


def implicit_receipt(run, row):
    # The single-root installation-only writer predates receipt_status.
    # Its successful receipt still contains the complete build and counts.
    return ({"generation", "kind", "entrypoint", "tests", "execution_version"}.isdisjoint(run)
            and "receipt_status" not in row and row["status"] == "PASS" and "build" in row)


def check_install_provenance(value):
    """Installation-only reports retain job counts and just the Rust tool pair."""
    require(type(value) is dict and value.keys() == {"build_id", "jobs", "link_jobs", "rust"}
            and all(type(value[key]) is int and 1 <= value[key] <= 1024 for key in ("jobs", "link_jobs")),
            "invalid installation provenance")
    rust = value["rust"]
    require(type(rust) is dict and (not rust or rust.keys() == {"cargo", "rustc"}) and all(
        type(tool) is dict and tool.keys() == {"path", "version"} and type(tool["path"]) is str
        and Path(tool["path"]).is_absolute() and type(tool["version"]) is str and tool["version"]
        for tool in rust.values()), "invalid installation Rust tools")


def check_child_receipt(run, row, *, auxiliary=False):
    """Check any claimed receipt independently of the eventual command verdict."""
    plan = run.get("tests", {})
    name, version = row["package"], row["version"]
    check_build_phase(row)
    if row.get("new_builds") is not None:
        check_saved_counts(run, row, auxiliary)
    accepted = row.get("receipt_status") == "PASS" or implicit_receipt(run, row)
    if "unverified_reply" in row:
        reply = row["unverified_reply"]
        require(not accepted and row["child_started"] and "cleanup_confirmed" not in row
                and type(reply) is dict and reply.keys() == {"completed", "cleanup_claimed"}
                and reply["cleanup_claimed"] is True and type(reply["completed"]) is int
                and (not auxiliary or reply["completed"] > 0), "invalid unverified reply")
        check_saved_counts(run, dict(row, new_builds=reply["completed"], completed_builds=reply["completed"]), auxiliary)
    if not accepted:
        require({"build", "prefix", "installed_provenance", "tool_inputs_digest"}.isdisjoint(row),
                "installation without a receipt")
        if row["status"] == "PASS":
            require(("receipt_status" not in row or row["receipt_status"] in ("FAIL", "INTERRUPTED"))
                    and "cleanup_confirmed" not in row, "unverified receipt cleanup")
        else:
            require("receipt_status" not in row, "unexpected installation receipt")
        if isinstance(row, PreRecovery) and row["status"] != "PASS":
            if row.get("new_builds") is None:
                require(row.get("completed_builds") is None and "integrity_failed" not in row,
                        "partial early failure counts")
            else:
                require(type(row["integrity_failed"]) is bool and "counts_error" not in row,
                        "invalid early failure counts")
            return
        if row["child_started"] and "cleanup_confirmed" not in row:
            # A failed receipt leaves blank counts. A failed installation
            # either supplies the entire count message or reports its loss.
            require(row["new_builds"] is None and row["completed_builds"] is None
                    and "integrity_failed" not in row and (
                        "counts_error" not in row if row["status"] == "PASS"
                        else row["counts_error"] == "child build counts unavailable"), "incomplete child counts")
        if "cleanup_confirmed" in row:
            require(row["cleanup_confirmed"] is not True or
                    "child worker cleanup unconfirmed" not in (row.get("runner_error") or ""),
                    "contradictory worker cleanup")
            require(type(row["cleanup_confirmed"]) is bool and type(row["integrity_failed"]) is bool
                    and type(row["new_builds"]) is int and type(row["completed_builds"]) is int
                    and 0 <= row["completed_builds"] <= row["new_builds"] and "counts_error" not in row,
                    "contradictory failed installation counts")
        return

    build = row["build"]
    require(row["status"] == "PASS" and (isinstance(row, PreRecovery) or row["cleanup_confirmed"] is True)
            and type(build) is list and len(build) == 3 and build[:2] == [name, version]
            and matches(VERSION, version) and matches(ID, build[2])
            and row["installed_provenance"]["build_id"] == build[2]
            and type(row["new_builds"]) is int and row["new_builds"] >= (1 if auxiliary else 0)
            and integer(row["completed_builds"], row["new_builds"])
            and row.get("integrity_failed", False) is False and row.get("counts_error") is None
            and row.get("error") is None and row["log"] == f"logs/{name}.log", "invalid installation receipt")
    path = Path(row["prefix"])
    branch = ("auxiliary-" + name,) if auxiliary else ()
    suffix = ("kervlo-test-runs", run["run_id"], *branch, "home", ".local", "kervlo",
              "packages", name, version + "-" + build[2])
    require(path.anchor == "/" and str(path) == row["prefix"] and ".." not in path.parts
            and path.parts[-len(suffix):] == suffix, "wrong historical installation path")
    if plan.get("schema") == 2:
        check_installation(run, row, name, set(plan["tools"]))
    else:
        require("tool_inputs_digest" not in row, "unexpected installation input digest")
        if plan:
            build_provenance({key: value for key, value in row["installed_provenance"].items() if key != "build_id"})
        else:
            check_install_provenance(row["installed_provenance"])
        check_rust_pair(run, row, row["installed_provenance"]["tools" if plan else "rust"])


def check_command_outcome(report, installations_failed):
    """Reconstruct the command outcome independently of any later local reread."""
    error, signal_name = report["runner_error"], report["interruption"]
    require(error is None or type(error) is str, "invalid command error")
    reason = error or (f"received signal {signal_name}" if signal_name else None)
    status = "INTERRUPTED" if signal_name else "FAIL" if error or installations_failed else "PASS"
    tests = report.get("tests")
    if tests is not None and status == "PASS":
        policy = tests["schema"] == 2
        passed = tests["policy_result"]["status"] == "PASS" if policy else tests["success"] is True
        if not passed:
            status = "FAIL"
            reason = ("required tests did not pass" if policy and "evidence_error" not in tests
                      and not isinstance(report, EarlyIncomplete)
                      else "required test evidence incomplete")
    require(report["status"] == status and report["reason"] == reason, "contradictory command outcome")


def check_dispatch(run, report):
    """The same attempt runner supplies primary and auxiliary diagnostics."""
    stopped = False
    old = any(implicit_receipt(run, row) for row in report["results"])
    tests = report.get("tests", {})
    auxiliary = tests.get("auxiliary_installs", {})
    # JSON object order does not encode dispatch order. Every prepared
    # auxiliary has a tool outcome, even on a failed audit or interruption.
    names = [tool["name"] for tool in tests.get("tools", [])]
    require(len(names) == len(set(names)) and auxiliary.keys() <= set(names), "missing auxiliary outcome")
    ordered = [auxiliary[name] for name in names if name in auxiliary]
    for row in [*report["results"], *ordered]:
        error = row.get("runner_error")
        require(error is None or type(error) is str, "invalid child error")
        if old:
            require("receipt_status" not in row, "mixed historical receipts")
        if row["status"] == "SKIPPED":
            require(not error and "log" not in row and "command" not in row, "activity on a skipped target")
            continue
        if stopped:
            require(not row["child_started"] and not error and "log" not in row and "command" not in row,
                    "installation after a stop")
        if error:
            # Closing the event writer may supply a later command error.
            require(report["runner_error"], "missing installation runner error")
        if row.get("integrity_failed") is True or row.get("cleanup_confirmed") is False or "counts_error" in row:
            require(error, "missing failed child diagnostic")
        if row.get("integrity_failed") is True:
            require("child observed changed or inaccessible inputs" in error, "missing child integrity error")
        if row["package"] in auxiliary and error:
            require(tests["runner_error"], "missing auxiliary runner error")
        if row["status"] == "NOT_RUN" and row["package"] not in auxiliary:
            require(report["runner_error"] is not None or report["interruption"], "unexplained primary stop")
        unexpected = (error or "").partition("; ")[0] == "unexpected receipt interruption"
        if unexpected:
            require(row.get("receipt_status") == "INTERRUPTED", "wrong interrupted receipt")
        if row.get("receipt_status") == "FAIL":
            require(error is not None, "missing receipt error")
        if row["status"] == "PASS" and not (row.get("receipt_status") == "PASS" or implicit_receipt(run, row)):
            require(error or row.get("receipt_status") == "INTERRUPTED", "missing receipt failure")
        if row.get("receipt_status") == "INTERRUPTED":
            require(unexpected or report["interruption"], "missing receipt interruption")
        stopped = stopped or bool(error) or row["status"] in ("NOT_RUN", "RUNNING", "INTERRUPTED") or (
            row.get("receipt_status") == "INTERRUPTED")


def check_install_totals(run, report):
    rows = report["results"]
    counts = dict.fromkeys(INSTALL_STATES, 0)
    interrupted = report["interruption"] is not None
    require(report["interruption"] in (None, "SIGINT", "SIGTERM")
            and interrupted == (report["status"] == "INTERRUPTED"), "inconsistent interruption")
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
    check_primary_progress(rows)
    roots = {Path(row["prefix"]).parents[5] for row in rows if "prefix" in row}
    require(len(roots) <= 1, "inconsistent primary store")
    for item in report.get("tests", {}).get("auxiliary_installs", {}).values():
        if "prefix" in item:
            require(Path(item["prefix"]).parents[6] in roots, "wrong auxiliary store")
    check_dispatch(run, report)
    check_command_outcome(report, counts["PASS"] != report["planned"])


def history_resolved(run, report):
    """Check outcomes separately from the proof of individual exclusions."""
    check_install_totals(run, report)
    if "tests" not in run:
        return True
    plan, tests = run["tests"], report["tests"]
    require(type(tests["cases"]) is list and type(plan["cases"]) is list
            and len({tuple(entry[:2]) for entry in plan["cases"]}) == len(plan["cases"]),
            "invalid case history")
    if plan["schema"] == 1:
        check_legacy_attempts(run, tests["cases"])
    counts = {}
    for row, entry, level in zip(tests["cases"], plan["cases"], plan["levels"], strict=True):
        require(level in ("functional", plan["level"]), "unexpected saved test level")
        status = history_case_status(run, row, entry, level)
        group = counts.setdefault(level, dict.fromkeys((*CASE_STATES, "planned", "unresolved"), 0))
        group["planned"] += 1
        group["unresolved" if status is None else status] += 1

    # Reconcile all results, including policy denials, before filtering examples.
    require(integer(tests["planned"], len(plan["cases"]))
            and integer(tests["passed"], sum(group["PASS"] for group in counts.values()))
            and type(tests["counts"]) is dict and tests["counts"].keys() == counts.keys(),
            "inconsistent historical totals")
    error, errors = tests["runner_error"], tests["runner_errors"]
    require(type(errors) is list and all(type(detail) is str and detail for detail in errors)
            and len(set(errors)) == len(errors) and (not error or report["runner_error"])
            and error == (errors[0] if errors else None)
            and tests["success"] is (not error and tests["passed"] == tests["planned"] > 0),
            "inconsistent test success")
    require(not {"unconfirmed case cleanup", "unconfirmed cleanup"}.intersection(errors)
            or any(row.get("cleanup") is not True for row in tests["cases"]), "contradictory case cleanup")
    check_saved_receipts(run, report)
    for level, group in counts.items():
        check_counts(tests["counts"][level], group, "summary.tests.counts." + level)
    return all(group["unresolved"] == 0 for group in counts.values())


def historical_exclusions(run):
    names = run["requested_names"]
    return exclusions(run["tests"]["policy"]) if not names or len(names) == 26 else set()


class EarlyIncomplete(dict):
    """Display-only v2 failure whose writer did not describe missing installation fields."""


class UnrecordedReference(dict):
    """The first v1 unresolved placeholder had no installation field."""


class PreRecovery(dict):
    """Display-only installation written before worker recovery was recorded."""


class UnmeteredReceipts(dict):
    """In-memory view for the pre-receipt-meter writer. Never read from JSON."""


def early_terminal(row):
    """The early writer ran the post-check in finally but did not emit its result."""
    require("post_audit" not in row, "mixed post-test generations")
    status = row["status"]
    if status is None:
        return row
    active = row["phase"] in ("prerequisites", "execution") or (row["phase"] == "setup" and status != "NOT_RUN")
    # A failed recheck forced FAIL unless a signal took precedence.
    post = "NOT_RUN" if not active else "UNOBSERVED" if status in ("FAIL", "INTERRUPTED") else "PASS"
    return dict(row, post_audit=post)


class UnreturnedTool(dict):
    """Display only. The early writer lost the tool event when preparation raised."""


def stopped_tool(plan, report, tests, auxiliary):
    """Before explicit availability, a raised install_aux left no tool event."""
    tools = tests["tools"]
    pending = auxiliary.keys() - {item["name"] for item in tools}
    if not pending:
        return
    name, = pending
    errors = tests["runner_errors"]
    require(name == plan["tools"][len(tools)] and (report["interruption"] or any(
        error.startswith("tool preparation error: ") or error in (
            "unexpected tool preparation interruption", "interrupted during tool preparation", "cannot publish test event")
        for error in errors)) and all(row["status"] is None or row["phase"] == "selection" and
        row["reason"] in ("runner stopped", "interrupted before case") for row in tests["cases"]),
        "unproven early tool stop")
    # Only an unavailable display row. Never infer an audit or a receipt.
    tests["tools"] = [*tools, UnreturnedTool(
        name=name, available=False, reason="tool preparation error: no return",
        installation=dict(build_id=None, missing="no verified successful installation"))]


def early_errors(report, cases, error):
    """The original journal retained only its first failure."""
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


def historical_view(run, report):
    """Adapt early single-root journals for display only, without changing either original."""
    plan, tests = run.get("tests", {}), report.get("tests", {})
    if (plan.get("schema") == 2 and "generation" not in run
            and {"confirmed_exclusions", "confirmed_labels"}.isdisjoint(tests)):
        # The first single-root v2 writer predates both summary fields.
        # Count only independently proven exclusions, never the policy total.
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
        # Before all evidence errors were recorded, a missing installation
        # raised KeyError before the reader could report a validation error.
        auxiliary = tests["auxiliary_installs"]
        if (any("installed_provenance" not in row for row in report["results"] if row["status"] != "SKIPPED")
                or any("installed_provenance" not in auxiliary.get(name, {}) for name in plan["auxiliary"])):
            return EarlyIncomplete(report)
    if (plan.get("schema") != 1 or "policy_source" in plan or "entrypoint" in run
            or any("attempted" in item for item in tests.get("cases", []))):
        return report
    auxiliary, rows = tests["auxiliary_installs"], report["results"]
    tools = tests["tools"]
    if "runner_errors" not in tests:
        # Receipt status, receipt meters and the error list arrived together.
        # A completed build must still pass every provenance and count check.
        require(all("receipt_status" not in item for item in [*rows, *auxiliary.values()])
                and {"primary_receipt", "auxiliary_receipt"}.isdisjoint(tests.get("integrity_audits", {})),
                "mixed receipt generations")
        require(all("available" not in tool for tool in tools), "mixed tool availability")
        cases = [early_terminal(row) for row in tests["cases"]]

        children = [*rows, *auxiliary.values()]
        early = all("cleanup_confirmed" not in item for item in children)
        metered = "integrity_audits" in tests
        require(metered or early, "missing audits on a later journal")
        if not metered and not any("first_denial" in case for case in cases):
            # Before first losses were logged, no individual exemption is possible.
            for case in cases:
                if case["status"] == "PASS":
                    case["first_denial"] = None
        single_count = not metered and not any("completed_builds" in item for item in children)

        if single_count and tests["runner_error"]:
            cases = [dict(row, installation=UnrecordedReference())
                     if row["status"] is None and "installation" not in row else row for row in cases]

        def result(item):
            saved = PreRecovery(item) if early and item["child_started"] else dict(item)
            if "build" in item:
                saved["receipt_status"] = "PASS"
                if single_count:
                    # The first writer sent one count only after installation returned.
                    saved["completed_builds"] = item["new_builds"]
            elif single_count and item["status"] == "PASS":
                # This writer only attached a count with a successful receipt.
                require("new_builds" not in item and item.get("runner_error"), "unproven early receipt failure")
                saved.update(new_builds=None, completed_builds=None)
            return saved

        rows = [result(item) for item in rows]
        auxiliary = {name: result(item) for name, item in auxiliary.items()}
        error = tests["runner_error"]
        tests = UnmeteredReceipts(tests, cases=cases, auxiliary_installs=auxiliary,
                                   runner_errors=early_errors(report, cases, error))
    else:
        tests = dict(tests)
        # The first metered writer could fail final validation after
        # copying an empty error list. It still set both scalar errors.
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


def check_attachment_prefix(report, attached, meter, available):
    """Each returning audit immediately attaches one primary in plan order."""
    completed = meter.get("completed", 0)
    require(type(completed) is int and 0 <= meter.get("attempts", 0) - completed <= 1,
            "invalid attachment prefix")
    order = [row["package"] for row in report["results"] if row["package"] in attached]
    installed = set(order[:completed])
    require(available.keys() & attached <= installed, "tool outside attachment prefix")
    for row in report["tests"]["cases"]:
        if row["package"] in attached:
            require(("audit" not in row["installation"]) == (row["package"] in installed),
                    "contradictory attachment history")


def check_audit_stops(tests, meters, stopped_audits, stopped_after):
    """A raised auxiliary audit always leaves a stop in the tool outcome."""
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


def check_partial_audits(plan, report, auxiliary, available):
    """Only credit audits required by the observed prefix of a stopped journal."""
    tests = report["tests"]
    if plan["schema"] == 1 and "integrity_audits" not in tests:
        # Receipt status and explicit attempts both postdate audit metering.
        if isinstance(tests, UnmeteredReceipts):
            require(all(not item["child_started"] or isinstance(item, PreRecovery)
                        for item in [*report["results"], *auxiliary.values()]), "missing installation meters")
            return
        require("generation" not in report and not any("receipt_status" in row for row in
                [*report["results"], *auxiliary.values()]) and not any("attempted" in row for row in tests["cases"]),
                "missing historical audits")
        return
    meters = tests["integrity_audits"]
    require(type(meters) is dict, "invalid audit history")
    bounds = {}
    for phase, rows in (("primary_receipt", report["results"]), ("auxiliary_receipt", auxiliary.values())):
        if isinstance(tests, UnmeteredReceipts):
            continue
        receipts = [row["receipt_status"] for row in rows if "receipt_status" in row]
        bounds[phase] = receipts.count("PASS"), len(receipts)
        if "interrupted_at" in meters.get(phase, {}):
            require("INTERRUPTED" in receipts, "missing interrupted receipt")

    targets = set(plan["targets"]) | set(plan["tools"])
    attached = {row["package"] for row in report["results"]
                if row["package"] in targets and row.get("receipt_status") == "PASS"}
    used = set(available)
    before = after = possible_before = possible_after = 0
    for row in tests["cases"]:
        # Journal.refs records attachment even for a case stopped in
        # selection. A retained receipt alone carries an incomplete audit.
        reference = row["installation"]
        if reference["build_id"] is not None and "audit" not in reference:
            used.add(row["package"])
        if row["status"] is None:
            possible_before += 1 + len(plan["tools"])
            possible_after += 1 + len(plan["tools"])
            continue
        if row["phase"] == "selection":
            continue
        used.add(row["package"])
        weight = 1 + len(row["tools"])
        possible_before += weight
        if row["phase"] != "integrity":
            before += weight
        if row["post_audit"] != "NOT_RUN":
            possible_after += weight
            if row["post_audit"] == "PASS":
                after += weight
    require(not auxiliary or used & attached & set(plan["targets"]), "missing auxiliary consumer")
    bounds["attachment"] = len(used & attached), len(attached)
    check_attachment_prefix(report, attached, meters.get("attachment", {}), available)
    bounds["auxiliary"] = len(used & auxiliary.keys()), sum(
        item.get("receipt_status") == "PASS" for item in auxiliary.values())
    # Entering an auxiliary audit is observable even without a return.
    stopped_audits = sum(tool.get("interrupted_at") == "audit" or
                         tool.get("failure") == "auxiliary installation audit failed" for tool in tests["tools"])
    bounds["before"] = before, possible_before
    bounds["after"] = after, possible_after
    stopped_after = sum(row.get("post_audit") == "INTERRUPTED" for row in tests["cases"])
    require(meters.keys() <= bounds.keys(), "unexpected audit phase")
    check_audit_stops(tests, meters, stopped_audits, stopped_after)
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


def saved_reference(item):
    return dict(build_id=item["build"][2], version=item["version"], prefix=item["prefix"])


def check_available_tool(tool, auxiliary, reference):
    source = "auxiliary" if tool["name"] in auxiliary else "primary"
    require(tool["reason"] == f"verified {source} installation" and "interrupted_at" not in tool
            and "failure" not in tool and (tool["receipt"] == reference
            if source == "auxiliary" else "receipt" not in tool), "invalid available tool evidence")
    return source


def check_tool_receipt(tool, auxiliary):
    # An audit can stop after the receipt but before the tool is available.
    item = auxiliary.get(tool["name"])
    if "receipt" in tool:
        require(item is not None and item.get("receipt_status") == "PASS"
                and tool["receipt"] == saved_reference(item), "wrong auxiliary receipt")
    if "interrupted_at" in tool:
        require(item is not None and not tool["available"] and (
            tool["interrupted_at"] == "receipt" and item.get("receipt_status") == "INTERRUPTED"
            or tool["interrupted_at"] == "audit" and "receipt" in tool), "wrong auxiliary interruption")
    if tool.get("failure") == "auxiliary installation audit failed":
        require("receipt" in tool, "missing audited receipt")
    if tool.get("failure") == "auxiliary worker cleanup unconfirmed":
        require(item is not None and item.get("cleanup_confirmed") is False, "wrong auxiliary cleanup")
    if item is not None and tool["reason"] == "tool preparation interrupted":
        # A signal caught by stop.check() after attempt has already copied
        # the receipt outcome. An event close error has a different reason.
        if item.get("receipt_status") == "PASS":
            require("receipt" in tool, "missing retained auxiliary receipt")
        if item.get("receipt_status") == "INTERRUPTED":
            require(tool.get("interrupted_at") == "receipt", "missing auxiliary receipt interruption")
    if item is not None and item.get("runner_error"):
        require(not tool["available"], "available tool after auxiliary error")
    if not tool["available"]:
        require(tool["installation"] == {"build_id": None, "missing": "no verified successful installation"}
                and {"source", "patches"}.isdisjoint(tool), "unavailable tool has installation inputs")


def preparation_stopped(report):
    """Propagate stops across the primary, attachment, tool and case loops."""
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
    # A command error can also arise during attachment or *after* all
    # tests. Only the former prevents preparation and case execution.
    if "stopped during installation" in tests["runner_errors"]:
        require(not tests["tools"], "tools after attachment stop")
        return True
    halted = False
    for tool in tests["tools"]:
        require(not halted, "tool after preparation stop")
        item = tests["auxiliary_installs"].get(tool["name"], {})
        require(type(tool["reason"]) is str, "missing tool preparation outcome")
        halted = bool(item.get("runner_error") or item.get("receipt_status") == "INTERRUPTED"
                      or item.get("status") in ("RUNNING", "INTERRUPTED") or "failure" in tool
                      or tool["reason"] == "tool preparation interrupted"
                      or tool["reason"].startswith("tool preparation error: "))
    return halted


def journal_tools(report):
    """Bind recorded case tools only to a known generation of the contract."""
    registry = report.get("registry")
    if registry is None or registry == identity_hash(CASES):
        # Single roots and the original case-only digest used this fixed map.
        return {"meson-ninja": ("ninja",)}
    if type(registry) is dict and identity_hash(registry) == identity_hash(registry_identity()):
        return {name: fixture.tools for name, fixture in FIXTURES.items() if fixture.tools}
    return None


def check_case_transitions(report, available, helpers):
    """Validate case states and references even when the whole run stopped."""
    tests = report["tests"]
    errors = tests["runner_errors"]
    primary = {row["package"]: row for row in report["results"]}
    references = {}
    required = journal_tools(report)
    halted = preparation_stopped(report)
    for row in tests["cases"]:
        name, ref, status = row["package"], row["installation"], row["status"]
        if isinstance(ref, UnrecordedReference):
            require(status is None and isinstance(tests, UnmeteredReceipts), "unexpected missing reference")
            continue
        item = primary[name]
        require(type(ref) is dict and ref == references.setdefault(name, ref), "inconsistent journal references")
        if item.get("receipt_status") == "PASS":
            expected = saved_reference(item)
            require(ref == expected or (ref == dict(expected, audit="recheck incomplete")
                    and (errors or report["interruption"])), "wrong retained receipt")
        else:
            missing = ("installation passed without a verified receipt" if item["status"] == "PASS"
                       else "no verified successful installation")
            require(ref == dict(build_id=None, missing=missing), "unexpected case installation")
        if status is None:
            continue
        phase, post = row["phase"], row["post_audit"]
        if halted:
            require(phase == "selection" and row["reason"] in ("runner stopped", "interrupted before case"),
                    "case after failed audit or cleanup")
        # Ordinary mismatches do not stop dispatch. These failures set
        # Journal.error or a latched signal before the next selection.
        halted = halted or not row["cleanup"] or post in ("FAIL", "INTERRUPTED") or status == "INTERRUPTED"
        require(phase in ("selection", "integrity", "authorization", "setup", "prerequisites", "execution")
                and (post in ("NOT_RUN", "PASS", "FAIL", "INTERRUPTED") or (
                    isinstance(tests, UnmeteredReceipts) and post == "UNOBSERVED" and status in ("FAIL", "INTERRUPTED")))
                and (status == "PASS" or type(row["reason"]) is str and row["reason"]),
                "invalid terminal outcome")
        if tests["schema"] == 2:
            require(row["log"] == "tests/{package}/{id}.log".format(**row), "wrong historical log")
        if post == "NOT_RUN":
            require(status == "NOT_RUN" and phase not in ("prerequisites", "execution")
                    and row["cleanup"] is True, "unexpected inactive case")
        else:
            require(phase in ("setup", "prerequisites", "execution"), "unexpected post-test audit")
        if phase == "setup":
            require(status != "UNAVAILABLE" and (status != "FAIL" or errors), "unproven setup failure")
        if status == "UNAVAILABLE":
            require(row["cleanup"] is True and post == "PASS", "unconfirmed unavailable case")
        if post == "INTERRUPTED":
            require(status == "INTERRUPTED" and report["interruption"] or
                    status == "FAIL" and "unexpected post-test audit interruption" in errors,
                    "unproven audit interruption")
        if post == "FAIL":
            require(status in ("FAIL", "INTERRUPTED") and "post-test integrity check failed" in errors,
                    "unproven audit failure")
        require(status != "INTERRUPTED" or report["interruption"], "unexpected case interruption")
        require(row["cleanup"] or "unconfirmed case cleanup" in errors, "missing cleanup failure")
        if phase != "selection":
            require(ref["build_id"] is not None and "audit" not in ref, "unattached case")
        require(type(row["tools"]) is dict, "invalid case tools")
        if required is not None:
            require(row["tools"].keys() == set(required.get(row["fixture"], ())), "wrong historical case tools")
        for tool, reference in row["tools"].items():
            require(tool in helpers, "unknown case tool")
            expected = available.get(tool, {"build_id": None, "missing": "no verified successful installation"})
            require(reference == expected and (phase == "selection" or tool in available), "wrong case tool")


def check_denial_targets(loss, grants):
    """Only a failed host lookup can leave the current map entirely absent."""
    initial = {grant[0]: grant[1] for grant in grants}
    current = loss["current"]
    require(initial and len(initial) == len(grants) and loss["initial"] == initial
            and type(current) is dict and (current.keys() == initial.keys()
            or not current and loss["reason"] == "dedicated host permission lost"),
            "wrong denial scopes")
    require(all(value is None or type(value) is str and (
        not value or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}", value))
        for value in current.values()), "invalid public denial targets")


def check_denial_reason(row, tests):
    # Selection retains the public diagnostic. Denied raised during
    # authorization or use passes through the runner's header redaction.
    reason, loss = row["reason"], row["first_denial"]
    if (reason in ("dedicated host permission lost", "equipment changed", "authorization expired",
                   "expired authorization or test budget")
            or isinstance(reason, str) and reason.startswith("missing or changed authorization: ")):
        require(type(loss) is dict and type(loss["reason"]) is str and (reason == loss["reason"] or (
            reason == "missing or changed authorization: [redacted]"
            and loss["reason"].startswith("missing or changed authorization: "))), "missing denial observation")
    if loss is None and row["phase"] == "authorization":
        require(reason == "interrupted" or tests["runner_errors"], "unexplained authorization stop")


def check_compact_loss(report, row, primary, loss):
    reason = row["reason"]
    # Early journals predate public target maps. Never grant an exemption from these fields.
    require(loss["phase"] in ("planning", "installation", "preparation", "authorization", "use")
            and type(loss["checked"]) in (int, float) and math.isfinite(loss["checked"]) and loss["checked"] > 0
            and type(loss["reason"]) is str and loss["reason"] and row["status"] != "PASS"
            and (row["phase"] == "selection" and (reason == loss["reason"]
                 or legacy_selection_stop(report, row, primary[row["package"]]))
                 or row["phase"] == "authorization" and loss["phase"] == "authorization"
                 or row["phase"] in ("prerequisites", "execution") and loss["phase"] == "use"),
            "invalid early denial")


def check_denial_observations(run, report):
    """A terminal always retains the first loss, even if another failure took precedence."""
    plan = run["tests"]
    primary = {item["package"]: item for item in report["results"]}
    stopped = None
    legacy = plan["schema"] == 1
    # Some early v1 writers recorded neither attempts nor first losses.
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
        label = row["package"] + "/" + row["id"]
        if (isinstance(report["tests"], UnmeteredReceipts) and "integrity_audits" not in report["tests"]
                and "first_denial" not in row):
            continue
        check_denial_reason(row, report["tests"])
        loss = row["first_denial"]
        if (isinstance(report["tests"], UnmeteredReceipts) and type(loss) is dict
                and loss.keys() == {"phase", "checked", "reason"}):
            check_compact_loss(report, row, primary, loss)
            continue
        if legacy and loss is not None and loss["phase"] == "planning":
            check_denial_targets(loss, entry[4])
            # Individual v1 exemptions have their own stricter comparison.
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
            require(type(loss) is dict and loss.keys() == {"phase", "policy", "checked", "reason", "initial", "current"}
                    and loss["phase"] in ("installation", "preparation", "authorization", "use")
                    and loss["policy"] == plan["policy"] and type(loss["checked"]) is float
                    and math.isfinite(loss["checked"]) and loss["checked"] > 0
                    and (legacy or loss["checked"] >= run["planning"]["checked"])
                    and type(loss["reason"]) is str and loss["reason"]
                    and loss["initial"] == {grant[0]: grant[1] for grant in entry[4]}
                    and type(loss["current"]) is dict, "invalid later denial")
            check_denial_targets(loss, entry[4])
            # An earlier check can block a pending case, including during
            # another case. It cannot then enter setup or execution.
            if row["phase"] == "selection":
                require(legacy_selection_stop(report, row, primary[row["package"]]) or reason == loss["reason"],
                        "wrong saved denial reason")
            else:
                require((row["phase"] == "authorization" and loss["phase"] == "authorization")
                        or (row["phase"] in ("prerequisites", "execution") and loss["phase"] == "use"),
                        "case entered after authorization loss")
        elif row["phase"] == "selection" and not legacy_selection_stop(report, row, primary[row["package"]]):
            require(reason == "required managed tool not installed" and any(
                ref.get("build_id") is None for ref in row["tools"].values()), "unexplained selection stop")


def check_complete_denials(run, report):
    """A focused v2 denial can fail the policy despite complete evidence."""
    plan, tests = run["tests"], report["tests"]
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


def check_saved_receipts(run, report):
    """Check every observed pass, including a prefix of a stopped run."""
    plan, tests = run["tests"], report["tests"]
    # Evidence success, independently of the policy result.
    success = report["status"] == "PASS"
    check_denial_observations(run, report)
    if plan["schema"] == 2 and "evidence_error" not in tests and not isinstance(report, EarlyIncomplete):
        check_complete_denials(run, report)
        success = True
    auxiliary = tests["auxiliary_installs"]
    tools = tests["tools"]
    require(type(tools) is list and [tool["name"] for tool in tools] == plan["tools"][:len(tools)],
            "unexpected historical tools")
    if len(tools) < len(plan["tools"]):
        # Preparation can stop early, but no case can then leave the
        # runner-stop or interruption branch at the start of selection.
        require((tests["runner_error"] or report["interruption"]) and all(
            row["status"] is None or row["phase"] == "selection"
            and row["reason"] in ("runner stopped", "interrupted before case")
            for row in tests["cases"]), "missing tool preparation")
    helpers = set(plan["tools"])
    primary = {item["package"] for item in run["planned_builds"]}
    if success:
        require(set(auxiliary) == set(plan["auxiliary"]) and len(tools) == len(helpers),
                "missing historical tools")
        if plan["schema"] == 2:
            installations(run, report, primary, helpers)
            attached = len((set(plan["targets"]) | helpers) & primary)
            check_audits(tests, len(primary), attached, None, None, historical=True)

    installed = {item["package"]: item for item in [*report["results"], *auxiliary.values()]
                 if item.get("receipt_status") == "PASS"}
    available = {}
    for tool in tools:
        name = tool["name"]
        require(type(tool["available"]) is bool and (tool["available"] or not success),
                "inconsistent tool availability")
        check_tool_receipt(tool, auxiliary)
        if "failure" in tool:
            require(not tool["available"] and name in auxiliary and tool["failure"] in tests["runner_errors"]
                    and tool["reason"] == tool["failure"], "unproven auxiliary failure")
        if tool.get("interrupted_at") == "audit":
            require(tool["reason"] == "tool preparation interrupted" and (report["interruption"]
                    or "unexpected tool preparation interruption" in tests["runner_errors"]),
                    "unproven auxiliary interruption")
        if not tool["available"]:
            continue
        item = installed[name]
        reference = saved_reference(item)
        require(tool["installation"] == reference and tool.get("failure") is None, "invalid historical tool")
        source = check_available_tool(tool, auxiliary, reference)
        if plan["schema"] == 1:
            tool_input_digest(tool)  # Earlier receipts have no independent digest.
        if plan["schema"] == 2:
            check_tool_inputs(tool, item)
            require(plan["provisioning"][name] == source, "invalid tool provenance")
        available[name] = reference
    check_case_transitions(report, available, helpers)
    referenced = set()
    for row in tests["cases"]:
        if not success and row["status"] != "PASS":
            continue
        check_saved_installation(row, installed[row["package"]])
        require(type(row["tools"]) is dict and row["tools"].keys() <= available.keys()
                and all(ref == available[name] for name, ref in row["tools"].items()),
                "contradictory historical references")
        referenced.update(row["tools"])
    require(not success or referenced == helpers, "missing historical tool references")
    if not success or plan["schema"] == 1:
        check_partial_audits(plan, report, auxiliary, available)


def check_report_activity(run, report):
    """Do not use a damaged start flag to waive a worker recovery check."""
    stopped = stopped_children(run, report)
    if report["status"] != "PASS":
        if "tests" not in run:
            check_install_totals(run, report)
            history_level(run, report)
            return
        # Genuine unresolved rows can explain a failure, but cannot attest
        # cleanup. Missing rows cannot even establish the reported counts.
        history_resolved(run, report)
        saved_exclusions(run, report)
        tests = report["tests"]
        if tests["schema"] == 1:
            require({"policy_result", "full_acceptance", "confirmed_exclusions",
                     "confirmed_labels", "run_fingerprint"}.isdisjoint(tests), "mixed v1 results")
        else:
            excluded = historical_exclusions(run)
            if failed_selection(report):
                # A failed plan check can precede discovery of the exclusions.
                excluded = set()
            expected = verdicts(run, tests["passed"], excluded, False, historical=True)
            require(identity_hash({key: tests[key] for key in expected}) == identity_hash(expected),
                    "inconsistent historical failure verdicts")
        return
    require(not stopped and history_resolved(run, report), "unresolved successful report")
    auxiliary = report.get("tests", {}).get("auxiliary_installs", {})
    require(report["reason"] is None and report["runner_error"] is None and all(
        row.get("runner_error") is None and (row["status"] == "SKIPPED" or
        (row["status"] == "PASS" and (isinstance(row, PreRecovery) or row["cleanup_confirmed"] is True)
         and (row.get("receipt_status") == "PASS" or implicit_receipt(run, row))))
        for row in [*report["results"], *auxiliary.values()]), "inconsistent successful installations")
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
    require(tests["success"] is (not confirmed) and tests.get("runner_errors", []) == []
            and "evidence_error" not in tests, "contradictory test success")
    if tests["schema"] == 1:
        # A v1 local denial could pass an independent reread, but the
        # original command required every case to have passed.
        require(tests["success"] and {"policy_result", "full_acceptance", "confirmed_exclusions",
                "confirmed_labels", "run_fingerprint"}.isdisjoint(tests), "invalid v1 success")
    else:
        require(confirmed == historical_exclusions(run), "missing initial exclusions")
        expected = verdicts(run, tests["passed"], confirmed, True, historical=True)
        require(expected["policy_result"]["status"] == "PASS"
                and all(identity_hash(tests[key]) == identity_hash(value) for key, value in expected.items()),
                "inconsistent historical verdicts")


def terminal_results(run, plan, tests, planned, helpers, builds, receipts, local, denied):
    run_id = run["run_id"]
    require(isinstance(tests["cases"], list) and isinstance(tests["tools"], list)
            and isinstance(tests["auxiliary_installs"], dict)
            and set(tests["auxiliary_installs"]) == set(plan["auxiliary"]),
            "summary.tests: invalid cases, tools or auxiliary installations")
    available = set()
    for item in tests["tools"]:
        name = item["name"]
        require(name in helpers and name not in available and item["available"] is True
                and item["installation"] == builds[name] and item.get("failure") is None, "summary.tests.tools")
        source = check_available_tool(item, tests["auxiliary_installs"], builds[name])
        if tests["schema"] == 1:
            tool_input_digest(item)
        if tests["schema"] == 2:
            check_tool_inputs(item, receipts[name])
            require(plan["provisioning"][name] == source, "Invalid tool evidence")
        available.add(name)
    require(available == helpers, "Incomplete tool records")
    # Older runs omit the boolean everywhere. A single new row commits the
    # entire report to explicit evidence, independent of installation counts.
    has_attempts = tests["schema"] == 2 or any("attempted" in row for row in tests["cases"])
    passed, omitted = set(), set()
    for row in tests["cases"]:
        label = row["package"] + "/" + row["id"]
        require(label in planned and label not in passed and label not in omitted, "Unknown or duplicate terminal case")
        fixture = planned[label]
        require(row.get("runner_error") is None, "Contradictory terminal error")
        require(row["event"] == "terminal" and integer(row["schema"], 1) and row["run_id"] == run_id
                and row["fixture"] == fixture and row["level"] == FIXTURES[fixture].minimum
                and row["cleanup"] is True and row["installation"] == builds[row["package"]]
                and row["tools"] == {name: builds[name] for name in FIXTURES[fixture].tools},
                f"summary.tests.{label}: terminal identity, installation, tools or cleanup")
        if tests["schema"] == 2:
            require(row["log"] == f"tests/{label}.log" and row["expected"] == list(FIXTURES[fixture].checks),
                    "Inconsistent terminal evidence")
        if has_attempts:
            require(row.get("attempted") is (label in local), f"summary.tests.{label}: inconsistent attempt")
        if label in local:
            require(row["status"] == "PASS" and row["phase"] == "execution" and row["post_audit"] == "PASS"
                    and row["reason"] is None and row["first_denial"] is None, f"summary.tests.{label}: incomplete pass")
            passed.add(label)
        else:
            check_exclusion(run, label, row)
            omitted.add(label)
    require([row["package"] + "/" + row["id"] for row in tests["cases"]] == list(planned),
            "Terminal case order changed")
    require(passed == local and omitted == denied, "Incomplete terminal results")
    return passed, omitted


def check_audits(tests, primary, attached, planned, passed, *, historical=False):
    if historical:
        case_audits = sum(1 + len(row["tools"]) for row in tests["cases"] if row["status"] == "PASS")
    else:
        case_audits = sum(1 + len(FIXTURES[planned[label]].tools) for label in passed)
    expected_audits = dict(primary_receipt=primary, attachment=attached, before=case_audits, after=case_audits)
    if tests["auxiliary_installs"]:
        expected_audits.update(auxiliary_receipt=len(tests["auxiliary_installs"]),
                               auxiliary=len(tests["auxiliary_installs"]))
    audits = tests["integrity_audits"]
    require(audits.keys() == expected_audits.keys(), "summary.tests.integrity_audits: unexpected phases")
    for phase, expected_count in expected_audits.items():
        meter = audits[phase]
        require(all(type(meter[k]) is int and meter[k] >= 0 for k in ("elapsed_ns", "hashed_bytes"))
                and integer(meter["attempts"], expected_count) and integer(meter["completed"], expected_count)
                and "interrupted_at" not in meter, f"summary.tests.integrity_audits.{phase}: incomplete")


def full_request(names):
    return not names or set(names) == PACKAGES


def check_planning(run, report=None):
    observation = run["planning"]
    plan = run["tests"]
    require(isinstance(observation, dict) and observation.keys() == {"checked", "start"}
            and (report is None or identity_hash(observation) == identity_hash(report["planning"])),
            "Invalid planning observation")
    checked, start = observation["checked"], observation["start"]
    require(type(checked) is float and type(start) is float and math.isfinite(checked) and math.isfinite(start)
            and 0 < checked <= start < plan["expires"], "Invalid planning time")
    require(datetime.fromtimestamp(start, timezone.utc).isoformat(timespec="milliseconds") == run["started_at"],
            "Inconsistent run start")
    require(isinstance(plan["denials"], dict) and all(
        isinstance(loss, dict) and loss.keys() == {"reason", "phase", "policy", "initial", "current"}
        for loss in plan["denials"].values()), "Invalid planning denial fields")


class VerifiedPlan(NamedTuple):
    planned: dict
    helpers: set
    denied: set
    excluded: set


def check_label_paths(value, *, allow_summary=False, depth=0):
    """Only the immediate tests object of a v2 acceptance summary may own the key."""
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


def check_run_binding(run, tests):
    """Bind a schema 2 acceptance summary to the entire original run."""
    require(tests["run_fingerprint"] == identity_hash(run), "Run identity mismatch")


def verify_identity(run, report):
    """Check the saved pair without consulting today's fixture registry."""
    plan, tests = run["tests"], report["tests"]
    version = plan["schema"]
    require(integer(run["schema"], 1) and integer(report["schema"], 1)
            and type(version) is int and version in (1, 2) and integer(tests["schema"], version),
            "Unknown or inconsistent report schema")
    require(plan["level"] == tests["level"] == "acceptance", "Expected acceptance evidence")
    require(all("confirmed_labels" not in owner for owner in (run, report, plan))
            and (version == 2 or "confirmed_labels" not in tests), "Misplaced confirmed labels")
    check_label_paths(run)
    check_label_paths(report, allow_summary=version == 2)
    fields = {"verification_mode", "smoke_sha256"}
    if fields.intersection(run) or fields.intersection(report):
        require(version == 2 and run["kind"] == "verify"
                and run["verification_mode"] == report["verification_mode"] == "with_smoke"
                and matches(ID, run["smoke_sha256"]) and run["smoke_sha256"] == report["smoke_sha256"],
                "Mixed integrated verification inputs")
    layout = {"kind", "generation", "registry"}
    if layout.intersection(run) or layout.intersection(report):
        check_registry(run, report)
        require(version == 2 and run["kind"] in ("build", "verify")
                and re.fullmatch("[0-9a-f]{32}", run["generation"])
                and all(run[key] == report[key] for key in layout), "Inconsistent developer run")
        if run["kind"] == "verify":
            require(run["requested_names"] == [] and plan["policy"] == LOCAL_ID, "Wrong verification scope")
    require(copied_inputs(run, report), "Inconsistent copied inputs")
    for key in ("python", "started_at", "source_revision", "available_bytes", "run_id", "source_fingerprint",
                "execution_fingerprint", "host", "planned_builds", "requested_names", "policy_exclusions", "options"):
        require(identity_hash(run[key]) == identity_hash(report[key]), f"summary.{key}: differs from run.json")
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}", run["run_id"])
            and matches(ID, run["source_fingerprint"]), "Invalid run_id or source_fingerprint")
    digest = saved_digest(run, report)
    require(run["execution_fingerprint"] == digest, "execution_fingerprint: plan mismatch")
    if version == 1:
        require({"planning", "entrypoint"}.isdisjoint(run) and {"planning", "entrypoint"}.isdisjoint(report),
                "Mixed planning evidence")
    if version == 2:
        check_planning(run, report)
        require(run["entrypoint"] == report["entrypoint"], "Inconsistent entry point")
        check_run_binding(run, tests)
        started = datetime.fromisoformat(run["started_at"])
        require(started.tzinfo is not None and 0 < started.timestamp() < plan["expires"],
                "Policy expired at start")


def verify_plan(run, report):
    verify_identity(run, report)
    if "generation" in run:
        require(identity_hash(run["registry"]) == identity_hash(registry_identity())
                or run["registry"] == identity_hash(CASES), "Different case registry")
    return selection_scope(run)


def selection_scope(run):
    plan = run["tests"]
    version = plan["schema"]
    require(type(plan["uid"]) is int and plan["uid"] > 0 and matches(ID, plan["equipment_digest"])
            and plan["policy_source"] in ("user", "system"), "run.tests: invalid policy metadata")
    require(type(plan["expires"]) is int and 0 < plan["expires"] < 2**63, "Invalid expiry")
    names = run["requested_names"]
    require(isinstance(names, list) and len(names) == len(set(names)), "Duplicate or invalid targets")
    targets = set(names) if names else PACKAGES
    require(targets <= PACKAGES and isinstance(plan["targets"], list)
            and set(plan["targets"]) == targets and len(plan["targets"]) == len(targets),
            "Incomplete test targets")
    labels = {label for label in CASES if label.split("/")[0] in targets}
    require(len(PACKAGES) == 26 and len(CASES) == 65 and len(FUNCTIONAL) == 27, "Unexpected catalog")
    profile = plan["policy"]
    known = profile in (LOCAL_ID, LOCAL_MIRROR_ID, ALL_ID)
    if known:
        require(run["host"]["os"] == "Linux" and run["host"]["arch"] in ("x86_64", "arm64"),
                "Invalid Linux profile host")
    allowed = set(CASES) - exclusions(profile)
    denied = labels & exclusions(profile)
    if version == 2:
        if known:
            expected = {label: {scope: (target, True, plan["expires"])
                                for scope, target in case_scopes(label).items()} for label in allowed}
            require(plan["authority_digest"] == identity_hash(expected), "Unexpected policy authority")
        require(plan["denials"].keys() == denied, "Unexpected planning denials")
    planned, helpers = planned_cases(plan, allowed if known else None, labels)
    # A focused denial is valid evidence, but the case remains required.
    excluded = denied if full_request(names) else set()
    return VerifiedPlan(planned, helpers, denied, excluded)


def verify_evidence(run, report, scope):
    """Validate observed coverage without consulting the saved verdict."""
    plan, tests = run["tests"], report["tests"]
    planned, helpers, denied, excluded = scope
    local = set(planned) - denied
    packages = {row["package"] for row in run["planned_builds"]}
    targets = set(plan["targets"])
    require(targets <= packages and plan["auxiliary"] == [name for name in plan["tools"] if name not in packages],
            "Invalid primary or auxiliary installations")
    if full_request(run["requested_names"]):
        require(packages == PACKAGES and plan["auxiliary"] == [], "Incomplete full installation")
    builds = installations(run, report, packages, helpers)
    require(list(builds) == [row["package"] for row in run["planned_builds"]]
            and plan["targets"] == [name for name in builds if name in targets],
            "Installation or target order changed")
    receipts = {row["package"]: row for row in report["results"]}
    for name in plan["auxiliary"]:
        row = tests["auxiliary_installs"][name]
        check_installation(run, row, name, helpers)
        check_build_phase(row)
        check_saved_counts(run, row, True)
        receipts[name] = row
        # The auxiliary store has its own HOME beneath the same run.
        build = row["build"]
        root = Path(next(iter(builds.values()))["prefix"]).parents[5]
        store = root / ("auxiliary-" + name) / "home/.local/kervlo/packages"
        prefix = store / name / (row["version"] + "-" + build[2])
        require(row["package"] == name and build[:2] == [name, row["version"]] and matches(ID, build[2])
                and row["installed_provenance"]["build_id"] == build[2] and row["prefix"] == str(prefix)
                and row["status"] == row["receipt_status"] == "PASS" and row["cleanup_confirmed"] is True
                and row["child_started"] is True and integer(row["exit_code"], 0)
                and row["completion"] == "normal_exit" and row.get("runner_error") is None
                and type(row["new_builds"]) is int and row["new_builds"] > 0
                and integer(row["completed_builds"], row["new_builds"]),
                "Invalid auxiliary receipt")
        builds[name] = dict(build_id=build[2], version=row["version"], prefix=row["prefix"])
    require(report["runner_error"] is None and tests["runner_error"] is None and tests["runner_errors"] == []
            and report["interruption"] is None, "Runner error or interruption")
    passed, omitted = terminal_results(run, plan, tests, planned, helpers, builds, receipts, local, denied)
    if plan["schema"] == 2:
        if "confirmed_labels" in tests:
            require(tests["confirmed_labels"] == sorted(omitted & excluded), "Incorrect confirmed labels")
        require(integer(tests["confirmed_exclusions"], len(omitted & excluded)), "Inconsistent confirmed exclusions")
    check_audits(tests, len(packages), len((targets | helpers) & packages), planned, passed)
    require(tests["success"] is (not omitted) and integer(tests["passed"], len(passed))
            and integer(tests["planned"], len(planned)), "Unexpected aggregate result")
    require(isinstance(tests["counts"], dict) and set(tests["counts"]) == {"functional", "acceptance"},
            "Unexpected test count levels")
    for level, labels in (("functional", FUNCTIONAL & planned.keys()), ("acceptance", planned.keys() - FUNCTIONAL)):
        check_counts(tests["counts"][level], dict(planned=len(labels), PASS=len(labels & passed),
                     NOT_RUN=len(labels & omitted), FAIL=0, UNAVAILABLE=0, INTERRUPTED=0, unresolved=0),
                     f"summary.tests.counts.{level}")
    return verdicts(run, len(passed), excluded, True)


def verdicts(run, passed, excluded, valid, *, historical=False):
    names = run["requested_names"]
    if historical:
        # The saved scope and row order were validated by saved_exclusions.
        full = not names or len(names) == 26
        total = len(run["tests"]["cases"])
        if not valid:
            # A rejected plan still reports the frozen policy denominator,
            # even when disabled packages or extra declarations change the rows.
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

def standard_plan(run, packages):
    """Check the live selection before any install using the saved-plan validator."""
    plan = run["tests"]
    require(run["requested_names"] == [] and plan["policy"] == LOCAL_ID and plan["schema"] == 2
            and plan["targets"] == list(packages) and set(packages) == PACKAGES
            and not run["policy_exclusions"] and not plan["auxiliary"], "Expected the full local plan")
    require(plan["level"] == "acceptance" and integer(plan["schema"], 2), "Wrong verification level")
    scope = selection_scope(run)
    ordered = [name + "/" + case["id"] for level in ("functional", "acceptance")
               for name, package in packages.items() for case in package["tests"] if case["level"] == level]
    require(list(scope.planned) == ordered, "Unexpected case order")
    for label in scope.denied:
        require(plan["denials"][label] == dict(reason="missing or changed authorization: case",
                phase="planning", policy=LOCAL_ID, initial=dict.fromkeys(case_scopes(label), ""),
                current=dict.fromkeys(case_scopes(label))), "Unexpected initial denial")
