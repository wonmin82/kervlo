# CLI review for Issue 37

The design baseline is `9d87730f543235370beaa0ea0fa16943d5c18aa7`, tree `bc1b4bc2d9e5db9e1dd8b25afb0e9d3ee6bd0c2d`. The implementation inventory uses `2d2a7d0852dd4aa6dd6613fc486a024c1c05d29a`, tree `4d06cbded0c810372ca6bd9ff7afaae1daeae34a`. The PR records the final revision including documentation, runner links and conclusions. The four linked design comments supplied 30 sections. The joined text matched the supplied length and digest.

## Output inventory

The pre-edit scan found 3,218 preliminary candidates. Reindexing the original Git blobs and the implementation with the same expanded search adds generated helpers, parser paths, versioned events, silent preflight and ID delivery paths. The table indexes source **candidates**. It includes guard causes and branches with multiple possible consumers. It cannot establish which nested guards are completely absorbed by an enclosing diagnostic, or that every implicit parser and exception path has been identified. Under §6.3, N₀, N₁, semantic duplicates, omissions and percentage coverage remain **undetermined**. These counts are not a test threshold.

| Revision | Improve | Keep | Fixed format | Indexed | Unassigned keys | Repeated exact keys |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 546 | 1,206 | 1,488 | 3,240 | 0 | 0 |
| Implementation | 708 | 1,212 | 1,565 | 3,485 | 0 | 0 |

The review key combines file, line, handler, branch or safe template and route. ID ranges are in source order with synthetic command cases first. The three counts per file use the column order above. Of the indexed candidates, 2,973 pair directly by source file, handler, branch, route and template ignoring line moves. The other 267 baseline and 512 current candidates include splits, consolidation, additions and removals. The route changes below explain the main groups. Do not treat unmatched rows as proof that a diagnostic was removed.

| Surface | Baseline → current producer and reader | Review decision and verification |
| --- | --- | --- |
| M01, M13 · H01–H29 | kervlo.arguments, argparse → CommandParser, cli_help, setup.sh | Improve help and usage errors. Check required subcommands, option destinations, no-argument paths and first failing parse. The standalone policy tool retains its operator-specific parser. |
| M02 · H16 | bin/kervlo → python_path.sh → setup.sh → cli_setup.setup | Improve menu and setup results. Keep discovery and probing isolated and failed probes silent. Distinguish the saved setting from the link. |
| M03, M04 · H02–H03 | Builder and spawn → Progress, tool_output.Drain | Improve stage transitions and post-resolution counts. Compare the dependency closure to verified reuse and completed publications. |
| M05 · H04–H06 | operate, check_updates, planner.render → console.show_table and rows | Improve human queries. Preserve TSV iteration order separately from table sorting. Check profile failure, upstream failure and empty branches. |
| M06 · H07–H08, H18–H19 | doctor, verify_selection, planner.offline → rows and recipe screens | Improve check, selector and dependency scope. Keep developer doctor silent on both streams. |
| M07 · H09–H11 | apply_selection → Store.activate → deliver | Improve switch outcomes. Inspect no-op, publication boundaries and post-switch delivery failure. |
| M08 · H12–H15 | remove_installations → execute_removal → console.confirm | Improve plans. Compare original selectors and approved full references under the existing lock. Keep single full-ID removal prompt-free. |
| M09 · H20–H29 | dev_engine, dev_progress, dev_records, dev_smoke, dev_runs | Improve filtered progress, verdicts, ID delivery, saved lookup and manual confirmation. Compare child, receipt, policy and reader outcomes independently. |
| M10, M11, M12 | Guard, warning and interrupt handlers → owning command | Keep distinct guard causes. Improve presentation at the boundary. Check partial effects, recovery advice and unchanged state. |
| F01 | build.sh, adapters, spawn, patch → original FDs or install_child | Fixed format. Direct forwarding in ordinary full, bounded suppression in compact, private combined bytes before optional developer raw. |
| F02 · H17 | shellenv, adapters.files, Store.export_targets, llvm_contract.libcxx_launcher → shell | Fixed format. Preserve POSIX code, exec arguments and one-line path helpers. Verify success stdout has no prose. |
| F03 | list, check, plan and dev_records.wire → script or log reader | Fixed format. Keep tabs, order, complete IDs, JSON schema and line endings. Review the version-specific N06 criteria separately. |
| F04 | Installation, audit, receipt and report writers → test_verdicts, local_report and history | Fixed format. Keep bytes, original outcome fields and hashes. Preserve suppressed curl stderr and private capture boundaries. |
| F05 | Probes, tests, static checks and developer channels → respective validators | Fixed format. Replace display-text parsing with Sender and Receiver v1 for plan, reuse, start, stage, invocation, counter, warning and end. Both ends validate context. N06 v3 is required for new records. |
| F06 | Command.display → stdout consumer | Fixed format. Keep full ID once on line one after allocation. No ID before allocation, no retry on uncertain delivery. Historical lookup and path occurrences are separate. |

