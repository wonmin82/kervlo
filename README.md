# Kervlo

[PR #34](https://github.com/wonmin82/kervlo/pull/34) merged the TOML catalog and developer CLI into `main`. [Epic #9](https://github.com/wonmin82/kervlo/issues/9) is closed. See the [static evidence](docs/n05-evidence.md) and [package comparison](docs/n05-parity.md). Full platform verification and release qualification remain pending. Use Python 3.11+ and a separate private HOME for a fresh store. Leave older stores with their original checkout and interpreter.

Kervlo builds reviewed source releases as an ordinary user, installs them into independent prefixes, and exposes selected commands through a local activation profile. It uses the host compiler, SDK, linker and system ABI. A single recipe catalog supplies dependency versions, and each installed build records its exact dependency build IDs.

The name **Kervlo** combines *carve* and *loom*: carving represents shaping software from source, while a loom represents weaving individual components into a cohesive environment. Together, they express the project's guiding idea: craft your own software environment.

The Phase 2 implementation targets native macOS and glibc Linux on ARM64 and x86-64. Installation, activation, ABI compatibility, and runtime behavior still require native verification. The [package guide](docs/packages.md) records version-specific checksum provenance, restored legacy features and remaining platform limits.

Every source is checked against its pinned SHA-256 at install time. Maintainers verify the Android Repo launcher signature when reviewing its pin. The Repo 2.65 pin has checksum provenance, and maintainer OpenPGP verification of its exact launcher bytes passed on 2026-12-15. See the [verification procedure and record](docs/packages.md#verify-the-android-repo-release-pin).

From a stable checkout, run `setup` once to check Python and install the optional link at `~/.local/bin/kervlo`. Use the checkout path directly if you prefer. Only `setup -h` and `setup --help` work without starting Python.

```sh
./bin/kervlo setup &&
    "$HOME/.local/bin/kervlo" --help &&
    "$HOME/.local/bin/kervlo" doctor git
```

If setup fails or you cancel, stop here. Preserve any conflict at the official path and retry from the original checkout. Only use the link after successful setup.

Replace `install-cli` in scripts with `setup`. For unattended registration or a missing or old system Python, use `./bin/kervlo setup --python /opt/python/bin/python3.13` with your own stable executable. Plain setup prompts only when selection is needed and stdin and stderr are terminals. Repeating a healthy setup makes no changes. A nonempty `KERVLO_PYTHON` overrides the saved path in `~/.config/kervlo/python`, followed by system `python3`. Use `unset KERVLO_PYTHON` to try the persistent default.

Keep the interpreter available across shells. Stable executable links are supported. Avoid virtual environments, shims and `@` in the selected or running path. To restore system selection, move the inspected setting aside and rerun setup. After changing Python, run `kervlo verify --all` for existing installations. CLI startup alone cannot establish Vim compatibility. See [setup and recovery](docs/usage.md#setup-and-recovery) for permissions, diagnostics and Build ID effects.

Use `doctor` for catalog-wide diagnostics or pass package names to check the prerequisites of those packages and their dependencies before planning a build.

Kervlo chooses build jobs from visible CPU limits. Preview the detected limits and an override with `kervlo doctor llvm -j 8 --link-jobs 2`. See the [parallel build policy](docs/usage.md#parallel-builds) for container limits and override precedence.

**Before sharing a terminal**, check [developer output](docs/usage.md#developer-build-output). Developer progress defaults to filtered output. Only explicit `--progress=raw` mirrors installer text and may expose credentials, paths and arguments. Keep captures private. Ordinary installs forward tool output in full mode.

Use `--format=tsv` for scripted `list` and `check`, especially through a PTY. Automatic tables depend on stdout, CI and TERM. Automatic progress uses compact output only with both terminals, usable TERM and no nonempty CI setting. Otherwise it uses full output. See [display and migration](docs/usage.md#display-and-migration).

Follow the [verification policy](AGENTS.md#4-verification). Native commands require explicit authorization and an isolated environment. On an approved physical glibc Linux host, `./bin/kervlo dev verify --with-smoke` checks a clean candidate before a full standard installation and an independent report check. Save the exit status immediately and preserve both roots.

For routine development, `dev verify` permits local edits and skips smoke. The separate `dev smoke` checks a clean Linux candidate offline without a run ID. Use `kervlo dev runs list` and `kervlo dev runs show ID` to inspect saved results. Keep stdout separate for the assigned run ID and summary. Progress and failure details use stderr. Both roots are retained by default. Use `dev runs logs ID` to check evidence bindings. A command failure can have zero affected items. An unknown count means the saved evidence cannot establish an exact total. An unknown environment state blocks removal even when the command result is readable. Check the committed command outcome and the separate full acceptance verdict. [Historical Epic #9 handoff](docs/dev-verification.md).

Run `kervlo dev build git repo` for a focused native install test, or `kervlo dev build` for the available catalog. Each run keeps its own HOME, installations, cache and reports. See the [developer guide](docs/usage.md#native-build-tests).

Most commands accept several packages in one request. `install` and `upgrade` plan all builds together, build them one at a time and switch the active profile at most once. `NAME:BUILD-ID` selects an exact installed build by the full ID from `kervlo list --format=tsv`. For interactive use, `activate`, `verify` and `remove` also accept a unique 4–63 digit lowercase hexadecimal prefix. Actual prefix removal requires explicit terminal confirmation and rejects `--yes`. `NAME@VERSION` is reserved and unsupported.

```sh
kervlo install git vim tmux
kervlo upgrade --all
kervlo verify git vim
kervlo deactivate git vim
kervlo rollback git vim
kervlo remove git vim --all --dry-run
```

Use `kervlo verify NAME` to inspect all installed builds of a package or `kervlo verify NAME:BUILD-ID` to inspect one build and its recorded runtime dependencies.

This release removes the positional `activate NAME BUILD-ID`, `remove NAME BUILD-ID` and `verify NAME BUILD-ID` forms. Scripts must use `NAME:BUILD-ID`, for example `kervlo verify git:BUILD-ID`. A request is not transactional: completed builds stay installed after a later failure and are reused when you run the command again. The engine change can give the next install or upgrade new build IDs and rebuild packages. See [multi-package operations](docs/usage.md#multi-package-operations) for `--all`, overlapping `verify` selections, removal modes, the rejection of upgrades that would lose public exports, and recovery.

Preview `kervlo remove NAME:BUILD-ID --dry-run`, `kervlo remove NAME --all --dry-run`, `kervlo autoremove --dry-run`, `kervlo remove --all --dry-run` or `kervlo purge --dry-run` before removing installations. See the [removal scopes and confirmation rules](docs/usage.md#remove-installations-and-reset-the-store).

When you are ready to use the selected builds, add `~/.local/kervlo/active/bin` and `~/.local/kervlo/active/share/man` to your shell configuration, or evaluate the output of `kervlo shellenv` there. The command checks the existing managed path structure without changing it. It prints POSIX code for sh, Bash and Zsh that prepends each path to `PATH` or `MANPATH` only when it is absent. Kervlo never edits startup files. After successful setup, use this Zsh startup function with the trusted official link. Keep setup out of startup files. The function returns 1 for generation failure and 2 for evaluation failure.

```sh
kervlo_shellenv() {
    local code
    code=$("$HOME/.local/bin/kervlo" shellenv zsh) || {
        printf '%s\n' 'kervlo shellenv: generation failed' >&2
        return 1
    }
    eval "$code" || {
        printf '%s\n' 'kervlo shellenv: evaluation failed' >&2
        return 2
    }
}
kervlo_shellenv
```

A generator failure leaves `PATH` and `MANPATH` unchanged because its output is not evaluated. An evaluation failure, such as a readonly variable, can leave them partly updated, and Kervlo does not roll them back. The shorter `eval "$(kervlo shellenv)"` cannot detect a failed command, because `eval` succeeds on empty input. See the [shell environment guide](docs/usage.md#shell-environment) for script and Bash or Zsh function forms, failure handling and limits. `shellenv` received static verification under Phase 4. Native shell, lifecycle and cross-platform acceptance (ST01–ST36) was not run.

Automatic startup may suppress diagnostics. With a verified link, run `"$HOME/.local/bin/kervlo" shellenv zsh` directly to see errors. Otherwise return to the original checkout and run `./bin/kervlo setup` after inspecting the destination. Setup returns 0 for success or help, 1 for cancellation or failure, 2 for incorrect syntax and 130 for a handled interrupt. The [operator guide](docs/usage.md) covers host prerequisites, commands, recovery, and the Midnight Commander helper.

Kervlo works independently of [Dotfiles](https://github.com/wonmin82/dotfiles). The [implementation plan](docs/implementation-plan.md) records the Phase 4 completion policy and verification limits. [Issue #1](https://github.com/wonmin82/kervlo/issues/1) tracks Kervlo, [Issue #3](https://github.com/wonmin82/kervlo/issues/3) tracks the `shellenv` interface, [Issue #7](https://github.com/wonmin82/kervlo/issues/7) tracks multi-package operations and [Dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47) tracks shell integration.

## License

[MIT](LICENSE). Upstream packages retain their own licenses.
