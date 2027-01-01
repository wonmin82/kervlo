# Packages and source pins

The TOML catalog is on `main`. See the historical [static evidence](n05-evidence.md) and [package comparison](n05-parity.md). Qualification remains pending. Use Python 3.11+ and a separate private HOME for a fresh store. Leave older stores with their original checkout and interpreter.

Recipe declarations under [packages](../packages/) are the inventory of versions, SHA-256 values, dependencies and exports. Installations require reviewed pins and checksum every source, including previously cached archives. Review the release and archive type before changing a pin. Keep the release URL, digest and exact version references together in the same change.

Follow [AGENTS.md §4](../AGENTS.md#4-verification). For an ordinary version update, verify the changed sources, provenance, required signatures and exact pins. Use evidence of a successful installation of that version on a relevant platform. Investigate and document the reason for any same-version checksum change before accepting it. Confirm the artifact and signature evidence again.

For shared changes, extend verification to affected consumers. Destructive operations and changes to authorization require relevant, explicitly authorized evidence. Keep native work separate from static review. Cite applicable results at their original revisions. A new commit alone requires no full rerun unless revision identity is under test or an explicit requirement applies. The [Epic #9 Linux handoff](dev-verification.md) records that migration’s acceptance procedure.

## Source provenance

The `provenance` field in each recipe points to the checksum record for the selected release asset, an upstream checksum file, or a corroborating distribution revision. GitHub release asset IDs expose SHA-256 metadata for a specific asset. CMake and OpenSSL use upstream checksum files attached to their exact releases. For Git, look up the exact filenames from the source and supplementary manual pins in the rolling [signed Kernel.org checksum manifest](https://www.kernel.org/pub/software/scm/git/sha256sums.asc). The [Git release tag](https://github.com/git/git/tree/v2.56.1) identifies the source release. Lua's rolling [upstream archive index](https://www.lua.org/ftp/) and a [fixed Homebrew revision](https://github.com/Homebrew/homebrew-core/blob/6f8bb23d08eee7b62663eb644cbb919f3026cfb0/Formula/l/lua.rb) identify the same release archive and SHA-256. A rolling index can change or lose historical entries. Preserve the reviewed version, archive name and digest in the recipe.

Ninja, Vim and Cppcheck use the exact upstream tag archives identified in pinned Homebrew formula commits. Gettext's GNU archive is listed as a mirror for the same hash in its pinned formula. Ncurses and libssh2 use pinned FreeBSD distinfo where the upstream offers detached signatures without a comparable SHA-256 listing. Android Repo's launcher hash comes from a fixed /e/OS image revision for the exact Google Storage URL, and maintainer OpenPGP verification of those exact bytes is [recorded](#repo-265-maintainer-verification-record). Wget's SHA-256 comes from the maintainer's archived release announcement. GLib and Midnight Commander publish version-specific checksum files.

Kervlo checks pinned SHA-256 digests at installation and on cache reuse. Maintainers verify Android Repo's detached launcher signature when registering or updating the pin. CMake and Git publish signed checksum manifests. Expat, libcurl, libevent, LLVM, Meson, OpenSSL, PCRE2, zlib, zstd, ncurses, libssh2 and Wget publish detached release signatures. For these sources Kervlo enforces the pinned SHA-256. This review did not verify those signatures with trusted release keys. Vim has a signed Git tag and uses the pinned distribution hash for archive bytes. The reviewed libffi, pkgconf, tmux and utf8proc release assets did not list detached signatures for the selected files. Main archives and supplementary inputs are both checked before extraction.

### Verify the Android Repo release pin

The [official 2.65 release](https://gerrit.googlesource.com/git-repo/+/refs/tags/v2.65) identifies the version. The exact [launcher](https://storage.googleapis.com/git-repo-downloads/repo-2.65) and [detached signature](https://storage.googleapis.com/git-repo-downloads/repo-2.65.asc) are published by Google. The current pin in [repo.toml](../packages/repo.toml) comes from a [fixed /e/OS image revision](https://gitlab.e.foundation/e/os/docker-lineage-cicd/-/blob/d7edbf2cdc98be2acfadcaec53759dc7ab5513ba/Dockerfile.community). This records the expected checksum for the exact URL. Maintainer OpenPGP verification of the exact launcher bytes passed on 2026-12-15. See the [Repo 2.65 maintainer verification record](#repo-265-maintainer-verification-record).

When approving a new pin, confirm the signed release and full trusted fingerprint in Google's [AOSP signing instructions](https://source.android.com/docs/setup/start/requirements). Use that published fingerprint as the trust anchor when obtaining the public key. A keyserver is a delivery mechanism. Stop and investigate any disagreement in version, fingerprint, signature or digest.

Run this procedure as a maintainer with existing tools in a separate, authorized disposable verification environment. For the current pin, start at the Kervlo checkout root.

```sh
(
    set -eu
    umask 077
    expected_signer=8BB9AD793E8E6153AF0F9A4416530D5E920F5C65
    expected_sha=$("${KERVLO_PYTHON:-python3}" -I -S -B -c '
import tomllib
with open("packages/repo.toml", "rb") as stream:
    print(tomllib.load(stream)["source"]["sha256"])
')
    verify_dir=$(mktemp -d)
    mkdir "$verify_dir/gnupg"
    gpg --homedir "$verify_dir/gnupg" --batch --recv-keys "$expected_signer"
    artifact=https://storage.googleapis.com/git-repo-downloads/repo-2.65
    curl -q --fail --silent --show-error --proto '=https' -o "$verify_dir/repo" "$artifact"
    curl -q --fail --silent --show-error --proto '=https' -o "$verify_dir/repo.asc" "$artifact.asc"
    gpg --homedir "$verify_dir/gnupg" --batch --status-fd 1 --verify \
        "$verify_dir/repo.asc" "$verify_dir/repo" > "$verify_dir/status"
    awk -v expected="$expected_signer" '
        $1 == "[GNUPG:]" && $2 == "VALIDSIG" && ($3 == expected || $12 == expected) { valid = 1 }
        END { exit !valid }
    ' "$verify_dir/status"
    actual_sha=$(shasum -a 256 "$verify_dir/repo" | awk '{ print $1 }')
    if [ "$actual_sha" != "$expected_sha" ]; then
        printf '%s\n' "SHA-256 does not match the reviewed recipe pin" >&2
        exit 1
    fi
    printf 'Verified digest %s. Evidence directory %s\n' "$actual_sha" "$verify_dir"
)
```

For a future version, use its exact artifact and signature URLs, verify the signer first, then derive and record the recipe SHA-256 from those exact verified bytes. Compare with any independently published digest and investigate mismatches before approving the pin. Record the version, both URLs, public-key source, full signing and primary fingerprints, SHA-256, verification outcome and date or review revision. This procedure applies to launcher approval. The upstream Repo client retains its separate verification of signed client releases during initialization and updates.

### Repo 2.65 maintainer verification record

The values below come from the maintainer verification that the user ran and reported on 2026-12-15. They are maintainer evidence supplied by the user. The implementation agent did not repeat the OpenPGP verification. The supplied output did not include the GnuPG version, so it is not recorded. Local temporary paths are omitted.

| Field | Recorded value |
| --- | --- |
| Package and version | Android Repo 2.65 |
| Verification time | 2026-12-15T14:05:27Z |
| Artifact | <https://storage.googleapis.com/git-repo-downloads/repo-2.65> |
| Detached signature | <https://storage.googleapis.com/git-repo-downloads/repo-2.65.asc> |
| Public key retrieval | `hkps://keyserver.ubuntu.com` |
| Trusted fingerprint source | [AOSP signing instructions](https://source.android.com/docs/setup/start/requirements) |
| Trusted primary fingerprint | `8BB9AD793E8E6153AF0F9A4416530D5E920F5C65` |
| Verified launcher SHA-256 | `1211b57b57e4122a9c546295a59b37d24068f1164d0e87bef096d5323c413e4f` |
| Result | PASS, three valid signatures |
| GnuPG version | Not recorded |

| Signature algorithm | Signing key fingerprint | Signature digest |
| --- | --- | --- |
| DSA | `8BB9AD793E8E6153AF0F9A4416530D5E920F5C65` | SHA-1 |
| RSA | `A34A13BE8E76BFF46A0C022DA2E75A824AAB9624` | SHA-512 |
| EdDSA | `E1F9040D7A3F6DAFAC897CD3D3B95DA243E48A39` | SHA-512 |

All three signatures chain to the trusted primary key. The DSA signing key is the primary key itself, and the RSA and EdDSA signing keys are bound to that primary key. The isolated keyring reported `TRUST_UNDEFINED`. That status reflects the keyring's trust database rather than the signature check. The primary fingerprint matched the one published in Google's AOSP instructions, which is the trust anchor for this procedure, so the warning is not a verification failure. The SHA-256 of the downloaded launcher equals the pin in [repo.toml](../packages/repo.toml).

This record satisfies the R70 maintainer signature evidence for the Repo 2.65 pin under approved decision C01. The recipe version, URL, SHA-256, runtime dependencies, metadata schema, historical `signature` identity field and verification logic are unchanged. Installation still checks only the pinned SHA-256 and does not require GnuPG. Repo installation and execution, and the client's own verification during initialization and updates, are separate runtime acceptance items that remain pending.

## Features and activation

| Package | Selected features and legacy decisions |
| --- | --- |
| CMake | GNU Make bootstrap, CTest and CPack. Linux uses bundled curl with managed OpenSSL and disables host Libidn2 discovery. macOS retains upstream's system curl choice. The curses GUI is excluded. |
| Ninja | Native bootstrap independent of CMake. The pinned bootstrap compiles its initial tool serially. A version-specific patch forwards the effective job count to that tool's self-rebuild using Ninja's `-j` flag. CMake bootstraps before dependent CMake recipes, including zstd and Expat. |
| LLVM | Clang, Clang tools, LLD, compiler-rt, libc++, libc++abi, libunwind, CPU OpenMP and Polly. Linux additionally builds the native LLDB CLI and lldb-server. Clang uses canonical executable discovery for resource and internal tool lookup. |
| libcurl | Host Perl renders upstream manuals through `env perl`. The recipe keeps managed include paths in `CPPFLAGS` for configure and Automake without duplicating them in compiler flags. The installed `curl-config --configure` report omits the worker's file-prefix-map flag. |
| Git | HTTPS, OpenSSL, compression, Expat, PCRE2, selected prebuilt manuals, host Perl and Rust support with an installed Cargo/rustc pair at build time. Upstream runtime-prefix discovery resolves git-core, templates and remote helpers. Tcl/Tk Git GUI, generated HTML and translations are excluded. |
| Vim | Huge terminal build, multibyte, cscope, wide curses, Lua and dynamic Python 3 using a validated host development installation. Vim uses the installed runtime prefix. Its channel demo uses the recorded Python 3. The Perl and awk tools use stable host paths. The legacy VT100 helper `vim132` keeps its optional `/bin/csh` shebang. The exported `vimdiff` entry keeps its invocation name. GUI, Ruby, Tcl and Perl integration are deferred. |
| tmux | Wide curses, libevent and restored utf8proc. Host GNU Bison generates the parser in yacc mode. Optional systemd integration, utmp helper, sixel and jemalloc are excluded. |
| Wget | OpenSSL TLS, zlib, PCRE2, WARC with upstream UUID generation, and the included regex implementation. The recipe disables external libuuid. Host Perl and `pod2man` generate the required `wget.1` manual. IRI/IDN, PSL and NLS are disabled. Disabling optional Metalink also skips its GPGME probe. |
| Cppcheck | Upstream 2.23.0 restores PCRE2 rules with an exact managed PCRE2. Bundled TinyXML2. The macOS activation wrapper uses the installed command path because upstream's `_NSGetExecutablePath` result can name a profile symlink. Linux uses `/proc/self/exe`. GUI and generated man pages are excluded. |
| Midnight Commander | GLib search, editor, viewer and SFTP through libssh2. Host Perl builds `mc.hlp`. Optional external filesystem helpers retain upstream's PATH-based Perl and Python 3 invocation. Compiled libexec location and the profile's version-matched wrapper path. Legacy undelete VFS and Doxygen-generated manuals are excluded. |
| Android Repo | Official launcher with a pinned SHA-256, exact managed Git and host Python. Its installed shell launcher scopes Git to that exact build and execs the selected interpreter. Upstream Repo uses the Android checkout to initialize and update its own client. |

The managed graph keeps CMake, Ninja, pkgconf and Meson as build-time tools where recipes use them. Exact runtime prefixes protect consumers through libcurl, Expat, zlib, zstd, OpenSSL, PCRE2, libevent, ncurses, GLib, libffi, gettext, libssh2, Lua and utf8proc as declared. Static archives and shared libraries remain inside the owning prefixes.

## CMake host dependencies and IDN

In the user-reported build, mandatory ELF verification rejected `bin/cmake` because its `DT_NEEDED` contained undeclared `libidn2.so.0`. Bundled curl enables the optional Libidn2 lookup and can find host headers and libraries without pkg-config. The actual library path and a successful native retest remain unconfirmed. [Bundled curl IDN code](https://github.com/Kitware/CMake/blob/v4.5.1/Utilities/cmcurl/CMakeLists.txt#L1497-L1508), [Libidn2 finder](https://github.com/Kitware/CMake/blob/v4.5.1/Utilities/cmcurl/CMake/FindLibidn2.cmake).

The recipe supplies `-DCMAKE_DISABLE_FIND_PACKAGE_Libidn2=TRUE` after the bootstrap separator, which forwards it to CMake's configure step. This disables the non-required lookup even though bundled curl sets `USE_LIBIDN2` as a normal variable. Bundled curl loses automatic IDNA conversion through libidn2. Ordinary HTTP/HTTPS, certificate verification, ASCII and Punycode hostnames, and Unicode filenames and paths retain their existing policies. The separate libcurl and Wget recipes retain theirs. [Bootstrap handoff](https://github.com/Kitware/CMake/blob/v4.5.1/bootstrap#L2109-L2116), [Lookup disable flag](https://cmake.org/cmake/help/v4.5/variable/CMAKE_DISABLE_FIND_PACKAGE_PackageName.html).

| Dependency or feature | Pinned selection and native review scope |
| --- | --- |
| curl, nghttp2 and zlib | Linux builds bundled curl with vendored nghttp2 and zlib. On macOS upstream defaults to system curl and consequently system zlib. The existing SDK and system loader rules apply. |
| libarchive, xz, zstd and bzip2 | Bundled libarchive receives vendored liblzma, zstd and bzip2 paths or targets and the selected zlib provider. |
| Expat and libuv | Default utilities use bundled libraries. Libuv uses native platform libraries and threads. |
| OpenSSL and certificates | The recipe provides the exact managed OpenSSL prefix, requests static libraries and retains the CA fallback. Linux bundled curl and bundled archive configuration use those settings. The macOS system curl retains its Apple-provided HTTPS backend. Static linkage need not appear as a SONAME. |
| PSL, Brotli, SSH, LDAP and GSSAPI | Bundled curl disables these discovery paths upstream. |
| libb2, LZ4, LZO, XML and PCRE | The CMake archive integration disables those host probes. It tries iconv in libc first and can fall back to a separate library. Native provider selection remains a check. |
| Terminal and GUI | The recipe disables the curses dialog, and Qt defaults to off. Native SDK paths and platform frameworks retain the existing policy. |

Review sources include the [top-level configuration](https://github.com/Kitware/CMake/blob/v4.5.1/CMakeLists.txt#L66-L122), [utility wiring](https://github.com/Kitware/CMake/blob/v4.5.1/Source/Modules/CMakeBuildUtilities.cmake), [native targets](https://github.com/Kitware/CMake/blob/v4.5.1/Source/CMakeLists.txt#L878-L905), and [bundled curl](https://github.com/Kitware/CMake/blob/v4.5.1/Utilities/cmcurl/CMakeLists.txt). Libidn2 is the evidenced unplanned provider. Actual native link lines and installed binaries still need inspection.

CMake's GNU Make bootstrap depends on managed OpenSSL. Managed libcurl depends on zstd at runtime, and zstd uses CMake at build time. Switching CMake to managed libcurl would introduce a cycle.

## Wget host libraries and WARC

A user-run Wget 1.25.0 build failed mandatory ELF verification with an undeclared `libuuid.so.1`. The pinned configure script can discover `uuid/uuid.h` and link `uuid_generate` from libuuid. The recipe passes `--without-libuuid` through the existing Autotools adapter, leaving its native `uuid_create` check and upstream WARC UUID fallback available. The internal fallback formats a version-4 UUID using Wget's random-number routine with its own quality characteristics. The specific host library path and the corrected native build remain unconfirmed. [Pinned configure source](https://sources.debian.org/data/main/w/wget/1.25.0-2/configure.ac), [WARC UUID source](https://sources.debian.org/data/main/w/wget/1.25.0-2/src/warc.c).

The review found libproxy and c-ares opt-in, libidn2 gated by disabled IRI, and PSL, Metalink/GPGME and NLS controlled by existing flags. The managed OpenSSL path supplies TLS and the NTLM crypto branch in place of the conditional Nettle probe. The existing managed zlib and PCRE2 are available through the isolated pkg-config and compiler search paths. Gnulib also checks iconv independently of IRI, using libc on the expected glibc path and the platform provider where applicable. That selection remains a native inspection item. HTTP, HTTPS, FTP, resumption, recursion, WARC compression and the manual retain their existing configuration. [Pinned configuration](https://sources.debian.org/data/main/w/wget/1.25.0-2/configure.ac), [Wget link inputs](https://sources.debian.org/data/main/w/wget/1.25.0-2/src/Makefile.am).

## LLVM bootstrap and ABI

Each LLVM stage writes an `LLVM_STAGE` JSON line to the build log before launch. Compare its stage, jobs, link_jobs, nested_jobs and sources with the command and failure metadata (`build_context.stages`). CPU detection repeats per stage. With automatic limits 8, 4 and 2, expect those three job counts. Explicit -j overrides each count. Link and nested defaults remain one. Installed provenance retains only final-stage jobs and link_jobs and needs no migration.

| Stage | Compiler | Linker | Work and outputs |
| --- | --- | --- | --- |
| 1 | Selected host GCC/G++ or Apple Clang | Native host linker | `stage-1`, installed privately in `bootstrap-1`. Builds Clang and LLD with the initial compiler-rt support needed for bootstrap. |
| 2 | Stage 1 Clang and Clang++ | Explicit host linker | `stage-2`, installed privately in `bootstrap-2`. Builds the complete selected project and runtime configuration. |
| 3 | Stage 2 Clang and Clang++ | Explicit host linker | `stage-3`, staged against the final package prefix. Only this stage is published. |

The CMake option arrays for Stages 2 and 3 share project, runtime, target and parallelism settings. All three stages use the same stage-wide build limit and compile and link pools. LLVM's runtime and compiler-rt builtins use nested CMake builds, which inherit a serial default from the LLVM worker while each outer stage uses an explicit `--parallel` limit. The default stage limit comes from visible CPUs and the link pool defaults to one. See the [parallel build policy](usage.md#parallel-builds). Compilers, build directories, intended prefixes and runtime search entries vary by stage. LLVM targets the host X86 or AArch64 backend. You can add the other backend with `KERVLO_LLVM_EXTRA_TARGET=X86` or `KERVLO_LLVM_EXTRA_TARGET=AArch64`. This adds code generation, while cross SDKs and cross runtimes remain a separate setup.

In the earlier Linux x86-64 run, Stage 1 Clang selected GCC 12 during Stage 2 configure while the host had GCC 11 libstdc++ development files. Linking the C++ probe failed with `cannot find -lstdc++`. A subsequent user report records all three stages completing before the final CRT object audit failed. The full GCC retest matrix and publication remain pending.

Linux LLVM planning and `doctor llvm` query the existing native GCC/G++ pair for the target and release, selected libgcc archive and development inputs. They validate the installation directory before following individual library symlinks, check frontends, libstdc++ linker input and native executable and shared-link startup objects. The frontends must belong to the selected installation or its corresponding libexec/gcc target and version directory. The resolved libstdc++.so must be a native ELF shared object. Indirect linker scripts are unsupported because they introduce unpinned inputs. A preprocessor-only dependency query validates the C++ headers and their layout. A failed check identifies the selected compilers and asks for matching development files. These checks provide no compile, link or execution evidence. [Explicit GCC selection and header layouts](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/clang/lib/Driver/ToolChains/Gnu.cpp).

Stage 1 uses host GCC/G++ for its top-level build. On Linux all three build trees get a native-triple Clang configuration before their generated drivers are used. Both bootstrap install prefixes receive the same configuration before the next stage configures. The native `LLVM_DEFAULT_TARGET_TRIPLE` also feeds runtime and builtins ExternalProjects, which invoke the generated drivers from the parent build tree with that target. The driver consumes `--gcc-install-dir` from the configuration, preserving the existing linker, compiler flags and nested job policy. Stage 3 publishes the native configuration with the final binaries. [LLVM runtimes and builtins](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/runtimes/CMakeLists.txt), [ExternalProject compiler selection](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/cmake/modules/LLVMExternalProjectUtils.cmake).

macOS Clang defaults to the selected Apple SDK, Apple system linker and SDK C++ headers and runtime. Linux Clang defaults to the selected native GCC development environment, host glibc, libstdc++ and system linker. The custom libc++ headers and libraries live outside default compiler lookup directories. Use the exported `kervlo-clang-libc++` driver when you want the private libc++ configuration and runtime paths. Generic `cc`, `c++`, `ld`, `ar`, `nm` and `strip` are excluded from the activation profile.

The expanded development exports are `llvm-config`, `llvm-cov`, `llvm-profdata`, `llvm-as`, `llvm-dis`, `llvm-dwarfdump`, `llvm-size`, `llvm-objcopy`, `opt` and `llc`. Polly uses bundled ISL and links into LLVM tools. Stages 2 and 3 build shared CPU OpenMP under `lib` and stage 3 checks that its runtime and Clang resource header are present. The runtime subbuilds receive the host linker path in all three stages. Stages 2 and 3 pass Clang's linker selection flags explicitly. See the [OpenMP usage example](usage.md#compile-with-llvm-openmp) for the explicit user program link flags. GPU offload, libclc, optional Z3, PGO/LTO and Sphinx-generated man pages remain deferred. Linux exports LLDB and lldb-server. macOS now exports LLDB and requires a verified Apple debugserver for new LLVM builds. Both platforms disable LLDB Python/Lua scripting and SWIG. Run `doctor llvm` to check the developer tools on macOS. Launch and attach permissions need separate native verification. The [profile evidence](n02-evidence.md) describes selection, signing and exact reuse. The old LLVM 10–13 `raw_string_ostream` workaround and the old Vim 8 manual rendering patch are outside the selected versions. Legacy Go/Python tool installers and rustup remain separate from Kervlo.

### LLVM install-tree utilities

LLVM 23.1.7 builds utilities by default with `LLVM_BUILD_UTILS=ON`. Stage 3 enables `LLVM_INSTALL_UTILS` so the install-tree `LLVMConfig.cmake` sets `LLVM_DEFAULT_EXTERNAL_LIT` to `${LLVM_INSTALL_PREFIX}/bin/llvm-lit`. With utility installation off, the install-tree generator can inherit the temporary build-tree path, which the mandatory integration audit rejects. Both bootstrap stages retain their existing options, and `LLVM_INCLUDE_TESTS=OFF` still applies to all stages. [Pinned options](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/CMakeLists.txt), [CMake package generation](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/cmake/modules/CMakeLists.txt).

The option installs native utilities such as `FileCheck`, `count`, `not`, `split-file`, `yaml-bench`, `llvm-PerfectShuffle`, `UnicodeNameMappingGenerator` and `llvm-test-mustache-spec` under the LLVM package prefix. It also adds utility targets to LLVM's CMake exports. These utilities remain private to the package and receive no public activation links. The reviewed native targets use LLVM components or system interfaces. Their actual loader paths, linked dependencies and generated CMake exports still need native audit evidence. [Utility definitions](https://github.com/llvm/llvm-project/tree/llvmorg-23.1.7/llvm/utils), [Utility install and export rules](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/cmake/modules/AddLLVM.cmake).

The pinned `llvm-lit` generator creates a build-tree Python launcher that uses the configured interpreter and imports `lit` from the source tree. Its CMake file has no install rule, so the new prefix-relative CMake value does not establish that `bin/llvm-lit` exists. Native verification must record target existence separately from the mandatory path audit. [Launcher generator](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/utils/llvm-lit/CMakeLists.txt), [Launcher template](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/utils/llvm-lit/llvm-lit.in), [Upstream standalone testing guidance](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/llvm/docs/GettingStarted.md#compiling-multiple-projects).

### LLVM i386 CRT target objects

The user reported that LLVM 23.1.7 completed all three build stages. Final installation exited with status 1 and reported `unexpected ELF architecture: ../clang_rt.crtbegin-i386.0`. The exact filename and ELF header from that run remain unconfirmed. The pinned compiler-rt can probe x86-64 and i386 separately and install CRT objects for supported architectures. With the recipe's flat runtime directory, upstream's `OBJECT` installation names and Linux `.o` suffix give these exact install paths. [Architecture probes](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/cmake/base-config-ix.cmake), [CRT targets](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/lib/builtins/CMakeLists.txt), [output naming and install rules](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/cmake/Modules/AddCompilerRT.cmake), [Clang resource layout](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/cmake/Modules/GetClangResourceDir.cmake).

- `lib/clang/23/lib/linux/clang_rt.crtbegin-i386.o`
- `lib/clang/23/lib/linux/clang_rt.crtend-i386.o`

On Linux x86-64, the LLVM 23.1.7 audit accepts either path as a private, confined regular target link input. GNU `readelf` must report a little-endian ELF32 Intel 80386 relocatable object (`ET_REL`) with no program headers, dynamic section or dynamic symbol/version metadata. Inspection errors, malformed headers and truncated section data fail. [GNU readelf options](https://sourceware.org/binutils/docs/binutils/readelf.html).

The same platform, package and version gate permits these four private i386 compiler-rt shared runtimes reported by the latest user run.

- `lib/clang/23/lib/linux/libclang_rt.asan-i386.so`
- `lib/clang/23/lib/linux/libclang_rt.ubsan_standalone-i386.so`
- `lib/clang/23/lib/linux/libclang_rt.ubsan_minimal-i386.so`
- `lib/clang/23/lib/linux/libclang_rt.scudo_standalone-i386.so`

Shared target runtimes require little-endian ELF32 Intel 80386 `ET_DYN`, bounded file structures, a valid loader dynamic table, and clean GNU `readelf` header, section, dynamic symbol and version inspection. The Linux audit uses `/proc/self/fd` so `readelf` reads the same opened file. An entry point, interpreter, PIE flags, loader hooks and a conflicting `SONAME` fail. A `SONAME` may be absent or equal the exact filename. An optional `RPATH` or `RUNPATH` must contain only the recipe's final `lib/kervlo-cxx` directory, under the same build prefix, with no matching managed dependency entry. All other search paths fail.

The reported ASan inspection emitted `Unrecognized form: 0x23` for DWARF 5's `DW_FORM_rnglistx`. When the host `readelf --help` lists `-wN` (`--debug-dump=no-follow-links`), the shared-runtime invocation, like every ELF audit inspection under the [common policy](usage.md#loader-policy), uses it to stop separate debug-file discovery, which can inspect the input's DWARF to find links. ELF header, program and section headers, dynamic entries, symbols, symbol versions and `-L` lint checks still run. GNU Binutils added `-wN` in 2.37. A tool that does not list it inspects in compatibility mode with its own debug-link behavior, where the reported warning can recur. A nonzero exit or any stderr fails inspection in either mode, so a tool that still emits a warning while inspecting the runtime blocks the audit. The option controls debug links, and other readelf processing can still inspect internal DWARF. The reported host and artifact await native retesting. [Binutils 2.37 release notes](https://gnu.googlesource.com/binutils-gdb/+/refs/tags/binutils-2_37/binutils/NEWS), [GNU readelf reference](https://sourceware.org/binutils/docs-2.37/binutils.html#readelf), [DWARF 5 specification](https://dwarfstd.org/doc/DWARF5.pdf).

The `DT_NEEDED` check allows only exact target ABI names. All four can reference `libc.so.6`, `libgcc_s.so.1` and the glibc i386 loader `ld-linux.so.2` through libc's link interface. ASan and standalone UBSan can also reference `libdl.so.2`, `librt.so.1`, `libpthread.so.0`, `libm.so.6` and `libstdc++.so.6`. Standalone Scudo can also reference `libpthread.so.0`, `libdl.so.2` and `libm.so.6`. Minimal UBSan is limited to the three common names. A repeated `DT_NEEDED` name fails even when it is allowed. Version requirements must name a listed dependency. The audit checks target metadata without using the host x86-64 resolver, probing for installed i386 copies or comparing provider symbol versions. [Pinned common link settings](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/CMakeLists.txt), [ASan](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/lib/asan/CMakeLists.txt), [UBSan](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/lib/ubsan/CMakeLists.txt), [minimal UBSan](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/lib/ubsan_minimal/CMakeLists.txt), [Scudo](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/compiler-rt/lib/scudo/standalone/CMakeLists.txt).

A later user-run LLVM 23.1.7 installation on Linux x86-64 with GNU Binutils 2.38 failed at the audit stage, not during compilation or linking. The user reported a rejected `libm.so.6` dependency in the Scudo runtime and about 9,900 GNU `readelf` warnings, reported as `readelf: Warning: Unrecognized form: 0x23`, while the native x86-64 sanitizer runtimes were inspected. The user also reported adding `libm.so.6` to the Scudo entry and `-wN` to two readelf invocations locally. The exact artifact, build revision and post-change results were not provided and have not been independently verified. Static review of `main` at `a79f522` confirmed that the Scudo entry omitted `libm.so.6`, which the exact subset check rejects. The CRT inspection and the native architecture, provider, symbol version and loader inspections omitted `-wN`, and the native inspections left `readelf` stderr unchecked. The [Issue #5](https://github.com/wonmin82/kervlo/issues/5) correction adds `libm.so.6` to the Scudo entry only and applies the [common policy](usage.md#loader-policy) to all six ELF audit inspections, with `-wN` wherever the selected tool lists it. This record does not trace the dependency to a specific upstream link input. The [correction retest](#llvm-elf-audit-correction-retest-issue-5) covers the actual artifact.

Both exceptions require private, confined regular files and reject public export targets and aliases. All six paths stay in the sealed inventory and qualify for the opt-in byte scan during installed verification. The same mandatory rules apply during staging, verify, exact reuse, runtime dependency verification, activation and rollback. Host executable and shared-library provider checks still require native architecture. Other i386 ELF artifacts fail the mandatory native architecture check. General `.a` member inspection and multilib remain deferred. Native i386 linking, dependency resolution, execution and the new acceptance cases are pending. See the [deferred multilib specification](implementation-plan.md#deferred-multilib-support-r186) and [native retest](#llvm-target-object-audit-retest-r180r187).

The pinned OpenMP build and driver sources define the runtime and header directories and the link search behavior. [OpenMP CMake options](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/openmp/CMakeLists.txt), [Clang linker arguments](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/clang/lib/Driver/ToolChains/CommonArgs.cpp), [Clang configuration file reference](https://clang.llvm.org/docs/UsersManual.html#configuration-files).

## Add or update a recipe

Use one non-executable UTF-8 TOML 1.0 file in `packages/NAME.toml`. Names must match `[a-z][a-z0-9-]{0,47}` in full. Start with integer `schema = 1`. See [tmux](../packages/tmux.toml), [libssh2](../packages/libssh2.toml) and [LLVM](../packages/llvm.toml). Match the [editor schema](../schemas/recipe-v1.schema.json) and the stricter semantic checks. Keep the package version as a string. Record the exact HTTPS source, lowercase SHA-256, provenance and update URL with a single-capture version pattern. A disabled package needs a specific single-line reason and may omit an unknown digest. Declare ordered patch basenames under `source.patches` and track the files under `patches/NAME/VERSION/`.

Declare host commands, managed build tools providing `bin/NAME`, managed runtime dependencies and external interpreter requirements separately. Git needs host Perl and external Perl with `requirements.perl_min`. Meson and Repo use external Python, Vim uses `python-embed`. Reserve public bin, manual, wrapper and helper entries for intended exports. The engine supplies prefixes, staging paths, tool selection and command arguments through registered systems and profiles. Only supported positive configure options can reference a direct runtime prefix. Never add executable code or command strings to a recipe.

Apply common values, then OS and then architecture overrides. An omitted array inherits its value, an explicit array replaces it and permitted `append_` fields extend it. Platform cases use only `append_tests`. Declare unique IDs and registered probes, fixtures, outcomes and test tools at both functional and acceptance levels. New behaviors require engine and static checker review. Check `kervlo recipe validate --all` and `kervlo plan NAME --json` offline in a separately authorized environment. Check the current catalog with Python 3.11 and the latest stable Python. The [N05 comparison](n05-evidence.md) records the migration baseline.

Before extraction, the engine validates the archive namespace, case and Unicode collisions, types, modes, and final link targets. It creates directories and regular files first. Tar hard links resolve from the archive root and copy a verified regular payload. Symbolic links resolve relative to their parent and are created last. Dangling, cyclic and escaping links, entries below links, and device or other special files are rejected.

Recheck the entire affected dependency graph when a pin changes. Upstream state read by `check` is metadata. It cannot change the committed pin or execute a recipe update.

### Optional interpreter declarations

Vim requires the following declaration. Only this private script may use this exception. The interpreter may be absent on the host. Omit the table for other packages.

```toml
[[requirements.optional_interpreters]]
script = "share/vim/vim92/tools/vim132"
interpreter = "/bin/csh"
```

Paths are literal and unique, including case. The interpreter and its resolved executable must be within the standard tool directories `/usr/bin`, `/bin`, `/usr/sbin` or `/sbin`. An entry cannot name `env`, a managed or required external interpreter, a public executable or its resolved target. Every entry must match an installed regular executable script with the exact shebang path. A declaration for a missing, renamed or linked script fails the audit. For a missing host executable, the audit checks each existing path component and fails on broken links or unsafe types, ownership and permissions. Only a genuinely missing leaf yields a warning. See [the operator policy](usage.md#optional-host-interpreters) for verification and reuse behavior.

## Phase 2 traceability

| ID | Implementation or evidence |
| --- | --- |
| P2-01 | Bash entry point, native host detection, `doctor`, bootstrap and host requirements in `bin/kervlo`, `lib/kervlo.py`, and [usage](usage.md) |
| P2-02 | TOML declarations in `packages/` and validation in `lib/recipe.py` |
| P2-03 | HTTPS, cache verification, archive rules, source pins and patch handling in `lib/source.py`, `lib/kervlo.py` and the source provenance section above. |
| P2-04 | Exact DAG, build identities, persisted build and runtime edges in `lib/kervlo.py` and `lib/store.py` |
| P2-05 | Build environment, tool PATH, CMake and pkg-config controls in `lib/kervlo.py`, `lib/adapters.py` and recipe flags |
| P2-06 | Make, Autotools, CMake, bootstrap and package-specific adapters in `lib/adapters.py` and `lib/build_profiles.py` |
| P2-07 | Owned store, identity and inventory verification, staged publication in `lib/store.py` and `lib/kervlo.py` |
| P2-08 | Native binary architecture, loader and temporary path inspection in `lib/audit.py`, declared host runtime verification in `lib/host_tools.py` |
| P2-09 | Export and conflict checks, profile switch and MC helper in `lib/store.py` and `packages/mc.toml` |
| P2-10 | Lifecycle, lock, recovery and rollback retention in `lib/kervlo.py` and `lib/store.py` |
| P2-11 | CLI argument handling, installation and command contracts in `bin/kervlo`, `lib/kervlo.py` and [usage](usage.md). The `shellenv` interface from Issue #3 uses `lib/kervlo.py` and `lib/store.py`; see its [design record](implementation-plan.md#shell-environment-interface-issue-3). |
| P2-12 | CMake, Ninja and private dependency recipes in `packages/` |
| P2-13 | LLVM's three-stage recipe in `packages/llvm.toml` |
| P2-14 | Tool recipes in `packages/`. PCRE2 rules, Vim scripting, tmux UTF-8 support and selected LLVM features are restored. |
| P2-15 | Ownership, links, deletion boundaries, interruption handling and recovery across the engine libraries |
| P2-16 | [README](../README.md), [usage](usage.md), and this guide |
| P2-17 | Local static verification results are recorded on the implementation PR at its checked revision. |
| P2-18 | Git whitespace, Bash syntax, ShellCheck and isolated Python syntax, raw TOML and source contract checks in [static-checks.yml](../.github/workflows/static-checks.yml). |
| P2-19 | Single implementation PR for [Kervlo #1](https://github.com/wonmin82/kervlo/issues/1), with [Dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47) referenced. Final review, evidence consolidation and the remaining completion conditions follow the [Phase 4 completion policy](implementation-plan.md#phase-4-completion-policy-c01c12). |

## Full-catalog build milestone

Under approved decision C02, the user-reported build of the full catalog is accepted as a development milestone.

| Field | Recorded value |
| --- | --- |
| Result | PASS (user-reported) |
| Packages | 26/26, including LLVM |
| Reported package build failures | 0 |
| Report date | 2026-12-14 |
| Git revision | Not recorded |
| Operating system and architecture | Not recorded |
| Python version | Not recorded |
| Command | Not recorded |
| Clean build or cache reuse | Not recorded |
| Logs and result report | Not supplied |

The milestone is not attributed to a specific revision, including the current branch head. It shows that the ordinary build paths succeeded in the reported environment. It does not establish every package feature, lifecycle operation, negative case or supported platform, and it does not replace the targeted native acceptance cases below. The failure reports in the following sections are historical. The milestone supersedes them only as build blockers.

## Native verification pending

The following work needs separate authorization and remains pending. Use disposable non-root accounts or VMs with their own canonical HOME, stores, caches and keys. Keep personal installations, shell files, Dotfiles and working profiles out of the test environment.

| Review | Platforms and prerequisites | Behavior and success criteria | Status |
| --- | --- | --- | --- |
| R27 | Native macOS and Linux, ARM64 and x86-64. Verified pinned sources and a case-insensitive volume for collision checks. | Extract reviewed input archives, including Git's supplemental manuals. Confirm confined link chains, independent hard-link payload copies, and rejection of unsafe entries before creating any output. | Pending |
| R28 | All four native targets, host compiler and SDK or glibc, pinned CMake and Ninja. | Record compilers and linkers for each LLVM stage, compare core Stage 2 and Stage 3 configuration, and confirm only Stage 3 is published. Check installed resource discovery, `llvm-config`, default host C++ ABI and opt-in private libc++. | Pending |
| R29 | All four native targets with the selected managed dependencies and host Python development files. Linux for LLDB. | Check Vim runtime and Lua/Python, tmux utf8proc, Cppcheck PCRE2 rules and data lookup, LLVM CPU OpenMP with normal and private libc++ drivers, Polly, and Linux LLDB with its native server. | Pending |
| R30 | All four native targets and isolated alternate interpreter or library builds for negative tests. | Compare loader choices with the audited files. On Linux test missing strong and weak version nodes on the exact providers. On both OSes confirm stable Perl and Python launcher paths, reject changed declared host files, and check Vim's shared Python ABI. Exercise CMake HTTPS, Git HTTPS and SSH, Wget TLS, MC SFTP and Android Repo client release verification with test credentials and endpoints. | Pending |
| R31 | All four native targets with multiple verified independent builds and profiles in a disposable store. | Check install, exact reuse, verify, activation, rollback, reference-protected removal, cleanup and recovery after an interruption or profile damage. Confirm failed operations preserve the old activation and unmanaged data. | Pending |
| ST01–ST36 | Disposable non-root macOS and Linux accounts on ARM64 and x86-64 with POSIX sh or dash, Bash 3.2, current Bash and Zsh. ST31–ST36 also need the Phase 3 Dotfiles implementation. | Run the [shell environment acceptance cases](implementation-plan.md#shell-environment-acceptance-st01st36) for `kervlo shellenv` if separately authorized. | Not run under Phase 4 |
| Issue #7 | All four native targets with a disposable store and several packages that share dependencies. | Run the [multi-package operations retest](#multi-package-operations-retest-issue-7), which covers the runtime parts of MT01–MT205. | Not run |

- **R30.** In a disposable environment with multiple packages sharing Python or Perl, change the interpreter, shared library, module or symlink target and check that the affected builds fail exact fingerprint verification. Verify an unchanged build independently, including a build of the same package where available.
- **R31.** Deactivate one package, several packages in a single switch, and all active packages to leave an empty profile. Try missing, malformed, duplicate and inactive names, including requests with some valid names. Confirm that each rejected request or failed retained dependency check leaves the previous activation intact. Deactivate all packages affected by a shared runtime change and reinstall them. Confirm the previous profile still protects its builds and dependencies. Interrupt a switch before and after the active-link replacement and check that the visible profile is complete. Verify a specific build ID under a read-only lock with a different invalid build and damaged activation present, then confirm that no profile or install record changed.

### Ninja publication and removal

On the earlier Ubuntu build, a user observed Ninja 1.13.2 link successfully, then package publication failed with `EACCES` while moving the image. The patched code still needs a native retest. Use a new, disposable non-root account or container with a dedicated store. Run the following with the updated checkout's CLI available as `kervlo`.

```sh
kervlo doctor ninja
kervlo doctor ninja -j 4
kervlo install ninja
build_id="$(kervlo list | awk '$1 == "active" && $2 == "ninja" { print $4 }')"
kervlo verify "ninja:$build_id"
prefix="$HOME/.local/kervlo/packages/ninja/1.13.2-$build_id"
stat -c '%a %n' "$prefix" "$prefix/.kervlo.json"
kervlo install ninja -j 1
kervlo deactivate ninja
```

Expect Ubuntu to report root mode `500` and record mode `400`. On macOS, use `stat -f '%Lp %N'` in place of GNU `stat`. The second install should log reuse of the same ID and preserve its recorded provenance. Run `kervlo remove "ninja:$build_id"` separately and expect status 1 while the previous profile still references that build. Only in the disposable store, run `kervlo clean --release-rollback` and repeat removal. Release drops all inactive rollback profiles. Check that the exact prefix is gone and the active profile is intact.

In disposable stores on both platforms, also interrupt publication before and after rename and before the final mode change. A writable prefix must fail verification and activation. Check that a failed removal rename restores mode `0500` and that successfully moved removal data can be cleared from marked staging. Observe the retained profile and a separate unreferenced user file through each case to confirm both are preserved.

### Resource and adapter verification

| Environment | Pending procedure and success criteria |
| --- | --- |
| Native macOS and glibc Linux, ARM64 and x86-64 | Compare `doctor` to the OS logical CPU count and check the 1–1024 boundaries. In isolated cases with missing CPU information, confirm partial readings still bound jobs and a total failure yields one job. |
| Disposable Linux Docker or VM with cgroup v1 or v2 | Compare `doctor` to affinity, CPU sets and quotas. Cover fractional quotas, finite and unlimited limits, visible ancestor limits and partial visibility. Change only the memory limit and confirm that automatic jobs stay the same. |
| Disposable builds with Make, CMake, Meson, Ninja and LLVM | Compare `doctor llvm` with overrides unset and `doctor llvm -j 8 --link-jobs 2` with the per-package launch logs. Check the default link pool of one and the explicit link pool of two. Exercise empty or invalid values, environment-only settings and conflicting CLI values. Observe recursive Make jobserver behavior, Ninja's serial bootstrap and capped self-rebuild, and bounded LLVM stage and nested runtimes. Check that overrides change provenance for new builds and preserve an otherwise identical build ID and any reused provenance. |

### Bulk removal and reset

Use a dedicated disposable account or container on native Linux and macOS. Record the original store marker, lock inode, cache listing and a sentinel outside Kervlo's roots. The operator guide describes the [removal commands and their scope](usage.md#remove-installations-and-reset-the-store).

| Area | Pending native verification |
| --- | --- |
| R48 package-wide removal | Start with multiple builds and protect one with an active profile, retained profile or exact external runtime reference. Confirm the whole request is blocked and all prefixes remain. Release protection, then remove all builds. Include a build from a retired recipe and check the missing-package diagnostic. |
| R49 autoremove | Use unused private build tools, a chain of private runtime dependencies and an explicitly installed private build. Confirm only eligible builds appear. Check that inactive public exports, their exact runtime closure and retained profile references survive. Repeat with no candidates. |
| R50 full removal | Confirm a valid empty activation, released history, preserved downloads and lock inode, and provider removal after consumers. Reinstall from the download cache and repeat on empty and uninitialized stores. |
| R51 purge | Cover caches absent, present and present without a store. Check that downloads and marked work and staging are cleared in a valid store, the marker and lock inode remain, unrelated files survive, and an unrecognized entry blocks the plan. Reinstall after purge. |
| R52 dependency order | Cover multiple builds of one dependency, a missing runtime dependency, a cycle, and an outside consumer. Verify deterministic consumer-first order and preflight rejection of invalid graphs. |
| R53 confirmation and preview | Compare read-only previews and fresh executable plans. Cover approval, refusal, blank input, EOF, non-interactive execution, invalid arguments and `--dry-run --yes`. Check metadata, modes, link and inode equality for previews and cancelled operations. |
| R54 failure and interruption | Check lock conflict, corrupt inventories, a failed cross-parent rename with mode restored, and interruption before and after the active switch. Interrupt after a prefix move and during cache cleanup. Verify remaining references are valid and recovery preserves unrelated files. |
| R55 operator contract | Follow the documented commands and compare their output, exit statuses and side effects to the guide. Confirm the existing CPU preview, verification, exact removal and rollback interfaces still work. |

### Scratch cleanup and recovery

Run these cases as a non-root user in a disposable native Ubuntu or macOS environment. Establish a clean Ninja install, verify the exact build ID and repeat the install to check reuse. Record the published root and record modes, the lock inode and the identity and contents of a sentinel outside the managed roots. Use disposable marked work and staging trees for permission and interruption cases. The [recovery guide](usage.md#recover-a-markerless-scratch-directory) covers locked manual inspection.

| Area | Pending native verification |
| --- | --- |
| R64 staging | Check ordinary staging cleanup, nested owned directories at `0500`, `0555` and `0775`, a bad installation inventory and cleanup of a verified installation moved for removal. Confirm publication still rejects the bad inventory. Check refusal of unowned entries and other devices, preservation of external symlink targets, and safe failure if an inspected directory is replaced before it is opened for cleanup. |
| R65 work | Check cleanup after a successful build, after a failed build and after an interrupted configure. Include empty and nonempty read-only directories, group-writable directories, read-only files and a tree that cannot be inspected. Compare abandoned work cleanup through `clean` and `purge`. Verify that a preview, `--dry-run --yes` and a refused confirmation preserve modes, inodes, metadata, markers and the lock. Check that only real cleanup changes directory modes. |
| R64/R65 failure reporting | Compare a primary build or inventory error with successful and failed cleanup. Induce separate cleanup failures after publication, after moving a package for removal and after switching a profile. Verify the primary error, affected path, already-completed state and exit status, including status 130 for a handled interrupt. |
| R66 marker finalization | Interrupt after partial payload removal and immediately before and after marker unlink. Check retry with the marker present, final directory removal failure, and empty and nonempty markerless entries. Confirm that cleanup preserves markerless entries without recreating a marker. Follow the manual recovery procedure only for an identified entry under the original lock. |

Repeat package-wide removal, `autoremove`, full removal, `clean --release-rollback` and `purge` with protected and unprotected builds. Confirm exact dependency protection, the preserved lock inode and the unrelated sentinel. Keep the CPU and adapter checks above as a separate regression.

### Ubuntu ARM64 build failures and retest

The reported run covered 26 recipes. The logs confirmed three direct native-build blockers and an Android Repo installation prerequisite failure. Git stopped at its libcurl dependency. Midnight Commander, tmux and Vim stopped at ncurses. Repo stopped at its former keyring prerequisite before it could reach Git. LLVM 23.1.7 was still building when these logs were reported. Package results without explicit evidence remain unconfirmed.

Use a separate checkout at the reviewed revision and a disposable non-root store and cache. Run the checks below after the existing LLVM test has finished. Record the checkout revision, architecture, package build IDs and the first failing step if a retest fails.

```sh
kervlo doctor libcurl
kervlo doctor ncurses
kervlo doctor wget

kervlo install libcurl
kervlo install ncurses
kervlo install wget

kervlo install git
kervlo install tmux
kervlo install vim
kervlo install mc
```

Maintainer signature evidence for Repo 2.65 is now [recorded](#repo-265-maintainer-verification-record). Retest with the old environment variables unset.

```sh
(
    unset KERVLO_GPGV KERVLO_KEYRING
    kervlo doctor repo
    kervlo install repo
)
```

| Review | Pending native verification |
| --- | --- |
| R67 | On Ubuntu ARM64 and macOS, check that an unavailable Perl is diagnosed by `doctor libcurl` and that a safe Perl is visible in the worker PATH. Confirm manual rendering, verify the exact installed libcurl build, and check Git over HTTPS. |
| R68 | Confirm `sleep` is visible to configure and Make in the native worker. Rebuild wide ncurses and verify tmux, Vim and Midnight Commander with their selected features. Check another Autotools recipe using the shared worker tools. |
| R69 | Confirm Wget configure accepts its flags, leaves IRI/IDN and Metalink/GPGME disabled, and selects the managed OpenSSL, zlib and PCRE2. Verify HTTPS and regex operation. |
| R70 | The launcher signature and checksum verification are [recorded](#repo-265-maintainer-verification-record). Check Repo installation and version reporting with the old signature variables unset. Compare upstream client verification during initialization. In a disposable cache, confirm checksum mismatch rejection. Inspect old installation records with a historical signature and with a null value. |
| R71 | Inspect curl's compile commands for managed include paths through `CPPFLAGS`. Verify C/C++ headers, optimization, prefix maps and linker search roots. Continue adapter checks for CMake, Meson, Git and custom Make consumers, and record LLVM stage and nested build results separately. |
| R72 | Run `openssl version -a` and `openssl list -providers` using the exact OpenSSL installation, and exercise TLS with certificate and hostname verification against a test endpoint. Inspect `OPENSSLDIR`, `MODULESDIR` and engine locations and confirm resource lookup after scratch is gone. |
| R73 | Check tmux with its exact libevent build. Assess the private `event_rpcgen.py` separately by invoking it with a compatible Python on a test RPC definition and checking the generated sources. Confirm no public export or managed consumer needs a PATH-resolved Python for the helper. |

OpenSSL's configured certificate directory is a host path. Its engine and module directories derive from the final prefix, and the recipe selects `no-module`. The upstream build also embeds a compiler-flags string that can contain Kervlo's path-mapping input. The observed unclassified-string diagnostic can come from that build information. The specific binary occurrence and resource lookup need a native run. [OpenSSL install paths](https://github.com/openssl/openssl/blob/openssl-3.5.10/Configurations/unix-Makefile.tmpl), [embedded compiler flags](https://github.com/openssl/openssl/blob/openssl-3.5.10/util/mkbuildinf.pl).

Libevent installs `event_rpcgen.py` to generate C code for RPC definitions. The upstream helper uses `/usr/bin/env python` and is private to its prefix. The pinned tmux configure probes libevent libraries and headers. The managed recipe graph declares no consumer of the generator. Its PATH-dependent interpreter diagnostic remains visible for direct helper use. [Libevent install rule](https://github.com/libevent/libevent/blob/release-2.1.13-stable/Makefile.am), [RPC generator](https://github.com/libevent/libevent/blob/release-2.1.13-stable/event_rpcgen.py), [tmux configure](https://github.com/tmux/tmux/blob/3.8a/configure.ac).

### MC, tmux and Vim native retest

On Linux, the reported MC 4.8.33 build failed to generate `mc.hlp` because the worker lacked Perl. The pinned converter uses the configured `PERL_FOR_BUILD`. Perl and Python 3 used by optional extfs handlers are separate from the compiled program and the generated help. Keep the helpers installed and test the interpreter and tools needed by any handler you use. [MC help target](https://github.com/MidnightCommander/mc/blob/4.8.33/doc/hlp/Makefile.am), [converter template](https://github.com/MidnightCommander/mc/blob/4.8.33/src/man2hlp/man2hlp.in), [extfs scripts](https://github.com/MidnightCommander/mc/blob/4.8.33/src/vfs/extfs/helpers/Makefile.am).

The tmux 3.8a configure uses Autoconf's `AC_PROG_YACC` to select `bison -y`. The pinned grammar declares no Bison minimum beyond the yacc features it uses. Retest provisioned Linux and macOS Bison versions. The reported `objdump` probe was optional. Linux workers expose `readelf` and macOS artifact inspection uses native tools. [tmux configure](https://github.com/tmux/tmux/blob/3.8a/configure.ac), [tmux grammar](https://github.com/tmux/tmux/blob/3.8a/cmd-parse.y).

Vim's compiler receives the workspace prefix map. Before configure, the Vim profile checks the pinned `src/Makefile` rule for `auto/pathdef.c` and filters that exact word from `all_cflags` in the version display. Every regeneration uses this rule. An unexpected generator stops the build. Loader paths remain subject to the native binary audit.

Vim 9.2.1514 installs `share/vim/vim92/tools/demoserver.py` as an executable via `installtools`. The upstream script has an explicit Python 3 branch using `socketserver` and demonstrates Vim channels on localhost. Its original `/usr/bin/python` shebang triggered the reported artifact audit failure. The build pins that script to Vim's recorded Python executable. The upstream install rule also writes build-time paths into `efm_perl.pl` and `mve.awk`. The recipe replaces these exact paths with the selected host tools, keeping the original arguments and file modes before sealing and audit. [Demo source](https://github.com/vim/vim/blob/v9.2.1514/runtime/tools/demoserver.py), [Vim install rules](https://github.com/vim/vim/blob/v9.2.1514/src/Makefile).

In disposable non-root Linux and macOS environments, cover a Python 3-only host and a host with a different unversioned Python. Check aliases, custom `KERVLO_PYTHON`, Vim's embedded Python and Lua, the three installed shebangs, and rejection of missing absolute or temporary interpreters. Confirm that `doctor mc` and `doctor tmux` diagnose missing Perl or Bison before a new build. Rebuild MC and check its help viewer and SFTP. Rebuild tmux and check parser generation and Unicode support. Verify all three exact builds and check reuse. These native tests remain pending.

### libcurl, Vim and Wget remediation retest

The user reported libcurl's installed `curl-config:178` failing path inspection after staging. At the pinned curl 8.24.0 tag, line 178 emits the `--configure` report from Autoconf's `ac_configure_args`. Autoconf adds the initial compiler variables to that report, so Kervlo's file-prefix-map can disclose the work path. The log did not include the generated line text. The recipe removes only its exact mapping from compiler-variable values in that report and preserves the active build flags and shell quoting. The `--cflags` and `--libs` branches use separate package metadata and installed directories. Review of the `libcurl.pc` generation, libtool link inputs and installed scripts found no additional verified rewrite. The effective-path and loader audits still apply to every corresponding installed artifact. [curl-config template](https://github.com/curl/curl/blob/curl-8_24_0/curl-config.in), [curl configure source](https://github.com/curl/curl/blob/curl-8_24_0/configure.ac), [pkg-config template](https://github.com/curl/curl/blob/curl-8_24_0/libcurl.pc.in), [Autoconf argument capture](https://github.com/autotools-mirror/autoconf/blob/v2.72/lib/autoconf/general.m4).

Vim's `installtools` copies all 23 entries from the pinned `runtime/tools` directory to `share/vim/vim92/tools`. It assigns data modes and gives executable mode to the ten files with shebangs. These helpers are private to the runtime directory. `vimtutor` and the less macro are installed separately and use `/bin/sh`. The `vim` and `vimdiff` exports retain the compiled programs. [Vim tools inventory](https://github.com/vim/vim/tree/v9.2.1514/runtime/tools), [roles](https://github.com/vim/vim/blob/v9.2.1514/runtime/tools/README.txt), [install rules](https://github.com/vim/vim/blob/v9.2.1514/src/Makefile).

| Runtime tools | Role and interpreter treatment |
| --- | --- |
| `demoserver.py` | Channel example. The existing recipe normalization pins the selected Python 3. |
| `efm_perl.pl`, `mve.awk` | Quickfix filters. The recipe retains the existing normalization of upstream's worker-PATH Perl and awk substitutions to stable host paths. |
| `efm_filter.pl`, `pltags.pl`, `shtags.pl` | Quickfix filtering and tags generation. These keep their upstream `env perl` shebangs. |
| `ref`, `vimm`, `vimspell.sh` | Spelling/keyword lookup and a DEC terminal launcher. These keep `/bin/sh`; commands inside each script still depend on its runtime environment. |
| `vim132` | Legacy VT100 132-column launcher. Preserve upstream bytes, executable mode and `/bin/csh`. This is the only optional-interpreter declaration. [Pinned script](https://github.com/vim/vim/blob/v9.2.1514/runtime/tools/vim132). |
| Other thirteen entries | C examples and source, documentation, Vim scripts and a Windows command file. The Unix install rule leaves them as data files. |

Wget 1.25.0 generates `wget.pod` with the bundled Perl converter and renders `wget.1` with `pod2man` (Perl's `Pod::Man` utility). Upstream configure gates the man generation and installation targets on `pod2man`. The worker supplies both system prerequisites. The upstream rule can retry without `--utf8` on older implementations. The declared manual remains required at `share/man/man1/wget.1`; Info handling and compile features follow upstream. Missing manual errors name the full target. [Wget 1.25.0 documentation rules](https://fossies.org/linux/wget/doc/Makefile.am), [Perl pod2man](https://perldoc.perl.org/pod2man).

| Native follow-up | Checks in disposable non-root Linux and macOS environments |
| --- | --- |
| R84–R85 | Rebuild libcurl first. Record the actual `curl-config --configure`, `--cflags` and `--libs` output. Check retained flags and dependency prefixes, use pkg-config and the library after scratch removal, then retest Git HTTPS and Repo installation/client verification. The separate Repo maintainer signature evidence is [recorded](#repo-265-maintainer-verification-record). |
| R86–R91 | Build Vim with and without C Shell. Check warning scope, helper bytes and mode, Python 3 and Lua. Install and remove the optional interpreter between checks and confirm the same build ID. In isolation, verify dangling or unsafe interpreter rejection, required and optional scripts sharing a missing interpreter, schema 1–4 compatibility, reuse, activation, rollback and transitive verification. |
| R92–R95 | Check missing Perl and `pod2man` diagnostics before starting a Wget build. Verify the real man page, existing Info handling, HTTPS and regex features. Exercise missing export and forbidden-path diagnostics. |
| Prior native retests | Keep R74–R83 cases for MC help and SFTP, tmux parser and Unicode, and worker Python aliases. Keep the earlier loader, package, lifecycle and recovery cases above. |

These retests remain pending. In this earlier run Git and Repo were blocked by libcurl. The supplied logs do not establish successful builds on other architectures or completion of the earlier LLVM test.

### Git Rust and Python native retest

In a later Ubuntu ARM64 run of the 26-recipe catalog, the user reported failures for Git 2.56.1 and Repo 2.65. Both logs show exact libcurl reuse and a subsequent `cargo: not found` at Git's `target/release/libgitcore.a` build. Repo was blocked by its Git dependency. The test checkout SHA and individual success logs for the other packages were not provided.

Git 2.56.1 declares Rust 1.49.0 in its manifest and has an empty external crate dependency list. Kervlo validates Cargo and rustc against that minimum, their common release series and native target, and checks their installed sysroot and native standard-library archives. The declared minimum is a source compatibility bound. The native retest will establish actual toolchain behavior. Git's planned 3.0 transition makes Rust mandatory. Review source pins and any external crate requirements separately if a later Git version adds them. [Manifest](https://github.com/git/git/blob/v2.56.1/Cargo.toml), [Git 3.0 plans](https://github.com/git/git/blob/v2.56.1/Documentation/BreakingChanges.adoc).

The pinned Makefile builds `libgit.a` before Cargo constructs the Rust static archive and links both archives before its external link libraries. Kervlo supplies the managed zlib search directory to rustc and uses the selected native C compiler as its linker. The final Git link still gets its reviewed managed prefixes, flags and platform SDK defaults. The Cargo recipes use GNU Make's recursive-command prefix to preserve jobserver descriptors. They start Cargo at the filesystem root with an absolute manifest path and a fresh Cargo home. The pinned manifest stays in the scratch source tree, where Cargo places `target/release/libgitcore.a`. Cargo runs rustc from the workspace, so `build.rs` can continue to refer to the local archive. [Git Makefile](https://github.com/git/git/blob/v2.56.1/Makefile), [build.rs](https://github.com/git/git/blob/v2.56.1/build.rs), [Cargo working directory](https://github.com/rust-lang/cargo/blob/0.50.0/src/cargo/core/compiler/mod.rs), [Cargo configuration lookup](https://doc.rust-lang.org/cargo/reference/config.html#hierarchical-structure), [GNU Make jobserver](https://www.gnu.org/software/make/manual/html_node/POSIX-Jobserver.html).

The pinned install target puts generated scripts and internal helpers under `libexec/git-core`. The reviewed groups are listed below. [Git Makefile](https://github.com/git/git/blob/v2.56.1/Makefile), [Python generator](https://github.com/git/git/blob/v2.56.1/tools/generate-python.sh), [template rules](https://github.com/git/git/blob/v2.56.1/templates/Makefile).

| Helpers | Installed behavior |
| --- | --- |
| `git-p4` | Generated from the upstream Python 3-compatible script. Git uses the selected Python during the build. The recipe changes the checked staged script's interpreter to `/usr/bin/env python3` and preserves the rest of the file and mode. Python 3 on PATH and Perforce are needed for direct use. |
| `git-send-email`, `git-svn`, `git-cvsimport`, `git-cvsexportcommit`, `git-cvsserver`, `git-archimport` | Generated Perl helpers retain the recorded host Perl. Integration-specific modules and programs remain requirements of the relevant helper. |
| `git-filter-branch`, `git-mergetool`, `git-difftool--helper`, `git-web--browse`, `git-instaweb`, shell merge helpers, `git-quiltimport`, `git-request-pull`, `git-submodule` | Use system shell scripts with installed support files. `git-instaweb` can invoke the configured Perl and an external server. Browse and merge/diff tools depend on the user's selected programs. |
| Shell libraries, merge tool definitions and template hooks | Libraries and merge tool definitions are installed as data. Hook samples use stable shell or Perl paths and only run when enabled. The fsmonitor sample's Watchman dependency is optional. |
| `git-remote-http` and HTTPS aliases | Native helpers from the remote-curl link rule. They continue to use managed libcurl and the existing loader audit. |

The later logs also report an informational path in `libcurl.so.4.8.0`. Curl's version data publishes the configured CA bundle and CA directory as well as dependency versions. The TLS backend uses CA configuration for actual certificate lookup. These are separate from the shell metadata checked for R84. The logs lack the matched binary bytes, section and reference context, so the exact source and runtime role of the reported path remain undetermined. Keep the existing diagnostic and investigate it together with the R72 OpenSSL notice. [Curl version data](https://github.com/curl/curl/blob/curl-8_24_0/lib/version.c), [OpenSSL TLS backend](https://github.com/curl/curl/blob/curl-8_24_0/lib/vtls/openssl.c).

| Native follow-up | Checks in disposable non-root stores | Status |
| --- | --- | --- |
| R97–R99, R107 | Check `doctor git`, `doctor repo` and new-build preflight on Linux and macOS ARM64 and x86-64. Cover distro Rust, Homebrew Rust on both macOS architectures, active rustup, active mise and explicit selection. Try empty/invalid overrides, shim-only environments, a missing selected toolchain, mixed pairs, unsafe paths, old versions, target mismatch and missing standard libraries. Confirm no install or update occurs. | Pending |
| R100–R102 | Observe an offline build with user Cargo settings and caches present and a private worker HOME. Confirm the workspace archive, Make job budget, Rust-enabled binaries, native ABI and exact zlib/libcurl selection. Check actual provenance and repeat verification/reuse after removing Rust from the disposable environment. Exercise exact activation and rollback. | Pending |
| R103–R105 | Check Git HTTPS, manuals, Perl helpers and `git p4` in Python 3-only and mixed-Python environments. Test Perforce use separately. Confirm Git's normal operations without Perforce. | Pending |
| R106 and R72 | Capture the actual libcurl and OpenSSL string and binary section, distinguish build diagnostics from CA or loader inputs, and test certificate/resource lookup and HTTPS after the scratch trees are removed. | Pending |
| Downstream and prior checks | Install Repo, initialize and verify the client. The maintainer's signature evidence for Repo 2.65 is [recorded](#repo-265-maintainer-verification-record). Retain the earlier R01–R96 native cases. | Pending |

### Integrated Git and dev build retest

The latest user log reached Git's Cargo archive and then failed to link the HTTP helpers. Git's Makefile derives library search paths from `CURLDIR` but still queries `curl-config --libs` for `CURL_LDFLAGS` and `--vernum` for the IMAP branch. With the tool absent from the worker PATH, the HTTP helper links lacked the curl flags and reported undefined symbols. The recipe verifies the exact managed curl-config artifact and its version and shared linker output before Make. Both Make phases get the managed `CURL_CONFIG`, `CURLDIR` and verified `CURL_LDFLAGS`. The pinned include path still comes from `CURLDIR`. The user's log also reported fuzz on the Cargo patch; the updated hunk uses balanced context from the pinned Makefile. No subsequent native linkage, install, activation or no-fuzz result has been observed. [Git Makefile](https://github.com/git/git/blob/v2.56.1/Makefile#L1800-L1835), [curl-config template](https://github.com/curl/curl/blob/curl-8_24_0/curl-config.in#L134-L162).

On a disposable non-root host, use `kervlo doctor git`, `kervlo dev build git repo` and then `kervlo dev build` as applicable. Use the actual run HOME and `verify ... --diagnostics` for retained OpenSSL and libcurl builds. Document the checkout, platform, run ID and outputs.

| Scope | Pending native verification |
| --- | --- |
| Git and Repo | Check actual Rust selection, managed curl-config output and HTTP helper link, Cargo patch with no fuzz, activation, Git HTTPS, manuals, helpers and optional Python 3 git-p4. Install Repo and verify its client separately. Maintainer signature evidence for Repo 2.65 is [recorded](#repo-265-maintainer-verification-record). |
| Rust discovery | Cover system, Homebrew, activated rustup and mise and explicit real binary paths. Check unsafe group-writable ancestors, PATH shadowing, mismatched pairs and unresolved shims. Verify exact reuse without Rust. |
| Optional diagnostics | Compare default and requested scanning with the same build inputs. Check chunk boundaries, escaping and the report limit. Identify the actual OpenSSL/libcurl strings and check CA, provider, TLS and resource lookup after scratch cleanup. |
| Test execution and recovery | Cover catalog selection, dependencies and disabled recipes, independent run stores, a failed attempt followed by a successful dependency retry inside another install, activation failures, raw logs, write failures, source changes, Ctrl+C, SIGTERM and workers retaining output pipes. Confirm partial events and summaries reflect actual results. |

The implementation and static checks do not establish native build completion, runtime acceptance or merge readiness. Keep applicable earlier retests on Linux and macOS ARM64 and x86-64.

### CMake and dev build remediation retest

Run `kervlo dev build cmake` and optionally repeat with `--diagnostics` in a separate disposable run. Check bootstrap, configure, CMake, CTest and CPack publication and activation. On Linux, use `readelf -d` on the actual retained executables and check `NEEDED` for `libidn2.so.0` and other unexpected host libraries. Inspect configured OpenSSL paths and link commands, verify ordinary HTTP/HTTPS and TLS, and test the consumer path with `kervlo dev build zstd`.

Cover failed child creation, normal nonzero exit, provenance or source failure after an observed result, replaced Store/cache roots, active interruption and interruption during both summary publications. Confirm attempt counts, durations, report and console failure handling, and the source/execution fingerprint distinction. These cases, earlier Git and Repo tests and runtime acceptance remain pending.

### Wget UUID and LLVM toolchain retests

On a non-root disposable host with libuuid development files, run `kervlo dev build wget`. Check configure output, actual ELF `NEEDED` entries, HTTPS validation, FTP and ordinary download behaviors, manuals, and compressed and uncompressed WARC archives with valid record identifiers. On macOS inspect the actual SDK linkage and available UUID implementation. These runs remain pending.

On Linux, run `kervlo doctor llvm` and `kervlo dev build llvm`. Capture the selected GCC/G++ and check Stage 1, Stage 2/3 compiler identification and linking, and nested builtins, compiler-rt, libc++, libc++abi, libunwind and OpenMP. Use the actual published `clang++` to observe GCC selection and includes, then build and run a small host-libstdc++ program and repeat with the private libc++ helper. Check activation links, explicit GCC overrides, target-qualified and separate cross targets, and resource lookup. Include x86-64 with older complete and newer incomplete GCC, an incomplete selected pair, mismatched compilers and native ARM64. Follow the existing Apple SDK checks on macOS ARM64 and x86-64. Preserve the earlier LLVM, Wget and Repo acceptance as pending.

### LLVM target-object audit retest (R180–R187)

The reported three-stage build adds evidence for the previous GCC fix on one host. Publication and the full GCC, LLVM and platform acceptance matrix remain pending. In a disposable non-root environment, use `kervlo doctor llvm` and `kervlo dev build llvm` from the reviewed checkout. Record the revision, host, compiler selection, and each stage's outcome. Confirm Stage 3 publication, installed verification and activation, then require an overall `PASS` report. In the retained test HOME, verify the reported exact build with `kervlo verify llvm:BUILD-ID` and check activation and reuse. Repeat with `--diagnostics` where applicable to confirm it affects advisory output only.

From a successful Linux x86-64 run with i386 CRT generation, set `clang_bin` to the actual installed executable. Define `run`, `inspect` and `common` as in the [correction retest](#llvm-elf-audit-correction-retest-issue-5), then inspect the two private objects. Each status and stderr is recorded before the output is read.

```bash
resource_dir=$("$clang_bin" -print-resource-dir)
for name in clang_rt.crtbegin-i386.o clang_rt.crtend-i386.o; do
    if [ -f "$resource_dir/lib/linux/$name" ]; then
        inspect "$name" "$resource_dir/lib/linux/$name" "${common[@]}" -h -l -d -t
    else
        printf '%s: absent\n' "$name"
    fi
done
```

Each inspection must exit 0 with empty stderr. Expect ELF32, Intel 80386, little-endian `REL`, zero program headers and no dynamic section. An absent object leaves its acceptance unverified. In a disposable working directory, `-m32 -c` can separately verify 32-bit object generation. Linking and running a complete i386 program requires a separate supported multilib environment.

| Case | Expected result |
| --- | --- |
| Native x86-64 commands, shared libraries and CRT objects | Existing native audit, including actual loader, ABI and dependency inputs where applicable. |
| Both exact i386 CRT paths with valid objects | Same acceptance during mandatory staging and installed audits, with inventory checks and no public export. |
| Four exact i386 shared-runtime paths with valid DSOs | Same acceptance during staging and installed audit, exact reuse, dependency checks, activation and rollback. Inspect actual `DT_NEEDED`, `SONAME`, RPATH/RUNPATH and symbol version data. |
| Executable, PIE, wrong ELF type or malformed or truncated headers, sections or dynamic metadata | Reject. Valid CRTs have no program headers or dynamic section. Valid DSOs have both. |
| Wrong package, version, Linux ARM64, resource path or unapproved basename | Preserve native architecture verification. |
| Loader hook, unexpected interpreter, search path, target ABI name, exported alias, symlink or modified inventory | Reject. A native executable trying to use the i386 DSO as a provider fails native architecture verification. |
| Existing static archive, native ARM64 and macOS | Preserve current archive policy and platform-specific ELF and Mach-O verification. |

Keep the native C/C++ and host libstdc++ checks, private libc++, compiler-rt builtins and CRT, ASan and UBSan, CPU OpenMP, resource discovery, LLVM tools, LLD, Polly, Linux LLDB and activation-link verification. If another artifact fails, record its exact path, class, type, machine and dependency information. All retest cases for this change remain pending.

Before rerunning a costly build, check the previous run's package log for a publication message and use `HOME="$old_run/home" kervlo verify llvm` to check a published installation. A failing staging audit normally triggers scratch cleanup. An interrupted cleanup can leave evidence under the old run's managed staging directory. Kervlo has no command to verify or resume an unpublished staging image. Keep any such directory private and follow [locked scratch recovery](usage.md#recover-an-interrupted-installation-or-removal). An old build can still be verified by ID. Exact build reuse requires the same engine, recipe, dependencies, host inputs and prefix identity.

### LLVM install-tree and shared-runtime retest

On Linux x86-64, record the system-PATH GNU `readelf` version and whether its help lists `-wN` before rebuilding. If the failed run left the exact ASan DSO, set `runtime` to that existing file and use the following read-only inspection. It opens the file through an inherited file descriptor, as the audit does.

Use the capability commands and the `inspect` function from the [correction retest](#llvm-elf-audit-correction-retest-issue-5), which record each status and stderr before any output is parsed.

```bash
inspect asan "$runtime" "${common[@]}" -h -l -S -d -V -L --dyn-syms
```

Require exit 0 and empty stderr, including absence of `Unrecognized form: 0x23`. Confirm that ELF metadata, dynamic symbols and version tables are still shown when present. If the help does not list `-wN`, this is the compatibility-mode inspection the audit performs. If any warning appears in either mode, record the version, the help capabilities, the exact artifact and the output as a blocker. This probe isolates the host tool behavior. The complete audit also checks file identity, bounds, dependencies and inventory.

From the reviewed checkout on a disposable non-root native host, run `./bin/kervlo doctor llvm` and `./bin/kervlo dev build llvm --diagnostics`. Add `-j N --link-jobs N` with values appropriate for the host if needed. Save the run path printed by the CLI. Check `logs/llvm.log` for Stage 1 and Stage 2 bootstrap, the Stage 3 build and utility installation, and `summary.txt` for the LLVM and overall results. For failures, check the retained `diagnostics/llvm/metadata.json` and `diagnostics/llvm/audit.json` when present. Failure collection runs by default. The flag enables the advisory binary path scan.

In the full Linux x86-64 test, check both CRT objects and all four shared runtimes using the [target-object retest](#llvm-target-object-audit-retest-r180r187). For the shared runtimes, confirm clean mandatory inspection and check the symbol version records and their dependency names.

After publication, use the printed environment directory and reported build ID with `HOME="$run/home" ./bin/kervlo verify "llvm:$build_id"`. At that build's LLVM prefix, inspect `lib/cmake/llvm/LLVMConfig.cmake` and the installed CMake exports for temporary work and staging paths. Check that `LLVM_DEFAULT_EXTERNAL_LIT` resolves under the final prefix and record whether its target exists and is executable. A missing launcher remains a limitation for consumers relying on the default even if mandatory verification passes. Confirm that the installed native utilities have no public activation links and pass the existing interpreter, loader and integration audits. Publication, installed verification and the utility checks await a native run.

### LLVM ELF audit correction retest (Issue #5)

These cases cover the Scudo allowlist, the capability-based `readelf` policy and the bounded diagnostics from [Issue #5](https://github.com/wonmin82/kervlo/issues/5). They require a user run or separate authorization. Every case below is pending.

| Evidence | Status |
| --- | --- |
| Static implementation and checks | Recorded in the pull request |
| User report from the Binutils 2.38 host | Reported, not independently verified |
| Native verification of the corrected revision | Not run |
| Full LLVM and platform acceptance | Not established |

Work in a disposable directory with only read access to any retained artifact, and run the blocks in one Bash session. The `run` and `inspect` functions record the exit status, stdout and stderr before any output is parsed, so a pipeline cannot hide a `readelf` failure. `inspect` opens the artifact through an inherited descriptor, as the audit does.

```bash
run() {
    label=$1
    shift
    env PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=C "$@" >"$label.out" 2>"$label.err"
    rc=$?
    printf '%s: exit %s, stdout %s lines, stderr %s lines\n' "$label" "$rc" \
        "$(wc -l <"$label.out")" "$(wc -l <"$label.err")"
    return "$rc"
}
inspect() {
    label=$1 artifact=$2
    shift 2
    env PATH=/usr/bin:/bin:/usr/sbin:/sbin LC_ALL=C readelf "$@" /proc/self/fd/3 \
        3<"$artifact" >"$label.out" 2>"$label.err"
    rc=$?
    printf '%s: exit %s, stderr %s lines\n' "$label" "$rc" "$(wc -l <"$label.err")"
    return "$rc"
}
run version readelf --version && run help readelf --help && head -n 1 version.out &&
    if grep -q -e '--debug-dump=no-follow-links' -e '-wN' help.out; then common=(-W -wN); else common=(-W); fi &&
    printf 'common options: %s\n' "${common[*]}"
```

The chain stops if a query fails. Each query must exit 0 with empty stderr, and the first version line must begin with `GNU readelf`. Kervlo applies the same rule and fails on a query that writes to stderr. Compare the common options and the listed `--lint` and `--dyn-syms` with the `Native ELF inspection` block of `./bin/kervlo doctor llvm`. If an earlier run left the exact Scudo runtime, set `runtime` to that file and inspect it.

```bash
inspect scudo "$runtime" "${common[@]}" -h -l -S -d -V -L --dyn-syms &&
    test ! -s scudo.err &&
    grep -F 'Dynamic section at offset' scudo.out &&
    grep -F '(NEEDED)' scudo.out
```

The chain stops at the first failure. Each Scudo name must be in its six-name set. If the help lists `-wN` and a native x86-64 sanitizer runtime such as `libclang_rt.asan-x86_64.so` was retained, set `native` to it and compare both modes. Without `-wN` in the help, run only the first command, which is the compatibility-mode inspection.

```bash
inspect follow-links "$native" -W -h -l -d -V
inspect no-follow-links "$native" -W -wN -h -l -d -V
```

Record each status and stderr line count. The run that matches the audit's common options must exit 0 with empty stderr. A warning, an unexpected name or another failure is a blocker for review. Do not add a warning exception or approve a name from observation.

| Capability case | Expected result |
| --- | --- |
| Help lists `-wN` (expected for Binutils 2.37 or later) | `doctor` shows `-W -wN`. Every inspection uses it. |
| Help does not list `-wN`, for example Binutils 2.35 or 2.36 | `doctor` reports compatibility mode and `-W`. The build proceeds. An audit passes only with exit 0, empty stderr and complete metadata, and a DWARF warning fails it. No success on such a host has been observed. |
| Version line older than 2.37, but the help lists `-wN` (a backport) | Kervlo uses `-W -wN`, following the help, not the version. |
| Help lacks a required option, for example `--lint` before Binutils 2.35 | `doctor` reports the missing option. LLVM 23.1.7 on Linux x86-64 fails before its build. Packages without the LLVM target audit need only `-W`, `-h`, `-l`, `-d` and `-V`. |
| Version line not from GNU readelf, or a failed or unrecognized `--version` or `--help` | `doctor`, build prerequisites and audits fail with a capability error. Exercise this only in a disposable container or VM whose system `readelf` was replaced for the test. |
| Nonzero status or stderr during an audit | The audit fails with the artifact, tool, options, status and stderr lines. |
| Failed inspection | It is not repeated with other options. Static review covers this. A logging wrapper on the system PATH of a disposable container can count invocations natively. |

The reported failure occurred before publication, so no build exists to verify. Kervlo has no command to verify, resume or publish an unpublished staging image. Do not change sealed inventory, publish a failed image manually or bypass the audit. Keep retained staging data private and follow [locked scratch recovery](usage.md#recover-an-interrupted-installation-or-removal). The engine change gives later installs a new build ID, so the end-to-end case needs a full build. In a disposable non-root environment, run `./bin/kervlo doctor llvm` and `./bin/kervlo dev build llvm --diagnostics` from the reviewed checkout. Record the revision, platform, `readelf` version and help capabilities, run directory and summary.

`dev build llvm` runs `install llvm` in the run's isolated HOME after building the dependencies it needs. That single install covers the build, staging audit, publication, installed audit and activation, because LLVM has public exports. Exact reuse and rollback need separate commands against the same run HOME.

| Verification target | Evidence |
| --- | --- |
| LLVM build | `logs/llvm.log` stage output and the LLVM result in `summary.txt` |
| Staging audit | The same attempt. A failure reports the error in the log and keeps `diagnostics/llvm/audit.json`. |
| Publication | The published prefix and record, shown by `HOME="$run/home" ./bin/kervlo list` |
| Installed audit | The same attempt verifies the published build before activation. Repeat with `HOME="$run/home" ./bin/kervlo verify "llvm:$build_id"`. |
| Exact reuse | Not part of the dev build for LLVM itself. Run `HOME="$run/home" ./bin/kervlo install llvm` again and check for `reuse llvm 23.1.7 BUILD-ID`. Use the same checkout, selected Python (`KERVLO_PYTHON`) and `KERVLO_LLVM_EXTRA_TARGET` as the dev build, or the identity differs and Kervlo builds again. |
| Activation | `active profile` in `logs/llvm.log` and the active row in `list` |
| Rollback | Not part of the dev build. Run `deactivate llvm` and then `rollback llvm` with the same HOME, and check that the same build ID is active again. |

| ID | Case | Expected result |
| --- | --- | --- |
| A12 | Valid Scudo i386 runtime with or without `libm.so.6` and otherwise valid metadata | Accept in staging and installed audits, exact reuse, activation and rollback. |
| A13 | Scudo with an unlisted name such as `libunexpected.so.1` | Reject. The error lists the package and build, artifact and policy, the counts, then the unexpected names, duplicates, allowed names and actual names. |
| A13 | Repeated `DT_NEEDED` name, including an allowed one | Reject and list it as a duplicate, separate from unexpected names. |
| A13 | Minimal UBSan needing `libm.so.6` | Reject. Only ASan, standalone UBSan and Scudo allow it. |
| A13 | An i386 ELF outside the six exact paths, or the wrong package, version, platform or architecture | Reject through the native architecture check. |
| A13 | Wrong ELF class, machine or type, an executable, PIE or interpreter, or malformed or truncated headers and sections | Reject. |
| A13 | Invalid dynamic table, loader hook or flags, search path or `SONAME` | Reject. |
| A13 | Symbol version tables inconsistent with the dynamic tags, or a version requirement without a listed dependency | Reject. |
| A13 | Long unexpected, duplicate or actual lists | Every entry is checked. The report gives the counts first, then unexpected and duplicate details, at most 16 entries per list with the omitted count. The message stays within 3,584 characters. |
| A14 | Each of the six ELF audit inspections | Runs the selected `readelf` once in the C locale with `-W`, `-wN` when listed and its display options. The shared-runtime check passes `/proc/self/fd/N` through `pass_fds` and keeps its open flags and identity checks before and after inspection. |
| A14 | Repeated inspections in one process | The host tool checks run each time. The capability queries run once per checked file identity and again after it changes. |
| A14 | Capability cases above | As listed in the capability table. |
| A14 | `readelf` missing or not executable | Fail with a capability or launch error that names the tool. |
| A14 | Any stderr output, including `Unrecognized form: 0x23` or lint warnings | Fail with at most eight escaped lines and the total line count. |
| A14 | Missing header, program-header or dynamic display, or malformed version output | Fail. |
| A14 | A failed inspection or capability query | Not recorded in the header, `SONAME`, version or capability caches. |
| A15 | LLVM i386 CRT objects and shared runtimes | Existing acceptance and rejection rules. |
| A15 | Linux x86-64 and ARM64 executables, libraries and objects | Existing architecture, interpreter, provider, `SONAME`, RPATH/RUNPATH and version checks with clean inspection. Record any warning the stricter stderr policy exposes. |
| A15 | Host providers and Vim's host Python library | Clean inspection with the common options. |
| A15 | macOS Mach-O artifacts and commands | Unchanged `otool` and `lipo` inspection, with no `readelf` query. |
| A15 | Staging, verify, exact reuse, dependency verification, activation and rollback | Same mandatory audits. |
| A15 | Developer build failure diagnostics | `audit.json` keeps its `readelf` field, uses the common options with bounded output, and an ABI failure keeps the `i386_dependency_allowlist` rule. |

The follow-up review added these cases. Exercise path, permission and tool replacement cases only in a disposable container or VM, never on the user's host tools.

| ID | Case | Expected result |
| --- | --- | --- |
| R08-1 | Repeated use of the same trusted `readelf` in one process | The host tool checks run each time, and the capability result is reused. |
| R08-2 | The `readelf` file identity changes | The capabilities are queried again. |
| R08-3 | A parent directory becomes unsafe after the first query, for example group-writable outside the primary group | The next use fails the host tool check despite the cached result. |
| R08-4 | A symbolic link in the tool path changes owner or target | A failed host tool check rejects the tool. A safe new target is queried again. |
| R09-1 | Normal `--version` and `--help` queries | The capability check succeeds. |
| R09-2 | A query exits 0 but writes to stderr | The capability query fails, and compatibility mode is not selected. |
| R09-3 | Nonzero status, launch failure or a timeout after 20 seconds | The query fails with the tool, the query, the status or cause and bounded stderr. |
| R09-4 | A call after a failed query | The query runs again. The failure is not reused. |
| R09-5 | Valid help without `-wN` | Compatibility mode. |
| R09-6 | GCC preflight, Rust discovery, Perl and other host probes | Unchanged `probe()` behavior. Static review covers this. |
| R10-1 | Many unexpected names | Every name is checked. The counts precede at most 16 escaped details. |
| R10-2 | Many repeated names | The distinct repeated names and extra entries are counted, with bounded details showing each name's entry count. |
| R10-3 | A report over 3,584 characters | The counts remain, and the omission of later lines is stated. |
| R10-4 | Developer build classification | `audit.json` keeps the `i386_dependency_allowlist` rule. |

### Multi-package operations retest (Issue #7)

The unified multi-package operations of [Issue #7](https://github.com/wonmin82/kervlo/issues/7) received static review only. Native runtime acceptance needs separate authorization. Use a disposable non-root account or VM on native macOS and glibc Linux, ARM64 and x86-64, with its own HOME, store and cache, and keep personal installations out of it. Record the checkout revision, platform, commands, exit statuses and the relevant console report for each case. The operator contract is [multi-package operations](usage.md#multi-package-operations).

| Area | Pending native verification |
| --- | --- |
| Selectors and usage | Check exit 2 for the removed positional build-ID forms, a bare build ID, uppercase or truncated IDs, empty components, extra colons, `@` selectors, repeated targets, an option between targets and each rejected `--all`, name and exact combination. Confirm that no store or cache appears after a usage error. |
| Unified install and upgrade | Install several packages that share dependencies, such as `git vim tmux`, and check one plan with accurate identity, required, reusable and new counts, no duplicate dependency builds, deterministic order, sequential builds with the existing job settings and one profile switch. Compare build IDs with separate single-package installs at the same revision. Rerun to confirm exact reuse without reinstalling obsolete build-only tools, and a build-only tool that another new build needs. |
| Preflight and failure | Remove a prerequisite or external runtime needed only by a later pending build and confirm that no build starts. Force a later build failure and check that completed builds remain, the active profile is unchanged, the failed, blocked and not attempted builds and affected packages are reported, and a rerun reuses the completed builds. |
| Selection and empty stores | Check `install --all` roots, required private dependencies, disabled exclusions and prerequisite failures. Check `upgrade --all`, `deactivate --all` and `verify --all` on an absent store, a healthy empty store and an incomplete store, and confirm that the no-op cases create nothing. Confirm that an incomplete existing store is not repaired. |
| Public-to-private upgrade | With a disposable recipe change that removes a package's public exports, confirm that single, multiple and `--all` upgrades are rejected before any build or switch and that `install` still installs the private build while the old build stays active. |
| Profile changes | Activate several exact builds, deactivate several packages and all packages, and roll back several packages whose candidates come from different profiles. Check rejection of a missing candidate, a damaged or cyclic history and a candidate that fails verification. Interrupt or fail the switch before publication, after publication and after the link replacement, and check each reported outcome and the retained profile. |
| Removal | Remove several exact builds of one package and of a dependency chain in both input orders, with and without outside references and profile protection. Check `--dry-run` with and without `--yes` in every mode, the single confirmation, the unchanged prompt-free single exact removal, the lock inode and an execution failure report. |
| Verify and doctor | Verify mixed and overlapping selectors, a missing exact build next to a covering name, a damaged record in an unrelated package, a failed shared dependency and a missing host inspection tool. Run `doctor` for several packages with an invalid plan, a failed shared dependency and a missing tool, and compare with the full `doctor`. |
| Developer build compatibility | Run `kervlo dev build git repo` with a controlled failure and confirm the unchanged per-package install commands, diagnostics directory, metadata, checkpoints and reports. |
| Issue #7 review fixes R21–R33 | Make a later pending build's package directory unwritable or place it on another filesystem, remove write access from cache `work` or `downloads`, and confirm that no build starts and that each failed build is reported as preflight failed while common failures name no build (MT181–MT186). Fail the reuse verification of a shared runtime dependency and check the reused, affected and not analyzed reports (MT187–MT189). With a `readelf` that lacks only the LLVM target-object options, verify LLVM with independent packages (MT190, MT191). Damage a profile older than every rollback candidate (MT192). Fail scratch cleanup after a verified build with dev build evidence collection, fail it before verification without evidence collection, and compare the reported states (MT193, MT194). Stop verify with a common failure during selector resolution and during verification and compare the counts (MT195–MT197). Disable a public and a private recipe for `install --all` (MT198). Dry-run removals with missing targets and with a corrupt record (MT199, MT200). Fail the verification of a runtime dependency shared by two requested packages during reuse and check the reported failing build, affected and partly analyzed packages (MT201, MT202). Verify `A C B` where A depends on B with a common failure at C, once with B passing and once failing (MT203, MT204). Dry-run `remove git vim --all` and exact removals without a store, with and without `--yes`, and confirm that nothing is created (MT205). |

### Failure diagnostics retest

In an approved disposable non-root environment, run `kervlo dev build wget vim`, `kervlo dev build glib`, and `kervlo dev build llvm` as applicable. Cover both a build that passes and controlled failures of Autotools, nested CMake and Meson configure, plus a mandatory staging audit failure. Check Wget's source `config.log`, Vim's `src/auto/config.log` and the compiler/link probes inside it, separate LLVM stage and nested paths, Meson setup logs, and `audit.json` for the offending file. Check that the report and original failure code agree after scratch cleanup and that the files named in the summary still exist. Exercise an oversized log, inaccessible or unsafe file, an interrupted installation, diagnostic write failure and an early failure without configuration output. Confirm partial and unavailable evidence in the reports and continued dependency reuse after ordinary failures. Repeat with `--diagnostics` and run the complete catalog with `kervlo dev build`. These cases await native verification.

### Host private-group retest (R188–R199)

The initial GLib 2.90.2 dev build failed in dependency planning. GLib uses Meson as a build dependency, and Meson's `python` external runtime pins the selected CPython and its shared library. The old permission mask rejected a user-owned, regular `0775` mise Python 3.15.3 library whose GID matched the process's primary GID. Decision B introduced private-group proof. The user's follow-up reported `unsupported NSS configuration` from that policy's files-only requirement. The actual NSS provider configuration remains unconfirmed. R200–R208 supersede the private-group proof and retain the diagnostics and integrity work. [Earlier implementation and failure evidence](https://github.com/wonmin82/kervlo/issues/1#issuecomment-7671025698).

### Primary-group host permission retest (R200–R208)

In an approved non-root test environment, select the actual Python installation and keep the library's original `0775` mode. The command below illustrates the Linux mise layout. The [host permission guide](usage.md#host-tool-and-runtime-permissions) gives the corresponding macOS inspection command.

```bash
python_prefix="$HOME/.local/share/mise/installs/python/3.15.3"
export KERVLO_PYTHON="$python_prefix/bin/python3"
"$KERVLO_PYTHON" --version
stat -L -c 'Mode: %a Owner: %u Group: %g Type: %F' "$python_prefix/lib/libpython3.15.so.1.0"
id
kervlo doctor meson
kervlo doctor glib
kervlo dev build glib
```

Confirm that the owner's UID and the process's primary GID match the file, and compare its mode before and after the run. Check Meson's recorded executable, standard-library marker and shared-library fingerprints. Confirm GLib publication and verify the installation from the retained test HOME. Check `kervlo doctor vim`, `kervlo doctor repo` and `kervlo dev build vim repo` for Python embedding and launcher regressions. A retest with `0755` exercises the non-group-writable path.

| Case | Expected result |
| --- | --- |
| Root-owned `0755` host executable and user-owned `0644` or `0755` runtime | Existing acceptance, including required executable access. |
| User-owned `0775` parent and `0664` or `0775` file in the primary group on Linux or macOS | Accept with matching real and effective credentials and all remaining checks. Cover differing numeric UID and GID, macOS `staff` and shared primary groups, mise Python, Perl, GCC and Rust host inputs. |
| `files`, `files systemd` or LDAP/SSSD, an ACL, or a filesystem excluded by the earlier private-group policy | Eligibility follows the same file metadata and process credential checks. |
| Root-owned group-writable file or directory, user-owned group-writable path with a non-primary GID, or inconsistent credentials | Reject with the specific reason. A user-owned path without group write can still pass with a non-primary GID. |
| Other owner, other-write, disallowed special file mode bits, wrong type, unsafe symlink or ancestor, missing or non-executable tool | Reject with the relevant path or component and failure reason. |
| Group becomes shared after installation, or a recorded file/target fingerprint changes | Membership alone does not change this permission decision. A fingerprint mismatch still blocks verify, reuse, activation or rollback as applicable. |
| Group-writable managed Store/cache or system ABI provider, or invalid inventory | Existing rejection. Preserve native ELF/Mach-O checks, the LLVM CRT rule, dev build isolation and reference-protected removal. |

Native cases on Linux and macOS ARM64 and x86-64 remain pending. The previous LLVM and other native retests also remain pending.