<details>
<summary>File index and delivery routes</summary>

The labels out and err mean stdout and stderr. Probe, verdict, pipe, record, reader and ci denote captured or internal consumers. Silent means intentionally suppressed. A generated value reaches its shell consumer via code or setting. Some candidates describe the initial source before the consuming boundary chooses a stream.

| Source | Base IDs · I/K/F | Implementation IDs · I/K/F | Categories | Routes |
| --- | --- | --- | --- | --- |
| `bin/kervlo` | b1–b18 · 16/0/2 | c1–c18 · 16/0/2 | F05, M02 | err, probe |
| `checks/n01.py` | b19–b75 · 0/0/57 | c19–c74 · 0/0/56 | F05 | ci |
| `checks/n02.py` | b76–b140 · 0/0/65 | c75–c139 · 0/0/65 | F05 | ci |
| `checks/n03.py` | b141–b193 · 0/0/53 | c140–c193 · 0/0/54 | F05 | ci |
| `checks/n04.py` | b194–b266 · 0/0/73 | c194–c269 · 0/0/76 | F05 | ci |
| `checks/n05.py` | b267–b330 · 0/0/64 | c270–c333 · 0/0/64 | F05 | ci |
| `checks/toml_versions.py` | b331–b341 · 0/0/11 | c334–c344 · 0/0/11 | F05 | ci |
| `lib/adapters.py` | b342–b351 · 0/8/2 | c345–c354 · 0/8/2 | F02, M10 | code, err |
| `lib/apple_server.py` | b352–b362 · 0/11/0 | c355–c365 · 0/11/0 | M10 | err |
| `lib/audit.py` | b363–b526 · 15/147/2 | c366–c531 · 17/147/2 | F05, M10, M11 | err, out, probe |
| `lib/build.sh` | b527–b531 · 0/0/5 | c532–c536 · 0/0/5 | F01 | worker |
| `lib/build_diagnostics.py` | b532–b575 · 1/27/16 | c537–c580 · 1/27/16 | F04, F05, M10, M11 | err, probe, record |
| `lib/build_profiles.py` | b576–b595 · 0/17/3 | c581–c600 · 0/17/3 | F04, M10 | err, record |
| `lib/cli_help.py` | — | c601–c622 · 22/0/0 | M01, M13 | err, out |
| `lib/cli_setup.py` | b596–b626 · 9/20/2 | c623–c650 · 6/20/2 | F04, M02, M10 | err, out, record |
| `lib/console.py` | — | c651–c678 · 28/0/0 | M05, M08, M10 | caller, out, terminal |
| `lib/dev_candidate.py` | b627–b685 · 1/55/3 | c679–c737 · 1/55/3 | F04, M10, M11 | err, record |
| `lib/dev_engine.py` | b686–b762 · 20/35/22 | c738–c817 · 23/35/22 | F01, F04, M09, M10, M11 | child-log, err, out, raw-display, record |
| `lib/dev_process.py` | b763–b772 · 0/9/1 | c818–c827 · 0/9/1 | F05, M10 | err, probe |
| `lib/dev_progress.py` | b773–b792 · 15/4/1 | c828–c850 · 18/4/1 | F05, M09, M10, M11 | err, pipe |
| `lib/dev_records.py` | b793–b938 · 32/95/19 | c851–c984 · 21/95/18 | F04, F05, F06, M09, M10, M11 | err, out, probe, record |
| `lib/dev_runs.py` | b939–b1127 · 44/138/7 | c985–c1189 · 61/137/7 | F04, M09, M10 | err, out, record |
| `lib/dev_smoke.py` | b1128–b1210 · 12/21/50 | c1190–c1266 · 6/20/51 | F05, M09, M10, M11 | err, evidence, out, stderr, stdout |
| `lib/engine.py` | b1211–b1244 · 0/34/0 | c1267–c1300 · 0/34/0 | M10 | err |
| `lib/events.py` | — | c1301–c1346 · 0/0/46 | F05 | event-v1 |
| `lib/gcc_tools.py` | b1245–b1264 · 0/19/1 | c1347–c1366 · 0/19/1 | F05, M10 | err, probe |
| `lib/host_tools.py` | b1265–b1320 · 0/55/1 | c1367–c1422 · 0/55/1 | F05, M10 | err, probe |
| `lib/kervlo.py` | b1321–b1808 · 253/118/117 | c1423–c2029 · 351/118/138 | F01, F02, F03, F04, F05, F06, M01, M03, M04, M05, M06, M07, M09, M10, M11, M12, M13 | child-log, code, compact-drain, err, event-v1, json, out, pipe, probe, raw-display, record, silent, tsv, worker |
| `lib/llvm_contract.py` | b1809–b1809 · 0/0/1 | c2030–c2030 · 0/0/1 | F02 | code |
| `lib/llvm_profile.py` | b1810–b1816 · 0/6/1 | c2031–c2037 · 0/6/1 | F04, M10 | err, record |
| `lib/local_report.py` | b1817–b1838 · 0/17/5 | c2038–c2059 · 0/17/5 | F04, M10 | err, reader |
| `lib/planner.py` | b1839–b1876 · 15/23/0 | c2060–c2093 · 10/24/0 | M05, M06, M10 | err, out |
| `lib/python_path.sh` | b1877–b1890 · 4/0/10 | c2094–c2107 · 4/0/10 | F02, F05, M02 | err, probe, setting |
| `lib/recipe.py` | b1891–b1946 · 13/43/0 | c2108–c2163 · 13/43/0 | M10 | err |
| `lib/removal.py` | b1947–b2013 · 48/19/0 | c2164–c2235 · 49/23/0 | M08, M10, M12 | err, out |
| `lib/resources.py` | b2014–b2029 · 10/6/0 | c2236–c2251 · 10/6/0 | M04, M10 | err, out |
| `lib/rust_tools.py` | b2030–b2061 · 0/32/0 | c2252–c2283 · 0/32/0 | M10 | err |
| `lib/setup.sh` | b2062–b2083 · 21/0/1 | c2284–c2309 · 25/0/1 | F05, M01, M02, M13 | err, out, probe |
| `lib/source.py` | b2084–b2115 · 0/29/3 | c2310–c2341 · 0/29/3 | F04, F05, M10 | err, probe, record |
| `lib/store.py` | b2116–b2311 · 17/170/9 | c2342–c2539 · 19/170/9 | F02, F04, M10, M11 | code, err, record |
| `lib/test_contracts.py` | b2312–b2330 · 0/0/19 | c2540–c2558 · 0/0/19 | F05 | verdict |
| `lib/test_install.py` | b2331–b2370 · 0/0/40 | c2559–c2598 · 0/0/40 | F04, F05 | pipe, record, verdict |
| `lib/test_native.py` | b2371–b2492 · 0/0/122 | c2599–c2720 · 0/0/122 | F04, F05 | probe, record, verdict |
| `lib/test_policy.py` | b2493–b2503 · 0/0/11 | c2721–c2731 · 0/0/11 | F05 | verdict |
| `lib/test_probes.py` | b2504–b2573 · 0/0/70 | c2732–c2801 · 0/0/70 | F04, F05 | probe, record, verdict |
| `lib/test_probes_terminal.py` | b2574–b2615 · 0/0/42 | c2802–c2843 · 0/0/42 | F04, F05 | probe, record, verdict |
| `lib/test_probes_transfer.py` | b2616–b2689 · 0/0/74 | c2844–c2917 · 0/0/74 | F04, F05 | pipe, probe, record, verdict |
| `lib/test_runner.py` | b2690–b2791 · 0/0/102 | c2918–c3019 · 0/0/102 | F04, F05 | record, verdict |
| `lib/test_runtime.py` | b2792–b2881 · 0/0/90 | c3020–c3109 · 0/0/90 | F04, F05 | pipe, probe, record, verdict |
| `lib/test_verdicts.py` | b2882–b3189 · 0/0/308 | c3110–c3417 · 0/0/308 | F05 | verdict |
| `lib/tool_output.py` | — | c3418–c3434 · 7/3/7 | F01, M09, M10, M11 | child-log, compact-drain, err, out, raw-display, worker |
| `tools/kervlo_policy.py` | b3190–b3240 · 0/48/3 | c3435–c3485 · 0/48/3 | F04, F05, M01, M09, M10, M13 | err, out, probe, record |

