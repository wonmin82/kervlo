# N02 LLVM bootstrap and independent audit evidence

[Issue 11](https://github.com/wonmin82/kervlo/issues/11) implements [Epic 9](https://github.com/wonmin82/kervlo/issues/9) §§4.3, 5, 6 and 8 on the N01 integration base. The [source matrix](n01-baseline.md) pins the original worker. The design baseline is 94a6654aeff01f17f97f8fc121115badf8df7c9b. The implementation was reviewed at 2547cfe1db28b2300ab3c2c43163c80e8a86cbaf, tree 655edf3c6d180fc2605fdf04ff5e82091ba04425, against 46531760e6b7f8a45df529650a85cedc2d549916, tree 25b69cf3f80f6135b4db1a75bab624e9bb5676f6. The PR and closeout identify the final source and integration revisions.

## Checklist in issue order and N05 contract

1. AC18, AC37, AC40, AC41. [engine.py](../lib/engine.py) registers only native archive LLVM 23.1.7 with cmake, ninja, llvm-bootstrap and source_dir llvm. [llvm_profile.py](../lib/llvm_profile.py) validates the exact §4.3 arrays and booleans. Keep the source URL, digest, provenance and update pattern. Declare cmake then ninja as build tools and zlib then zstd as runtimes. Pass no free-form defines or environment. The metadata-only shell entry remains until the atomic N05 switch. Its worker rejects direct LLVM builds. Remove the temporary fixed-options binding at cutover. Feed the effective options directly to engine.plan.
2. AC15, AC18. Compare [gcc_tools.py](../lib/gcc_tools.py), Builder.plan_build, Builder.check_development_inputs, Builder.build and Builder.run_stage in [kervlo.py](../lib/kervlo.py). Inspect the validated driver invocation name and its resolved target separately. Emit exclusive native cfg files before each configure, immediately after both private installs and after DESTDIR installation. Recheck selected inputs before commands. Darwin uses the SDK and linker without those files.
3. AC18, AC19. [adapters.py](../lib/adapters.py) resolves exact managed executables. Trace jobs through resources.parallelism, explicit --parallel and both LLVM pools. An override of 8 jobs and 2 links yields those arguments with a serial nested default. Link default is 1. The engine owns stage directories, publication and diagnostics. Only the final install gets DESTDIR. The fixed [install contract](../lib/llvm_contract.py) defines the private libc++ opt-in and exports.
4. AC37–AC41. Preserve COMMANDS in order, ending with lldb. Linux appends lldb-server then kervlo-clang-libc++, macOS appends only kervlo-clang-libc++. The totals are 29 and 28. LLDB stays out of stage 1. Stages 2 and 3 turn off all nine LLDB integrations. Only macOS sets use_system_debugserver to true. The upstream driver may perform default ad hoc signing. No Kervlo signing, certificate changes, server copy or security configuration is implemented.
5. AC42, AC44. [apple_server.py](../lib/apple_server.py) validates the selected SDK and developer tools in the isolated probe environment. It prefers Contents/SharedFrameworks and uses the developer Library/PrivateFrameworks candidate only after absence. Invalid candidates fail. Diagnostic output records time, provider, path, slice, Apple signature requirement and digest. Check time and selection stay outside the build ID. Each ordinary request preflights every pending build before starting any. Independent build-test installations retain their earlier results.
6. AC19, AC21, AC23. [audit.py](../lib/audit.py) selects by exact package, version, OS and architecture. Review Audit.inspect_files and llvm_outputs for confined exports, native ELF and Mach-O types, CPU OpenMP and resource header, native Linux CRT objects, private prefix bytes, LLVMConfig.cmake, launcher and optional llvm-lit. The Linux x86-64 i386 exceptions remain conditional on presence in lib/clang/23/lib/linux. Keep CRT, ASan, standalone UBSan, minimal UBSan and Scudo rules separate. Public aliases, invalid sections, unsupported tags, unexpected dependencies or versions, invalid SONAME or RPATH and replacements fail.
7. AC23, AC44. [store.py](../lib/store.py) retains generation checks and schema 2 with identity 4. Verify through verify_builds under the store lock. A fresh successful audit returns a mapping keyed by exact build tuples to VerifiedBuild(package, version, build_id, prefix), including newly checked runtime dependencies. Use a fresh verification set for independent observations. AuditFailure.details carries rule, inspection, path, expected architecture and observed data into [build_diagnostics.py](../lib/build_diagnostics.py). Verify private OpenSSL by full ID. With no public history it cannot activate or roll back. Public CMake activation and rollback follow its own exact recorded OpenSSL dependency, without reading a current recipe. No previous-generation migration.

## Acceptance ledger

S records source inspection only. The S, F and N applicability counts are 12, 11 and 12. N06 (#15) owns isolated checks and N07 (#16) owns native checks on both macOS architectures and both glibc Linux architectures. N/A means the method does not apply. No approval for F or N is implied.

| AC | Static observation and follow-up | S | F | N |
|---|---|---|---|---|
| AC15 | GCC/G++ targets and versions, archive, frontends, linker input, startup objects and header layouts feed identity. Check drift, the six cfg locations and x86_64-pc-linux-gnu alias. | PASS | NOT_RUN | NOT_RUN |
| AC18 | Review the minimal stage, previous private drivers, full projects and runtimes, nested linker flags, host ABI and final-only utilities. Check effective CMake cache, SDK, native CRT and libc++ behavior. | PASS | N/A | NOT_RUN |
| AC19 | Required library, header, integration files and exported targets checked before publication. Inject missing, wrong-type and escaping artifacts and private paths across chunk boundaries. Verify actual OpenMP separately. | PASS | NOT_RUN | NOT_RUN |
| AC21 | Exactly two optional i386 CRT objects and four shared runtimes. Exercise malformed files, public aliases, mismatched providers and readelf failures. | PASS | NOT_RUN | NOT_RUN |
| AC23 | Preflight, doctor and both audits share the selector. Test version drift, missing catalog, common versus target-only capability errors and exact historical dependencies. | PASS | NOT_RUN | NOT_RUN |
| AC37 | Darwin stages 2 and 3 include lldb once. Check all 28 ordered targets on both architectures. | PASS | NOT_RUN | NOT_RUN |
| AC38 | Darwin system server option in both full stages and no packaged debugserver. Compare actual server selection during authorized debugging. | PASS | NOT_RUN | NOT_RUN |
| AC39 | Apple signature verification only. Mach-O loader boundary unchanged. Check default signing behavior and any certificate error on real tools. | PASS | NOT_RUN | NOT_RUN |
| AC40 | Linux retains the 29-command order and omits Apple server inputs. Check native server and ABI. | PASS | NOT_RUN | NOT_RUN |
| AC41 | LLDB SWIG, Python and Lua disabled with the other six features. Verify effective options while retaining engine and build Python. | PASS | NOT_RUN | NOT_RUN |
| AC42 | Check selection at doctor, preflight, install, commands and publication. Simulate wrong slices, unsafe links, changed selections, zero starts and preserved earlier independent installations. | PASS | NOT_RUN | NOT_RUN |
| AC44 | Reuse, verification and profile history avoid server checks. Test two builds, exact active links, conflicts and rollback after changing server availability. | PASS | NOT_RUN | NOT_RUN |

## Reproduction

Linux x86_64, Git 2.56.1, Bash 5.2.37, ShellCheck 0.11.0 and Python 3.12.14. Local commands from the checkout root. The grammar remains 3.9 on the N01 base. For a later target sync use the current workflow grammar and retained entry-point checks.

```bash
set -eo pipefail
scripts=()
while IFS= read -r -d '' path; do
  case "$path" in *.sh|bin/kervlo) scripts+=("$path") ;; esac
done < <(git ls-files -z)
for path in "${scripts[@]}"; do /bin/bash -n "$path"; done
shellcheck -x "${scripts[@]}"
echo "Bash syntax and lint ${#scripts[@]}"
python3 -I -S -B - <<'PY'
import ast, pathlib, subprocess
paths = subprocess.check_output(["git","ls-files","-z","--","*.py"]).split(b"\0")
for name in filter(None, paths):
    path = pathlib.Path(name.decode())
    ast.parse(path.read_bytes(), filename=str(path), feature_version=(3,9))
print("Parsed",len(paths)-1)
PY
python3 -I -S -B checks/n01.py
python3 -I -S -B checks/n02.py
git diff --check
git diff --cached --check
git diff --check 46531760e6b7f8a45df529650a85cedc2d549916 HEAD
git diff --check 46531760e6b7f8a45df529650a85cedc2d549916
git status --short
git log -1 --format='%H %T'
```

PASS with exit 0 for 28 Bash syntax and lint inputs, 19 Python parses, N01 including the updated R08 guard and existing negative controls, N02 including 11 specific negative controls and whitespace checks. The shell delta uses Bash 3.2 array append and conditional syntax only, without GNU-specific utilities. No Zsh entry point changed. Hosted CI NOT_RUN under main-only workflow filters. The N02 checker initially failed on two calls on one line and on a nested function sharing a method name. It now compares line and column positions and selects module or class definitions explicitly.

These checks inspect source and modified copies in memory. They cannot prove actual CMake outputs, tool discovery, signing identifiers and filesystem permissions on supported Apple installations, successful compilation, native loader behavior, race freedom or debugger permissions. No CLI, recipe, worker, runtime fixture, source download, package build or debugger was run.

## PR 20 review follow-up

The original 11 controls refer to 2547cfe. Review of 26c2297 added R01–R07 at 574636f (18 controls). The second review found a remaining R03 multiline override, R08 unrelated OpenMP aliases and R09 missing unversioned private libc++ linker inputs. The checker at 6345c07 rejects 21 mutations, including a first-line-only lit scan, a wrong OpenMP parent and a bypassed libc++ linker check. R10 distinguishes these counts by revision. R11 routes the unversioned linker through artifact inspection so failures identify its own path. That brought the total to 22 at ac273ae. A fresh review found that matching only ordinary set commands missed a second lit assignment using a bracket argument or a comment. The 23rd mutation removes the single literal occurrence requirement. This check assumes the fixed LLVM generator format and makes no claim of interpreting arbitrary CMake code. Use the commands above and the pinned PR ledger for exact results.

The GCC preflight supports native ELF libstdc++.so inputs. For the private LLVM libc++ provider, the audit accepts a direct link to the ABI library or a Linux INPUT script selecting libc++.so.1 with optional private -lc++abi and -lunwind. N07 must verify these layouts and the upstream CMake setting on actual hosts.
