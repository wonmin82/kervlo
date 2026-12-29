# N04 · Installation and test boundaries

[Issue #13](https://github.com/wonmin82/kervlo/issues/13) extends the [N03 model](n03-evidence.md) and the [N02 installation audit](n02-evidence.md). The PR records the checked revisions and actual results. N04 implements the runner. The production TOML switch and verification of all declared inputs belong to N05. Before that switch the extended path rejects the legacy catalog. No test policy is installed by the repository.

## PR #24 regression coverage

N01 and N04 inspect source and mutate ASTs. N04 also checks literal debugger patterns and prompt split arithmetic. The following runtime controls require an authorized environment. Use disposable inputs and copies of saved reports for negative controls. The [N07 procedure](usage.md#quick-start-on-a-dedicated-linux-host) requires one fresh standard local run.

| Area | Runtime controls pending |
|---|---|
| R14 | Confirm the compiler receives the exact workspace map. Check version output after parallel build and install regeneration. Preserve other flags and reject a changed or duplicate producer. |
| R15 | With csh absent, check seven identical observations produce one warning and six repeats, including child and parent audits. Check another build and another invocation start fresh. Confirm interruption handling and rejection of unsafe paths and missing required interpreters. |
| R16 | Check standard 56/9 and mirror 57/8. Reject attempted 25, FAIL count 1, boolean counts, abnormal exits, incorrect versions or IDs, duplicate or missing rows, failed audits, changed grants and runner errors. |
| R17 | Compare trusted equipment with writable ancestors, redirected inputs, incorrect private key modes and missing executable access. No failed validation may publish a policy. |
| R18 | Check exact 1 MiB worksheet and 16 MiB report limits and one byte over each. Reject links, pipes, devices, directories, changing inputs, invalid UTF-8, duplicate keys and excessive nesting without echoing input. |
| R19–R20 | Check launch and attach, genuine denials and generic errors after unrelated permission text. Exercise split and repeated prompts, long unmatched output, idle waits, EOF, EIO, deadlines, cancellation and abort cleanup. |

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

## Review controls

| ID | Risk and affected path | Correction and static inspection |
|---|---|---|
| R01 P1 | AC55/77, test_native.debugger and test_runtime.release. Interrupt before the first stop can leave an unknown server, target or terminal descendant after the leader exits. | Record the attempt before sending it. Abort via the PTY, pin group leaders when supported and require a whole-case descendant check. Inspect close, finish and pty mutations. |
| R02 P1 | AC56/67, test_runner equipment. A controller reopening an operator file can use a replacement or report a missing prerequisite as a test mismatch. | Authorize a bounded, no-follow read, compare identity and change time, then use only a pinned private copy. Inspect bind_equipment and boundary mutations. |
| R03 P2 | AC61, Policy.selection. Reusing endpoint labels could hide changed policy inputs in the execution digest. | Include a digest of selected equipment settings without copying key material to run metadata. Inspect selection mutation. |
| R04 P2 | AC55/67, debugger. A blocking post-detach wait could ignore cancellation or expiry until timeout. | Poll with checkpoints and verify the resumed exit. Inspect debugger order and exit mutation. |
| R05 P1 | AC58/59/66, test_runner.run_tests. Event creation, publication or close failure could erase planned cases and denominators. | Create the journal first, reconcile after closure and retain every unresolved key and reference on failure. Inspect summary fallback mutation. |
| R06 P1 | AC32/58/61, build_test.run_build_test. Missing or replaced run and installation records could still yield success. | Pin file identities and bytes through each phase and final reporting. Inspect Evidence.check_files mutation and call order. |
| R07 P2 | AC61, run_case. Input drift between commands could allow another launch. | Recheck the snapshot at resource use and stop on integrity failure. Inspect before_use order and authorization mutation. |
| R08 P2 | AC55/58/67, Runtime.authorize. A signal or deadline during snapshot checks or journal writes could allow a new child or PTY command. | Recheck cancellation and deadlines after validation, block grants expiring during publication and check the ordering and expiry mutation. |
| R09 P2 | AC32/58/59, build_test.attempt. Replacing or truncating a finished installation log could go unnoticed during later work. | Compare a streaming digest at completion and pin both primary and auxiliary log metadata through summary publication. Inspect seal and check_files mutations. |
| R10 P1 | AC55/56, Repo launcher. Even empty directories inside a checkout can inherit its client and affect an existing workspace. | Reject any existing or unreadable ancestor .repo before either launcher case and immediately before spawn. Inspect both call paths and lstat mutation. |
| R11 P2 | §7.4, install_packages. Failed requests lost actual build counts, including zero at preflight. | Send separate started and completed counts from Progress over the child socket even in default mode. Missing counts stay null. Inspect channel order and malformed count controls. |
| R12 P3 | AC61, Request.compare. Every authorization repeated TOML decoding of all selected inputs. | Rehash every recipe, engine input and pinned patch against the original snapshot, preserving inventory and path checks. Check the raw read and compare call. |
| R13 P1 | AC58/66, Journal. Loss of a case log or truncation between cases could permit more work, or escape detection after reconciliation. | Hold the directory through reporting. Compare stamps during dispatch, before writes and through publication. Inspect metadata and event length mutations. |
| R14 P2 | AC58/66, run_tests. A missing test directory could trigger a second pathname exception after publication and override interruption exit 130. | Complete the checked directory context inside reporting. Retain a duplicated descriptor with close-only cleanup. Inspect handle lifetime and dup mutation. |
| R15 P2 | AC54/67, install_child. Slow pre-spawn file checks could consume Ninja permission after the last check. | Authorize inside the final validator after file checks and before cancellation and spawn. Check ordering and the preparation condition. |
| R16 P2 | AC58/67, Permissions.authorize. Treating the capped case budget as grant lifetime could classify timeout as denial. | Check policy and effective grant expiry separately from Runtime.remaining. Inspect both expiry and grant mutations. |
| R17 P1 | AC55/77, workspace. A substituted private work directory could be removed despite a failed boundary check. | Keep original home, temporary and work directory handles. Validate all direct entries before traversal and again before removal. On uncertainty stop and retain the workspace for isolated operator review. Inspect order and replacement mutations. |
| R18 P1 | AC56/67, ssh_config and mc. Secondary key copies and rewritten pins could be substituted or redirect writes. | Use original bound inputs in separate exclusive SSH configurations. Pin wrappers and MC copies. Verify invocation markers without appending to paths. Inspect both clients, no-follow creation and pin mutations. |
| R19 P2 | AC56, Runtime.host. System search alone could miss dedicated GnuPG on macOS and prevent Repo client verification. | Accept a trusted absolute policy path, check executable identity and digest and pin the wrapper. Inspect host checks and absolute path mutation. |
| R20 P1 | AC55/56/67, Runtime.start and git_remote. An enclosing Git checkout could override SSH selection through repository configuration. | Limit ancestor discovery for all descendants to the canonical case directory. Set the higher priority SSH command to a quoted pinned path for both transfers. Inspect order, separator and quoting controls. |
| R21 P2 | AC55/56, repo_init. An empty external mirror could lead Git to discover its parent checkout outside the case ceiling. | Explicitly select each Git directory, require two bare mirrors during preparation and pin their metadata. Check verification order and the bare repository mutation. |
| R22 P2 | AC53, git_remote. A missing HTTPS helper could fall through to a system program and still produce the expected commit. | Check the executable alias and resolved digest against the installation inventory. Pin both, limit the helper search path and record the provider. Inspect order and target mutations. |
| R23 P2 | AC55/56/67, bind_equipment. Shared policy blocks could cause unrelated credentials to be copied and change unrelated case outcomes. | Limit file access to the exact needs of eight registered transfers. Inspect the binding table and exclusion mutations. |
| R24 P1 | AC55/77, pin_file and workspace. A replaced nested SSH file was detected during use but absent from cleanup checks. | Share private pins including derived files and their parents through teardown. Leave incomplete entries unremovable. Keep external pins separate. Inspect parent and change time controls. In N06 replace a nested file during a case and confirm preservation and a runner stop. |
| R25 P2 | AC56/67, native endpoint. Wildcard addresses could reach unintended local services before verification. | Share the CLI transfer validator and reject unspecified, multicast and limited broadcast destinations. Inspect native call and address mutations. |
| R26 P1 | AC55/77, Server. A different same-account socket present at first observation could receive new-session and kill-server. | Verify the foreground PID through a read-only lookup between socket checks before commands including shutdown. Latch mismatched ownership and rely on direct child supervision. Check call order, PID and rejection controls. |
| R27 P2 | AC55/77, confirm_server. An interrupted ownership query could lock out normal shutdown, leaving a socket behind. | Latch only a mismatched reply. Permit a bounded cleanup lookup after cancellation and revalidate before sending shutdown. Inspect single assignment, order and mismatch controls. |
| R28 P2 | AC58/61, Child.compare. Restoration of a changed input before the parent recheck could hide a discrepancy already seen by a child. | Latch child integrity failures from the first comparison, report separately from build counts and stop the runner on a flag or unreadable receipt. Check the channel, builder and parent paths and flag mutations. |
| R29 P2 | AC67, Runtime.authorize and start. Final filesystem or ancestor checks could cross a short grant expiry. | Retain the actual intersection deadline and repeat its sticky denial check after blocking work before spawn and PTY use. Inspect callback order and use mutations. |
| R30 P2 | AC58/59, publish_reports. Matching inodes could hide edited summaries. | Reopen each final report against its writer, check exact bytes before the completion checkpoint and fail publication on mismatch. Inspect order and comparison mutation. Inject truncation and same-size edits in N06. |
| R31 P2 | AC55/77, Server and Runtime. A leftover short socket lacked identifying case evidence. | Record actual directory, socket, workspace and PTY identities, expected and verified server separately. Check observation order and socket inode mutation. Historical evidence never authorizes deletion. |
| R32 P3 | AC52, registrations. A known controller on the wrong fixture could bypass key-only checks. | Compare SHA-256 of sorted JSON pairs of fixture and controller names using default Python formatting. Reject substitution of git_local for git_remote on git-ssh. |
| R33 P2 | AC55/58/77, consumer and loopback. A remote cleanup failure could be followed by local cleanup success and a misleading confirmed flag. | Record the disposable SFTP basename before transfer and require absence of the pending marker in Runtime.close. Check HTTP thread and listener there too. Inspect callback order and resource mutations. Treat the name as diagnostic evidence only. |
| R34 P2 | AC55/58, Journal. Replacing an empty package directory before its first log could redirect writes. | Hold each original directory through publication, compare all identities and permissions including empty directories and recheck test and case privacy. Inspect log handle order and identity and mode mutations. |

Linux execution needs a single waiter with default SIGCHLD, procfs children and child subreaper support. On macOS the dedicated account must stay quiet. New processes can prevent a clean audit. Never terminate an unidentified process based on a snapshot. Equipment inputs are limited to 4 MiB each and temporary copies require protected disposable storage. Exercise aborted sessions, credential loss, journal faults and drift separately under #15 and #16.
