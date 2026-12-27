# Shared engine integration evidence

## Scope and reproduction

All rows below refer to implementation and checks commit f55f31fd0e14bff9fd001d8e9cb0e8740407e625, tree f1b4e47efc8f189e3e07ac4b8511fbb9f65943ed. Resolve the report-bearing revision and its tree with `git log -1 --format='%H %T'`. Only documentation follows the reviewed implementation. See the [source matrix](n01-baseline.md) for the base and platform deltas. Reviewed #10 (open, zero comments), #9 and its English design, especially comments 8127428478, 8127430973, 8127431521, 8127432127 and 8127432602.

This report is the static review log for every row. Local checker host Linux x86_64, Python 3.12.14, ShellCheck 0.11.0. Source targets throughout are macOS arm64/x86_64 and glibc Linux arm64/x86_64. No target executed. Commands from the checkout root follow.

```bash
set -e
scripts=()
while IFS= read -r -d '' path; do
  case "$path" in *.sh|bin/kervlo) scripts+=("$path") ;; esac
done < <(git ls-files -z)
for path in "${scripts[@]}"; do /bin/bash -n "$path" || exit 1; done
printf 'Bash syntax checked %s scripts.\n' "${#scripts[@]}"
shellcheck -x "${scripts[@]}"
python3 -I -S -B - <<'PY'
import ast, pathlib, subprocess
paths = subprocess.check_output(["git","ls-files","-z","--","*.py"]).split(b"\0")
for name in filter(None, paths):
    path = pathlib.Path(name.decode())
    ast.parse(path.read_bytes(), filename=str(path), feature_version=(3,9))
    print(path)
PY
python3 -I -S -B checks/n01.py
git diff --check
git diff --cached --check
git diff --check codex/9-declarative-recipes HEAD
git status --short
```

Local results PASS for 28 Bash syntax and lint inputs, 15 Python parses, 14 product module declaration checks, 16 tracked engine files, graph counts 26/10/17/30/2, source order assertions and whitespace. The source checker compares literal declarations and syntax locations. It cannot prove control flow, path safety under races, real tool suitability or successful execution. CI NOT_RUN. The workflow retains main-only push and PR filters, with a source-only assertion added. No hosted run is inferred on the integration base.

## Interfaces and checklist in issue order

