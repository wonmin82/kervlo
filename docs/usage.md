# Use and operate Kervlo

## Host prerequisites

| Scope | Requirements |
| --- | --- |
| Core | Bash 3.2+, Python 3.9+ with the standard library, and curl for source downloads or upstream version checks |
| Native build adapters | Native Apple Clang and an Apple SDK on macOS, or GCC/G++ and glibc development files on Linux. Selected adapters use GNU Make, the host linker and basic Unix tools, or exact managed CMake, Ninja and Meson builds. |
| Native artifact inspection | `otool` and `lipo` on macOS, or GNU `readelf` and glibc on Linux |
| Selected packages | Perl for Git and OpenSSL, Python 3.10+ for Meson and GLib consumers, Python development files for Vim, and OpenPGP prerequisites for Android Repo. A recipe with patches requires `patch`. |

Use ARM64 tools in an ARM64 shell on Apple Silicon. Kervlo targets native macOS and glibc Linux on ARM64 and x86-64. It rejects Rosetta and non-native compiler targets. Read-only listing and update checks do not probe compilers or SDKs. Planning a native build still identifies the native compiler and SDK for exact reuse. The build-tool prerequisites are checked only for planned builds that need to run.

Use the absolute path of a compatible interpreter in `KERVLO_PYTHON` when system Python is unsuitable. Vim requires a compatible native shared Python library, its development headers and Makefile, and the matching standard library. It records the exact host Python development installation and uses a fixed library path at runtime. Preserve that installation for existing Vim builds and preserve the interpreter path for installed Python launchers.

Android Repo requires a trusted OpenPGP keyring. Set `KERVLO_KEYRING` to an absolute path containing the release key whose full fingerprint is listed in the [package guide](packages.md). Use `KERVLO_GPGV` for an absolute path to an already provisioned `gpgv` outside the system PATH. The keyring stays under the caller's control. Kervlo verifies the full signer fingerprint.

`doctor` reports core, native adapter and package-specific prerequisites. An unrelated package's prerequisites do not affect planning. `HOME` must be an owned canonical absolute directory other than `/` using only ASCII letters, digits, slashes, dots, underscores, plus or hyphen. Symlink aliases, spaces and Unicode paths are unsupported.

## CLI

The optional `install-cli` command creates a symlink from `~/.local/bin/kervlo` to the current checkout. It accepts an existing owned link to the same checkout and rejects conflicting files or links. Keep the checkout at a stable path. You can invoke `bin/kervlo` by its absolute path from any working directory.

| Command | Behavior | Writes managed state |
| --- | --- | --- |
| `list` | Print recipe pins, unavailable recipes, installed build IDs and active builds | No |
| `doctor` | Inspect host tools and package-specific prerequisites | No |
| `check` | Read upstream release metadata and report newer candidates or failed lookups | No |
| `install NAME` | Build or reuse the reviewed pin, then activate its declared exports | Yes |
| `upgrade NAME` | Require an active package, build or reuse the reviewed pin and switch exports after verification | Yes |
| `activate NAME BUILD-ID` | Publish a profile using a verified installed build and its declared exports | Yes |
| `deactivate NAME` | Remove a package's exports from the next profile | Yes |
| `rollback NAME` | Select the first different build for that package in retained profile history | Yes |
| `remove NAME BUILD-ID` | Remove one verified build with no retained profile or installed runtime references | Yes |
| `verify NAME` | Inspect every installation of the package and the recorded runtime closure | No |
| `clean` | Clear managed downloads and interrupted work or staging data | Yes |
| `clean --release-rollback` | Release inactive profile history | Yes |
| `install-cli` | Create the optional CLI link described above | Yes |
| `--help` | Display the command list. Use `COMMAND --help` for arguments | No |

Use the full lowercase 64-character build ID from `list`. Private build and library recipes install without activating any commands. Installing or upgrading to the build already active is an idempotent request. `check` reports candidates for review. `upgrade` uses the committed pin and checksum, including when the recipe changes at the same upstream version. The Android lookup reports upstream Repo tags, which can advance independently of the standalone signed launcher.

Exit status 0 indicates success. Status 1 indicates an unsupported environment, a failed operation, a conflicting or invalid path, or a busy store. Status 2 indicates CLI usage errors. Status 130 indicates an interrupt. Errors include the relevant name, path or failed prerequisite where available.

## Storage and build identity

```text
~/.local/bin/kervlo
~/.local/kervlo/
  packages/<name>/<version>-<build-id>/
  profiles/<profile-id>/bin/
  profiles/<profile-id>/share/man/
  active -> profiles/<profile-id>
  state/
~/.cache/kervlo/
  downloads/
  work/
```

The Bash entry point resolves the checkout and starts the Python standard-library engine with an explicit environment. The Bash build worker reads trusted repo recipes and runs Make, Autotools, CMake, bootstrap, or recipe-specific steps. Python handles source validation, exact dependency resolution, store state and static inspection of installed artifacts during user-invoked installs.

Each recipe declares dependency names. The planner resolves versions from the single checked-out catalog, orders builds before their consumers and records exact version and build ID edges for both build-only tools and runtime dependencies. A catalog update cannot change the edges in an installed record. Reuse verifies the installed inventories, native loader references and exact transitive runtime builds before giving tools to consumers. The result is reused only during the same locked operation. An exact reuse does not rebuild or retain its former build-only tools.

