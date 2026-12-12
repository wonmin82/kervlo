# Packages and source pins

Recipe declarations under [packages](../packages/) are the inventory of versions, SHA-256 values, dependencies and exports. Installations require reviewed pins and checksum every source, including previously cached archives. Review the release and archive type before changing a pin. Keep the release URL, digest and exact version references together in the same change.

## Provenance and feature decisions

| Package | Selected features and differences from legacy buildpkg | Release and integrity evidence |
| --- | --- | --- |
| CMake | Bootstrapped with host GNU Make. Bundled libcurl uses pinned OpenSSL for HTTPS. CLI, CTest and CPack. The curses GUI is excluded. | [Kitware release and source checksum](https://github.com/Kitware/CMake/releases/tag/v4.5.1) |
| Ninja | Native `configure.py --bootstrap`. Used for LLVM and GLib and available as a command. | [Ninja tag](https://github.com/ninja-build/ninja/releases/tag/v1.13.2), [FreeBSD distinfo](https://cgit.freebsd.org/ports/tree/devel/ninja/distinfo), [Homebrew source digest](https://github.com/Homebrew/homebrew-core/blob/main/Formula/n/ninja.rb) |
| LLVM | Native Clang toolchain, clang-tools-extra, LLD, compiler-rt, libc++, libc++abi and libunwind. See the next section for the build and ABI policy. | [LLVM monorepo release asset](https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.7) |
| Git | HTTPS, OpenSSL, compression, Expat and PCRE2. Selected upstream prebuilt manual pages. Tcl/Tk Git GUI, generated HTML and translations are excluded. Perl-based tools use host Perl. | [Kernel.org source and manual checksums](https://www.kernel.org/pub/software/scm/git/sha256sums.asc) |
| Vim | Huge terminal build, multibyte, cscope, managed wide curses, selected manuals and private runtime resources. GUI and embedded Ruby, Tcl, Lua, Perl and Python interpreters are deferred. | [Vim tag](https://github.com/vim/vim/releases/tag/v9.2.1514), [Homebrew source digest](https://github.com/Homebrew/homebrew-core/blob/main/Formula/v/vim.rb) |
| tmux | Native terminal build with wide curses and libevent. Optional systemd, utmp helper, and utf8proc are disabled. | [tmux release asset](https://github.com/tmux/tmux/releases/tag/3.8a) |
| Wget | GNU Wget 1.x with OpenSSL TLS and zlib. IDN and Public Suffix List integration are excluded. | [Maintainer release announcement with base64 SHA-256](https://www.mail-archive.com/info-gnu%40gnu.org/msg03333.html) |
| Cppcheck | The pinned 2.22.0 release provides the CLI and bundled TinyXML2. Custom rules in this release need end-of-life PCRE and are disabled. The GUI and generated manual are excluded. The newer 2.23.0 switches rules to PCRE2 and remains unpinned pending authoritative archive provenance. | [Cppcheck 2.22.0 release](https://github.com/cppcheck-opensource/cppcheck/releases/tag/2.22.0), [Homebrew source digest](https://github.com/Homebrew/homebrew-core/blob/main/Formula/c/cppcheck.rb), [2.23.0 release assets](https://github.com/cppcheck-opensource/cppcheck/releases/tag/2.23.0) |
| Midnight Commander | Terminal file manager, editor, viewer, GLib search and SFTP using libssh2. Legacy undelete VFS and generated Doxygen manuals are excluded. The installed wrapper is exposed through the documented path helper. | [MC release and checksums](https://ftp.osuosl.org/pub/midnightcommander/mc-4.8.33.sha256) |
| Android Repo | Versioned official launcher script, installed without compilation, with an exact managed Git and a host Python. Launcher use may initialize and update upstream Repo in a user's Android workspace. | [Android upstream signing instructions](https://source.android.com/docs/setup/start/requirements), [versioned launcher signature](https://storage.googleapis.com/git-repo-downloads/repo-2.65.asc), [/e/OS pinned launcher SHA-256 for 2.65](https://gitlab.e.foundation/e/os/docker-lineage-cicd/-/merge_requests/129/diffs) |

The Android pin requires both the published SHA-256 for the exact versioned launcher and a detached signature from `8BB9AD793E8E6153AF0F9A4416530D5E920F5C65`. Its release controls are separate from commits in the upstream Git repository. Snapshot archives used for Ninja, Vim and Cppcheck have source hashes from the linked official distribution recipes. GitHub marks the Vim tag signature verified. The checkout has no trusted release keyring for the other projects' optional signatures. Their byte validation uses the linked upstream artifacts, release metadata or distribution checksums.

Private dependencies use upstream releases for [pkgconf](https://github.com/pkgconf/pkgconf/releases), [zlib](https://github.com/madler/zlib/releases), [zstd](https://github.com/facebook/zstd/releases), [OpenSSL 3.5 LTS](https://github.com/openssl/openssl/releases/tag/openssl-3.5.10), [libcurl](https://github.com/curl/curl/releases), [libevent](https://github.com/libevent/libevent/releases), [Expat](https://github.com/libexpat/libexpat/releases), [PCRE2](https://github.com/PCRE2Project/pcre2/releases), [libffi](https://github.com/libffi/libffi/releases) and [Meson](https://github.com/mesonbuild/meson/releases). GLib uses its [GNOME checksum file](https://download.gnome.org/sources/glib/2.90/glib-2.90.2.sha256sum). The other private source hashes come from [FreeBSD libssh2 distinfo](https://cgit.freebsd.org/ports/tree/security/libssh2/distinfo), [the ncurses import with upstream signature verification](https://lists.midnightbsd.org/pipermail/midnightbsd-cvs/Week-of-Mon-20260921/092897.html), and the [Homebrew gettext source pin](https://github.com/Homebrew/homebrew-core/blob/main/Formula/g/gettext.rb). OpenSSL follows the reviewed 3.5 LTS line for downstream consumers. Other recipe check endpoints are listed in their declarations.

CMake bootstraps with OpenSSL and host tools. Ninja builds independently from CMake. zstd and Expat can then use the managed CMake. LLVM uses CMake, Ninja and the zlib and zstd prefixes. Git builds against the private libcurl, Expat, zlib, PCRE2 and OpenSSL graph. GLib uses Meson, Ninja, pkgconf, PCRE2, libffi, zlib and gettext runtime. Midnight Commander uses GLib, curses and libssh2. Managed OpenSSL, zlib, zstd and curses use static libraries for these consumers where selected by the recipe. Native system ABI libraries remain available.

## LLVM bootstrap and ABI

| Stage | Compiler | Linker | Work and outputs |
| --- | --- | --- | --- |
| 1 | Selected host GCC/G++ or Apple Clang | Native host linker | `stage-1`, installed privately in `bootstrap-1`. Builds Clang and LLD with the initial compiler-rt support needed for bootstrap. |
| 2 | Stage 1 Clang and Clang++ | Explicit host linker | `stage-2`, installed privately in `bootstrap-2`. Builds the complete selected project and runtime configuration. |
| 3 | Stage 2 Clang and Clang++ | Explicit host linker | `stage-3`, staged against the final package prefix. Only this stage is published. |

The CMake option arrays for Stages 2 and 3 share project, runtime, target and parallelism settings. Compilers, build directories, intended prefixes and runtime search entries vary by stage. LLVM targets the host X86 or AArch64 backend. You can add the other backend with `KERVLO_LLVM_EXTRA_TARGET=X86` or `KERVLO_LLVM_EXTRA_TARGET=AArch64`. This adds code generation, while cross SDKs and cross runtimes remain a separate setup.

macOS Clang defaults to the selected Apple SDK, Apple system linker and SDK C++ headers and runtime. Linux Clang defaults to the host glibc, libstdc++ and system linker. The custom libc++ headers and libraries live outside default compiler lookup directories. Use the exported `kervlo-clang-libc++` driver when you want the private libc++ configuration and runtime paths. Generic `cc`, `c++`, `ld`, `ar`, `nm` and `strip` are excluded from the activation profile.

The first scope omits LLDB, OpenMP, Polly, libclc, PGO/LTO and Sphinx-generated man pages. LLDB, SWIG/Python bindings, Apple debugserver, optional Z3 solver integration and offload toolchains require additional dependency and platform validation. The old LLVM 10–13 `raw_string_ostream` workaround and the old Vim 8 manual rendering patch are outside the selected versions. They are not applied. Legacy Go/Python tool installers and rustup remain separate from Kervlo. No Python package installer, Go installer or Rust toolchain manager is provided.

See [LLVM's CMake options](https://llvm.org/docs/CMake.html), [libc++ build options](https://libcxx.llvm.org/BuildingLibcxx.html) and the [Clang driver configuration file reference](https://clang.llvm.org/docs/UsersManual.html#configuration-files).

## Add or update a recipe

Create a trusted Bash file named after the package in `packages/`. Set `version`, `url`, `sha256`, `adapter`, `upstream` and a regular expression `tag_pattern` with a single version capture. Use `build` and `runtime` arrays of exact `name@version` references, a `host` array for additional host executables, and explicit `bin`, `man` and optional `helpers` arrays. Private recipes leave the export arrays empty. Signature declarations pair a detached HTTPS signature with the documented 40-digit signer fingerprint. A recipe can declare the minimum host Python version with `python_min`.

Use common Make, Autotools and CMake adapters where their supported options apply. `recipe_prepare` can set adapter arguments, `recipe_build` implements bootstrap, custom and script adapters, and `recipe_finish` can arrange selected resources in the staged image. The engine supplies the source location, final prefix, DESTDIR and staging image. Put tracked patch files under `patches/NAME/VERSION/` and declare their basenames in patch order. Source archives are restricted to regular files, directories and confined symbolic links. Archive hard links, special entries and paths that descend through symbolic links are rejected before extraction.

Recheck the entire affected dependency graph when a pin changes. Upstream state read by `check` is metadata. It cannot change the committed pin or execute a recipe update.

## Phase 2 traceability

| ID | Implementation or evidence |
| --- | --- |
| P2-01 | Bash entry point, native host detection, `doctor`, bootstrap and host requirements in `bin/kervlo`, `lib/kervlo.py`, and [usage](usage.md) |
| P2-02 | Bash package declarations and worker in `packages/` and `lib/build.sh` |
| P2-03 | HTTPS, cache verification, archive rules, source pins and patch handling in `lib/source.py`, `lib/kervlo.py` and this guide. The Cppcheck pin stays on the reviewed 2.22.0 release. |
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
| P2-14 | Tool recipes in `packages/`. The Cppcheck CLI is available, with PCRE2 custom rules deferred to a verified newer release. |
| P2-15 | Ownership, links, deletion boundaries, interruption handling and recovery across the engine libraries |
| P2-16 | [README](../README.md), [usage](usage.md), and this guide |
| P2-17 | Local static verification results are recorded on the implementation PR at its checked revision. |
| P2-18 | Git whitespace, Bash syntax, ShellCheck and Python syntax-only CI in [static-checks.yml](../.github/workflows/static-checks.yml). |
| P2-19 | Single implementation PR for [Kervlo #1](https://github.com/wonmin82/kervlo/issues/1), with [Dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47) referenced. |

## Native verification pending

Run a future authorized native build for each platform and architecture. Confirm dependency discovery from actual configure output, verify SDK and libc++ behavior, confirm each LLVM stage uses the expected compiler and linker, and compare Stage 2 and Stage 3 configuration. Exercise CMake HTTPS, Git HTTPS and SSH, Wget TLS, Vim runtime lookup, tmux terminal interactions, Cppcheck configuration-file lookup, MC SFTP and wrapper behavior, and Android Repo launcher verification and initialization. Test activation, retained rollback, removal protection and interrupted recovery in disposable user directories before adopting the paths in Dotfiles.