The three checks/examples TOML files and tools/kervlo_equipment.example.json supply static data. lib/recipe_fields.py defines declarations. lib/test_native_sources.py supplies source strings to the native fixture harness. These files do not directly write CLI output. The harness and generated shell probes are checked at their Python call and capture sites.

</details>

## Static expectations

The following results come from reading design data, AST and source. They are independent of terminal observations.

- P01–P60 give 18 compact, 30 full, 12 raw, 30 TTY headings and 30 non-TTY assignments. For each invocation the four destinations are TT, TN, NT, NN in stdout/stderr order. Only TT is eligible for automatic compact. In CI or with unusable TERM both automatic inputs give four full cells. NO_COLOR changes no cell. Explicit choices survive redirection. The expected ID is the first stdout line with LF only after allocation and successful delivery.
- For each of list and check, explicit table gives 20 table cells. Each automatic input adds two in the normal environment with TT or TN. CI and unset, empty or dumb TERM contribute none. Explicit TSV gives 20 TSV cells. This partitions 160 cases into 48 table and 112 TSV.
- At 39 columns fields separate, at 40 alignment starts, at 60 margins increase and at 80 help reaches its cap. Check 58–65 in both directions, 79/80 and 181 separately. Unknown width permits only static fallback. Korean wide characters, combining marks and controls require cell measurement after escaping. Actual terminal grapheme behavior remains open.
- The 29 original help blocks were measured against every width from 40 to 120. H01 has a maximum of 79 cells and H16 has 39. H16 is fixed. Other original blocks describe the wide layout. Measurement of those strings does not establish wrapped product output.

