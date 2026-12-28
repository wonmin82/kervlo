# N04 · Installation and test boundaries

[Issue #13](https://github.com/wonmin82/kervlo/issues/13) extends the [N03 model](n03-evidence.md) and the [N02 installation audit](n02-evidence.md). The PR records the checked revisions and actual results. N04 implements the runner. The production TOML switch and verification of all declared inputs belong to N05. Before that switch the extended path rejects the legacy catalog. No test policy is installed by the repository.

## Checklist and source review

1. See [argument parsing and dispatch](../lib/kervlo.py). Only the three new options require full spelling. The parser rejects conflicting levels and names with all. Empty names and all share a single request. Default runs retain the five-field fingerprint and ordinary children. AC32, AC45–47.
2. [Planning and receipts](../lib/test_install.py) preserve dependency order and filter to direct targets for case selection. [TestPlan](../lib/test_contracts.py) groups by level and retains declaration order, grant ceilings and first-use tool order. Each child sends one full reference after successful selection. The parent checks the receipt under lock. After all installs it checks current public profile ownership, the exact prefix, recorded dependencies and mandatory audits. AC48–49, AC53.
3. The [registry](../lib/test_runner.py) joins [native controllers](../lib/test_native.py) and [command controllers](../lib/test_probes.py). [Consumer sources](../lib/test_native_sources.py) belong to the engine. Trace the actual header, link, loader and archive evidence and public wrapper or private program through [Runtime](../lib/test_runtime.py). AC52–53, AC68.
4. [Run preparation](../lib/build_test.py) writes the initial plan once. The source snapshot includes the complete raw catalog, engine including fixtures and selected patch digests. The execution digest adds normalized names, options, ordered primary plan, exclusions and the extended selection. The child receives input constraints through an inherited anonymous socket. Neither the level nor the observations enter the Build ID. AC60–61.
5. Inspect Permissions, prepare_tools, TestContext.bind and extended.install_aux. A case blocked at planning or on a later denial stays blocked. A failed primary Ninja cannot be retried by the tool preparer. An authorized separate installation uses its own store and logs. [Transfer controllers](../lib/test_probes_transfer.py) check causes of rejection. AC54, AC56, AC67.
6. Inspect workspace, Runtime.start, foreground and close, [terminal controllers](../lib/test_probes_terminal.py) and debugger callbacks. Paths are checked before removal. The tmux controllers keep the server as an owned foreground child with a detached session, a dedicated socket and a control session. The byte limits reserve the terminator. AC55–56, AC77.
7. Inspect [Journal](../lib/test_runner.py), dispatch and summary. A key combines the run, package and case. Terminal records require a matching reference or missing reason. Reopen the event stream and case logs, check original identities and bytes, and compare against the fixed set before counting. Missing results stay unresolved. AC58–59, AC66.
8. See run_case, report_model, finalize_run and publish_reports. An ordinary failure leaves independent work eligible. Integrity, isolation, cleanup or publication errors prevent success. The existing interruption latch takes precedence. AC32, AC58–59, AC66–67.

## Acceptance ledger

S is source evidence in this PR. N/A denotes an inapplicable method. All F conditions require separate approval for #15 and all N conditions require #16. No observed package behavior is claimed.

| AC | Inspection and remaining check | S | F | N |
|---|---|---|---|---|
| 32 | Child isolation, markers, primary logs, summary and signal handling. Exercise interrupted publication. | PASS | NOT_RUN | NOT_RUN |
| 45 | No extra selection, policy reads, helper or case files in the installation-only branch. Compare original output. | PASS | NOT_RUN | NOT_RUN |
| 46 | All and omitted names normalize identically. Check disabled, private and pending-hash examples. | PASS | NOT_RUN | N/A |
| 47 | Parser gate before any HOME access. Exercise both orders and inherited options. | PASS | NOT_RUN | N/A |
| 48 | Direct target filter over ordered primary nodes. Check Repo only and Git with Repo. | PASS | NOT_RUN | NOT_RUN |
| 49 | Two ordered phases, one attempt per selection, audit before use. Verify LLVM last-child failure. | PASS | NOT_RUN | NOT_RUN |
| 52 | Compare all handler keys with reviewed §9.3 tuples and illegal registrations. Exercise a foreign fixture. | PASS | NOT_RUN | N/A |
| 53 | Header trace, link map, runtime images, OpenMP with three drivers. Prove each provider on target. | N/A | NOT_RUN | NOT_RUN |
| 54 | Primary preference, no retry, denied and separate auxiliary paths. Inject authorization changes. | PASS | NOT_RUN | NOT_RUN |
| 55 | Runtime and owned cleanup. Interrupt live work and check surviving personal and control resources. | N/A | NOT_RUN | NOT_RUN |
| 56 | Dedicated transport, mirror, identities, signature and rejection evidence. Use isolated equipment. | N/A | NOT_RUN | NOT_RUN |
| 58 | Interrupt precedence, unresolved cases and summary failure. Inject failures at all phases. | N/A | NOT_RUN | NOT_RUN |
| 59 | Separate installation and test evidence. Fail a case after installation and inspect publication. | N/A | NOT_RUN | NOT_RUN |
| 60 | BuildIdentity excludes policy, test selection and results. Compare engine and recipe edits. | PASS | NOT_RUN | N/A |
| 61 | Full snapshots and separate execution inputs. Exercise drift, option changes and duplicate full selection. | PASS | NOT_RUN | NOT_RUN |
| 66 | Journal key and cleanup reconciliation. Drop, duplicate or replace Git rows and block LLVM. | N/A | NOT_RUN | NOT_RUN |
| 67 | Per-run blocked set, initial targets, expiry and partial permission. Exercise unavailable and refused equipment. | N/A | NOT_RUN | NOT_RUN |
| 68 | Inspect isolated EXAMPLE contracts, validate_case and two-level coverage. Exercise an added tool outside the official totals. | PASS | NOT_RUN | N/A |
| 77 | Short sockets and LIFO control checks. Check 103/104 and 107/108 byte boundaries on target. | N/A | NOT_RUN | NOT_RUN |

## Reproduction and limits

Repeat the [N03 reproduction](n03-evidence.md#reproduction-and-limitations) against base b51b2fd01d39c586d576961ad61adbe72ec9159c (tree 9a32d35d4a15c648b746a3a9529ad63fa16635a6). In the Python loop use the absolute CPython 3.11.18 and 3.15.2 paths. Run N01 through N04 with each interpreter and compare both versions on the three raw example blobs.

```bash
set -e
for python in "$minimum" "$latest"; do
  for check in checks/n0{1,2,3,4}.py; do "$python" -I -S -B "$check"; done
done
"$latest" -I -S -B checks/toml_versions.py --minimum "$minimum"
git diff --check b51b2fd01d39c586d576961ad61adbe72ec9159c HEAD
```

The registered tuple digest uses sorted arrays of package, case ID, lower-case level, probe and fixture from [§9.3](https://github.com/wonmin82/kervlo/issues/9#issuecomment-8127432127), encoded with standard Python JSON defaults and SHA-256. The 65 registrations include 27 functional and 38 additional cases. The [checker](../checks/n04.py) compares source structure and rejects altered registries and removed guards. It cannot prove behavior, compile embedded source, or check the host. Hosted CI is NOT_RUN for the integration branch. The host or VM must enforce isolation. Time and disk sampling can miss short-lived changes. Compiler traces, server identification, PTY dialogues and localized diagnostic expectations require validation on all four targets.
