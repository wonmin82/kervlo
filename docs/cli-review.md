# CLI review for Issue 37

The design baseline is `9d87730f543235370beaa0ea0fa16943d5c18aa7`, tree `bc1b4bc2d9e5db9e1dd8b25afb0e9d3ee6bd0c2d`. The implementation inventory uses `1592f0207d60fc3e421f813f4ccef07c947710ae`, tree `0c4534702273923eb72c139a2ad509af352f4718`. The PR records the final revision including documentation, runner links and conclusions. The four linked design comments supplied 30 sections. The joined text matched the supplied length and digest.

## Output inventory

The pre-edit scan found 3,218 preliminary candidates. Reindexing the original Git blobs and the implementation with the same expanded search adds generated helpers, parser paths, versioned events, silent preflight and ID delivery paths. The table indexes source **candidates**. It includes guard causes and branches with multiple possible consumers. It cannot establish which nested guards are completely absorbed by an enclosing diagnostic, or that every implicit parser and exception path has been identified. Under §6.3, N₀, N₁, semantic duplicates, omissions and percentage coverage remain **undetermined**. These counts are not a test threshold.

| Revision | Improve | Keep | Fixed format | Indexed | Unassigned keys | Repeated exact keys |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 545 | 1,207 | 1,488 | 3,240 | 0 | 0 |
| Implementation | 708 | 1,212 | 1,573 | 3,493 | 0 | 0 |

