# Kervlo

Kervlo builds reviewed source releases as an ordinary user, installs them into independent prefixes, and exposes selected commands through a local activation profile. It uses the host compiler, SDK, linker and system ABI. A single recipe catalog supplies dependency versions, and each installed build records its exact dependency build IDs.

The name **Kervlo** combines *carve* and *loom*: carving represents shaping software from source, while a loom represents weaving individual components into a cohesive environment. Together, they express the project's guiding idea: craft your own software environment.

The Phase 2 implementation targets native macOS and glibc Linux on ARM64 and x86-64. Installation, activation, ABI compatibility, and runtime behavior still require native verification. The [package guide](docs/packages.md) records version-specific checksum provenance, restored legacy features and remaining platform limits.

Every source is checked against its pinned SHA-256 at install time. Maintainers verify the Android Repo launcher signature when reviewing its pin. The Repo 2.65 pin has checksum provenance, and maintainer OpenPGP verification of its exact launcher bytes passed on 2026-12-15. See the [verification procedure and record](docs/packages.md#verify-the-android-repo-release-pin).

Run the CLI from a stable checkout or explicitly link it into your local command directory.

```sh
/path/to/kervlo/bin/kervlo --help
/path/to/kervlo/bin/kervlo doctor git
/path/to/kervlo/bin/kervlo install-cli
```

Use `doctor` for catalog-wide diagnostics or pass a package name to check the prerequisites of that package and its dependencies before planning a build.

Kervlo chooses build jobs from visible CPU limits. Preview the detected limits and an override with `kervlo doctor llvm -j 8 --link-jobs 2`. See the [parallel build policy](docs/usage.md#parallel-builds) for container limits and override precedence.

Run `kervlo build-test git repo` for a focused native install test, or `kervlo build-test` for the available catalog. Each run keeps its own HOME, installations, cache and reports. See the [build-test guide](docs/usage.md#native-build-tests).

Use `kervlo verify NAME` to inspect all installed builds of a package or `kervlo verify NAME BUILD-ID` to inspect one build and its recorded runtime dependencies. Get the full build ID from `kervlo list`.

Preview `kervlo remove NAME --all --dry-run`, `kervlo autoremove --dry-run`, `kervlo remove --all --dry-run` or `kervlo purge --dry-run` before removing installations. See the [removal scopes and confirmation rules](docs/usage.md#remove-installations-and-reset-the-store).

When you are ready to use the selected builds, add `~/.local/kervlo/active/bin` and `~/.local/kervlo/active/share/man` to your shell configuration, or evaluate the output of `kervlo shellenv` there. The command checks the existing managed path structure without changing it. It prints POSIX code for sh, Bash and Zsh that prepends each path to `PATH` or `MANPATH` only when it is absent. Kervlo never edits startup files. This startup form evaluates the code only after the command succeeds. It reports failures and continues:

```sh
if _kervlo_env=$(command kervlo shellenv sh); then
    eval "$_kervlo_env" || printf '%s\n' 'kervlo shellenv: evaluation failed' >&2
else
    printf '%s\n' 'kervlo shellenv: generation failed; PATH and MANPATH are unchanged' >&2
fi
unset _kervlo_env
```

A generator failure leaves `PATH` and `MANPATH` unchanged because its output is not evaluated. An evaluation failure, such as a readonly variable, can leave them partly updated, and Kervlo does not roll them back. The shorter `eval "$(kervlo shellenv)"` cannot detect a failed command, because `eval` succeeds on empty input. See the [shell environment guide](docs/usage.md#shell-environment) for script and Bash or Zsh function forms, failure handling and limits. `shellenv` received static verification under Phase 4. Native shell, lifecycle and cross-platform acceptance (ST01–ST36) was not run.

The optional CLI link is `~/.local/bin/kervlo`. The [operator guide](docs/usage.md) covers host prerequisites, commands, recovery, and the Midnight Commander helper.

Kervlo works independently of [Dotfiles](https://github.com/wonmin82/dotfiles). The [implementation plan](docs/implementation-plan.md) records the Phase 4 completion policy and verification limits. [Issue #1](https://github.com/wonmin82/kervlo/issues/1) tracks Kervlo, [Issue #3](https://github.com/wonmin82/kervlo/issues/3) tracks the `shellenv` interface and [Dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47) tracks shell integration.

## License

[MIT](LICENSE). Upstream packages retain their own licenses.