1. Compare [the pinned worker and recipes](n01-baseline.md) before #14. Keep the Repo signature procedure and all source pins. #12 owns Python 3.11, both entry points and CI grammar.
2. Use store.store_snapshot and Store.locked. [Operator recovery](usage.md#storage-and-build-identity) requires a separate HOME. No repair of rejected roots.
3. Store._read_installation validates 2/4. Builder.resolve takes runtime closures on reuse, preflight checks pending nodes before execute. Verification, selection and removal use exact references. AC22, AC26, AC33, AC34.
4. #12 supplies the effective platform-specific engine.Recipe to engine.plan, including normalized ordered arguments and declared build/runtime/host tuples. For example, use ("--with-libz-prefix", DependencyPrefix("zlib")) for one runtime prefix option. Use an empty generator for default CMake Make. Pass only static platform values. A plan contains references and a host selection rule. Builder.plan_build binds host values, then BuildIdentity.capture stores an immutable payload. BuildContext binds absolute paths, dependencies, resources and environment. AC05, AC11, AC24.
5. source.engine_digests walks bin, lib and optional fixtures. Place executable data under those roots, outside excluded caches, docs and editor schemas. build_test.source_inputs adds the whole current catalog plus planned patches. execution_digest adds request, ordering, exclusions, options and selected tests when supplied. AC25.
6. #11 uses Profile requirements, options, policy and stage plans, StageToolchain, adapters.commands and Builder.run_stage. Provide the actual LLVM stage options, private compiler setup, artifact checks and independent audit selection before removing the direct execution guard. #13 calls test_contracts.test_plan with declarations and initial grants, verifies exact installations, case directories and helper executables before TestContext.bind, and supplies fresh grants, clock and remaining budget. Only the isolated compression example registers two demonstration contracts. Production fixtures, outcome implementations and the runner remain open. #12 must validate fixture declarations at both levels. AC08, AC10, AC12, AC13, AC14.
7. Use ResourcePolicy with resources.parallelism. CLI or environment limits retain source labels. Builder detects CPU limits again for each stage. The collector uses stage paths and bounded descriptor traversal. AC16, AC17, AC20.

## Acceptance ledger

PASS describes the stated S observation only. FAIL denotes a contradicted expectation, NOT_RUN an unexecuted check, UNAVAILABLE an inaccessible prerequisite, INTERRUPTED a stopped check and N/A an inapplicable method. F belongs to #15 for all 16 applicable rows and N to #16 for 11. Every applicable runtime condition remains NOT_RUN. Follow-up numbers below identify implementation owners before acceptance. No product, release or merge approval.

| AC | Expected and observed by source review | S | F | N | Limit and follow-up |
|---|---|---|---|---|---|
| AC05 | Direct prefixes only. engine.plan checks declared role and adapters.resolve confines references. commands emits distinct libssl/libz and three ncurses arguments. | PASS | NOT_RUN | NOT_RUN | #12 must map source fields, #14 compare generated arguments. |
| AC08 | Scoped flags and searches. Builder.environment starts a new map, build adds PIC once and checks .pc bytes. cmake_options and commands retain semicolons. | PASS | NOT_RUN | NOT_RUN | #11 still owns stage-specific LLVM environments. Check installed metadata and tmux in native runs. |
| AC10 | Seven combinations in ADAPTERS and commands. Make installation uses DESTDIR, Meson uses nofallback and no-rebuild, bootstrap and files use fixed operations. | PASS | NOT_RUN | NOT_RUN | Existing LLVM worker selects Ninja. #11 and #14 must compare actual invocations and artifacts. |
| AC11 | Static and resolved inputs separate. Recipe freezes nested declarations, plan validates ordered stages, BuildIdentity.record returns a fresh decoded copy. | PASS | NOT_RUN | N/A | #12 supplies effective declarations. Exercise mutation attempts in isolation. |
| AC12 | Closed profiles and fixtures. plan checks native, source and LLVM combination. test_plan rejects unknown combinations and missing levels. | PASS | NOT_RUN | N/A | Only the registration interface and compression example reviewed. One-file TOML exercise awaits #12 and #13. |
| AC13 | One command provider. doctor and preflight call requirements, providers rejects distinct origins before work. Managed binaries checked on reuse and binding. | PASS | NOT_RUN | NOT_RUN | Pending tool artifacts only exist after their build. Verify actual GNU, interpreter, Rust and managed selections. |
| AC14 | Earlier stages only. validate_stages checks overlap and forward references. Builder.build records completion after run_stage and checks the image before proceeding. | PASS | NOT_RUN | NOT_RUN | Three-stage layout is a contract. Current LLVM runs inside one trusted worker until #11. |
| AC16 | CLI then environment then CPU. job_count bounds 1–1024, job_overrides selects sources, parallelism handles applicability and detect_resources samples limits. | PASS | NOT_RUN | N/A | Exercise affinity, cgroups and precedence in #15. |
| AC17 | LLVM policy selects independent pools. Source trace for explicit 8 and 2 retains 8, 2, nested 1. Both defaults 1. Only worker environment gets nested limit. | PASS | NOT_RUN | NOT_RUN | #11 must preserve current LLVM shell scope in all three stages. |
| AC20 | spawn raises with worker status. Progress reports roots and operation, FailureDiagnostics.save records returncode and limits including audit data. capture rethrows. | PASS | NOT_RUN | NOT_RUN | Test process groups, signals, 64 files, 2 MiB each, 16 MiB aggregate, redaction and collection faults. CLI failure remains 1 or interrupt 130. |
| AC22 | Generation before 2/4 records. Store.locked and _read_installation check keys, ref, prefix, ID, options and inventory on verification. validate_identity restricts openssldir. | PASS | NOT_RUN | NOT_RUN | Inject malformed records and changed artifacts in #15. Repeat actual checks in #16. |
| AC24 | Builder.plan_build fixes Linux certificate directory before capture. before_command repeats selection before spawn. LLVM normalizes native target. No resource fields in identity. | PASS | NOT_RUN | N/A | Simulate both directory states and count Configure and publication calls after a change. |
| AC25 | engine_digests recurses, rejects links and special files, sorts relative keys. Builder.check_inputs and build_test.compare recheck digests. | PASS | NOT_RUN | N/A | Exercise enumeration permutations, excluded files and unused policies. |
| AC26 | main checks before catalog for store requests. store_snapshot serializes empty initialization and validates marker before Store.locked. verify_external checks files and embedding ABI. | PASS | NOT_RUN | NOT_RUN | Advisory locking cannot exclude arbitrary writers. Test swaps, interrupted initialization, no writes, pinned runtime replacement and separate recovery. |
| AC33 | Builder.resolve computes pending nodes once. update_packages calls preflight before execute. Progress distinguishes published builds and activation. | PASS | NOT_RUN | NOT_RUN | Prove zero starts on late preflight failure and separate child retention. |
| AC34 | operate verifies exact selectors without catalog. apply_selection verifies runtime graph before switch. profile_entries rejects private entries. removal retains referenced builds. | PASS | NOT_RUN | NOT_RUN | Exercise private OpenSSL verification and rejection, two CMake histories, failure points and unmanaged files. |
| AC36 | Reviewed remaining branches below, static workflow, examples, operator documentation and source pin process. | PASS | N/A | N/A | #14 must replace Bash-specific checks with coordinated catalog checks. |

## Remaining branches

- engine.PROFILES, PROFILE_HOST, PROFILE_RUNTIME and current_recipe own the package bindings. WORKERS keeps Git, gettext, Lua, libcurl, MC, Vim, Wget, Cppcheck, zlib, LLVM and zstd on explicit existing procedures until #11 and #14. No retry after a direct adapter failure. The catalog still uses describe and NUL fields. #14 removes these and the libssh2 translation.
- adapters.commands and files implement registered bootstrap, OpenSSL, ncurses and pinned launcher procedures. Builder selects host rules and ncurses flags and metadata checks by profile. store.validate_identity uses recorded OpenSSL and LLVM names to enforce format independently of a checkout. gcc_tools, LLVM audit rules and doctor reporting stay with #11. Existing interpreter and export handling remains in host_tools, audit and store for #14 review.
- No TOML parser, new test CLI, native validation or operating system setup here. This intermediate branch cannot be released. Keep source checksum, official provenance and signature checks in docs/packages.md during the coordinated cutover.