The review key combines file, line, handler, branch or safe template and route. ID ranges are in source order with synthetic command cases first. The three counts per file use the column order above. Of the indexed candidates, 2,972 pair directly by source file, handler, branch, route and template ignoring line moves. The other 268 baseline and 521 current candidates include splits, consolidation, additions and removals. The route changes below explain the main groups. Do not treat unmatched rows as proof that a diagnostic was removed.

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
| `checks/n04.py` | b194–b266 · 0/0/73 | c194–c271 · 0/0/78 | F05 | ci |
| `checks/n05.py` | b267–b330 · 0/0/64 | c272–c335 · 0/0/64 | F05 | ci |
| `checks/toml_versions.py` | b331–b341 · 0/0/11 | c336–c346 · 0/0/11 | F05 | ci |
| `lib/adapters.py` | b342–b351 · 0/8/2 | c347–c356 · 0/8/2 | F02, M10 | code, err |
| `lib/apple_server.py` | b352–b362 · 0/11/0 | c357–c367 · 0/11/0 | M10 | err |
| `lib/audit.py` | b363–b526 · 15/147/2 | c368–c533 · 17/147/2 | F05, M10, M11 | err, out, probe |
| `lib/build.sh` | b527–b531 · 0/0/5 | c534–c538 · 0/0/5 | F01 | worker |
| `lib/build_diagnostics.py` | b532–b575 · 1/27/16 | c539–c582 · 1/27/16 | F04, F05, M10, M11 | err, probe, record |
| `lib/build_profiles.py` | b576–b595 · 0/17/3 | c583–c602 · 0/17/3 | F04, M10 | err, record |
| `lib/cli_help.py` | — | c603–c624 · 22/0/0 | M01, M13 | err, out |
| `lib/cli_setup.py` | b596–b626 · 9/20/2 | c625–c652 · 6/20/2 | F04, M02, M10 | err, out, record |
| `lib/console.py` | — | c653–c680 · 28/0/0 | M05, M08, M10 | caller, out, terminal |
| `lib/dev_candidate.py` | b627–b685 · 1/55/3 | c681–c739 · 1/55/3 | F04, M10, M11 | err, record |
| `lib/dev_engine.py` | b686–b762 · 20/35/22 | c740–c819 · 23/35/22 | F01, F04, M09, M10, M11 | child-log, err, out, raw-display, record |
| `lib/dev_process.py` | b763–b772 · 0/9/1 | c820–c829 · 0/9/1 | F05, M10 | err, probe |
| `lib/dev_progress.py` | b773–b792 · 15/4/1 | c830–c852 · 18/4/1 | F05, M09, M10, M11 | err, pipe |
| `lib/dev_records.py` | b793–b938 · 32/95/19 | c853–c986 · 21/95/18 | F04, F05, F06, M09, M10, M11 | err, out, probe, record |
| `lib/dev_runs.py` | b939–b1127 · 44/138/7 | c987–c1191 · 61/137/7 | F04, M09, M10 | err, out, record, terminal |
| `lib/dev_smoke.py` | b1128–b1210 · 12/21/50 | c1192–c1268 · 6/20/51 | F05, M09, M10, M11 | err, evidence, out, stderr, stdout |
| `lib/engine.py` | b1211–b1244 · 0/34/0 | c1269–c1302 · 0/34/0 | M10 | err |
| `lib/events.py` | — | c1303–c1348 · 0/0/46 | F05 | event-v1 |
| `lib/gcc_tools.py` | b1245–b1264 · 0/19/1 | c1349–c1368 · 0/19/1 | F05, M10 | err, probe |
| `lib/host_tools.py` | b1265–b1320 · 0/55/1 | c1369–c1424 · 0/55/1 | F05, M10 | err, probe |
| `lib/kervlo.py` | b1321–b1808 · 253/118/117 | c1425–c2037 · 354/118/141 | F01, F02, F03, F04, F05, F06, M01, M03, M04, M05, M06, M07, M09, M10, M11, M12, M13 | caller, child-log, code, compact-drain, err, event-v1, json, out, probe, raw-display, record, silent, tsv, worker |
| `lib/llvm_contract.py` | b1809–b1809 · 0/0/1 | c2038–c2038 · 0/0/1 | F02 | code |
| `lib/llvm_profile.py` | b1810–b1816 · 0/6/1 | c2039–c2045 · 0/6/1 | F04, M10 | err, record |
| `lib/local_report.py` | b1817–b1838 · 0/17/5 | c2046–c2067 · 0/17/5 | F04, M10 | err, reader |
| `lib/planner.py` | b1839–b1876 · 15/23/0 | c2068–c2101 · 10/24/0 | M05, M06, M10 | err, out |
| `lib/python_path.sh` | b1877–b1890 · 4/0/10 | c2102–c2115 · 4/0/10 | F02, F05, M02 | err, probe, setting |
| `lib/recipe.py` | b1891–b1946 · 13/43/0 | c2116–c2171 · 13/43/0 | M10 | err |
| `lib/removal.py` | b1947–b2013 · 47/20/0 | c2172–c2243 · 49/23/0 | M08, M10, M12 | err, out, terminal |
| `lib/resources.py` | b2014–b2029 · 10/6/0 | c2244–c2259 · 10/6/0 | M04, M10 | err, out |
| `lib/rust_tools.py` | b2030–b2061 · 0/32/0 | c2260–c2291 · 0/32/0 | M10 | err |
| `lib/setup.sh` | b2062–b2083 · 21/0/1 | c2292–c2317 · 25/0/1 | F05, M01, M02, M13 | err, out, probe |
| `lib/source.py` | b2084–b2115 · 0/29/3 | c2318–c2349 · 0/29/3 | F04, F05, M10 | err, probe, record |
| `lib/store.py` | b2116–b2311 · 17/170/9 | c2350–c2547 · 19/170/9 | F02, F04, M10, M11 | code, err, record |
| `lib/test_contracts.py` | b2312–b2330 · 0/0/19 | c2548–c2566 · 0/0/19 | F05 | verdict |
| `lib/test_install.py` | b2331–b2370 · 0/0/40 | c2567–c2606 · 0/0/40 | F04, F05 | pipe, record, verdict |
| `lib/test_native.py` | b2371–b2492 · 0/0/122 | c2607–c2728 · 0/0/122 | F04, F05 | probe, record, verdict |
| `lib/test_policy.py` | b2493–b2503 · 0/0/11 | c2729–c2739 · 0/0/11 | F05 | verdict |
| `lib/test_probes.py` | b2504–b2573 · 0/0/70 | c2740–c2809 · 0/0/70 | F04, F05 | probe, record, verdict |
| `lib/test_probes_terminal.py` | b2574–b2615 · 0/0/42 | c2810–c2851 · 0/0/42 | F04, F05 | probe, record, verdict |
| `lib/test_probes_transfer.py` | b2616–b2689 · 0/0/74 | c2852–c2925 · 0/0/74 | F04, F05 | pipe, probe, record, verdict |
| `lib/test_runner.py` | b2690–b2791 · 0/0/102 | c2926–c3027 · 0/0/102 | F04, F05 | record, verdict |
| `lib/test_runtime.py` | b2792–b2881 · 0/0/90 | c3028–c3117 · 0/0/90 | F04, F05 | pipe, probe, record, verdict |
| `lib/test_verdicts.py` | b2882–b3189 · 0/0/308 | c3118–c3425 · 0/0/308 | F05 | verdict |
| `lib/tool_output.py` | — | c3426–c3442 · 4/3/10 | F01, F05, M09, M10, M11 | child-log, compact-drain, err, event-v1, raw-display, worker |
| `tools/kervlo_policy.py` | b3190–b3240 · 0/48/3 | c3443–c3493 · 0/48/3 | F04, F05, M01, M09, M10, M13 | err, out, probe, record |

The three checks/examples TOML files and tools/kervlo_equipment.example.json supply static data. lib/recipe_fields.py defines declarations. lib/test_native_sources.py supplies source strings to the native fixture harness. These files do not directly write CLI output. The harness and generated shell probes are checked at their Python call and capture sites.