<details>
<summary>Developer cells and reference screen measurements</summary>

| Invocation | Input | TT · heading | TN · heading | NT · assignment | NN · assignment |
| --- | --- | --- | --- | --- | --- |
| `dev build` | Omitted | P01 compact | P02 full | P03 full | P04 full |
| `dev build` | `compact` | P05 compact | P06 compact | P07 compact | P08 compact |
| `dev build` | `full` | P09 full | P10 full | P11 full | P12 full |
| `dev build` | `raw` | P13 raw | P14 raw | P15 raw | P16 raw |
| `dev verify` | Omitted | P17 compact | P18 full | P19 full | P20 full |
| `dev verify` | `compact` | P21 compact | P22 compact | P23 compact | P24 compact |
| `dev verify` | `full` | P25 full | P26 full | P27 full | P28 full |
| `dev verify` | `raw` | P29 raw | P30 raw | P31 raw | P32 raw |
| `dev verify --with-smoke` | Omitted | P33 compact | P34 full | P35 full | P36 full |
| `dev verify --with-smoke` | `compact` | P37 compact | P38 compact | P39 compact | P40 compact |
| `dev verify --with-smoke` | `full` | P41 full | P42 full | P43 full | P44 full |
| `dev verify --with-smoke` | `raw` | P45 raw | P46 raw | P47 raw | P48 raw |
| `dev build` | `auto` | P49 compact | P50 full | P51 full | P52 full |
| `dev verify` | `auto` | P53 compact | P54 full | P55 full | P56 full |
| `dev verify --with-smoke` | `auto` | P57 compact | P58 full | P59 full | P60 full |

The maxima below count ASCII cells of the design examples, including any displayed command. All 174 entries agree with the supplied reference. Across all 2,349 width and screen pairs, 168 include at least one line reaching or exceeding W. There are 224 such lines, including indivisible paths and commands. This is a list of review cases, not evidence that every wrap is acceptable.

