# Packages and source pins

Recipe declarations under [packages](../packages/) are the inventory of versions, SHA-256 values, dependencies and exports. Installations require reviewed pins and checksum every source, including previously cached archives. Review the release and archive type before changing a pin. Keep the release URL, digest and exact version references together in the same change.

## Source provenance

The `provenance` field in each recipe points to the selected release asset's checksum record, a version-specific upstream checksum file, or a corroborating distribution revision. GitHub release asset IDs identify the exact assets and expose SHA-256 metadata. The upstream Git and Git manual archives both appear with their version and filename in the [signed Kernel.org checksum manifest](https://www.kernel.org/pub/software/scm/git/sha256sums.asc). The [Git release tag](https://github.com/git/git/tree/v2.56.1) identifies the source release. Lua's [upstream archive index](https://www.lua.org/ftp/) and [fixed Homebrew revision](https://github.com/Homebrew/homebrew-core/blob/6f8bb23d08eee7b62663eb644cbb919f3026cfb0/Formula/l/lua.rb) identify the same release archive and SHA-256.

Ninja, Vim and Cppcheck use the exact upstream tag archives identified in pinned Homebrew formula commits. Gettext's GNU archive is listed as a mirror for the same hash in its pinned formula. Ncurses and libssh2 use pinned FreeBSD distinfo where the upstream offers detached signatures without a comparable SHA-256 listing. Android Repo's launcher hash comes from a fixed /e/OS image revision for the exact Google Storage URL. Wget's SHA-256 comes from the maintainer's archived release announcement. GLib and Midnight Commander publish version-specific checksum files.

Android Repo validates the SHA-256 and requires a detached signature from Google fingerprint `8BB9AD793E8E6153AF0F9A4416530D5E920F5C65`. See the [official signing instructions](https://source.android.com/docs/setup/start/requirements). CMake and Git publish signed checksum manifests. Expat, libcurl, libevent, LLVM, Meson, OpenSSL, PCRE2, zlib, zstd, ncurses, libssh2 and Wget publish detached release signatures. For these sources Kervlo enforces the pinned SHA-256. This review did not verify those signatures with trusted release keys. Vim has a signed Git tag and uses the pinned distribution hash for archive bytes. The reviewed libffi, pkgconf, tmux and utf8proc release assets did not list detached signatures for the selected files. Main archives and supplementary inputs are both checked before extraction.

## Features and activation

| Package | Selected features and legacy decisions |
| --- | --- |
| CMake | Host GNU Make bootstrap, HTTPS using pinned OpenSSL, CTest and CPack. Upstream discovers resources relative to its executable path. The curses GUI is excluded. |
| Ninja | Native bootstrap independent of CMake. CMake bootstraps before dependent CMake recipes, including zstd and Expat. |
| LLVM | Clang, Clang tools, LLD, compiler-rt, libc++, libc++abi, libunwind, CPU OpenMP and Polly. Linux additionally builds the native LLDB CLI and lldb-server. Clang uses canonical executable discovery for resource and internal tool lookup. |
| Git | HTTPS, OpenSSL, compression, Expat, PCRE2, selected prebuilt manuals and host Perl. Upstream runtime-prefix discovery resolves git-core, templates and remote helpers. Tcl/Tk Git GUI, generated HTML and translations are excluded. |
| Vim | Huge terminal build, multibyte, cscope, wide curses, Lua and dynamic Python 3 using a validated host development installation. Vim uses the installed runtime prefix. The exported `vimdiff` entry keeps its invocation name. GUI, Ruby, Tcl and Perl integration are deferred. |
| tmux | Wide curses, libevent and restored utf8proc. Optional systemd integration, utmp helper, sixel and jemalloc are excluded. |
| Wget | OpenSSL TLS and zlib. IDN and PSL remain deferred because adding libidn2, libpsl and their data and library closure requires separate package and feature review. |
| Cppcheck | Upstream 2.23.0 restores PCRE2 rules with an exact managed PCRE2. Bundled TinyXML2. The macOS activation wrapper uses the installed command path because upstream's `_NSGetExecutablePath` result can name a profile symlink. Linux uses `/proc/self/exe`. GUI and generated man pages are excluded. |
| Midnight Commander | GLib search, editor, viewer and SFTP through libssh2. Compiled libexec location and the profile's version-matched wrapper path. Legacy undelete VFS and Doxygen-generated manuals are excluded. |
| Android Repo | Official signed launcher, pinned Git and host Python. Its installed shell launcher scopes Git to that exact build and execs the selected interpreter. Upstream Repo uses the Android checkout to initialize and update its own client. |

The managed graph keeps CMake, Ninja, pkgconf and Meson as build-time tools where recipes use them. Exact runtime prefixes protect consumers through libcurl, Expat, zlib, zstd, OpenSSL, PCRE2, libevent, ncurses, GLib, libffi, gettext, libssh2, Lua and utf8proc as declared. Static archives and shared libraries remain inside the owning prefixes.

## LLVM bootstrap and ABI

| Stage | Compiler | Linker | Work and outputs |
| --- | --- | --- | --- |
| 1 | Selected host GCC/G++ or Apple Clang | Native host linker | `stage-1`, installed privately in `bootstrap-1`. Builds Clang and LLD with the initial compiler-rt support needed for bootstrap. |
| 2 | Stage 1 Clang and Clang++ | Explicit host linker | `stage-2`, installed privately in `bootstrap-2`. Builds the complete selected project and runtime configuration. |
| 3 | Stage 2 Clang and Clang++ | Explicit host linker | `stage-3`, staged against the final package prefix. Only this stage is published. |

The CMake option arrays for Stages 2 and 3 share project, runtime, target and parallelism settings. Compilers, build directories, intended prefixes and runtime search entries vary by stage. LLVM targets the host X86 or AArch64 backend. You can add the other backend with `KERVLO_LLVM_EXTRA_TARGET=X86` or `KERVLO_LLVM_EXTRA_TARGET=AArch64`. This adds code generation, while cross SDKs and cross runtimes remain a separate setup.

macOS Clang defaults to the selected Apple SDK, Apple system linker and SDK C++ headers and runtime. Linux Clang defaults to the host glibc, libstdc++ and system linker. The custom libc++ headers and libraries live outside default compiler lookup directories. Use the exported `kervlo-clang-libc++` driver when you want the private libc++ configuration and runtime paths. Generic `cc`, `c++`, `ld`, `ar`, `nm` and `strip` are excluded from the activation profile.

The expanded development exports are `llvm-config`, `llvm-cov`, `llvm-profdata`, `llvm-as`, `llvm-dis`, `llvm-dwarfdump`, `llvm-size`, `llvm-objcopy`, `opt` and `llc`. Polly uses bundled ISL and links into LLVM tools. OpenMP builds the CPU runtime using the LLVM runtimes configuration. Programs built with `-fopenmp` may need an explicit link and runtime path to the selected LLVM library prefix. GPU offload, libclc, optional Z3, PGO/LTO and Sphinx-generated man pages remain deferred. Linux LLDB includes the native debugger and lldb-server, with Python/Lua scripting and SWIG disabled. macOS LLDB is deferred until debugserver signing and platform debugging permissions have been verified. The old LLVM 10–13 `raw_string_ostream` workaround and the old Vim 8 manual rendering patch are outside the selected versions. They are not applied. Legacy Go/Python tool installers and rustup remain separate from Kervlo. No Python package installer, Go installer or Rust toolchain manager is provided.

See [LLVM's CMake options](https://llvm.org/docs/CMake.html), [libc++ build options](https://libcxx.llvm.org/BuildingLibcxx.html) and the [Clang driver configuration file reference](https://clang.llvm.org/docs/UsersManual.html#configuration-files).

## Add or update a recipe

Create a trusted Bash file named after the package in `packages/`. Set `version`, `url`, `sha256`, `provenance`, `adapter`, `upstream` and a regular expression `tag_pattern` with a single version capture. Declare package names in `build` and `runtime`, additional system executables in `host`, and public entries in `bin`, `man` and optional `helpers`. A build-only tool must provide `bin/NAME` and is linked into the worker PATH after verification. A `wrappers` entry may select a binary export that needs an exec wrapper. The wrapper preserves arguments and invokes that exact build and command name. Private recipes leave the export arrays empty. Signature declarations pair a detached HTTPS signature with the documented 40-digit signer fingerprint. A recipe can declare the minimum host Python version with `python_min`.

Use common Make, Autotools and CMake adapters where their supported options apply. `recipe_prepare` can set adapter arguments, `recipe_build` implements bootstrap, custom and script adapters, and `recipe_finish` can arrange selected resources in the staged image. The engine supplies the source location, final prefix, DESTDIR and staging image. Put tracked patch files under `patches/NAME/VERSION/` and declare their basenames in patch order. Before extraction, the engine validates the archive namespace, case and Unicode collisions, types, modes, and final link targets. It creates directories and regular files first. Tar hard links resolve from the archive root and copy a verified regular payload. Symbolic links resolve relative to their parent and are created last. Dangling, cyclic and escaping links, entries below links, and device or other special files are rejected.

Recheck the entire affected dependency graph when a pin changes. Upstream state read by `check` is metadata. It cannot change the committed pin or execute a recipe update.

## Phase 2 traceability

| ID | Implementation or evidence |
| --- | --- |
| P2-01 | Bash entry point, native host detection, `doctor`, bootstrap and host requirements in `bin/kervlo`, `lib/kervlo.py`, and [usage](usage.md) |
| P2-02 | Bash package declarations and worker in `packages/` and `lib/build.sh` |
| P2-03 | HTTPS, cache verification, archive rules, source pins and patch handling in `lib/source.py`, `lib/kervlo.py` and this guide. Each recipe contains a version-specific checksum source. |
| P2-04 | Exact DAG, build identities, persisted build and runtime edges in `lib/kervlo.py` and `lib/store.py` |
| P2-05 | Build environment, tool PATH, CMake and pkg-config controls in `lib/kervlo.py`, `lib/build.sh` and recipe flags |
| P2-06 | Make, Autotools, CMake, bootstrap and package-specific adapters in `lib/build.sh` and `packages/` |
| P2-07 | Owned store, identity and inventory verification, staged publication in `lib/store.py` and `lib/kervlo.py` |
| P2-08 | Native binary architecture, loader and temporary path inspection in `lib/audit.py` |
| P2-09 | Export and conflict checks, profile switch and MC helper in `lib/store.py` and `packages/mc.sh` |
| P2-10 | Lifecycle, lock, recovery and rollback retention in `lib/kervlo.py` and `lib/store.py` |
| P2-11 | CLI argument handling, installation and command contracts in `bin/kervlo`, `lib/kervlo.py` and [usage](usage.md) |
| P2-12 | CMake, Ninja and private dependency recipes in `packages/` |
| P2-13 | LLVM's three-stage recipe in `packages/llvm.sh` |
| P2-14 | Tool recipes in `packages/`. PCRE2 rules, Vim scripting, tmux UTF-8 support and selected LLVM features are restored. |
| P2-15 | Ownership, links, deletion boundaries, interruption handling and recovery across the engine libraries |
| P2-16 | [README](../README.md), [usage](usage.md), and this guide |
| P2-17 | Local static verification results are recorded on the implementation PR at its checked revision. |
| P2-18 | Git whitespace, Bash syntax, ShellCheck and Python syntax-only CI in [static-checks.yml](../.github/workflows/static-checks.yml). |
| P2-19 | Single implementation PR for [Kervlo #1](https://github.com/wonmin82/kervlo/issues/1), with [Dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47) referenced. |

## Native verification pending

Run a future authorized native build for each platform and architecture. Confirm dependency discovery from actual configure output, verify SDK and libc++ behavior, confirm each LLVM stage uses the expected compiler and linker, and compare Stage 2 and Stage 3 configuration. Exercise CMake HTTPS, Git HTTPS and SSH, Wget TLS, Vim runtime and Lua/Python, tmux utf8proc, Cppcheck PCRE2 rules and configuration lookup, MC SFTP and wrapper behavior, and Android Repo launcher verification. Confirm LLVM resource lookup, installed llvm-config output, CPU OpenMP, Polly and Linux LLDB. Test activation, retained rollback, removal protection and interrupted recovery in disposable user directories before adopting the paths in Dotfiles.