</details>


<details>
<summary>Source locations for changed output candidates</summary>

Each entry below identifies a candidate that did not pair directly. Read the original expression at the given line as its template. Numbers after a dot identify the source line and a suffix identifies alternate content at the same location. Symbolic entries use the named handler and trigger. Base and implementation IDs use the revisions above. Repeated line numbers refer to different delivery routes or subexpressions. Ranges describe groups to compare, including changes with more than one successor.

| Source and handler | Route | Category | Decision | ID and location |
| --- | --- | --- | --- | --- |
| `checks/n01.py` · `module` | ci | F05 | Fixed format | b61.326, b62.326, c61.332 |
| `checks/n03.py` · `check_launchers` | ci | F05 | Fixed format | c171.311 |
| `checks/n04.py` · `module` | ci | F05 | Fixed format | b258.829, c258.831, c259.836, c260.839, c261.846, c262.852, c263.855 |
| `lib/audit.py` · `audit_warning` | err | M11 | Improve | b363.84, c368.85, c369.85 |
| `lib/audit.py` · `interpreter_warning` | err | M11 | Improve | b442.654, c448.655, c449.655 |
| `lib/cli_help.py` · `columns` | out | M01 | Improve | c610.300, c611.308, c612.309, c613.312, c614.312a0 |
| `lib/cli_help.py` · `command_error` | err | M13 | Improve | c624.377 |
| `lib/cli_help.py` · `label` | out | M01 | Improve | c603.266, c604.266a0 |
| `lib/cli_help.py` · `render_help` | out | M01 | Improve | c615.314, c616.316, c617.332, c618.333, c619.335, c620.336, c621.337, c622.340, c623.342 |
| `lib/cli_help.py` · `root_help` | out | M01 | Improve | c605.272, c606.279, c607.279a0 |
| `lib/cli_help.py` · `section` | out | M01 | Improve | c608.297, c609.297 |
| `lib/cli_setup.py` · `setup` | err | M02 | Improve | b617.198, b618.199, c646.208, c647.208 |
| `lib/cli_setup.py` · `setup` | out | M02 | Improve | b619.203, b620.204, b621.204a0, b622.204a1, b623.205, b624.205a0, b626.210, c648.218, c649.218, c651.223, c652.223 |
| `lib/console.py` · `confirm` | terminal | M08 | Improve | c665.160, c666.172, c667.173, c668.176, c669.179 |
| `lib/console.py` · `deliver` | caller | M10 | Improve | c662.150, c663.151, c664.154 |
| `lib/console.py` · `rows` | caller | M10 | Improve | c654.105, c655.117, c656.124, c657.124a0, c658.130, c659.135 |
| `lib/console.py` · `screen` | caller | M10 | Improve | c660.141, c661.141 |
| `lib/console.py` · `show_table` | out | M05 | Improve | c670.187, c671.187, c672.189, c673.220, c674.225, c675.227, c676.229, c677.230, c678.232, c679.232a0, c680.234 |
| `lib/console.py` · `wrap` | caller | M10 | Improve | c653.93 |
| `lib/dev_engine.py` · `attempt` | err | M09 | Improve | b723.573, c777.595, c780.601 |
| `lib/dev_engine.py` · `attempt` | err | M11 | Improve | c778.595, c779.599 |
| `lib/dev_progress.py` · `clear` | err | M09 | Improve | b786.280, c843.258, c844.260 |
| `lib/dev_progress.py` · `describe_line` | err | M09 | Improve | b789.390, b791.401, b792.412 |
| `lib/dev_progress.py` · `describe_line` | err | M11 | Improve | b790.392 |
| `lib/dev_progress.py` · `event` | err | M09 | Improve | c847.353, c848.353a0 |
| `lib/dev_progress.py` · `fallback` | err | M09 | Improve | c846.323 |
| `lib/dev_progress.py` · `line` | err | M09 | Improve | b782.266, b783.269, c839.249, c840.249 |
| `lib/dev_progress.py` · `parent` | err | M09 | Improve | b784.276, c841.252 |
| `lib/dev_progress.py` · `status` | err | M09 | Improve | b788.364 |
| `lib/dev_progress.py` · `tick` | err | M09 | Improve | c849.378, c850.386, c851.386a0, c852.392 |
| `lib/dev_records.py` · `display` | err | M09 | Improve | c973.1201, c978.1215, c984.1227 |
| `lib/dev_records.py` · `display` | err | M11 | Improve | b911.1129, b918.1148, b920.1156, b937.1196, c974.1201, c979.1215, c980.1219, c985.1227 |
| `lib/dev_records.py` · `display` | out | F06 | Fixed format | b915.1139, b916.1139a0, c982.1222 |
| `lib/dev_records.py` · `display` | out | M09 | Improve | b917.1141, b919.1151, b921.1159, b922.1161, b923.1162, b924.1165, b925.1168, b926.1173, b927.1176, b928.1179, b929.1180, b930.1181, b931.1183, b932.1185, b933.1187, b934.1189, b935.1191, b936.1193, c981.1221, c983.1224 |
| `lib/dev_records.py` · `integrated_evidence` | err | M10 | Keep | b830.362, c890.364 |
| `lib/dev_records.py` · `summary` | out | M09 | Improve | c972.1194 |
| `lib/dev_records.py` · `warn` | err | M09 | Improve | c947.837 |
| `lib/dev_records.py` · `warn` | err | M11 | Improve | b887.835, c948.837 |
| `lib/dev_runs.py` · `history` | out | M09 | Improve | c1066.569, c1067.569 |
| `lib/dev_runs.py` · `manual` | err | M09 | Improve | c987.delivery failed Same terminal, c989.plan Same terminal, c991.prompt Same terminal, c1184.1325, c1185.1325 |
| `lib/dev_runs.py` · `manual` | err | M10 | Keep | b1125.1301 |
| `lib/dev_runs.py` · `manual` | out | M09 | Improve | b1120.1292, b1121.1292a0, b1122.1294, b1123.1296, b1124.1301, c988.delivery failed Same terminal, c990.plan Same terminal, c992.prompt Same terminal, c1176.1292, c1177.1292, c1182.1321, c1183.1324, c1188.1335, c1189.1335a0, c1190.1335, c1191.1335a0 |
| `lib/dev_runs.py` · `render` | terminal | M09 | Improve | c1181.1319 |
| `lib/dev_runs.py` · `show` | out | M09 | Improve | b983.444, c1037.448, c1038.448, c1039.455, c1040.455 |
| `lib/dev_smoke.py` · `matches` | evidence | F05 | Fixed format | c1230.250 |
| `lib/dev_smoke.py` · `standalone` | err | M09 | Improve | c1263.598 |
| `lib/dev_smoke.py` · `standalone` | err | M10 | Keep | b1202.591 |
| `lib/dev_smoke.py` · `standalone` | err | M11 | Improve | b1198.585, b1199.587, b1200.587a0, b1201.589, c1264.598 |
| `lib/dev_smoke.py` · `standalone` | out | M09 | Improve | b1203.592, b1204.593, b1205.594, b1206.595, b1207.596, b1208.597, c1265.600, c1266.600 |
| `lib/events.py` · `Receiver.__call__` | event-v1 | F05 | Fixed format | c1303.counter v1 JSONL, c1304.end v1 JSONL, c1305.invocation v1 JSONL, c1306.plan v1 JSONL, c1307.reuse v1 JSONL, c1308.stage v1 JSONL, c1309.start v1 JSONL, c1310.warning v1 JSONL |
| `lib/events.py` · `Sender.send` | event-v1 | F05 | Fixed format | c1311.counter v1 JSONL, c1312.end v1 JSONL, c1313.invocation v1 JSONL, c1314.plan v1 JSONL, c1315.reuse v1 JSONL, c1316.stage v1 JSONL, c1317.start v1 JSONL, c1318.warning v1 JSONL |
| `lib/events.py` · `__call__` | event-v1 | F05 | Fixed format | c1345.190, c1346.195, c1347.198, c1348.201 |
| `lib/events.py` · `__init__` | event-v1 | F05 | Fixed format | c1340.131 |
| `lib/events.py` · `accept` | event-v1 | F05 | Fixed format | c1321.57, c1322.59, c1323.62, c1324.64, c1325.65, c1326.67, c1327.69, c1328.72, c1329.76, c1330.78, c1331.86, c1332.88, c1333.94, c1334.96, c1335.101, c1336.101a0, c1337.107, c1338.111, c1339.114 |
| `lib/events.py` · `begin` | event-v1 | F05 | Fixed format | c1341.149 |
| `lib/events.py` · `check` | event-v1 | F05 | Fixed format | c1319.26 |
| `lib/events.py` · `flush` | event-v1 | F05 | Fixed format | c1343.169, c1344.170 |
| `lib/events.py` · `send` | event-v1 | F05 | Fixed format | c1342.160 |
| `lib/events.py` · `unique` | event-v1 | F05 | Fixed format | c1320.31 |
| `lib/kervlo.py` · `__call__` | err | M13 | Improve | c1917.1893 |
| `lib/kervlo.py` · `apply_selection` | err | M07 | Improve | c1979.2350 |
| `lib/kervlo.py` · `apply_selection` | err | M11 | Improve | c1978.2350 |
| `lib/kervlo.py` · `apply_selection` | out | M07 | Improve | b1771.2182, b1772.2183, b1774.2187, c1976.2346, c1977.2346 |
| `lib/kervlo.py` · `apply_selection` | record | F04 | Fixed format | b1773.2186, c1975.2311 |
| `lib/kervlo.py` · `arguments` | err | M03 | Improve | c1493.install/auto compact, c1494.install/auto full, c1495.install/compact compact, c1496.install/full full, c1497.install/omitted compact, c1498.install/omitted full, c1525.upgrade/auto compact, c1526.upgrade/auto full, c1527.upgrade/compact compact, c1528.upgrade/full full, c1529.upgrade/omitted compact, c1530.upgrade/omitted full |
| `lib/kervlo.py` · `arguments` | err | M06 | Improve | c1485.doctor/auto compact, c1486.doctor/auto full, c1487.doctor/compact compact, c1488.doctor/full full, c1489.doctor/omitted compact, c1490.doctor/omitted full, c1533.verify/auto compact, c1534.verify/auto full, c1535.verify/compact compact, c1536.verify/full full, c1537.verify/omitted compact, c1538.verify/omitted full |
| `lib/kervlo.py` · `arguments` | err | M09 | Improve | b1341.dev build/omitted raw, b1366.dev verify/omitted raw, c1447.dev build/auto compact, c1448.dev build/auto full, c1453.dev build/omitted full, c1474.dev verify/auto compact, c1475.dev verify/auto full, c1480.dev verify/omitted full |
| `lib/kervlo.py` · `arguments` | out | M05 | Improve | c1431.check/auto table, c1433.check/omitted table, c1435.check/table table, c1501.list/auto table, c1503.list/omitted table, c1505.list/table table |
| `lib/kervlo.py` · `arguments` | tsv | F03 | Fixed format | c1432.check/auto tsv, c1434.check/omitted tsv, c1436.check/tsv tsv, c1502.list/auto tsv, c1504.list/omitted tsv, c1506.list/tsv tsv |
| `lib/kervlo.py` · `build` | child-log | F01 | Fixed format | b1538.1146 |
| `lib/kervlo.py` · `build` | err | M04 | Improve | b1541.1147, b1542.1150, b1543.1152, b1544.1155, c1700.1228, c1701.1231, c1703.1236, c1704.1239, c1705.1242 |
| `lib/kervlo.py` · `build` | event-v1 | F05 | Fixed format | c1702.1234, c1706.1243, c1708.1252 |
| `lib/kervlo.py` · `build` | raw-display | M09 | Improve | b1539.1146 |
| `lib/kervlo.py` · `build` | worker | F01 | Fixed format | b1540.1146 |
| `lib/kervlo.py` · `catalog` | err | M10 | Keep | b1418.256, c1562.261 |
| `lib/kervlo.py` · `check_updates` | err | M05 | Improve | b1430.368, c1576.381, c1577.381 |
| `lib/kervlo.py` · `check_updates` | out | M05 | Improve | c1573.374, c1574.374a0 |
| `lib/kervlo.py` · `check_updates` | tsv | F03 | Fixed format | b1429.366, c1575.378 |
| `lib/kervlo.py` · `cli` | out | M10 | Improve | c2023.2607 |
| `lib/kervlo.py` · `detail` | caller | M06 | Improve | c1749.1634, c1750.1634a0, c1751.1634, c1752.1634a0 |
| `lib/kervlo.py` · `doctor` | err | M06 | Improve | b1583.1530, b1589.1536, b1593.1541, b1597.1554, b1629.1604, b1635.1612, b1653.1625, b1659.1633, b1694.1665, b1700.1675, c1757.1641, c1763.1648, c1767.1654, c1771.1668, c1803.1719, c1809.1729, c1815.1738, c1833.1752, c1839.1760, c1856.1774, c1860.1777, c1878.1797, c1884.1808, c1890.1814 |
| `lib/kervlo.py` · `doctor` | err | M11 | Improve | c1801.1719, c1888.1814 |
| `lib/kervlo.py` · `doctor` | out | M06 | Improve | b1587.1532, b1601.1564, b1603.1572, b1605.1573, b1607.1575, b1609.1583, b1611.1584, b1613.1586, b1615.1587, b1617.1588, b1619.1589, b1621.1590, b1623.1595, b1625.1600, b1627.1602, b1633.1610, b1639.1617, b1641.1618, b1643.1619, b1645.1620, b1647.1621, b1649.1622, b1651.1623, b1657.1629, b1663.1638, b1665.1639, b1667.1640, b1669.1640a0, b1670.1642, b1672.1642a0, b1673.1644, b1675.1644a0, b1680.1650, b1682.1650a0, b1683.1650a1, b1684.1657, b1686.1659, b1688.1661, b1690.1662, b1692.1663, b1698.1671, b1704.1678, b1706.1681, b1708.1681a0, c1753.1636, c1755.1636, c1761.1643, c1775.1679, c1777.1687, c1779.1688, c1781.1690, c1783.1698, c1785.1699, c1787.1701, c1789.1702, c1791.1703, c1793.1704, c1795.1705, c1797.1712, c1799.1717, c1805.1725, c1807.1727, c1813.1735, c1819.1744, c1821.1745, c1823.1746, c1825.1747, c1827.1748, c1829.1749, c1831.1750, c1837.1756, c1843.1765, c1845.1766, c1847.1767, c1849.1767a0, c1850.1769, c1852.1769a0, c1853.1771, c1855.1771a0, c1864.1780, c1866.1780a0, c1867.1780a1, c1868.1789, c1870.1791, c1872.1793, c1874.1794, c1876.1795, c1882.1804, c1892.1816, c1894.1817, c1896.1817a0, c1897.1817, c1899.1817a0 |
| `lib/kervlo.py` · `doctor` | silent | F05 | Fixed format | b1584.1530, b1588.1532, b1590.1536, b1594.1541, b1598.1554, b1602.1564, b1604.1572, b1606.1573, b1608.1575, b1610.1583, b1612.1584, b1614.1586, b1616.1587, b1618.1588, b1620.1589, b1622.1590, b1624.1595, b1626.1600, b1628.1602, b1630.1604, b1634.1610, b1636.1612, b1640.1617, b1642.1618, b1644.1619, b1646.1620, b1648.1621, b1650.1622, b1652.1623, b1654.1625, b1658.1629, b1660.1633, b1664.1638, b1666.1639, b1668.1640, b1671.1642, b1674.1644, b1681.1650, b1685.1657, b1687.1659, b1689.1661, b1691.1662, b1693.1663, b1695.1665, b1699.1671, b1701.1675, b1705.1678, b1707.1681, c1754.1636, c1756.1636, c1758.1641, c1762.1643, c1764.1648, c1768.1654, c1772.1668, c1776.1679, c1778.1687, c1780.1688, c1782.1690, c1784.1698, c1786.1699, c1788.1701, c1790.1702, c1792.1703, c1794.1704, c1796.1705, c1798.1712, c1800.1717, c1802.1719, c1804.1719, c1806.1725, c1808.1727, c1810.1729, c1814.1735, c1816.1738, c1820.1744, c1822.1745, c1824.1746, c1826.1747, c1828.1748, c1830.1749, c1832.1750, c1834.1752, c1838.1756, c1840.1760, c1844.1765, c1846.1766, c1848.1767, c1851.1769, c1854.1771, c1857.1774, c1861.1777, c1865.1780, c1869.1789, c1871.1791, c1873.1793, c1875.1794, c1877.1795, c1879.1797, c1883.1804, c1885.1808, c1889.1814, c1891.1814, c1893.1816, c1895.1817, c1898.1817 |
| `lib/kervlo.py` · `end_invocation` | event-v1 | F05 | Fixed format | c1628.706 |
| `lib/kervlo.py` · `error` | err | M13 | Improve | b1721.1750, c1915.1886 |
| `lib/kervlo.py` · `event` | event-v1 | F05 | Fixed format | c1627.702 |
| `lib/kervlo.py` · `execute` | err | M04 | Improve | b1522.1027, c1682.1104, c1683.1104a0, c1687.1125 |
| `lib/kervlo.py` · `execute` | event-v1 | F05 | Fixed format | c1681.1102 |
| `lib/kervlo.py` · `include` | err | M04 | Improve | b1501.889, c1660.963 |
| `lib/kervlo.py` · `install_packages` | record | F04 | Fixed format | b1749.2064, c1943.2168 |
| `lib/kervlo.py` · `module` | err | M10 | Improve | b1805.2451, b1807.2455, c2026.2644, c2027.2644, c2029.2647, c2030.2647, c2031.2648, c2035.2662, c2036.2662, c2037.2664 |
| `lib/kervlo.py` · `module` | err | M12 | Improve | c2032.2651, c2033.2651 |
| `lib/kervlo.py` · `notice` | err | M04 | Improve | c1622.690, c1623.690 |
| `lib/kervlo.py` · `operate` | err | M07 | Improve | b1778.2235, c1987.2403 |
| `lib/kervlo.py` · `operate` | err | M11 | Improve | c1986.2403 |
| `lib/kervlo.py` · `operate` | out | M05 | Improve | c1984.2395, c1989.2415 |
| `lib/kervlo.py` · `operate` | out | M07 | Improve | c1988.2414 |
| `lib/kervlo.py` · `operate` | out | M12 | Improve | b1782.2243, c1982.2386, c1983.2386, c1993.2423, c1994.2423 |
| `lib/kervlo.py` · `operate` | tsv | F03 | Fixed format | b1777.2228, b1779.2239, b1780.2239a0, c1985.2398, c1990.2419, c1991.2419a0 |
| `lib/kervlo.py` · `output` | err | M04 | Improve | c1624.694 |
| `lib/kervlo.py` · `output` | err | M09 | Improve | c1625.696 |
| `lib/kervlo.py` · `parse_selector` | err | M13 | Improve | b1423.293, c1567.298 |
| `lib/kervlo.py` · `print_help` | out | M01 | Improve | c1913.1882, c1914.1882 |
| `lib/kervlo.py` · `progress_mode` | err | M13 | Improve | b1723.1757 |
| `lib/kervlo.py` · `remind` | err | M04 | Improve | c1626.699 |
| `lib/kervlo.py` · `report_failure` | err | M03 | Improve | b1490.743, c1648.814, c1649.814a0 |
| `lib/kervlo.py` · `report_failure` | err | M11 | Improve | c1646.814, c1647.814a0 |
| `lib/kervlo.py` · `run_stage` | err | M04 | Improve | c1720.1326 |
| `lib/kervlo.py` · `run_stage` | event-v1 | F05 | Fixed format | c1721.1327, c1722.1327a0 |
| `lib/kervlo.py` · `spawn` | child-log | F01 | Fixed format | b1461.592, c1608.608 |
| `lib/kervlo.py` · `spawn` | compact-drain | F01 | Fixed format | c1609.608 |
| `lib/kervlo.py` · `spawn` | raw-display | M09 | Improve | b1462.592, c1610.608 |
| `lib/kervlo.py` · `spawn` | worker | F01 | Fixed format | b1463.592, c1611.608 |
| `lib/kervlo.py` · `step` | err | M04 | Improve | c1629.718 |
| `lib/kervlo.py` · `summary` | caller | M06 | Improve | c2002.2510 |
| `lib/kervlo.py` · `update_packages` | err | M03 | Improve | b1756.2108, b1757.2108a0, b1758.2120, b1759.2120a0, b1760.2122, c1954.2215, c1955.2215a0, c1957.2233, c1958.2233a0, c1959.2235, c1960.2237, c1961.2239, c1962.2247, c1963.2249 |
| `lib/kervlo.py` · `update_packages` | event-v1 | F05 | Fixed format | c1956.2230 |
| `lib/kervlo.py` · `update_packages` | out | M03 | Improve | b1766.2152, c1952.2215, c1953.2215a0, c1969.2279, c1970.2279 |
| `lib/kervlo.py` · `update_packages` | out | M12 | Improve | b1751.2085, b1752.2094, c1945.2189, c1946.2189, c1947.2198, c1948.2198 |
| `lib/kervlo.py` · `validate_targets` | err | M13 | Improve | b1709.1691, b1711.1698, c1900.1830, c1902.1838, c1903.1841 |
| `lib/kervlo.py` · `verify_selection` | err | M06 | Improve | b1793.2345, b1797.2385, b1798.2388, c2007.2535, c2014.2575 |
| `lib/kervlo.py` · `verify_selection` | err | M11 | Improve | c2006.2535, c2013.2575, c2016.2580 |
| `lib/kervlo.py` · `verify_selection` | out | M06 | Improve | b1794.2353, b1796.2383, b1799.2392, b1800.2392a0, b1801.2395, c2008.2543, c2011.2573, c2012.2573, c2015.2580, c2017.2585, c2018.2585, c2019.2587, c2020.2587, c2021.2588 |
| `lib/kervlo.py` · `verify_selection` | out | M12 | Improve | c2009.2543 |
| `lib/planner.py` · `offline` | err | M10 | Keep | c2095.339 |
| `lib/planner.py` · `offline` | out | M06 | Improve | c2101.365 |
| `lib/planner.py` · `render` | out | M05 | Improve | b1863.308, b1864.311, b1865.313, b1866.314, b1867.315, b1868.316, b1869.317, c2092.318 |
| `lib/removal.py` · `clean` | err | M08 | Improve | b1957.157, c2190.185, c2191.185 |
| `lib/removal.py` · `clean` | out | M08 | Improve | b1958.159, c2192.187, c2193.187 |
| `lib/removal.py` · `confirm_removal` | err | M10 | Keep | b1981.214 |
| `lib/removal.py` · `confirm_removal` | out | M08 | Improve | b1982.217, c2199.253 |
| `lib/removal.py` · `display_ids` | err | M10 | Keep | c2178.40 |
| `lib/removal.py` · `execute_removal` | err | M08 | Improve | b2000.357, c2172.delivery failed Same terminal, c2174.plan Same terminal, c2176.prompt Same terminal |
| `lib/removal.py` · `execute_removal` | err | M10 | Keep | c2227.411 |
| `lib/removal.py` · `execute_removal` | err | M12 | Improve | c2225.402, c2226.402 |
| `lib/removal.py` · `execute_removal` | out | M08 | Improve | b1998.351, b2002.386, b2005.400, c2173.delivery failed Same terminal, c2175.plan Same terminal, c2177.prompt Same terminal, c2229.433, c2230.433, c2233.447, c2234.447 |
| `lib/removal.py` · `execute_removal` | out | M12 | Improve | b1999.354, c2221.396, c2222.396, c2223.399, c2224.399 |
| `lib/removal.py` · `print_plan` | out | M08 | Improve | b1962.184, b1963.185, b1964.187, b1965.187a0, b1966.191, b1967.192, b1968.193, b1969.193a0, b1970.194, b1971.195, b1972.195a0, b1973.197, b1974.199, b1975.201, b1976.203, b1977.203a0, b1978.205, b1979.207, b1980.209 |
| `lib/removal.py` · `release_history` | out | M08 | Improve | b1954.106, c2186.134, c2187.134 |
| `lib/removal.py` · `removal_plan` | out | M08 | Improve | c2198.248 |
| `lib/removal.py` · `remove_installations` | err | M10 | Keep | c2207.297 |
| `lib/removal.py` · `remove_installations` | out | M12 | Improve | b1989.277, c2211.320, c2212.320 |
| `lib/removal.py` · `render` | terminal | M08 | Improve | c2197.247 |
| `lib/removal.py` · `report_removal_failure` | err | M08 | Improve | b2013.433, c2242.480, c2243.480 |
| `lib/removal.py` · `resolve_targets` | err | M08 | Improve | c2203.277, c2204.277, c2205.278 |
| `lib/removal.py` · `resolve_targets` | err | M10 | Keep | c2202.272 |
| `lib/removal.py` · `select_exact` | err | M10 | Keep | b1947.23, b1948.24, c2179.50, c2180.52 |
| `lib/setup.sh` · `choose_python` | err | M02 | Improve | b2072.118, b2074.125, b2075.126, c2302.118, c2304.124, c2305.125, c2306.126, c2307.127 |
| `lib/setup.sh` · `prepare_setup` | err | M02 | Improve | b2079.171, c2310.166, c2312.188 |
| `lib/setup.sh` · `prepare_setup` | out | M01 | Improve | b2078.165, c2311.167, c2313.192 |
| `lib/store.py` · `activate` | err | M11 | Improve | b2311.1509, c2546.1511, c2547.1511 |
| `lib/store.py` · `store_snapshot` | err | M11 | Improve | b2223.845, c2457.846, c2458.846 |
| `lib/tool_output.py` · `consume` | child-log | F01 | Fixed format | c3429.77 |
| `lib/tool_output.py` · `consume` | err | M10 | Keep | c3430.79 |
| `lib/tool_output.py` · `finish` | err | M10 | Keep | c3431.117 |
| `lib/tool_output.py` · `finish` | err | M11 | Improve | c3432.120 |
| `lib/tool_output.py` · `finish` | event-v1 | F05 | Fixed format | c3433.121 |
| `lib/tool_output.py` · `observe` | err | M11 | Improve | c3426.48 |
| `lib/tool_output.py` · `observe` | event-v1 | F05 | Fixed format | c3427.49, c3428.68 |
| `lib/tool_output.py` · `patch` | child-log | F01 | Fixed format | c3434.126, c3438.129 |
| `lib/tool_output.py` · `patch` | compact-drain | F01 | Fixed format | c3435.126, c3439.129 |
| `lib/tool_output.py` · `patch` | err | M10 | Keep | c3442.136 |
| `lib/tool_output.py` · `patch` | raw-display | M09 | Improve | c3436.126, c3440.129 |
| `lib/tool_output.py` · `patch` | worker | F01 | Fixed format | c3437.126, c3441.129 |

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
| AC41 | D23, C10 | M01–M13 F01–F06 | Inventory | Open. The source index above distinguishes sites and delivery candidates. Exception fan-out and semantic duplicates remain unmeasured. | A |
| AC42 | D23, C10 | M01–M13 | Revision evidence | The baseline and code revisions are above. The PR holds the final tree and Actions results. The inventory gate remains open. | A |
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
| AC55 | D29, D20, C20 | F04 F05 | Version binding | accept_frame and begin_smoke require v3. Command.commit checks v3 again. Only dev_runs.show and check_scope opt into the archived version in validate_result. integrated_evidence binds the first log segment. check_scope reads completion before deletion. | S |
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