| Appendix C screen | 40 | 48 | 60 | 80 | 100 | 120 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C.1 Install complete | 37 | 44 | 59 | 62 | 62 | 62 |
| C.2 LLVM build in progress | 38 | 46 | 59 | 77 | 77 | 77 |
| C.3 Installed builds | 38 | 38 | 53 | 53 | 53 | 53 |
| C.4 Upstream versions | 34 | 34 | 59 | 59 | 59 | 59 |
| C.5 Final verification summary | 48 | 48 | 48 | 64 | 64 | 64 |
| C.6 Missing prerequisite | 29 | 40 | 44 | 44 | 44 | 44 |
| C.7 External build tool failure | 35 | 45 | 49 | 49 | 49 | 49 |
| C.8 Installation receipt failure | 48 | 48 | 48 | 63 | 63 | 63 |
| C.9 Removal confirmation | 68 | 68 | 68 | 68 | 68 | 68 |
| C.10 Invalid argument | 39 | 46 | 50 | 73 | 73 | 73 |
| C.11 Conflicting options | 39 | 39 | 59 | 59 | 59 | 59 |
| C.12 Setup usage error | 38 | 38 | 38 | 38 | 38 | 38 |
| C.13 Recipe validation | 33 | 33 | 37 | 37 | 37 | 37 |
| C.14 Planning failure | 39 | 42 | 46 | 46 | 46 | 46 |
| C.15 No installed builds | 21 | 21 | 23 | 23 | 23 | 23 |
| C.16 Unknown profile state | 36 | 36 | 51 | 51 | 51 | 51 |
| C.17 Partial query failure | 36 | 36 | 59 | 59 | 59 | 59 |
| C.18 Protected removal | 68 | 68 | 68 | 68 | 68 | 68 |
| C.19 Cancelled removal | 68 | 68 | 68 | 68 | 68 | 68 |
| C.20 Interrupted install | 31 | 31 | 33 | 33 | 33 | 33 |
| C.21 Already active | 38 | 38 | 40 | 40 | 40 | 40 |
| C.22 CLI link failure | 39 | 41 | 57 | 57 | 57 | 57 |
| C.23 Ambiguous build ID | 36 | 36 | 40 | 40 | 40 | 40 |
| C.24 Profile rollback | 68 | 68 | 68 | 68 | 68 | 68 |
| C.25 Repeated warning | 35 | 46 | 54 | 54 | 54 | 54 |
| C.26 Historical failure lookup | 48 | 48 | 52 | 62 | 62 | 62 |
| C.27 Long name and full ID | 64 | 64 | 64 | 78 | 78 | 78 |
| C.28 Conflicting test levels | 39 | 45 | 53 | 79 | 89 | 89 |
| C.29 Missing command | 34 | 34 | 38 | 38 | 38 | 38 |

</details>

## Acceptance trace

R01–R03 cover confirmation and outcomes, R04 separates events from collection, R05–R08 cover screens and evidence, and R09–R12 cover queries and cleanup. The table links the implementation to the design decisions, changes and visual criteria. Each finding records a source comparison or an independent calculation. File names without an extension refer to Python modules under lib. Methods in the dispatcher belong to lib/kervlo.py.

All runtime cells mean **NOT RUN (separate runtime authorization required)**. T covers terminals, resizing, time, CI PTYs, tmux, iTerm2 and SSH. B covers observed bytes, argument handling, delivery and exit codes. S covers state, locks, revalidation and recovery. P covers process lifecycle, concurrency, logs, fingerprints and native evidence. A is a static audit gap independent of execution. Native coverage is pending on macOS and glibc Linux, each on ARM64 and x86-64. Linux-only smoke and standard local policy checks remain restricted to their approved Linux environments. No runtime coverage is inferred from static CI.

