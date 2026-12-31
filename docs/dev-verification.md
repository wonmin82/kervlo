# Developer verification handoff

Implementation and static review are separate from runtime evidence. All runtime items below are **NOT RUN**. Follow [the combined checklist](https://github.com/wonmin82/kervlo/issues/29#combined-linux-verification-for-epic-9-and-issue-27) and [the #27 handoff](https://github.com/wonmin82/kervlo/issues/27#issuecomment-8224800847). Keep the earlier #15 and #16 results intact. No native result belongs to #28.

## Approval gates

- [ ] Obtain separate approval for isolated fault tests. Use a disposable account and storage, capture both streams and exit codes independently, and compare files, permissions and directory identities before and after each action. Use the matrix below. Prioritize cases 07, 08, 17 and 18 at each publication boundary, then 09–11, 16, 19 and 20 with concurrent primary and auxiliary users, then 06, 15 and 21 with reversed finish order and mixed redirections. Check the absent-ID case and count rendered rows at 80 columns. Use targeted fixtures for failures. These are not 21 full builds.
- [ ] After review, record the actual implementing PR URL, full head SHA and tree. Compare the GitHub head and tree with local Git and confirm inclusion of #26 and #28. Require `git merge-base --is-ancestor b1267439c9a27062407e8a9c036a11ee28b4b3ba "$HEAD_SHA"` and compare `git rev-parse "$HEAD_SHA^{tree}"` with the pin. Review #26, #27 Option C and D01–D06, and the CLI diff. Refresh the static matrix on a clean checkout of the pin. Neither the reviewed #28 head nor its merge is the candidate.
- [ ] Copy the [#15 runner](https://github.com/wonmin82/kervlo/issues/15) outside the checkout. Replace its old commit constant, branch expectation, archive selection and rejection argument vectors. Use `git --no-replace-objects archive --format=zip "$HEAD_SHA"`. Compare the archive comment, complete file set, executable modes and blob IDs from extracted bytes against `git --no-replace-objects ls-tree -r "$HEAD_SHA"`. Reject extra, missing or substituted sources. Confirm the worktree for N07 matches the same tree. Keep external provenance for an archive without Git metadata.
- [ ] Obtain physical execution approval. On one physical glibc Linux x86-64 or ARM64 host with a dedicated non-root account run the three updated N06 checks together. Require `recipe validate --all` exit 0, 26 roots and four targets. Require `plan llvm --json` exit 0, schema 1 for this host, unique package list equal to the order, cmake, ninja, zlib and zstd preceding the final llvm and llvm-bootstrap stages 1, 2 and 3. Require `plan n06-no-such-recipe --json` exit 1, empty stdout and the missing TOML diagnostic. Append each of `--al`, `--fun`, `--ac`, `--all` and `--functional --acceptance` separately to `dev build n06-no-such-recipe`. Require five exits of 2 and empty stdout. Match the exact rejected abbreviated option, name versus all conflict or mutually exclusive level diagnostic. A generic unknown command fails N06. Check retired command rejection separately under AC01, including help and full acceptance. Stop unless the runner reports 3/3, `LINUX SMOKE PASS` and exit 0.
- [ ] On that revision, with explicit approval for the dedicated physical glibc Linux account and effective `n07-linux-local` policy, run `./bin/kervlo dev verify` once with default retention and without `--clean-on-success`. Capture the shell status immediately. Do not repeat the suite. Record architecture, Python, full ID, summary and log and environment locations. Require 26/26 installations, 27/27 functional, 29/29 required additional of 38 including LLDB launch and attach. Each pass must have attempted=true. Compare original reasons for all nine NOT_RUN rows with attempted=false against the [exact local exclusions](usage.md#acceptance-verdicts-and-automation). Require tests.schema=2, policy PASS 56/56, full INCOMPLETE 56/65 and tests.success=false. Check both originals, verify.log prefix, verify.json and complete.json together. Engine, independent reader and actual command exits must each be 0.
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
| AD04 | EngineLoader, revision, snapshot and execution_digest | N01 | NOT RUN |
| AD05 | Candidate procedure above | review | NOT RUN |
| AD06 | policy_bytes and Policy.load | N04 | NOT RUN |
| AD07 | prepare, standard_plan and selection_scope | N04 | NOT RUN |
| AD08 | main and run_engine | N03/N04 | NOT RUN |
| AD09 | Command.review, report_local and read_report | N04 | NOT RUN |
| AD10 | stage, finish and commit | N04 | NOT RUN |
| AD11 | Command.display | N04 and layout review | NOT RUN |
| AD12 | progress and Interruption.console | N01/N04 | NOT RUN |
| AD13 | display, failure_lines, stopped_children, installation_detail and describe_report | N04 | NOT RUN |
| AD14 | commit, validate_stages and validate_result | N04 | NOT RUN |
| AD15 | new_run and exclusive_file | N04 | NOT RUN |
| AD16 | Combined candidate checklist | review | NOT RUN |
| AD17 | Pair and new_run | N04 | NOT RUN |
| AD18 | exclusive_file, attempt, installation_logs, Journal and FailureDiagnostics | N04 | NOT RUN |
| AD19 | extended and workspace | N04 | NOT RUN |
| AD20 | Pair.validate and role records | N04 | NOT RUN |
| AD21 | finish and manual | N04 | NOT RUN |
| AD22 | commit, cleanup and append_warning | N04 | NOT RUN |
| AD23 | history and apply | review | NOT RUN |
| AD24 | local_report and check_installation | N04 | NOT RUN |
| AD25 | history, show, log_status and compatibility | N04 | NOT RUN |
| AD26 | Pair.inspect, history_level, check_legacy_attempts, saved_exclusions, legacy_selection_stop and report_local | N04 | NOT RUN |
| AD27 | arguments and main | N04 | NOT RUN |
| AD28 | arguments and dependency_order | N03/N04 | NOT RUN |
| AD29 | arguments and standard_plan | N04 | NOT RUN |
| AD30 | run_id and history | N04 | NOT RUN |
| AD31 | arguments and parser.exit | N04 | NOT RUN |
| AD32 | Command.cleanup | N04 | NOT RUN |
| AD33 | arguments, child_channel and FailureDiagnostics | N01/N03/N04 and grep | NOT RUN |
| AD34 | arguments, job_overrides and install_flags | N03/N04 | NOT RUN |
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
| R04 | main, history, show and Pair.cleaned | N04 | NOT RUN |
| R05 | retain_home, worker_leases and check_store | N01/N04 | NOT RUN |
| R06 | removal_plan, persist, logs_only_purge, recheck, check_early_tail and remove_tree | N04 | NOT RUN |
| R07 | publish_reports and Command.commit | N04 | NOT RUN |
| R08 | scope, stage and validate_result | N04 | NOT RUN |
| R09 | standard_plan and Permissions.observe | N04 | NOT RUN |
| R10 | install_child, progress and Runtime | N04 | NOT RUN |
| R11 | arguments and manual | N04 | NOT RUN |
| R12 | engine_digests, read_json and review | N01/N04 | NOT RUN |
| R13 | extended, Journal and FailureDiagnostics | N03/N04 | NOT RUN |
| R14 | Approval gates above | review | NOT RUN |
| R15 | finalize_run and Command.commit | N04 | NOT RUN |
| R16 | check_log, append_warning and cleanup | N04 | NOT RUN |
| R17 | Pair.cleaned, retain_home and automatic_clean | N04 | NOT RUN |
| R18 | Pair.inspect, check_scope and remove_tree | review | NOT RUN |
| R19 | safe, progress and display | N04 | NOT RUN |
| R20 | show, history_level, run_engine and verify_plan | N01/N04 | NOT RUN |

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
| AC06 | verify_identity, check_exclusion, saved_exclusions and terminal_results | N04 | NOT RUN |
| AC07 | progress, display, child_outcome and InstallLog | N04 | NOT RUN |
| AC08 | commit, validate_result, check_outputs, required_logs and Interruption | N04 | NOT RUN |
| AC09 | Pair, extended and report_local | N04 | NOT RUN |
| AC10 | Command.cleanup, remove_tree and apply | N04 | NOT RUN |
| AC11 | manual, check_store, recover, check_early_tail, clean_binding and recheck | N04 | NOT RUN |
| AC12 | Pair.inspect, Pair.cleaned, failure_lines, show and local_report | N04 | NOT RUN |

</details>

<details>
<summary>Disposable regression checks 01–21</summary>

| Case | AC | Exercise and expected observation | Runtime |
| --- | --- | --- | --- |
| 01 | 01, 02 | Old commands, unused names, abbreviations and both dry-run/approval orders. Reject invalid forms and never mutate on dry-run. | NOT RUN |
| 02 | 03, 09 | Install-only, functional, focused auxiliary install and diagnostic failure. Check receipts, event-only auxiliary evidence and package logs separately. | NOT RUN |
| 03 | 04, 06 | Matching profile with wrong grant or denial. Stop before install while accepting the exact standard plan. | NOT RUN |
| 04 | 05, 07 | Enter test cases with terminal or redirected progress. Preserve executor constraints and compact output. | NOT RUN |
| 05 | 06, 08 | Replace a same-ID summary or change reader code. Refuse success before commit and flag inconsistent raw history and mixed label versions later. | NOT RUN |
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

<details>
<summary>PR #30 review findings and additional disposable checks</summary>

Each row links the new PR finding to the frozen acceptance criteria and original regression numbers. N04 checks the positive source path and a mutated AST in each row. Runtime observations require separate approval.

| PR finding | AC / cases | Implementation and static check | Additional disposable check | Runtime |
| --- | --- | --- | --- | --- |
| PR-R01 | 10–11 / 10, 11, 19, 20 | manual → recover → lock_remainders, held descriptors and exact surviving inventory | Stop after journal creation. Hold just one primary or auxiliary shared lock. Require refusal even with approval, then release and reapprove. Include legacy purge. | NOT RUN |
| PR-R02 | 09–11 / 02, 09, 16, 20 | check_scope and inventory, producer names and file types before purge | Inject verify-only files into install-only build, empty directories at file paths and foreign logs. Check preview and approved refusal with both roots intact. Compare valid verify. | NOT RUN |
| PR-R03 | 08, 12 / 05, 12, 17, 18 | check_digest, validate_result and validate_stages, strict lengths, hashes and entry flags | Drop or null each binding, try boolean and float lengths and pair NOT_RUN with zero. Expect indeterminate history and lookup exit 0. | NOT RUN |
| PR-R04 | 04, 06 / 03 | main and run_engine.authorize, fresh policy after doctor and before spawn | Revoke one required grant during doctor and again after planning in separate trials. Require zero children and exit 1. | NOT RUN |
| PR-R05 | 03, 04, 08 / 05 | EngineLoader.get_code, main and compare, N01 measured bytes through commit | Replace reader code during doctor or after snapshot. Require a fresh run. Compare stable dirty sources and stale bytecode. | NOT RUN |
| PR-R06 | 04, 09, 11 / 03, 09, 17 | standard_plan and selection_scope before new_run, check_scope and check_early_tail for proven early absence | Reject plan drift without ID or roots. Contrast an empty pre-engine failure with later loss of either original. | NOT RUN |
| PR-R07 | 08, 10 / 07, 17, 18 | publish_once and Command.commit, exclusive rename and signal latch | Fail publication on each platform, interrupt on both sides and add an unknown link. Verify readable single-link success after ancillary failure. | NOT RUN |
| PR-R08 | 08, 12 / 05, 08, 12 | exclusive_file, Command.track, installation_logs, Journal.log and log_index, all outcomes | Lose an event, auxiliary log or case file after rejection and interruption. Contrast a stage never entered and optional diagnostic loss. | NOT RUN |
| PR-R09 | 05, 08 / 05, 07, 14 | read_report → report_local → Command.review or main → sys.exit | Compare PASS/0, FAIL/1, NOT_RUN/null and NO_RETURN/null across both entry points. Preserve raw PASS on rejection and historical v1 FAIL on successful review. | NOT RUN |
| PR-R10 | 06–07, 12 / 02, 04, 12 | saved_exclusions, confirmed_labels, failures and child_outcome, exact exemption membership | Fail LLDB attach, a primary install, auxiliary install and reader separately. Verify first file, missing notices, affected counts and three-example limit. | NOT RUN |
| PR-R11 | 10–12 / 11, 12, 19, 20 | Pair.cleaned, show, remainder and Command.cleanup, separate recovery and command results | Interrupt legacy purge in each phase. Fail the clean receipt after removal. Check paths, retained exit and safe warning append. | NOT RUN |
| PR-R12 | 06, 12 / 13, 14 | registry_identity and compatibility, versioned fixture and target contract | Change probe, minimum level, tool or scope alone. Distinguish incompatible contracts from unknown historical identity. | NOT RUN |
| PR-R13 | 07, 09 / 04, 06, 15, 21 | Command.progress and display, synchronous ordinals and stdout-only ID | Try all four TTY pairs, narrow and 80×24 output, broken channels, spoofed IDs, large output and reversed completion. Count wrapped lines. | NOT RUN |
| PR-R14 | 01–02, 11 / 01, 16 | arguments, N03 exact parser defaults and limited prefix registration | Test --jo 2, --link-j=1, --diag, -j, invalid counts and -- boundaries. Reject --al, --fun, --ac, --cl, --y and --dry with 2. Preview wins in either approval order. | NOT RUN |

</details>

<details>
<summary>PR #30 re-review findings PR-R15–PR-R20</summary>

These checks extend the numbered scenarios above. N04 checks source structure and mutations. The observations in the fourth column still require separate approval.

| Finding | AC / scenarios | Static evidence | Disposable checks | Runtime |
| --- | --- | --- | --- | --- |
| PR-R15 | 11 / 09, 11, 19, 20 | check_scope → removal_plan → check_early_tail, including C | Interrupt early build and verify purge after logs/ and before complete.json. Remove either verify file first and both together. Expect 130 then fresh approval for only the remainder. Reject prior loss, changed roots, phase, operation, workers or extra entries. | NOT RUN |
| PR-R16 | 08, 11 / 02, 08, 12 | attempt and install_aux → exclusive_file → Command.track → required_logs, installation_logs and check_scope | Fail channel setup before spawn. Stop after auxiliary event creation or after log creation. Compare valid purge with later replacement or loss, including interrupted runs. | NOT RUN |
| PR-R17 | 06, 12 / 04, 12, 14 | history_level → saved_exclusions → confirmed_labels → check_exclusion, failure_lines input A | Compare old and new v2, implicit and explicit full plans, local nine and mirror eight. Expect one failed LLDB attach and its case log. Keep focused denials, target failures, revocation and failed cleanup visible. Flag contradictory totals. | NOT RUN |
| PR-R18 | 12 / 05, 14 | verify_identity, check_label_paths, verify_evidence and read_report | Keep legacy FAIL/1 with reader PASS/0. Reject v1 null or empty labels and misplaced fields. Compare absent old v2 labels with reordered, repeated, missing and extra members. Preserve install-only and functional history. | NOT RUN |
| PR-R19 | 10–12 / 10–12, 19 | Pair.cleaned, logs_only_purge, show and remainder, including root check B | Truncate a middle receipt, try numeric true, boolean schema, wrong generation, a present environment and replaced paths around approval. Expect lookup 0, unknown retention and removal refusal. Confirm clean no-op and safe optional warnings. | NOT RUN |
| PR-R20 | 07, 12 / 02, 04, 12 | installation_detail and child_outcome → failures → failure_lines → log_status | Compare primary and auxiliary exits, signals, interruptions, no spawn, missing or malformed phases, reader rejection and LLDB failure. Verify log hints, three examples, separate command exit and no forged ID. | NOT RUN |

</details>

<details>
<summary>PR #30 re-review findings PR-R21–PR-R26</summary>

N04 checks the source paths and negative AST controls below. D, E and F are separate probes for writer identity, home retirement and affected count. Use the same numbered disposable scenarios with separate permission, file identity, stream and exit observations.

| Finding | AC / scenarios | Static evidence | Disposable checks | Runtime |
| --- | --- | --- | --- | --- |
| PR-R21 | 08, 11 / 02, 08, 17 | exclusive_file → Command.track → log_index and check_scope | Contrast channel failure and exclusive-open refusal with first stat, wrapping and close failures after creation. Retain unknown ownership, reject commitment and removal. Check event-only auxiliary output. | NOT RUN |
| PR-R22 | 06, 07, 12 / 04, 12–14 | history_level → saved_exclusions and history_resolved → failure_lines, including F | Compare v1 FAIL/1 with Affected 0 and reader PASS/0, a single LLDB failure, focused Git and a level mismatch with unknown total. | NOT RUN |
| PR-R23 | 12 / 05, 14 | verify_identity → check_label_paths and verify_evidence | Inject labels at array children and wrong roots in both reports. Contrast ordinary strings, old v2 omission, correct v2 lists and malformed membership or order. | NOT RUN |
| PR-R24 | 10–12 / 07, 11, 18, 19 | remove_tree and Pair.validate → remainder, cleanup and append_warning, including E | Interrupt after home removal and before root removal. Fail receipt writing. Check the committed zero, stderr, safe append and refusal on replaced or truncated logs. | NOT RUN |
| PR-R25 | 10–12 / 11, 16, 20 | removal_plan → clean_binding → logs_only_purge, recheck and remainder | Clean a disposable run, interrupt purge after receipt removal, inspect, preview and reapprove. Reject earlier proof loss, changed phase, survivors or environment reappearance. | NOT RUN |
| PR-R26 | 07, 08, 12 / 02, 04, 08, 12, 18 | present → log_index, validate_result → check_outputs and log_status, including D | Compare primary, auxiliary, LLDB and reader failures. Reject later namesakes, changed writers, summaries and log prefixes. Preserve valid suffixes and qualify legacy presence. | NOT RUN |

</details>

<details>
<summary>PR #30 re-review findings PR-R27–PR-R29</summary>

N04 checks call sites and branch structure. The following disposable observations remain pending. Record file identities, retained paths, completion state, stdout, stderr, command exit and history exit separately. Use the numbered scenarios above without repeating full builds.

| Finding | AC / scenarios | Static evidence | Disposable checks | Runtime |
| --- | --- | --- | --- | --- |
| PR-R27 | 07, 08, 11 / 02, 08, 17 | attempt → Evidence.seal → log_index → Command.commit and check_scope. Probe G wraps the seal in a handler that ignores rejection. | Compare short valid primary and auxiliary logs with same-inode content changes, replacement and loss. Check blocked publication, 1 or interrupt 130, no trusted hint or removal, and retained roots. Contrast pre-creation refusal and event-only auxiliary records. | NOT RUN |
| PR-R28 | 07, 12 / 04, 12–14 | saved_exclusions, stopped_children and history_resolved → observed_row, failures and failure_lines. Probe H drops actual failures. | Compare missing, malformed and explicit unresolved statuses with zero or more other failures. Expect unknown totals with available examples. Check complete v1 local zero, v2 LLDB one, mirror, Git and level mismatch. Keep legacy file limitations. | NOT RUN |
| PR-R29 | 07, 12 / 05, 08, 12, 18 | validate_result → check_outputs before original reads → log_status. Probe I skips history checks. | After reader rejection remove run.json alone and with a truncated verify.log. Change only summary.txt, break the verification binding and compare an intact warning suffix. Expect lookup 0 for readable roots, independent file hints and no renewed cleanup authority. | NOT RUN |

</details>

<details>
<summary>PR #30 re-review findings PR-R30–PR-R32</summary>

N04 follows the producer and checks both the original and mutated branches. In an approved disposable environment, compare initial stderr and stdout, raw records, file identity, command exit and read-only show and logs exits separately. Expect lookup exit 0 for a readable run even when its command failed. Keep the seven approval gates above pending until observed.

| Finding | AC / scenarios | Static evidence | Disposable checks | Runtime |
| --- | --- | --- | --- | --- |
| PR-R30 | 07, 08 / 02, 06, 08, 12, 15 | install_child → stopped_children → observed_row, failures and log_status. J suppresses the diagnostic. | Compare primary and auxiliary runner stops alone, before plain NOT_RUN rows and after log damage. Expect an unknown total, no confirmed child return and only verified hints. Contrast live locks, no spawn, normal returns and user interruption. | NOT RUN |
| PR-R31 | 12 / 12–14 | Journal.summary → saved_exclusions → legacy_exclusions, then history_resolved → check_legacy_attempts and history_case_status. K includes placeholders in terminal checks. | Compare v1 zero affected, mixed unresolved with and without a real failure, absent flags on all terminals, partial or mistyped flags and false placeholders. Retain proven exclusions and strict reader behavior. | NOT RUN |
| PR-R32 | 07, 12 / 04, 12–14 | history_resolved → integer and check_counts → failure_lines. L skips raw level comparison. | Compare one failed LLDB attach with a status-only change, incorrect passed total, redistributed level counts, missing or non-integer fields and another real failure. Check full, mirror, focused and functional plans. Never infer an example from totals. | NOT RUN |

</details>

<details>
<summary>PR #30 re-review finding PR-R33 · AC12 · scenarios 12–14</summary>

PR-R33 covers the remaining PR-R31 case. N04 traces the saved identities, scope and case order through individual grants, attempts and installation references. Probe M discards proven labels after a later exception in `failure_lines`. Probe N bypasses the explicit false flag in `legacy_exclusions`. Compare the following expectations on approved disposable copies only. Record the command, reader and lookup exits separately. A readable history lookup should return 0.

| Case | Static evidence | Pending observation | Runtime |
| --- | --- | --- | --- |
| A | Legacy terminal and initial denial checks | Complete v1 local with 56 passes and nine denials retains command FAIL/1, required test evidence incomplete, Affected 0 and compatible reader PASS/0. | NOT RUN |
| B | M, history_case_status and failures | Remove only the status key from the passing LLDB attach row. Expect unknown due to inconsistent evidence, no examples and summary.txt first. | NOT RUN |
| C | M, failure_lines and log_status | Add a separate observed failure to B. Keep its example and log first with legacy presence or missing status. Compare the separate logs inventory. | NOT RUN |
| D | K and check_legacy_attempts | Compare a producer placeholder with a terminal changed to null, each with and without another failure. Only the placeholder yields unresolved results. | NOT RUN |
| E | N, saved_contract and check_saved_installation | Compare all flags absent, partial absence, wrong types and NOT_RUN with true. Damage an unrelated terminal and then a denial itself. Keep the other proven exclusions and distinguish disputed evidence from failures. | NOT RUN |
| F | J, L, stopped_children and check_counts | Contrast a stopped child with a live lock. Check v2 LLDB attach alone gives one affected and stale counts give unknown without inventing an example. | NOT RUN |

</details>

<details>
<summary>PR #30 re-review finding PR-R34 · AC12 · scenarios 12–14</summary>

N04 traces the v1 selection from `saved_exclusions` through `legacy_exclusions` and `legacy_selection_stop` to the exact denial check and example filter. Probe O accepts an arbitrary different reason. Probe P loses a supported interruption. On separately approved disposable copies, compare both history commands, the first hint, the general inventory and lookup exit independently of the saved verdict.

| Case | Static evidence | Pending observation | Runtime |
| --- | --- | --- | --- |
| A | check_exclusion and check_saved_installation | Keep 56 passes, nine verified denials, command FAIL/1, Affected 0 and compatible reader PASS/0. | NOT RUN |
| B | O and failure_lines | Append one ASCII space only to the git/https reason. Expect eight proven denials, one disputed denial, unknown total, the verification warning, no examples and summary.txt first. | NOT RUN |
| C | Exact reason and journal checks | Change only the first denial, change both to the same wrong text, omit a key or use null, empty or mistyped values. Try runner stopped without evidence. Preserve the other denials. | NOT RUN |
| D | failures and log_status | Combine B with a real LLDB attach failure and matching raw totals. Expect its case and log first, with legacy presence or missing status. | NOT RUN |
| E | P and per-case stop checks | Compare actual interruption, journal stop and failed target installation with an unrelated error, wrong package and wrong phase. Keep supported causes visible and prioritize real failures before unattempted cases. | NOT RUN |
| F | J–N and history_resolved | Repeat PR-R33 A–F, including missing status, genuine placeholders, flag consistency and v2 count drift. Contrast installation-only, functional, mirror, partial, live and reader-failure records. | NOT RUN |

</details>

<details>
<summary>PR #30 re-review finding PR-R35 · AC12 · scenarios 12–14</summary>

Compare v1 `dev runs show` and `dev runs logs` on separately approved disposable copies. Record saved command status, raw counts, examples, first hint, inventory and lookup exit independently. All runtime comparisons below are pending.

| Case | Static coverage | Expected behavior to verify | Execution |
| --- | --- | --- | --- |
| A | Exact denial checks | Deliver SIGINT or SIGTERM during publication after 56 passes and nine intact denials. Expect INTERRUPTED/130, Affected 0 and lookup exit 0. | NOT RUN |
| B | Q, later execution | With the late signal, dispute only the FTP reason before an archive pass. Keep eight denials, one unverified and the raw NOT_RUN count. Expect an unknown total, the denial warning, no examples and the summary first. | NOT RUN |
| C | R, first journal error | Contrast a later pass and a final-only error at run evidence, installation store, source inputs or auxiliary store with a genuine earlier runner error followed by validation failure or a signal. Only the last history supports the stop. | NOT RUN |
| D | S, reverse traversal | Keep a corroborated interruption or runner stop after earlier passes with only unattempted cases left. Include the last position and a control without corroboration. | NOT RUN |
| E | T, package scope | Keep the failed installation when another package passes later. Add an independent LLDB attach failure to B with consistent totals. Expect the LLDB path first, legacy presence or absence, at most three examples and an unknown total. | NOT RUN |
| F | J–P and legacy_execution | Compare same and different packages across gaps, attempted failures, flagless passes, partial or mistyped flags, missing status and unresolved placeholders. Repeat the PR-R30–34 checks including raw v2 counts, other levels, mirror, partial requests and live locks. | NOT RUN |

</details>