Build identity describes sources, recipe and patch contents, engine policy, host toolchain and SDK, ABI options, LLVM target selection, features, and exact dependency identities. Compile and link parallelism do not affect new build IDs. Existing schema-1 records retain their original identity hashes and exports. New plans use identity schema 2, so installing a reviewed pin can produce a new build alongside a retained old one. Engine changes can also require rebuilds. Build IDs give a reuse key rather than a guarantee of bit-for-bit reproducibility.

Builds configure against the final prefix and install into a same-filesystem staging image. Kervlo validates the image, seals files and directories against incidental writes and publishes by rename. A package prefix is eligible for activation only after its ownership, inventory, exports and runtime references verify. Plain JSON records are data. Downloads, installed records and profile state are never sourced as shell scripts.

The worker uses a temporary allowlist of host commands and verified named build tools with private `HOME` and `TMPDIR`. Persistent configuration uses stable absolute host paths or exact managed prefixes. A persistent managed helper must be a runtime dependency. It clears inherited compiler, loader, package discovery, proxy and custom certificate variables. Toolchain flags and pkg-config directories apply to the build process. CMake registry lookup is disabled, project discovery is scoped to the declared prefixes and system paths, and known external prefixes are ignored. Meson refuses fallback downloads. `KERVLO_JOBS` and `KERVLO_LINK_JOBS` accept integers from 1 through 1024. Compile parallelism defaults to the CPU count and LLVM link parallelism defaults to one job.

The compiler and SDK retain their implicit header and library defaults. Upstream configure logic, host utilities and system loader settings still influence the result. Exact build IDs describe inputs and support integrity checking. Independent native builds can produce different bytes.

## Loader policy

Kervlo checks ELF64, native machine, the glibc interpreter and `DT_NEEDED` using `readelf`. Every object must resolve its own dependencies. `DT_RUNPATH` takes precedence over its `DT_RPATH`. The auditor accepts confined absolute search directories and `$ORIGIN` relative paths. Each non-system library needs an unambiguous candidate in the exact runtime closure. Host glibc and compiler runtime names resolve to native root-owned files under the standard library directories after following symlinks. An executable's RUNPATH does not supply search paths to its libraries.

On macOS the auditor uses `lipo` and `otool` for the native slice and Mach-O load commands. System loads may refer to libraries and frameworks in the dyld shared cache. Managed loads use a confined absolute install name, `@loader_path`, or `@rpath` resolved from the loading object's own LC_RPATH. `@executable_path` is supported in the main executable's own load commands. A library that needs a parent's context is rejected. LC_ID_DYLIB identifies a name and the audit resolves the corresponding load for each consumer.

Installed script interpreters and code, pkg-config, CMake, libtool and configuration fields are checked for effective temporary or undeclared managed paths. A path found only in an opaque native binary is reported for review. Debug paths, diagnostics and other embedded strings can be informational. The installed branch of `llvm-config` calculates its directories from the final prefix even though its binary retains build-tree strings. A full OS loader simulation, static archive provenance, user loader overrides, dynamic plugins and arbitrary script or resource lookup remain outside static inspection. The controlled build environment runs trusted upstream code with your user permissions.

## Activation, migration and recovery

- The active profile is a directory of explicitly declared executable and manual exports. Duplicate names fail before switching. A single symlink is replaced with a same-filesystem rename on macOS and Linux. Each dependency remains in its own prefix.
- `clean` retains all profiles. Old profiles and their exact runtime closures remain protected while they occupy store space. `clean --release-rollback` releases all inactive profiles under the store lock. It keeps the active profile and installed builds. A history reference to a released profile ends rollback traversal. You can still activate an installed build by ID. After an interrupted release, rerun the release command to finish or run `clean` to clear marked staging data.
- Activation builds a complete profile under a store lock and revalidates before switching. A failed build, verification or profile creation leaves the prior active link in place. An interrupted build can leave a verified reusable prefix or an owned scratch directory. Retry the command after the store lock is released. Use `clean` to clear abandoned work and redownload a corrupted managed cache entry.
- The kernel releases the advisory lock when the holder exits. Keep the lock file in place. Unexpected ownership, symlinks, inventories, paths or unmarked state need manual inspection. Kervlo stops on these conflicts to protect the data. Root and cache marker creation can be interrupted before the marker is written. An empty directory at that point requires manual confirmation before it may be removed and reinitialized.
- For migration, keep the legacy installation, record the old executable resolution, and add `~/.local/kervlo/active/bin` ahead of legacy user and system paths, behind explicitly selected project tools. Add `~/.local/kervlo/active/share/man` while preserving the platform's default manual paths. Refresh cached resolution with `hash -r` in Bash or `rehash` in Zsh. Inspect the selected paths and preserve the original environment for rollback. Remove Kervlo's path entries from the shell configuration to return to legacy resolution.
- The supported Midnight Commander helper is `~/.local/kervlo/active/bin/kervlo-mc-wrapper-path`. It prints an absolute path to the wrapper installed with that profile's `mc`. Consume this result when initializing the wrapper and retain that profile while using it. Both entry points follow the active profile. Avoid resolving them on opposite sides of a profile switch.

The public Dotfiles contract is the active bin directory, active manual directory, optional CLI link and the Midnight Commander path helper. Kervlo never edits shell startup files or existing legacy installs. It never creates active library, header or pkg-config directories. A build, its activation and its cleanup are separate operations. User processes or filesystem changes outside Kervlo's lock can race with Kervlo. Keep managed paths on local filesystems and free of manually added files.

See the [package guide](packages.md) for recipe authoring, legacy feature decisions and native verification follow-ups.
