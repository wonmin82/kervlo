# AGENTS.md

Follow explicit user and applicable path-specific instructions within scope. Inspect actual files, documentation, and current repository state before edits.

## 1. Project and design

Kervlo is an independent rootless source-build and installation framework targeting native macOS and Linux (ARM64 and x86-64). Default branch: `main`. Keep the engine small, recipes explicit, and contracts documented. Prefer correct, safe, simple, portable, maintainable solutions; reuse standard features. Avoid duplicate inventories, speculative abstractions, unnecessary options, dependencies, and compatibility layers.

Kervlo must never invoke external package managers or implicitly install host prerequisites. Preserve the host SDK, ABI, and system toolchain. Use independent package/build prefixes, exact dependency identities, controlled build environments, and selective executable exports. Do not introduce global compiler, header, or dynamic-library search paths, shared active libraries/headers, or Dotfiles dependencies. Native isolation is not a security sandbox or proof of reproducibility.

## 2. Coding and portability

- English identifiers, new comments, docs, commits, and PRs; reply in the user's language.
- Bash 3.2-compatible entry points and libraries, independent of working directory; account for GNU/BSD differences and Rosetta. Prefer capability detection; isolate platform-specific code.
- Quote expansions, use arrays for arguments, avoid `eval`, unsafe splitting and unnecessary output parsing. Preserve error semantics; justify shell options, traps, and cleanup.
- Keep declarations simple and deterministic. Only trusted repository recipes may contain executable code. Never execute downloaded metadata or installed state as shell code. Validate names, versions, checksums, dependencies, paths, and exports before use.
- Keep CLI, recipes, metadata, and documentation aligned. Document platform-specific limitations, migration and recovery. Do not present planned features as implemented.

## 3. Safety and ownership

Enforce rootless operation, trusted source URLs and verified checksums, archive traversal/link safety, path containment, ownership, type/permission and conflict checks. Preserve unmanaged data. Limit writes/deletion to verified managed resources; reject unexpected links and files. Use isolated build workspaces and lock/revalidation around state changes. Keep the old activation profile until a new one is complete and verified. Protect referenced dependencies and retained rollback profiles; report partial failure/recovery. Do not claim race-free or fully transactional installation.

Repository implementation does not authorize actual package builds, deployment, user configuration changes, system modifications, host package installs/upgrades/removals, or deleting unrelated files. Preserve existing user work and legacy `~/.local` data. No credentials, personal paths, build outputs or secrets in commits. Do not automatically edit shell startup files. Do not import legacy Git history; do not copy third-party or legacy code without respecting applicable licenses.

## 4. Verification

Initial implementation and integration are **static verification only**. Use already available tools for local verification, including `bash -n`, `zsh -n` if relevant, ShellCheck and `git diff --check`. Review recipe and source metadata, dependency graphs, CMake options, architecture, path safety, failure handling, portability and documentation. GitHub-hosted CI runners may install missing tools required by the static workflow from the runner's package repositories. Official docs and release metadata may be read. Do not download Kervlo build sources or dependencies, configure, compile or install packages, execute package/CLI/runtime fixtures, launch services, deploy or benchmark. Git operations and static-check tools are permitted within authorized scope.

Record exact commands, SHA/tree, actual pass/fail/skip/unavailable/not-run and reasons. Distinguish static code implementation from demonstrated runtime behavior. Missing tools are limitations, not passing results. No fabricated evidence, suppressed failures, or weakening mandatory CI/merge conditions. If an existing CI would execute prohibited checks, report the conflict before triggering it. Future native verification requires explicit authorization. Never test actual user resources.

Verify the Android Repo launcher signature during recipe registration and updates, and record the evidence and exact artifact checksum. Installation checks the pinned SHA-256 for every source.

Keep approved security and safety rules, user-data protections, verification scope, local software-installation limits, required features, completion criteria, and Git and PR permissions in force. Obtain explicit user authorization for policy changes in these areas. Documentation corrections may align wording with the approved behavior.

## 5. Git workflow

Before edits inspect repository root, branch, `git status --short`, staged/unstaged/untracked changes and relevant issues/PRs. Preserve user work; no auto-stash/reset/overwrite/deletion. For independent development, fetch and start from the latest target, normally `origin/main`. Do not fetch or branch needlessly for review/planning. Offline, disclose stale refs. Check worktrees before switching/rewriting.

- New branches: `codex/<issue-number>-<short-description>` when an issue exists; otherwise `codex/<short-description>`. Use lowercase English kebab-case. Honor explicit branch names; preserve branches of existing PRs.
- No direct `main` commits/pushes except explicit authorization (including initial repository setup). One purpose per commit; stage intended files explicitly; inspect `git diff --cached`. Do not import or rewrite historical Dotfiles commits.
- Review-only: read-only inspection, no product edits, Git history changes, publication or deployment without authorization.
- For authorized merge preparation/PR sync, verify head/target repositories and branches, record reviewed remote head SHA, preserve all reviewed changes and rebase on latest target when required. Never publish partial rebase or rewrite unreviewed changes. Use `--force-with-lease=refs/heads/<branch>:<reviewed-sha>` only for authorized rewriting; no unconditional force. On lease failure inspect/reconcile; do not blindly retry.

## 6. Commit messages

Use an English single-line imperative subject `type(scope): concise change summary` or `type: concise change summary` (optional scope, no final period). Types: feat, fix, refactor, perf, docs, test, style, build, chore, ci, revert, merge (actual merges only). Aim for 50 display columns; review subjects over 72, not hard limits. Use blank lines between subject, headings and content. One line per paragraph/bullet unless structure requires. Do not fabricate validation.

```text
type(scope): concise change summary

## Motivation

- Reason for change.

## Changes

- Significant changes and observable effects.

## Validation

- Actual commands/results and unexecuted checks with reasons.

## Impact and Follow-up

- Compatibility, migration, operational changes or remaining work.
```

First three sections required; last optional. Use neutral references (`Refs #20`) unless closure authorized and issue resolved. Use `git commit -F "$commit_message_file"` with actual newlines; inspect final message and diff. PR merge subject: `merge(scope): concise change summary (#PR_NUMBER)` or `merge: concise change summary (#PR_NUMBER)` with the same body structure. Scope optional; PR number required for PR merges.

## 7. Pull requests and cross-repository work

Use English PR title and Summary, Changes, Validation sections. Review full target-relative diff and latest HEAD evidence; include compatibility, migration, limitations, related issues and follow-up. Use separate Git branches/commits/PRs for separate repositories. Explicitly read both repositories' AGENTS.md when coordinating work. Keep the public path interface stable; no shared implementation, submodule or subtree. Do not change Dotfiles as part of Kervlo implementation unless separately authorized.

Before pushes or merge-triggering actions, check auto-merge, merge queue, automatic branch deletion, issue-closing keywords/associations and protection/CI implications. If unverifiable or outside authorization, stop/report; do not silently change settings. Merge only on explicit request, after required approvals/checks on latest HEAD, no unresolved blockers, appropriate target sync and reviewed message/evidence. Default merge commit; squash/rebase merge only if explicit. Verify head SHA at merge; never bypass protections. After merge confirm actual integration, SHA, message, checks and authorized cleanup. Branch deletion and issue closure require explicit authorization. Separate implementation completion, static verification, runtime verification, merge readiness and actual merge.
