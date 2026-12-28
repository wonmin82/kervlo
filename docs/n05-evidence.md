# N05 integrated catalog evidence

[Issue #14](https://github.com/wonmin82/kervlo/issues/14) implements the complete catalog on the Epic #9 integration branch. The PR and issue closeout bind results to exact commits and trees. No intermediate group qualifies for release.

## Checklist and branch audit

* Items 1–6, AC31, AC57, AC64, AC69–72. Review [all 26 rows](n05-parity.md) A–E against [N01](n01-baseline.md), including each former function, selectors, output paths and explicit differences. The frozen originals remain in Git history only. The raw launcher pin and [existing signature record](packages.md#repo-265-maintainer-verification-record) are independent of the client's signed release check.
* Item 7, AC62 and AC65. Follow lib/kervlo.py catalog, doctor and Builder through planner.Catalog, resolve, recipe.effective_plan and engine.plan. Explicit rules in recipe.py BUILD_SETTINGS, PATCHES, INPUTS and VALIDATORS enforce input and output requirements, supported host tools, directories, flag scopes, wrappers, pins and declared cases. engine.TOML_PROFILES constrains registered combinations. planner.py lists required artifacts and checks cross-package providers. No name supplies a missing recipe or dependency. Adapters use the validated profile and direct references. build_profiles.py handles Git, Lua, Vim, MC, Cppcheck and libcurl. The only private Bash worker checks Git's curl-config reports. Command checkpoints use bounded in-memory metadata, with no shell metadata channel. Entry point and worker use Bash 3.2 syntax including indexed arrays, process substitution and PIPESTATUS. No associative arrays, mapfile, GNU sed or readlink extensions.
* Stored builds remain independent. store.py retains export and MC helper policy. Audit, host and LLVM modules retain versioned exceptions, interpreter and server checks. Test-only package dispatch in test_contracts.py, test_native.py and test_probes*.py binds registered behavior to audited installations. build_test.py and test_install.py pin the full index and relevant patches across parent and children, including ordinary install-only runs.
* Item 8, AC57, AC62–65, AC70 and AC75. Compare the effective matrices and raw source records below. Review static-checks.yml on Ubuntu and macOS, with unchanged main-only triggers. No fixture execution in CI.
* Item 9, AC63, AC65 and AC75. Review [authoring and checksum extraction](packages.md#add-or-update-a-recipe), [Python selection](usage.md#host-prerequisites), [fresh stores and same-generation recovery](usage.md#store-initialization-and-locks) and [test operations](usage.md#native-build-tests). Leave older stores untouched.

## Acceptance ledger

PASS covers source review and static controls only. F is isolated #15 work and N is native #16 work. No product behavior was exercised. N/A indicates a method outside the criterion.

| AC | Evidence and outstanding conditions | S | F | N |
|---|---|---|---|---|
| 31 | n01 and n05 compare sources, graph, patches and profile guards. Trace OpenSSL from host_tools through identity to Configure, ncurses through generated options to tmux and LLVM through N02. Confirm actual paths, argv and providers later. | PASS | NOT_RUN | NOT_RUN |
| 57 | llvm.toml, test_contracts and test_native restrict both LLDB sessions to acceptance. Verify zero sessions at other levels and both real sessions under AC43. | PASS | NOT_RUN | NOT_RUN |
| 62 | require_cases, resolve and n03–05 enforce levels, probes, bindings and outcomes. Exercise malformed inputs separately. External replacement belongs to #17. | PASS | NOT_RUN | N/A |
| 63 | Trace main and run_build_test to the explicit level gate. Separate lifecycle checks and per-host acceptance from release decisions. | PASS | N/A | NOT_RUN |
| 64 | n05 compares four matrices with 27 + 38 cases each. All 260 remain unexecuted. Preserve compound checks and failure causes within their original cases. | PASS | N/A | NOT_RUN |
| 65 | Catalog inventory, dependency closure, child snapshots and fixed worker reviewed. Exercise JSON failure, invalid tools, zero-build preflight and preservation of five earlier LLVM plan successes separately. | PASS | NOT_RUN | NOT_RUN |
| 69 | repo.toml and transfer probe require signed tag, commit and actual verification. Distinguish missing prerequisites from wrong or skipped verification. | N/A | NOT_RUN | NOT_RUN |
| 70 | LLVM runtimes fixture and test_native cover host startup objects, Linux CRT, Apple SDK and linker, sanitizer instrumentation and loading as one case. Preserve N02 i386 limits. | PASS | N/A | NOT_RUN |
| 71 | Meson declares Ninja only for build acceptance. Verify 0/1/0/0 auxiliary counts, sticky permission loss, no retry and partial results under N04. | N/A | NOT_RUN | NOT_RUN |
| 72 | Keep installation LC_ALL=C. Check unavailable locales and terminal capabilities separately from failed translation and cursor assertions. | N/A | NOT_RUN | NOT_RUN |
| 75 | toml_versions checks identical committed bytes with two parsers and an inline trailing comma control. Exercise evidence mismatch rejection separately. Release verification remains pending. | PASS | NOT_RUN | N/A |

## Reproduction and limits

On a clean, complete checkout including baseline 94a6654aeff01f17f97f8fc121115badf8df7c9b, set BASE to the integration parent and minimum and latest to absolute Python 3.11 and latest stable 3.15+ paths. Use Bash from the repository root.

```bash
set -e
git rev-parse HEAD HEAD^{tree}
git diff --check
git diff --cached --check
git diff --check "$BASE" HEAD
scripts=()
while IFS= read -r -d '' path; do
    case "$path" in *.sh|bin/kervlo) scripts+=("$path") ;; esac
done < <(git ls-files -z)
for path in "${scripts[@]}"; do /bin/bash -n "$path"; done
shellcheck -x "${scripts[@]}"
"$latest" -I -S -B checks/toml_versions.py --minimum "$minimum"
for python in "$minimum" "$latest"; do
    "$python" -I -S -B - <<'PY'
import ast, pathlib, subprocess
for name in subprocess.check_output(["git","ls-files","-z","--","*.py"]).split(b"\0")[:-1]:
    path = pathlib.Path(name.decode())
    ast.parse(path.read_bytes(), filename=str(path), feature_version=(3,9) if str(path)=="lib/kervlo.py" else (3,11))
PY
    for check in checks/n0*.py checks/toml_versions.py; do "$python" -I -S -B "$check"; done
done
```

Expect zero exits, 26 TOML sources, no shell recipes, 104 effective declarations, 65 distinct fixtures, 10 public roots, 17 build and 30 runtime edges per target. Only the newer parser should accept the inline trailing comma. Static comparisons use literal data and source structure. They cannot demonstrate actual import compatibility, native tool behavior, platform permissions, safe process cleanup or test results.

The local records cover the PR head and the actual integration commit separately. Obtain trusted CI on the same candidate before qualification. Immediately before publication compare the candidate commit, tree, sorted paths, every raw SHA-256, Python 3.11 parser version and PASS results with that trusted record. Any mismatch or missing evidence blocks publication. Recheck a different merge or release revision even for identical trees. Refresh affected runtime evidence after changes and repeat full four-environment acceptance after shared runner changes. No #15–17 work or publication is authorized here.

## Review controls

| ID | Severity | Condition, effect and correction | Static regression |
|---|---|---|---|
| R01 | P2 | docs/packages.md retained a Bash array that would invalidate Vim TOML. Show only the required private script table. | n05 parses the example against the actual recipe. |
| R02 | P2 | checks/toml_versions.py could attest substitute Git blobs under an original commit. Disable replace objects for all Git reads. | n05 checks the Git invocation. Compare both real parser records again. |
| R03 | P2 | docs/usage.md manual recovery could permit moves on an old store with the same owner marker. Require generation and identity rechecks before changes under the existing lock. Remove the incomplete lock-only snippet. | n05 checks the generation and revalidation instructions. |
| R04 | P2 | lib/kervlo.py run_stage could point to a nonexistent output for in-source builds. Use operation_path for progress and the retained checkpoint, including make -C and staged installs. | n05 checks both consumers and path selection. |
| R05 | P2 | lib/recipe.py common planning embedded package decisions. Use fixed policy tables and dedicated validators for required fields, profiles, scripts and exports. | n03 checks dispatch, registrations, mandatory fields and the absence of direct name comparisons. |
| R06 | P3 | lib/build_test.py and test_install.py repeated all selected TOML parses at every input check. Reuse the authenticated path set and rehash every raw source, engine and selected patch. | n04 checks initial child authentication and both parent paths through compare_inputs. |
| R07 | P3 | checks/n05.py rejected an explicit default profile equivalent to omission. Normalize the default before comparing. | Positive Expat control plus existing invalid catalog mutations. |
| R08 | P2 | checks/n05.py could accept empty tables forbidden by the engine because they generate no flags. Distinguish omission from an explicit empty table. | Reject empty env for libevent and empty configure for Vim and zlib. |