| AC | Decisions and checks | Area | Requirement | Static method and finding | Pending |
| --- | --- | --- | --- | --- | --- |
| AC01 | D01, D24, D26, C11 | M03 M09 | Auto progress | console.progress_mode reads INTERACTIVE from the initial OUT, ERR and launcher flags. N04 checks the inputs. | T |
| AC02 | D01, D09 | M01 M04 | Styles and refresh | bin/kervlo normalizes TERM, CI and NO_COLOR before env -i. console.paint and ProgressMirror.tick have separate gates. N03 checks isolation. | T |
| AC03 | D01, D20, D23 | M02 F02 | Python and shell code | setup.sh probes before cli_setup.setup publishes. main calls write_stdout only after shellenv completes generation. | B |
| AC04 | D02, D03 | M03 | Shared graph | Builder.plan_roots and resolve use dependency order and set unions. The empty-store example needs 3 + 12 = 15 unique identities. Actual store counts remain unobserved. | S |
| AC05 | D03, D05 | M03 | Reuse accounting | Builder.resolve constructs required and pending before the difference used for reusable. It includes recorded runtime dependencies and excludes unnecessary build tools. | S |
| AC06 | D03, D04 | M04 | Bootstrap order | engine.LLVM_STAGES drives Builder.install. Each stage obtains parallelism before running commands. No later stage follows a raised error. | P |
| AC07 | D04, D09 | M04 | Time and waits | console.elapsed uses unbounded integer hours. Drain.wait checks monotonic time at worker waits. Long synchronous steps have no monitor. | P |
| AC08 | D05 | M03 M07 | Activation scope | update_packages separates public requests and private results. apply_selection compares the existing mapping before any switch. | S |
| AC09 | D06 | M03 M10 | Failure scope | Progress.report_failure uses preflight_failed, needs, pending and completed. It excludes interrupts and common errors from new build failures. | S |
| AC10 | D06, C03 | M07 M12 | Publication state | Builder.installation_state and Store.switch_outcome retain distinct publication, cleanup and unknown states. Rendering consumes the result. | S |
| AC11 | D07 | M09 | Child continuation | dev_engine.attempt returns runner errors separately. run_engine retains stop checks and dev_records.failures distinguishes outstanding work. | P |
| AC12 | D07, D20, C04 | F01 F04 | Original log | N04 follows install_child and stop_child through write, flush and console. attempt seals diagnostics separately from child status. | P |
| AC13 | D04, D07, C03 | M12 | Interrupts | spawn retains leader pinning, drain_worker, wait and group confirmation. stop_child has a separate timed shutdown path. | P |
| AC14 | D08 | M06 M08 | Counts | doctor.fail records one failed check across affected roots. verify_selection.summary subtracts selected builds from dependency scope. clean counts only cleanup targets. | S |
| AC15 | D08, D20, D22, D27, C17 | M05 F03 | Readable results | operate retains recipe and installed rows on profile failure. check_updates handles empty and partial results. show_table tests whole-section fit. | B |
| AC16 | D11, D19 | F02 F04 | Persistent IDs | Compared store.ID, BUILD_DIR and PROFILE with parse_selector. Only CLI parsing admits shorter IDs. | S |
| AC17 | D12, D14 | M05 | Unique lengths | removal.display_ids sorts by name and ID. Adjacent common prefixes give each maximum, with floor seven and a duplicate guard. | S |
| AC18 | D13 | M07 | Prefix matching | select_exact uses string prefixes on full validated references. A length of 64 implies equality and leading zeros stay significant. | S |
| AC19 | D13 | M13 | Syntax order | arguments calls validate_targets and parse_selector before main obtains the store snapshot or catalog. Invalid tokens report their position. | B |
| AC20 | D15, D16 | M10 | Missing or ambiguous | exact_build and verify_selection.resolve read all versions for the requested name. Zero and multiple matches raise distinct errors. | S |
| AC21 | D14–D16 | M10 | Incomplete inventory | display_ids must complete before selection. Ambiguous takes the first 16 only after calculating lengths for the full set. | S |
| AC22 | D17 | M07 | Activation duplicates | validate_targets uses package names for activation. operate builds the entire changes mapping before apply_selection. | S |
| AC23 | D17 | M06 | Overlapping verification | verify_selection deduplicates full keys after lookup. A scoped error passes through recheck before continuing. | S |
| AC24 | D17, D18, C01 | M08 | Removal duplicates | Parser rejects repeated input. resolve_targets marks a second resolved reference unresolved. execute_removal blocks before confirmation. N01 checks both guards. | S |
| AC25 | D10, D18, C01 | M08 | Prefix approval | remove_installations marks prefixes as bulk. execute_removal checks retained profiles, external consumers and each exact target before approval. | S |
| AC26 | D10, D18, C01 | M13 | Bypass prevention | validate_targets rejects yes plus a prefix outside dry run. remove_installations repeats the guard before mutation. | B |
| AC27 | D10, D18, C02 | M08 M09 | Prompt visibility | N01 and N04 trace console.confirm through terminal identity checks, plan replay and flushed prompt before readline in both cleanup paths. | T |
| AC28 | D17, D18, C01 | M08 | Revalidation | operate uses a shared verify lock. Removal uses the inverse of dry_run. The approved inventory and profile set are compared before writes and staging verifies each entry. | S |
| AC29 | D11, D19, D20, C14 | F04 F05 | Execution identity | N04 checks Builder.plan_build and test_verdicts.execution_digest. Worker leases and environment omit display settings. Changing the engine changes source digests. | P |
| AC30 | D21, D22 | F03 F06 | Reusable selectors | operate keeps the build tuple after the status in TSV. Field four is the stored ID. See the checked-status example in usage.md. | B |
| AC31 | D23, D24, D26, D27, C13 | M13 | Exact options | CommandParser filters new abbreviations. DisplayOption distinguishes omission from conflicting explicit choices. argparse checks lowercase choices. | B |
| AC32 | D02, D25 | M05 M07 | Trustworthy IDs | Only full inventory goes through display_ids. apply_selection uses both complete references to distinguish equal versions. | S |
| AC33 | D07, D20, D24, D26, D28, C11, C16 | M09 F06 | Developer matrix | Inspected Progress selection and Command.display against the 60 Appendix A.5 cells below. Stdout alone selects the heading. | T |
| AC34 | D06, D07, C03 | M10 M12 | Delivery failures | console.deliver checks length and flush. apply_selection identifies confirmed switches. Command.cleanup follows publication and manual cleanup propagates errors. | B |
| AC35 | D07, D20, D30, C04, C12 | M09 F01 | Raw boundary | Progress.child selects RawMirror only for raw. Receiver checks ASCII and length before JSON. The limit excludes LF and partial EOF is rejected. | P |
| AC36 | D04, D09, C05 | M09 | Counter cadence | ProgressMirror.tick uses a quarter second for overwrites and a run-wide 30-second deadline for changed static counters. Other events reset the line. | P |
| AC37 | D07, C06 | M09 | Final verdict | attempt distinguishes a failed receipt after child success. Command.summary reads the committed result. dev_runs.show reports lookup separately. | P |
| AC38 | D03, D04, D08, C07 | M04 M05 | Trusted numbers | Builder.install sends effective limits. Drain.observe and Protocol.accept constrain counters. ProgressMirror.tick reserves 100 percent for equality. check_updates compares release candidates. | P |
| AC39 | D09, C08 | M01 M05 | Width boundaries | console.width, visible, cells and rows separate measured width and fallback. Static reasoning covers 97-cell names with versions, 113-cell selectors and 100-hour times. | T |
| AC40 | D23, D24, C09 | M01 M13 | Help precedence | arguments preserves required root and recipe subcommands, intermediate developer help and the standalone smoke guard. prepare_setup handles H16 separately. | B |
| AC41 | D23, C10 | M01–M13 F01–F06 | Inventory | Open. The source index below distinguishes sites and delivery candidates. Exception fan-out and semantic duplicates remain unmeasured. | A |
| AC42 | D23, C10 | M01–M13 | Revision evidence | The baseline and code revisions are below. The PR holds the final tree and Actions results. The inventory gate remains open. | A |
| AC43 | D26, C11 | M03 M09 | Environment exceptions | Launcher checks nonempty CI literally. Both 0 and false disable automatic compact. Width and color do not enter progress_mode. | T |
| AC44 | D07, D26, C12 | M09 | No raw fallback | Progress.child returns a quiet mirror on protocol initialization failure. Receiver drops detail on invalid input. Neither path selects raw. | P |
| AC45 | D24, D26, C13 | M13 | Developer repeats | ExecutionOption records destinations across the entire parse. Integrated mode checks repeats after parsing, including inherited aliases. | B |
| AC46 | D07, D11, D20, C14 | F04 F05 F06 | Isolation | main redirects internal doctor to the null device. install_child adds a dedicated descriptor only to the child environment. N03 and N04 inspect internal launches. | P |
| AC47 | D21, D24, D26, C15 | M01 | Migration | Checked H02–H05, H21 and H23 against arguments, README and usage.md. Completion guidance separates query values and developer-only raw. | B |
| AC48 | D26, C16 | M09 | P01–P60 | Compared each supplied cell with stream eligibility, explicit overrides and stdout ID syntax. Counts below refer to design data. | T |
| AC49 | D27, C17 | M05 | Query matrix | Crossed two commands, four inputs, four stream pairs and five environments. Checked query_format against the independent partition below. | T |
| AC50 | D20, D22, D27, C17 | F03 | Query bytes | Compared baseline print fields with operate and check_updates. Empty TSV emits no headings or placeholder rows. Table messages stay separate. | B |
| AC51 | D28, C18 | F06 | ID delivery | Command.display finishes progress before the heading. Its error handler discards the failed stream and does not resend the identifier. | B |
| AC52 | D28, D32, C18 | M09 F06 | Forged IDs | RawMirror prefixes logical lines after incremental decoding and CR normalization. dev_records.safe neutralizes ID text. Neither edits logged bytes. | P |
| AC53 | D29, C19 | M13 | Usage errors | CommandParser.error passes fixed diagnoses to command_error. Bash setup has its own plain block. Main handles operational exceptions separately. | B |
| AC54 | D29, C20 | F05 | Eight probes | dev_smoke.PROBES keeps groups 1, 2 and 5 with exits 0/0/1/2/2/2/2/2. observe, matches and row check text, opposite streams and structured LLVM output. | B |
| AC55 | D29, D20, C20 | F04 F05 | Version binding | accept_frame and begin_smoke require v3. integrated_evidence reconstructs the first log segment with the bound version. check_scope reads completion before deletion. | S |
| AC56 | D30, C21 | F05 | Event origin | events.Pipe provides a separate child writer. Protocol checks kind, phase and serial. The filtered feed does not parse combined child output. | P |
| AC57 | D30, C21 | F05 | Framing and loss | Sender bounds pending writes. Receiver checks split records, duplicate keys, sequence and EOF. required_streams excludes optional detail from waiting. | P |
| AC58 | D31, C22 | M04 F01 | Direct or drained | Drain.options leaves ordinary full descriptors alone. Compact drains worker and patch pipes and only surfaces recognized warning counts. | P |
| AC59 | D31, C22 | M04 M12 | Concurrent output | Drain.wait services both readable streams. consume discards oversized lines. spawn uses existing stop and reap ordering. Load and signal behavior remain unobserved. | P |
| AC60 | D20, D32, C17, C18, C19, C22 | M01–M13 | Semantic roles | Reviewed console.role, heading, show_table and render_help. Shared styles leave protocol data alone. Legacy diagnostics still need exhaustive classification. | T |
| AC61 | V01, D10, D18, AC25, AC27 | M08 | Visible scope | removal_plan uses the resolution mapping and removal order. confirm replays the same scope on a matching stderr. Blockers bypass the prompt. | T |
| AC62 | V02, D15, AC20–21 | M10 | Ambiguity guidance | Ambiguous groups cause and matches before Next. The list command is indivisible and the handler exits with failure. | T |
| AC63 | V03, D27, AC15, AC39 | M05 | Narrow checks | show_table derives widths from headers and records. In the example 2 + 7 + 2 puts status at 12, and 4 + 7 + 6 + 2 puts Upstream at 20. | T |
| AC64 | V04, D09, AC02, AC40 | M01 | Help styles | Inspected root_help groups, option spans and heading. The metadata contains nine warnings. H16 has no style path. | T |
| AC65 | V05, D07, AC37, AC52 | M09 | Policy scope | Command.summary marks policy scope and places N07 beside Full. The 80-column reference has 16 rows including ID, pending cleanup and both paths. | T |
| AC66 | V06, D06, AC53–54 | M10 M13 | Blank lines | MissingRecipe includes a separator before Next. command_error uses consecutive rows. expected_bytes includes the required blank line in call 3. | B |
| AC67 | V07, D29, AC40, AC54–55 | M01 F05 | Test-level usage | ROOT_USAGE includes COMMAND and ARGS. N06 call 8 retains both levels. The two diagnostic templates and expected lengths differ for 7 and 8. | B |
| AC68 | V08, D32, AC60 | M04 M05 | Build roles | show_table styles the header independently of role. Builder.execute emits Built only after installation returns. | T |
| AC69 | V09, D09, AC39 | M03 | Resizing | apply_selection reduces interfield gaps before dropping fields. rows reserves the next wider margin for copyable values near 60 columns. | T |
| AC70 | V10, D09, AC37, AC51 | M09 F06 | Copyable paths | Command.summary supplies the actual ID in both paths. A 48-cell value plus the 16-cell summary prefix requires width 65 including the spare cell. | T |
| AC71 | V11, D09, AC39 | M01–M13 | Reference measurements | All 174 maxima agree with Appendix C. Removal at width 40 has 12 logical and 13 estimated displayed rows. | T |
| AC72 | V12, D23, AC40–42 | M01–M13 | Screen comparison | Compared the 29 command paths and 29 execution references. H16 is fixed and H25 has an example. Candidate terminal renderings remain unobserved. | T |
