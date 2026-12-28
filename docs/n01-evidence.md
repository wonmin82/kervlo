# Shared engine integration evidence

## Scope and reproduction

All rows below refer to implementation and checks commit 9dde0028e18ded2edb9a5e247c29f057c0f24705, tree 69fe61b70a85a5d8f930e852ae536356544a84cd. Resolve the report-bearing revision and its tree with `git log -1 --format='%H %T'`. Only documentation follows the reviewed implementation. See the [source matrix](n01-baseline.md) for the base and platform deltas. Reviewed #10 (open, zero comments), #9 and its English design, especially comments 8127428478, 8127430973, 8127431521, 8127432127 and 8127432602.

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
git diff --check 94a6654aeff01f17f97f8fc121115badf8df7c9b HEAD
git diff --check febb9a3c7c27cef9cf67fea897279eebb8d055c4 HEAD
git status --short
```

Local results PASS for 28 Bash syntax and lint inputs, 15 Python parses, 14 product module declaration checks, 16 tracked engine files, graph counts 26/10/17/30/2, source order assertions and whitespace. The source checker compares literal declarations and syntax locations. It cannot prove control flow, path safety under races, real tool suitability or successful execution. CI NOT_RUN. The workflow retains main-only push and PR filters, with a source-only assertion added. No hosted run is inferred on the integration base.

## Interfaces and checklist in issue order

1. Compare [the pinned worker and recipes](n01-baseline.md) before #14. Keep the Repo signature procedure and all source pins. #12 owns Python 3.11, both entry points and CI grammar.
2. Use store.store_snapshot and Store.locked. [Operator recovery](usage.md#storage-and-build-identity) requires a separate HOME. No repair of rejected roots.
3. Store._read_installation validates 2/4. Builder.resolve takes runtime closures on reuse, preflight checks pending nodes before execute. Verification, selection and removal use exact references. AC22, AC26, AC33, AC34.
4. #12 supplies the effective platform-specific engine.Recipe to engine.plan, including normalized ordered arguments and declared build/runtime/host tuples. For example, use ("--with-libz-prefix", DependencyPrefix("zlib")) for one runtime prefix option. Use an empty generator for default CMake Make. Pass only static platform values. A plan contains references and a host selection rule. Builder.plan_build binds host values, then BuildIdentity.capture stores an immutable payload. BuildContext binds absolute paths, dependencies, resources and environment. AC05, AC11, AC24.
5. source.engine_digests walks bin, lib and optional fixtures. Place executable data under those roots, outside excluded caches, docs and editor schemas. build_test.source_inputs adds the whole current catalog plus planned patches. execution_digest adds request, ordering, exclusions, options and selected tests when supplied. AC25.
6. #11 uses Profile requirements, options, policy and stage plans, StageToolchain, adapters.commands and Builder.run_stage. Provide the actual LLVM stage options, private compiler setup, artifact checks and independent audit selection before removing the direct execution guard. #13 calls test_contracts.test_plan with declarations and initial grants, verifies exact installations, case directories and helper executables before TestContext.bind, and supplies fresh grants, clock, remaining budget and the shared run-specific blocked set. Only the isolated compression example registers two demonstration contracts. Production fixtures, outcome implementations and the runner remain open. #12 must validate fixture declarations at both levels. AC08, AC10, AC12, AC13, AC14.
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
| AC24 | Builder.plan_build fixes Linux certificate directory before capture. before_command repeats selection before spawn and build repeats it after audit. LLVM normalizes native target. No resource fields in identity. | PASS | NOT_RUN | N/A | Simulate both directory states and count Configure and publication calls after a change. |
| AC25 | engine_digests recurses, rejects links and special files, sorts relative keys. Builder.check_inputs and build_test.compare recheck digests. | PASS | NOT_RUN | N/A | Exercise enumeration permutations, excluded files and unused policies. |
| AC26 | main checks before catalog for store requests. store_snapshot serializes empty initialization and validates marker before Store.locked. verify_external checks files and embedding ABI. | PASS | NOT_RUN | NOT_RUN | Advisory locking cannot exclude arbitrary writers. Test swaps, interrupted initialization, no writes, pinned runtime replacement and separate recovery. |
| AC33 | Builder.resolve computes pending nodes once. update_packages calls preflight before execute. Progress distinguishes published builds and activation. | PASS | NOT_RUN | NOT_RUN | Prove zero starts on late preflight failure and separate child retention. |
| AC34 | operate verifies exact selectors without catalog. apply_selection verifies runtime graph before switch. profile_entries rejects private entries. removal retains referenced builds. | PASS | NOT_RUN | NOT_RUN | Exercise private OpenSSL verification and rejection, two CMake histories, failure points and unmanaged files. |
| AC36 | Reviewed remaining branches below, static workflow, examples, operator documentation and source pin process. | PASS | N/A | N/A | #14 must replace Bash-specific checks with coordinated catalog checks. |

## PR 18 review record

The source review started from the open Draft at `febb9a3c7c27cef9cf67fea897279eebb8d055c4` (tree `205558ad88a5bcca549426e7d34a82a609ce9e02`). Its base `codex/9-declarative-recipes` was `94a6654aeff01f17f97f8fc121115badf8df7c9b` (tree `0141d09d4e7cd830990a5bbc64998c74cc2356f8`). No intervening source or review changes were present. The supplied R01–R10 instructions are the review input. The earlier implementation and checks were `f55f31fd0e14bff9fd001d8e9cb0e8740407e625` (tree `f1b4e47efc8f189e3e07ac4b8511fbb9f65943ed`). The baseline matrix remains tied to the design revision.

The reproduction block above applies to all 17 AC rows and all ten review rows at the new implementation and checks revision. The check host used GNU Bash 5.2.37(1)-release (`/bin/bash --version`), ShellCheck 0.11.0 (`shellcheck --version`) and CPython 3.12.14 (`python3 -I -S -B --version`). The first development run of `python3 -I -S -B checks/n01.py` reported FAIL for R10 because the checker could not order two calls on one line. Comparing AST column offsets as well as line numbers corrected the checker. The rerun reported PASS for ten review groups and all prior checks. The checks compare AST operands, call locations and selected statements. They cannot establish reachability, atomicity, hash outputs or runtime counts. The local tools were available. Hosted CI remains NOT_RUN under the integration branch filters. No workflow or tool installation changes were made during review.

| Review and implementation commit | S result and source inspection | Required observations in #15 and applicable native checks in #16, all NOT_RUN |
|---|---|---|
| R01 · de7111f, d93e9ad · AC22/26/34 | PASS. store.generation, Store.locked, structure and guard_write compare both markers, directory identities and fresh descriptor/path stats under the original exclusive lock. removal.execute_removal checks after approval. activate, release_history, stage_removal, scratch_contents and purge gate moves, protection changes and cleanup. Failure invalidates further writes. | Swap, remove or damage a marker or replace/link the lock during confirmation and under --yes. Expect zero switches, releases, moves and deletions before the first change. Repeat at each later boundary and check completed, interrupted and unattempted items. Include dry-run, cancel, exact removal, autoremove, purge and history-only clean. Advisory checks leave intervals between observation and mutation. |
| R02 · 51a5590 · AC24/34 | PASS. Builder.plan_build selects before capture. adapters.check_openssl_directory compares the Linux OpenSSL rule and recorded host value before Configure, after audit before write_data and before publish. commands retains one argument. | Exercise both /etc/pki/tls and /etc/ssl for root and dependency. Change selection or safety before Configure and after it. Expect Configure/publication counts 0/0 and 1/0 respectively. Check normal 1/1, macOS fixed path and historical verification, activation and rollback with exact IDs. |
| R03 · 2d4b51a · AC11/25/33 | PASS. python_embedding freezes both selected/resolved header pins outside the record. gcc_tools.check_gcc_inputs walks the complete captured mapping with frontend access checks. Builder.check_development_inputs runs in pending preflight, run_stage and after audit. verify_builds still checks recorded runtimes without development probes. | Keep drivers fixed and change, retarget or remove a GCC component or either Vim header, including loss of execute permission. Expect zero starts for preflight failure, otherwise no affected publication or profile switch. Check earlier completed installations and historical reuse. Repeat with native GCC and Vim embedding. |
| R04 · 8a59f9e · AC22/26/34 | PASS. store.validate_identity binds recorded Python path, version, architecture, library and prefix. host_tools.verify_external checks file pins before embedding_abi uses samefile or reads literal configuration. verify_builds and apply_selection use the recorded closure. | Verify Vim and activate another public package with python3 and python3.12 aliases and with a different CLI. Remove or retarget the original, change a marker, library or ABI and require rejection. Test actual framework and distro layouts, native Vim startup and embedded Python. Missing or ambiguous static ABI evidence fails closed. |
| R05 · b77b58c · AC25 | PASS. build_test.execution_digest and run_build_test preserve the five fields of the base inline identity_hash. Only explicit plans add selection. Engine edits still change the source digest. | Compare actual default hashes with equal source and request inputs. Vary the level and initial grant only in extended runs. Verify the package ID excludes run policy and outcomes. |
| R06 · d76f8d3 · AC12/25 | PASS. test_contracts.test_plan and TestPlan.selection freeze ordered initial scope, public target ID, decision and expiry. intersect_permissions checks all slots, keys, target, grant and time. TestContext.bind carries the effective tuple and reduced budget. | At time 50 with initial expiry 100 and sufficient budget, current expiries 120, 80 and 40 give at most 50, 30 and no execution. Test a smaller budget, unequal lengths, one missing/expired scope, changed target, prior denial, revocation and attempted restoration. |
| R07 · d6178b5 · AC22/25 | PASS. source.valid_input_path is shared by engine_digests and store.validate_identity. Exclusions precede component validation. Included inputs are still checked for links, type, replacement and sorted output. | Accept nested portable components. Reject fixtures/sample data.txt with its path, Unicode, traversal, empty components, alternate separators, links, hard links and special files. Check intentionally excluded temporary files and permutations separately. |
| R08 · 01bd774 · AC08/14 | PASS. Builder.build confines and checks the target under a completed stage. environment passes the original names to CC, CXX and tool links. adapters.commands reads them for CMake. requirements retains the direct LLVM guard. | Map clang and clang++ to the same versioned target. Check both original paths in links and argv. Reject missing, escaping and non-executable targets. After #11, #16 must link and run a real C++ program with the intended native standard library and runtime. |
| R09 · 6ad6ed7 · AC05/11 | PASS. engine.validate_arguments checks exact direct runtime roots and unique flags in plan and adapters.commands. resolve still supports general confined subpaths. current_recipe preserves libssh2 argument order and commands retains all three ncurses settings. | Inspect exact single argv elements for OpenSSL and zlib. Reject swapped names, tools, indirect dependencies, subpaths, duplicates and raw strings. Include valid general subpaths, ncurses pkg-config and both terminfo arguments. |
| R10 · a2457ed · AC25/33 | PASS. Builder.check_inputs creates a local cache. host_tools.checked_tool_digest verifies each alias and descriptor, keys by inode and change metadata, and compares again after reading or reuse. Every caller compares its own expected hash. | Count reads for aliases within one call and across calls. Test conflicting expected digests, changed permissions, replacement and content changes. No benchmark or speedup claim. Metadata checks cannot rule out arbitrary concurrent mutation. |

### Integration obligations

- #11 must preserve the validated invocation path through CMake and the native runtime stages. Keep the existing Bash worker until the dedicated profile and audit are ready.
- #12 should construct typed root references for the two prefix flags and validate both test levels. #14 still owns the catalog cutover. The store generation, schema pair, pins and resource policy are unchanged.
- #13 must keep a fresh `blocked` set per run, shared by all calls for that run. Use stable public identifiers for targets. Never pass credentials as identifiers. Call `intersect_permissions(..., blocked=blocked)` immediately before preparing each auxiliary tool and `TestContext.bind(..., blocked=blocked)` with fresh grants, time and remaining budget immediately before actual use. Preserve a rejection as NOT_RUN for that case. Do not mutate the initial plan or fingerprint with check times, later grants, workspace paths, run IDs or outcomes. No production fixture or test executor is supplied here.

## Remaining branches

- engine.PROFILES, PROFILE_HOST, PROFILE_RUNTIME and current_recipe own the package bindings. WORKERS keeps Git, gettext, Lua, libcurl, MC, Vim, Wget, Cppcheck, zlib, LLVM and zstd on explicit existing procedures until #11 and #14. No retry after a direct adapter failure. The catalog still uses describe and NUL fields. #14 removes these and the libssh2 translation.
- adapters.commands and files implement registered bootstrap, OpenSSL, ncurses and pinned launcher procedures. Builder selects host rules and ncurses flags and metadata checks by profile. store.validate_identity uses recorded OpenSSL and LLVM names to enforce format independently of a checkout. gcc_tools, LLVM audit rules and doctor reporting stay with #11. Existing interpreter and export handling remains in host_tools, audit and store for #14 review.
- No TOML parser, new test CLI, native validation or operating system setup here. This intermediate branch cannot be released. Keep source checksum, official provenance and signature checks in docs/packages.md during the coordinated cutover.
