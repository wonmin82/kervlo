# Kervlo

Craft your own software environment.

**Build from source. Install in isolation. Run natively.**

Kervlo is a planned lightweight, rootless, source-based package manager for Linux and macOS. It will build pinned upstream sources into independent prefixes, manage explicit dependencies, and expose selected executables without replacing operating-system files or globally injecting compiler and library search paths.

## Status

Repository initialization (Phase 1). The CLI and package recipes are not implemented yet. Initial implementation will undergo static verification only; native build, installation, activation, ABI compatibility, and runtime verification remain pending.

## Design

- Bash 3.2 or later; native macOS and Linux on ARM64 and x86-64 are target platforms, not verified compatibility claims.
- No invocation of external package managers, implicit privilege escalation, or system-library replacement. The host supplies a documented bootstrap compiler, SDK/system ABI, and base utilities.
- Pinned official sources, independently installed package/build prefixes, exact dependency references, controlled build environments, and selective command activation.
- LLVM uses a three-stage self-hosted build, preserving the host ABI by default.
- Independent of [Dotfiles](https://github.com/wonmin82/dotfiles). Shell integration is optional.

The planned stable interface is `~/.local/kervlo/active/bin` and `~/.local/kervlo/active/share/man`. The optional CLI entry point is `~/.local/bin/kervlo`. Kervlo does not edit shell startup files automatically.

See [implementation plan](docs/implementation-plan.md) for the planned CLI, architecture, package scope, migration, and verification policy. See [AGENTS.md](AGENTS.md) for development instructions. Dotfiles integration is tracked in [dotfiles #47](https://github.com/wonmin82/dotfiles/issues/47).

## License

MIT. See [LICENSE](LICENSE). Third-party source packages retain their own licenses; this license covers original Kervlo code and documentation.
