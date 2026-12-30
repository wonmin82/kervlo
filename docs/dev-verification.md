# Developer verification handoff

Implementation and static review are separate from runtime evidence. All runtime items below are **NOT RUN**. Follow [the combined checklist](https://github.com/wonmin82/kervlo/issues/29#combined-linux-verification-for-epic-9-and-issue-27) and [the #27 handoff](https://github.com/wonmin82/kervlo/issues/27#issuecomment-8224800847). Keep the earlier #15 and #16 results intact. No native result belongs to #28.

## Approval gates

- [ ] Obtain separate approval for isolated fault tests. Use a disposable account and storage, capture both streams and exit codes independently, and compare files, permissions and directory identities before and after each action. Use the matrix below. Prioritize cases 07, 08, 17 and 18 at each publication boundary, then 09–11, 16, 19 and 20 with concurrent primary and auxiliary users, then 06, 15 and 21 with reversed finish order and mixed redirections. Check the absent-ID case and count rendered rows at 80 columns. Use targeted fixtures for failures. These are not 21 full builds.
- [ ] After review, record the actual implementing PR URL, full head SHA and tree. Require `git merge-base --is-ancestor b1267439c9a27062407e8a9c036a11ee28b4b3ba "$HEAD_SHA"` and compare `git rev-parse "$HEAD_SHA^{tree}"` with the pin. Review #26, #27 Option C and D01–D06, and the CLI diff. Refresh the static matrix on a clean checkout of the pin. Neither the reviewed #28 head nor its merge is the candidate.
- [ ] Copy the [#15 runner](https://github.com/wonmin82/kervlo/issues/15) outside the checkout. Replace its old commit constant, branch expectation, archive selection and rejection argument vectors. Use `git --no-replace-objects archive --format=zip "$HEAD_SHA"`. Compare the archive comment, complete file set, executable modes and blob IDs from extracted bytes against `git --no-replace-objects ls-tree -r "$HEAD_SHA"`. Reject extra, missing or substituted sources. Confirm the worktree for N07 matches the same tree.
- [ ] Obtain physical execution approval. On one physical Linux x86-64 or ARM64 host run the three updated N06 checks together. Require `recipe validate --all` exit 0, 26 roots and four targets. Require `plan llvm --json` exit 0, schema 1 for this host, unique package list equal to the order, cmake, ninja, zlib and zstd preceding the final llvm and llvm-bootstrap stages 1, 2 and 3. Require `plan n06-no-such-recipe --json` exit 1, empty stdout and the missing TOML diagnostic. Append each of `--al`, `--fun`, `--ac`, `--all` and `--functional --acceptance` separately to `dev build n06-no-such-recipe`. Require five exits of 2 and empty stdout. Match the exact rejected abbreviated option, name versus all conflict or mutually exclusive level diagnostic. A generic unknown command fails N06. Check retired command rejection separately under AC01, including help and full acceptance. Stop unless the runner reports 3/3, `LINUX SMOKE PASS` and exit 0.
- [ ] On that revision, with explicit approval for the dedicated physical glibc Linux account and effective `n07-linux-local` policy, run `./bin/kervlo dev verify` once with default retention. Capture the shell status immediately. Do not repeat the suite. Record architecture, Python, full ID, summary and log and environment locations. Require 26/26 installations, 27/27 functional, 29/29 required additional of 38 including LLDB launch and attach. Each pass must have attempted=true. Compare original reasons for all nine NOT_RUN rows with attempted=false against the [exact local exclusions](usage.md#acceptance-verdicts-and-automation). Require tests.schema=2, policy PASS 56/56, full INCOMPLETE 56/65 and tests.success=false. Check both originals, verify.log prefix, verify.json and complete.json together. Engine, independent reader and actual command exits must each be 0.
- [ ] Set `LOG_DIR="$HOME/kervlo-test-logs/$id"`. Save lengths and SHA-256 with `wc -c "$LOG_DIR/run.json" "$LOG_DIR/summary.json"` and `sha256sum "$LOG_DIR/run.json" "$LOG_DIR/summary.json"`. Obtain explicit approval to clean only this disposable environment. Use `./bin/kervlo dev runs clean "$id"`. Confirm environment absence, retained logs and unchanged hashes and lengths. Require `python3 -I -S -B tools/kervlo_policy.py report-local "$LOG_DIR"` exit 0 on the same pair. Never purge this evidence.
- [ ] Report candidate, archive comparison, static and isolated results, N06, N07, first read and post-clean read on the implementation PR. Link from #29 and #9 after approval. Identify shared #27 coverage, outstanding failures and unobserved scope. Follow [§10.2](https://github.com/wonmin82/kervlo/issues/9#issuecomment-8127432127) on every head change. Refresh the archive, N06 and affected evidence. Never combine revisions. Mirror and 65/65 native runs are outside this gate.

## Traceability

The tables refer to [issue #29](https://github.com/wonmin82/kervlo/issues/29). Static evidence identifies relevant checks or source review. It cannot establish live outcomes.

<details>
<summary>AD implementation and source checks</summary>

| ID | Code or procedure | Static evidence | Runtime |
| --- | --- | --- | --- |
| AD01 | Command.finish and run_engine | N04 | NOT RUN |
| AD02 | main, doctor, toolchain and Policy | N04 | NOT RUN |
| AD03 | standard_plan and full_request | N04 | NOT RUN |
| AD04 | revision, snapshot and execution_digest | N01 | NOT RUN |
| AD05 | Candidate procedure below | review | NOT RUN |
| AD06 | policy_bytes and Policy.load | N04 | NOT RUN |
| AD07 | prepare, standard_plan and verify_plan | N04 | NOT RUN |
| AD08 | main and run_engine | N03/N04 | NOT RUN |
| AD09 | Command.review and report_local | N04 | NOT RUN |
| AD10 | stage, finish and commit | N04 | NOT RUN |
| AD11 | Command.display | N04 and layout review | NOT RUN |
| AD12 | progress and Interruption.console | N01/N04 | NOT RUN |
| AD13 | display, report_model and describe_report | review | NOT RUN |
| AD14 | commit and validate_result | N04 | NOT RUN |
| AD15 | new_run and exclusive_file | N04 | NOT RUN |
| AD16 | Combined candidate checklist | review | NOT RUN |
| AD17 | Pair and new_run | N04 | NOT RUN |
| AD18 | attempt, Journal and FailureDiagnostics | N04 | NOT RUN |
| AD19 | extended and workspace | N04 | NOT RUN |
| AD20 | Pair.validate and role records | N04 | NOT RUN |
| AD21 | finish and manual | N04 | NOT RUN |
| AD22 | commit and cleanup | N04 | NOT RUN |
| AD23 | history and apply | review | NOT RUN |
| AD24 | local_report and check_installation | N04 | NOT RUN |
| AD25 | history and show | review | NOT RUN |
| AD26 | Pair.inspect and report_local | N04 | NOT RUN |
| AD27 | arguments and main | N04 | NOT RUN |
| AD28 | arguments and dependency_order | N03/N04 | NOT RUN |
| AD29 | arguments and standard_plan | N04 | NOT RUN |
| AD30 | run_id and history | N04 | NOT RUN |
| AD31 | arguments and parser.exit | N04 | NOT RUN |
| AD32 | Command.cleanup | N04 | NOT RUN |
| AD33 | arguments, child_channel and FailureDiagnostics | N01/N03/N04 and grep | NOT RUN |
| AD34 | arguments, job_overrides and install_flags | N04 | NOT RUN |
| AD35 | validate_result and show | N04 | NOT RUN |
| AD36 | Command.cleanup and manual | N04 | NOT RUN |
| AD37 | manual and apply | N04 | NOT RUN |

</details>

<details>
<summary>R implementation and source checks</summary>

| ID | Code or procedure | Static evidence | Runtime |
| --- | --- | --- | --- |
| R01 | mode_safe_home and outside | review | NOT RUN |
| R02 | close_log and check_log | N04 | NOT RUN |
| R03 | Command.display | N04 | NOT RUN |
| R04 | main, history and show | N04 | NOT RUN |
| R05 | retain_home, worker_leases and check_store | N01/N04 | NOT RUN |
| R06 | removal_plan, persist, recheck and remove_tree | N04 | NOT RUN |
| R07 | publish_reports and Command.commit | N04 | NOT RUN |
| R08 | scope, stage and validate_result | N04 | NOT RUN |
| R09 | standard_plan and Permissions.observe | N04 | NOT RUN |
| R10 | install_child, progress and Runtime | N04 | NOT RUN |
| R11 | arguments and manual | N04 | NOT RUN |
| R12 | engine_digests, read_json and review | N01/N04 | NOT RUN |
| R13 | extended, Journal and FailureDiagnostics | N03/N04 | NOT RUN |
| R14 | Separate evidence gates below | review | NOT RUN |
| R15 | finalize_run and Command.commit | N04 | NOT RUN |
| R16 | check_log, append_warning and cleanup | N04 | NOT RUN |
| R17 | Pair.cleaned, retain_home and automatic_clean | N04 | NOT RUN |
| R18 | Pair.inspect, check_scope and remove_tree | review | NOT RUN |
| R19 | safe, progress and display | N04 | NOT RUN |
| R20 | show, run_engine and verify_plan | N01/N04 | NOT RUN |

</details>

<details>
<summary>AC implementation and source checks</summary>

| ID | Code or procedure | Static evidence | Runtime |
| --- | --- | --- | --- |
| AC01 | arguments and retired source scan | N04 and grep | NOT RUN |
| AC02 | arguments and main | N04 | NOT RUN |
| AC03 | run_engine, receipt and extended | N01/N03/N04 | NOT RUN |
| AC04 | Policy, doctor and standard_plan | N04 | NOT RUN |
| AC05 | review and verify_evidence | N04 and physical handoff | NOT RUN |
| AC06 | verify_plan, check_exclusion and terminal_results | N04 | NOT RUN |
| AC07 | progress, display and InstallLog | N04 | NOT RUN |
| AC08 | commit, validate_result and Interruption | N04 | NOT RUN |
| AC09 | Pair, extended and report_local | N04 | NOT RUN |
| AC10 | Command.cleanup and apply | N04 | NOT RUN |
| AC11 | manual, check_store and recheck | N04 | NOT RUN |
| AC12 | Pair.inspect, show and local_report | N04 | NOT RUN |

</details>

<details>
<summary>Disposable regression checks 01–21</summary>

| Case | AC | Exercise and expected observation | Runtime |
| --- | --- | --- | --- |
| 01 | 01, 02 | Old commands, unused names, abbreviations and both dry-run/approval orders. Reject invalid forms and never mutate on dry-run. | NOT RUN |
| 02 | 03, 09 | Install-only, functional, focused auxiliary install and diagnostic failure. Check real receipts and separate evidence. | NOT RUN |
| 03 | 04, 06 | Matching profile with wrong grant or denial. Stop before install while accepting the exact standard plan. | NOT RUN |
| 04 | 05, 07 | Enter test cases with terminal or redirected progress. Preserve executor constraints and compact output. | NOT RUN |
| 05 | 06, 08 | Replace a same-ID summary or change reader code. Refuse success before commit and flag inconsistent raw history later. | NOT RUN |
| 06 | 07, 09 | Finish two calls in reverse order, one failing. Keep each ID and log set separate. | NOT RUN |
| 07 | 08, 10 | Interrupt after raw publication, during reading, during final publication and after commit. Respect the boundary. | NOT RUN |
| 08 | 08, 10 | Contrast mandatory log failure with optional diagnostics loss. Only the latter may retain success. | NOT RUN |
| 09 | 09, 11 | Safe alternate home, nested home and same-ID directory replacement. Reject unsafe writes and deletion. | NOT RUN |
| 10 | 10, 11 | Active normal verifier, concurrent deletion or surviving worker. Block unsafe removal. | NOT RUN |
| 11 | 10–12 | Read-only install, interrupted environment or log deletion and same-ID retry. Keep logs until absence is proven. | NOT RUN |
| 12 | 11, 12 | Failed, expired-policy, indeterminate and missing histories. Return lookup status without mutation. | NOT RUN |
| 13 | 03, 12 | Mix install-only, modern functional and historical acceptance results. Classify by actual kind. | NOT RUN |
| 14 | 06, 12 | Compatible v1 and mirror rereads and incompatible registry. Preserve historic outcome and current scope. | NOT RUN |
| 15 | 07, 09 | Redirect stdout, inject ID-like text, reject before allocation. Only the assigned ID appears once when eligible. | NOT RUN |
| 16 | 10, 11 | Compare paths and permissions before and after dry-run. Repeat verified clean with no changes. | NOT RUN |
| 17 | 03, 08 | Build raw PASS followed by completion failure or interruption. Return 1 or 130 and never promote uncommitted PASS. | NOT RUN |
| 18 | 08, 10 | Replace or truncate a closed log, then test a valid appended warning. Distinguish committed-prefix damage. | NOT RUN |
| 19 | 10, 11 | Noninteractive automatic and manual cleanup plus a new store user after confirmation. Apply proper approval and exclusion. | NOT RUN |
| 20 | 11, 12 | Interrupt legacy purge during auxiliary removal. Resume only with proof and renewed approval. | NOT RUN |
| 21 | 07, 09 | Redirect each stream separately with ANSI, CR and spoofed IDs. Preserve file bytes and sanitize displays. | NOT RUN |

</details>
