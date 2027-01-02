# Use and operate Kervlo

## Host prerequisites

| Scope | Requirements |
| --- | --- |
| Core | Bash 3.2+, Python 3 (3.11 or newer) with the standard library, and curl for source downloads or upstream version checks |
| Native build adapters | Native Apple Clang and an Apple SDK on macOS, or GCC/G++ and glibc development files on Linux. Selected adapters use GNU Make, the host linker and basic Unix tools including `dd`, `id`, `sleep` and `whoami`, or exact managed CMake, Ninja and Meson builds. The Linux worker includes GNU `readelf`. |
| Native artifact inspection | `otool` and `lipo` on macOS, or GNU `readelf` with the [required inspection options](#loader-policy) and glibc on Linux |
| Selected packages | Perl for libcurl, Git, Midnight Commander, OpenSSL, Vim and Wget, `pod2man` for Wget, GNU Bison for tmux, Python 3.10+ for Meson and GLib consumers, and Python development files for Vim. A recipe with patches requires `patch`. |
| External runtime tools | The selected native CPython for Meson and Android Repo, a shared CPython ABI for Vim, and system Perl 5.26+ with required core modules for Git helpers |

Use ARM64 tools in an ARM64 shell on Apple Silicon. Kervlo targets native macOS and glibc Linux on ARM64 and x86-64. It rejects Rosetta and non-native compiler targets. Read-only listing and update checks do not probe compilers or SDKs. Planning a native build still identifies the native compiler and SDK for exact reuse. The build-tool prerequisites are checked only for planned builds that need to run.

The CLI requires Python 3.11+ even for `shellenv`. Both the launcher and direct dev build children check the version before loading the engine. On an older system, use a prepared interpreter with an absolute path, for example `KERVLO_PYTHON=/opt/python/bin/python3.11 bin/kervlo --help`. Kervlo installs no interpreter and edits no shell configuration. Changing the selected path or version can change Build IDs. Keep existing installations with their original checkout and interpreter. See [N03 evidence](n03-evidence.md) for integration status and the separate parser requirements for deployment.

See [setup and recovery](#setup-and-recovery) to register a persistent interpreter for the first shell call. The host's unversioned `python` has no role in that selection. In the isolated worker, `python` and `python3` both name the selected interpreter, including through `/usr/bin/env`. These aliases exist only during the build. Python 2 is unsupported. Recipes with a persistent Python reference require native CPython 3.9 or later, with any higher recipe minimum listed above. The executable path must be stable and use only ASCII letters, digits, slashes, dots, underscores, plus or hyphen. The resolved interpreter, its runtime files and both paths' ancestors follow the [host permission rules](#host-tool-and-runtime-permissions).

Python from Homebrew, mise, Python.org or another provider is eligible when its actual paths, ownership, permissions, version and ABI meet these conditions. Pick a compatible installation when a diagnostic identifies an unsafe path. Kervlo leaves host Python paths, ownership and permissions under your control. Vim also needs a compatible native shared Python library, development headers, config Makefile and matching standard library. It records the host development installation and uses the exact shared library at runtime.

On Linux, `kervlo doctor vim` checks the selected Python's configuration Makefile in `LIBPL` separately from the shared library in `LIBDIR`. These directories can differ, including with mise and multiarch installations. Kervlo checks the ELF architecture, shared object type and any recorded SONAME. Vim's configure step links its test program with the same absolute library path used for dynamic loading. No global linker flags or extra symlinks are needed.

### Host tool and runtime permissions

The engine requires regular host tool and runtime files owned by root or the current user, with executable access where needed. It rejects set-ID and sticky bits on these files and other-write permissions on files and directories. It checks the type, ownership and write permissions of path ancestors and the ownership of followed symlinks.

On Linux and macOS, a group-writable host file or directory must belong to the current ordinary user and the process's primary group. The real and effective user IDs must agree, and so must the real and effective group IDs. The UID and GID can differ numerically. Group write on root-owned paths or paths belonging to a different group is rejected, even if that group is one of the user's supplementary groups.

Treat the primary group's members as trusted for these host inputs. A shared group such as `staff` can qualify on macOS when it is the process's primary group. Group membership, NSS configuration, ACLs and filesystem types are outside this check. Other group members or principals with access through ACLs or filesystem-specific permissions may be able to change the host files. Kervlo leaves host permissions and account configuration under the operator's control. [Python credential APIs](https://docs.python.org/3.9/library/os.html#os.getgid) · [POSIX ACL semantics on Linux](https://man7.org/linux/man-pages/man5/acl.5.html)

Kervlo rechecks applicable path permissions and recorded external runtime fingerprints during use. A group membership change alone leaves this permission decision unchanged. File ownership, group, mode or fingerprint changes can still affect verification. Host ABI providers, the Store and cache, profiles, staging, metadata, markers and locks keep their strict checks. Removal relies on the Store's inventory and reference protections.

Set `file` to the tool, runtime file or parent identified by the diagnostic. Compare its octal mode, owner UID and GID with the process IDs. On Linux, run the following commands.

```bash
stat -L -c 'Mode: %a Owner: %u Group: %g Type: %F' "$file"
id
```

On macOS, use the BSD `stat` format. [Apple stat manual](https://github.com/apple-oss-distributions/file_cmds/blob/main/stat/stat.1)

```bash
stat -L -f 'Mode: %OLp Owner: %u Group: %g Type: %HT' "$file"
id
```

Kervlo installs Android Repo using the pinned launcher checksum, the selected host Python and exact managed Git. The [maintainer release procedure](packages.md#verify-the-android-repo-release-pin) covers OpenPGP evidence for the pin. Repo's own commands, such as `repo init`, may require GnuPG for upstream client release verification. See the [AOSP requirements](https://source.android.com/docs/setup/start/requirements).

`doctor` reports core, native adapter, package-specific build and external runtime prerequisites across enabled recipes. Disabled recipes are listed separately. `doctor NAME [NAME ...]` reads only the named recipes and their dependency graphs, as described in [Doctor for several packages](#doctor-for-several-packages). Both forms return 1 on a missing in-scope prerequisite or an invalid dependency graph. A named disabled or unknown recipe also returns 1. An unrelated package's prerequisites do not affect build planning. Both forms probe installed host tools, take no store lock and leave the store and cache untouched. A missing tool that a recipe, its adapter or its patches declare fails that build's preflight with the package and prerequisite in the diagnostic. A missing tool that every build of that kind needs fails the whole preflight as a common failure. Exact build reuse uses the existing record and checks runtime prerequisites.

`HOME` must be an owned canonical absolute directory other than `/` using only ASCII letters, digits, slashes, dots, underscores, plus or hyphen. Symlink aliases, spaces and Unicode paths are unsupported.

## CLI

### Setup and recovery

Run from a stable, trusted checkout as an ordinary user. You can also run the absolute checkout launcher from any directory. To check the default and install or restore the official CLI link, run `./bin/kervlo setup`. For unattended registration, substitute your trusted executable in this one-time example. Stop on any failure. A conflict can leave someone else's file at the official location.

```sh
kervlo_setup() {
    ./bin/kervlo setup --python /opt/python/bin/python3.13 || return "$?"
    if ! _kervlo_env=$("$HOME/.local/bin/kervlo" shellenv zsh); then
        unset _kervlo_env
        printf '%s\n' 'Kervlo environment generation failed' >&2
        return 1
    fi
    if ! eval "$_kervlo_env"; then
        unset _kervlo_env
        printf '%s\n' 'Kervlo environment evaluation failed' >&2
        return 2
    fi
    unset _kervlo_env
}
kervlo_setup
```

The function preserves the setup exit status. After setup succeeds it reports generation and evaluation failures separately. Keep this installation step out of startup files. For later shells use only the [shell environment](#shell-environment) examples after verifying the link.

Replace `install-cli` in existing scripts with `setup`. There is no alias. The old command gives a usage error (2) if the engine starts. A launcher failure takes precedence. Use `setup -h` or `setup --help` alone for help without Python, discovery or changes. Top-level help still needs Python.

**Ordinary commands** start at most one interpreter through either launcher path. The first nonempty source wins.

1. `KERVLO_PYTHON` must name an executable regular file by absolute path. An invalid override stops startup. Run `unset KERVLO_PYTHON` to test the persistent default.
2. `$HOME/.config/kervlo/python` contains a single literal executable path. An unsafe file or a broken selection stops startup. The launcher ignores XDG and project configuration.
3. With no setting, `python3` comes from `/usr/bin:/bin:/usr/sbin:/sbin`. An empty, relative, root or non-directory HOME supplies no setting. Commands requiring a valid HOME still enforce it.

The first shell call needs neither an override nor inherited active paths. An export made later in startup cannot repair that call. Automatic integrations may skip a call or suppress stderr. If the official link is trusted, run `"$HOME/.local/bin/kervlo" shellenv zsh` directly to inspect diagnostics. For a missing or unsuitable interpreter, use `"$HOME/.local/bin/kervlo" setup` or append `--python PATH` for unattended selection. If the link is missing or conflicts, inspect and preserve the destination first. Return to the original checkout and use `./bin/kervlo setup` there. Apply only successful output. See [Shell environment](#shell-environment) for the public paths and retry rules.

**Selection** is independent of the override. Setup warns when an inherited override differs and leaves it alone. A healthy saved or system default needs no new setting. If the default is missing, ineligible or fails its isolated startup check, plain setup prompts only when stdin and stderr are terminals. Otherwise it exits 1 with explicit registration guidance. The menu lists standard locations first, then additional absolute caller PATH directories, without launching new candidates. Enter selects the first standard entry only. Choose a number or type an absolute path for other entries, including paths outside the list. Choose `q` or send EOF to cancel. A failed selection can be retried unless a path changed. An explicit option tries only that interpreter, even if it matches the system default.

Choose a trusted, stable Python 3.11+ in the 3.x series. Kervlo installs no Python. Use a real installation outside virtual environments and dynamic shims. A different capitalization of `shims` or `.venv/bin` is also rejected when it names the same entries. Ordinary executable symlinks are supported under the [host permission rules](#host-tool-and-runtime-permissions). The selected path and actual `sys.executable` must identify the same file. Use only ASCII letters, digits and `/._+-`, with no dot or parent components. Neither path may contain `@`. A public symlink may traverse an intermediate path containing `@`. The saved spelling matters even for aliases of one file. Removing the directory from PATH is safe if that absolute path remains available.

**Files and recovery** follow these rules.

- Keep HOME canonical and owned. Use real, owned directories, with no group or other write or special bits on `~/.config`, mode 0700 on `~/.config/kervlo` and a readable single-link regular file at mode 0600 for `python`. The path is at most 4,095 bytes with one optional final LF. Setup writes one LF. Never add quotes, comments, variable references or extra lines.
- A setting read that times out or changes during inspection stops startup. Inspect the setting before retrying. Setup also stops when a watched path changes identity, ownership or mode, or a virtual environment marker appears. Adding an unrelated sibling file does not change directory identity.
- Inspect and preserve an unsafe setting or conflicting CLI destination before repairing it manually. Even explicit registration cannot bypass these checks. To remove a registration, move the checked file to a safe unused backup location. Run plain setup to use the system default or register a replacement. To restore a previous selection, register its original path again.
- The official link must be owned and point literally to this checkout's absolute `bin/kervlo`. To retire it, inspect and remove only that link yourself. For a moved checkout, preserve the old link separately before running setup from the new location.
- Setup takes a nonblocking HOME directory lock only for changes. It saves the setting before creating a missing link. A failure or interruption may leave part of the work applied. Preserve it and retry `./bin/kervlo setup` from the checkout. A public path error leaves applied changes intact. Inspect the profile separately. Rechecks reduce races but cannot eliminate changes between checks, handoff and use.
- Help, success and unchanged state return 0. Cancellation, selection required, conflicts and validation failures return 1. Invalid syntax returns 2 and a handled interrupt returns 130. Results go to stdout. Prompts, warnings and diagnostics go to stderr.

Setup leaves packages, profiles, history and shell startup files alone. The engine hash covers `bin` and `lib`. A code change, a different actual Python path or a different version can produce new Build IDs. Selection source alone does not change an otherwise identical ID. After replacing Python, run `kervlo verify --all` for existing installations. A working CLI does not establish per-package prerequisites such as Vim's embedding ABI.

### Commands

| Command | Behavior | Writes managed state |
| --- | --- | --- |
| `recipe validate NAME [NAME ...]` or `recipe validate --all` | Check TOML declarations, patches and test tools on four targets offline. Reports the local Python parser version | No |
| `plan NAME [NAME ...] [--json]` | Describe the static installation order on this OS and architecture without probing tools, directories for OpenSSL, or the store | No |
| `list [--format=FORMAT]` | Print recipe pins, unavailable recipes, installed build IDs and active builds | No |
| `doctor [NAME ...] [-j N] [--link-jobs N] [--progress=MODE]` | Inspect prerequisites and preview CPU-based job limits for the catalog or the named dependency graphs | No |
| `check [--format=FORMAT]` | Read upstream release metadata and report newer candidates or failed lookups | No |
| `dev smoke` | Check the clean local Linux candidate offline | Private temporary files only |
| `dev verify [--progress=MODE] [--clean-on-success]` | Run and reread the routine full standard local plan | Test run only |
| `dev verify --with-smoke [--progress=MODE]` | Gate one full standard local run and one read on built-in smoke | Retain both test roots |
| `dev runs list / show ID / logs ID / clean ID / purge ID` | Inspect results or remove an approved run scope | Only clean and purge |
| `dev build [NAME ... or --all] [--functional or --acceptance] [--progress=MODE] [-j N] [--link-jobs N] [--diagnostics]` | Test ordinary installing in a new private HOME and retain results | Test run only |
| `install NAME [NAME ...] [-j N] [--link-jobs N] [--diagnostics] [--progress=MODE]` | Build or reuse the reviewed pins in one plan, then activate the requested public packages in one profile switch | Yes |
| `install --all [-j N] [--link-jobs N] [--diagnostics] [--progress=MODE]` | Do the same for every enabled recipe with public exports | Yes |
| `upgrade NAME [NAME ...] [-j N] [--link-jobs N] [--diagnostics] [--progress=MODE]` | Require active public packages, build or reuse the reviewed pins and switch their exports once after verification | Yes |
| `upgrade --all [-j N] [--link-jobs N] [--diagnostics] [--progress=MODE]` | Do the same for every active package | Yes |
| `activate NAME:BUILD-ID [NAME:BUILD-ID ...] [--diagnostics]` | Publish one profile using verified exact installed builds and their declared exports | Yes |
| `deactivate NAME [NAME ...] [--diagnostics]` | Remove the named active packages' exports in one profile switch | Yes |
| `deactivate --all [--diagnostics]` | Switch to an empty profile | Yes |
| `rollback NAME [NAME ...] [--diagnostics]` | Select each package's newest different build in retained profile history and switch once | Yes |
| `remove NAME:BUILD-ID [NAME:BUILD-ID ...] [--dry-run] [-y]` | Remove exact verified builds with no retained profile or outside runtime references | Yes |
| `remove NAME [NAME ...] --all [--dry-run] [-y]` | Remove all builds of the named packages when none are protected | Yes |
| `autoremove` | Remove unused private builds while protecting public installations and retained profiles | Yes |
| `remove --all` | Empty activation, release rollback history and remove all installed builds while retaining caches | Yes |
| `purge` | Remove all installations and inactive history and clear managed caches | Yes |
| `verify SELECTOR [SELECTOR ...] [--diagnostics] [--progress=MODE]` | Inspect installed builds selected by `NAME` or `NAME:BUILD-ID`, including each selected build's runtime dependencies | No |
| `verify --all [--diagnostics] [--progress=MODE]` | Inspect every installed build | No |
| `clean` | Clear managed downloads and interrupted work or staging data | Yes |
| `clean --release-rollback` | Release inactive profile history | Yes |
| `setup [--python PATH]` | Check Python and install the optional CLI link. Register an explicit selection | Setting and link only as needed |
| `setup -h` or `setup --help` | Show setup help without starting Python | No |
| `shellenv [sh\|bash\|zsh]` | Check the existing public path structure and print shell code that adds the active executable and manual paths when absent. See [Shell environment](#shell-environment) | No |
| `--help` | Display the command list. Use `COMMAND --help` for arguments | No |

The catalog reads only regular TOML sources. No shell fallback exists. Validation checks the requested dependency and test-tool closure or the entire catalog with `--all`. A named disabled declaration can be inspected. An installation plan cannot select it. JSON planning writes one schema-1 object and a newline only after successful validation. These commands cannot establish tool readiness, exact build IDs or reuse.

Select an exact build with `NAME:BUILD-ID` and the full lowercase 64-character build ID from `list`. See [Package selectors](#package-selectors). Private build and library recipes install without activating any commands. Installing or upgrading to the build already active is an idempotent request. `install` and `upgrade` resolve the current reviewed build identity, including native compiler, linker and SDK where selected, even when the result is reusable. `activate` by exact build and `verify` use installed records and the tools required to inspect them. Those commands work without a build SDK or compiler.

`verify NAME` reports the number of installations verified. `verify NAME:BUILD-ID` reports the selected build and checks its inventory, external runtime and loader requirements, and exact runtime closure. Another build's runtime failure affects the result only if the selected build depends on it. Unsafe store paths and invalid installation records of the selected package can still block the lookup. Every form uses a read-only store lock and works independently of the active profile. A missing build or a failed verification returns 1. A malformed selector returns 2. [Verify several selections](#verify-several-selections) covers multiple selectors and `--all`.

`check` reads one configured response per recipe and reports candidates for review. It uses a recipe-specific stable release filter and selects among versions visible in that response. Upstream ordering, extra API pages and unconventional version formats can affect the result. Failed lookups return 1. The Android lookup reports upstream Repo tags, which can advance independently of the signed standalone launcher. `upgrade` uses the committed pin and checksum, including when the recipe changes at the same upstream version.

Exit status 0 indicates success. Status 1 indicates an unsupported environment, a failed operation, a conflicting or invalid path, or a busy store. Status 2 indicates CLI usage errors. Status 130 indicates an interrupt. Errors include the relevant name, path or failed prerequisite where available.

## Display and migration

`install`, `upgrade`, `doctor`, `verify`, `dev build` and both forms of `dev verify` accept `--progress auto|compact|full`. Only those developer forms also accept `raw`. Omission and `auto` choose compact when both original streams are terminals, TERM is set, nonempty and different from `dumb`, and CI is empty or unset. Otherwise expect full. Even `CI=0` and `CI=false` count. Ordinary full forwards external tool output directly, which may include tool-specific colors and sensitive information. Compact drains both streams and summarizes confirmed activity without creating another log. A nonempty NO_COLOR removes Kervlo styles while retaining the selected detail level. Redirection of either stream, CI or unusable TERM prevents Kervlo styles and in-place updates.

`list` and `check` accept `--format auto|table|tsv`. Omission and `auto` apply the same environment rules but test only stdout. Redirecting only stderr preserves the table. Scripts, terminal multiplexers and PTY automation should request `--format=tsv` and check the exit status before consuming headerless rows. Installation rows retain the full ID in field four. Treat a failed profile read as unknown even when TSV says installed. Review partial check results and diagnostics before acting on any candidate.

Complete these options only on the commands listed above. Offer values after a space or equals sign, preserve lowercase and avoid abbreviated switches. Repeated identical display choices are accepted except with `--with-smoke`. Conflicting choices are usage errors. Offer full installed IDs for selectors and run IDs for history. Omit `--yes` suggestions for actual prefix removal. No completion scripts are installed.

Engine changes can alter the next Build ID and trigger an LLVM rebuild. Display choices do not select different build inputs. Preserve the old checkout, active selection, full IDs and rollback profiles. On a delivery error after switching, inspect `kervlo list --format=tsv` before retrying. Verify the prior full selector and use `activate` or inspect retained history before `rollback`. To restore the old CLI, return to its matching checkout and script syntax together. Keep v3 evidence for a reader that understands it. Never downgrade a saved version or discard evidence to work around a read failure.

## Multi-package operations

### Package selectors

`NAME` selects a package. It is a lowercase letter followed by up to 47 lowercase letters, digits or hyphens. `NAME:BUILD-ID` selects one exact installed build. It is a single token with exactly one colon, a valid name and 4–64 lowercase hexadecimal digits, including leading zeroes. On `activate`, `verify` and `remove`, 64 digits require an exact match. A shorter ID must be unique across every version and inactive build of that name. Ambiguity, duplicate full IDs and unreadable records block selection. Tables use at least seven digits, extended beyond every shared prefix. Use full IDs for scripts and persistent references. Overlapping verify selections share one verification. Different removal requests resolving to one build block the plan. Kervlo rejects uppercase IDs, paths, wildcards, extra colons, other separators and empty components. A full build ID alone is not a package name. `NAME@VERSION` is reserved for future version management and is not implemented. Any target that contains `@`, including a combined `NAME@VERSION:BUILD-ID`, is a usage error.

Kervlo parses selectors from the arguments alone, before it reads the catalog or the store. Malformed selectors, repeated targets and invalid option combinations exit with status 2 and change nothing. A well-formed target whose recipe, installation or active state is unavailable, or a failed prerequisite, exits with status 1. Place options before or after the targets. An option between two targets is a usage error.

**Breaking change.** The positional forms `activate NAME BUILD-ID`, `remove NAME BUILD-ID` and `verify NAME BUILD-ID` are removed without a fallback, automatic conversion or deprecation period. They now exit with status 2. Update scripts and notes to the single-token form. Explicit TSV keeps the tab-separated fields, so a script can build the selector from the name and ID columns:

```sh
inventory="$(kervlo list --format=tsv)" || exit 1
build_id="$(printf '%s\n' "$inventory" | awk '$1 == "active" && $2 == "ninja" { print $4 }')"
kervlo verify "ninja:$build_id"
kervlo activate "ninja:$build_id"
```

Installation records, profile records, the store and cache layout and the internal name, version and ID references are unchanged. Existing installations need no migration.

### Targets, duplicates and `--all`

| Command | Targets | Repeated targets | `--all` |
| --- | --- | --- | --- |
| `install` | `NAME ...` | A repeated name is rejected | Every enabled recipe that declares public exports, plus the dependencies it requires |
| `upgrade` | `NAME ...` | A repeated name is rejected | Every package active when the command holds the store lock |
| `activate` | `NAME:BUILD-ID ...` | One build per package. A repeated name is rejected even with different IDs | Not available |
| `deactivate` | `NAME ...` | A repeated name is rejected | Every active package |
| `rollback` | `NAME ...` | A repeated name is rejected | Not available |
| `remove` | `NAME:BUILD-ID ...`, or `NAME ...` with `--all` | An identical selector is rejected. Several IDs of one package are allowed | With names, every build of each package. Alone, the [full reset](#remove-installations-and-reset-the-store) |
| `verify` | `NAME` and `NAME:BUILD-ID`, mixed | An identical selector is rejected. Different IDs of one package and a name overlapping its exact selector are allowed | Every installed build |
| `doctor` | `NAME ...`, or none for the catalog | A repeated name is rejected | Not available |

Name-only commands reject exact selectors, and `activate` rejects names. `--all` cannot be combined with explicit targets, except in `remove NAME [NAME ...] --all`. Exact removal cannot be combined with names or `--all`, and removing every build of a named package requires `--all`. `dev build` also accepts explicit all and level selection and still runs one ordinary `install NAME` per planned package.

Explicit targets that do not exist fail. `upgrade --all`, `deactivate --all` and `verify --all` succeed without a change when nothing is active or installed, including when the store does not exist. They then create no store, cache, lock, marker or scratch directory. An empty `upgrade --all` also skips the catalog, cache, download tool and build tool checks. The host, rootless and HOME checks still apply. `install --all` returns 1 when no enabled recipe declares public exports. `remove --all` keeps its existing empty-store behavior.

### Install and upgrade several packages

One `install` or `upgrade` request is one operation under one exclusive store lock:

1. Kervlo validates the selectors and recipes. `install` also checks the dependency graph and the LLVM target and Python path settings before it can create a store. `upgrade` also requires every target to be active, with an enabled current recipe that declares public exports, and checks the active state under the lock.
2. It plans exact build identities for all requested packages and their build and runtime dependencies in one graph. Roots keep their input order, `--all` uses catalog order and dependencies precede their consumers. A cycle, a missing or disabled dependency or a planning failure stops the request and names the requested packages that need it.
3. It separates the identity plan, which holds every node needed to compute identities, from the required builds that the requested packages actually need. A required build whose exact prefix exists is verified with its recorded runtime closure and reused. That closure comes from the installation records, so it can include exact builds outside the current plan. It counts toward each requesting package's required builds as soon as it is read, before its verification, but only a successful verification makes a build verified or reused. If the records cannot be read, no unread dependency is assumed. Former build-only dependencies of a reused build are not required unless a new build or the request itself needs them. The remaining required builds are pending new builds. Each successful reuse verification is recorded at once, so a later failure still reports it. An existing exact build that fails verification fails the request. Kervlo neither rebuilds nor replaces it.
4. Before the first new build it checks the same host `ps -ax -o uid=,pid=,ppid=,pgid=,stat=` capability as `doctor` for worker supervision. On hosts without `waitid` and `WNOWAIT`, preflight also checks `ps -p PID`. Only the pinned leader is queried during normal fallback waits. Darwin halted and unknown states do not prove exit. Unknown leader state prevents confirmation. Drain and exit checks still inspect the full group and live session IDs for the build account. A surviving separate process group in the worker session prevents success and preserves scratch for manual inspection. Kervlo cannot track a process that detaches into a new session. It then checks every pending build: host and native build tools, the native toolchain and SDK, recipe-specific tools, Python, Perl and Rust requirements, GNU `readelf` capabilities, external runtimes and the installation path. The path check confirms that staging is writable, that an existing package directory is a private, owned, writable directory on the staging filesystem, and, for a package directory that does not exist yet, that `packages` is writable on that filesystem. It creates no package directory. Kervlo checks all pending builds and reports every one that fails. A common failure, such as a missing or untrusted tool that every build of that kind needs, a `readelf` without a common inspection option or an unusable staging directory, stops the check at once, and the report repeats the per-build failures found before it. A missing, untrusted or unusable tool declared by a recipe, its adapter or its patches, a missing LLVM-only `readelf` option, an external runtime or a package directory affects only that build. Then it checks definite export conflicts between the requested public packages and the remaining active packages, using the same profile destinations and case-insensitive comparison as profile creation. Finally it checks `curl`, creates the cache if needed and confirms that `work` and `downloads` are writable private directories. A request without new builds touches no cache. Any failure starts no build. Artifact audits, publication and the final export checks need the built files, so they still run during each build, and the execution-time path, ownership, filesystem and publication checks remain. The preflight cannot rule out every later filesystem error. Before each build, Kervlo checks the external runtimes and dependency builds again.
5. It builds pending installations one at a time in plan order. Each published build must pass installed verification before the next build starts. `-j`, `--jobs`, `--link-jobs`, `KERVLO_JOBS`, `KERVLO_LINK_JOBS` and the LLVM stage and link pools apply to each build as before. There is no package-level parallel build.
6. After all builds succeed it activates only the requested packages that declare public exports, in at most one profile switch. Dependencies, including public ones, and private requested packages stay inactive. Other active packages keep their exact builds. When every requested public package is already active at the planned build, Kervlo creates no profile and verifies only the requested builds and their exact runtime closures. A request that installs only private packages changes no profile. A changed profile is verified as a whole, including every remaining active build, its exact runtime closure, external runtimes and actual exports.

Requesting packages together does not change their build identity. Under the same engine and build conditions, `install git vim` and separate `install git` and `install vim` commands compute the same build IDs. The other targets, their order, `--all` and progress state are outside the identity.

`install --all` selects every enabled recipe with public exports. On standard error it lists every disabled recipe with its reason, marking a public one as excluded from the roots and a private one as never a root. It then lists the selected packages and, after resolution, the required dependencies separately. Identity-plan nodes that no requested package needs, such as former build tools of reused builds, are not listed. Private recipes are installed only as required dependencies, and explicitly installed private builds stay in place. Missing or disabled required dependencies, host prerequisites, export conflicts and build failures fail the request. Kervlo skips only disabled recipes.

`upgrade --all` takes the active packages under the store lock and builds the reviewed catalog pins, not upstream releases. It neither upgrades inactive builds nor activates inactive packages. A target without an enabled current recipe fails the request.

If the current recipe of any upgrade target declares no public exports, Kervlo rejects the whole upgrade with status 1 before it downloads or builds anything. It installs no private build, builds no other target and leaves the active profile unchanged. This applies to one target, several targets and `--all`. Run `kervlo install NAME` to install the private build while the current public build stays active, and run `kervlo deactivate NAME` separately if you intend to remove its exports.

A failure stops the request. Completed and verified new builds stay installed, the download cache is kept and the active profile stays as it was until the profile switch. Run the same command again to reuse the completed builds under unchanged identity conditions. There is no resume queue and no whole-operation transaction, so a failed request can leave new installations that no profile uses. A build that was published but failed verification, or whose verification did not run, is reported as published but not verified and is not treated as completed. A build that passed verification before its scratch cleanup failed is reported as verified with a cleanup failure. It stays installed and the command still fails. See [Progress and failure reports](#progress-and-failure-reports) for every state.

Build identity covers the whole engine. This change modifies engine files, so the next `install` or `upgrade` can compute new build IDs and rebuild packages, including LLVM, even when recipes are unchanged. Existing records and IDs stay valid. Use `activate NAME:BUILD-ID` to keep using a verified existing build.

### Activation, deactivation and rollback

`activate NAME:BUILD-ID [NAME:BUILD-ID ...]` resolves each exact build by reading only that package's installations, requires public exports, merges all changes and switches once. Any invalid target rejects the whole request before the switch. When every requested build is already active, Kervlo creates no profile and verifies only those builds and their runtime closures.

`deactivate NAME [NAME ...]` requires every named package to be active and removes them together. `deactivate --all` selects every active package. Kervlo verifies only the builds that remain active, so you can still deactivate a package whose host runtime is broken. Installations, the download cache and rollback history stay in place. An empty active selection needs no new profile.

`rollback NAME [NAME ...]` starts from the active builds at the start of the command. For each package it selects the newest retained build that differs from the active exact build, walking the history once from the active profile through each `previous` reference. It stops as soon as every package has a candidate, so the state of older profiles cannot fail the request. Candidates can come from different profiles, so the result is a new combination, not a restored historical profile. A package that is not active receives the newest build in its history. A missing previous profile ends the history, because a release and a loss cannot be told apart. A damaged or unsafe profile, a permission error or a cycle in the traversed history fails. If any package has no candidate, nothing changes. If a selected candidate fails verification, the request fails without trying an older build. Kervlo never edits historical profiles.

### Profile switch outcomes

Every profile change builds a complete profile in staging and validates it. Kervlo then publishes the profile directory, replaces the `active` link atomically, which is the commit point, and cleans up staging. After a failure it reports one of these outcomes with the original error:

| Outcome | Meaning |
| --- | --- |
| `not published` | The active profile is unchanged |
| `published, not switched` | The new profile directory was published but the `active` link was not replaced. The previous profile stays active. The published profile protects its builds from removal until `clean --release-rollback` releases it. Kervlo does not delete it implicitly |
| `switched` | The `active` link names the new profile. A later error does not restore the previous profile |
| `switched, cleanup failed` | The new profile is active and staging cleanup failed afterwards. Run `clean` after checking the error |
| `unknown` | Kervlo could not determine the state. Run `list` and inspect the profile before retrying |

A successful request prints `active profile ID` or `active profile unchanged`.

### Verify several selections

`verify` resolves each selector independently. `NAME` selects all installed builds of that package. `NAME:BUILD-ID` selects the exact build. An explicit selector reads only its own package's installations and keeps the existing integrity and ambiguity checks for that package. Kervlo does not skip a damaged record to find a match. It merges the selections by exact build reference, so `verify git git:ID` checks that build once. Every selector must still resolve: an absent exact build fails even when another selector covers the same package. `verify --all` reads the whole inventory and checks every installed build, including private, inactive and old builds and builds whose recipe was removed or disabled. It needs no recipe or build tool.

Each selected build is checked with its exact runtime closure. Successful checks are shared within the command, and a failed or incomplete check is never treated as a success. A failed dependency marks every selected build that needs it as failed. After a failure confined to one selector or build, such as a missing target, a damaged record in that package, or an inventory, runtime or loader failure of that build, Kervlo checks the store structure again and continues with the remaining selections. A common failure stops verification and reports the remaining builds as not checked. Common failures include an unusable or untrusted host inspection tool such as `readelf`, `getconf`, `otool` or `lipo`, a failed or unrecognized host glibc version query, a `readelf` that lacks a common inspection option, an unsafe or incomplete store structure or lock and an unrecognized package entry for `--all`. A `readelf` that lacks only the LLVM target-object options fails the LLVM build and builds that depend on it, and the independent builds are still checked. The runtime closure records read for one build are reused for others under the same lock. They are not verification results: each build's record and inventory are still verified again. An interrupt returns 130.

With several selectors or `--all`, Kervlo prints each verified build and a summary. Selectors are counted as resolved, failed or not resolved, and the selected builds as passed, failed or not checked. Dependency-only builds are counted separately as passed or failed and never as selected builds. When a common failure stops selector resolution, the selected builds of the resolved selectors are counted and the remaining selectors are reported as not resolved. Kervlo does not estimate their builds. Each selected build is counted by its actual result, including a result obtained when it was checked as another selected build's runtime dependency: a recorded failure counts as failed, a completed verification of the build and its runtime closure counts as passed, and anything else is not checked. A failure takes precedence over a success. A selected build is never also counted as a dependency-only build, and a build is not checked again for the count. A single successful selector prints the previous message. Any failed selector or build returns 1.

### Doctor for several packages

`doctor NAME [NAME ...]` loads only the named recipes and their dependencies, not unrelated recipes. Each named root has its own dependency graph. Within one request, each distinct selected package contributes one build plan or one planning error. Resource settings, Linux GCC selection and tool checks share successful plans. A shared planning error affects every root that needs that package. An invalid plan fails that package without blocking independent ones, and it does not count as a partial success. Kervlo runs the shared host checks once and the prerequisite checks of each recipe once, then lists each requested package with the failed checks that affect it. A failed check of a shared dependency marks every requested package that needs it. Missing or untrusted host tools, including shared ones, are reported for every package that needs them, because doctor reports findings instead of acting on them. It classifies them like install and verify: a missing common `readelf` option affects every native package, and a missing LLVM target-object option affects only the packages that need LLVM. `doctor` without names keeps its full catalog check and disabled-recipe report. Neither form takes a store lock or changes the store or cache.

The prerequisite line names the selected profile or build system. A plan is local to this diagnostic request. Installation checks host files and resources again.

### Store initialization and locks

Only `install` can initialize an absent or private, owned, empty ~/.local/kervlo. It takes a nonblocking advisory lock on the directory, repeats path and emptiness checks, creates .kervlo-owner, state, packages, profiles, state/staging and state/lock exclusively, then creates .kervlo-generation exclusively with the exact ASCII bytes `kervlo store 1\n` (one LF). The owner marker still checks the role. An unrecognized, partial or missing generation in a nonempty root fails before package reads or changes even for purge. Store operations revalidate the path, generation and existing lock after locking. Shellenv checks paths and markers without locking. These checks cannot prevent arbitrary concurrent mutations by the same user.

Plain `clean` and `purge` also check `~/.cache/kervlo` independently. They remember whether the cache and its parent were present, validate directory identities, ownership and modes, and reread the cache's `.kervlo-owner` before changes. A cache needs no store generation file. An absent cache is valid. A cache that appears after planning, or an owner marker that disappears, changes or is replaced, stops the request. An install with pending builds can initialize a missing cache after preflight. `clean --release-rollback` does not need a cache.

Removal rechecks both markers and the original lock descriptor after confirmation and before changes, including noninteractive removal and cleanup. A changed store stops further changes. Completed steps stay in effect. Preserve any remaining staging data and the original root. Never copy or replace markers to resume an interrupted operation.

| Lock | Commands |
| --- | --- |
| Exclusive | `install`, `upgrade`, `activate`, `deactivate`, `rollback`, `remove`, `autoremove`, `purge`, `clean` |
| Shared | `verify`, `list` and every removal `--dry-run` |
| None | `doctor`, `check`, `shellenv`, `setup` (separate HOME lock for changes) |

Each command resolves its targets, plans, checks and runs under one lock acquisition. The lock stays nonblocking: a busy store returns 1. The lock file and its inode are never replaced.

Preserve a rejected root unchanged. Do not fill in a missing marker, recreate the lock or import history. Keep the original checkout and interpreter for the original store. For a fresh installation choose a separate, canonical, privately owned HOME with an empty or absent store and fresh cache and install the desired roots there.

Within this generation, use `verify openssl:BUILD-ID` for an exact private build and `activate cmake:BUILD-ID` for a verified public build. Substitute full IDs. After switching builds, `rollback cmake` selects the latest different retained installation. These operations follow the stored dependency references even if the catalog changes. If verification or rollback fails, preserve the profile, inspect the error and select another verified retained ID. Releasing rollback history can remove this recovery option.

### Progress and failure reports

Installation progress goes to standard error. Plan counts distinguish required builds, verified reuse and new work. Full mode adds graph and dependency details. After a failure they report the stage and phase, the actual build when known and the build being processed, and the state of the builds:

| State | Meaning |
| --- | --- |
| Reused | An existing exact build and its runtime closure passed verification |
| Completed | A new build was published, verified and cleaned up |
| Preflight failed | The build's own prerequisite, external runtime or installation path check failed. No build started |
| Build failed, not published | The new build failed before publication |
| Published, not verified | The new build was published, but its verification failed or did not run |
| Verified, cleanup failed | The new build passed verification, then its scratch cleanup failed. It stays installed |
| Unknown | The state of the new build could not be determined |
| Blocked | A pending build that depends on a failed or preflight-failed build |
| Not attempted | A pending build that the stop left unbuilt |

The report also names the requested packages affected by the actual failing build, which can be a runtime dependency of the reuse candidate being processed, and states whether a profile switch was attempted. A failure during reuse verification also lists the requested packages partly analyzed and not yet analyzed. Their need for the failed build is unknown, and Kervlo does not look further after the failure to find out. A failure of shared state, such as staging, the cache, a common host tool, an export conflict or the profile, is reported as common to the request and not attributed to a package. When a common host tool or interpreter fails while a build is being checked or built, the report names that build as the one being checked, does not count it as failed, and reports the remaining builds as not attempted. An interruption is not counted as a build failure either. These reports are console output only. Kervlo writes no report file for ordinary commands.

`input_revalidation` checks the entire plan before each new build and again after execution. The final input check and `store_revalidation` also run on reuse-only requests. Failure here stops the request before activation. Completed and verified builds stay installed. Pending builds remain unattempted. When evidence can be recorded, `metadata.json` has a null `failed_build` and the shared `failure_phase`. The dev build summary reports the child install result and available diagnostic phase. An input failure during stage setup, a command or publication retains the current build and step.

A rejected boundary suppresses further failure evidence writes under `dev build`. The runner still runs one `install NAME` per package and collects evidence for that request only. Requests for several packages or `--all` collect no evidence files. When the build changes or a shared phase starts, the recorded identity, worker environment, audit, stage search roots and warnings are reset, and a shared phase such as cache setup or activation records no failing build. A single preflight failure keeps its build and check phase, a scratch cleanup failure is recorded in the `scratch_cleanup` phase, and a common host tool or interpreter failure records no failing build. With evidence collection the install verifies a new build before its workspace is cleaned up, and without it after the cleanup. Both paths report the build state from the store and the verification result in the same way.

## Shell environment

`kervlo shellenv [sh|bash|zsh]` prints shell code that adds Kervlo's two stable public paths to `PATH` and `MANPATH`. The default is `sh`. All three choices currently receive the same POSIX code, written for POSIX sh, Bash 3.2 or later and Zsh in native mode. Another shell name, an extra argument or an unknown option is a usage error with status 2. Csh, Tcsh, Fish and PowerShell are not supported, and the command does not detect your shell. `kervlo shellenv --help` prints help and exits 0.

Kervlo never edits shell startup files. These examples assume setup succeeded and the official link is still trusted. They do not require `~/.local/bin` on PATH. Choose the form that matches where the code runs. Each of the following forms evaluates the code only after the generator exits 0.

In a POSIX sh script, stop with the failing status. A generator failure exits with the generator's status, and an evaluation failure exits with the status of `eval`:

```sh
_kervlo_env=$("$HOME/.local/bin/kervlo" shellenv sh) || exit
eval "$_kervlo_env" || exit
unset _kervlo_env
```

In a POSIX sh startup file such as `~/.profile`, return a distinct failure status after cleanup. Both POSIX forms reserve `_kervlo_env` for temporary use.

```sh
kervlo_shellenv() {
    if ! _kervlo_env=$("$HOME/.local/bin/kervlo" shellenv sh); then
        unset _kervlo_env
        printf '%s\n' 'kervlo shellenv: generation failed' >&2
        return 1
    fi
    if ! eval "$_kervlo_env"; then
        unset _kervlo_env
        printf '%s\n' 'kervlo shellenv: evaluation failed' >&2
        return 2
    fi
    unset _kervlo_env
}
kervlo_shellenv
```

In Bash or Zsh startup files, a function keeps the code in a local variable and returns 1 for a generator failure or 2 for an evaluation failure. The function stays defined, so you can run it again to retry explicitly:

```sh
kervlo_shellenv() {
    local code
    code="$("$HOME/.local/bin/kervlo" shellenv "${1:-sh}")" || {
        printf '%s\n' 'kervlo shellenv: generation failed; PATH and MANPATH are unchanged' >&2
        return 1
    }
    eval "$code" || {
        printf '%s\n' 'kervlo shellenv: evaluation failed; PATH or MANPATH may be partly updated' >&2
        return 2
    }
}
kervlo_shellenv bash    # In Zsh: kervlo_shellenv zsh
```

The declaration and assignment of `code` are separate because `local code="$(...)"` would replace the generator's status with that of `local`. The generated assignments and `export` still change the global `PATH` and `MANPATH`.

The shorter `eval "$(kervlo shellenv)"` also works when everything succeeds, but it cannot report a generator failure. When the command fails and prints nothing, `eval` of the empty string still succeeds. Do not evaluate output from a failed generator, including partial output after an output error.

Generation and evaluation fail separately. A successful generator does not guarantee a successful evaluation. The code assumes that `PATH` and `MANPATH` are ordinary writable shell variables. A readonly variable or another special shell state can leave one variable updated and the other unchanged, or can make a non-interactive POSIX shell exit. Kervlo does not provide a transactional update or roll back the caller's environment.

On success, standard output contains only shell code that ends with a newline. Kervlo completes validation and builds the whole text before it writes anything. It then writes the text directly to the standard output descriptor without Python buffering, continuing after short writes. An output error, such as a closed descriptor, a broken pipe or a full device, is reported once on standard error with status 1 and is not retried when Python exits. Kervlo does not claim to prevent partial output when a write fails. Diagnostics go to standard error in English. Status 0 means the code was generated, 1 means validation failed or the output could not be written, 2 means invalid usage, and 130 means interruption. Kervlo cannot guarantee a status after an external kill or a failure of standard error itself. The contract covers the effect of the code, the accepted arguments, the two paths and the exit statuses. Whitespace, line count and syntax can change between revisions, so evaluate the code instead of parsing it. For a validated HOME of `/home/example`, the current output is:

```sh
if [ -z "${PATH-}" ] || {
    [ "$PATH" != '/home/example/.local/kervlo/active/bin' ] &&
    [ "$PATH" = "${PATH#/home/example/.local/kervlo/active/bin:}" ] &&
    [ "$PATH" = "${PATH%:/home/example/.local/kervlo/active/bin}" ] &&
    [ "$PATH" = "${PATH#*:/home/example/.local/kervlo/active/bin:}" ]
}; then
    PATH='/home/example/.local/kervlo/active/bin'${PATH:+":$PATH"}
fi

if [ -z "${MANPATH-}" ] || {
    [ "$MANPATH" != '/home/example/.local/kervlo/active/share/man' ] &&
    [ "$MANPATH" = "${MANPATH#/home/example/.local/kervlo/active/share/man:}" ] &&
    [ "$MANPATH" = "${MANPATH%:/home/example/.local/kervlo/active/share/man}" ] &&
    [ "$MANPATH" = "${MANPATH#*:/home/example/.local/kervlo/active/share/man:}" ]
}; then
    MANPATH='/home/example/.local/kervlo/active/share/man:'"${MANPATH-}"
fi

export PATH MANPATH
```

### PATH and MANPATH

Your shell reads `PATH` and `MANPATH` when it evaluates the code, including values that are not exported, and the code exports both. The launcher starts the engine with its isolated system `PATH` and does not pass `MANPATH`. It passes the caller's `PATH` value only as `KERVLO_RUST_PATH`, for Rust toolchain discovery during builds. `shellenv` reads neither `KERVLO_RUST_PATH` nor the engine's `PATH`, and it never reconstructs your `PATH` or `MANPATH`. The code checks for the stable path as an exact, case-sensitive colon-separated component: the whole value, a leading `K:`, a trailing `:K` or an embedded `:K:`. When no component equals it, the code prepends the path. When it is present anywhere, the variable keeps its value. Repeated evaluation therefore adds no new duplicates and never moves an existing Kervlo entry, including one that you placed yourself.

Other entries keep their text and order, including relative entries, nonexistent directories, existing duplicates and empty components. Kervlo does not resolve symlinks or real paths, normalize trailing slashes or other spellings, filter missing directories or recognize Homebrew, mise, Cargo or project tool paths.

In this table, `K` is `$HOME/.local/kervlo/active/bin`.

| `PATH` before | `PATH` after |
| --- | --- |
| unset or empty | `K` |
| `/usr/bin:/bin` | `K:/usr/bin:/bin` |
| `K:/usr/bin` | unchanged |
| `/usr/bin:K` | unchanged |
| `K:K:/usr/bin` | unchanged |
| `/usr/bin::/bin` | `K:/usr/bin::/bin` |
| `:/usr/bin` | `K::/usr/bin` |
| `/usr/bin:` | `K:/usr/bin:` |
| `./bin:/usr/bin` | `K:./bin:/usr/bin` |

An unset or empty `PATH` becomes the Kervlo path alone. The code does not invent a system default path, so system commands can stop being found until you set `PATH` yourself. If your shell already cached a command location, refresh it with `hash -r` in Bash or `rehash` in Zsh after the first installation.

In this table, `K` is `$HOME/.local/kervlo/active/share/man`.

| `MANPATH` before | `MANPATH` after |
| --- | --- |
| unset or empty | `K:` |
| `/usr/share/man` | `K:/usr/share/man` |
| `/custom/man:` | `K:/custom/man:` |
| `:/custom/man` | `K::/custom/man` |
| `/a::/b` | `K:/a::/b` |
| `:/a:` | `K::/a:` |
| `:` | `K::` |
| `K:/usr/share/man` | unchanged |
| `/custom/man:K:` | unchanged |

The trailing colon for an unset or empty `MANPATH` keeps the system default manual search in man implementations that support this marker. An existing explicit `MANPATH` keeps its text, and Kervlo does not add default-search markers to it. Kervlo does not run `manpath`, hardcode system manual directories or filter entries by existence. Leading, trailing and doubled colons keep their text, but their meaning differs between the Linux and macOS man implementations, especially in combination. The preserved string does not guarantee an identical lookup order in every combination. Native acceptance will confirm actual `man -w` behavior on both platforms.

### Shell compatibility

- The code uses only `if`, the `[` (test) builtin, parameter expansion, assignments and `export`. It runs no external commands and creates no functions, aliases or variables other than `PATH` and `MANPATH`. It leaves `IFS`, traps, umask, shell options and the working directory unchanged.
- Exact matching uses `test` string equality and the `${VAR#...}` and `${VAR%...}` prefix and suffix removals, so it remains case-sensitive. Bash's non-default `nocasematch` option applies to `case`, `[[`, `${VAR/.../...}` pattern substitution, `GLOBIGNORE` and completion. According to the Bash manual and release notes, it does not apply to `test` or prefix and suffix removal. The Zsh manual states that patterns outside filename generation are always case-sensitive, and dash has no such option.
- The stable path is single-quoted in equality tests and assignments. Inside the removal patterns it is written without quotes, so the leading `*` in `${VAR#*:K:}` stays the only wildcard. Kervlo accepts only the HOME characters `A-Z`, `a-z`, `0-9`, `_`, `.`, `/`, `+` and `-`. None of them is special in POSIX, Bash or Zsh patterns, including Bash `extglob` and Zsh `EXTENDED_GLOB` and `KSH_GLOB` forms, which need characters such as `(`, `#`, `^` or `~`. Kervlo refuses to generate code for any other character. Quotes inside a double-quoted pattern operand are avoided because the Zsh manual does not define how they are treated there.
- The caller's `PATH` and `MANPATH` values are only expanded inside double quotes, assignments and the `[` operands, and never form a pattern. Spaces, glob characters and newlines in them are not split, expanded or matched as patterns.
- Under `set -u`, an unset variable takes the `-z "${VAR-}"` branch, so the code never expands it without a default. Failed `[` tests are part of an `if` condition, so they do not trigger `set -e` when the variables are writable.
- Zsh ties `PATH` to `path` and `MANPATH` to `manpath`. An existing unique attribute, such as `typeset -U path`, can remove duplicates when the code assigns the variable. The code does not change tied parameters, attributes or options.
- Run `shellenv` before activating project tools such as mise so their paths stay first. `shellenv` does not manage precedence among other tools.
- These properties come from the shell manuals and static review. Native acceptance was not run for dash, Bash 3.2, current Bash with `nocasematch`, Zsh pattern removal, or `nounset` and `errexit` (ST01–ST05 and ST09). The [Phase 4 plan](implementation-plan.md#shell-environment-acceptance-st01st36) records the static-only closeout policy.

### Validation and trust boundary

Before it generates code, `shellenv` applies the existing HOME rules: an absolute, canonical path with portable characters that names an owned directory without group or other write permission. The code uses that HOME, not a resolved profile or build prefix:

```text
$HOME/.local/kervlo/active/bin
$HOME/.local/kervlo/active/share/man
```

If `~/.local` exists, it must pass the existing ownership and mode checks. If `~/.local/kervlo` exists, it must be a private owned directory with the store marker. Only a missing entry counts as absent. A permission error, an entry that is not a directory, a dangling or unexpected symlink, or another filesystem lookup error fails with status 1 instead of being treated as a missing path. A missing `~/.local` or store, or a store without an `active` link, is a valid initial or inactive state. In that case `shellenv` prints code for the same stable paths and creates nothing. An empty profile and the state after `remove --all` or `purge` also remain valid. All commands now apply the same rule when they look for `~/.local/kervlo` and `~/.cache/kervlo`, so an inaccessible managed root is reported rather than treated as absent.

Each validation attempt applies the shared managed root policy and then repeats it through directory descriptors. It opens the validated HOME, then `~/.local` relative to HOME, then the private store root relative to `~/.local`, each without following a symlink. It reads the store marker through the root descriptor. The marker must be an owned regular file with a single link, no group or other write permission and the exact contents `kervlo 1 store`. The opened file must meet the same conditions, and the marker entry must still name that file after reading.

When `active` exists, including as a dangling link, it must be an owned symlink whose literal target is `profiles/` followed by a 32-character lowercase hexadecimal profile ID. `shellenv` reads it relative to the store root and confirms that the link did not change while its target was read. It then opens `profiles`, the selected profile and its `bin`, `share` and `share/man` directories relative to their parents, without following symlinks, and applies the existing ownership, type and mode checks. `~/.local` keeps its existing non-private policy, while the store root and `profiles` must be private. A missing or unsafe directory, a symlinked directory component, an absolute, external or malformed target, or a dangling link fails with status 1 and prints no shell code. The check does not inspect the exported file symlinks inside `bin` and `share/man`.

Every opened directory, from HOME to `share/man`, stays open with the stat result from its first validation. Before it generates code, `shellenv` compares that stat with the current entry under the held parent and with the held descriptor. The device, inode, type, owner and mode must all match. It also confirms that a recorded absent entry is still absent and that `active` is the same link. This final check also runs for an absent `~/.local`, an absent store and an inactive store, so the store root stays private in every state. The check does not compare modification times or sizes, which change in normal use.

`shellenv` takes no lock and reads no profile record, installation record or individual export. It does not replace the full profile verification of `list`, activation and removal commands, which still applies. It retries only when it observes a concurrent change in the recorded state. That includes a replaced or removed directory, a valid directory whose mode changed, an `active` link that was replaced, removed or created, and an absent entry that appeared. Each attempt starts again from HOME with fresh descriptors, and at most three attempts run, without waiting.

The opening and closing store checks use this same budget. For example, a newly created, safe `~/.local` with no store causes a fresh attempt. If all three observations change, wait for the paths to stabilize and rerun the command. A changed generation or owner marker on the same store inode fails immediately, even if its bytes still match. Preserve a rejected store unchanged and use a separate safe HOME for a fresh installation. Both failures return status 1 with empty stdout.

Without an observed change, unsafe ownership or permissions, an invalid marker, a malformed link and filesystem access or I/O errors fail immediately and report the path being checked. A replaced HOME, `~/.local` or store root is also an observed change, and the next attempt validates the replacement from the start. Every descriptor is closed after each attempt, including after failures and interruptions. The result is a point-in-time structural check. It is not race-free or an atomic snapshot of the whole store, does not monitor later changes and does not verify file contents or export integrity. Checks stop at HOME and do not cover its ancestors. The generated paths follow the `active` link when commands run. A `PATH` that a shell inherits from its parent was not revalidated by that shell. A failed check is a generator failure, so with a status-aware form `PATH` and `MANPATH` stay unchanged. To repair a damaged link or profile, follow [Recover a damaged activation profile](#recover-a-damaged-activation-profile).

### Read-only operation and scope

`shellenv` uses the existing launcher and its isolated environment, keeps the rootless and Python 3.11 checks, and returns before host detection. It creates no store, cache, state, lock or scratch path and writes no file. It does not install, activate or remove packages, scan the catalog or installations, detect CPUs or cgroups, probe compilers, SDKs, linkers or Rust, access the network, run package managers or edit startup files. It keeps no cache or validation marker. Python startup cost remains, and startup timing awaits approved measurement. A host where `shellenv` can produce code is not thereby supported for native package builds.

Build identity covers the whole engine. Adding `shellenv` can give a later `install` or `upgrade` a new build ID even when recipes are unchanged, including a full LLVM rebuild. `shellenv` itself computes no build ID, rebuilds nothing and leaves installation records, metadata and profiles unchanged. Existing builds keep their exact IDs and schemas, and verify, activation, rollback and removal behave as before. Use `activate NAME:BUILD-ID` to keep using a verified existing build.

### Dotfiles integration contract

[Dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47) owns startup sequencing, overall command precedence, Homebrew and mise integration, user overrides and legacy migration. Kervlo and Dotfiles remain independently usable. A later Dotfiles implementation should follow these rules:

- Use the official optional CLI link `~/.local/bin/kervlo` for automatic integration instead of an arbitrary `kervlo` found on `PATH`. A standalone checkout CLI and manual path configuration remain supported without `setup`.
- Check both public path components with shell builtins. If both are already inherited, skip the generator. Skipping inherits the environment and does not revalidate the store.
- If the CLI is missing, broken or too old, cannot start Python or fails validation, skip new integration and preserve the existing environment. Do not insert the fixed paths directly to bypass a failed check. Distinguish generator failure from evaluation failure and continue startup where the shell permits.
- Do not remove existing Kervlo entries. Do not drop nonexistent stable Kervlo paths through generic path filtering. Handle `MANPATH` separately from directory filtering, preserve caller values and default-search markers, and review `typeset -U` behavior.
- Keep explicitly selected project tools and mise first, then Kervlo, then existing user tools and Homebrew in their relative order, then system commands, subject to explicit user overrides. Reorder only the paths and steps that Dotfiles controls, and do not infer project paths from `PATH`. Protect inherited mise and project selections and user overrides. Account for macOS `path_helper` and the current Homebrew prepend. A repeated `shellenv` call does not move an existing Kervlo entry.
- Do not source `~/.zshenv.path` twice or prepend Kervlo after every mise hook. Do not force changes to `MISE_ACTIVATE_AGGRESSIVE` or `MISE_ACTIVATE_SHIMS`.
- Keep the legacy buildpkg installation and the D01–D16 requirements until an authorized migration.

Invocation and retry policy:

| Condition | Policy |
| --- | --- |
| Both public path components are already inherited | Do not invoke `shellenv` |
| The official CLI link is unavailable | Skip integration |
| An independent shell initializes without the paths | Invoke `shellenv` at most once |
| The automatic invocation failed | Do not retry it during the same initialization, including when startup files are sourced again |
| The user retries explicitly | Allowed |
| A new independent shell starts | Retry when the paths are still missing |
| Startup files are sourced again after a successful initialization | Do not invoke `shellenv` again |

A generator failure leaves `PATH` and `MANPATH` unchanged when its output is not evaluated. An evaluation failure may leave them partly updated. Consumers should report the failure and continue startup where the shell permits, without claiming a transactional rollback. Dotfiles must not edit or remove existing entries to recover, or add the fixed paths to bypass the failure. Any state needed to avoid a retry within the same initialization must be transient and belong to that shell. Phase 3 decides its form. Persistent validation markers, filesystem caches and exported failure markers that would affect other shells are not allowed.

## Parallel builds

`doctor` shows visible CPU limits, shared automatic build jobs, the default LLVM link pool, and effective settings for the selected recipes. `install`, `upgrade`, `doctor` and `dev build` support `-j N` or `--jobs N` and `--link-jobs N`. Each value resolves independently in this order.

1. Command-line option.
2. Nonempty `KERVLO_JOBS` or `KERVLO_LINK_JOBS`, respectively.
3. The effective CPU count for build jobs and one for LLVM link jobs.

Values must be integers from 1 to 1024. Invalid options return status 2. A malformed environment value returns status 1 when it supplies the setting. An explicit build job count above the detected CPU limit is preserved and reported. The link limit applies to LLVM's stage-level Ninja link pool. Other recipes report it as inapplicable. Kervlo supplies the selected job counts through the isolated worker environment.

```sh
kervlo doctor
kervlo doctor llvm
kervlo doctor llvm -j 8 --link-jobs 2
KERVLO_JOBS=4 KERVLO_LINK_JOBS=2 kervlo doctor llvm -j 8
kervlo install ninja
kervlo install ninja -j 4
KERVLO_JOBS=6 kervlo install tmux
kervlo install llvm -j 8 --link-jobs 1
kervlo upgrade llvm --jobs 6 --link-jobs 1
kervlo install ninja -j 1
```

On macOS Kervlo uses the logical CPU count. On Linux it takes the smallest available bound from logical CPUs, process affinity, cpusets and CPU quotas. It uses `/proc/self/cgroup` and `/proc/self/mountinfo` to locate v1 and v2 controllers and reads the CPU limits through each visible mount root. Hidden ancestors can impose further limits. Fractional quotas round down. Automatic jobs are clamped to 1–1024.

If a CPU reading fails, Kervlo reports the missing information and uses the remaining readings, including any readable cgroup ancestors. With no usable CPU reading, automatic jobs default to one. The automatic setting uses CPU inputs alone. Kervlo performs no memory probes or build memory estimates. Use an override to reduce or increase parallelism for your environment.

General packages and LLVM use the same CPU default. LLVM's `-j` limits the total slots in each stage and `--link-jobs` controls the stage-level Ninja link pool, which defaults to one. The overall Stage limit still caps that pool. Nested LLVM runtime and builtins builds run one job at a time.

Each new native build rereads CPU limits just before the worker starts. The console shows the effective settings and their sources. Results can differ from an earlier `doctor` preview. To preview default jobs with both overrides unset, run `(unset KERVLO_JOBS KERVLO_LINK_JOBS; kervlo doctor llvm)`. A reused installation reports reuse and keeps its original provenance.

## Native build tests

Follow [AGENTS.md §4](../AGENTS.md#4-verification). These commands require explicit execution approval and a dedicated isolated environment. Keep real user resources out of tests.

The old `build-test` command has been removed. Keep existing policy filenames and legacy results. Use `dev build` for focused work and other policies. Use `dev verify` for one full standard local acceptance run and its independent check. Both support `-j N`, `--jobs N`, `--link-jobs N` and `--diagnostics`. Only these inherited long resource and diagnostic options accept unique prefixes such as `--jo 2`, `--link-j=1` and `--diag`. Use exact spellings for selection, progress, cleanup and confirmation. Only routine verification accepts `--clean-on-success` for automatic environment removal after verified success.

For completion under `dev`, offer `build`, `smoke`, `verify` and `runs`. Under `runs`, offer `list`, `show`, `logs`, `clean` and `purge`. Under `build` and `verify`, complete `--progress` with `auto`, `compact`, `full` or `raw` after either a space or `=`. Under `verify`, offer either `--with-smoke` or `--clean-on-success` once, never both. Standalone `dev smoke` accepts no arguments except `-h` or `--help`.

### Developer build output

**Raw output can expose credentials, paths and command arguments.** Raw requires an explicit choice, including on recorded terminals, shared tmux or SSH sessions and CI with a PTY. Explicit raw also exposes install text when redirected. Use `--progress=compact` or `--progress=full` when sharing. Keep raw captures and installation logs private. Do not rely on secret redaction.

For `dev build` with any selection or test level and for both forms of `dev verify`, the parent checks both streams once. An unavailable or uncertain check counts as non-TTY. An explicit `--progress=MODE` or `--progress MODE` always overrides the default. Only stdout controls the ID format.

| stdout | stderr | Default progress on stderr | ID in the final stdout summary |
| --- | --- | --- | --- |
| TTY | TTY | compact if TERM and CI permit, otherwise full | `==> Run <id>` |
| TTY | non-TTY | full | `==> Run <id>` |
| non-TTY | TTY | full | `RUN_ID=…` |
| non-TTY | non-TTY | full | `RUN_ID=…` |

- `compact` shows status and concise warnings. Only compact on two terminals updates one width-limited line, at most four routine refreshes per second. With either stream redirected, changed counters appear at most once every 30 seconds. Target and stage changes appear immediately.
- `full` prints a filtered line for each recognized update, including plan counts, reuse, stages, configure, compile, link, warnings, validated counters and package results. Scripts using `--progress=full` keep the filtered history.
- `raw` displays each primary and auxiliary install child's combined output live on stderr after the original bytes have been written and flushed to the private log. Commands, paths, warnings and Ninja lines can appear as emitted. The pipe can change buffering, colors and ordering compared with a direct `install`. Kervlo neutralizes terminal controls and imitation ID lines. It adds no verbosity flags, synthetic counters or duplicate display. Parent messages remain concise. Probe and test streams, policy, log metadata, receipt and diagnostic channels and saved reports stay outside this copy.

Compact and full take installation detail from a separate one-way v1 JSONL pipe per child. Records are ASCII, sequenced and limited to 4,096 bytes before LF. The parent checks plan membership, phase and invocation before using a counter. Invalid detail drops out without enabling raw. The log, audit and failure evidence keep separate channels. A counter at 100% cannot establish success. A failed private log fails the run. Stalled optional output can disappear without stopping collection.

Use exact spelling. Missing, empty, abbreviated, invalid or conflicting choices and shortened switches such as `--pr` and `--with` give usage exit 2 before Git, policy lookup or run allocation. Omit the option for automatic selection. Explicit `auto` selects the same behavior. Build and routine verify accept identical progress repeats. With `--with-smoke`, specify every option only once, in either order around the switch. Short forms, accepted prefixes and full spellings count together. `--diagnostics` never selects progress. Standalone smoke and run management have no progress option.

These examples are alternatives. The [approval gates](dev-verification.md#approval-gates) document the Epic #9 acceptance run.

```sh
./bin/kervlo dev build llvm
./bin/kervlo dev build llvm --progress compact
./bin/kervlo dev verify --progress=full
./bin/kervlo dev verify --with-smoke
./bin/kervlo dev verify --with-smoke --progress=raw
```

With `--with-smoke`, install output starts only after N06 passes and the handoff succeeds. Progress, warnings, details and diagnostics go to stderr. If either stream is redirected, all modes use LF without ANSI or CR. The last progress line ends before one stdout summary on success, failure or handled interruption. Only the final success summary has a 16-line limit at 80×24, counting wraps and the ID. The integrated result includes both N06 counts, the candidate, policy expiry, N07 verdicts, the independent reader result and `Post-clean check  PENDING` on success.

After allocation, expect one ID line at summary time on working stdout. Before allocation there is none. Keep stdout separate for automation. On non-TTY stdout match exactly `^RUN_ID=[0-9]{8}T[0-9]{6}Z-[0-9a-f]{12}$`, in the form `RUN_ID=YYYYMMDDTHHMMSSZ-xxxxxxxxxxxx`. Never select a run by modification time or by parsing merged streams. Forced termination or lost output can leave the ID unobserved.

### Smoke and retained evidence

Use `dev smoke` only for an independent check on approved physical glibc Linux x86_64 or ARM64 as an ordinary user. It needs Python 3.11+ in the 3.x series, local Git, standard tools and private temporary space. It skips doctor, compiler setup, policy, networking, installation and permanent ID allocation. It cannot substitute for integrated smoke. A saved smoke record must also identify Python 3.11 or later in the 3.x series, independently of the interpreter used to read it. Use the same version syntax as installation evidence, including optional alpha, beta or release candidate numbers and a trailing development plus sign.

For either smoke entry, start with the complete, clean checkout. Remove no data automatically. Check for ignored files as well as staged or unstaged edits, hidden index flags, missing objects and extra paths. Use only unset, empty, `X86` or `AArch64` for `KERVLO_LLVM_EXTRA_TARGET`. Native and empty requests give an empty effective target. An x86_64 host requesting AArch64 must see AArch64 in the actual plan. Integrated runs retain the original request for N07. Job limits and diagnostics apply only to N07. Git produces a stored ZIP without compression so each member's entire payload must match its declared length. Local names, flags, compression method, CRC and sizes must agree with the central directory and member records must be contiguous. The 16 MiB Git output cap applies to this archive including its headers. The parent checks files in 64 KiB blocks and publishes each verified ZIP entry exclusively from private staging. Unexpected checkout entries stop verification. The parent displays only recognized relative directories and common artifact names such as `notes.txt` and `lib/__pycache__`. An unfamiliar name, even with an ordinary extension, is shown as `[name withheld]` under a recognized directory or the checkout root. An unfamiliar directory hides the whole path. Inspect and preserve the files.

Integrated management records use schema 2, kind `verify`, mode `with_smoke`, the same ID, generation and candidate, and distinct directory roles. Routine management remains schema 1. After copy and process cleanup and candidate checks, the parent records integer `smoke.version=2` for the current CLI grammar. History reports other integer versions as unsupported and blocks acceptance and removal. Even when only `verify.json` survives a failed publication, `dev runs show` and `logs` can identify an unsupported version. That diagnostic cannot establish completion or authorize cleanup. Preserve such evidence with its original checkout. No conversion runs. The parent hashes exactly `verification_mode`, `run_id`, `generation` and `smoke` using compact sorted ASCII-escaped JSON in UTF-8 without a newline. Both schema 1 originals carry the mode and lowercase SHA-256 before the full run fingerprint is computed. Test schema 2 remains independent of the execution fingerprint version. The offline reader checks both fields together or their complete absence in both originals. Only command history can verify the smoke result and completion.

New smoke uses `smoke.version=3` exclusively. Retained v2 and v3 records are read under the version bound to their own evidence. Preserve the 13-line first segment and the three groups of eight calls in total. The expected exits are 0/0/1/2/2/2/2/2. The unused stream must be empty on every v3 call. The seven text responses have independent byte expectations, including the blank line before Next on missing recipes and distinct usage for the final two cases. The LLVM plan retains structural JSON checks and final LF. A policy pass with exclusions leaves Full INCOMPLETE. Post-clean PENDING requires separate review.

Each N06 call records fixed arguments, expected exit, actual return or signal, timing, bounded observations and separate original stream lengths, SHA-256 and EOF flags. Partial collection differs from empty EOF and missing observations. The implementation uses reason codes only, with no free-form excerpt or raw N06 logs. The parent independently checks exact catalog and missing-recipe stream lengths and hashes using the saved Python version and architecture. Version 3 also checks exact parser diagnostics and usage. For LLVM, the parent checks whether compact JSON could fit the reported package count, mandatory names, target and observed stage structure. The checker reserves the last 20 seconds of the shared 600-second budget for recovery, response delivery and final checks. LLVM errors retain only fixed codes such as `TARGET_MISSING`, `TARGET_TYPE` or `PACKAGE_ORDER`. A valid response with control EOF preserves the observations even if the checker subsequently hangs, exits inconsistently or receives a signal. Such a termination fails N06. A missing checker frame can leave individual starts `UNOBSERVED`. Known unstarted calls remain `NOT_RUN`. A launch failure on the first probe is `BLOCKED`. An entered stage without a return is `NO_RETURN`. N07 installation, audit and case evidence remains available.

A valid first segment of `verify.log` gates publication of `run.json`. Its 13 JSON lines contain the N06 start, three group records with their eight calls and the parent outcome. The start and finish use Unix nanoseconds. Monotonic elapsed milliseconds exclude ordinary preflight. The segment includes the full candidate and ZIP identities, limits, expected criteria, process observations, stream measurements and recovery. No arbitrary child text is retained. The 16 MiB committed limit includes this segment and the later command details. The engine starts when that original is verified, potentially with zero installation children. The final record binds the first segment and full committed prefix. Only exclusive publication of a verified `complete.json` commits the result. A failure after a successful read can still prevent completion. Later damage blocks acceptance and removal. Never infer historical success from the first segment or two raw files alone.

At handoff and until first installation, the original grants and expiry must still match. Later an uninterrupted renewal for the same authority may change expiry within the original ceiling. Kervlo checks the previous deadline before applying a renewal, including for completed cases. Changes to scopes, targets, equipment or initial denials invalidate the run. Immediately before publishing integrated success, the parent checks the live authority again, then checks interruption. A prior engine or reader success and an existing verification record do not override a failed final check.

Preserve incomplete runs. Integrated commands record cumulative worker recovery separately from the frozen N06 and installation evidence. Any unproven recovery blocks removal, including retries with `--yes`. Preserve older integrated evidence missing these proofs for inspection. With zero originals, manual removal requires a committed smoke or handoff stop, no engine or reader, no installs, proven cleanup and expected empty paths. With just `run.json`, retain by default. Only a committed failure or interruption with proven engine entry, no return, no reader, verified workers and inventory, and proof that summary publication never began can qualify for separate manual approval. With both originals, apply all normal checks. A summary alone, partial publication, subsequent loss, uncertain ownership or conflicting recovery record blocks removal. Older tools cannot manage integrated evidence.

A single validated invoking HOME determines both directories. Keep the same HOME for subsequent lookup. The UTC ID and generation tie private role records together.

| Location | Contents |
| --- | --- |
| `~/kervlo-test-logs/ID` | Original reports, events, raw installation logs, diagnostic files, case logs, auxiliary evidence and command records |
| `~/kervlo-test-runs/ID` | Isolated home, installations, cache, transient test workspaces and auxiliary homes |

Both directories remain until explicitly removed unless routine automatic cleanup succeeds. A policy expiry outside the supported UTC date range appears as epoch seconds. Changing presentation leaves execution identity unchanged with identical inputs and engine. Changing the engine can change Build IDs.

Use `dev runs list`, `dev runs show ID` or `dev runs logs ID` without policy or installation checks. A successful lookup can show a failed, interrupted or indeterminate command. Missing completion or damaged mandatory evidence makes a modern result indeterminate. Full acceptance can be incomplete even with a committed local success. Legacy single-directory history keeps its original verdict when both originals match the legacy format. The history display recognizes early v1 journals without explicit tool availability or separate receipt meters. It derives tool availability from the recorded installation and checks earlier implicit builds against provenance and counts. Earlier writers forced failure on a failed post-test check but recorded only aggregate audits. History checks these totals and leaves ambiguous failure or interruption details unobserved. A preparation stop without a returned tool can never imply availability. The first unresolved terminal placeholder lacked an installation reference. A failed receipt could leave both build counts absent. These omissions remain unknown. For the earliest single-root acceptance v2 without either exclusion field, display derives the count from verified individual exclusions. Early v2 installations without provenance could fail verification without an evidence diagnostic. For an unlabeled single-root failure or interruption with a failed policy, history recognizes that incomplete installation independently of the presence of the exclusion count. It still verifies the child results, case outcomes and failed verdict. The same display view retains the original event, case and auxiliary log names. This display conversion is unavailable to independent certification and removal. A v1 all-enabled acceptance plan can skip a disabled package. Its actual ordered phases and skipped results must match. This plan earns no full-catalog exemption or independent local certification. Mixed generations, modes and schema types block removal. Early integrated failures show the failed phase, installation entry and child count. Inspect the verified `verify.log` when no text summary exists. A damaged row need not hide other log paths. An unknown affected count can accompany specific failures. Unbound skipped rows alone supply no failure example. For single-root records only the Meson build fixture used Ninja. For matching versioned registries, each case must reference its own required tools. A changed registry cannot impose new tool requirements on older evidence. Registry compatibility is a separate concern.

A list continues past inaccessible IDs and reports exit 1 if any ID or root could not be inspected. A readable indeterminate row does not by itself cause exit 1. History checks child activity before recognizing a successful report or waiving a cleanup receipt for a child that never started. Only documented result fields may extend the copied inputs. A legacy v2 acceptance summary must bind the entire run by fingerprint. The saved policy and full verdicts are separate. A plan rejected before any exemption is established can record a failed verdict with zero exemptions. A successful case requires execution, a passing post-test audit, confirmed cleanup and no denial or error. Installation-only history recomputes the execution fingerprint. Older single-root installation reports without a receipt status can still show the original result when their build, provenance, counts and cleanup agree. Mixed forms are rejected. Installation-only receipts require both job counts and the recorded Rust tool map. A reused primary dependency may have zero new builds. At each primary receipt the store must already have completed at least one build per distinct installed package, including reusable dependencies built before an earlier failure. Each successful auxiliary installation must build in its own fresh home under the same run. Implicit receipts cannot authorize a new purge. An existing approval still requires identical surviving entries. A removal preview checks the privacy of auxiliary roots before either home can be removed. A primary runner error precludes later installation attempts. Attachment records must agree with the completed prefix of the ordered primary audits. Split-root functional tests always record terminal attempt flags. Early single-root writers could retain only the first journal error or report a final validation error after copying the error list. Receipt checks cover primary and auxiliary installations, including those completed before a failure or interruption. Passing cases must refer to their successful installation. For v2, available tools must also match their source and patch digest. The original verdict must follow from the installation counts, runner errors, interruption and required tests. A later failure cannot erase the minimum audit work evidenced by earlier successful receipts and cases. Both history and local review reject an available tool with a failure, an interruption marker or an inconsistent receipt in either schema. An unavailable tool can retain a verified receipt after a stopped audit. Its receipt must still match the auxiliary installation. A recorded interruption during the auxiliary audit must agree with the tool outcome. The earlier format that did not return a tool event is recognized only when displaying history. A case stopped in selection can already have an audited installation. Cleanup errors in command, test or child diagnostics block removal even if a flag claims success. Immediate failure counts use the same validated JSON as history. A contradictory saved result or impossible child exit leaves the total unknown. A successful independent reread of a v1 local failure leaves its command status unchanged. Removal requires one matching cleanup record per planned test, even after failure or interruption. Without completion, an allowed log path can still be reported as present, missing or unsafe with identity unverified. Immediate failure hints omit files known never to have been created. History retains that distinction. A repeated clean after removal returns success without another prompt only after the remaining evidence and removal receipt pass verification.

Use `dev runs clean ID --dry-run` before removing a disposable environment with `dev runs clean ID`. Only `dev runs purge ID` also removes evidence. Each requires interactive confirmation or `-y` / `--yes`. Dry-run always wins. Keep other users of the isolated installation stopped. Locks coordinate cooperating commands. If deletion stops, preserve the private removal journal beside the environment directory. Inspect both paths and repeat the same operation with fresh approval. Never recreate missing markers. Unknown data, unconfirmed worker cleanup, changed identities or insufficient legacy provenance can block recovery. Legacy clean is refused. Legacy purge removes homes first. Removal errors use fixed descriptions so an unverified directory name is never copied from a filesystem exception. Purge compares surviving package diagnostics with the identities observed during parent collection, including intermediate directories. Missing optional package files need no deletion. A recorded host diagnostic still requires its exact inventory. Unidentified older host files or package diagnostics block fresh purge approval. Clean retains these files. There is no automatic expiry, upload or compression.

Until `run.json` is sealed, the saved selection is null. The prepared plan in memory cannot establish an observed installation or verification scope. For running or indeterminate verification, the validated root marker can identify `with_smoke` even when the phase and child count are unknown.

If publishing an integrated run or summary fails, inspect the publication diagnostic in the command output, `verify.log` or `verify.json` when available. It names the public file and operation. Each file can be not created, partial, confirmed or unknown at inspection. A confirmed original is distinct from command completion. History labels unbound diagnostics and shows current file health separately. Preserve both roots for inspection. A run with only the initial original needs recorded identities for any host diagnostics before removal. An older record without such proof cannot authorize removal of those files. Removal requires mode 0700 on each run root. New plans pin directory modes. Resume permits owner write added to subdirectories during an interrupted descent. Kervlo defers interrupts while retiring the last identity file and its root, including the final purge journal. The clean receipt write and readback also defer interrupts through retirement of the journal. A forced termination or storage error can still leave an unmarked directory. Preserve it for inspection. An empty name or matching inode cannot establish ownership alone.

A separate `complete.json` binds each command to its originals. Verify also records the closed `verify.log` prefix and binds `verify.json` by length and SHA-256. Raw publication alone cannot establish final success. A late optional removal failure leaves a warning and preserves the committed result. Automatic cleanup never purges logs.


### Reading developer outcomes

Verify checks the current policy after doctor, validates the ordered local plan before assigning an ID and checks the frozen grants again before launching the first install. A plan rejection leaves no ID. Stable uncommitted sources are allowed for development. Developer commands and their installation children compile engine modules from source. Before importing project modules, the parent and each installation child re-enter the dispatcher through the source loader. The measured entry file and compiled modules must match the bound engine snapshot. The initial interpreter bootstrap still assumes a trusted checkout. An invalid acceptance start, including host expiry during preparation, stops before publishing the plan or starting an installation. A change to the loaded reader or pinned inputs requires a fresh run.

| Observation | Record or exit |
| --- | --- |
| Reader accepted or rejected saved evidence | `PASS` / 0 or `FAIL` / 1, also the direct report command exit |
| Stage skipped or entered without returning | `NOT_RUN` / null or `NO_RETURN` / null |
| Command committed successfully | 0, even if optional cleanup later fails |
| Operational or publication failure | 1 |
| Invalid arguments or malformed ID | 2 |
| Handled interruption before commitment | 130 |
| Readable history, including INDETERMINATE | lookup 0, missing or ambiguous root 1 |

This excerpt illustrates a successful local verification with non-TTY stdout. The [stream rules](#developer-build-output) apply in all three modes.

```text
RUN_ID=20261230T120000Z-123456789abc
...
functional 27/27 required of 27
acceptance 29/29 required of 38
Initial exclusions 9/9
Policy PASS 56/56
Full INCOMPLETE 56/65
Saved report PASS
```

Use `dev runs logs ID` to check locations and missing files. For example, inspect `tests/llvm/lldb-attach.log` for an attach failure or `verify.log` for a reader rejection. Only validated full-request exclusions are omitted from affected counts. A focused Git selection with two initial denials fails at 2/4. A successful offline check of historical v1 evidence leaves the original failed command intact.

Failure details on stderr and in history identify the first affected target and up to two other examples. Target labels and reasons are filtered separately. Unknown options suppress positional conversion errors that might contain their values. A single safe option spelling can still appear in an unrecognized-option diagnostic. A focused Git denial keeps both git/https and git/ssh visible even when a reason must be withheld. The following illustrative excerpt describes an installation child. The command has its own exit code.

```text
Affected 1
install llvm staging_audit | child exit 1 | FAIL
See logs/llvm.log
See summary.txt
```

An auxiliary failure points to `auxiliary-NAME/logs/NAME.log`. Signals, interruptions, a child that never started and a child without a confirmed return have separate descriptions. An unavailable phase is omitted. Missing, replaced or unsafe logs can prevent a positive location hint.

A finished command can retain an installation row marked `RUNNING`. If the plan identifies the package, the child started and the runner recorded an error with no confirmed return, the initial diagnostics and history can show the following example.

```text
Affected unknown (unresolved results)
install llvm no confirmed child return | output monitoring failed
See logs/llvm.log
See summary.txt
```

For an auxiliary Ninja installation the corresponding hint is `See auxiliary-ninja/logs/ninja.log`. The error precedes ordinary unattempted packages. The raw child return observed after a stop request does not establish the installation outcome. A live lock prevents this post-run diagnosis. If a retained log is damaged, history can still identify the runner error from bound originals while reporting the log as unverified or unsafe and the command as `INDETERMINATE`.

For historical and current local acceptance, the affected count discounts only uniquely established initial exclusions from a full selection. Nine such exclusions and a single failed LLDB attach give `Affected 1`. Installation outcomes must agree with child starts, completion, exit codes, failed logs and all installation counts, including for installation-only runs. A missing or contradictory basis gives `Affected unknown` with available failure details. History uses saved evidence without invoking the reader or current policy. In acceptance v2, only `summary.json` under `tests` can contain `confirmed_labels`. A present list must exactly match the sorted confirmed cases. Earlier v2 reports may lack the list. Even an empty or null field is invalid anywhere in v1. The restriction covers nested objects in arrays, including case and installation records. A string mentioning the key remains ordinary text.

For example, a compatible historical v1 local run with 56 passes and nine verified initial denials retains command FAIL/1 and can pass independent review with exit 0. Its history can show the following lines.

```text
engine: required test evidence incomplete
Affected 0
summary.txt present (legacy, identity unverified)
```

A reader rejection also adds no failed installation or test by itself. Look for `See verify.log` when its original prefix verifies. If one report says acceptance and the other functional, expect `Affected unknown (incomplete or inconsistent saved evidence)`. Available failure examples remain visible. The history command does not rerun the reader.

The count also depends on every planned row having a supported outcome. If a historical LLDB attach row loses its status, the total is unknown even if all other non-excluded cases passed. A separate observed failure can still appear among up to three examples. An interrupted installation receipt requires a signal or the recorded unexpected receipt interruption. An interrupted audit meter requires a recorded signal. A serial audit phase can leave at most one unfinished attempt. A final signal alone cannot replace a missing receipt outcome for an otherwise successful child. A primary runner error prevents attachment, tool preparation and test execution. A failed installation without a runner error can still leave other targets available. A denial during case authorization or use requires the first loss observation. Each scope must retain a public target or a missing value. Host loss can leave the entire current map empty. A v2 observation cannot predate planning. After a failed post-test audit or unconfirmed cleanup, later cases can only record the stop or remain unresolved. A v2 case already blocked during installation or tool preparation cannot reach execution. An explicit attempt requires execution or the use of a bound transfer input during prerequisites. Workspace setup is earlier than either point. An explicit null status on an unresolved case gives `Affected unknown (unresolved results)`. Neither form counts as a pass or an additional failure. With a complete record and only LLDB attach failing, expect `Affected 1` and, for a verified split run, `See tests/llvm/lldb-attach.log`. A legacy file can show only `present (legacy, identity unverified)`.

A v1 acceptance journal may contain terminal events with boolean attempt flags alongside an unresolved placeholder without that flag. The placeholder must match its planned position, run and exact producer fields. History checks attempt consistency across the terminal events alone. With nine proven initial exclusions and one unresolved result, expect `Affected unknown (unresolved results)`. With no other failures, the summary is the fallback. A separate failed case remains visible. This history rule does not relax independent review.

For v1 acceptance, history checks the saved identities, full selection and ordered cases before confirming each denial against its own grants, terminal event and installation. If a former PASS for `llvm/lldb-attach` loses its `status` key, or a terminal event has its status changed to null, the total is unreliable. With nine intact denials and no separate failure, the diagnostic can read as follows.

```text
Affected unknown (incomplete or inconsistent saved evidence)
summary.txt present (legacy, identity unverified)
```

A separate failure such as `llvm/lldb-launch` still appears first, with the actual availability of `tests/llvm/lldb-launch.log` followed by the summary. A legacy path can establish presence only. The file inventory in `dev runs logs` may include other paths without identifying them as failures.

The older format can omit `attempted` on every terminal event. Once flags are present, each terminal needs a boolean and a denial requires `false`. Partial omissions, a value such as `0` or a NOT_RUN with `true` leave the total unknown. A disputed initial denial produces `Some initial denials could not be verified`. It establishes neither an exclusion nor an observed failure. Other independently proven denials stay out of the examples.

In v1 acceptance history, both the case reason and the first denial must read exactly `missing or changed authorization: case` for an initial exclusion. Even one trailing space on the `git/https` case leaves that denial unverified. If the other eight exclusions are intact and there are no separate failures, expect the following diagnostic with a retained summary.

```text
Affected unknown (incomplete or inconsistent saved evidence)
Some initial denials could not be verified
summary.txt present (legacy, identity unverified)
```

The disputed case stays in the raw NOT_RUN count. Its log may appear in the inventory. If LLDB attach also failed, the first failure hint points to `tests/llvm/lldb-attach.log` and reports its availability.

A case can have an initial denial and still stop earlier in selection. History checks `interrupted before case` against the recorded interruption, `runner stopped` against the test journal and command error, and `target installation failed` against the same package's failed installation and missing installation reference. A reason alone cannot establish any of these causes.

In a serial v1 run, a signal during summary publication can leave the command INTERRUPTED (130) with `Affected 0` if all the denials are intact. Suppose `wget/ftp` instead says `interrupted before case` but `wget/archive` subsequently passed. That later execution contradicts a global stop. Expect the same unknown total and unverified denial warning shown above. With no other failures, the first hint is `summary.txt`. A readable history query still returns 0.

History uses saved case order across packages. An earlier pass leaves a later stop possible. A later validated pass, or a later documented attempt in journals with attempt flags, rules out a global stop at the disputed case. A final validation error such as `final source inputs validation failed: ValueError` cannot establish a runner stop by itself. A genuine first runner error remains relevant if a later validation fails or a signal arrives. A failed target installation remains specific to that package even when another package subsequently passes.

For example, suppose a v2 summary records 55 passes and one additional acceptance failure. Changing just the LLDB attach row to PASS contradicts those totals. Expect `Affected unknown (incomplete or inconsistent saved evidence)`, even if all remaining rows passed or were valid initial denials. History compares the raw counts for each planned level, including denials as NOT_RUN, before selecting examples. It cannot infer a particular failed case or log from an aggregate alone.

Completion uses exclusive rename on Linux or macOS. Missing platform support prevents commitment. Installation logs, event files and case logs are indexed from creation even on failure or interruption. A missing binding or changed mandatory log makes the command indeterminate. Raw status remains visible separately. Optional diagnostic loss does not invalidate a completed command. Installation-only and functional runs have no local acceptance reread. Historical fixture identities may lack enough detail to establish compatibility. Changes to probes, levels, grants, targets or tool requirements can prevent current rereading without changing the stored verdict.

Channel setup precedes creation of each installation log. The auxiliary event file can already exist when channel setup fails. An opened package log can also outlive a failed spawn. Registration starts immediately after exclusive creation. If the last authorization denies an auxiliary installation before launch, the runner closes and verifies its opened log and reports the tool as unavailable without recording a child start. Failure to confirm that handle prevents commitment and automatic cleanup. An existing file at the same path cannot complete registration later. Check the creation index and per-installation records separately. Later loss of either registered writer makes modern history indeterminate even on a failed or interrupted run.

For both primary and auxiliary installations, Kervlo compares the opened log against the bytes written by the runner. A short, intact log from a failed or interrupted child is valid evidence. Different bytes, even on the same inode, leave the writer unconfirmed. Expect no completion record, no trusted log hint and no automatic cleanup. The command returns 1, or 130 for a handled interruption. Preserve both roots. History shows `INDETERMINATE` and neither clean nor purge can authorize removal from those incomplete records.

Purge checks both roots before deleting the environment. Build evidence cannot include verification files. Test and auxiliary paths must correspond to the recorded selection and reached stages. A pre-engine failure without originals requires a verified completion explaining their absence, no started engine, matching role markers and an empty environment. Preserve ambiguous remains for inspection. Recovery rechecks surviving objects and reacquires existing exclusive store locks without creating replacements. Use `dev runs show ID` for the last verified phase and remaining paths. Stop other users, preview the same operation and give fresh approval. A missing or changed lock with surviving payload blocks retry. Never use purge to recover a failed clean. An optional cleanup warning may extend the original verified log prefix only while it is still intact.

A damaged or contradictory `clean.json` leaves environment status unknown. Readable history still exits 0 and reports the command independently. Preserve both paths. Approval cannot override this error. A verified clean receipt with the environment absent allows a repeated clean to return 0 without prompting.

For a pre-engine failure, the first check requires the empty internal `logs/` and all command-specific files. A new removal journal binds the verified completion to the original inventory and phase. Only an approved purge already in its logs phase with the environment gone can resume after removing that directory or either verify file in any order. The completion stays until those files are gone. The role marker comes last. Missing proof in an older journal can block recovery. Neither lookup nor preview repairs a run.

### File status and interrupted removal

A `See` hint requires a verified file. Credential-like identifiers are withheld from log names as well as failure details. This includes common service token prefixes and long uninterrupted alphanumeric strings. A long ordinary identifier can also be withheld. The same rule covers developer command errors after parsing, including unknown package names. File status checks still use the original names. For example, `logs/llvm.log not created` can follow channel setup failure even if an unrelated file appears later. A registered file can be `missing` or `changed or unsafe`. Incomplete bindings give `identity unverified`. A verified `summary.txt` remains useful after damage to a sibling file. Its entire length and digest must match. For `verify.log`, the original identity and committed prefix must match. A safe cleanup warning can follow that prefix.

For example, after a committed reader rejection, losing just `run.json` leaves the command `INDETERMINATE`. A readable root still allows history lookup with exit 0. With the command and verification records bound and both outputs intact, the reader log keeps priority for inspection. The detail can include these lines.

```text
Evidence issue complete.json / run.json missing
See verify.log
See summary.txt
```

A truncated reader log instead gives `verify.log changed or unsafe` while an intact summary remains available. If only the summary changes, the reader log can still verify. A mismatch between `verify.json` and `complete.json` prevents both hints. Individual file checks cannot restore an overall verdict or authorize cleanup.

If optional cleanup stops just after removing the isolated home, the committed command still returns 0. Look on stderr for the last verified phase and remaining environment. An intact log can receive the same warning. Preserve both locations when identity is uncertain.

For a disposable run already cleaned before purge, interruption after removing `clean.json` can leave only logs. For example, use the following read-only steps with the full ID.

```bash
id=20261230T120000Z-123456789abc
./bin/kervlo dev runs show "$id"
./bin/kervlo dev runs purge "$id" --dry-run
```

Expect phase `logs`, the absent environment and the remaining log root and entry count. Check the preview before giving fresh approval with `./bin/kervlo dev runs purge "$id"`. Recovery requires the original clean proof bound to the approved inventory, the same generation, an absent environment and unchanged survivors. A reappearing environment, changed object or insufficient older journal blocks removal. Never use this purge example for the combined verification evidence.

### Declarative tests on a dedicated host

`dev build` without names and `dev build --all` select the same enabled public and private packages. Spell out `--all`, `--functional` and `--acceptance`. Combining names with all or combining levels is a usage error (2). Leave out both levels for ordinary installs without any test policy, test workspace or helper installation. The extended levels require the full TOML catalog from N05 and a separately authorized, isolated test host. All levels pin the entire catalog, engine and relevant patches. A changed input stops the run. Keep the reports and use a fresh run after restoring the reviewed sources.

Functional selection runs only the first level. Acceptance selection runs the functional phase first and then additional cases, each once. For example, `kervlo dev build repo --acceptance` tests just Repo after installing its dependencies. `kervlo dev build meson --acceptance` may install Ninja once under a separate auxiliary HOME if authorized and absent from the primary plan. A failed primary tool cannot be replaced by a host executable or retried by the test runner.

#### Quick start on a dedicated Linux host

From a trusted checkout, use Python 3.11+ as the dedicated test account. Choose a lifetime long enough for installation and testing. The clock starts at generation. The following command installs a private policy without `sudo`. It grants loopback transfers, terminal and locale checks, and LLDB launch and attach to a dedicated child. Use it only where these operations are authorized.

```bash
python3 -I -S -B tools/kervlo_policy.py local --hours 24 --install
```

For a draft only, replace `--install` with `--output "$HOME/build-test.local.json"`. Keep drafts and completed equipment files outside the checkout. Use `--locale` or `--term` to select an installed non-C UTF-8 locale or terminal entry. The tool neither provisions services nor changes OS security settings.

Package builds can require network access. The operator must approve a dedicated non-root account on physical glibc Linux x86-64 or ARM64. Kervlo checks observable prerequisites and the existing standard local policy. It cannot attest physical hardware. It never renews or issues a policy during execution. Routine verification permits uncommitted changes. The [Epic #9 candidate procedure](dev-verification.md) records the earlier handoff. For an authorized integrated check of a clean candidate, run `./bin/kervlo dev verify --with-smoke` and save the exit status immediately. Alternatively, use this wrapper **instead of** the one-line call. Keep the streams separate in private locations outside the checkout, both managed roots and the temporary copy.

```bash
(
    verify_status=0
    ./bin/kervlo dev verify --with-smoke || verify_status=$?
    (printf 'Integrated verification exit %d\n' "$verify_status" >&2) || :
    exit "$verify_status"
)
```

The caller must preserve the subshell status immediately as well. Never mask a nonzero exit. The [AD57 exception and post-clean check](dev-verification.md#accepting-evidence-under-ad57-b) applied only to that historical handoff. Record any missing observation explicitly. Keep operator observations outside the command records.

Use the full ID printed by this invocation. Set `RUN="$HOME/kervlo-test-logs/$id"`. Confirm the engine and saved-report codes in `verify.json`, the matching completion and the actual shell result. All three codes must be zero. Require 26 successful installs, 27 functional passes, and 29 approved additional passes including LLDB launch and attach. The additional phase still has 38 planned cases. Preserve each pass with `attempted=true` and each expected denial with `NOT_RUN`, `attempted=false` and its original reason.

#### Acceptance verdicts and automation

Omitted names, `--all` and all 26 distinct names in any order request the full catalog. Installed dependencies do not extend a focused request. The command can succeed with exclusions only for these two verified Linux x86_64 or arm64 profiles on a complete plan.

| Request and evidence | Additional approved / planned coverage | Policy | Full acceptance | Exit |
|---|---|---|---|---|
| Standard local | 29/29 and 29/38 | PASS 56/56 | INCOMPLETE 56/65 | 0 |
| Local mirror including Repo | 30/30 and 30/38 | PASS 57/57 | INCOMPLETE 57/65 | 0 |
| Supported Linux all profile | 38/38 and 38/38 | PASS 65/65 | PASS 65/65 | 0 |
| Git with all four passes | 3/3 and 3/3 | PASS 4/4 | NOT_EVALUATED | 0 |
| Git under standard local | 1/3 and 1/3 | FAIL 2/4 | NOT_EVALUATED | 1 |
| Full run with a required failure or invalid evidence | See case records | FAIL | FAIL | 1 |

The standard `n07-linux-local` exclusions are `cmake/https`, `libcurl/transfer`, `git/https`, `git/ssh`, `libssh2/sftp`, `mc/sftp`, `repo/client`, `wget/tls` and `wget/ftp`. The `n07-linux-local-mirror` profile requires a passing `repo/client`. Only exact planning denials qualify. A changed grant, later expiry, missing equipment or failed cleanup cannot add an exclusion. Focused requests, macOS and custom policies require every requested case. An unregistered policy cannot certify the full catalog. An empty scope never passes.

Both JSON documents keep top-level schema 1. New acceptance sections use `tests.schema = 2`. The initial `run.json` selection includes the authority digest and stable planning denials by case. The entire selection feeds `execution_fingerprint`. Identical inputs, policy and options give the same execution fingerprint across runs. Omitted names and `--all` are equivalent. Explicit requests retain their order.

For v2, top-level `planning.checked` records the common observation time and `planning.start` records the later run start on the same policy clock. Both are Unix seconds with fractional precision. The UTC rendering of the start uses milliseconds in `started_at`. With no denials, `tests.denials` is an empty object and both readings remain present. The original `entrypoint` and these times are outside the selection. The summary binds the complete original run through `tests.run_fingerprint`.

`tests.policy_result.excluded` is the planned exemption count. `tests.confirmed_exclusions` counts unique unattempted selection records that match their original planning denial, including the reason, targets and time. For standard local, expect 9/9. If installation was interrupted and all nine ended for that reason, the count is 0/9. One unrelated omission among the nine gives 8/9. A later interruption preserves already confirmed exclusions. Focused requests have zero exemptions.

A focused request still records every initial denial in the selection and the phase totals. For example, under standard local policy, Git's commit and roundtrip pass while HTTPS and SSH retain their planning reasons and `NOT_RUN` status. With complete evidence this gives policy FAIL 2/4, zero planned and confirmed exemptions, full acceptance `NOT_EVALUATED` and exit 1. The summary omits `tests.evidence_error` in this case. All receipts, terminal records and audits still undergo validation. History compares each denial against the saved planning observation even when it earns no exemption or another case fails. An interruption or installation failure can take precedence in the displayed reason without changing the original denial. A final signal cannot justify an earlier global stop followed by more case execution. A missing tool outcome requires a stop before case execution. A denied tool can have an outcome without any auxiliary installation.

Top-level `attempted` counts installation starts. Top-level `summary.json` status records the engine result. In `summary.json`, `tests.success` requires every planned case, so it remains false on local success. The original `tests.counts` denominators include denied cases. Package `policy_exclusions` and functional-only `tests.exclusions` are separate. For example, disabling an independent package can leave fewer enabled targets in a full build. A rejected full selection records the enabled test rows and skipped package, grants zero exemptions and retains the 65-case policy denominator. It cannot certify the full plan.

For full-coverage automation, capture `build_status` from a separately authorized `dev build --all --acceptance` and use that invocation’s log directory as `RUN`. Require the actual build exit 0 and inspect the saved verdict for the same run. For a job requiring full coverage, apply this additional check to the trusted summary. Local success alone establishes neither full acceptance nor release readiness.

```bash
test "$build_status" -eq 0 && python3 -I -S -B - "$RUN/summary.json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as stream:
    report = json.load(stream)
tests = report["tests"]
sys.exit(0 if report["status"] == "PASS" and tests["schema"] == 2
         and tests["policy_result"]["status"] == "PASS" and tests["success"] is True
         and tests["full_acceptance"] == {"status": "PASS", "passed": 65, "required": 65} else 1)
PY
```

`report-local` reviews full Linux local and mirror runs only. It checks the recorded plan, fingerprints, receipts, tool references, attempts, audits, cleanup and totals against the registry. For v2 it validates full installation provenance, the original Python and install command, options and relative log name. Primary and auxiliary installation records must identify Python 3.11 or later in the 3.x series. The Python path in each record must match the run and its install command by lexical comparison. For general offline diagnosis the reader can use a different Python version. For official evidence use the original absolute Python and matching candidate as shown by `dev runs show ID`.

Only successful v2 receipts for managed tools required by the selected fixtures carry `tool_inputs_digest`. Its SHA-256 must match the recorded tool sources and patches. Other installation rows and all historical v1 receipts must omit the key, even when its value would be null. These checks do not open or execute recorded paths. You can review copies of the two JSON files together without the original host, current policy or an unexpired grant today. Keep the original paths inside the records. The hashes check consistency and cannot authenticate a pair of deliberately rewritten files.

Historical schema-1 local evidence retains command FAIL, reason `required test evidence incomplete` and exit 1. Valid historical local review still returns 0. Only v1 can omit `attempted` on every case. Once present it must be a correct boolean on every row. A historical review does not establish a new run. History labels early v1 results without recorded worker recovery as historical outcomes only. Recognizing those journals for display cannot establish recovery or authorize removal.

On the new Vim installation, inspect the actual executable listed under the Vim result's prefix.

```bash
VIM=$(python3 -I -S -B -c 'import json, sys; print(next(r["prefix"] for r in json.load(open(sys.argv[1]))["results"] if r["package"] == "vim") + "/bin/vim")' "$RUN/summary.json")
readelf -d "$VIM" | grep -E 'NEEDED|RPATH|RUNPATH'
strings "$VIM" | grep -E -- '-ffile-prefix-map=| -c -I'
```

Check the displayed compilation flags for the run's temporary workspace. Check dynamic entries separately against the installed Vim, ncurses and Lua paths. Inspect the run's console and package logs when the optional csh interpreter is absent. Each build and helper should have one console warning and a final count of additional observations. Seven observations yield one warning and six repeats. The package log retains every child observation. Confirm that receipt, attachment and before/after integrity checks all completed in the same summary.

For a focused retry, use `./bin/kervlo dev build vim tmux --acceptance`. Inspect `logs/vim.log` for configure errors and `tests/tmux/session.log` or `tests/tmux/panes.log` for cleanup errors. After each private server exits successfully, the runner accepts an absent socket or removes its verified leftover socket in the original private directory. A changed socket or directory stops the run. Inspect the named resource before reusing the account. Never delete all `/tmp/kv-*` directories.

To check the local acceptance probes for CMake, LLVM, Midnight Commander and Wget together, run `./bin/kervlo dev build cmake llvm mc wget --acceptance --diagnostics`. Any focused denial fails the request. Use `report-local` only for a full 26-package run.

| Case log under `tests/` | What to check |
|---|---|
| `cmake/package.log` | CTest must report one passing `value` test with output `42` in JUnit XML. CPack must then produce the expected ZIP contents. |
| `llvm/lldb-attach.log` | On Linux with Yama scope 1 the dedicated target authorizes the verified LLDB process and its descendants for the attach test. It clears this permission on resumption. Inspect `ptrace_scope`, `debug_stage` and `ptrace_scope_error` if available. Keep the system policy in force. |
| `mc/editor.log` | Each editor, help and panel transition has a 20-second limit within the existing 180-second case budget. A failed transition records the pending `pty_stage`, `last_completed` and `stage_seconds`. |
| `wget/archive.log` | The plain and compressed WARC commands use `TMPDIR=.` in the verified private working directory to fit Wget's temporary filename limit. This change is local to those two child commands. |

LLDB classifies only error lines between the launch or attach request and its next prompt. A confirmed permission refusal, an explicit Linux ptrace policy rejection, another debugger error, and an unconfirmed stop have separate diagnostics. Earlier output stays available for final stack and resume checks.

The JSON `observations` record command stages, exit codes, output byte counts and a fixed `failure_kind` for unexpected exits. The diagnostics omit raw streams, terminal input and command arguments. An accepted nonzero exit in a negative test is still evaluated against that test's own assertions.

Use `zlib` for just the two zlib cases. To add a signed local Repo mirror to `local`, pass `--repo-equipment FILE` with only the completed `repo/client` entry. For all 65 cases, complete a private copy of the [equipment template](../tools/kervlo_equipment.example.json) and use `all --equipment FILE`. Set `redirect_blocked` to 1 only after enforcing the required filtering.

Equipment JSON has a 1 MiB limit. Each saved report has a 16 MiB limit. Supply regular UTF-8 JSON files with unique keys. Generation checks equipment files and their parent directories, the private key mode, the GnuPG executable and the Repo mirror directories. The runner checks authorization and binds fresh inputs at use.

#### Policy locations and precedence

The root-owned system policy at `/etc/kervlo/build-test.json` (physical `/private/etc/kervlo/build-test.json` on macOS) takes precedence. Every parent must be a root-owned real directory without group or other write permission. An invalid, inaccessible, expired or wrong-UID system policy blocks the run. macOS requires the system policy.

Only when the system policy is absent can a Linux operator authorize the dedicated account through `~/.config/kervlo/build-test.json`. The runner and installer use the account database home, ignoring `HOME` and `XDG_CONFIG_HOME` for policy lookup. The account must own its home, `.config`, the private `kervlo` directory (0700) and the file (0600). Use real directories with trusted owners and no group or other write permissions. Both policies require a single-link regular UTF-8 file up to 1 MiB without special or group/other write bits.

The `--install` option refuses to overwrite any policy. To retire a user policy, stop active runs, verify the account file and move it aside. Run the installer again for a new lifetime. The run records `tests.policy_source` as `user` or `system`. A change of policy path during a run revokes authorization even if the policy IDs match. The CLI has no policy override.

The following expired example illustrates the shape only.

```json
{
  "schema": 1, "uid": 1001, "id": "test-vm", "dedicated": true, "expires": 1600000000,
  "cases": {
    "git/commit": {"scopes": {"case": "local"}, "expires": 1600000000},
    "meson/build": {"scopes": {"case": "builder"}, "expires": 1600000000}
  }
}
```

Use the dedicated non-root account's UID, Unix expiry seconds and public identifiers for the policy and each target. Each case needs a `case` grant. Terminal, transfer and debugger probes also require a scope with the probe name. MC SFTP and the terminfo query need terminal permission. Gettext translation needs locale permission. Authorize debugger launch and attach separately by case ID. Missing grants, changed equipment or an expired grant block use for the rest of the run. Later grants or renewals cannot expand the original approval. Missing dedicated-host permission prevents the extended run entirely.

Use an optional per-case `equipment` object containing strings and integers only. Keep secrets out of policy fields, use canonical paths to dedicated files with trusted parents, and restrict one-time private keys to mode 0600 under the dedicated UID. Isolate the account from personal agents, existing settings and user resources. The VM or host must block off-target traffic including redirected and passive data connections and enforce disk and process quotas. The test workspace alone cannot enforce those boundaries.

| Cases | Equipment fields and requirements |
|---|---|
| Terminal and translation | Terminal cases use the authorized `term` (default xterm). The ncurses terminal-db query needs only a system entry. Wide-screen and interactive probes also need a working UTF-8 `locale` (default en_US.UTF-8). Translation needs its own locale. |
| Wget HTTP and WARC | Single-use internal loopback listener. No external server. |
| HTTPS, FTP and SSH services | Literal IPv4 `host` and integer `port`. Supply `ca` for HTTPS. Wget and CMake expect the `sha256` of /fixture, libcurl the digest of /. Wget TLS also needs `wrong_ca`. Use `redirect_blocked = 1` only with enforced filtering for FTP, CMake HTTPS and Repo client initialization. |
| Git HTTPS and SSH | Serve /fixture.git. Supply the expected `commit` for HTTPS or the expected `tree`, `user`, `key`, `known_hosts` and `wrong_hosts` for SSH. Use two distinct dedicated Ed25519 pins. |
| SFTP | Supply `user` and `key`. For libssh2 provide the server key `fingerprint` as lowercase SHA-256 hex and disposable storage. For MC supply `known_hosts` and `sha256` for the sole file note in a read-only test account. |
| Repo client | A local `mirror` containing bare repositories `repo.git` and `manifest.git`, signed `tag`, expected `commit`, `release_keys` and uppercase `signer` fingerprint. Provide GnuPG separately. Set the optional equipment field `gpg` to its trusted absolute executable path if outside the system search path. The launcher registration signature is independent. |

Terminal checks read one compiled entry in `/usr/share/terminfo`, `/lib/terminfo`, then `/etc/terminfo` order. The probe supports character and hexadecimal leaf directories and 16-bit or 32-bit little-endian terminfo numbers. Following ncurses 6.6 `term(5)`, it accepts up to 128 bytes of names including the terminator, 4096 bytes for legacy entries and 32768 for extended entries. Either numeric width can carry extended storage. The probe expects packed extended values and names and reads at most 32769 bytes. It checks positive columns and cursor addressing for lookup, or a clear-screen string for wide and interactive cases. Missing capabilities in the first entry, ambiguous layouts, hashed databases and unsupported formats are unavailable. The probe tracks the original aliases, directories and file metadata across reauthorization and a bounded nonblocking descriptor read. It rejects observed replacement or unsafe paths. These repeated checks cannot eliminate filesystem races. No host fallback or search override is used. An inaccessible entry is unavailable. The managed ncurses probes compare the selected capability bytes and, for lookup, the unadjusted column count. A rejection or mismatch fails the case.

A same-identity renewal observed strictly before the previous host deadline can extend it up to the original plan expiry. Reaching the deadline, including during approval logging or resource setup, blocks all pending cases. Restoring the policy cannot undo a loss. Individual grant expiry blocks only that case.

Each installation child reports worker cleanup separately from input integrity and build counts. An unconfirmed cleanup or invalid child message stops new primary installations, auxiliary work and cases. The parent retains the observed exit and evidence. An ordinary build failure with confirmed cleanup allows independent work to continue. A successful receipt requires affirmative cleanup evidence.

Extended `run.json` freezes its tests section (functional schema 1, acceptance schema 2) before installation. A dedicated child channel supplies the exact reference. The runner rechecks the store, profile, sources, providers and permissions. The 180-second budget starts after the pre-case installation audit and includes authorization, setup and execution. Mandatory cleanup and the final audit may extend elapsed time. Output is limited to 8 MiB and evidence logs to 256 KiB. Each file is subject to the stricter of inherited limits and 256 MiB, with periodic aggregate workspace checks. Launcher setup and exec errors fail independently of the expected command exit.

Each started tool preparation produces one tool outcome in `tests.tools` and the test journal when writable. A verified auxiliary receipt may survive interruption or audit failure without making the tool available. Publication errors stop further execution. The first runner failure stays in `tests.runner_error`. The ordered, distinct `tests.runner_errors` also include final validation failures.

The summary field `tests.integrity_audits` aggregates attempts, completed checks, bytes sent to the stream hash, monotonic elapsed nanoseconds and any interruption location by phase. Primary and auxiliary receipt checks have separate phases `primary_receipt` and `auxiliary_receipt`. A child exit and its `receipt_status` are independent. An interrupted receipt never supplies a verified build. If the child sent a complete confirmation before a stop or failed validation, unverified_reply can preserve its completed count and cleanup claim. Neither value proves a receipt or authorizes removal. Neither can accompany an accepted receipt in history or an independent review. The child exit and receipt outcome stay visible even when the error text is withheld. A child can exit 0 before receipt validation fails or is interrupted. Keep the child result and count the affected primary or auxiliary installation once, with the separate receipt status and its log. A late interruption after a verified receipt does not itself add a failed installation. Case evidence records `post_audit` separately from cleanup and retains distinct runner failures in `tests.runner_errors`. Attachment and before/after checks each reopen the store and verify the full runtime closure. For eight successful LLVM cases expect 1 + 16 full checks, excluding child work. Source and policy rechecks do not replace them. Locks exclude cooperating writers only. Hashing checks cancellation every MiB and inspection waits poll every 200 ms. Filesystem calls and bounded host probes may delay interruption.

Preserve `tests/events.jsonl` and `tests/NAME/ID.log` with the summaries. The tests summary uses the same tests version as the plan and includes per-level counts, tool evidence and case results. A missing or inconsistent result stays unresolved. A successful install remains successful when a test fails. Verified policy success returns 0, unsatisfied requirements or runner failures return 1, and handled interruptions return 130. Inspect any unconfirmed cleanup in the dedicated environment before reuse. See [N04 evidence](n04-evidence.md) for verification boundaries.

### Installation-only examples

Use a suitable non-root native environment.

```bash
kervlo dev build git repo
kervlo dev build
kervlo dev build --diagnostics
kervlo dev build llvm -j 8 --link-jobs 2
```

The runner plans the selected packages and all their build and runtime dependencies in deterministic dependency-first order. With no names it selects the available catalog and records independent disabled recipes as `SKIPPED`. Unknown or explicitly disabled names, missing or disabled dependencies, cycles and an empty executable plan fail before run creation. Invalid or duplicate names are CLI errors.

Each run creates a private environment under `~/kervlo-test-runs/`. Inside a run, only `ID/home` and `ID/auxiliary-PACKAGE/home` are installation homes. The run root and evidence paths, including logs in older single-root runs, cannot serve as `HOME`. Ordinary `install` commands use that run's `home/.local/kervlo/` and `home/.cache/kervlo/`, so they can share dependencies within the run. Previous runs, the real store and cache, the user's active profile and shell configuration stay separate. The same selected Python executes the CLI engine from the invoking directory with system PATH, the original Rust discovery selectors and existing job/LLVM overrides. A missing Rust toolchain affects only recipes that need it. Path and environment isolation still lets trusted upstream code run with the user's permissions.

The runner checks the isolated store and cache immediately before launching each child, periodically while it runs and again after it exits. It remembers directory identities and the first valid store generation, store owner and cache owner markers separately for the run. It checks their contents, file identities, modes, owners and change and modification times. Missing roots are allowed until first observed. Only a running child may have a new root awaiting its first complete marker. The parent creates no store or cache markers and a run may finish without a cache.

A changed directory or a replaced, rewritten or missing pinned marker is a runner error. No further child starts after detection. Confirmed results remain in the report and unstarted packages remain `NOT_RUN`. Checks are periodic and cannot detect every change between observations.

An attempt counts only when the child process is created. A normal exit establishes `PASS` or `FAIL`, including an activation failure after publication. Preparation and launch failures leave the package `NOT_RUN`. User interruption of an active child gives `INTERRUPTED`. Runner-enforced shutdown leaves an unconfirmed outcome `RUNNING` with unresolved completion and any observed exit code. Source, reporting and provenance errors can fail the run while preserving an already observed package result. The runner continues after ordinary install failures. Later dependency reuse or rebuilding leaves earlier outcomes intact.

| File | Contents |
| --- | --- |
| `run.json` | Run, host, selected Python, both fingerprints, options, plan and exclusions |
| `logs/NAME.log` | Command, available timing and outcome data, and raw merged stdout/stderr |
| `results.jsonl` | Flushed start and finish events. A start without a finish establishes only that the child started. |
| `summary.json`, `summary.txt` | Results, actual durations and exit codes where available, counts, failed logs and runner errors from one model |
| `diagnostics/host.json` | Start-of-run platform, kernel, distribution or macOS version, selected Python, available compiler/linker/SDK or glibc and GCC data, and job settings observed before installation |
| `diagnostics/NAME/metadata.json` | Attempted package, failing build when known, failure phase, dependency identities, selected worker settings, retained files and collection warnings |
| `diagnostics/NAME/work/` | Selected configuration diagnostics arranged by path relative to the worker workspace |
| `diagnostics/NAME/audit.json` | Failed binary inspection rule, relative path and expected architecture where available, original error and bounded readelf or otool output |

The child reports its exact installation over a private socket. The parent checks the record for the build ID, recorded job counts and Rust tool data. Each attempted request reports new builds started and builds completed separately. An unavailable count is null. A child can start each node at most once. In dependency order, primary child number N can build at most the first N nodes. Serial execution leaves at most one unfinished build. History limits each child to the number of nodes in its primary or auxiliary plan. The complete recipe catalog does not expand that plan. A reported preflight failure starts zero builds. Missing optional diagnostics leave the counts unchanged. A recorded phase that contradicts the counts prevents confirmation. Acquisition, build steps, staging and publication must still have one unfinished build. The last scratch cleanup marker can span the completion increment. Reused builds retain historic provenance. Both full and compact receipts must keep Cargo and rustc together, in the same recorded directory with matching release series, matching channels when both are explicit and the recorded native target. Git 2.56.1 requires this pair. The source fingerprint covers the launcher, engine, complete recipe catalog and version-specific patches in the selected plan. With `execution_version=2` in both originals, the execution fingerprint adds requested names, plan, exclusions, job settings and LLVM target. Diagnostics remain in the original options and actual installation arguments. Changing diagnostics, progress, verification mode, run ID or timestamps alone leaves the fingerprint unchanged. Untagged pairs use the original rule including diagnostics. Mixed or unknown versions fail validation. Both are report metadata outside package identity. The runner compares sources before and after attempts and can miss a change reverted between comparisons. Git HEAD, tree and dirty state are best-effort observations. Only pinned clean candidates can supply official evidence.

Failed attempts collect diagnostics by default. `--diagnostics` still requests the advisory native binary path scan during installed verification. The install child saves evidence before cleaning its worker scratch directory. For an audit failure it inspects the offending file while the staging or installed image is still accessible, without running the file. If a requested install fails while building a dependency, the directory follows the attempted name from the summary and `failed_build` identifies the dependency. A failure in a shared phase, such as cache setup or activation, records no failing build. Evidence collection applies only to the single-package `install NAME` the runner issues. Worker launch settings and the last command checkpoint are separate from start-of-run host observations. The engine captures the operation, output directory and allowed environment values in memory immediately before launching a command. Unavailable host observations appear as empty fields with warnings when applicable.

The collector looks for nested Autotools `config.log` files, CMake `CMakeCache.txt` and `CMakeFiles/CMakeConfigureLog.yaml`, `CMakeError.log` or `CMakeOutput.log`, and Meson `meson-logs/meson-log.txt` and `meson-info/intro-buildoptions.json`. LLVM examples include `work/stage-3/CMakeCache.txt` and the cache or log at each nested compiler-rt, runtimes or builtins path. Successful installs keep their ordinary package log and provenance. Failure evidence excludes whole trees, objects and libraries.

Collection allows up to 64 configuration files, 2 MiB per file and 16 MiB of configuration evidence per attempt. It scans to 24 relative path components, with up to 150,000 entries for each usual build or source root and for the remaining workspace, and a 10-second scan budget. Work HOME, temporary tool directories and LLVM bootstrap installation trees are skipped. Metadata output has a separate limit, with up to 48 KiB from the binary inspection tool. Missing optional files are normal. Unsafe, changed, clipped or skipped evidence is reported where detected.

In `summary.json`, each result's `diagnostics` object records `status`, `directory`, `collected_files`, `warnings` and `failure_phase`. File names are relative to the diagnostic directory. `complete` means selected evidence was collected without a reported limit or error. `partial` identifies gaps or an interrupted collection with evidence. `unavailable` can mean the install failed before relevant files existed. `failed` records a collection or manifest error. `not_applicable` covers successful and unattempted installs. `summary.txt` shows diagnostic collection status and available directories. The console shows available phases and child outcomes for representative failures. Collection status is independent of the install result.

Exit codes are 0 for success, 1 for plan, install or runner failure, 2 for misuse and 130 for handled interruption. During installation the runner signals the child CLI first and bounds worker shutdown and output draining. The final no-replace publication of the completion record commits the exit status. The runner checks pending signals immediately before publication and defers new handler delivery through the rename and commit latch. Until then, handled SIGINT or SIGTERM returns 130 and operational failure returns 1. Late display failures and signals preserve the committed result. A forced termination can leave uncommitted evidence with no known exit code.

Runs retain installations, profiles, downloads and logs. Disk usage can accumulate. Free space is informational, and existing scratch cleanup still applies.

To inspect a retained test installation, use the actual run path and the same selected Python as needed.

```bash
run="$HOME/kervlo-test-runs/<actual-run-id>"
HOME="$run/home" kervlo verify openssl --diagnostics
HOME="$run/home" kervlo verify libcurl --diagnostics
```

Read `summary.txt` first, then the package metadata and available configuration logs. Wget's primary `config.log` is under the extracted source directory. Vim's `src/auto/config.log` contains its configure compiler and linker probes. The source directory names depend on the upstream archives.

```bash
run="$HOME/kervlo-test-logs/<actual-run-id>"
cat "$run/summary.txt"
find "$run/diagnostics/wget/work" "$run/diagnostics/vim/work" -type f -name config.log -print
```

Diagnostic files are private and common credential patterns are redacted on a best-effort basis. Review the selected files before sharing. Configure logs, caches and the original raw package logs can contain sensitive values, local paths or private build details. After review, archive only the files needed for the report. For example, prepare a private archive with reviewed Wget and Vim diagnostics and the summary in the current directory.

```bash
(umask 077; tar -czf kervlo-wget-vim-diagnostics.tar.gz -C "$run" \
  summary.txt diagnostics/host.json diagnostics/wget diagnostics/vim)
```

## Host Rust for Git

A new build of Git 2.56.1 needs both Cargo and rustc from one installed native toolchain. The same prerequisite applies when building Git for Android Repo. Use `kervlo doctor git` or `kervlo doctor repo` to see the selected executables, versions, native target and sysroot. Doctor checks what a new build would require.

1. Set `KERVLO_RUST_TOOLCHAIN` to an absolute bin directory containing the real binaries when you need an explicit selection. An empty, invalid or unsafe selection fails.
2. With the override unset, Kervlo uses the active pair in your PATH. System and Homebrew executables and active mise or rustup environments can be found here. The Rust search skips empty and relative PATH entries, directories named like a tool, and regular files with no execute permission. Both executables must resolve to a consistent native toolchain in safe directories.
3. With no active candidate, Kervlo looks in `/usr/bin`, `/bin`, `/usr/sbin` and `/sbin`. An incomplete or unsafe active pair produces a prerequisite error.

For recognized rustup proxies, Kervlo reads the installed pair selected by `RUSTUP_TOOLCHAIN` and `RUSTUP_HOME`, or by the ordinary installed rustup default when neither a project toolchain file nor a directory override can alter it. Active mise works when it exposes the real bin directory or rustup proxies with their active selectors. For a shim-only setup, an unresolved project or directory override, a custom named toolchain, or an unsupported settings layout, supply the actual bin directory.

```bash
KERVLO_RUST_TOOLCHAIN=/path/to/installed/rust/bin kervlo doctor git
KERVLO_RUST_TOOLCHAIN=/path/to/installed/rust/bin kervlo install git
```

Kervlo reads the installed Rust files without invoking rustup or mise and leaves toolchain provisioning and updates to you. The worker exposes only the verified pair and gives Cargo a fresh private home and offline mode. An existing `/.cargo/config` or `/.cargo/config.toml` prevents an isolated build. Offline mode controls Cargo's fetching and provides no OS-level network sandbox.

The real executables and their ancestors, including an explicit override, must meet the [host permission rules](#host-tool-and-runtime-permissions). Use a safely installed real toolchain if a package-manager wrapper, shim-only PATH, or rustup project selector cannot be resolved. Recognized rustup proxies are matched against the installed dispatcher, with no universal native shim classifier. The release check compares major/minor and rejects conflicting explicit stable, beta or nightly designations. A missing or unrecognized channel suffix leaves the channel unspecified.

The record describes the Cargo and rustc actually used. A Rust-only upgrade or removal leaves the exact build ID unchanged at a fixed Kervlo revision. Exact reuse keeps the original provenance, and verifying, activating, rolling back or removing an existing Git build requires no Rust. The engine-wide hash can still change build IDs after a Kervlo update.

Git's optional `git p4` integration uses `/usr/bin/env python3`. Running that helper requires Python 3 and the Perforce client on your runtime PATH. Git's required Perl runtime is unchanged.

## Storage and build identity

```text
~/.local/bin/kervlo
~/.local/kervlo/
  .kervlo-owner
  .kervlo-generation
  packages/<name>/<version>-<build-id>/
  profiles/<profile-id>/bin/
  profiles/<profile-id>/share/man/
  active -> profiles/<profile-id>
  state/
~/.cache/kervlo/
  downloads/
  work/
```

The Bash entry point resolves the checkout and starts the Python standard-library engine with an explicit environment. The planner reads the checked-out TOML catalog. Python adapters construct fixed command vectors. A private Bash worker checks managed curl-config for Git. Python handles source validation, exact dependency resolution, store state and static inspection of installed artifacts during user-invoked installs.

Each recipe declares dependency names. The planner resolves versions from the single checked-out catalog, orders builds before their consumers and records exact version and build ID edges for both build-only tools and runtime dependencies. A catalog update cannot change the edges in an installed record. Reuse verifies the installed inventories, native loader references and exact transitive runtime builds before giving tools to consumers. The result is reused only during the same locked operation. An exact reuse does not rebuild or retain its former build-only tools.

Linux OpenSSL pins /etc/pki/tls when it is a directory, otherwise /etc/ssl. A different selection before Configure aborts the build. Existing records retain their recorded value. macOS continues to use /etc/ssl without a host field. Build identity includes sources, recipe and patch contents, the whole engine and build worker, host toolchain and SDK, ABI options, LLVM targets, features, declared external runtime pins and exact dependency identities. Even an engine edit unrelated to a package's outputs can cause a new build, including a full LLVM rebuild. Use explicit activation to continue using a previously verified build ID. Compile and link parallelism stay outside identity. Build IDs are reuse keys. Independent builds may produce different bytes.

Only installation schema 2 with identity 4 is supported inside this generation. Each identity includes optional_interpreters and signature (null). Records log the selected compiler, linker/binutils, SDK, Python, GNU Make and Perl where used, including tool versions where available. Provenance records the job limits used for that package. For a recipe without independent link control, `link_jobs: 1` is a compatibility value. For a recipe that performs no compilation, `jobs: 1` is also a compatibility value. Resource measurements, settings and their sources are outside identity.

Builds configure against the final prefix and install into a same-filesystem staging image. Kervlo seals files and subdirectories, writes the record with mode `0400`, moves the owner-writable image root by rename, validates the installed inventory and seals the root to `0500`. The owned prefix and record must have these exact modes before reuse or activation. Plain JSON records are data. Downloads, installed records and profile state are never sourced as shell scripts.

The worker uses a temporary allowlist of host commands and verified named build tools with private `HOME` and `TMPDIR`. Persistent configuration uses stable absolute host paths or exact managed prefixes. A persistent managed helper must be a runtime dependency. It clears inherited compiler, loader, package discovery, proxy and custom certificate variables. Toolchain flags and pkg-config directories apply to the build process. The libcurl recipe passes managed include paths through `CPPFLAGS`, and keeps optimization and path mapping in `CFLAGS` and `CXXFLAGS`. The common worker still supplies managed include paths in both forms for other adapters and recipes. CMake registry lookup is disabled, project discovery is scoped to the declared prefixes and system paths, and known external prefixes are ignored. Meson refuses fallback downloads.

Installed executable scripts must use a verifiable host or managed interpreter. For reviewed scripts that need a stable Python 3 path, the recipe uses the selected interpreter and its applicable runtime record. Missing absolute interpreters fail verification and report the affected script. Helpers with `/usr/bin/env` still depend on the runtime PATH. Diagnostics for declared exports identify the package and full target, including a missing parent directory. Path audit failures identify the package, relative artifact, line and forbidden workspace or managed prefix.

The compiler and SDK retain their implicit header and library defaults. Upstream configure logic, host utilities and system loader settings still influence the result. Exact build IDs describe inputs and support integrity checking. Independent native builds can produce different bytes.

## Loader policy

Kervlo checks ELF64, native machine, the glibc interpreter and `DT_NEEDED` using GNU `readelf`. Every object must resolve its own dependencies. `DT_RUNPATH` takes precedence over its `DT_RPATH`. The auditor accepts confined absolute search directories and `$ORIGIN` relative paths. Each non-system library needs an unambiguous candidate in the exact runtime closure. Host glibc and compiler runtime names resolve to native root-owned files under the standard library directories after following symlinks. An executable's RUNPATH does not supply search paths to its libraries. For each versioned dependency the auditor compares exact version names requested by the consumer, including GLIBC, GLIBCXX, CXXABI, GCC and managed names, with version definitions in the selected provider file. Any missing strong requirement blocks verification. A missing weak requirement produces a diagnostic. This check covers version nodes. Exact symbol, relocation and native ABI validation still require runtime verification.

Every ELF audit inspection runs the system-PATH GNU `readelf` in the C locale (`LC_ALL=C`) with the common options and its own display options. This covers package artifacts, managed and host providers, the LLVM target objects and the host Python library checked for Vim. The Linux GCC preflight for LLVM and Rust toolchain discovery keep their existing `readelf -W -h` host probes. `-W` keeps each entry on one line for parsing.

Each use first applies the [host tool checks](#host-tool-and-runtime-permissions) to the selected `readelf`, its symbolic links and its ancestors. Kervlo then reads `readelf --version` and `readelf --help` once per process for each checked file identity, and again if that file changes. A failed host tool check is reported as such, never as a missing capability. Each query must exit 0 with empty stderr and nonempty output within 20 seconds, and the first version line must begin with `GNU readelf`. A failed query is not cached, and it never selects compatibility mode. The help text must list the short or long name of each option an inspection passes. Every Linux ELF audit requires `-W`, `-h`, `-l`, `-d` and `-V`. The LLVM 23.1.7 target-object audit on Linux x86-64 also requires `-t`, `-S`, `-L` and `--dyn-syms`. `doctor` and the build prerequisites check these options before a build, and each inspection checks them again. A version line other than GNU readelf, a failed or unrecognized query, or a missing required option fails with an error that names the tool and the options. An unusable or untrusted tool or a missing common option affects every ELF audit, so `verify` stops and an install preflight fails as a whole. A missing LLVM target-object option affects only the LLVM target-object audit and the builds that depend on that LLVM build.

`-wN` (`--debug-dump=no-follow-links`) is optional. GNU Binutils added it in 2.37. Kervlo decides from the help text, not the version number, so a backport that lists the option is used. With `-wN`, the common options are `-W -wN` and `readelf` skips separate debug-file discovery, which can parse the input's DWARF to find links. The option does not disable every DWARF code path, and the audit requests no DWARF display. Without it, the common options are `-W`. This compatibility mode keeps the tool's own debug-link behavior, so Kervlo cannot ensure that separate debug files go unread or that DWARF warnings stay absent.

In both modes, a launch failure, nonzero exit, any stderr output or a missing requested header, program-header or dynamic display fails the inspection. Kervlo runs each inspection once. It does not retry with other options, select another tool or suppress warnings. The error names the artifact, inspection, tool, options and debug-link mode, followed by the launch error, or the exit status and up to eight escaped stderr lines. A `readelf` inspection error or an i386 target dependency error is limited to 3,584 characters, so the 4,096-character excerpt kept by dev build diagnostics contains it whole. Long values and lists are shortened with the omission stated, and every entry is still checked. An i386 dependency error lists the counts of unexpected names, repeated names and their extra entries, allowed names and `DT_NEEDED` entries before the detail lists, so a shortened report still shows the scale. Other audit messages keep their existing form. Developer build failure diagnostics use the same common options and keep their bounded merged output. Existing builds are audited again under this policy, as described in [recovery after an ELF inspection change](#recover-after-an-elf-inspection-change). [Binutils 2.37 release notes](https://gnu.googlesource.com/binutils-gdb/+/refs/tags/binutils-2_37/binutils/NEWS), [GNU readelf reference](https://sourceware.org/binutils/docs-2.37/binutils.html#readelf).

On macOS the auditor uses `lipo` and `otool` for the native slice and Mach-O load commands. System loads may refer to libraries and frameworks in the dyld shared cache. Managed loads use a confined absolute install name, `@loader_path`, or `@rpath` resolved from the loading object's own LC_RPATH. `@executable_path` is supported in the main executable's own load commands. A library that needs a parent's context is rejected. LC_ID_DYLIB identifies a name and the audit resolves the corresponding load for each consumer.

Installed script interpreters and code, pkg-config, CMake, libtool and configuration fields are checked for effective temporary or undeclared managed paths. With `--diagnostics`, a path prefix found only in an opaque native binary is reported for review. Debug paths, diagnostics and other embedded strings can be informational. The installed branch of `llvm-config` calculates its directories from the final prefix even though its binary retains build-tree strings. A full OS loader simulation, static archive provenance, user loader overrides, dynamic plugins and arbitrary script or resource lookup remain outside static inspection. The controlled build environment runs trusted upstream code with your user permissions.

Declared external tools are checked during installation, activation, build-tool reuse and explicit verification. Kervlo records the selected interpreter's absolute and resolved paths, version and executable fingerprint. It rechecks ownership, permissions, executable access and exact file fingerprints without executing installed launchers or tools named by installed records. For Python it also pins a standard-library marker and the shared library when present. Vim requires its shared library and recorded Python ABI. For Git, Kervlo checks and pins the core Perl modules listed in the selected Git release's installation requirements. An OS update, Python patch release, Perl security update, Perl module change, Python shared library change or retargeted symlink can change a fingerprint even when the ABI is compatible. Rebuild against the reviewed inputs to obtain a new build ID if a pinned file or target changes. The old record retains its original fingerprints. Matching fingerprints cover the recorded files. Other standard-library modules and dependencies of the host interpreter can still change.

Vim keeps its original CPython pin when a different Python launches Kervlo. Executable aliases can share the live ABI check if the original file, prefix and standard library match. For a different CLI, the pinned standard library must have exactly one physical `_sysconfigdata_*.py` file, allowing aliases within that library. Kervlo accepts a single assignment to `build_time_vars` with a literal dictionary of unique string keys and constant values. VERSION must match the recorded major and minor version and SOABI must match the recorded ABI. Extra statements, computed keys, unpacking, later assignments or updates, conflicting files and links outside that library fail verification. It reads at most 1 MiB plus one overflow byte per configuration file without importing it. If a distribution lacks that data, use the original verified Python environment. A lost or changed pin requires a reviewed rebuild. Kervlo never reconnects Vim to a replacement interpreter.

During install and upgrade, Kervlo records the embedding configuration for the planned runtime closure before builds start and checks it again under the lock before activation. A changed profile includes retained packages. An unchanged profile covers the requested roots, including private packages. These temporary observations do not change the record format or Build ID inputs.

For the running CPython, Kervlo checks the selected, already loaded configuration module. It reads the trusted source under the pinned standard library using the literal rules above and compares VERSION and SOABI with the running Python. It rechecks the source identity and digest even when Python's cached SOABI is unchanged. Other configuration files in that directory do not determine the selection. For built-in or frozen data, or a runtime without a configuration selector or loaded configuration module, it compares the compiled extension suffixes and the existing runtime pins. That check cannot attest to independent disk metadata. An unidentifiable selection or loss of a previously pinned file stops activation.

A changed configuration does not by itself prove a binary ABI change. Review the reported source and restore the trusted Python installation or rebuild against the intended environment. Retry the request after review. The previous profile and completed builds remain available when revalidation stops the switch.

Kervlo checks the interpreter in the Meson and Android Repo launchers and the declared Perl path in Git Perl shebangs. It checks `/bin/sh` for generated profile helpers and wrappers. A plain `/usr/bin/env` shebang can resolve differently in the user's PATH. The audit checks any matching system executable and reports lookups where the interpreter depends on PATH or env options. Arbitrary upstream helper calls remain outside this inspection.

### Optional binary path diagnostics

Add `--diagnostics` to `install`, `upgrade`, `verify`, `activate`, `rollback`, `deactivate` or `dev build`. The default skips the advisory native byte scan. Required inventory, native loader, runtime fingerprint, and script/configuration checks run in both modes. Both staging and installed audits check the full managed work and staging roots. Newly published builds receive installed verification, and the advisory scan runs only on installed artifacts once per build per command.

The scan reads bounded blocks across chunk boundaries and reports up to ten distinct escaped temporary or undeclared managed prefixes per artifact. It recognizes managed build prefixes with the supported package, version and build-ID lengths. The reported bytes identify the matched prefix, without inferring an unobserved suffix or runtime use. Matches are advisory, and a requested scan I/O failure fails the operation. The switch is outside installation identity and provenance. Engine source changes still affect the engine-wide identity hash.

### Optional host interpreters

A private helper may declare one exact absolute host interpreter for its exact installed script. For Vim, that declaration covers `share/vim/vim92/tools/vim132` and its original `/bin/csh` shebang. A warning about an absent interpreter means the build can pass verification, while that helper needs the interpreter before it can run. A dangling symlink, unsafe path, mismatched script or missing required interpreter still fails. Kervlo checks a present optional executable for type, ownership, permissions and executable access. It leaves host tool provisioning to the user.

Install and upgrade audit the build's policy. Exact reuse, verify, activation and rollback audit the policy saved with each selected build and its runtime dependencies. An older Vim record uses its original strict policy. Rebuilding from the current recipe can produce a new ID. See [recipe authoring](packages.md#optional-interpreter-declarations) for the exact form.

## Linux GCC requirements for LLVM

Use `kervlo doctor llvm` to see the native GCC/G++ paths, release and target, installation directory, development libstdc++ input and the target configuration selected for a new build. The preflight queries the already selected compiler pair. It checks their native frontends, GCC and glibc startup objects and libstdc++ headers and linker inputs. A runtime-only libstdc++ package is insufficient. If the selected pair is incomplete, provision a complete matching development installation. Kervlo leaves host package and alternatives management to you.

The Linux build uses host GCC/G++ for Stage 1 and the same GCC installation for Stage 1's generated Clang, Stage 2 and Stage 3 Clang, and nested native runtimes and builtins. The final target-scoped `bin/x86_64-unknown-linux-gnu.cfg` or `bin/aarch64-unknown-linux-gnu.cfg` stays next to Clang's real executable. The x86-64 build also supplies `bin/x86_64-pc-linux-gnu.cfg`. Canonical prefix lookup works through ordinary activation symlinks. Clang searches the configuration for its effective target, including equivalent normalized native spellings. Other effective triples use Clang's regular detection. Explicit `--gcc-install-dir=DIR` takes precedence. For prefix-based GCC detection with `--gcc-toolchain=PREFIX`, or a separate sysroot with the same effective triple, pass `--no-default-config` as well. [Clang configuration selection](https://github.com/llvm/llvm-project/blob/llvmorg-23.1.7/clang/docs/UsersManual.md#configuration-files).

The default is host libstdc++ on Linux. The separate `kervlo-clang-libc++` helper still loads its private libc++ configuration. macOS retains Apple Clang, its SDK and default libc++ without a Linux GCC configuration.

Ordinary verification, activation and removal of existing installations use their stored records. If the pinned GCC development installation moves or is removed, compiler development use may need the original environment restored, an explicit GCC override, or a rebuild against the selected valid GCC. New Linux LLVM builds record that selection and a bounded set of development file paths and digests in host identity, and record the tools, paths and configuration policy in provenance. Existing installation and identity schema numbers remain unchanged.

On Linux x86-64, the LLVM 23.1.7 audit permits two exact private i386 CRT objects and four exact private i386 shared target runtimes. Native executable and shared-library checks still apply. Full multilib support, including i386 runtime dependency compatibility and 32-bit linking and execution, is deferred. See the [artifact policy](packages.md#llvm-i386-crt-target-objects) and [native retest](packages.md#llvm-target-object-audit-retest-r180r187).

The four shared-runtime checks follow the common [ELF inspection policy](#loader-policy) with lint still enabled. `kervlo doctor llvm` and the build prerequisites check `-t`, `-S`, `-L` and `--dyn-syms` only where this audit applies. Check the actual host tool and retained LLVM artifacts using the [install-tree and shared-runtime retest](packages.md#llvm-install-tree-and-shared-runtime-retest) and the [audit correction retest](packages.md#llvm-elf-audit-correction-retest-issue-5).

## Compile with LLVM OpenMP

For the currently selected LLVM build, pass the following options when compiling and linking a CPU OpenMP program.

```sh
llvm_prefix="$(llvm-config --prefix)"
clang -fopenmp=libomp -Wl,-rpath,"$llvm_prefix/lib" example.c -o example
clang++ -fopenmp=libomp -Wl,-rpath,"$llvm_prefix/lib" example.cc -o example
```

Use the same options with `kervlo-clang-libc++` if you also want the private C++ runtime. The driver picks up the installed `omp.h` from its resource directory and searches the LLVM build's own `lib` when linking. The explicit RPATH lets the new executable find that build's `libomp` at runtime on Linux and macOS. Clang's `-frtlib-add-rpath` searches target and standard-library directories and does not reliably supply this flat install directory. macOS still uses the selected Apple SDK and Apple linker. Linux still uses the system linker and glibc. This contract is pending native verification. Keep the exact LLVM prefix available while your own executables use it. Kervlo's removal checks cover references from its managed installs and profiles.

## Activation, migration and recovery

- The active profile is a directory of explicitly declared executable and manual exports. Duplicate names fail before switching. A single symlink is replaced with a same-filesystem rename on macOS and Linux. Each dependency remains in its own prefix.
- `clean` retains all profiles. Old profiles and their exact runtime closures remain protected while they occupy store space. `clean --release-rollback` releases all inactive profiles under the store lock. It keeps the active profile and installed builds. A history reference to a released profile ends rollback traversal. You can still activate an installed build by ID. After an interrupted release, rerun the release command to finish or run `clean` to clear marked staging data.
- Activation builds a complete profile under a store lock and revalidates before switching. A failure before the switch leaves the prior active link in place. A profile directory can be published without the link switch, and then it stays as a retained profile. A cleanup failure after the switch can leave the new profile active. Each failure reports its [profile switch outcome](#profile-switch-outcomes). An interrupted build can leave a verified reusable prefix or an owned scratch directory. Retry after the lock is released and you have checked the reported state. Use `clean` to clear abandoned work and redownload a corrupted managed cache entry.
- Leave the lock and both markers in place. For an incomplete generation follow the separate HOME procedure above.
- For migration, keep the legacy installation, record the old executable resolution, and add `~/.local/kervlo/active/bin` ahead of legacy user and system paths, behind explicitly selected project tools. Add `~/.local/kervlo/active/share/man` while preserving the platform's default manual paths. `kervlo shellenv` prepends each path only when it is absent and keeps default-search markers. Refresh cached resolution with `hash -r` in Bash or `rehash` in Zsh. Inspect the selected paths and preserve the original environment for rollback. Remove Kervlo's path entries from the shell configuration to return to legacy resolution.
- The supported Midnight Commander helper is `~/.local/kervlo/active/bin/kervlo-mc-wrapper-path`. It prints an absolute path to the wrapper installed with that profile's `mc`. Consume this result when initializing the wrapper and retain that profile while using it. Both entry points follow the active profile. Avoid resolving them on opposite sides of a profile switch.

The public Dotfiles contract is the active bin directory, active manual directory, optional CLI link, the Midnight Commander path helper and the [`shellenv` integration rules](#dotfiles-integration-contract). Kervlo never edits shell startup files or existing legacy installs. It never creates active library, header or pkg-config directories. A build, its activation and its cleanup are separate operations. User processes or filesystem changes outside Kervlo's lock can race with Kervlo. Keep managed paths on local filesystems and free of manually added files.

### Remove installations and reset the store

An actual removal containing any abbreviated ID always shows the original request and full target in removal order and requires one explicit y or yes. Using `-y` or `--yes` with such a request exits 2. Valid `--dry-run --yes` stays a preview. For interactive removal and manual run cleanup, the plan must reach stdout. If stdout cannot be matched to the input terminal, a matching stderr must also receive the plan. The prompt must flush there before input. Unverifiable terminals, EOF or failed delivery prevent changes.

Removal has three separate modes including exact builds, every build of the named packages, and the full reset. `remove NAME:BUILD-ID` with a full ID still removes a single unreferenced build without a prompt, and `--yes` has no effect there. The bulk forms print a plan and ask for confirmation once before making changes: several exact builds, `remove NAME [NAME ...] --all`, `autoremove`, `remove --all` and `purge`. The plan lists the scope, the targets, the exact builds in removal order, the profile, history and cache effects, the build count, any unresolved targets and any protected or blocked targets. An empty answer, EOF, a negative response or a non-interactive attempt without `-y` or `--yes` exits with status 1 and leaves the store untouched. A valid no-op returns 0 without prompting.

`--dry-run` is available in every mode, including a single exact build. It prints the plan and never asks or removes anything, even with `--yes`. It uses a shared lock on the existing store and applies the same planning and validation as a real run. It returns 1 if the proposed removal is blocked. It creates no directories, lock files, markers, scratch or cache entries and changes no builds, permissions, ownership or history. Reads can still update access times. An actual run takes the existing exclusive lock, computes the plan again, and holds the lock through confirmation and execution. For eligible full-ID or bulk operations, `--yes` skips only the prompt. Plan output, reference, ownership and inventory checks still apply.

All explicit targets must resolve before anything changes. A target that does not match an installed build is listed as unresolved in a blocked plan, together with the resolved builds, their removal order and their blockers, and the request returns 1 without asking or removing anything. A single full-ID removal without `--dry-run` prints the error instead of a plan, as before. When the store does not exist, every explicit target is unresolved: `--dry-run` and the bulk forms print a blocked plan with no candidates, and a single full-ID removal without `--dry-run` prints the error. Either way the request returns 1 and creates nothing. Only a missing store root counts as absent: an unsafe or unreadable path or an invalid marker stops with an error instead, as does a managed cache without a store for `purge`. Kervlo builds a plan only from a trusted inventory: an unreadable or invalid record, an unrecognized store entry, a duplicate full ID or an invalid runtime graph stops the request before any plan. Several IDs of one package can be removed together. Kervlo checks references against the whole candidate set, not each target alone. A runtime reference between two candidates allows both to go, consumer first. A reference from an installation outside the set protects its exact dependency. Active and retained profiles protect their builds and exact runtime closures. Former build-only references protect nothing, as before. Kervlo never deactivates a package, releases rollback history or removes a package you did not name. For example, when Android Repo depends on Git and Git on libcurl, and no profile protects them, removing Git alone is blocked, removing Git and Repo is allowed, and removing all three runs Repo, Git, libcurl in that order whatever the input order. To remove an active or retained build, deactivate it explicitly and review `clean --release-rollback`, which releases every inactive rollback profile, not just the selected packages.

| Command | Scope and protection |
| --- | --- |
| `remove NAME:BUILD-ID [NAME:BUILD-ID ...]` | Targets the exact builds. Any protected or invalid target blocks the entire request. Activation and rollback history stay in place. |
| `remove NAME [NAME ...] --all` | Targets all exact installed versions and builds of each NAME, including builds whose recipe is gone. Any protected or invalid target blocks the entire request. Activation and rollback history stay in place. |
| `autoremove` | Protects all builds with an executable, manual, helper or other public export, plus builds referenced by retained profiles and the exact runtime closure of those roots. Other private builds are candidates. Directly installed private builds can be removed because installation records do not track installation intent. |
| `remove --all` | Switches to a valid empty profile if needed, releases inactive history and removes all installations. Downloaded sources, work and existing scratch data remain available. |
| `purge` | Performs the full removal and clears verified downloads, marked work and marked staging data. An unrecognized cache or store entry is preserved and blocks the reset before deletion. |

The plan uses installed runtime references by name, version and build ID. Consumers are removed before providers. Build-only references do not protect completed installations. Removal checks the stored files and permissions and can remove an unreferenced build after a host runtime change prevents it from running.

Full removal and purge preserve the store and cache roots, markers, existing lock file and inode, the CLI link, the checkout and unrelated files. With an absent store, full removal is a no-op. Purge is also a no-op if the cache is absent. A managed cache without a store blocks purge because there is no store lock. Restore the original managed store and lock from a verified backup before retrying, or arrange manual quarantine after checking ownership and confirming no Kervlo process uses that cache.

```sh
# If active, deactivate Ninja first. Release history only if its effect is intended.
kervlo deactivate ninja
kervlo clean --release-rollback
kervlo remove ninja --all --dry-run
kervlo remove ninja --all

# Remove exact builds with one plan and one confirmation. ID1 and ID2 stand for full IDs from list.
kervlo remove ninja:ID1 cmake:ID2 --dry-run

kervlo autoremove --dry-run
kervlo autoremove

# In a disposable store, remove every installation while keeping downloaded sources.
kervlo remove --all --dry-run
kervlo remove --all -y

# In a disposable store, reset installations and clear managed caches.
kervlo purge --dry-run
kervlo purge -y
```

`clean --release-rollback` releases every inactive rollback profile. Check the planned scope before removing builds that you may want to reactivate.

### Download cache interruptions

For a request with new builds, preflight pins the private `~/.cache/kervlo/downloads` directory under the store lock. Each source uses that same directory. A verified SHA-256 hit is reused. A damaged existing file stops the request and stays in place.

The upstream check and source downloader pass the original HTTPS URL, including its query, to curl. For these transfers only, Kervlo discards curl stderr before the console or raw package log can receive it. On failure it reports a safe operation label, package and field or zero-based source index. A process that exits unsuccessfully supplies its own status for the error and available installation diagnostics. A launch failure has no curl status. The CLI reports failure with status 1 and handles user interruption separately with 130. `check` continues with other packages. This limits error output only. The URL still appears in the process arguments and source URLs remain part of installation identities. Keep credentials out of recipes.

A new transfer writes an exclusive `.part-XXXXXXXX` file. Kervlo checks the original lock, store generation, cache owner, named directories and open file before publishing. The cache filesystem must support hard links. Linking the verified file to the checksum name preserves any competing destination. Kervlo then checks the exact two names, releases the temporary name and verifies the single remaining link. It never retries deletion of a temporary name after successful publication.

During a direct installation, Ctrl-C and SIGTERM can interrupt the transfer and checksum calculation immediately. During the short link publication step Kervlo records cancellation and finishes checking the two names, releasing the temporary name and verifying the single link. With a valid boundary and successful I/O, it restores signal handlers and exits with status 130 before acquiring another source, building or activating. A publication error takes precedence over a pending signal.

With valid boundaries a failed transfer removes only its own verified temporary entry. Check stderr for the initial failure and any cleanup error. If a marker, lock, directory or file identity fails validation, stop and preserve all reported paths. Do not recreate markers, retry under a replacement lock or manually delete an uncertain entry. SIGKILL, power loss, I/O failure or a boundary violation between linking and releasing the temporary name can leave two names for one file. Normal cache reads, `clean` and `purge` reject such hard links. Preserve that cache and use a separate safe HOME for a fresh installation. For an ordinary single-link leftover in a verified cache, review the full scope of `clean` before using it. It also clears other managed downloads and scratch data.

### Recover an interrupted installation or removal

Installation publication keeps the image root at `0700` during the same-filesystem move so Linux can update the directory's parent entry. It seals the root only after checking the final inventory. Before changing protection or moving an image in either direction, Kervlo checks the store markers, original exclusive lock and target directory again. On an ordinary publication failure or handled interruption with those checks intact, Kervlo tries to move that exact directory back into marked staging. Removal checks references and inventory first, then temporarily grants owner write permission on the root. If the removal move fails while the boundary is valid, Kervlo restores the root's original protection. After a successful move, cleanup uses the marked staging path.

**If the store or cache boundary fails, stop here.** No further sealing, reversal, cleanup or activation is attempted after detection. The reported path may be the last known location only. Preserve the roots and any partial image unchanged. Do not restore markers, replace a lock, or use the ordinary recovery instructions below on rejected roots. For a new installation use a separate safe HOME.

A forced exit or filesystem error can leave a writable, incomplete prefix. Kervlo rejects it for reuse and activation and reports the path. After the lock is released, `clean` can clear interrupted data that is already in marked staging. For an incomplete prefix under `packages`, inspect the reported path under the [same lock and ownership checks used for profile recovery](#recover-a-damaged-activation-profile). Check the installation record against the directory name and inspect retained profiles and installed runtime references. If the directory is recognized as managed and unreferenced, preserve it by renaming just that directory into a fresh private quarantine outside the store on the same filesystem. Then release the lock and retry the install. Stop if its identity, contents, ownership or references cannot be established. Leave existing permissions and user files in place. An interrupted operation can also leave a fully sealed build, which the next reuse verifies normally.

Removal checks every candidate before it changes anything and stops at the first execution failure. Completed profile changes, history releases and build removals stay in effect, and nothing is restored automatically. The report lists the builds already removed, the state of the failed build, which can still be in the store, moved into staging with cleanup pending, removed or unknown, and the builds not attempted. After checking the error, retry with a fresh plan. A verified stage marker permits later cleanup. If the marker is missing or the contents are unfamiliar, stop and inspect the path before moving anything. A full removal may leave an empty active profile or an already absent active link.

Published installation roots remain at `0500` and their records at `0400`. Work and staging trees are disposable. Their private roots must be in the expected managed location and carry a valid marker. Owned, inspectable descendants with modes such as `0500`, `0555` and `0775` can be cleaned on either path. Cleanup checks the entire tree for ownership and filesystem boundaries before changing permissions. It opens directories without following links, rechecks their identities, and grants owner-only access (`0700`) through those directory descriptors where necessary. Files are unlinked without changing their modes. Symlinks are unlinked without following their targets. Unreadable or unexpected entries block cleanup. Permission normalization is limited to the authorized scratch tree.

Planning, `--dry-run` and confirmation leave permissions, inodes and markers intact. Filesystems may update access timestamps during reads. Execution inspects each tree again before changing it. If both the operation and its cleanup fail, the error identifies the original failure and reports the cleanup path separately. If an installation was already published, a profile already switched, or a removal already moved into staging, check the reported state before retrying. A cleanup failure alone returns status 1. A handled interrupt returns status 130. Use `clean` to retry an interrupted cleanup while its marker is still valid.

### Recover a markerless scratch directory

Cleanup removes the marker after removing the payload, then removes the empty root. An interruption between those two steps, a failed final directory removal or an interruption during scratch creation can leave an empty, markerless directory. Kervlo reports whether it found an empty or nonempty markerless directory and leaves it in place. It never recreates a missing marker during cleanup.

1. Record the exact path from the diagnostic and stop other Kervlo operations. Follow step 2 of the [profile recovery procedure](#recover-a-damaged-activation-profile) to verify the store marker and acquire the existing lock exclusively. Leave its inode in place. Keep the lock held during inspection and any manual move or removal.
2. Confirm the entry is exactly a `stage-XXXXXXXX` child of `~/.local/kervlo/state/staging` or a `work-XXXXXXXX` child of `~/.cache/kervlo/work`. Inspect the directory and its parents without following links. Confirm that the scratch directory is private, owned by you and on the same filesystem as its managed parent. For work, also verify the private cache root and its owned, single-link `.kervlo-owner` file with the line `kervlo 1 cache`.
3. Confirm that `.kervlo-owner` is absent and inspect all entries, including hidden files. If the directory is empty and you can identify it as residue of Kervlo's operation, remove just that directory with `rmdir`, or preserve it in a private quarantine outside the store and cache on the same filesystem. Preserve a nonempty or unrecognized entry for manual inspection. Stop on unknown ownership, contents, paths or lock state.
4. Release the lock. Run `clean` to retry cleanup of independently marked scratch data, or run `purge --dry-run` to preview the full reset.

### Recover after a host runtime change

`deactivate` accepts one or more active package names, or `--all`. Invalid or repeated names produce a usage error. If any requested package is inactive, or any remaining package or its exact runtime dependencies fails verification, Kervlo rejects the whole request. A successful request creates one complete profile and switches the active link once. Run `deactivate --all` or name every active package to select an empty profile. The previous profile retains its rollback history and keeps its referenced builds and dependencies protected from removal.

If a host Perl update invalidates Git while Android Repo still depends on that exact Git build, deactivate both before reinstalling against the current host runtime. Use the same approach for multiple active packages affected by a Python change.

```sh
# Deactivate affected packages in one profile switch.
kervlo deactivate git repo

# Build or reuse packages against the current host runtime and activate both in one switch.
kervlo install git repo
```

Include all affected active packages in the request. Any remaining package that still depends on an invalid build will cause verification to fail. Retained profiles can still reference an invalid runtime, so rollback to them can fail. If an interruption occurs around the switch, check `list` before retrying. Use the damaged-profile procedure below when an export is missing or the profile structure fails verification.

### Recover after an ELF inspection change

The current engine audits existing builds again during `verify`, exact reuse, `activate`, `rollback` and `deactivate`. Under the [common ELF inspection policy](#loader-policy), an existing Linux build that passed an earlier engine fails these operations when the host `readelf` is not identified as GNU readelf, does not list a required option, or writes any warning while inspecting the build or its providers. A `readelf` without `-wN` is not a failure in itself, but its compatibility mode can produce DWARF warnings that fail the audit. Installing the same package on that host fails at the same audit, or before the build when a required option is missing. Kervlo reports the failure and leaves the build, its record and the active link unchanged. Exact build IDs and records remain valid.

Run `kervlo doctor NAME` to see the selected tool, common options and any missing option. Provision a suitable GNU `readelf` on the system PATH yourself, then retry the operation. For a warning, keep the message, the exact artifact and the `readelf` version for review. Kervlo provides no warning exception. To switch profiles before the host is ready, name every affected active package in one `deactivate` request as described above. A retained profile that references an affected build can fail rollback until the inspection passes.

### Recover a damaged activation profile

1. Stop on any store rejection, unknown generation or incomplete initialization. Preserve the original store and checkout. A failed command alone cannot establish profile damage. Run `kervlo list` and note the diagnostic and installed build IDs. A damaged active profile produces status 1 with installed rows and no active designation. `kervlo verify NAME` can inspect installed builds independently of the active profile. Inspect which export, wrapper, installation or record is missing or changed before moving anything.
2. Stop other Kervlo operations and suspend shell integration that uses the active profile. Inspect `~/.local/kervlo`, `profiles` and `state` without following unexpected symlinks. The store and those subdirectories must be owned private directories. The store's owned regular `.kervlo-owner` file must contain exactly the line `kervlo 1 store`. Require a private owned regular `.kervlo-generation` containing exactly `kervlo store 1\n` (one LF). Both markers must be single-link files. Confirm that `state/lock` is an owned, single-link regular file with mode 0600. Obtain the existing lock exclusively with a nonblocking `fcntl.flock` on its open descriptor using `O_NOFOLLOW`. Recheck the directory identities, both marker files and lock identity under the lock and before every move or removal. Stop on any change. Hold the descriptor open through step 4. A busy or unsafe lock is a stop condition. Leave the lock file in place.
3. Inspect `active` as a link. Its owner must be you and its literal target must be `profiles/` followed by a 32-character lowercase hexadecimal ID. Inspect the target without following unexpected links. A profile directory and its regular `.kervlo.json` must be owned by you, with schema 1 and a matching `id`. Inspect the recorded `previous` and `builds` fields and retain a copy of each known-good package and build ID you want to restore. Stop if you find an unowned path, an unrecognized marker, an unsafe target or unexpected user data. Have the entry reviewed before moving it.
4. When the link is recognized as managed, rename the broken `active` symlink itself to a fresh private quarantine directory outside the managed store and on the same filesystem. Leave a missing target alone. If a damaged profile directory blocks history or removal, preserve it by renaming it to the same quarantine only after confirming its ownership, record and expected entry paths. If its record is unreadable or the directory contents cannot be accounted for, keep it in place and stop there. Leave all installation prefixes and valid profiles intact.
5. Release the lock. Run `verify NAME:BUILD-ID` for the selected installed builds and restore verified selections with `activate NAME:BUILD-ID [NAME:BUILD-ID ...]`. Check `list` again. When restoring from an absent active link the new profile starts a new rollback chain. Valid older profiles remain on disk and continue to protect their builds until explicitly released. Retain the quarantined data and stop if the same diagnostic reappears.

Keep the inspection and all manual operations within the verified lock lifetime. If you cannot establish the current generation and keep the original lock held, leave everything in place. Never run a second Kervlo command under that lock.

See the [package guide](packages.md) for recipe authoring, legacy feature decisions and native verification follow-ups.
