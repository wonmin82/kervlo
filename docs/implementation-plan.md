# Kervlo implementation plan

This document preserves the Phase 1 design specification. See the [operator guide](usage.md) and [package and verification guide](packages.md) for delivered behavior and open items. The initial implementation is a new project, not a Git-history migration. Existing Dotfiles buildpkg scripts are reference material only. Respect their licensing; write new implementation rather than blindly copying code.

## Phases

| Phase | Repository | Scope |
| --- | --- | --- |
| 1 | Kervlo and Dotfiles | Fresh repository, policy, initial docs, static CI, coordinated issues |
| 2 | Kervlo | Implementation and static verification in one phase, one implementation PR |
| 3 | Dotfiles | Optional shell integration, legacy migration preparation, static verification, one implementation PR |
| 4 | Both | Cross-repository review, fixes, migration plan, authorized merge and closeout; runtime verification remains pending |

Track implementation in [wonmin82/kervlo#1](https://github.com/wonmin82/kervlo/issues/1) and Dotfiles integration in [wonmin82/dotfiles#47](https://github.com/wonmin82/dotfiles/issues/47). Do not merge or delete branches or close issues without explicit authorization. Integrate Kervlo first; do not bypass Dotfiles required CI. Each repository uses its own AGENTS.md and Git history.

## Phase 2 requirements and acceptance criteria

### P2-01 to P2-03: Engine, recipes and sources

- Small Bash 3.2 CLI (`bin/kervlo`), focused libraries under `lib/`, trusted Bash recipes under `packages/`, version-specific patches under `patches/`. Introduce files only as needed; avoid a custom DSL or speculative frameworks.
- Detect native OS and architecture (including Rosetta) and inspect host prerequisites. Reject unsupported host combinations with actionable errors. macOS may use Apple Clang, SDK, Apple linker, system ABI and compatible Python; Linux may use host compiler, development headers, system libc and C++ runtime. Never implicitly invoke or depend on a third-party package manager; do not automatically install missing prerequisites. Define explicit allowlists and distinguish pre-provisioned host prerequisites from managed source dependencies.
- Pin latest suitable stable upstream versions at implementation time, official HTTPS URLs and authoritative SHA-256 checksums; use official signatures when supported and trusted keys are available. For Android Repo, verify the release signature during recipe registration or update and record its provenance. Installation verifies the exact pinned SHA-256, including cached and supplemental sources. No invented version/hash values; an unverified recipe must fail closed or remain explicitly unsupported. `check` reports available updates; only pinned, reviewed recipes may be installed/upgraded. Verify cache contents on reuse; stage downloads safely; reject archive path traversal, absolute paths, unsafe links/special entries before extraction. Review legacy patches and drop obsolete ones with rationale.

### P2-04 to P2-06: Dependencies and build environment

- Declare build and runtime dependency names, host prerequisites and selected features. Resolve exact versions from the single package catalog and record the resolved version and build ID in each installation. Resolve deterministic DAG order; reject cycles, missing recipes and ambiguous build IDs. Reuse compatible exact installs. Record actual dependency build IDs, including those required transitively at runtime. No version-range solver or central database.
- Use a controlled environment, explicit host and managed tools, temporary HOME/TMPDIR, scoped flags, SDK and compiler selection. Preserve proxy/certificate support only as explicitly allowed; never silently inherit arbitrary toolchain variables. Bound pkg-config and CMake search paths/registries; account for implicit compiler/system defaults. No global LD_LIBRARY_PATH, DYLD_LIBRARY_PATH, LD_RUN_PATH, LIBRARY_PATH, CPATH, PKG_CONFIG_PATH, CMAKE_PREFIX_PATH, CC/CXX or SDKROOT changes. Detect unexpected external dependencies; no absolute isolation claims.
- Support necessary Make, Autotools, CMake, bootstrap and custom recipes. Add adapters (e.g. Meson for GLib) only if required by selected features and document their dependencies. Separate jobs and link parallelism where applicable. Use upstream supported options and host ABI; no automatic host package installation.

Approved Git Rust integration (R97–R109) uses an installed native Cargo and rustc pair only for new Git builds, including builds needed by Repo. Limit discovery to an explicit bin directory, then active installed Rust from the invoking environment, then system directories when no active candidate exists. Validate the actual tools before probing and keep the caller's PATH out of the worker. Resolve recognized rustup proxies by reading installed toolchain data. Cargo uses a private home and offline resolution with pinned sources. Its version and path are provenance in installation record schema 2. Identity schema 4, stored hashes, and required runtime fingerprints retain their existing contracts. See the [operator guide](usage.md#host-rust-for-git) for discovery limits and the [package guide](packages.md#git-rust-and-python-native-retest) for release evidence.

### P2-07 to P2-10: Store, runtime, activation and lifecycle

Default layout:

```text
~/.local/bin/kervlo
~/.local/kervlo/
  packages/<name>/<version>-<build-id>/
  profiles/<profile-id>/bin/
  profiles/<profile-id>/share/man/
  active -> profiles/<profile-id>
  state/
~/.cache/kervlo/downloads/
~/.cache/kervlo/work/
```

- Each build has an independent immutable-after-publication prefix. Derive build ID from canonical source checksums, relevant recipe/patch contents, platform/architecture, host compiler/SDK identity, options and actual dependency IDs. Avoid claiming bitwise reproducibility. Record schema-versioned, validated plain-data metadata, dependencies and exports; never source installed metadata.
- Configure for final prefix, stage with DESTDIR when supported and publish safely on the same filesystem. For direct installation use a fresh unactivated unique prefix, mark incomplete installs, prevent reuse or activation until validated; recover safely. Preserve previous active version on all failures. Do not silently overwrite unmanaged data.
- Use explicit dependencies, ELF RPATH/RUNPATH (including transitive library objects), Mach-O install names and LC_RPATH. Prefer upstream-supported static/shared policy. Check architectures, loader dependencies, temporary path references, and unexpected external libraries before activation; allow documented host-system paths and exact declared prefixes. Account for loader resolution limitations and dynamic plugins. Implement runtime verification capability for future user use; do not execute it in initial development.
- Export only declared executables and manual pages. No merged active lib/include/pkgconfig. Preserve executable resource lookup and version-matched helpers (e.g. mc wrapper); use wrappers where symlink invocation would break resource resolution, document a stable public helper contract with Dotfiles. Reject conflicting exports. Construct a complete profile, validate all links and switch active safely under lock using platform-correct link replacement; do not claim full transactionality. No automatic shell edits.
- Install/upgrade activates eligible packages only after verification; private dependencies remain unexposed. Support activate, deactivate, rollback, explicit remove and cleanup. Protect active/retained profile references and dependencies; define retention and explicit release of old rollback profiles so cleanup is possible. Do not automatically delete existing installation or user data. Ensure cached command resolution considerations are documented.

### P2-11: CLI

This table records the Phase 2 contract. [Issue #7](#multi-package-operations-issue-7) later replaced the positional `NAME BUILD-ID` forms with `NAME:BUILD-ID` and added multiple targets and `--all`. See the [operator guide](usage.md#cli) for the current interface.

| Command | Contract |
| --- | --- |
| `kervlo list` | Supported, installed, and active package information |
| `kervlo doctor [NAME] [-j N] [--link-jobs N]` | Inspect prerequisites and preview CPU-based job limits without installation |
| `kervlo check` | Read-only upstream release metadata check |
| `kervlo build-test [NAME ...] [-j N] [--link-jobs N] [--diagnostics]` | Sequential ordinary installs in an isolated, retained test run |
| `kervlo install NAME [-j N] [--link-jobs N]` | Pinned source build and install, activate declared exports on success |
| `kervlo upgrade NAME [-j N] [--link-jobs N]` | Reviewed pinned new build; preserve old build on failure |
| `kervlo activate NAME BUILD-ID` | Switch to an eligible installed build |
| `kervlo deactivate NAME [NAME ...]` | Remove the named packages' exports in one verified profile switch |
| `kervlo rollback NAME` | Restore previous eligible activation |
| `kervlo remove NAME BUILD-ID` | Remove only unreferenced managed installation |
| `kervlo remove NAME --all` | Plan and remove all builds of one package when every build is unprotected |
| `kervlo autoremove` | Remove private builds outside the runtime closure of retained profiles and public installations |
| `kervlo remove --all` | Empty activation, release rollback history and remove installed builds while keeping caches |
| `kervlo purge` | Remove all installations and inactive history and clear managed caches while preserving roots, markers, the lock inode and the CLI |
| `kervlo verify NAME [BUILD-ID]` | Inspect all installed builds of a package or one exact build and its runtime dependencies |
| `kervlo clean`, `kervlo clean --release-rollback` | Clean managed download/work/staging data or explicitly release inactive rollback profiles |
| `kervlo shellenv [sh\|bash\|zsh]` | Read-only POSIX code that adds the stable public paths to `PATH` and `MANPATH` after lightweight validation. See [Shell environment interface](#shell-environment-interface-issue-3) |
| `kervlo --help` | Document arguments, defaults, errors and exit codes |

Provide a user-authorized CLI installation method (e.g. a checked link to a stable checkout), preserving existing `~/.local/bin/kervlo` if unmanaged. No automatic deployment or shell edits.

Approved R110–R155 extend the existing engine with a user-invoked sequential build test. Plan from the catalog before creating a run. Reuse the existing install entry point with the selected Python and Rust discovery context, a private HOME and an allowlisted environment. Continue ordinary install failures, stop on runner errors and interruption, and compare source fingerprints around attempts. Retain the test store, cache, logs, event journal and derived summaries. See the [operator contract](usage.md#native-build-tests).

The build-test install child also collects bounded failure evidence before scratch cleanup. The runner records available host observations and adds evidence paths and collection status to the attempt reports. The `--diagnostics` flag still selects the existing advisory binary path scan. Native acceptance of failure retention is pending. See the [failure diagnostics retest](packages.md#failure-diagnostics-retest).

R156–R167 separate observed package outcomes from runner errors and count attempts at successful process creation. Check isolated Store/cache roots without initializing them. Track separate source and execution fingerprints and preserve established outcomes through report publication. A signal observed before the final publication check is reflected in the run outcome. After that boundary the retained reports determine the exit status.

### P2-12 to P2-14: Recipes and LLVM

Major packages: CMake (bootstrap, functional HTTPS/TLS for general use), Ninja, LLVM, Git, Vim, tmux, Wget, Cppcheck, Midnight Commander, Android repo (verified upstream script, not native compilation). Preserve legacy major functionality or document platform-specific limitations and deferred features explicitly. No automatic replacement of existing Python/Go/Rust ecosystem tools; keep legacy behavior separately until reviewed.

CMake keeps bundled libraries where upstream selects them, the macOS system curl default and managed OpenSSL settings. Disable the optional bundled-curl Libidn2 lookup through bootstrap. Keep its existing dependency graph. See the [provider review](packages.md#cmake-host-dependencies-and-idn).

R168–R179 disable Wget's optional host libuuid discovery and retain upstream WARC UUID generation. Linux LLVM planning and doctor validate the selected GCC/G++ development inputs. A native target configuration in the three Clang build trees, both bootstrap prefixes and final LLVM prefix carries the same explicit GCC selection across compile, link, runtime and builtins commands. Bind the selection to Linux LLVM host identity and build provenance. Keep Apple SDK behavior, the private libc++ driver, existing metadata schemas and mandatory audits.

R180–R185 and R187 retain compiler-rt's existing architecture discovery and add a mandatory, path- and type-specific audit for two i386 CRT link inputs in LLVM 23.1.7 on Linux x86-64. Staged and installed audits share the rule and preserve strict native executable and shared-library verification. The [current policy and reported failure](packages.md#llvm-i386-crt-target-objects) and [native retest](packages.md#llvm-target-object-audit-retest-r180r187) document the scope. The native-only compiler-rt alternative was considered. The approved option D preserves the existing CRT and builtins configuration.

The follow-up permits four exact private i386 compiler-rt shared runtime paths under the same platform, package and version gate. The `ET_DYN` rule checks ELF structures, loader metadata and target ABI dependency names without resolving them through the native provider checks. The `ET_REL` CRT rule remains in force. Publication, i386 dependency compatibility and i386 execution await native verification. See the [LLVM target audit policy](packages.md#llvm-i386-crt-target-objects).

The shared-runtime inspection originally required GNU `readelf` with `-wN` support to disable separate debug-file discovery. It still requires clean mandatory ELF inspection, including lint and symbol versions. The [native retest](packages.md#llvm-install-tree-and-shared-runtime-retest) covers the host capability and the reported DWARF warning. Issue #5 applies one invocation and failure policy to every ELF audit inspection. Its decision D01 makes `-wN` optional, used wherever the selected tool lists it. See [LLVM ELF audit corrections](#llvm-elf-audit-corrections-issue-5).

Dependency candidates (verify actual requirements and platform support against target releases): pkgconf, zstd, zlib, OpenSSL, libcurl, libevent, ncurses, Expat, PCRE2, GLib, libssh2, Z3, SWIG, compatible Python and any necessary transitive build tools/libraries. Prefer explicitly allowed host SDK/system libraries when suitable. Do not treat this candidate list as an exhaustive dependency closure or promise every optional feature. Resolve bootstrap order without cycles (e.g. CMake bootstrap before Ninja; if CMake needs TLS, bootstrap OpenSSL with host tools or use a verified supported host TLS configuration). Do not disable TLS in the exported general-purpose CMake merely to simplify bootstrapping.

LLVM: official stable monorepo release; Stage 1 host compiler -> Stage 2 Stage 1 Clang -> Stage 3 Stage 2 Clang. Separate build directories and intermediate tools; use upstream bootstrap facilities where suitable. Only final Stage 3 is published. Prefer native target(s), allow explicitly supported additional targets. Provide LLVM Core, Clang, clang-tools-extra, LLD and compiler-rt; build libc++, libc++abi, libunwind where supported and make custom C++ runtime opt-in using documented Clang configuration. Default macOS Apple SDK/libc++/system linker and Linux host ABI. Review LLDB, OpenMP, Polly and other historical features, including SWIG/Python, debugserver and platform availability. Do not claim unsupported combinations. Export explicitly selected clang/clang++, clangd, clang-format, clang-tidy, llvm-* tools and supported lld variants; do not expose generic cc/c++, ld/ar/nm/strip by default. No PGO/LTO in initial scope. Keep stages 2 and 3 comparable where appropriate; no reproducibility claim.

Stage 3 enables private LLVM utility installation so the installed CMake package uses its installation prefix for the default lit path. The utility inventory, launcher availability and mandatory path audit await the [native retest](packages.md#llvm-install-tree-and-shared-runtime-retest).

### P2-15 to P2-19: Safety, docs, verification, CI and PR

- Reject root installation; no sudo. Validate identifiers and owned paths, archive extraction, symlinks/hardlinks, file types, permissions, lock handling, cleanup, failure recovery, interrupted installs, references and profile replacement. Avoid unsafe globbing/recursive deletes. Explicitly document same-user races and trusted-source execution boundary; no security sandbox claim.
- Keep published installation permissions strict. For marked work and staging data, inspect ownership, file types and filesystem boundaries in read-only plans. During confirmed cleanup, only verified directory descriptors may be used to normalize scratch permissions. Remove the marker after the payload. Preserve markerless scratch for locked manual recovery.
- Document actual architecture, packaging contract, CLI usage, host prerequisites, platform support matrix, migration, cleanup, rollback, security limitations, and runtime verification follow-ups. Include legacy feature correspondence and source/checksum provenance. Keep README status honest.
- Static verification only as defined in AGENTS.md. Use existing tools locally. Only GitHub-hosted runners may install missing static verification tools from their package repositories. Use existing tools on self-hosted runners. No Kervlo package source or dependency downloads, configuration, builds, installation, runtime tests or fixtures, CLI execution for validation, performance measurement or deployment. Read official docs and release metadata only. Report exact commands, the checked source revision, actual tool versions, skipped checks, missing tools and failures. Inspect workflow coverage as implementation evolves.
- Submit one dedicated implementation PR against `main`, branch `codex/<issue-number>-implement-kervlo`, reference Dotfiles #47, no auto-close or auto-merge. Respect approval/CI requirements. Report runtime verification pending and all remaining scope/defects. No merge without explicit authorization.

### Phase 2 review decisions

- Validate tar member identities and all link targets before extraction. Create regular files and directories before links, and copy hard-linked regular payloads into independent files.
- Use symlinks for ordinary exports. When upstream needs its own invocation path, allow an explicit exec wrapper bound to the selected build ID.
- Audit each installed object's own supported native loader context and reject effective temporary paths. Scan for unclassified native binary path prefixes only when the command requests `--diagnostics`. Stage with the full managed work and staging restrictions and verify every newly published build. Run the optional byte scan only during installed verification, once per build per command. Keep required audits and build identity independent of that option.
- Verify reused build tools and their runtime closures before building consumers. Distinguish host requirements for core commands and selected adapters and recipes. Keep persistent tool references on verified stable paths.
- Keep exact build dependencies and output-affecting options in identity. Worker parallelism controls execution. Ordinary cache cleaning preserves rollback history. Releasing inactive history requires an explicit option.
- Track declared external runtime tools separately from host build prerequisites. Verify their stable paths and compatibility before relying on installed records. Record relevant host build provenance separately from identity and preserve the meaning of previous record schemas.
- R200–R208 apply primary-group trust to selected host files and their ancestors on Linux and macOS. Group write requires ordinary-user ownership and the process's primary GID, with matching real and effective credentials. The decision treats the primary group as trusted, including shared groups. Preserve path diagnostics, external runtime fingerprints, historical record hashes and schemas, and the strict host ABI and managed-storage policies. See the [operator contract](usage.md#host-tool-and-runtime-permissions) and [native retest](packages.md#primary-group-host-permission-retest-r200r208).
- R193–R194 are superseded by R200–R202. The earlier decision B required Linux private-group exclusivity, files-only NSS, local filesystem eligibility and POSIX access ACL proof. Decision D removes those checks. Retain R188–R190 diagnostics, R192 integrity protections, R197 lifecycle checks and R199 tracking. Update R191 and R196 documentation and platform scope, refine R195 host path validation under R204, and use the revised R198 cases under R208. [Earlier implementation and evidence](https://github.com/wonmin82/kervlo/issues/1#issuecomment-7671025698).
- Identity schema 4 records exact optional host interpreters for private executable scripts. Keep installation record schema 2 and support its identity schemas 3 and 4, plus legacy record schema 1 with identity schemas 1 and 2. Retain the original hashes. Reuse and profile operations audit the policy stored with each exact build. Only an absent interpreter leaf on a verified host path can warn, without weakening checks on required tools, public exports, managed paths or artifact contents.
- Compare ELF version requirements with definitions in the exact provider selected by the supported loader policy. Keep the engine-wide identity hash and lightweight read-only version lookups. Provide a fail-closed recovery procedure for damaged activation state.
- Keep the installation root owner-writable only during a managed move and pre-seal validation. Require an exactly protected root before treating a prefix as installed. Restore protection if a removal fails before the move.
- Plan bulk removal from exact installed runtime references and remove consumers before providers. Support a read-only `--dry-run` and confirmation or explicit `--yes` for bulk changes. Hold the existing exclusive lock across confirmation and execution. Preserve unmanaged data and report partial progress.
- Choose automatic build jobs from visible CPU limits, including Linux affinity and cgroups. General packages and LLVM use the same default. LLVM's link pool defaults to one and its nested builds run one job at a time. Resolve explicit overrides from CLI first and the environment second. Record actual job counts in provenance and exclude CPU measurements and parallelism from identity.

### Deferred multilib support (R186)

All twelve requirements below are deferred. They describe a future compiler package and audit contract. The scoped CRT and shared target-runtime rules cover the listed LLVM artifacts through mandatory structural and metadata inspection. A general 32-bit development toolchain, linking, dependency compatibility, execution, arbitrary foreign ELF, SDKs and sysroots are outside Phase 2 acceptance.

| ID | Future requirement |
| --- | --- |
| ML01 | Model host and compiler execution architectures separately from the code-generation and runtime targets, target triples, ABIs and object formats. Start by evaluating Linux x86-64 with a native runtime and optional i386. Consider ARM64 with AArch32 only after checking the host ABI and upstream support. |
| ML02 | Keep LLVM code-generation backends separate from installed runtime targets. `KERVLO_LLVM_EXTRA_TARGET` continues to add a backend only. Review separate runtime selection and its interface before implementation. |
| ML03 | Declare target artifacts in package metadata by exact install scope, role, architecture, ELF class, byte order, triple, ABI, type and dependency policy. Replace the scoped LLVM rule when the declarative policy covers its contract. |
| ML04 | Require native architecture for host executables and shared libraries. Validate target objects against their declared ABI, target shared runtimes against their own dependency closure and target executables against an explicit execution policy. Continue applying integrity and role-appropriate loader checks. |
| ML05 | Validate static archive structure and member format, class and architecture. Define mixed architecture, confined thin archives, LLVM bitcode, malformed entries and resource limits. Retain whole-file digest checks. |
| ML06 | Resolve target libraries with ABI and architecture-aware SONAME, loader, search paths, RPATH/RUNPATH and symbol version checks. Keep exact target glibc and compiler runtimes distinct from host providers. Reject ambiguous matches across 32-bit and 64-bit libraries. |
| ML07 | Preflight target libc and C++ headers, CRT objects, libgcc or compiler-rt, linker support and host multilib prerequisites. Report object generation, executable linking and execution readiness separately. Preserve user control over prerequisite installation. |
| ML08 | Specify target runtime filenames, resource paths and lookup order. Keep native and target libraries distinct and account for explicit targets and sysroots, existing GCC configuration and private libc++. |
| ML09 | Model runtime targets, ABI, development inputs, exact runtime dependencies and artifact policy in identity and provenance as applicable. Preserve historical hashes and records. Design reader compatibility and any required schema migration before adopting new metadata. |
| ML10 | Evaluate native-only, explicit targets and discovery of complete supported environments as future user policies. Report available and installed targets, selected configuration, missing prerequisites and architecture/ABI failures in diagnostics and doctor. |
| ML11 | Preserve install, reuse, verify, activate, rollback, deactivate, remove, reference protection and build-test behavior. Keep target objects private and preserve native activation regardless of optional runtime availability. |
| ML12 | Verify native x86-64 and combined i386/x86-64 builds with complete and incomplete prerequisites. Check C/C++ objects, executable links and supported execution, target CRT/builtins, sanitizers, coverage/profiling, archives and shared runtime closure. Cover bad architecture/ABI and regressions in native ELF, ARM64, macOS and lifecycle operations. |

### Shell environment interface (Issue #3)

[Issue #3](https://github.com/wonmin82/kervlo/issues/3) approves Shell Environment Integration Design v1.1 (2026-12-14), including decisions SE01–SE18 and review findings SER01–SER16. It is a separate Phase 2 follow-up to the core implementation in #1 and #2. `kervlo shellenv [sh|bash|zsh]` is a read-only interface for the stable public paths `~/.local/kervlo/active/bin` and `~/.local/kervlo/active/share/man`. Kervlo owns this interface and validates its managed path structure. Dotfiles owns startup sequencing, overall command precedence, Homebrew and mise integration, user overrides and legacy migration. The [operator contract](usage.md#shell-environment) documents the delivered behavior.

`lib/kervlo.py` adds the subcommand, an early return after argument parsing and before host detection, and the generator. `lib/store.py` adds the shared active-link format check and a lock-free structural check of the public profile directories. `Store.active()` keeps its full profile verification. The change leaves `bin/kervlo`, recipes and pins, `lib/build.sh`, `lib/audit.py`, `lib/build_test.py`, `lib/resources.py`, metadata schemas, identity policy, build isolation, lifecycle behavior and Dotfiles unchanged. Additional shells, caches, launcher optimizations, separate engine and CLI fingerprints, an LLVM shared jobserver, multilib, catalog and versioning changes and legacy removal remain deferred.

The user reported successful builds of all 26 existing packages, including LLVM, at an earlier revision. That report is not evidence for the shellenv revision. Its exact build-test revision, platform coverage and full runtime acceptance remain tracked separately, and shellenv does not require an automatic rebuild of every package. The [Repo launcher maintainer evidence](packages.md#repo-265-maintainer-verification-record) and Core waiver are recorded separately from Shellenv verification.

| Decision | Final policy | Implementation |
| --- | --- | --- |
| SE01 C | Python generates evaluation-time shell code | The generated code reads `PATH` and `MANPATH` when the caller's shell evaluates it. The engine runs with the launcher's isolated system `PATH` and receives no `MANPATH`. The caller's `PATH` value reaches it only as `KERVLO_RUST_PATH` for Rust discovery, which `shellenv` does not read. |
| SE02 A | `sh`, `bash` and `zsh`, with `sh` as the default | Exact argparse choices. Every choice receives the same POSIX code. Other shells, extra arguments and unknown options are usage errors. |
| SE03 A | `PATH` and `MANPATH` only | The code assigns and exports only these two variables. |
| SE04 B | Prepend when absent and keep an existing position | `test` string equality with prefix and suffix removal detects an exact, case-sensitive colon-delimited component before each prepend. This implements the approved SPR04 option B in place of the earlier `case` test. |
| SE05 A | Prevent only new duplicates | Existing duplicates and unrelated components are left alone. |
| SE06 A | Preserve existing path components | Relative, nonexistent and empty components keep their text and order. An unset or empty `PATH` becomes the Kervlo path alone. |
| SE07 A | Preserve `MANPATH` colon and default-lookup markers | An unset or empty `MANPATH` becomes `K:`. Otherwise `K:` precedes the original string. |
| SE08 A | Stable paths when the Store is absent | No directory or file is created. |
| SE09 A | Stable paths without an active profile | An absent `active` link yields the same paths. |
| SE10 revised A | Validate HOME, the managed root and the lightweight active structure | `mode_safe_home()` and `managed_root()` without creation, where only a missing entry counts as absent. Each attempt then opens HOME, `~/.local` and the private store root through parent-relative descriptors and reads the marker and active link through them. It holds every directory with its first validated stat until a final check of identity, type, owner and mode. At most three attempts run. |
| SE11 B | Dotfiles invokes shellenv only when needed | Documented downstream contract. |
| SE12 revised A | Respect startup order, inherited project tools and user overrides | Documented downstream contract. Shellenv keeps existing positions. |
| SE13 A | Use the official CLI link for automatic Dotfiles integration | Documented downstream contract. |
| SE14 revised A | Preserve the environment on generator failure and distinguish evaluation failure | Failed validation prints no code, so a generator failure leaves `PATH` and `MANPATH` unchanged when its output is not evaluated. An evaluation failure can leave them partly updated, with no rollback. Output is written unbuffered so a write error keeps status 1. The documentation gives status-aware script, startup and function forms. |
| SE15 A | Preserve the engine-wide fingerprint | Engine digest coverage is unchanged. Later installs and upgrades can receive new build IDs. |
| SE16 B | Independent stacked PR | Branch `codex/3-add-shellenv` targets `codex/1-implement-kervlo` while #2 is open. |
| SE17 A | Existing static-only policy | Static checks only. Native acceptance remains pending. |
| SE18 A | Keep legacy buildpkg until an authorized migration | No legacy changes. |

| Review | Disposition |
| --- | --- |
| SER01 | Lightweight active-path validation without the full profile or installation scan. |
| SER02 | Documented trust boundary: a shell that inherits the paths skips the generator and does not revalidate the store. |
| SER03 | Homebrew ordering, `path_helper` and the current Homebrew prepend are Dotfiles responsibilities. |
| SER04 | Dotfiles protects inherited mise and project paths and user overrides. Shellenv identifies no tools. |
| SER05 | Shellenv preserves `MANPATH` markers. Dotfiles handles `MANPATH` apart from directory filtering. |
| SER06 | Independent stacked PR. Hosted CI stays pending until retargeting to `main`, without workflow changes. |
| SER07 | An unset or empty `PATH` becomes the Kervlo path alone, with the documented effect on command search. |
| SER08 | The optional CLI link and manual public path configuration remain compatible. |
| SER09 | Generation and evaluation failures are distinguished, including partial application. |
| SER10 | POSIX syntax without option, `IFS` or attribute changes. Zsh tied and unique parameters are documented. Exact matching avoids `case`, so Bash `nocasematch` does not apply (SPR04 option B). |
| SER11 | Python startup cost remains. Invocation-count goals are structural, and timing awaits approved measurement. |
| SER12 | Existing exact builds and records are preserved. The engine fingerprint impact is documented. |
| SER13 | Early dispatch before host detection. Code emission is not a claim of native build support. |
| SER14 | Stable CLI choices validated by argparse. |
| SER15 | The output contract is semantic. Whitespace, line count and syntax are not an API. |
| SER16 | Static checks SV01–SV20 and native acceptance ST01–ST36 below. |

#### Shell environment verification

Static verification follows AGENTS.md. The shellenv PR records the exact commands, checked revision, results and skipped checks. A native case never passes on the strength of source inspection.

| ID | Static review or check |
| --- | --- |
| SV01–SV04 | Python 3.9 AST parsing, in-memory compilation without imports, launcher isolation, CLI arguments and exit statuses |
| SV05–SV08 | POSIX syntax of the rendered template, safe quoting, exact `PATH` matching, `MANPATH` and complex colons |
| SV09–SV13 | HOME, managed root and active validation, unchanged full `Store.active()` checks, read-only operation without network access or toolchain probes |
| SV14–SV17 | Existing CLI regression review, Git whitespace, commit messages and hosted static CI |
| SV18–SV20 | Documentation and interface consistency, unchanged identity and schema policies, target-relative PR scope |

Shellenv PR #4 was originally stacked on Core PR #2. Core was integrated first, and Shellenv was retargeted to `main`. The target-relative review and required hosted static checks are recorded in [PR #4](https://github.com/wonmin82/kervlo/pull/4).

A standalone Python model of the POSIX `test` and prefix and suffix removal rules checks the generated matching condition against the colon-delimited containment rule. It models the documented semantics and does not evaluate shell code.

Static shell checks must not run startup files. Before running a checker, confirm from its documentation that the invocation reads none, and remove inherited startup variables. A non-interactive `dash -n` under `env -i` reads neither `ENV` nor a profile. A non-interactive `bash --norc --noprofile -n` under `env -i` has no `BASH_ENV` and reads no startup file. ShellCheck parses without running a shell. Zsh always sources `/etc/zsh/zshenv`, even with `-f`, so `zsh -n` is not run and its syntax check stays pending for native acceptance. An earlier `zsh -n` check on the PR branch sourced the reviewer's `~/.zshenv`, and the following `zsh -f -n` checks sourced the system `/etc/zsh/zshenv`. The PR records those runs.

#### Shellenv PR review (SPR01–SPR15)

The second review added SPR10–SPR15 and approved option B for SPR04. SPR10–SPR12 complete SPR02, SPR13 completes SPR03, and SPR14 and SPR15 complete SPR06. Option B changes how exact matching is implemented, not the public CLI or its usage.

| Review | Priority | Finding | Disposition |
| --- | --- | --- | --- |
| SPR01 | High | Absence and lookup failures were indistinguishable | Resolved in code. `lookup()` treats only a missing entry as absent, and `managed_root()` and the shellenv checks use it. Native verification is pending under ST18 and ST19. |
| SPR02 | Medium | Directory identities were not rechecked against the active link | Resolved in code, then completed by SPR10–SPR12. Descriptors from HOME to `share/man` stay open with their first validated stat until a final check against the current entry and the held descriptor. Native verification is pending under ST18–ST22. |
| SPR03 | Medium | Initial active reads were outside the retry | Resolved in code, then completed by SPR13. Each attempt starts again from HOME and reads the link with lstat, `readlink` and lstat. Native verification is pending under ST21. |
| SPR04 | Medium | Bash `nocasematch` made the earlier `case` test case-insensitive | Resolved in code with the approved option B. `test` string equality and prefix and suffix removal replace `case`. The public CLI and its usage did not change. Native verification is pending under ST02–ST05, ST09, ST10, ST12 and ST13. |
| SPR05 | Medium | A buffered stdout failure could change status 1 to 120 at exit | Resolved in code. Output is written unbuffered to the descriptor, looping over short writes. Native verification is pending under ST28. |
| SPR06 | Medium | Usage examples could hide generator or evaluation failure | Resolved in documentation and CLI help, then completed by SPR14 and SPR15. |
| SPR07 | Low | Static checks ran shell startup files | Resolved in procedure. dash and bash checks run under `env -i` without startup files. The zsh syntax check is not run. |
| SPR08 | Low | Launcher isolation was described inaccurately | Resolved in documentation. The caller's `PATH` reaches the engine only as `KERVLO_RUST_PATH`, which `shellenv` does not read. |
| SPR09 | Low | Downstream retry after a failed invocation was undefined | Resolved in the documented Dotfiles contract. Phase 3 verifies it under ST35 and ST36. |
| SPR10 | Medium | An inactive store succeeded without rechecking the private root | Resolved in code. The final check also runs for an absent `~/.local`, an absent store and an inactive store, so the private root is revalidated in every state. Native verification is pending under ST16 and ST18. |
| SPR11 | Medium | The final check did not compare with the first validated stat | Resolved in code. Each held directory compares its first stat, the current entry and the descriptor for device, inode, type, owner and mode. A valid change is retried and an unsafe one fails. Native verification is pending under ST20. |
| SPR12 | Medium | Parent paths and the descriptor marker check were incomplete | Resolved in code. HOME, `~/.local` and the store root are opened through parent-relative descriptors. The marker policy is applied to the opened file, and the entry is rechecked after reading. Native verification is pending under ST18 and ST19. |
| SPR13 | Low | The retry scope did not match the documented contract | Resolved in code and documentation. Only an observed change in the recorded state retries, with fresh descriptors from HOME and at most three attempts. Unsafe permissions, invalid markers, malformed links and access or I/O errors fail. Native verification is pending under ST21 and ST22. |
| SPR14 | Low | The help example neither propagated failure nor cleaned up | Resolved in CLI help and documentation. The help states the evaluation rule and points to the status-aware forms in the operator guide. Native verification is pending under ST28. |
| SPR15 | Low | Environment-preservation wording contradicted partial evaluation | Resolved in documentation. A generator failure leaves the variables unchanged when its output is not evaluated, and an evaluation failure may leave them partly updated, with no rollback. Phase 3 verifies it under ST35. |

#### Shell environment acceptance (ST01–ST36)

Under C06 and C11, Shellenv closeout uses static verification and mandatory hosted checks. ST01–ST36 were not run and remain unverified. Future native execution requires approved disposable environments. ST31–ST36 also require the Phase 3 Dotfiles integration. Static review covers the logic, syntax and control flow behind ST01–ST05, ST08–ST13, ST15–ST22 and ST28.

| ID | Acceptance case | Status |
| --- | --- | --- |
| ST01 | POSIX sh and dash | Not run |
| ST02 | Bash 3.2. Sub-case: prefix and suffix removal and exact matching (SPR04) | Not run |
| ST03 | Current Bash. Sub-case: exact matching with `nocasematch` enabled (SPR04) | Not run |
| ST04 | Zsh native mode, including the zsh syntax check not run statically (SPR07). Sub-case: native pattern removal with the unquoted literal and the `*` wildcard inside double quotes (SPR04) | Not run |
| ST05 | `nounset` and `errexit`. Sub-case: unset `PATH` and `MANPATH` take the `-z` branch (SPR04) | Not run |
| ST06 | Zsh tied and unique variables | Not run |
| ST07 | Readonly variable error contract | Not run |
| ST08 | Unset and empty `PATH` | Not run |
| ST09 | Duplicates and existing position. Sub-cases: the exact Kervlo component at every position, and differently cased, prefixed and suffixed entries, including under Bash `nocasematch` (SPR04) | Not run |
| ST10 | Spaces, glob characters, newlines and relative components in existing entries with the revised generator (SPR04) | Not run |
| ST11 | Unset and empty `MANPATH` | Not run |
| ST12 | Leading, trailing and double colons with the revised generator (SPR04) | Not run |
| ST13 | Combined colon markers with the revised generator (SPR04) | Not run |
| ST14 | System and Kervlo manual lookup with `man -w` | Not run |
| ST15 | Missing Store | Not run |
| ST16 | Inactive and empty profile. Sub-case: an inactive store with unchanged valid private permissions (SPR10) | Not run |
| ST17 | Invalid HOME | Not run |
| ST18 | Invalid Store permissions and marker. Sub-cases: inaccessible `~/.local` and store directories, lookup failures distinguished from absence (SPR01), store permission changes before inactive success (SPR10), parent directory and store root permission failures, and marker mode, ownership and hard-link violations (SPR12) | Not run |
| ST19 | External and dangling active link. Sub-cases: invalid intermediate symlinks (SPR01) and parent directory symlink substitution (SPR12) | Not run |
| ST20 | Invalid profile ID and public directory structure. Sub-cases: directory replacement and mode change during validation (SPR02), and initial and final mode and ownership changes (SPR11) | Not run |
| ST21 | Concurrent profile switch. Sub-cases: active link removal before `readlink` and replacement during validation (SPR03), and root, marker and active link changes during validation, retry exhaustion and a stable permanent failure (SPR13) | Not run |
| ST22 | Read-only filesystem behavior. Sub-case: descriptor cleanup across every attempt after success, failure, retry and interruption (SPR02, SPR13) | Not run |
| ST23 | Command discovery after the first install, with a hash refresh if needed | Not run |
| ST24 | Activate, deactivate and rollback | Not run |
| ST25 | Verify and activate an exact existing build | Not run |
| ST26 | Remove, purge and missing active link | Not run |
| ST27 | Preservation of existing metadata and build IDs | Not run |
| ST28 | Unsupported shell, extra arguments and failure status. Sub-cases: broken pipe and stdout write failure with status 1, no evaluation of partial output, and separate generator and evaluation statuses in the documented forms and help (SPR05, SPR06, SPR14) | Not run |
| ST29 | macOS ARM64 and x86-64 | Not run |
| ST30 | Linux ARM64 and x86-64 | Not run |
| ST31 | Dotfiles Homebrew precedence | Not run |
| ST32 | Dotfiles mise activation and hooks | Not run |
| ST33 | Dotfiles overrides and inherited environment | Not run |
| ST34 | Login and non-login shells, SSH and tmux | Not run |
| ST35 | Missing or failing CLI. Sub-cases: repeated sourcing after a failed automatic invocation (SPR09) and a downstream evaluation failure (SPR15) | Not run |
| ST36 | Startup invocation count and approved timing. Sub-case: no redundant invocation in the same initialization (SPR09) | Not run |

### LLVM ELF audit corrections (Issue #5)

[Issue #5](https://github.com/wonmin82/kervlo/issues/5) approves LLVM ELF Audit Corrections v1.0 (A01–A16) as a scoped follow-up to #1 and #2. It keeps the LLVM i386 CRT and shared-runtime exceptions and the [deferred multilib policy](#deferred-multilib-support-r186). The [package record](packages.md#llvm-i386-crt-target-objects) separates the user-reported failure from the static findings.

`lib/audit.py` adds `libm.so.6` to the exact Scudo entry and routes the six ELF audit inspections through one `readelf()` helper. The helper selects the common options from the verified capabilities of the system `readelf`. `lib/build_diagnostics.py` applies the same selection to bounded audit-failure evidence. `lib/kervlo.py` checks the capabilities in `doctor` and the build prerequisites. Recipes and pins, LLVM options, DWARF generation, the bootstrap, the catalog, the ABI allowlist scope, multilib policy, metadata schemas, identity policy, lifecycle behavior, the build-test report, CI and Dotfiles are unchanged. The unchanged engine-wide fingerprint covers the changed files, so later installs and upgrades can receive new build IDs. Existing records and build IDs are unchanged.

The PR #6 review approved decisions D01–D03 and requirements R01–R07, and its follow-up review added R08–R10. They supersede the parts of A05 and A10 that made `-wN` and GNU Binutils 2.37 mandatory. The first revision of PR #6 required that release for every Linux ELF audit. D01 withdraws that requirement.

| Decision | Policy |
| --- | --- |
| D01 | Use `-wN` only when the selected GNU `readelf` lists it in `--help`, including a backport. Without it, inspect with `-W` in compatibility mode. A non-GNU tool or a failed or unrecognized capability query fails. There is no minimum version and no retry with other options. |
| D02 | `doctor` and the build prerequisites check the capabilities before a build. LLVM 23.1.7 on Linux x86-64 also requires `-t`, `-S`, `-L` and `--dyn-syms`. Other packages do not. |
| D03 | Both modes keep the strict failure policy. A launch error, nonzero status, any stderr, missing display or metadata, or an ELF structure or ABI policy violation fails. |

| ID | Disposition |
| --- | --- |
| A01–A03 | Only the Scudo entry gains `libm.so.6`. `I386_C_ABI`, the other three entries, the platform, package, version and path gate, the exact subset and duplicate checks and all structural, `SONAME`, search path and version checks are unchanged. |
| A04 | `readelf()` serves `check_i386_crt()`, `check_i386_shared_runtime()`, `Audit.elf_arch()`, `Audit.elf_library()`, `Audit.versions()` and `Audit.elf()`. Mach-O inspection and `output()` are unchanged. |
| A05 | Superseded in part by D01. Each inspection adds `-W`, plus `-wN` when the tool lists it, to its existing display options. `Audit.versions()` uses `-d -V`, the short forms of `--dynamic --version-info`. There is no retry with other options and no alternate tool. |
| A06 | The helper runs the system-PATH `readelf` whose capabilities it checked, sets `LC_ALL=C` over the launcher's controlled environment and keeps UTF-8 decoding with replacement. |
| A07 | The helper captures stdout, stderr, status and launch errors. The shared-runtime check keeps its open flags, `/proc/self/fd/N` with `pass_fds`, identity checks before and after inspection, confinement and descriptor lifetime. |
| A08 | In both modes, a missing required option, launch error, nonzero status, any stderr or a missing `-h`, `-l` or `-d` display fails each inspection. The native paths previously inherited stderr and ignored warnings. Failed inspections are not cached. |
| A09 | ABI failures list the package and build, the artifact and policy, the counts (R10), then the unexpected and duplicate names, then the allowed names and the actual names in `DT_NEEDED` order. `readelf` failures report the artifact, inspection, tool, options and debug-link mode, with the launch error or with the status and up to eight escaped stderr lines. The message prefix keeps the `i386_dependency_allowlist` diagnostic rule. No CLI option or report schema is added. |
| A10–A11 | The [operator contract](usage.md#loader-policy) and package guide document the capability policy, the limits of `-wN` and compatibility mode. The Binutils 2.37 requirement of the first PR revision is withdrawn under D01. Earlier native acceptance stays pending. |
| A12–A16 | Specified in the [correction retest](packages.md#llvm-elf-audit-correction-retest-issue-5), including the capability cases and verification scope. Not run. |

| Review item | Disposition | Status |
| --- | --- | --- |
| R01 | `readelf_tool()` reads `--version` and `--help` for the system-PATH tool. It caches the version line and listed options for the life of the process, keyed by the tool path, the checked file it resolves to and that file's identity (device, inode, size, times, mode and owner). A changed file is queried again. Failures are not cached, and nothing runs at import. R08 and R09 refine the checks. `readelf()` and the build-test diagnostic use `readelf_common()`. | Implemented, static checks only |
| R02 | `check_readelf()` runs in `requirements()` for every Linux native build before any build starts, and requires the LLVM options only under `llvm_target_audit()`. `doctor` prints a `Native ELF inspection` block. Each audit checks the capabilities again. | Implemented, static checks only |
| R03 | `collections.Counter` counts the `DT_NEEDED` names in one pass. | Implemented, static checks only |
| R04 | `escaped()` bounds each value after escaping, and `listing()` shows up to 16 entries per list with the omitted count. R10 puts the counts first. `message()` keeps each `readelf` inspection error and i386 target dependency error within 3,584 characters, below the 4,096-character excerpt that build-test diagnostics retain. Other audit messages keep their existing form. | Implemented, static checks only |
| R05 | The native commands record each status and stderr before parsing and separate the capability cases. | Documented, not run |
| R06 | The retest separates static, user-reported and native evidence, and states what `build-test llvm` covers. | Documented |
| R07 | Deferred: structural checks beyond display headings, dynamic entry counts compared with parsed results, finer detection of missing ELF information and stronger structural verification of native ELF audits. `READELF_DISPLAYS` and each caller's parsing remain in force. | Deferred |
| R08 | `readelf_tool()` runs `host_file()` on the selected tool on every call, before the cache lookup, so the ownership, permission, link and ancestor checks never depend on a cache hit. A failed check is reported as a host tool failure, not a missing capability. A check and the later execution are still separate steps, with no race-free claim. | Implemented, static checks only |
| R09 | `readelf_query()` runs each capability query like `probe()`, with the system PATH, `LC_ALL=C`, the root directory and a 20-second timeout, but captures stderr. A launch error, timeout, nonzero status, any stderr or empty output fails with the tool, query, status or cause and bounded stderr. The failure is not cached and never selects compatibility mode. `host_tools.probe()` and its other callers are unchanged. | Implemented, static checks only |
| R10 | The i386 dependency error gives the counts of unexpected names, distinct repeated names and their extra entries, allowed names and `DT_NEEDED` entries before the bounded details. Each repeated name shows its entry count. | Implemented, static checks only |

Capability detection depends on `--help` naming each option. The official manual lists the long names. The exact `--help` text of each release was not confirmed from source, and under the static-only policy no `readelf` was run. If the help omits an optional name the tool supports, Kervlo uses compatibility mode. If it omits a required name, Kervlo fails with an error that names the option. In compatibility mode Kervlo cannot ensure that separate debug files go unread. The stricter stderr policy can expose `readelf` warnings that ordinary packages previously passed with. Such a warning needs review, not an automatic exception. Existing builds are audited again under this policy, as the [recovery guide](usage.md#recover-after-an-elf-inspection-change) describes. The GCC preflight and Rust discovery `readelf -W -h` probes inspect host toolchain inputs through `probe()` and remain unchanged. The R08–R10 cases are part of the [correction retest](packages.md#llvm-elf-audit-correction-retest-issue-5) and have not been run.

### Multi-package operations (Issue #7)

[Issue #7](https://github.com/wonmin82/kervlo/issues/7) approves Kervlo Multi-Package Operations Design v2.2 with decisions D01–D28 and review resolutions R01–R20, as one issue, one PR and one phase. It generalizes the existing single-target paths instead of adding a second engine. The [operator contract](usage.md#multi-package-operations) describes the delivered behavior.

`lib/kervlo.py` adds one selector parser and command-specific validation, a unified identity plan with required, reusable and pending builds, a preflight of every pending build, sequential execution, a single selection switch for install, upgrade, activate, deactivate and rollback, scoped doctor and verify continuation, and console progress kept apart from failure evidence. `lib/store.py` separates safe store creation from locking, validates an existing store without repairing it, centralizes the export destination and case-insensitive claim rules, and reports profile publication and switch outcomes. `lib/removal.py` builds one exact candidate set for each removal mode, separates plan output, confirmation and execution, and reports per-build failure outcomes. `lib/build_diagnostics.py` resets stale build context, and `lib/audit.py` classifies host inspection tool failures as common failures. `lib/build_test.py` only follows the changed lock signature. `lib/source.py`, the engine digest policy, recipes, identity, record and profile schemas, the store and cache layout, the public paths and the `list` and build-test report fields are unchanged.

| Decision | Policy |
| --- | --- |
| D01–D03 | Whitespace-separated targets for all principal commands. `NAME:BUILD-ID` is the exact selector |
| D04, D26 | `verify` mixes names and exact selectors and merges overlapping selections by exact build reference |
| D05 | Command-specific duplicate rules |
| D06–D10 | `--all` for install, upgrade, deactivate, verify and remove with command-specific meaning. `install --all` selects enabled public recipes and skips only disabled ones. `upgrade --all` selects active packages. Empty selections are command-specific no-ops |
| D11–D13 | One dependency plan, a preflight of every pending build and sequential package builds |
| D14, D15 | Only directly requested public packages are activated, in one profile switch after all required work succeeds |
| D16 | Fail fast and preserve completed builds |
| D17 | Rollback selects the previous build per package |
| D18, D19 | Removal references are checked against the whole candidate set. Activation and history protections stay |
| D20, D25 | Dry-run in every removal mode and one bulk confirmation. Exact and `--all` removal modes stay separate |
| D21, D22 | Doctor and verify continue only where safe. Multi-target progress and diagnostics |
| D23 | Single issue, PR and phase |
| D24, D27 | The positional build-ID syntax is removed. `NAME@VERSION` is reserved and not implemented |
| D28 | An upgrade is rejected before any build if a target's current recipe lost its public exports |

| Review item | Disposition | Status |
| --- | --- | --- |
| R01 | `Store` tracks whether this process created the root. Only `install` creates a store, with exclusive creation of each managed path and the lock last. An existing store with a missing marker, lock or managed directory fails and is never repaired | Implemented, static checks only |
| R02 | `upgrade --all` reads the active selection under the lock first. An empty selection returns before the catalog, Builder, cache and tool checks | Implemented, static checks only |
| R03 | `Builder.resolve()` separates the identity plan, required, reusable and pending builds. Reuse needs only the recorded runtime closure | Implemented, static checks only |
| R04 | `Builder.preflight()` checks build prerequisites and external runtimes of every pending build. `Builder.execute()` keeps the per-build rechecks | Implemented, static checks only |
| R05 | A no-op selection verifies only the requested builds and their runtime closures. Private-only installs change no profile | Implemented, static checks only |
| R06 | D28 is checked under the lock before identity planning | Implemented, static checks only |
| R07 | Explicit verify reads only the selected packages' inventories, once each | Implemented, static checks only |
| R08 | `CommonError` marks host tool and recipe interpreter failures. Verify and doctor continue after scoped failures only, recheck the store structure and propagate dependency failures | Implemented, static checks only |
| R09 | Rollback walks the history once, ends at a missing previous profile, fails on damaged or cyclic history and permission errors, and stops when every candidate is found | Implemented, static checks only |
| R10 | `Store.activate()` reports `not published`, `published, not switched`, `switched`, `switched, cleanup failed` or `unknown` and preserves the original error | Implemented, static checks only |
| R11 | `Progress` keeps console progress independent of `FailureDiagnostics`. A build change or shared phase resets the recorded build context | Implemented, static checks only |
| R12 | Removal decides plan output, confirmation and execution separately | Implemented, static checks only |
| R13, R14 | `public()`, `export_destinations()` and `claim_exports()` serve `install --all`, upgrade preflight, activation, autoremove, the export conflict preflight and profile creation | Implemented, static checks only |
| R15 | Explicit doctor loads only the named recipes and dependencies | Implemented, static checks only |
| R16 | Verify counts selector failures separately from selected and dependency-only build results | Implemented, static checks only |
| R17 | Install and upgrade report the selected packages and disabled exclusions deterministically | Implemented, static checks only |
| R18 | Recovery guidance and messages use `NAME:BUILD-ID` | Implemented and documented |
| R19 | The `list` fields and build-test reports are unchanged | Implemented, static checks only |
| R20 | The possible rebuild after the engine change is documented. The digest policy is unchanged | Documented |

The validation matrix MT01–MT180 and acceptance criteria AC01–AC40 were traced by static review of the code paths, dependency graph, error handling and documentation. Implementation and static verification are separate from runtime acceptance, which needs explicit authorization and has not been run. The [native retest](packages.md#multi-package-operations-retest-issue-7) lists the pending runtime cases.

The PR #8 review added requirements R21–R30 within the same design, and validation items MT181–MT200 and acceptance criteria AC41–AC48 for tracing them. D01–D28, R01–R20, MT01–MT180 and AC01–AC40 are unchanged. These review IDs belong to Issue #7 and are separate from the Phase 2 review numbers used elsewhere, such as the R27–R31 native verification rows in the package guide.

| Review item | Disposition | Status |
| --- | --- | --- |
| R21 | `Builder.preflight()` checks staging, each pending build's existing package directory or, for a missing one, the `packages` directory, on the staging filesystem without creating package directories, and confirms that the cache `work` and `downloads` directories are writable after the other checks. Requests without new builds touch no cache. Execution keeps its own checks | Implemented, static checks only |
| R22 | `Progress` separates the stage, phase, current build and actual failing build. It reports reused, completed, preflight-failed, failed, blocked and not attempted builds and the affected requested packages. Per-build preflight failures are collected for every pending build and repeated when a common failure follows. A `CommonError`, also during reuse verification or a build, is reported as common and never counted as the failure of the build in progress, and FailureDiagnostics records no failing build for it | Implemented, static checks only |
| R23 | `Builder.resolve()` adds each reused build's recorded runtime closure to the requesting packages' needs, records each verified build when its verification succeeds and reports packages not yet analyzed | Implemented, static checks only |
| R24 | A missing common `readelf` option or an unusable or untrusted tool stays a `CommonError`. A missing LLVM target-object option is a failure of that audit and the builds depending on it. Recipe-declared host tools, including a GNU Make that cannot start, are scoped to their package, and shared tools stay common | Implemented, static checks only |
| R25 | `rollback_candidates()` stops before reading an older profile once every candidate is found | Implemented, static checks only |
| R26 | `Builder.installation_state()` classifies a failed new build from the store state and the verification set as build failed and not published, published but not verified, verified with a cleanup failure, or unknown, for both evidence paths | Implemented, static checks only |
| R27 | `verify_builds()` accepts the closure records already read under the lock, and `Store.dependencies()` reuses known records. Verify shares records between selected builds. Records and verification results stay separate | Implemented, static checks only |
| R28 | Verify counts resolved, failed and not resolved selectors explicitly and prints the partial summary when a common failure stops resolution | Implemented, static checks only |
| R29 | `install --all` lists every disabled recipe, public or private, and lists the selected packages and the required dependencies after resolution separately | Implemented, static checks only |
| R30 | Removal reports unresolved targets in a blocked plan with the resolved builds and blockers. An untrusted inventory still stops before any plan | Implemented, static checks only |

| Item | Validation | Status |
| --- | --- | --- |
| MT181–MT184 | Installation path, cache, filesystem checks of all pending builds and no package directory creation (R21) | Static-reviewed, not run |
| MT185, MT186 | Preflight-failed and not attempted builds, common attribution (R22) | Static-reviewed, not run |
| MT187–MT189 | Reused runtime closures, preserved results after a failure, shared dependency failure scope (R23) | Static-reviewed, not run |
| MT190, MT191 | Verify continuation after a missing LLVM-only `readelf` option, stop after a common `readelf` failure (R24) | Static-reviewed, not run |
| MT192 | No profile lookup after all rollback candidates are found (R25) | Static-reviewed, not run |
| MT193, MT194 | Cleanup failure after verification, consistent reports with and without evidence collection (R26) | Static-reviewed, not run |
| MT195–MT197 | Closure record reuse and exact counts when a common failure stops selector resolution or verification (R27, R28) | Static-reviewed, not run |
| MT198 | Disabled public and private recipe reporting (R29) | Static-reviewed, not run |
| MT199, MT200 | Blocked plans for unresolved targets, no plan for an untrusted inventory (R30) | Static-reviewed, not run |

| Criterion | Definition | Status |
| --- | --- | --- |
| AC41 | R21–R30 are all addressed | Implemented, static checks only |
| AC42 | Managed paths of every new build are checked before the first build | Implemented, static checks only |
| AC43 | Actual failing builds and reuse verification states are reported accurately | Implemented, static checks only |
| AC44 | LLVM-only inspection failures are separated from common inspection failures | Implemented, static checks only |
| AC45 | The rollback history boundary is kept exactly | Implemented, static checks only |
| AC46 | Installation verification and cleanup states are separated | Implemented, static checks only |
| AC47 | Verify lookups and result counts are improved | Implemented, static checks only |
| AC48 | Disabled exclusions and blocked removal plans are reported accurately | Implemented, static checks only |

The runtime behavior of AC41–AC48 has not been demonstrated.

The PR #8 re-review added R31–R33 to close remaining edge cases of R23, R28 and R30, with validation items MT201–MT205. They add no design decision or acceptance criterion and keep AC01–AC48.

| Review item | Completes | Disposition | Status |
| --- | --- | --- | --- |
| R31 | R23 | `Builder.resolve()` adds a reuse candidate's recorded runtime closure to the requesting package's needs as soon as it is read, before verification, and records only verified builds as reused. `Progress.report_failure()` computes the affected packages from the actual failing build, separates it from the build being processed and lists partly analyzed and unanalyzed packages. A failed closure read adds nothing | Implemented, static checks only |
| R32 | R28 | Verify counts each selected build by its actual result, including a result from another build's closure check. A recorded failure takes precedence, a completed verification of the build and its closure counts as passed, and the rest are not checked. Dependency-only builds are never counted twice | Implemented, static checks only |
| R33 | R30 | For an absent store, explicit targets are unresolved: dry-runs and bulk forms print a blocked plan with no candidates through the shared plan output, and a single exact removal without `--dry-run` prints the error. Unsafe or unreadable paths and invalid markers still stop with an error | Implemented, static checks only |

| Item | Validation | Status |
| --- | --- | --- |
| MT201 | Recorded runtime closure reflected before a failed reuse verification (R31) | Static-reviewed, not run |
| MT202 | Actual failing dependency, build being processed and confirmed affected scope (R31) | Static-reviewed, not run |
| MT203 | Selected builds verified as dependencies before a common stop are counted as passed (R32) | Static-reviewed, not run |
| MT204 | Selected builds that failed as dependencies are counted as failed (R32) | Static-reviewed, not run |
| MT205 | Blocked dry-run plan for an absent store (R33) | Static-reviewed, not run |

## Phase 3: Dotfiles integration

See [dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47). Automatic integration follows the [`shellenv` contract](usage.md#dotfiles-integration-contract) from Issue #3. The stable paths are `~/.local/kervlo/active/bin`, `~/.local/kervlo/active/share/man`, the optional CLI `~/.local/bin/kervlo` and the Midnight Commander helper `~/.local/kervlo/active/bin/kervlo-mc-wrapper-path`. Explicit project tool selection (mise) takes precedence, followed by Kervlo, other user/Homebrew paths in their existing relative order, and system paths; respect user overrides. Preserve non-interactive shells, login/non-login, path_helper, SSH, tmux, DSM, Go/Python/Rust, and existing configuration. Do not introduce startup network/install actions or unrelated filesystem writes. The original plan retained legacy compatibility until authorized removal. The approved Phase 3 design superseded it with complete repository removal of buildpkg and its global build-variable injection. Existing user files remain under user control. Static verification only; existing mandatory CI is not relaxed or bypassed.

## Phase 4: Integration review and closeout

Cross-check interfaces, legacy feature coverage, risks, static results, documented migration/rollback, and future native verification. Retain legacy source/functionality until equivalence is established or removal authorized. Merge Kervlo before Dotfiles only after explicit approval and actual required gates are met. No atomic cross-repository merge guarantee; no automatic issue closure or branch deletion. Completion status: implementation and static verification complete only if evidence supports it; runtime verification pending. No deployment.

### Phase 4 completion policy (C01–C12)

Phase 4 Design v1.0 approved these completion decisions. The [subsequent Core merge authorization](https://github.com/wonmin82/kervlo/commit/335b8326f3792ce2fb745d0d2c71fd4f769bf4bc) records the C04 exception for PR #2.

| ID | Decision | Applied policy |
| --- | --- | --- |
| C01 | A | Accept the maintainer verification of the Android Repo 2.65 launcher signature as complete. See the [verification record](packages.md#repo-265-maintainer-verification-record). |
| C02 | B | Accept the user-reported build of all 26 packages as a development milestone. See the [milestone record](packages.md#full-catalog-build-milestone). |
| C03 | B | Perform a final integrated review of the core implementation. |
| C04 | B, with a later exception | Prioritize Core safety acceptance. The user waived harness execution and Core native acceptance as gates for PR #2 in this closeout. Product safety requirements, runtime verification logic and future release acceptance continue to apply. |
| C05 | B | Verify platforms in the environments the user actually uses. All four native targets are not required. |
| C06 | C | Verify `shellenv` through static review and mandatory hosted static checks. |
| C07 | C | Verify Dotfiles through its hosted CI only. |
| C08 | A | Apply no optional improvements and keep the current implementation. |
| C09 | A | Keep the existing verification authorization and limits. |
| C10 | C | Merge once the mandatory conditions are met, without waiting for the remaining verification. Each merge still requires explicit authorization. |
| C11 | C | At authorized closeout, close the existing implementation issues and open no follow-up verification issues. |
| C12 | B | Inspect existing legacy installations and clean them up manually as a separate step. |

### Phase 4 status

| Item | Status |
| --- | --- |
| Final static review of the core (FCR01–FCR20) | Complete at `916c307`. No required production code change was found. |
| Exact-build and worker termination review | Complete. No contract violation was found; see below. |
| Required production code changes | None |
| Repo 2.65 maintainer signature evidence (R70) | Satisfied by user-provided maintainer evidence |
| Full-catalog build milestone | Accepted as user-reported (26/26). Revision and environment not recorded. |
| Documentation consolidation (FCD01–FCD06) | Complete. The review and verification records are in this plan, the package guide, Issue #1 and PR #2. |
| Core acceptance harness (FT01–FT05) | Written and statically checked outside the repository. Not tracked in Git. |
| Core safety acceptance (FCA01–FCA12) | Not run and unverified. Waived for PR #2 under C04. |
| Full native acceptance | Not performed for this closeout. Formal release acceptance requires separate authorization and verification. |
| Integration gates | Required hosted CI on the actual merge candidate, current review, conflict-free integration and applicable repository protections. See the PRs for revision-specific results. |
| Merge authorization | Granted for PR #2 on 2026-12-16 and extended to the ordered Phase 4 closeout, subject to the integration gates. |

P2-19 covers the final static review, evidence consolidation, required hosted checks and authorized Core integration. Record completion after PR #2 is integrated under the approved policy. FCA01–FCA12 remain unverified. [Issue #1](https://github.com/wonmin82/kervlo/issues/1) and [PR #2](https://github.com/wonmin82/kervlo/pull/2) carry the final revisions, CI evidence and closeout record.

| Harness group | Requirements | Scope | Result |
| --- | --- | --- | --- |
| FT01 | FCA01, FCA02 | Source integrity and archive safety | Not run |
| FT02 | FCA03–FCA05 | Store integrity and exact-build verification | Not run |
| FT03 | FCA06 | Activation | Not run |
| FT03 | FCA07 | Rollback | Not run |
| FT03 | FCA08 | Deactivation | Not run |
| FT03 | FCA09 | Removal protection | Not run |
| FT04 | FCA10, FCA11 | Failure handling and diagnostic preservation | Not run |
| FT05 | FCA12 | Host permission policy | Not run |

The harness reports each case as native execution on disposable fixtures, a synthetic fixture such as a test double or synthetic stat result, or a static observation. A synthetic fixture result is not native acceptance. Results on synthetic Store records do not establish acceptance of real package builds or of platforms where the harness was not run.

### Final review of exact-build verification and worker termination

- **Exact-build verification.** `verify NAME BUILD-ID`, the positional form at the time and now `verify NAME:BUILD-ID`, checks the selected build's record, inventory, external runtimes, loader audit and exact runtime closure without reading the active profile. Other builds receive no inventory or runtime inspection. The lookup in `exact_build()` (`lib/removal.py`) reads every installation record of the same package through `Store.builds()` (`lib/store.py`). A structurally invalid record, an unprotected root or an unrecognized entry for another build of the same package therefore makes the lookup fail closed. The [operator guide](usage.md#cli) states that unsafe store paths and invalid installation records can block the lookup, so this is a documented limit, not a contract violation. No change under C08.
- **Worker failure and interruption.** `spawn()` (`lib/kervlo.py`) starts each worker in a new session. On interruption it sends SIGTERM to the worker process group, waits up to 10 seconds, escalates to SIGKILL and then kills the remaining group members. On an ordinary nonzero exit it keeps the exit status and sends SIGTERM to the group once, without escalation. A descendant that ignores SIGTERM or leaves the session can therefore survive. The install collects failure diagnostics before scratch cleanup and reports a cleanup failure without replacing the original failure. build-test (`lib/build_test.py`) reports a descendant that keeps the output pipe open as a runner error, keeps the observed package outcome, and cannot signal a worker in its own session (R141). These are known limits. No change under C08.

### Superseded Phase 3 and Phase 4 assumptions

- The approved Dotfiles Phase 3 Design v1.4 in [Dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47) superseded the legacy compatibility plan. [Dotfiles PR #48](https://github.com/wonmin82/dotfiles/pull/48) removes the tracked buildpkg implementation and leaves existing installations in place. User environment cutover and manual retirement of legacy installations are separate user-controlled operations under C12.
- `kervlo shellenv` is implemented in [PR #4](https://github.com/wonmin82/kervlo/pull/4) for [Issue #3](https://github.com/wonmin82/kervlo/issues/3). It builds on Core and is verified statically under C06.
- Integrate Core PR #2 first, retarget Shellenv PR #4 to `main` and verify it, then integrate PR #4 before Dotfiles PR #48. Clean up the three source branches after all integrations are confirmed. Record the outcomes and close the existing implementation issues under C11.

## Exclusions

General version solver, central database, binary package distribution, remote recipe service, automatic updates, host package installation, glibc/libSystem replacement, sandbox framework, DSM native builds, PGO/LTO, guaranteed reproducibility, automatic user-data migration/removal, and runtime verification in this development phase.
