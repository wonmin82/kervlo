# Developer verification handoff

For current defaults, explicit raw and N06 v3 see [usage](usage.md#display-and-migration) and the [Issue 37 review](cli-review.md).

> **Historical acceptance record for [Epic #9](https://github.com/wonmin82/kervlo/issues/9) and [PR #30](https://github.com/wonmin82/kervlo/pull/30).** The original approval gates, two consecutive reviews, 30 regression groups, 48 output combinations and 159 supplemental rows applied to that migration. The checklists and NOT RUN labels below reflect the handoff at that time. They impose no recurring PR requirements and grant no execution or cleanup permission. Follow [AGENTS.md §4](../AGENTS.md#4-verification) for current work.

[Issue #29 v1.5](https://github.com/wonmin82/kervlo/issues/29) includes [#32 output policy C](https://github.com/wonmin82/kervlo/issues/32) in draft [PR #30](https://github.com/wonmin82/kervlo/pull/30). Keep static checks, separately approved isolated regressions and native evidence distinct. All runtime items below are **NOT RUN**. Keep earlier #15 and #16 results with their original commits. No native result belongs to #28.

## Approval gates

- [ ] Record both repositories, branches, full base and head SHAs and trees. The pre-#32 baseline is `f088d8dae666b52833b8c14976e7da012d0dace5` (tree `4f11eb226f94f2f0505990f387bc389b93ed7a06`). Reviews 30 and 31 apply only there. Recheck the actual `codex/9-declarative-recipes` base (initially `b1267439c9a27062407e8a9c036a11ee28b4b3ba`, tree `bac9d63a96a6c9af33846d2fcb0047d02b7ed939`) and `codex/29-dev-cli` head. Review the #32 delta from the baseline and the complete base diff, including ancestry of #26 fixes, merged #28 and [#27 Option C and D01–D06](https://github.com/wonmin82/kervlo/issues/27#issuecomment-8224800847).
- [ ] Refresh static checks on that clean candidate, including tracked sources, TOML, N01–N05 at minimum and latest stable Python, the retained mutations and new output controls. Record exact commands, identities, outcomes and omissions per criterion. Require two consecutive independent focused reviews on the same final SHA, each with zero new and zero unresolved findings. Restart after any change. Continue numbering after the latest PR-R finding.
- [ ] Obtain separate approval for disposable regressions 01–30 and the runtime cases in PR-R01–PR-R134 below, including the [48 output cases](#isolated-output-matrix) within the five specified groups. Record inputs, both streams, codes, files, permissions, handles, child counts, surviving workers and actual boundaries exercised by substitutes. Include reverse finish order, interrupted publication and recovery. Resolve failures and outstanding checks before native acceptance. Keep runtime checks out of ordinary CI.

### One Linux run for #27, #29 and #32

- [ ] Follow the [combined checklist](https://github.com/wonmin82/kervlo/issues/29#combined-linux-verification-for-epic-9-and-issue-27) before Epic integration. Obtain separate execution approval for a dedicated non-root account on a physical glibc Linux x86_64 or ARM64 host with Python 3.11+ in the 3.x series, native toolchain and valid existing `n07-linux-local` policy with `dedicated=true`. Reconfirm the reviewed candidate and gates. The operator verifies the PR separately from the CLI's local Git checks.
- [ ] Keep any stdout and stderr captures separate, private and outside the checkout, managed roots and temporary copy. **Raw output can expose credentials, paths and arguments**, including recorded terminals, shared SSH or tmux sessions, CI with a PTY and explicit redirection. For shared development sessions choose `--progress=compact` or `--progress=full`. See [output rules](usage.md#developer-build-output).
- [ ] Discard stale ID variables. Run **`./bin/kervlo dev verify --with-smoke` once**. Save the actual shell status immediately and this invocation’s full ID. The [status-preserving wrapper](usage.md#quick-start-on-a-dedicated-linux-host) is an alternative. No standalone smoke pre-pass, former #15 helper, reused smoke, second suite, rebuild for another mode or automatic cleanup. Retain both roots. AC05, integrated AC19 and AC20 share one ID and generation.
- [ ] Verify one checker with exit 0, 3/3 groups, 8/8 calls and parent `LINUX SMOKE PASS`. Compare commit, tree, ZIP SHA-256, verified copy and cleanup, host, Python and requested, effective and observed LLVM values. Require the verified first log segment and successful handoff before engine entry. Smoke or handoff failure starts zero installs.
- [ ] Require one fresh N07, 26/26 installs with verified locations, receipts, results and audits, functional 27/27, additional 29/29 required of 38 including LLDB launch and attach, and 9/9 [exact initial denials](usage.md#acceptance-verdicts-and-automation). Each pass requires `attempted=true`. Each denial keeps its original reason, `NOT_RUN` and `attempted=false`. No required failure can become an exclusion. Require tests schema 2, policy PASS 56/56, full INCOMPLETE 56/65, `tests.success=false`, engine 0, one automatic independent read PASS/0 on the same published run and committed command PASS/0.
- [ ] Outside immutable evidence, record actual stdout/stderr TTY states, effective mode, visible install progress, one final summary and its ID placement. Credit only observed behavior. Keep the other combinations with their isolated results. Acceptance remains `PENDING`.

### Accepting evidence under AD57 B

1. Before cleanup, establish actual termination from session and host evidence, absence of active operations or surviving workers, released locks and proven recovery. Bind the ID and generation uniquely to this invocation by the current summary, separate stdout or direct session evidence. Check one current human Run line on a terminal or one anchored machine ID on non-TTY stdout when observed. Use `dev runs show ID` and `dev runs logs ID` to check the integrated mode, candidate, ZIP digest, N06, both marker roles and physical identities, originals, bound log ranges, final and completion records. A recent folder, matching SHA, SSH exit, PASS text or successful lookup alone proves no such binding.
2. With all success records valid, inputs unchanged and no contradictions, record **DIRECT** for an observed shell exit of 0. Only if that observation alone is missing, record **COMPLETION_RECORD**, `observed_exit=UNOBSERVED`, why it is missing and how all other conditions were established. Reject any observed nonzero, signal or abnormal termination. Hold ambiguous or incomplete evidence without success-based cleanup. Suspend or withdraw adoption on later contradictions. Preserve actual codes in automation. Never apply this exception to a stage, isolated case, cleanup or reread.
3. Both routes remain **PENDING**. Record the byte length and SHA-256 of each original (`run.json` and `summary.json`). Preview `dev runs clean ID --dry-run`. Obtain separate cleanup approval, recheck checkout, original Python, identity and scope, then run `./bin/kervlo dev runs clean "$id"` for this exact environment only. Observe exit 0. Verify R26, including the retained log marker, `clean.json` equal to that entire marker plus `removed=true`, absence of the environment including any link and unchanged original lengths and hashes. Never purge this evidence.
4. From the same checkout, inspect and use the safe quoted R43 hint from `show` with the original absolute Python, `-I -S -B tools/kervlo_policy.py report-local` and that log directory. Record actual offline exit 0 separately from the automatic read. Reconfirm the reviewed PR head and tree, base, static and isolated results and all post-clean evidence. Record host architecture, Python, identities, observations, counts, exclusions, adoption basis, cleanup, reread and limitations outside the immutable files. Link one redacted record on #30, #29, #32 and #9 explicitly covering #27. Omit raw logs, personal paths and credentials. Adoption grants no merge approval.

Under AD49, a failed or interrupted integrated command, engine, initial reader or completion requires new evidence with a fresh ID after resolution. A new #30 head requires a fresh combined run. Never mix runs. On a verified, unchanged successful run resume only the affected lookup, transcription, separately approved cleanup recovery or reread. Repeat just the offline read if its exit was missed. At Epic integration and again for main or a changed release commit, follow [Epic #9 §10.2](https://github.com/wonmin82/kervlo/issues/9#issuecomment-8127432127). Recheck provenance and mandatory checks, refresh N06 for changed candidates and affected execution evidence for code or package changes. Shared runner changes require a new Linux run. An identical tree alone grants no waiver. Mirror, 65/65 coverage, macOS parity and release readiness remain separate. Defer #17 until Epic #9 reaches main and closes out.

### What the checker measures

The parent compares the complete tracked tree to the index and actual checkout, including ignored extras and hidden changes. It pins HEAD even in a detached or linked worktree. It checks the Git ZIP comment, paths, modes, sizes, blobs and extracted bytes, then checks the copy again before removal. Missing objects, drift or overlapping roots stop verification. No remote, credentials, PR number or manual revision is required. An approved host still needs the normal build inputs and any network access needed by N07.

The checker runs the copied launcher with a private regular file as HOME. The negative name must be absent from the catalog. The first group requires `recipe validate --all` exit 0 with 26 roots and four targets. The second requires `plan llvm --json` exit 0, static schema 1, this Linux architecture, only llvm as root, unique ordered packages, cmake, ninja, zlib and zstd before the final llvm, and all three llvm-bootstrap stages. Compare the explicit string `options.extra_target` to the effective request and prepared plan. Require `plan n06-no-such-recipe --json` exit 1 with that package’s missing TOML diagnosis. In group three, append each of `--al`, `--fun`, `--ac`, `--all` and `--functional --acceptance` separately to `dev build n06-no-such-recipe`. Each must return 2 for that exact abbreviation or conflict. All six errors require empty stdout.

The 600-second monotonic budget includes candidate inspection through the frozen N06 result, excluding ordinary preflight and N07. Git and CLI calls get at most 60 seconds each. The checker stops launching or waiting for probes 20 seconds before the outer deadline to leave time for child recovery, one frame, EOF and final checks. This reserve does not extend the 600-second limit. Independent limits are 16 MiB stdout, 1 MiB stderr and 256 KiB for one framed result including its header. A surviving descendant fails the attempt even after successful recovery. Only proven children qualify for TERM and then KILL, with five seconds per step. Uncertain ownership blocks cleanup and installation.

## Isolated output matrix

**NOT RUN.** These are expected outcomes for separately approved disposable fixtures within #29 groups 04, 15, 21, 22 and 29. Use small controlled install children. Never repeat native installations for this matrix. Keep each observed result separate from static controls and the one Linux run. D01–D14 here belong to #32 only.

Each cell is one case number and its expected effective mode. The column gives stdout then stderr, with `T` for TTY and `N` for non-TTY. For each healthy, allocated case require exactly one human `Run <id>` line in TT and TN or exactly one ASCII `^RUN_ID=[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}$` line in NT and NN, at summary time on stdout only. Check actual stream states independently of the mode. Omitted means no progress option.

| Command | Selection | TT | TN | NT | NN | Runtime |
| --- | --- | --- | --- | --- | --- | --- |
| `dev build` | omitted | 01 raw | 02 compact | 03 compact | 04 compact | NOT RUN |
| `dev build` | compact | 05 compact | 06 compact | 07 compact | 08 compact | NOT RUN |
| `dev build` | full | 09 full | 10 full | 11 full | 12 full | NOT RUN |
| `dev build` | raw | 13 raw | 14 raw | 15 raw | 16 raw | NOT RUN |
| `dev verify` | omitted | 17 raw | 18 compact | 19 compact | 20 compact | NOT RUN |
| `dev verify` | compact | 21 compact | 22 compact | 23 compact | 24 compact | NOT RUN |
| `dev verify` | full | 25 full | 26 full | 27 full | 28 full | NOT RUN |
| `dev verify` | raw | 29 raw | 30 raw | 31 raw | 32 raw | NOT RUN |
| `dev verify --with-smoke` | omitted | 33 raw | 34 compact | 35 compact | 36 compact | NOT RUN |
| `dev verify --with-smoke` | compact | 37 compact | 38 compact | 39 compact | 40 compact | NOT RUN |
| `dev verify --with-smoke` | full | 41 full | 42 full | 43 full | 44 full | NOT RUN |
| `dev verify --with-smoke` | raw | 45 raw | 46 raw | 47 raw | 48 raw | NOT RUN |

The expected totals across 48 cases are **21 compact, 12 full, 15 raw**, with **24 human and 24 machine ID lines**. Record each case’s command, selection, actual pair, effective mode, private stream captures, line endings, update times, marker counts, summary and ID placement, exit, log comparisons and substitutions. Check each case independently before comparing totals. Record failures, unavailable observations and untested boundaries explicitly.

### Assertions and additional boundary cases

**NOT RUN.** Apply the common stream and marker checks to every cell. Exercise boundary variants separately under the same groups. Preserve earlier regressions and PR-R controls, including PR-R13, PR-R14, PR-R38, PR-R42, PR-R71 and PR-R72.

- **22 · D01, D09.** Test both `--progress=VALUE` and `--progress VALUE` on either side of `--with-smoke`, all three values, identical repeats on build and routine verify, default build, `--all`, named and multiple packages, install only, functional and acceptance. Check resource aliases, prefixes, diagnostics independent of mode and routine cleanup only. Check help and [completion candidates](usage.md#native-build-tests). Keep ordinary install and upgrade unchanged. Standalone smoke accepts only no arguments or help. Require exit 2 before Git, policy, root access or allocation for empty, missing, abbreviated, case-changed, arbitrary, `auto` or conflicting choices, repeated integrated execution options even across aliases, repeated smoke switches, bad subcommands, unsupported revision arguments, invalid selectors and cleanup conflicts. Never echo arbitrary progress values. For N06 probes 7 and 8 compare empty stdout and exact 168-byte two-line usage within 229- and 255-byte stderr respectively. Recheck saved pre-#32 evidence.
- **15 · D02, D07, D12.** Resolve the default once from the parent streams. Test unavailable and indeterminate checks as non-TTY and explicit overrides even with redirected stderr. Separate progress, warnings, details and diagnostics on stderr from the one stdout summary. Reject merged-stream parsing. No ID before allocation. Repeat after allocation on success, failure and handled interruption, including failures before any install. Check that integrated smoke failure or handoff failure yields zero installs and no build display. Never repeat doctor, smoke, child or reader output.
- **21 · D07, D10.** Emit a unique synthetic `BUILD_ONLY` marker once in the combined live install pipe. Use distinct per-child variants for primary and auxiliary installs. Require each exactly once on healthy stderr in every effective raw case (including 01, 17 and 33), zero times otherwise and never on stdout. Use distinct private markers `N06_OUT`, `N06_ERR`, `CASE_ONLY`, `POLICY_ONLY`, `PARENT_LOG_ONLY`, `RECEIPT_ONLY`, `DIAGNOSTIC_ONLY` and `REPORT_ONLY` for the excluded streams and records. Require zero of each on both displayed streams in every mode. Check private N07 log bytes, length and SHA-256 against the original feed, including partial lines. Observe write and flush before each display copy. Keep AD51 bounded N06 observations, hashes and lengths with no raw probe retention or free text on success. Preserve the 4 KiB combined excerpt ceiling per failed probe across channels. The current implementation uses fixed codes only.
- **21 · D09, D10, D13.** Split CSI, OSC, CRLF, bare CR, controls, UTF-8, invalid bytes and fake human and machine IDs at read boundaries. Try embedded breaks, large records, empty lines and unterminated tails. With either stream redirected require LF without ANSI or CR in all modes. Check clean boundaries before warning, phase change and summary. In raw allow live text beyond 4,096 bytes, with no added verbosity, synthesized Ninja lines, sampling or replay. In both filtered modes test complete ASCII records of 4,095, 4,096 and 4,097 bytes and partial or non-ASCII input. Allow only trusted names, validated numbers and fixed labels or omission notices. Hide arbitrary suffixes, Build IDs, paths, commands, credential text and unknown data. A filter fault must never enable raw.
- **04 · D03–D05, D09, D11.** Distinguish Kervlo’s `[N/M] new build` ordinal from Ninja first. Track real dependencies and consecutive installs by actual target and generator. Check ordinary `Build` and LLVM `Stage 1/3`, `Stage 2/3` and `Stage 3/3` against the plan. Cover non-Ninja builds, a package named `ninja`, misleading markers and nested output. Require `1 ≤ completed ≤ total ≤ 9,999,999` for the current known invocation. Reject zero, reversed and oversized counts. Check one decimal, rounding near 100% and 100.0% only at equality. Never infer success or ETA. Reset on child, dependency, target, stage or invocation change, reuse, test entry and report reading. Suppress ambiguous, regressing or changed-total counters until a clear context returns. Check monotonic total `HH:MM:SS` across transitions. Full emits every validated update plus plan counts, reuse, stages, recognized configure, compile, link, warnings and package results in order.
- **29 · D06–D08, D12.** Check immediate compact target and stage transitions, concise warnings and changed counters just before and at the 250 ms two-TTY and 30 s redirected intervals. Only compact TT overwrites a line. Check narrow and resized widths, priority for target, stage and counts, and wrapping of detailed lines. Clear or finish progress before the summary. Count wraps and ID within 16 rendered success lines at 80×24, excluding preceding progress. Verify elapsed time, platform, locations, policy expiry, candidate, both N06 counts, N07 verdicts and denominators, saved reader and pending post-clean status where applicable.
- **04, 29 · D13, D14.** Exercise slow, stalled and closed stderr, partial writes, interrupted runs, receipt delays and private log write or flush failures. Bound pending display and disable failed output without losing child drainage, receipt processing, interrupts or deadlines. Mandatory log failure must still fail. Check synchronous callbacks, no extra threads, processes, PTYs, polling of logs or replay, and sole main-thread Linux case entry without existing children. For identical engine and inputs compare plan, Build ID inputs, execution fingerprint, receipt semantics, verdicts, exit and cleanup across modes. Allow per-run IDs and times to differ. Check exits 0, 1, 2 and 130 and actual retained evidence separately.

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
| AD05 | Candidate, begin_smoke and boundary | N04 | NOT RUN |
| AD06 | policy_bytes and Policy.load | N04 | NOT RUN |
| AD07 | prepare, standard_plan and selection_scope | N04 | NOT RUN |
| AD08 | main and run_engine | N03/N04 | NOT RUN |
| AD09 | Command.review, report_local and read_report | N04 | NOT RUN |
| AD10 | stage, finish and commit | N04 | NOT RUN |
| AD11 | Command.display | N04 and layout review | NOT RUN |
| AD12 | dev_progress.Progress and Command.display | N01/N04 | NOT RUN |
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
| AD32 | arguments, finish and Command.cleanup | N04 | NOT RUN |
| AD33 | arguments, child_channel and FailureDiagnostics | N01/N03/N04 and grep | NOT RUN |
| AD34 | arguments, progress_mode, job_overrides and install_flags | N03/N04 | NOT RUN |
| AD35 | validate_result and show | N04 | NOT RUN |
| AD36 | Command.cleanup and manual | N04 | NOT RUN |
| AD37 | manual and apply | N04 | NOT RUN |
| AD38 | arguments, Candidate and execute | N04 and source review | NOT RUN |
| AD39 | standalone and the early main branch | N04 and source review | NOT RUN |
| AD40 | begin_smoke and run_engine | N04 and source review | NOT RUN |
| AD41 | Candidate.__init__ and operator review | source and guide review | NOT RUN |
| AD42 | inventory, check_source, archive and extract | N04 and source review | NOT RUN |
| AD43 | PROBES, observe and matches | N04 and source review | NOT RUN |
| AD44 | Process.run, recover and boundary | N04 and source review | NOT RUN |
| AD45 | process_valid, validate_stages and finish | N04 and source review | NOT RUN |
| AD46 | new_run, integrated_evidence and verify_identity | N04 and source review | NOT RUN |
| AD47 | display and show_verification | N04 and source review | NOT RUN |
| AD48 | Disposable matrix and shared acceptance gates | source and guide review | NOT RUN |
| AD49 | Retry and integration procedure | source and guide review | NOT RUN |
| AD50 | Candidate.git and private archive view | N04 and source review | NOT RUN |
| AD51 | Capture.facts, row and validate_calls | N04 and source review | NOT RUN |
| AD57 | Two-step evidence adoption and retry rules | operator guide review | NOT RUN |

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
| R21 | Candidate.__init__, git and review gate | N04 and source review | NOT RUN |
| R22 | boundary, begin_smoke and install_child | N04 and source review | NOT RUN |
| R23 | stage, process_valid and validate_stages | N04 and source review | NOT RUN |
| R24 | Status-preserving caller and ID extraction | source and guide review | NOT RUN |
| R25 | Pair.inspect, integrated_evidence and verify_identity | N04 and source review | NOT RUN |
| R26 | Pair.validate, cleaned, recheck and manual | N04 and source review | NOT RUN |
| R27 | Approval gates and unchanged static workflow | source and guide review | NOT RUN |
| R28 | fingerprint, run_engine and tests.run_fingerprint | N04 and source review | NOT RUN |
| R29 | inventory, check_source, extract and recheck | N04 and source review | NOT RUN |
| R30 | main, checker and HOME guard | N04 and source review | NOT RUN |
| R31 | Process.drain, accept_frame and validate_calls | N04 and source review | NOT RUN |
| R32 | observe, process_valid and execute | N04 and source review | NOT RUN |
| R33 | prepare, effective target and boundary | N04 and source review | NOT RUN |
| R34 | arguments, main and display | N04 and source review | NOT RUN |
| R35 | CLI option tables and operator guides | source and guide review | NOT RUN |
| R36 | AD57 operator procedure | source and guide review | NOT RUN |
| R37 | create_log, confirm_first, close_log and check_log | N04 and source review | NOT RUN |
| R38 | check_initial_only, check_scope and recovery | N04 and source review | NOT RUN |
| R39 | finish, before_completion, commit and validate_stages | N04 and source review | NOT RUN |
| R40 | observe and matches | N04 and source review | NOT RUN |
| R41 | row, Capture.facts and validate_calls | N04 and source review | NOT RUN |
| R42 | idle, recover, drain and workspace | N04 and source review | NOT RUN |
| R43 | show_verification and quoted paths | N04 and source review | NOT RUN |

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
| AC13 | arguments and main | N04 and source review | NOT RUN |
| AC14 | Candidate and archive validation | N04 and source review | NOT RUN |
| AC15 | PROBES, observe, validate_calls and prepare | N04 and source review | NOT RUN |
| AC16 | Process, boundary, create_log and install_child | N04 and source review | NOT RUN |
| AC17 | integrated_evidence, verify_identity and check_scope | N04 and source review | NOT RUN |
| AC18 | display, safe and typed stream observations | N04 and source review | NOT RUN |
| AC19 | standalone, run_engine and review | N04 and source review | NOT RUN |
| AC20 | AD57, clean proof and operator reread | source and guide review | NOT RUN |

</details>

<details>
<summary>Disposable regression checks 01–30</summary>

| Case | AC | Exercise and expected observation | Runtime |
| --- | --- | --- | --- |
| 01 | 01, 02 | Old commands, unused names, abbreviations and both dry-run/approval orders. Reject invalid forms and never mutate on dry-run. | NOT RUN |
| 02 | 03, 09 | Install-only, functional, focused auxiliary install and diagnostic failure. Check receipts, event-only auxiliary evidence and package logs separately. | NOT RUN |
| 03 | 04, 06 | Matching profile with wrong grant or denial. Stop before install while accepting the exact standard plan. | NOT RUN |
| 04 | 05, 07 | Enter test cases with terminal or redirected progress. Preserve executor constraints, mode-specific progress and one compact final summary. | NOT RUN |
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
| 21 | 07, 09 | Redirect each stream separately with ANSI, CR and spoofed IDs. Check defaults and overrides. Preserve N07 file bytes, enforce AD51 and sanitize displays. | NOT RUN |
| 22 | 13, 19 | Help, completion, exact flags, both orders, duplicates and PR spellings. Routine verify skips N06. Real standalone smoke has no managed or policy effects. | NOT RUN |
| 23 | 14 | Local and detached success, missing Git or objects, wrong root, hidden changes, index tricks, replacement refs, automatic fetching and redirected output inside versus outside the checkout. | NOT RUN |
| 24 | 14 | ZIP comment, inventory, modes, blobs, substitutions, collisions, links, traversal and post-extraction changes, including docs missed by other digests. | NOT RUN |
| 25 | 15, 19 | Eight calls and wrong answers, unexpected acceptance of `--ac` without policy or install effects, generic diagnostics, polluted stdout, LLVM order and every target variant including an ignored AArch64 request. | NOT RUN |
| 26 | 15, 16, 18 | Inconsistent checker 0, malformed frames, hangs, saturated pipes, exact limits, partial hashes, cleanup, first-log write/flush/close/recheck faults and sensitive fragments in every output path. | NOT RUN |
| 27 | 08, 14, 16, 17, 19 | Same-tree HEAD replacement, source, grants, denials or LLVM drift, first and final publication boundaries, child counts, damaged first segment, post-reader failure or interruption and late damage. No fallback or automatic retry. | NOT RUN |
| 28 | 11, 17 | Mixed mode, generation swaps, one-sided damage, key ordering and fingerprint stability. Exercise old tools, zero/one/two originals, initial absence versus later loss, incomplete returns, partial publication and post-clean evidence. | NOT RUN |
| 29 | 17, 18, 20 | TTY combinations, width, ID spoofing, expiry, paths, closed diagnostic pipe and exits 0/1/2/130. Test both AD57 paths, SSH loss, ambiguous IDs, late contradictions, unobserved reread and Python path quoting without environment variables. | NOT RUN |
| 30 | 16, 17, 19 | Reversed completion, parent and child interruption, races, recovery, closed-pipe descendants, lost checker, escaped group and PID reuse. No unrelated signals, unverified deletion or installation on lookup. | NOT RUN |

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
| PR-R05 | 03, 04, 08 / 05 | EngineLoader.get_code, main and compare, N01 measured bytes through commit | Replace reader code during doctor or after snapshot. Require a fresh run. Compare stable dirty sources and stale bytecode. Keep a same-size same-second stale cache for a primary and auxiliary installation child. Compare the bytes compiled by each child to its bound engine snapshot. Include the parent and child entry file itself, changed once before the first snapshot. | NOT RUN |
| PR-R06 | 04, 09, 11 / 03, 09, 17 | standard_plan and selection_scope before new_run, check_scope and check_early_tail for proven early absence | Reject plan drift without ID or roots. Contrast an empty pre-engine failure with later loss of either original. | NOT RUN |
| PR-R07 | 08, 10 / 07, 17, 18 | publish_once and Command.commit, exclusive rename and signal latch | Fail publication on each platform, interrupt on both sides and add an unknown link. Verify readable single-link success after ancillary failure. Check pending signals before the rename and defer handler delivery through the in-memory publication latch. | NOT RUN |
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
| PR-R17 | 06, 12 / 04, 12, 14 | history_level → saved_exclusions → confirmed_labels → check_exclusion, failure_lines input A | Compare old and new v2, implicit and explicit full plans, local nine and mirror eight. Expect one failed LLDB attach and its case log. Keep focused denials, target failures, revocation and failed cleanup visible. Flag contradictory totals. Display the original single-root v2 without either aggregate field using individually verified exclusions. Keep the count mandatory for certification, removal and later formats. On either side of the first count field, compare an unsuccessful primary or auxiliary installation and an interrupted receipt without a diagnostic against a complete selection. Keep activity and verdict checks. Exclude split runs and labeled reports from that display conversion. | NOT RUN |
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

<details>
<summary>PR #30 findings PR-R36–PR-R65</summary>

Use separate approval for the comparisons below. N04 checks changed syntax trees against the live owners. N01 and N03 also protect execution identity and parser registration. A static result never establishes an actual signal, elapsed time, authorization renewal, screen height or deletion outcome.

| Finding | Static path | Approved disposable comparison | Runtime |
| --- | --- | --- | --- |
| PR-R36 | Candidate.git, check_idle, Command.commit, check_scope and recheck | Keep N06 and its hash frozen. Lose Git recovery or idle evidence at each later boundary. Require a separate negative recovery record or indeterminate completion. Block clean and purge with zero, one and two originals, retries and automatic confirmation. | NOT RUN |
| PR-R37 | legacy_identity and legacy_pair | Compare a matched old pair and approved identity tail with summary-only mode, digest, generation and boolean schema. Retain diagnostics and refuse mutation on disagreement. | NOT RUN |
| PR-R38 | process_valid, matches, exact and validate_smoke | Try one-byte positive claims on calls 1 and 3, a missing usage prefix, contradictory exits, groups, times, recovery and cleanup. Reread with a different Python. | NOT RUN |
| PR-R39 | smoke_segment, check_segment and segment_fields | Read the closed first segment without final JSON. Check both timestamps, identities, all expectations, actuals, limits, reasons, hashes and recovery. Omit one field, replace the prefix or exceed the combined limit. | NOT RUN |
| PR-R40 | accept_frame and inspect_copy | Contrast no frame, truncated input and a complete response followed by a hang, signal, mismatched exit or interruption. Retain valid observations. Prevent installation on failure. | NOT RUN |
| PR-R41 | observe, rejection, verdict and probe_detail | Compare invalid JSON, order, missing, null, disallowed and ignored targets and a failed first launch. Check both entry points and history for reason codes without injected paths or IDs. | NOT RUN |
| PR-R42 | ExecutionOption and arguments | Repeat progress, diagnostics, jobs and link jobs with prefixes, short and full forms before and after the mode. Compare valid single uses and routine commands. | NOT RUN |
| PR-R43 | cli, Process.run and Interruption | Interrupt the initial Git launch, drain, recovery and preflight with either signal. Check restoration, no new ID and exit 130 before publication. | NOT RUN |
| PR-R44 | show and failure_lines | Compare pre-engine and zero-child engine stops in list, show and logs. Prefer verified verification output when the summary was never produced. | NOT RUN |
| PR-R45 | history_logs, required_logs and validate_result | Remove one legacy LLDB status and keep sibling paths. Compare a sealed single original with a verified event writer and a replaced writer. | NOT RUN |
| PR-R46 | check_legacy_attempts and history_case_status | Contrast all absent flags, explicit consistent flags, partial omission, false passes, true skips, wrong types and genuine placeholders across both schema versions. Remove every attempt from a split-root functional run and contrast an early single-root record. | NOT RUN |
| PR-R47 | finalize_run, failure_lines and failures | Lose final publication or raw binding after nine denials. Add a real failure. Preserve its example and log without trusting a count or deletion. Repeat PR-R33–35 A–F. | NOT RUN |
| PR-R48 | execution_digest and saved_digest | Compare diagnostic changes alone with job or selection changes. Check recorded commands, both versions, mixed pairs and package identity. | NOT RUN |
| PR-R49 | authorize, Permissions.observe, renew and intersect_permissions | Renew before and after first spawn. Compare continuous shortening and extension with lapse, regrant, key, scope, denial, target and equipment drift through final publication. | NOT RUN |
| PR-R50 | boundary, Candidate.recheck and compare_inputs | Count one engine scan inside each integrated boundary. Change inputs between boundaries and recheck receipt and permission gates. | NOT RUN |
| PR-R51 | validate_smoke and execute | Keep smoke version 1 within management schema 2. Reject an unknown version. | NOT RUN |
| PR-R52 | Command.display | Keep default integrated success within 16 lines at 80 columns. Retain failure-only activity details. | NOT RUN |
| PR-R53 | Process.run and process_valid | Compare ordinary return with a late descriptor, idle or supervision failure. Preserve the observed exit and refuse success. | NOT RUN |
| PR-R54 | validate_result and saved_digest | Change only the summary fingerprint version or a saved execution input. Include legacy installation-only success and failure with the same edited options in both originals. Require indeterminate history and removal refusal, including single-original validation where applicable. | NOT RUN |
| PR-R55 | validate_calls and checker | Contrast a legitimate stop followed by unstarted calls with a skipped tail lacking a stop. Require an explicit timeout before a skipped tail at the deadline. | NOT RUN |
| PR-R56 | diagnostic_guide and failure_lines | Fail publication without a text summary. Offer only an independently verified closed log, never a changed or partial file. | NOT RUN |
| PR-R57 | usage_matches and matches | Compare wrapped parser usage with a short invented prefix and a correct diagnostic. Enforce command-specific grammar and size bounds. | NOT RUN |
| PR-R58 | run_engine and Interruption.check | Interrupt the last preflight input comparison. Expect exit 130 without an ID or run roots. Allow allocation after an uninterrupted comparison. | NOT RUN |
| PR-R59 | idle, Process.run and recover | Compare default SIGCHLD handling with inherited auto-reaping. Require waitable children before the first Git, checker or CLI launch. | NOT RUN |
| PR-R60 | ROOT_USAGE, usage_matches and matches | Keep the correct parser error but replace the command list with a short fake list or swap commands. Accept only the actual ordered list after line wrapping. | NOT RUN |
| PR-R61 | read_plan, persist and apply | Replace the removal record during environment deletion with changed or byte-identical data. Require the approved file and binding before retiring logs. Compare both layouts and a resumed log phase. | NOT RUN |
| PR-R62 | diagnostic_guide and close_log | Fail routine verification publication without a summary. Recheck the closed log before suggesting it. Reject a changed prefix and retain the integrated first-segment fallback. | NOT RUN |
| PR-R63 | retain_home | Try both ID directories as HOME and a nested path in evidence. Reject before store access. Keep the shared lease for normal primary and auxiliary install homes. | NOT RUN |
| PR-R64 | managed_name, managed_id, retain_home and outside | Vary the case of each managed parent and ID on a case-insensitive volume. Preserve denials and leases. Distinguish unrelated names on a case-sensitive volume. | NOT RUN |
| PR-R65 | retain_home and install_aux | Reject legacy logs, tests and nested evidence as HOME. Accept only the primary and auxiliary install homes under the outer run ID and require a shared lock. | NOT RUN |

</details>

<details>
<summary>PR #30 findings PR-R66–PR-R120 and follow-up checks</summary>

N01 traces the final authorization, inventory and publication calls. N02 checks LLVM bootstrap stages. N03 checks argument diagnostics. N04 checks positive and mutated syntax trees. N05 compares required plan names with the catalog. Keep the original numbering for follow-ups. Each runtime comparison requires separate approval.

| Finding | Static path | Approved disposable comparison | Runtime |
| --- | --- | --- | --- |
| PR-R66 | legacy_pair and check_run_binding | Remove or replace a v2 acceptance run fingerprint. Require indeterminate lookup and refuse purge and resume. Retain functional, v1 and approved identity tails. | NOT RUN |
| PR-R67 | before_completion and publication_authority | Expire a host or grant during evidence checks. Compare live renewal with lapse, changed grants and changed initial denials. Preserve both prior zeros and verify.json. Publish no success after loss. Interrupt at the last check. | NOT RUN |
| PR-R68 | report_warning and flush_outputs | Break stderr or its final flush on success, operation failure, usage error and interruption. Preserve exits 0, 1, 2 and 130 without stray stdout. | NOT RUN |
| PR-R69 | history and inspect_history | Mix valid runs with an unfinished marker, invalid date and colliding roots. List readable rows, identify failures and return 1 for inaccessible IDs. Readable indeterminate rows alone return 0. | NOT RUN |
| PR-R70 | manual and check_scope | Repeat clean after proven removal on both schemas. Require intact originals, logs and completion even for a no-op. Reject damage without writes. | NOT RUN |
| PR-R71 | ProgressMirror and install_child | In compact and full, split credentials, headers, URLs, key blocks, ANSI sequences and ID lines across reads. Include oversized lines and unterminated tails. Check bounded presentation and unchanged private bytes. | NOT RUN |
| PR-R72 | CommandParser.error | Inject controls or a machine ID in a rejected option. Preserve usage layout, the fixed N06 errors and exit 2. | NOT RUN |
| PR-R73 | blob, check_source and extract | Check local header sizes, CRC and method against the central directory and reject a gap before another member or the central directory. Reject a stored extent longer than its advertised body even with a matching prefix CRC, a nonempty directory payload and any compressed member. Try early EOF, excess bytes, a wrong OID, replacement, short writes and interruption within a large blob. Require exclusive publication after validation and a full copy recheck. | NOT RUN |
| PR-R74 | check_text | Grow, replace, truncate or rewrite the summary. Reject oversized files before reading. Hash only the declared range and recheck the path. | NOT RUN |
| PR-R75 | unexpected_path and check_source | Compare notes.txt, lib/__pycache__ and editor backups with short authentication phrases, separators, token-like stems, controls and oversized names. Require a recognized parent or root and a fixed omission marker for uncertain leaves. Withhold unknown parents entirely. Keep the rejection and all checkout files. Never echo an untrusted copy path. | NOT RUN |
| PR-R76 | policy_expiry and display | Compare UTC epochs 253402300799 and 253402300800 and a platform conversion error. Keep the ID and all other summary fields. | NOT RUN |
| PR-R77 | standalone and manual | Close stderr before a failed standalone run or break it during interrupted removal. Keep stdout clean and preserve the original failure or interrupt. | NOT RUN |
| PR-R78 | failure_detail | Use a long unbound failure reason. Omit the entire detail before pattern matching. Keep short redacted reasons and affected counts. | NOT RUN |
| PR-R79 | recover, retained_evidence and apply | Interrupt clean after removing the environment, before or after the receipt. Damage logs or completion. Refuse approval and receipt publication, preserving the journal. | NOT RUN |
| PR-R80 | cli | Fail the last buffered stdout write on a successful query. Return failure for undelivered output, preserving committed results and existing errors. | NOT RUN |
| PR-R81 | main and Candidate.engine_snapshot | Place a large unknown file or credential-like symlink under lib before either smoke mode. Require inventory rejection before engine hashing. Suppress raw engine errors and check the deadline while hashing. | NOT RUN |
| PR-R82 | removal_plan, recover and apply | Add an unmanaged log before planning or while awaiting confirmation. Refuse clean before touching the environment, including resume on either schema. | NOT RUN |
| PR-R83 | history, manual and standalone | Start without stdout. Reject undeliverable query results, smoke success and removal previews before any removal. Preserve proven no-op clean. | NOT RUN |
| PR-R84 | engine_digests | Add a sensitive symlink or replace an engine input during integrated preflight. Keep the failure and omit the path even before candidate reinspection. | NOT RUN |
| PR-R85 | Approval gates and N04 | Compare the last numbered finding with the approval range after adding review cases. | STATIC ONLY |
| PR-R86 | observed_row and writer_path | Supply an overlong package or case ID in raw or damaged evidence. Never present it as a log path. Keep bounded valid examples. | NOT RUN |
| PR-R87 | interpreter_warning and ChildReply.feed | Break stderr on the first optional interpreter warning and on the final count. Keep the install, log and receipt valid. A failed private log write, invalid receipt or user interrupt must still propagate. | NOT RUN |
| PR-R88 | Catalog, doctor, prepare and compare_inputs | Introduce a package, symlink or changed recipe between the first inspection, doctor, planning and comparison. Reject unlisted names before resolution. Bound listed reads by the pinned Git object and verify it before decoding. Preserve ordinary catalog errors outside integrated verification. | NOT RUN |
| PR-R89 | CommandParser.error and failure_detail | Compare unsupported password and header arguments and short authentication phrases in damaged reports with the fixed N06 diagnostics and ordinary failures. Omit unsafe details while retaining usage, exit codes, counts and safe log hints. Change only a case or package ID to a credential-shaped token. Check both the first hint and the complete log listing. Also use an unknown build target with a legal name that resembles a credential and an ordinary typo that reaches the same resolver error. Include service token prefixes, long opaque IDs and ordinary hyphenated names. Use both short and long unregistered options, including a value attached to a single dash option. Separate a sensitive option and its value so only the value reaches an invalid ID or subcommand diagnostic. Keep both focused Git targets on a planning denial. Append a credential to the public reason and withhold the reason independently of the target. Omit object-valued reasons and authorization headers with whitespace, quoted keys or punctuation. | NOT RUN |
| PR-R90 | Candidate.catalog_bytes and final validation | Interrupt an integrated installation or test. Keep verifying catalog bytes while sealing installation logs, checking failure receipts and finalizing reports. Check the active smoke deadline and preserve exit 130. | NOT RUN |
| PR-R91 | show, history_start and history_verdict | Compare standard timestamps, levels and acceptance counts with malformed strings, extra policy fields and invalid counter types. Never print raw metadata from damaged originals in list, show or logs. | NOT RUN |
| PR-R92 | legacy_pair and copied_inputs | Keep the v2 run fingerprint and change only the copied host, revision or nested types. Deny status and purge on both inspections. Keep valid v1, functional, installation and approved partial histories. | NOT RUN |
| PR-R93 | check_registry and verify_plan | Compare version 1 with true and 1.0 in either or both copies. Retain the explicit old digest, distinguish a changed contract from an invalid representation. | NOT RUN |
| PR-R94 | history_resolved and check_install_totals | Swap a failed child to PASS with exit 1. Vary planned, attempted, counts, failed logs and completion separately. Keep genuine negative returns, interruptions, auxiliary failures and unresolved diagnostics. Change a failed serial child from one unfinished build to three, or exceed the saved plan with equal starts and completions. Contrast preflight, interruption between builds and a failed final build. Keep counts when the diagnostic is absent. Reject one start during worker or path preflight. Change just the completion count at acquisition, a worker command, staging audit and publication. Keep the ambiguous last scratch cleanup boundary. Move all completed builds past the first primary receipt, with a later success or a failure. Compare a valid prior dependency build followed by reuse. Contrast primary reuse with a zero-count auxiliary receipt and an auxiliary prefix under another run root. Add completed builds to an unstarted row or retain numeric counts without a failed child's cleanup field. Keep exit 0 and interrupt either receipt audit. Check one affected target, the child exit, the receipt and log in both displays and the text summary. Contrast a late interruption after receipt success, a failed receipt and a primary stop without a cause. Remove or null the interrupted receipt after exit 0 while retaining SIGINT. Compare a genuine runner error before the receipt. Increase both counts for a single auxiliary Ninja node to two with the full recipe catalog intact. Reject two starts in the first primary child of a larger plan. Keep the observed exit and receipt failure when a long build ID hides the error text. Compare exits 0, 255 and 256, signals 31, 64 and 999, missing observations and interrupted children. Swap failed and interrupted receipt outcomes without a signal. Preserve the explicit unexpected interruption diagnostic, including a later appended error. | NOT RUN |
| PR-R95 | raw_writer, publish_reports and publication_state | Stop on each create, write, flush, link, close, checkpoint and reread. Contrast no public name, one retained link, confirmed run and unsafe replacement. Distinguish the initial write from its flush. Keep fixed names only and deny completion and removal. | NOT RUN |
| PR-R96 | prepare | Remove or disable llvm, omit extra_target or change its type. Accept an explicit empty effective target. Reject malformed plans before allocation. | NOT RUN |
| PR-R97 | terminal_results and check_exclusion | Add a runner error to an otherwise passing or initially denied case and compare fresh, stored and manual verdicts. Include a focused initial denial outside the exemption set. Alter only its planning time or reason with and without a separate test failure. Keep a genuine interrupted or failed installation reason alongside the exact planning observation. On a late publication interruption, change a focused FTP denial to an earlier interruption before a passing archive case. Compare a real global stop through the last row. Distinguish a later revocation that stopped selection from an authorization loss during this case. A prior loss cannot coexist with execution. Null the first denial at authorization or use in v1 functional, v1 acceptance and v2. Move the v2 time before planning. Drop a current scope or substitute a boolean target. Keep a missing target and a failed host lookup with an empty map. Compare header-redacted reasons, a journal failure and a real interruption. Require all receipts and audits for complete evidence even when the policy failed. | NOT RUN |
| PR-R98 | cli | Fail a directory close after completion but before the return reaches the caller. Preserve committed 0, 1 and 130. Propagate errors before publication. | NOT RUN |
| PR-R99 | private_directory, inventory and remove_tree | Change the auxiliary root alone to 0755 with both homes still private. Reject before either home is touched. Relax primary or auxiliary home or store permissions after approval or before retry. Reject both. Include scratch and sealed installation roots. Require 0700 on the ID roots even after the prompt. Pin other directory modes and allow the owner write bit added during interrupted removal. Allow normal installed subdirectories. | NOT RUN |
| PR-R100 | job_count and job_overrides | Supply sensitive malformed job limits by argument and environment. Preserve the field and range without echoing the value. Compare separate, attached and equals forms, including hidden prefixes. Append an untrusted suffix to a range diagnostic and reject the match. | NOT RUN |
| PR-R101 | engine_entry and engine_digest | Insert a large or blocking engine entry after the inventory. Limit every candidate comparison by Git size, object ID and active checkpoints. Preserve ordinary digests and post-interruption sealing. | NOT RUN |
| PR-R102 | check_log | Change mode from 0600 to 0644 while reading the first segment or the committed prefix. Reject metadata drift, replacement and concurrent appends. Permit an existing valid warning suffix on historical reads. | NOT RUN |
| PR-R103 | check_report_activity, legacy_pair and validate_result | Flip only child_started after a failed receipt with an earlier successful prefix. Reject the inconsistent purge and resume. Compare v1 original success with local reread success. Drop one Rust tool, both for Git 2.56.1, or alter the recorded native target in compact and full provenance. Move one tool to another directory and compare explicit release channels with one unspecified channel. Keep non-Rust installs valid. Add an interrupt marker, a failure or a foreign receipt to an available primary tool in v1 and v2. Compare both readers with a genuine stopped auxiliary audit. Match both v2 verdicts against observed coverage. Flip post-audit, phase, denial, receipt, test success or audit counts separately. Move an attempted LLDB failure into setup or prerequisites. Add an interrupted audit marker without a signal. Compare ordinary failures followed by dispatch with failed post-test audits or failed cleanup followed by dispatch. Keep actual transfer input attempts before execution, setup errors and flagless v1 history. Change only an install-only provenance ID, one tool source hash or its receipt digest, and the installation of a passing case alongside another failure. Include auxiliary receipts and a stopped prefix. Flip only the status of a successful functional run. On a later failure, drop a meter or zero its completed count after a confirmed receipt or case. Interrupt the auxiliary audit after its receipt, then alter the retained ID or remove the consumer attachment meter. Flip an ordinary post-test audit to interrupted without a signal or journal error. Remove all meters from v1 with explicit receipt status. Add a primary runner error before a later child start or flip a failed child's integrity flag without its required error. Apply the same diagnostic checks to the auxiliary child. With a later post-test error, add an error only to the last primary row. Reject the retained attachments, tools and executed cases. Contrast a pre-launch auxiliary denial, ordinary failed child and a stop during preparation. Remove a started tool outcome or its interrupted audit attempt independently. Drop an unavailable tool without an auxiliary installation after another case ran. Keep a genuine stop before preparation. Drop an interrupted post-test audit attempt while retaining all earlier completions. Allow a real error after the final receipt. Check contradictory terminal errors, totals and labels on success, failure and interruption. Flip attachment completion against a saved incomplete reference. Check the order of multiple successful attachments before a stop. Drop the interrupted auxiliary tool outcome after an observed meter stop, its retained receipt between audits, or the audit error alone. Keep a single unfinished serial audit. A first abort cannot leave two unfinished attempts in one phase. Exchange the Ninja references on Meson metadata and build without changing the audit total. Compare single-root and matching registry contracts with an incompatible registry. | NOT RUN |
| PR-R104 | copied_inputs and damage | Add an unknown credential-bearing key to the run alone and then to the summary alone. Reject the pair without printing raw keys, exception text or paths. | NOT RUN |
| PR-R105 | check_host_entries and check_initial_only | Stop before diagnostics creation, then add a directory and host file. Reject removal without matching creation evidence. Contrast legitimately created files, replacements and approved removal tails. | NOT RUN |
| PR-R106 | check_scope and check_report_activity | Replace unresolved cases with an empty or shortened list after a journal failure. Reject deletion and resume without one cleanup record per planned case. Keep genuine unresolved evidence readable. Retain the journal cleanup errors while flipping just the worker or case cleanup flag. Drop only the child error and retain the command-level worker warning. Refuse removal. | NOT RUN |
| PR-R107 | failed_selection, saved_exclusions and check_report_activity | Expire one extra grant on a local build. Preserve the failed selection with no exemptions. Reject a success, nonzero exemption, confirmed label or mismatched verdict on that path. Compare an ordinary verified local plan | NOT RUN |
| PR-R108 | remove_tree and defer_retirement_interrupts | Interrupt before the last identity, at unlink and before rmdir. Check the mask and the journal after split and legacy purges and environment-only clean. Retain unmarked remains on I/O failure | NOT RUN |
| PR-R109 | Command.commit, display and failure_lines | Compare a tuple receipt in the running engine with its sealed JSON array after an LLDB failure. Require identical immediate and later affected counts. Keep uncommitted hints untrusted. | NOT RUN |
| PR-R110 | implicit_receipt, check_dispatch and check_scope | Read a complete pre-receipt_status installation-only history. Contrast mixed forms, missing cleanup, wrong identity and new removal approval. Remove the compact provenance fields, use zero or boolean job counts or retain only one Rust tool. Keep the verified survivors of a previously approved operation | NOT RUN |
| PR-R111 | apply and defer_retirement_interrupts | Interrupt manual clean after environment removal and at the first receipt write. Require either no receipt or a verified complete one on a normal interrupt. Retain rejection of damaged receipts | NOT RUN |
| PR-R112 | attempt and prepare_tools | Deny auxiliary installation at its second grant check before spawn. Seal the unstarted log and preserve the denial. Compare refusal before log creation, writer replacement, close failure and a permitted launch | NOT RUN |
| PR-R113 | check_rejected_plan, saved_exclusions and verdicts | Disable an independent package and contrast a full failed selection with a focused request. Verify the skipped reason, both ordered phases, zero exemptions, actual row counts and the 65-case full denominator. Reject a missing target, a claimed exemption or a PASS on this v2 path. Contrast a v1 all-enabled selection with a disabled Vim, actual command PASS or FAIL, both ordered phases and no full-plan exemption | NOT RUN |
| PR-R114 | run_engine and check_planning | Expire the host policy after planning or exactly at the observed acceptance start. Reject before run.json for builds and verification alike. Check zero originals, no child, early failure evidence and manual recovery. Keep a live start followed by denial at use | NOT RUN |
| PR-R115 | inspect_history and manual | During clean or purge, try a nonprivate unmanaged auxiliary directory with a credential-shaped name. Include preview, approval and recovery. Refuse the entry without printing its name. Preserve fixed approval and recovery guidance | NOT RUN |
| PR-R116 | confirmation, observe_confirmation and check_child_receipt | Stop after a complete child confirmation but before process exit, or interrupt receipt validation. Retain the bounded count and cleanup claim separately. Reject truncated, foreign or oversized claims. Never promote a claim to a verified build or proof of worker recovery. Add an in-range claim to a successful receipt in manual and automatic review | NOT RUN |
| PR-R117 | historical_view and show | Contrast v1 tools before explicit availability, with or without receipt metering, against v1 with an explicit tool outcome. Match the installed reference to the child, sources and journal. Reject mixed generations. Never use the display view to recertify a run or approve removal. Compare a pre-meter Meson and Ninja journal with no post-test field against a mixed journal and a later interrupted auxiliary check without a tool return. Change each source or patch list to null. Check the first-error-only journal at setup, on a first missing receipt and after a retained receipt with a failed final comparison. Compare a late validation failure after an empty error list was copied. Compare failures before worker cleanup was recorded, early single-count success and loss of the first tool event before its outcome. Label unrecorded recovery without granting deletion. For the original single-count journal, keep an unresolved placeholder without an installation reference and a failed receipt without either count. Contrast a malformed reason, a partial count and a later journal missing its reference. | NOT RUN |
| PR-R118 | diagnostic_result and check_diagnostic_entries | Change a package directory, metadata, audit or nested work file between parent collection and initial purge approval. Check primary and auxiliary failures. Preserve unknown replacements and optional absence. Compare a clean operation that retains logs with a partially removed journal and unchanged survivors. Include a host file with no recorded identity. | NOT RUN |
| PR-R119 | history_logs and historical_view | Compare plain and pre-meter test dictionaries. Keep the event path, individual test names and auxiliary result and log paths visible. Ignore an invalid row without losing other safe names. | NOT RUN |
| PR-R120 | supported_python and validate_smoke | Keep the saved interpreter independent of the reader. Reject 3.10 and malformed versions even with matching catalog bytes. Accept 3.11 and later Python 3 releases, including prereleases. Reject leading patch zeroes, empty components and extra numeric segments. Keep a prerelease with a trailing development plus. | NOT RUN |
| PR-R29 | log_status and present | Keep both verified reader hints after losing only run.json in integrated history. Lose complete.json. Distinguish missing, unsafe and present files without granting identity or deletion authority. | NOT RUN |
| PR-R38 | minimum_plan_bytes and matches | Reject 100-byte and 143-byte success claims and short plans for each count, target and stage set. Recheck frames and stored facts. Preserve genuine negative observations. Compare calls 4–6 with the exact piped argparse layout for the recorded Python, splitting the ellipsis onto a third line in 3.11 and 3.12. Swap the hashes for --al and --ac. Calls 7 and 8 require the two-line 168-byte usage and distinct 229- and 255-byte errors. Reject 222 and 248 bytes. | NOT RUN |
| PR-R44 | failure_lines | Omit known uncreated files from immediate hints and retain their explicit history statuses. Compare no original (null selection), one original (bound scope) and two originals (all copied inputs). For running or indeterminate integrated histories, show the role mode without speculative activity. | NOT RUN |
| PR-R50 | run_engine and Command.review | Count one input comparison within each integrated preflight and reader boundary. Preserve separate candidate, receipt and publication checks. | NOT RUN |
| PR-R55 | checker and Process.drain | Run out of probe time after prior successes. Recover and deliver one frame with the observed prefix. Refuse late success. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 32 · PR-R121–PR-R126</summary>

The review covered `d3011b881facd496a8087f509a6385897e182f0f` (tree `67b8e476082c57ef793471de3c84cf3032b8c671`). These are additional disposable checks within the existing groups. Apply the same stream, evidence and execution comparisons as in the [output matrix](#isolated-output-matrix).

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R121 | D03, D04, D11 / 04, 21 | ProgressMirror.activity | Before the real invocation, inject nested CMake build directories and Meson Ninja directories ending in the expected stage or `build` name, then plausible counters. Reject those counters. Verify the actual target and invocation independently, including dependencies, each LLVM stage and successive installs. | NOT RUN |
| PR-R122 | D10, D13, D14 / 04, 21, 29 | install_child and stop_child | Interrupt primary and auxiliary installs. Have the child write a distinct final diagnostic after TERM while the parent drains, including a split and an unterminated tail. Check private bytes and flush before one raw copy on healthy stderr. Keep arbitrary text out of compact and full. Preserve drain deadlines, receipt processing, interruption status and mandatory log failures. | NOT RUN |
| PR-R123 | D07, D10, D13, D14 / 04, 15, 21, 29 | extended.audited, audit_warning and inspection_command | Put paths, credentials, controls and false IDs in weak ELF and env interpreter warnings and uncaptured host tool stderr during parent rechecks. In every mode require fixed warnings only and no tool text. Close or stall stderr. Preserve verdicts, including failure on captured readelf stderr or a missing strong version. Verify ordinary audits and private install logs separately. | NOT RUN |
| PR-R124 | D10, D12, D13 / 15, 21, 29 | Sink.drain and RawMirror.feed | Deliver SIGINT after a successful or partial write before pending bytes are retired, and around decoder tail and line-state updates. Check that the interrupted display never replays bytes or joins a warning or summary to a partial line. Require one summary and ID on working stdout after allocation. | NOT RUN |
| PR-R125 | D09, D10, D13 / 04, 21, 29 | Sink | On Darwin let a second writer fill the pipe after readiness. On Linux supply a writable inherited pipe whose owner differs from the writer and which cannot be reopened. Check delivery on healthy pipes, bounded fallback on stalled pipes, unchanged inherited flags, child drainage and prompt interruption. Include full and raw and compare original private bytes. | NOT RUN |
| PR-R126 | D08, D12 / 15, 29 | Command.display and policy_expiry | Test a 128-character policy ID on a build, routine verification with the local policy and integrated verification. Compare narrow terminals, 80×24 and redirected stdout in every mode. Require the full UTC expiry even when the policy line wraps. Include the largest valid epoch, both ID formats, verdict denominators and the 16-line rendered success limit at 80 columns (AD11, AC18). | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 33 · PR-R122 and PR-R123 follow-up, PR-R127</summary>

The review covered `57d17c9aa1afdf506ee84d0d33b97b686603de47` (tree `579be1d35ada1082a17f0c12cac6166471070343`). Retain the round 32 checks alongside these additional cases.

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R122 | D10, D13, D14 / 04, 21, 29 | stop_child and pump | After TERM, send a malformed private receipt before a final split install diagnostic. Preserve the receipt failure and continue draining within the deadline. Check the later original bytes and flush before exactly one copy on healthy raw stderr. Neither filtered mode may expose arbitrary text. No receipt marker may appear in any display. | NOT RUN |
| PR-R123 | D07, D10, D13, D14 / 04, 15, 21, 29 | probe_stderr, probe, toolchain, process_snapshot, cxx_headers and inspection_command | Have parent probes write distinct markers directly to fd 2 during doctor, host diagnostics, GCC checks and metered and unmetered inspection. Check both verify forms and build where applicable. No marker reaches either public stream in any mode, even before allocation. Stall or close stderr and verify progress remains bounded. Preserve captured stderr checks, tool failure verdicts, ordinary command inheritance and install child logging. | NOT RUN |
| PR-R127 | D03, D04, D09, D11 / 04, 21 | ProgressMirror | Between genuine LLVM stage and counter records inject unrelated `build warning: ...` text. Require the fixed warning in compact and full, no untrusted suffix and the next valid count on the same target and stage. Contrast an actual target or stage transition and a conflicting stage marker. No stale count may survive a lost context. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 34 · PR-R127 follow-up</summary>

The review covered `da88354360640e3248d57dc719f78a3fd3c134a7` (tree `ddaec689b61449afab8793413ef84ff304a8fa50`). Retain the round 33 cases.

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R127 | D03, D04, D09, D11 / 04, 21 | ProgressMirror.describe_line and activity | Between valid LLVM Ninja counters, insert `build warning: second stage uses fallback` and `[note] new build requested`. Require a fixed warning and an uninterrupted count on the same target and stage. Check `[2/5] new build metadata` as Ninja activity without exposing its suffix. A complete installer header takes precedence over Ninja. A conflicting complete header or stage marker must suppress further counts until the next known invocation. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 35 · PR-R128</summary>

The review covered `de494a91189ca5d4c30995a38b2d45b278a5d438` (tree `2dbd4d38c351765530912f0d278740004779d970`). Retain the PR-R20 failure cases.

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R128 | D07, D09, D10 / 02, 04, 21 | Command.display → failure_lines → failures → installation_detail | Put `DIAGNOSTIC_ONLY` only in the private `metadata.json` failure phase of failed primary and auxiliary installs. In all modes require zero copies on either live stream. Omit malformed labels, unplanned packages and mismatched profiles, stages and operations. Retain `source_acquisition` and a planned `llvm/llvm-bootstrap/stage-2/build` without command or path suffixes. Verify unchanged child outcomes, log hints, private evidence, history and verdicts. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 36 · PR-R129 and PR-R130</summary>

The review covered `9a804e0c497d5e72dc450dd40ea2ddbc91947fec` (tree `71d2b4ae8b211c1108f9c23cb18a1faec684101d`).

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R129 | D07, D09, D10 / 02, 04, 21 | Command.finish and installation_detail | After exit 0, send `["RECEIPT_ONLY",0,true]` only on the private receipt channel at EOF. Repeat for a primary and an auxiliary install in every mode. Require no marker on either live stream, including the command reason. Show child exit 0, receipt FAIL and the verified log hint. Check an interrupted receipt, preserve PR-R20 details and compare the original private error, history and verdict. | NOT RUN |
| PR-R130 | D03, D04, D09, D11 / 04, 21 | ProgressMirror.activity and nested_build | After the genuine LLVM build directory notice, insert `cmake --build /other/nested` and then `[1/8] Building nested`. Require no outer count in compact or full. Repeat with quoted commands, Ninja and external project steps, and after an outer ordinal. Contrast an object named `ninja.cc.o` and warning prose. Only a new valid invocation may restore counters after a nested command. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 37 · PR-R125 and PR-R130 follow-up</summary>

The review covered `594a8ebca3d46aeb4cb1f74fda6f0c6211a8bbd1` (tree `62604d71f96dd5cfe10cbd6db61c06c647caf388`). Retain the pipe and nested build cases from rounds 32 and 36.

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R125 | D09, D10, D13 / 04, 21, 29 | Sink | Give stderr a writable blocking terminal that cannot be reopened. Cover exclusive access (`TIOCEXCL`), a different owner and failed `ttyname` lookup. Require delivery on a healthy terminal and bounded writes if a competing writer stalls it after poll. Check unchanged inherited flags, restored signal state, prompt interruption, child drainage and original private bytes in all modes. | NOT RUN |
| PR-R130 | D03, D04, D09, D11 / 04, 21 | ProgressMirror.activity and nested_build | During a valid outer LLVM invocation try `env LOG_LEVEL=warning cmake --build /other/nested` and `cd /tmp/warning && ninja` both alone and as numbered activities. Neither may attribute subsequent nested counters to LLVM. Contrast a genuine `build warning:` diagnostic quoting the same commands. Require the next valid outer count after that diagnostic in compact and full. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 38 · PR-R125 and PR-R127 follow-up</summary>

The review covered `9f8a90cfeb8d0cef73e931e492ce92208b898e07` (tree `70557527ef87b573d4d08e8eee1678970ee029e3`).

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R125 | D09, D10, D13 / 04, 21, 29 | Sink and timed_write | With a blocking pipe or terminal that cannot be reopened and an idle real timer, inherit ignored SIGALRM (`trap '' ALRM`), a blocked SIGALRM or both. Require healthy delivery in every mode, bounded writes on stalls and restoration of the original mask and disposition after success or timeout. Separately check that an active timer, pending alarm or custom handler remains undisturbed. | NOT RUN |
| PR-R127 | D03, D04, D09, D11 / 04, 21 | ProgressMirror.activity | Insert `ninja: warning: premature end of file; recovering` before the first counter and between valid counters in a known invocation. Require only the fixed warning and continued progress on the same target and stage in compact and full, respecting compact refresh limits. A Ninja error or directory switch must still invalidate the old count. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 39 · PR-R131 through PR-R133</summary>

The review covered `37ac7d5108dad31ec8c0bbc7b2959b7d94fbacdc` (tree `af2ea8212e3f1ed24911602e1455ac69b0c9f601`).

| Finding | #32 decisions / #29 groups | Code | Required observation | Runtime |
| --- | --- | --- | --- | --- |
| PR-R131 | D07 / 04, 21, 29 | Progress and ProgressMirror.status | With either stream redirected, advance through LLVM stages, dependency targets and consecutive install children within 30 seconds of a compact counter update. Require immediate transitions without counts. Check just before and at 30 seconds from the last count. Only a changed, current count may appear once the interval expires. Keep full updates unsampled. | NOT RUN |
| PR-R132 | D13, D14 / 04, 21, 29 | Sink, ProgressMirror and RawMirror | Leave 8 KiB of warning lines buffered at child exit. Redirect stderr to a regular file with 3 ms per synchronous write (`O_SYNC`). Require batched delivery of all healthy output within the drain deadline. Repeat with stalled writes and interruption. Check bounded callbacks, private log bytes, receipt processing, exit status and cleanup in every mode. | NOT RUN |
| PR-R133 | D10, D13 / 04, 21, 29 | Sink | Supply a read-only pipe or terminal as fd 2 even when the underlying object can be reopened for writing. Require no writer open and no progress bytes on the input channel in any mode. Check unchanged flags, original private bytes and normal drainage. Repeat with writable stderr and require progress delivery. | NOT RUN |

</details>

<details>
<summary>PR #30 focused review 42 · PR-R134</summary>

The review covered `f088e9a40df582a1baf3a448b65b2fd5551511f2` (tree `01b0389637f20146358e8001e33a12a3cd94d49a`).

| Finding | Code | Required static observation | Runtime |
| --- | --- | --- | --- |
| PR-R134 | N04 diagnostic order in dev_smoke.matches | Follow the [independent source comparisons](#independent-source-comparisons) with unchanged controls exiting 0 before and after. For extension 08, replace `facts["extra_target"] == extra` with `True` and require exit 1 with `R40 dev_smoke.matches`. In a separate copy, replace only `minimum_plan_bytes(facts, arch)` in the length check with `100` and require exit 1 with `PR-R38 dev_smoke.matches`. Keep this second comparison outside the 89 retained and extension sites. | STATIC ONLY |

</details>

## Independent source comparisons

The internal N04 controls compare the real owner and a changed AST in memory. For the independent series, use Python 3.11 with `-I -S -B` on separate source copies outside the checkout. Keep the checker identical. Parse each changed file with the CI grammar, require exactly the intended AST substitution and a distinct resulting AST, and require N04 exit 1 with the expected finding, module and function. Unchanged controls must return 0 before and after. Exclude syntax errors, duplicates, tool failures and unrelated diagnostics. No product imports or fixtures are involved.

For PR-R01–35, the retained 67 sites use the exact module, function and before/after operands of the 67 top-level `review` calls at baseline `67efee8`, in source order. For changed owners, use the corresponding current operand. The checker exit comparison moved to `inspect_copy`. The frame itself has a separate identity control. The summary digest mutation now targets the bounded digest. The ZIP mutation removes the streaming blob check before the exclusive link. The numbers below index that list, independently of execution order. Q–T are included in the 67. The separate extension uses the 22 `freeze_case` calls in source order.

| Series | Sites | Findings and boundaries |
| --- | --- | --- |
| Retained | 1–17 | PR-R01–PR-R14, including two sites each for retry locks, typed evidence and reader propagation |
| Retained | 18–31 | A–C and eleven PR-R15–PR-R20 sites for recovery, auxiliary logs, denials, legacy labels, clean proof and diagnostics |
| Retained | 32–41 | D–F and seven PR-R21–PR-R26 sites for writer identity, home retirement, counts, layout, labels, warnings and receipts |
| Retained | 42–49 | G–I and five PR-R27–PR-R29 sites for seal failures, row filtering, output checks, pending writers, digests, counts, case status and missing originals |
| Retained | 50–57, 66–67 | J–L and seven PR-R30–PR-R32 sites for stopped children, v1 attempts, raw counts, ordering, unresolved returns and running history |
| Retained | 58, 60–62 | M–P, PR-R33–PR-R34 for proven labels, explicit attempts, supported interruption and the denial fallback |
| Retained | 63, 64, 59, 65 | Q–T, PR-R35 for later execution, final validation errors, reverse traversal and package scope |
| Extension | 1–6 | R34, R30 and R29 for exact entry, policy isolation, tree, HEAD, index and ZIP |
| Extension | 7–14 | R40, R32, R31, R41 and R42 for LLVM, diagnostics, complete calls, frame agreement, excerpt suppression and residual children |
| Extension | 15–22 | R22, R37, R28, R25, R39 and R38 for smoke entry, first log, committed prefix, execution binding, mixed hashes, completion and single-original recovery |

All case numbers refer to the [Developer CLI contract](https://github.com/wonmin82/kervlo/issues/29). Epic #9 v1.6 has its own acceptance numbers. PR-R identifiers name implementation findings. The source comparisons provide no native evidence.
