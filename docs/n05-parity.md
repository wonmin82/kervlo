# N05 catalog comparison

This is a static comparison with [the N01 baseline](n01-baseline.md) at `94a6654aeff01f17f97f8fc121115badf8df7c9b`. Its package links identify the original shell declarations and functions. The links below identify their TOML replacements. Each row covers macOS arm64 and x86_64 and glibc Linux arm64 and x86_64. No architecture overrides occur in the TOML. The only OS overlays are Cppcheck's wrapper and LLVM's exports and server option. Native tool selection still depends on the host.

For **every row**, the version, source URL, SHA-256, provenance, upstream URL and single-capture update expression match the original scalar values. See [source and signature evidence](packages.md) for the review behind those pins. No new downloads, signature checks or pin changes were part of conversion. The only extra archive belongs to Git. Both patches retain their versioned paths, contents and application before building with `patch -p1 -f`. Source and update values apply to all four targets.

## Reading the comparison

P is the logical final prefix, D the staging root and I the image D+P. J denotes the job budget. Each package starts from [the common expansion](n01-baseline.md#common-expansion). The [engine](../lib/engine.py) and [adapters](../lib/adapters.py) own the command vectors. TOML names the options, dependencies and supported operations. The table identifies where each former prepare, build or finish function's effects belong. A dash in the last column means every installed artifact remains private.

* Use a private HOME and TMPDIR, `LC_ALL=C`, `CONFIG_SITE=/dev/null` and a tools-only PATH. Use the recorded Python for both aliases. Keep `-O2`, the workspace prefix map, runtime include flags, and link and RPATH entries for P/lib and the exact runtime closure. Restrict pkg-config discovery to that closure, clear `PKG_CONFIG_PATH` and select managed pkgconf where declared, otherwise `/usr/bin/false`. No shared header or library exports.
* Autotools uses `./configure --prefix=P --libdir=P/lib` plus the row's settings, followed by GNU Make. Make uses `-j J` for build and `DESTDIR=D install` for installation unless specified. Adapter and explicit host requirements for the same provider count once.
* CMake uses verified managed CMake, `-S` source, `-B` build directory, explicit Unix Makefiles with host GNU Make or Ninja with managed Ninja, Release, P and lib, exact compiler and binutils paths, runtime prefixes and RPATH. Preserve registry, environment, external-prefix and FetchContent restrictions. Apply the selected Apple SDK and native architecture on macOS. Use `--build` with `--parallel J`, then `--install` with DESTDIR for the final stage.
* The freeze authorizes declarative grouping and explicit tool resolution (§§3–5). CMake cache arguments may move together by purpose. Autotools groups switches with the same key, moving libffi's static disable, Wget's included regex, gettext's ACL disable, libcurl's LDAP and manual disables, and MC's search engine next to their peers. Each switch still occurs once with the same value. No provider or feature change is intended. Actual configure detection, link lines and installed behavior await native verification. The macOS LLDB addition follows D46–D52.

## A · Common builds

| Package | Original → registered operation | Effective inputs and installed result | Public exports |
|---|---|---|---|
| [expat](../packages/expat.toml) 2.11.0 | CMake → CMake | Managed CMake. Shared Expat on, tools, tests, examples and docs off. | — |
| [libevent](../packages/libevent.toml) 2.1.13-stable | Autotools → Autotools | Keep upstream shared output with OpenSSL, libevent regress and samples disabled. | — |
| [libffi](../packages/libffi.toml) 3.8.3 | Autotools → Autotools | Enable shared, disable docs and static. | — |
| [pcre2](../packages/pcre2.toml) 10.49 | Autotools → Autotools | JIT and shared on. Disable pcre2grep zlib and bzip2, pcre2test readline and libedit. Keep libpcre2-8 for consumers. | — |
| [pkgconf](../packages/pkgconf.toml) 3.0.11 | Autotools → Autotools | Static only. P/bin/pkgconf supplies the build tool for direct consumers. | — |
| [tmux](../packages/tmux.toml) 3.8a | Autotools → Autotools | GNU Bison and managed pkgconf. Select libevent, static wide ncurses and utf8proc. Enable utf8proc, disable utempter, systemd, cgroups, jemalloc and sixel. | tmux and tmux.1 |
| [utf8proc](../packages/utf8proc.toml) 2.12.0 | CMake → CMake | Managed CMake. Shared library on, UTF8PROC_ENABLE_TESTING off. | — |

Build-first traversal for tmux gives pkgconf → libevent → ncurses → openssl → cmake → utf8proc → tmux. Check the actual wide archive and headers against the resolved ncurses installation during N07.

## B · Dependency paths, directories and flag scope

| Package | Original → registered operation | Effective inputs and installed result | Public exports |
|---|---|---|---|
| [libssh2](../packages/libssh2.toml) 1.11.1 | prepare → Autotools | Managed pkgconf. OpenSSL crypto, exact direct OpenSSL and zlib roots through libssl-prefix and libz-prefix, separate flag-only libz, examples-build off. | — |
| [wget](../packages/wget.toml) 1.25.0 | prepare → Autotools | Host Perl and pod2man, managed pkgconf. Select OpenSSL via ssl and libssl-prefix. As before, supply exact zlib and PCRE2 via runtime compiler, linker and pkg-config paths. Included regex, WARC with upstream UUID handling, no libpsl, Metalink, libuuid, IRI or NLS. | wget and wget.1 |
| [zstd](../packages/zstd.toml) 1.6.0 | custom build → CMake | Managed CMake with GNU Make, source subdirectory build/cmake. Static PIC on, shared, programs and tests off. | — |
| [glib](../packages/glib.toml) 2.90.2 | custom build → Meson/Ninja | Managed Meson, NINJA and pkgconf with pcre2, libffi, zlib and gettext. Setup with lib, nofallback, release and shared. Tests and documentation false, NLS, man-pages, introspection, SELinux, libmount, libelf, dtrace, systemtap and sysprof disabled. Compile with -j J, install with --no-rebuild and --destdir=D. | — |
| [ncurses](../packages/ncurses.toml) 6.6 | prepare → Autotools ncurses | Managed pkgconf. Add -fPIC to CFLAGS throughout. Enable widec, pc-files and normal archive. Exclude shared, debug, Ada, C++ binding, tests, manuals and DB installation. Generate the three paths below. | — |
| [zlib](../packages/zlib.toml) 1.4 | custom build → Autotools zlib | GNU Make. Use nonstandard --static with P and P/lib. Append -fPIC to CFLAGS only for configure. | — |
| [gettext](../packages/gettext.toml) 1.0 | custom build → Autotools | Configure the source root without Java, C#, Emacs or ACL. Use GNU Make -C gettext-runtime for both operations, including installation of the private runtime tool. | — |

The ncurses profile emits three separate arguments. The .pc location refers to the final installation, independent of D. The system supplies the database.

```text
--with-pkg-config-libdir=P/lib/pkgconfig
--with-default-terminfo-dir=/usr/share/terminfo
--with-terminfo-dirs=/usr/share/terminfo:/lib/terminfo:/etc/terminfo
```

## C · Bootstrap, launchers and platform settings

| Package | Original → registered operation | Effective inputs and installed result | Public exports |
|---|---|---|---|
| [cppcheck](../packages/cppcheck.toml) 2.23.0 | prepare → CMake cppcheck | Managed CMake, rules, CLI and bundled TinyXML2 on, GUI, tests and manpage off. Add recorded Python, exact pcre2/include and lib/libpcre2-8.so on Linux or .dylib on macOS. | cppcheck, with a macOS activation wrapper invoking the installed path |
| [meson](../packages/meson.toml) 1.12.1 | custom build → files python-app | Copy meson.py and mesonbuild recursively into I/share/meson. Private bin/meson mode 0755 uses recorded Python with -E -s -B and P/share/meson/meson.py. External minimum 3.10 remains distinct from engine 3.11. No compiler. | — |
| [repo](../packages/repo.toml) 2.65 | script build → files python-launcher | Install the single file as I/libexec/android-repo/repo mode 0644 without extraction or compilation. The 0755 launcher prepends the exact Git bin directory to PATH and uses recorded external Python -E -s with the installed script and caller arguments. | repo |
| [lua](../packages/lua.toml) 5.5.1 | custom build → Make lua | GNU Make target macosx or linux. Pass CC, AR with rcu, RANLIB, MYLDFLAGS and MYCFLAGS with PIC and the quoted macros below. Install with INSTALL_TOP=I. | — |
| [openssl](../packages/openssl.toml) 3.5.10 | custom build → Make openssl | Host Perl ./Configure with the target and one --openssldir argument below, --prefix=P, --libdir=lib, no-shared, no-module, no-tests and -fPIC. GNU Make, then DESTDIR=D install_sw. | — |
| [ninja](../packages/ninja.toml) 1.13.2 | bootstrap build → ninja-bootstrap | [bootstrap-jobs.patch](../patches/ninja/1.13.2/bootstrap-jobs.patch) passes -j J to the self-rebuild. Recorded Python runs configure.py --bootstrap with --with-python set to that interpreter. Install I/bin/ninja mode 0755. | ninja |
| [cmake](../packages/cmake.toml) 4.5.1 | bootstrap build → cmake-bootstrap | ./bootstrap --prefix=P --parallel=J -- with Release, tests and curses dialog off, exact static OpenSSL root, CA fallback, Libidn2 discovery blocked and restricted searches. GNU Make follows. Linux retains bundled curl, macOS the system choice. Managed libcurl here would cycle through zstd. | cmake, ctest, cpack |

The Lua API version is 5.5. Preserve the inner string literals and both semicolon-separated Lua paths in one MYCFLAGS argument.

```text
-DLUA_PATH_DEFAULT='"P/share/lua/5.5/?.lua;P/share/lua/5.5/?/init.lua"'
-DLUA_CPATH_DEFAULT='"P/lib/lua/5.5/?.so"'
```

| Platform | Perl Configure target | Configuration directory |
|---|---|---|
| macOS arm64 | darwin64-arm64-cc | /etc/ssl |
| macOS x86_64 | darwin64-x86_64-cc | /etc/ssl |
| Linux arm64 | linux-aarch64 | /etc/pki/tls if a directory, otherwise /etc/ssl |
| Linux x86_64 | linux-x86_64 | /etc/pki/tls if a directory, otherwise /etc/ssl |

Linux moves selection from the original worker into identification. Static planning describes the rule only. The recorded host input supplies the argument and a changed selection must stop the build. macOS has no conditional identity input.

## D · Preparation and finishing operations

| Package | Original → registered operation | Effective inputs and installed result | Public exports |
|---|---|---|---|
| [libcurl](../packages/libcurl.toml) 8.24.0 | prepare and finish → Autotools libcurl | Host Perl and managed pkgconf. Remove only the repeated CPPFLAGS suffix from CFLAGS and CXXFLAGS. Set exact OpenSSL, zlib and zstd roots. Enable shared, disable static, LDAP, LDAPS and manual. Exclude libpsl, libidn2, brotli, libssh, libssh2, nghttp2, nghttp3, ngtcp2 and gssapi. Clean the work map only in the verified curl-config --configure report. | — |
| [git](../packages/git.toml) 2.56.1 | prepare and finish → Make git | Managed pkgconf, libcurl, expat, zlib, pcre2 and openssl. Same host and external Perl ≥5.26.0. Paired native Cargo and rustc, [cargo-worker.patch](../patches/git/2.56.1/cargo-worker.patch), offline Cargo and zlib RUSTFLAGS. See checks below. | git, git-upload-pack, git-receive-pack, git-shell and seven manuals |
| [mc](../packages/mc.toml) 4.8.33 | prepare and finish → Autotools mc | Managed pkgconf, glib, ncurses and libssh2. ncursesw screen, GLib search and SFTP, no X, gpm-mouse, undelfs or NLS. PERL_FOR_BUILD uses host Perl, helper PERL and PYTHON use /usr/bin/env perl and python3. Copy libexec/mc/mc-wrapper.sh to I/share/kervlo/kervlo-mc-wrapper-path mode 0644. | mc, mcedit, mcview, their three manuals and the helper |
| [vim](../packages/vim.toml) 9.2.1514 | prepare and finish → Autotools vim | Host Perl, managed pkgconf, ncursesw and Lua. Huge, multibyte, cscope, Lua, fail-if-missing and dynamic Python 3. No X, GUI, NLS, SELinux, Smack, Ruby, Tcl or Perl embedding. Set local-dir=P, Lua prefix, Python command and config dir, mac-arch=current on macOS only. See shebang checks below. | vim, vimdiff and both manuals |

The full build-first order for Repo is pkgconf → openssl → zlib → cmake → zstd → libcurl → expat → pcre2 → git → repo. Check these boundaries in order.

1. Require the independent installed libcurl reporting script, the expected single report branch and shape, then a verified executable for Git. Git requires successful queries returning exactly `081800` for --vernum and `-L<libcurl-prefix>/lib -lcurl` for --libs. Preserve CURLDIR, CURL_CONFIG and CURL_LDFLAGS.
2. Keep prefix, CC, AR, CFLAGS, CPPFLAGS, LDFLAGS, PERL_PATH, PYTHON_PATH, EXPATDIR, ZLIB_PATH, LIBPCREDIR, OPENSSLDIR and PKG_CONFIG on both Git Make invocations. Keep USE_LIBPCRE2, NO_GETTEXT, NO_TCLTK and both hardlink exclusions. The patch forwards the jobserver and selects the explicit Cargo manifest from /. Supply `-Lnative=<zlib-prefix>/lib -Clinker=cc` to rustc.
3. Check the executable git-p4 shebang before replacing the recorded interpreter with /usr/bin/env python3. Retain the suffix and body. Install the seven declared paths mode 0644 from git-manpages-2.56.1.tar.xz, SHA-256 `6ea093f15745a9ac85fe1b1d4fe488413d54e68d0fcb10bab62f047f362cf6de`.
4. The [existing Repo maintainer record](packages.md#repo-265-maintainer-verification-record) covers the launcher SHA-256 `1211b57b57e4122a9c546295a59b37d24068f1164d0e87bef096d5323c413e4f`. Regular installation checks that digest. Separately, repo/client requires actual successful verification of the pinned tag in an isolated keyring and equality of its peeled commit, expected commit and final checkout. Missing authorized prerequisites mean UNAVAILABLE. Skipped verification or an earlier signed tag means FAIL.

Vim adds the ncursesw include to CPPFLAGS and binds vi_cv_path_plain_lua and vi_cv_dll_name_python3 to the managed Lua command and the recorded Python shared library. Verify the original interpreter before rewriting demoserver.py, efm_perl.pl and mve.awk under share/vim/vim92/tools to the selected Python, Perl and awk. Only share/vim/vim92/tools/vim132 allows optional /bin/csh. Reject unexpected links or file types during postprocessing.

## E · LLVM

| Package | Original → registered operation | Effective inputs and installed result | Public exports |
|---|---|---|---|
| [llvm](../packages/llvm.toml) 23.1.7 | custom build → CMake/Ninja llvm-bootstrap | Managed CMake and Ninja, exact zlib and zstd. Source llvm. Minimal Clang, LLD and compiler-rt in stage 1. Previous private Clang and host linker for stages 2 and 3. Full projects and runtimes in TOML order, assertions, tests, examples, benchmarks and LTO off. Only stage 3 installs utilities and publishes. | 27 common names ending in lldb, Linux adds lldb-server, both append kervlo-clang-libc++ last |

See [N02](n02-evidence.md) for the complete stage, output and audit comparison. Preserve native X86 or AArch64 plus the optional extra target, separate compile and link pools and LLVM-only serial nested default. Keep Linux GCC driver configuration, including the x86-64 alias, and the host ABI. Keep private libc++ opt-in, CPU OpenMP and resource headers. Full stages disable SWIG, Python and Lua in LLDB. macOS adds LLDB with the system debugserver option on, giving 28 exports and no packaged server export. Linux keeps 29 exports. Neither a preflight check nor a version query demonstrates debugging.

## Declaration and test accounting

The four applications of each row give 104 effective declarations. Each environment has 10 public roots, 16 private packages, 17 direct build-only edges, 30 direct runtime edges and two patches. Meson's build acceptance case alone requests test-only Ninja. It contributes no ordinary edge. The case IDs, levels, probe names and fixture names in the linked recipes match [§9.3](https://github.com/wonmin82/kervlo/issues/9#issuecomment-8127432127) and the [registered outcomes](../lib/test_contracts.py).

| Review group | Packages | Functional | Additional acceptance |
|---|---:|---:|---:|
| A | 7 | 7 | 7 |
| B | 7 | 7 | 9 |
| C | 7 | 7 | 8 |
| D | 4 | 4 | 8 |
| E | 1 | 2 | 6 |
| Total per target | 26 | 27 | 38 |

On **each** of macOS arm64, macOS x86_64, glibc Linux arm64 and glibc Linux x86_64, all 65 planned cases are NOT_RUN. The 260 planned cases include no observed passes or failures. Isolated and native verification remain separate handoffs. Keep the following §9.4 conditions within their original case counts.

* Require trusted-chain success and rejection for the correct trust reason for Wget and OpenSSL TLS. Git SSH requires a dedicated account or VM, pinned server identity and successful tree comparison plus a verified key-mismatch rejection. A timeout never establishes the rejection cause.
* Check a real message locale for translations, UTF-8 and system terminfo for terminal operations, and dedicated tmux sockets with room for the terminator. Confirm cleanup while an independent session survives. Missing authorized equipment means UNAVAILABLE. Wrong results after successful preparation mean FAIL.
* Require exact zero exit and newline-terminated output for both compression round trips and LLVM C compilation. The second functional LLVM case checks host C++. Private C++, all three OpenMP drivers in one case, tools, runtimes and both LLDB sessions require acceptance. Check host startup inputs separately from native Linux CRT, macOS SDK and linker, and actual ASan and UBSan instrumentation and providers. Keep launch and attach separate and identify the real server in each.
