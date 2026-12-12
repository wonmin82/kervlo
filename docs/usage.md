# Use and operate Kervlo

## Host prerequisites

| Platform | Architecture | Required native environment |
| --- | --- | --- |
| macOS | ARM64, x86-64 | Apple Clang and C++, selected macOS SDK and linker from Xcode or Command Line Tools, `xcrun`, `otool`, `lipo`, GNU Make |
| Linux | ARM64, x86-64 | Native GCC and G++, glibc and C/C++ development headers, GNU binutils including `readelf`, GNU Make |
| Both | Native only | Bash 3.2+, Python 3.9+ with gzip/bzip2/xz stdlib support, curl, Perl, and base Unix utilities such as patch, sed, awk and tar |

On Apple Silicon use an ARM64 terminal and interpreter. Kervlo rejects Rosetta, unsupported kernel and architecture combinations, non-native compiler triples, and Linux hosts without the expected glibc loader. Some packages impose additional tool versions. Meson and the Midnight Commander dependency chain need Python 3.10+. Use an absolute path in `KERVLO_PYTHON` for a compatible, trusted interpreter when the system Python is older. Keep it at that path for installed Python launchers. SDK and compiler changes can require a fresh build. The SDK path and runtime ABI identities are part of the build record.

Android Repo requires a trusted OpenPGP keyring. Set `KERVLO_KEYRING` to an absolute path containing the release key whose full fingerprint is listed in the [package guide](packages.md). Use `KERVLO_GPGV` for an absolute path to an already provisioned `gpgv` outside the system PATH. The keyring stays under the caller's control. Kervlo verifies the full signer fingerprint.

`doctor` prints the selected toolchain, architecture and missing prerequisites. Provision any required tools before invoking an install. `HOME` must be an owned, canonical directory with portable build-path characters, including no spaces.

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
| `clean [--release-rollback]` | Clear managed downloads and interrupted work, and release older profiles. The option also releases the immediate predecessor | Yes |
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

Kervlo orders exact package/version dependencies before their consumers and records actual build IDs for both build-only and runtime dependencies. Build-only tools remain private to the build. Each installed prefix records its runtime edges so protection and inspection include transitive libraries. Build identity covers source URLs and hashes, recipes, patches, engine contents, toolchain and SDK identity, options, exports and actual dependency IDs. Identical IDs are a reuse key, with integrity checks against the installed inventory.

Builds configure against the final prefix and install into a same-filesystem staging image. Kervlo validates the image, seals files and directories against incidental writes and publishes by rename. A package prefix is eligible for activation only after its ownership, inventory, exports and runtime references verify. Plain JSON records are data. Downloads, installed records and profile state are never sourced as shell scripts.

The worker uses an allowlist of host utilities and exact managed build-tool paths with private `HOME` and `TMPDIR`. It clears inherited compiler, loader, package discovery, proxy and custom certificate variables. Toolchain flags and pkg-config directories apply to the build process. CMake registry lookup is disabled, project discovery is scoped to the declared prefixes and system paths, and known external prefixes are ignored. Meson refuses fallback downloads. `KERVLO_JOBS` and `KERVLO_LINK_JOBS` accept integers from 1 through 1024. Compile parallelism defaults to the CPU count and LLVM link parallelism defaults to one job.

The compiler and SDK retain their implicit header and library defaults. Upstream configure logic, host utilities and system loader settings still influence the result. Exact build IDs describe inputs and support integrity checking. Independent native builds can produce different bytes.

## Loader policy

Kervlo checks ELF class, architecture, glibc interpreter and dynamic entries using `readelf`. It checks Mach-O architecture, load commands, install names and LC_RPATH using `lipo` and `otool`. It examines native objects throughout each build and each declared runtime prefix, including shared library objects. The usual Linux glibc, C++ and compiler runtimes and macOS system library and framework locations are allowed. Other dynamic references must resolve in the installation or its exact runtime closure.

Each ELF object must resolve its own dependencies through its effective RPATH or RUNPATH and approved ABI locations. A parent's RUNPATH does not make a child resolvable. Mach-O managed references must resolve against the object's own loader paths or absolute managed install paths. Arbitrary loader hooks and unresolved paths fail verification. The checker also scans binaries, executable scripts, and installed pkg-config, libtool and CMake integration files for temporary build paths. It never executes the installed programs.

Native loader configuration, injected libraries, late-loaded plugins, SDK availability, static archives chosen during linking, and programs launched by scripts need separate runtime review. The controlled build environment runs trusted upstream build code with your user permissions.

## Activation, migration and recovery

- The active profile is a directory of explicitly declared executable and manual exports. Duplicate names fail before switching. A single symlink is replaced with a same-filesystem rename on macOS and Linux. Each dependency remains in its own prefix.
- The current and immediately previous profile are kept by default. All older profiles remain protected until `clean`. Run `clean --release-rollback` only when you want to give up the immediate rollback profile. Cleanup leaves installations available for explicit activation or removal.
- Activation builds a complete profile under a store lock and revalidates before switching. A failed build, verification or profile creation leaves the prior active link in place. An interrupted build can leave a verified reusable prefix or an owned scratch directory. Retry the command after the store lock is released. Use `clean` to clear abandoned work and redownload a corrupted managed cache entry.
- The kernel releases the advisory lock when the holder exits. Keep the lock file in place. Unexpected ownership, symlinks, inventories, paths or unmarked state need manual inspection. Kervlo stops on these conflicts to protect the data. Root and cache marker creation can be interrupted before the marker is written. An empty directory at that point requires manual confirmation before it may be removed and reinitialized.
- For migration, keep the legacy installation, record the old executable resolution, and add `~/.local/kervlo/active/bin` ahead of legacy user and system paths, behind explicitly selected project tools. Add `~/.local/kervlo/active/share/man` while preserving the platform's default manual paths. Refresh cached resolution with `hash -r` in Bash or `rehash` in Zsh. Inspect the selected paths and preserve the original environment for rollback. Remove Kervlo's path entries from the shell configuration to return to legacy resolution.
- The supported Midnight Commander helper is `~/.local/kervlo/active/bin/kervlo-mc-wrapper-path`. It prints an absolute path to the wrapper installed with that profile's `mc`. Consume this result when initializing the wrapper and retain that profile while using it. Both entry points follow the active profile. Avoid resolving them on opposite sides of a profile switch.

The public Dotfiles contract is the active bin directory, active manual directory, optional CLI link and the Midnight Commander path helper. Kervlo never edits shell startup files or existing legacy installs. It never creates active library, header or pkg-config directories. A build, its activation and its cleanup are separate operations. User processes or filesystem changes outside Kervlo's lock can race with Kervlo. Keep managed paths on local filesystems and free of manually added files.

See the [package guide](packages.md) for recipe authoring, legacy feature decisions and native verification follow-ups.
