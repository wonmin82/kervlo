# N03 · TOML declarations and offline planning

Implementation reviewed at b2e16909bac8f343d6922d0b61b58506509d1356, tree 5a7c1ed5f007e4a6b90cf9ff8272c1d882b0b4da. Integration base 46531760e6b7f8a45df529650a85cedc2d549916, tree 25b69cf3f80f6135b4db1a75bab624e9bb5676f6. See the [N01 comparison](n01-baseline.md) for original inputs and interpreter impact. [Issue 12](https://github.com/wonmin82/kervlo/issues/12) and [the design](https://github.com/wonmin82/kervlo/issues/9) govern this integration step. After a synchronization or merge, use the PR record for the new revision and repeat verification against the actual base.

## Checklist and handoff in issue order

1. Both the [Bash launcher](../bin/kervlo) and the direct [build-test child](../lib/build_test.py) invoke the same [entry point](../lib/kervlo.py) with `-E -s -S -B`. It imports only sys before the 3.11 gate. See [operator guidance](usage.md) for absolute interpreter selection, identity changes and the independent package runtime requirements. AC01, AC02.
2. [Catalog](../lib/planner.py) indexes sorted names. It accepts only exact TOML filenames and regular, singly linked, non-executable sources and patches in checked directories. The same raw bytes feed parsing and hashing. [Recipe validation](../lib/recipe.py) checks original TOML values, [registered fields](../lib/recipe_fields.py), URLs and release captures. The [editor schema](../schemas/recipe-v1.schema.json) is generated from literals with `python3 -I -S -B checks/n03.py --schema > schemas/recipe-v1.schema.json`. No engine import, online reference resolution or editor dependency is needed. AC01, AC03, AC04, AC07, AC09, AC30.
3. The effective recipe is frozen by [engine.Recipe](../lib/engine.py) after composition and passed to engine.plan. TOML config, test declarations, dependency and test locations, original digest and patch digests remain in `node.recipe.declaration`. AC06, AC51, AC74, AC76.
4. [Test contracts](../lib/test_contracts.py) record all 65 registered fixture names, outcomes, levels, probes and mandatory IDs from §9.3. For #13 pass the ordered direct targets, selected level, per-package declarations under `tests` and initial grants to `test_plan`. Bind the returned cases and first-use tool list to verified installations. The scope identifiers need the trusted policy and execution handlers from #13. No production tests run here. AC01, AC50, AC51, AC76.
5. Use `resolve(catalog, (system, arch), roots)` with system linux or macos and arch arm64 or x86_64. The immutable primary and auxiliary mappings contain ordered BuildPlan values. The auxiliary graph is the set of validated potential test inputs. Install only tools selected for authorized cases. The validation flag allows directly inspected disabled entries. Use `Catalog.source_inputs(nodes)` to select the complete recipe hashes and actual primary and auxiliary patch hashes. Include engine_digests in fingerprints. Recheck catalog bytes before execution. AC04, AC06, AC27, AC28.
6. [Offline commands](../lib/planner.py) validate named graphs or all entries on four targets. Static plans use only the host OS and architecture. Shell recipe paths remain solely for pre-switch operations. A request against those files fails validation. No production TOML is installed by this change. AC07, AC27, AC28, AC30.
7. #14 must switch all consumers together, retire the shell loader and its pre-switch profile bindings, complete profile operations, and repeat the static comparisons against 26 real sources. Preserve the catalog-independent paths in main, update_packages and operate, scoped doctor and the existing TSV layout. Replace the examples scope in the [version comparison](../checks/toml_versions.py) with the complete candidate and verify the committed raw source inventory on both versions. AC02, AC09, AC29, AC30.

## Reproduction and limitations

Local Linux x86_64, Bash 5.2.37, ShellCheck 0.11.0, Python 3.12.14 and 3.13.5. All commands below returned 0 on the implementation commit. 28 tracked Bash scripts including the launcher, 20 tracked Python ASTs, 17 local module checks and 19 tracked engine files. No zsh sources changed. Reviewed Bash 3.2 file tests, quoted arguments, portable readlink usage, N01 provider selection and the original 26/10/17/30/2 catalog counts. Commands assume the repository root.

```bash
set -e
scripts=()
while IFS= read -r -d '' path; do
  case "$path" in *.sh|bin/kervlo) scripts+=("$path") ;; esac
done < <(git ls-files -z)
for path in "${scripts[@]}"; do /bin/bash -n "$path"; done
shellcheck -x "${scripts[@]}"
printf '%s scripts\n' "${#scripts[@]}"
for python in python3 python3.13; do
  "$python" -I -S -B - <<'PY'
import ast, pathlib, subprocess
paths = subprocess.check_output(["git","ls-files","-z","--","*.py"]).split(b"\0")
for raw in filter(None, paths):
    path = pathlib.Path(raw.decode())
    ast.parse(path.read_bytes(), filename=str(path), feature_version=(3, 9 if str(path) == "lib/kervlo.py" else 11))
print(len(paths)-1, "Python ASTs")
PY
  "$python" -I -S -B checks/n01.py
  "$python" -I -S -B checks/n03.py
  "$python" -I -S -B checks/toml_versions.py
done
git diff --check
git diff --cached --check
git diff --check 46531760e6b7f8a45df529650a85cedc2d549916 HEAD
git status --short
```

Both supplemental parsers read these exact examples at the implementation commit. Both rejected `expect = { exit_code = 0, }`. The editor check covers the three examples, 16 mutated declarations, duplicate TOML keys and tables, absent-parent append and disabled hash controls. It checks source expressions and a structural subset of the generated schema. It cannot establish execution behavior.

| Committed relative path | SHA-256 of original bytes |
|---|---|
| checks/examples/libssh2.toml | 8f3c93f9b787322e046f93fffa204e692f57cb30faf4fd6fdaa6a87b2fc786c3 |
| checks/examples/llvm.toml | b0e6fe38d9733d1114c6cfce7bd226634e87e1e80db44a73f8e60e80a0abf840 |
| checks/examples/tmux.toml | 20f8e306cdabae96c1522294a7535a7f972f12955da9990dfce6bf65c7aa40d1 |

`command -v python3.11` and `command -v python3.15` found neither interpreter. The required comparison `python3.15 -I -S -B checks/toml_versions.py --minimum "$(command -v python3.11)"` was UNAVAILABLE at that revision. See the later parser comparison below. The workflow keeps its main-only triggers. Hosted CI NOT_RUN. The cross-version comparison requires the minimum parser to reject the trailing comma and the newer parser to accept it. These intermediate examples cannot qualify the full catalog for deployment.

## Acceptance ledger

S describes only the static observation here. F is deferred to #15 and N to #16. N/A means inapplicable. All fifteen F conditions remain NOT_RUN, as does the one applicable native condition. The four target combinations are macOS and glibc Linux on arm64 and x86_64. No product imports, CLI calls, builds or runtime fixtures.

| AC | Source review and expected follow-up | S | F | N |
|---|---|---|---|---|
| 01 | Catalog.load, decode and structure require UTF-8, integer schema 1, string pins and safe disabled reasons. Check exact status preservation and original bytes on the minimum parser. | PASS (see parser comparison below) | NOT_RUN | N/A |
| 02 | Launcher and child isolation, version gate and committed raw-source workflow reviewed. Exercise unsupported Python stderr, zero shell output and zero writes. | PASS (see parser comparison below) | NOT_RUN | N/A |
| 03 | Generated schema matches registered fields, enum and adapter tables. Engine original type checks reject integral floats that JSON Schema may accept. | PASS | NOT_RUN | N/A |
| 04 | resolve.visit, recipe.array_sources, providers and decode check both dependency roles, cycles, missing and disabled inputs, tool collisions and capture count. Exercise independent and secondary errors. | PASS | NOT_RUN | N/A |
| 06 | compose and effective_plan preserve OS-specific wrapper and LLVM options. OpenSSL target table shared with commands. 104 production configurations await #14. | PASS | NOT_RUN | N/A |
| 07 | main dispatches before host_platform and storage. Offline modules have no shell, import-by-name, build, store or network dispatch. Count calls under failure injection. | PASS | NOT_RUN | N/A |
| 09 | Original recipes, patches and [signature record](packages.md#verify-the-android-repo-release-pin) unchanged. HTTPS, ordered auxiliary inputs and hashes checked. Repeat pins in #14 and verify cache, extraction and download rejection later. | PASS | NOT_RUN | NOT_RUN |
| 27 | validate iterates four targets, retains paths and reasons, validates even a missing Ninja via the Meson case edge. Exercise invalid JSON planning and full error aggregation. | PASS | NOT_RUN | N/A |
| 28 | ordered traverses build then runtime, excludes test-only tools. render constructs schema 1 completely before write_stdout. OpenSSL node displays the same Linux rule from every root. Check actual tmux order and no probes. | PASS | NOT_RUN | N/A |
| 29 | Existing shellenv, doctor, list, check, verify, activation, rollback and no-active upgrade branches preserved. Count catalog lookups and TSV columns after switch. | PASS | NOT_RUN | N/A |
| 30 | New graph rejects mismatched file sets and never calls describe. #14 owns removal of the original Bash recipes and translation path. | PASS | NOT_RUN | N/A |
| 50 | Closed case and expect tables, actual integer check, fixed exit and exact newline constraints. Exercise arbitrary commands, paths and invalid tool declarations. | PASS | NOT_RUN | N/A |
| 51 | require_cases enforces mandatory behavior per package and level after test additions. Confirm attempted replacements and downgrades fail. | PASS | NOT_RUN | N/A |
| 74 | merge preserves omission, replacement, and optional-array append. Structural check rejects simultaneous operations. Example command order and counts checked for both systems. | PASS | NOT_RUN | N/A |
| 76 | Duplicate TOML keys rejected by the available parsers. Merged IDs checked by key with both locations. Engine validates original types before defaults. Verify diagnostics on all targets. | PASS | NOT_RUN | N/A |

## PR 19 first review

Reviewed head 3751693520d7045b662ddfd124ad259888141ff7, tree b339e55086c63b2534e87b114cbf1159ba3e3c1d. All ten changes below are in 70852e9559d91e18330e2affa95b13df95f0ab3f, tree 3cc54d508b6c24b4296308fd793814b942ace6aa. Repeated the reproduction block above and `git diff --check 3751693520d7045b662ddfd124ad259888141ff7 HEAD` there. PASS with exit 0 on the same host and supplemental versions, unchanged original example bytes and counters, with the mutated LLVM controls increased from 16 to 23. Other fixture controls exercise a valid Meson declaration, missing and empty Ninja lists, and unexpected tmux expectations. The remaining checks below inspect source expressions and literal declarations in checks/n03.py. Python 3.11 and 3.15 remain UNAVAILABLE locally. F and N remain NOT_RUN.

| Finding | Failure condition and impact | Change and static control |
|---|---|---|
| R01 P1 · AC04/09 | Missing private dependencies or lower interpreter floors let a profile plan impossible operations. | recipe.validate_inputs checks enabled and disabled requirements, including MC's helper, Git's Perl and Rust pair, Meson and Repo Python, Vim embedding and Cppcheck PCRE2. Inspect required literals, floors and the Git to libcurl version guard in planner.visit. |
| R02 P2 · AC51/76 | A downgraded case could hide the second location for a repeated ID. | test_contracts.require_cases scans IDs first. Check loop order and both locations. |
| R03 P2 · AC04/74/76 | Self edges lacked a source index. Replacements and appends lost origins and prefix scans repeated work. | recipe.array_sources maps merged array indices to source paths. Check indexed self references and the seen map in structure. |
| R04 P2 · AC09/27 | Enumerating unrelated patches could stop a run on unrelated changes. | Catalog.source_inputs hashes raw recipes and loads patches for the specified nodes. Pass the same nodes to Catalog.recheck for execution. Check both calls. Unscoped recheck covers every input read during validation. |
| R05 P2 · AC07/27 | Rejected keys, filenames and raw parser messages could disclose values. | Inspect recipe.structure, planner.offline and checks/toml_versions.py for reflection. Preserve trusted field paths and numeric locations. |
| R06 P2 · AC51 | A preregistered example could not traverse the TOML path. | Check registry propagation from Catalog(root, example=True) to decode and require_cases. Use test_plan with example=True in isolation only. Neither the CLI nor a TOML value selects this registry. |
| R07 P2 · AC28 | LLVM plans omitted a requested extra backend. | Check planner.offline forwards only validated choices to engine.plan. describe includes resolved options. |
| R08 P2 · AC03/50 | The editor accepted incompatible tools, probes or expectations. | Generate case variants from CONTRACTS, TOOLS and EXPECTED. Reject invalid mutations, including the correct output for a different example. |
| R09 P2 · AC03/06 | Linux planning could overlook a missing macOS parent table in LLVM. | Inspect the complete raw path in recipe.decode. Remove parent tables in schema controls. |
| R10 P2 · AC28 | Plans omitted expected artifacts for private packages and LLVM. | Check planner.artifacts for private paths, OpenMP library and header and optional llvm-lit. Text and JSON expose conditions only. Native existence and load checks remain separate. |

## PR 19 second review

Reviewed dfacb2d8a7ad70fb5d8dcb390f20d1db580a26f4, tree 8331d3320aa6de73ced921f21af52d9877269d34. Changes below are in ae494fa5a94b0b9194ddf506f78d9b8a240921af, tree a8ece5ffe16fdb1d9ed02e00a7b6737e51b73648. PASS with exit 0 for the reproduction block and `git diff --check dfacb2d8a7ad70fb5d8dcb390f20d1db580a26f4 HEAD` on that implementation. The host, supplemental Python versions, three example digests, 23 mutations and first review limitations remain unchanged.

| Finding | Condition and correction | Review location and control |
|---|---|---|
| R06 residual P2 | Rechecking selected nodes of an isolated example would lose the example registry and reject valid inputs. | Catalog.recheck propagates the original registry choice. checks/n03.py checks the fresh constructor and selected input comparison. |
| R10 residual P2 | Output expectations could contradict disabled library builds or omit required LLVM files. | recipe.validate_outputs checks merged settings including Expat, utf8proc and Zstandard definitions. planner.artifacts includes both libc++ inputs, libcxx.cfg and the Linux native CRT and Clang configuration paths. Compared against N02 6345c07 audit.check_libcxx, Audit.llvm_outputs, gcc_tools and llvm_profile.driver_configs. Static controls inspect option values and path construction. Actual installations remain unverified. |
| R11 new P2 | The dependency visitor embedded a package-specific version condition in shared planning code. | recipe.DEPENDENCY_VERSIONS registers the Git requirement for libcurl 8.24.0. checks/n03.py checks generic lookup and comparison, the policy entry and absence of those constants in the visitor. |

## PR 19 independent review after N02 synchronization

At e6d4fbe68bd3ea2d7900047768204e267c33d346 (tree fe31e0bbe148af2481a54aa29c26ddc16233976a), the independent review identified three new findings. See PR #19 for the correction revision and subsequent results. For this range use base 2146dfd15f6c10620f52e2acebf67c6372921b5c and include `"$python" -I -S -B checks/n02.py` after N01 in the reproduction loop.

| Finding | Condition and impact | Correction and static control |
|---|---|---|
| R12 P2 · AC04/28 | Adding zlib to tmux build dependencies could plan a nonexistent bin/zlib. The installation path expects the dependency's own command. | planner.resolve.visit requires bin/NAME among mandatory artifacts on build edges and reports the originating index. Inspect the guard and compare private Meson and pkgconf with library-only zlib in checks/n03.py. Runtime edges remain unrestricted by this check. |
| R13 P2 · AC04 | Meson with Cargo and rustc could reach inspection without lipo or readelf, causing a missing-key error. | recipe.effective_plan requires native inspection for either Rust tool. Check the native guard and pairing requirement against engine.shared_tools and the Rust lookup in kervlo.py. |
| R14 P3 · AC04 | The ledger named an obsolete helper for dependency positions. | Correct the reference to recipe.array_sources and compare it with the existing composition check. |

## Parser comparison and subsequent independent review

After explicit installation authorization, the checks used separate local CPython 3.11.18 and 3.15.2 interpreters. At aa9e645b5b152f50a163a3591210a6bd2d910ab1 (tree 8b40e29174e7730159046ed58e4d8b8112f5dd92), run the reproduction loop with these two absolute interpreter paths, the N02 addition and updated base above. With `minimum` and `latest` set to the respective paths, run `"$latest" -I -S -B checks/toml_versions.py --minimum "$minimum"`. Exit 0, PASS. Both tomllib versions accepted the same three committed sources with the original digests listed above. Only 3.15.2 accepted the trailing comma. Both isolated runs passed 24 ASTs and N01 through N03. Git whitespace and 28 Bash syntax and lint checks passed. Hosted CI, F and N remain NOT_RUN. See PR #19 for repeated results after corrections.

R15 P2 · AC51. The required PCRE2 JIT and MC SFTP cases could remain declared with their features disabled. The fifth review's independent follow-up exposed a gap between test registration and the final configure arguments. recipe.validate_outputs now requires the original positive switches after composition and rejects disabling them, including the analogous tmux utf8proc setting. checks/n03.py checks the guard and matches all three switches against the original declarations. N05 must retain the comparisons against the fixed baseline when replacing the shell catalog.

R15 residual P2 at 731d11d921ff2042cfde0e928608b2569f32bd42 (tree 7511dada838d87567bf28dab409ea4dbc9e7b5db). Positive feature flags alone missed provider selections and CMake definitions. Removing Wget TLS, libssh2 crypto or Cppcheck rules could leave their mandatory cases intact. After reviewing the other option forms against §9.3, validate_outputs requires typed OpenSSL and zlib selectors and direct prefixes where applicable, MC screen and search providers, and Cppcheck CLI and rules. The same post-composition check covers omissions and opposite settings on any platform. Source checks compare the selectors to the libssh2 example, verify reference types and inspect the presence and exclusion predicates. The profile supplies libcurl paths separately.

R16 P2 · AC09/28. The independent review at 95c0fae0b4d1cfce78cdf9f7468f27209d0007ad (tree e36d8627bfd06fd4efaca7e2186aea1b6847fd2d) found that Git manuals could be promised without the archive consumed through KERVLO_EXTRA_0. Unlike feature flags, this is a source-to-export relationship. recipe.validate_inputs requires a nonempty source.extra when Git declares manuals, including after platform additions. checks/n03.py checks the condition and the required archive diagnostic. The review compared them with the original Git manual loop. Exact pins and the full manual inventory are N05 checks.
