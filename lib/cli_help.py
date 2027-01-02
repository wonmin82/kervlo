"""Public syntax and help copy. Option groups are populated from registered actions."""

import argparse
import re
import sys

import console


GROUPS = {'Packages': {'install': 'Build or reuse packages and activate public exports',
              'upgrade': 'Update active packages to the reviewed versions',
              'list': 'Show recipes, installed builds and active versions',
              'check': 'Compare recipe pins with upstream candidates'},
 'Inspect': {'plan': 'Preview the static build order and dependencies',
             'doctor': 'Check build and runtime prerequisites',
             'verify': 'Verify builds and their runtime dependencies'},
 'Profiles': {'activate': 'Switch to specific installed builds',
              'deactivate': 'Stop exporting commands without removing builds',
              'rollback': 'Restore previous builds from retained profiles'},
 'Cleanup': {'remove': 'Remove selected builds or reset all installations',
             'autoremove': 'Remove unused private builds',
             'clean': 'Clear managed downloads and temporary files',
             'purge': 'Reset profiles, installations and managed caches'},
 'Tools': {'setup': 'Choose Python and link the Kervlo CLI',
           'shellenv': 'Print shell code for PATH and MANPATH',
           'recipe': 'Validate package recipes offline',
           'dev': 'Run isolated builds, tests and history commands'}}

OPTIONS = {'--all': 'Install all enabled public packages and dependencies.',
 '--jobs': 'Set compile jobs or the LLVM stage limit (1-1024).',
 '--link-jobs': 'Set the LLVM link job limit (1-1024).',
 '--diagnostics': 'Scan native binaries for embedded paths.',
 '--progress': 'Choose auto (default), compact or full.',
 '--help': 'Show this help and exit.',
 'upgrade --all': 'Upgrade every active package.',
 '--format': 'Choose auto (default), tsv or table.',
 '--json': 'Print the plan as JSON.',
 'verify --all': 'Check every installed build.',
 'deactivate --all': 'Switch to an empty profile.',
 'remove --all': 'With names, select all their builds. Alone, reset all installations and rollback '
                 'history.',
 '--dry-run': 'Preview only, even with --yes.',
 '--yes': 'Skip eligible bulk prompts. Safety checks still apply.',
 'autoremove --yes': 'Skip the prompt. All safety checks still apply.',
 '--release-rollback': 'Release all inactive rollback profiles and keep caches.',
 'purge --yes': 'Skip the prompt. All safety checks still apply.',
 'recipe validate --all': 'Validate the entire catalog.',
 'dev build --all': 'Select every enabled package.',
 '--functional': 'Run functional tests after installation.',
 '--acceptance': 'Run functional tests, then acceptance tests.',
 'dev build --progress': 'Choose auto (default), compact, full or raw.',
 '--with-smoke': 'Require smoke checks first and retain both roots.',
 '--clean-on-success': 'Remove the routine test environment after success.',
 'dev verify --progress': 'Choose auto (default), compact, full or raw.',
 'dev runs clean --yes': 'Skip the prompt. All safety checks still apply.',
 'dev runs purge --yes': 'Skip the prompt. All safety checks still apply.'}

MODES = {'auto': 'Use compact if stdout and stderr are TTYs, CI is unset or empty, and TERM is set, nonempty '
         'and not dumb. Otherwise use full.',
 'compact': 'Show the current stage and verified counters.',
 'full': 'Keep a filtered history of progress.',
 'raw': 'Opt in to live installer output with terminal controls escaped.'}

COMMANDS = {'install': {'about': 'Build or reuse packages and activate the requested public commands.',
             'usage': ['kervlo install NAME [NAME ...] [OPTIONS]', 'kervlo install --all [OPTIONS]'],
             'notes': ['Auto uses compact with two usable TTYs outside CI, otherwise full. Compact '
                       'summarizes tool output and gives recovery hints. Full streams it unchanged.'],
             'examples': ['kervlo install tmux',
                          'kervlo install git vim -j 8 --progress=full',
                          'kervlo install llvm -j 8 --link-jobs 1']},
 'upgrade': {'about': 'Update active packages to the versions pinned in the recipes.',
             'usage': ['kervlo upgrade NAME [NAME ...] [OPTIONS]', 'kervlo upgrade --all [OPTIONS]'],
             'notes': ['Use kervlo install for inactive packages. Auto uses compact with two usable '
                       'TTYs outside CI, otherwise full. Compact summarizes tool output and gives '
                       'recovery hints. Full streams it unchanged.'],
             'examples': ['kervlo upgrade tmux', 'kervlo upgrade --all --progress=compact']},
 'list': {'about': 'List recipe pins, installed builds and active versions.',
          'usage': ['kervlo list [--format FORMAT]'],
          'notes': ['Auto shows a table if stdout is a TTY, CI is unset or empty, and TERM is set, '
                    'nonempty and not dumb. Otherwise it uses TSV. Redirecting stderr alone does not '
                    'change the format.',
                    'TSV keeps the original fields and full 64-digit Build ID in column 4 of active or '
                    'installed rows. Check for exit 0 in scripts. Tables shorten IDs only when all '
                    'builds for a package are known. Unique prefixes start at 7 digits. An unreadable '
                    'profile gives unknown and exit 1.'],
          'examples': ['kervlo list', 'kervlo list --format=tsv']},
 'check': {'about': 'Compare each recipe pin with candidates from one upstream response.',
           'usage': ['kervlo check [--format FORMAT]'],
           'notes': ['Auto shows a table if stdout is a TTY, CI is unset or empty, and TERM is set, '
                     'nonempty and not dumb. Otherwise it uses TSV. Redirecting stderr alone does not '
                     'change the format.',
                     'TSV preserves the original fields. Upstream is a candidate for review. Upgrades '
                     'use committed pins. Successful lookups go to stdout. Failed lookups go to stderr '
                     'and cause exit 1.'],
           'examples': ['kervlo check', 'kervlo check --format=tsv']},
 'plan': {'about': 'Show the static build plan for this platform.',
          'usage': ['kervlo plan NAME [NAME ...] [--json]'],
          'notes': ['This does not check installed builds or decide which ones can be reused.'],
          'examples': ['kervlo plan git tmux', 'kervlo plan llvm --json']},
 'doctor': {'about': 'Check prerequisites and preview available build parallelism.',
            'usage': ['kervlo doctor [NAME ...] [OPTIONS]'],
            'notes': ['Omit names to inspect the full catalog. Auto uses compact with two usable TTYs '
                      'outside CI, otherwise full.'],
            'examples': ['kervlo doctor', 'kervlo doctor llvm -j 8 --progress=full']},
 'verify': {'about': 'Check installed builds and their runtime dependencies.',
            'usage': ['kervlo verify SELECTOR [SELECTOR ...] [OPTIONS]',
                      'kervlo verify --all [OPTIONS]'],
            'notes': ['Use NAME for all builds or NAME:BUILD-ID for one. Use lowercase hex. Supply all '
                      '64 digits or a unique prefix of 4-63 digits for that package. If ambiguous, use '
                      'more digits. Use full IDs in scripts. Auto uses compact with two usable TTYs '
                      'outside CI, otherwise full.'],
            'examples': ['kervlo verify tmux',
                         'kervlo verify git:9da1 --progress=full',
                         'kervlo verify --all']},
 'activate': {'about': 'Verify all selected builds before switching profiles if needed.',
              'usage': ['kervlo activate NAME:BUILD-ID [NAME:BUILD-ID ...] [OPTIONS]'],
              'notes': ['Pick one installed build with public exports per package. Use lowercase hex. '
                        'Supply all 64 digits or a unique prefix of 4-63 digits for that package. If '
                        'ambiguous, use more digits. Use full IDs in scripts. Set build_id to the full '
                        'ID for git.'],
              'examples': ['kervlo activate "git:$build_id"']},
 'deactivate': {'about': 'Stop exporting commands while keeping the installed builds.',
                'usage': ['kervlo deactivate NAME [NAME ...] [OPTIONS]',
                          'kervlo deactivate --all [OPTIONS]'],
                'examples': ['kervlo deactivate tmux']},
 'rollback': {'about': 'Restore the newest different retained build of each named package.',
              'usage': ['kervlo rollback NAME [NAME ...] [OPTIONS]'],
              'examples': ['kervlo rollback tmux', 'kervlo rollback git vim']},
 'remove': {'about': 'Remove installed builds after checking profiles and dependencies.',
            'usage': ['kervlo remove NAME:BUILD-ID [NAME:BUILD-ID ...] [OPTIONS]',
                      'kervlo remove NAME [NAME ...] --all [OPTIONS]',
                      'kervlo remove --all [OPTIONS]'],
            'notes': ['Use lowercase hex. Supply all 64 digits or a unique prefix of 4-63 digits for '
                      'that package. If ambiguous, use more digits. Use full IDs in scripts. A repeated '
                      'token exits 2. Two tokens resolving to one build block removal.'],
            'warning': 'A single eligible build selected by full ID is removed without a prompt. Any '
                       'prefix requires confirmation of full IDs and forbids --yes for actual removal. '
                       'A dry run overrides --yes. A full reset keeps managed caches.',
            'examples': ['kervlo remove git:c5ad --dry-run',
                         'kervlo remove tmux --all --dry-run',
                         'kervlo remove --all --dry-run']},
 'autoremove': {'about': 'Remove unreferenced private builds.',
                'usage': ['kervlo autoremove [--dry-run] [-y]'],
                'warning': 'This can include private packages installed explicitly.',
                'examples': ['kervlo autoremove --dry-run']},
 'clean': {'about': 'Clear managed downloads and interrupted build or staging data.',
           'usage': ['kervlo clean [--release-rollback]'],
           'warning': 'Releasing history removes rollback options.',
           'examples': ['kervlo clean']},
 'purge': {'about': 'Reset installations, profiles and managed caches.',
           'usage': ['kervlo purge [--dry-run] [-y]'],
           'warning': 'This removes all installed builds and rollback history. Preview before '
                      'confirming.',
           'examples': ['kervlo purge --dry-run']},
 'shellenv': {'about': 'Print POSIX shell code that updates PATH and MANPATH.',
              'usage': ['kervlo shellenv [SHELL]'],
              'notes': ['SHELL is sh (default), bash or zsh. All receive the same POSIX code. Existing '
                        'entries keep their positions. No files or Kervlo state change.'],
              'warning': 'Check that generation succeeded before evaluating the code. The short eval '
                         'form can hide a generator failure. Evaluation can leave PATH or MANPATH '
                         'partly updated. See docs/usage.md for safe startup examples.',
              'examples': ['kervlo shellenv zsh']},
 'recipe': {'about': 'Inspect TOML package declarations offline.',
            'usage': ['kervlo recipe COMMAND [ARGS...]'],
            'commands': {'validate': 'Check recipes, patches and test tools on all four targets.'},
            'examples': ['kervlo recipe validate tmux']},
 'recipe validate': {'about': 'Validate TOML recipes offline across supported platforms.',
                     'usage': ['kervlo recipe validate NAME [NAME ...]', 'kervlo recipe validate --all'],
                     'examples': ['kervlo recipe validate tmux', 'kervlo recipe validate --all']},
 'dev': {'about': 'Build and test in isolated environments.',
         'usage': ['kervlo dev COMMAND [ARGS...]'],
         'commands': {'build': 'Test installation in a private home.',
                      'smoke': 'Check a clean Linux checkout offline.',
                      'verify': 'Run the full local Linux plan and reread its report.',
                      'runs': 'Inspect retained runs or remove their data.'},
         'notes': ['Use kervlo dev COMMAND --help for options.'],
         'examples': ['kervlo dev build --help', 'kervlo dev runs list']},
 'dev build': {'about': 'Install in an isolated home. All enabled public and private packages are '
                        'selected by default.',
               'usage': ['kervlo dev build [NAME ... | --all] [--functional | --acceptance] [OPTIONS]'],
               'notes': ['Repeat --progress only with the same value. Progress, warnings and '
                         'diagnostics use stderr. All modes preserve the install log. After allocation, '
                         'stdout shows one ID in the final summary. A TTY shows "==> Run <id>" and '
                         'redirected stdout shows "RUN_ID=<id>".',
                         'Default is install only. Test levels require the full catalog, a test policy '
                         'and an approved isolated host.'],
               'warning': None,
               'examples': ['kervlo dev build llvm',
                            'kervlo dev build tmux --functional --progress=full']},
 'dev smoke': {'about': 'Check a clean Linux checkout offline.',
               'usage': ['kervlo dev smoke'],
               'notes': ['Use a complete, clean checkout on an approved physical glibc Linux host '
                         '(x86_64 or ARM64). Run as a regular user with local Git and Python 3.11+ '
                         '(3.x). No Run ID is allocated. Run without arguments to start checks. Use -h '
                         'or --help alone for help.'],
               'examples': ['kervlo dev smoke']},
 'dev verify': {'about': 'Run the full standard local Linux plan and verify its saved report.',
                'usage': ['kervlo dev verify [--with-smoke | --clean-on-success] [OPTIONS]'],
                'notes': ['With --with-smoke, specify each execution option at most once. Otherwise, '
                          'repeat --progress only with the same value. Progress, warnings and '
                          'diagnostics use stderr. All modes preserve the install log. After '
                          'allocation, stdout shows one ID in the final summary. A TTY shows "==> Run '
                          '<id>" and redirected stdout shows "RUN_ID=<id>".',
                          'Requires the standard local policy and an approved isolated Linux host. With '
                          '--with-smoke, use a complete, clean checkout on an approved physical glibc '
                          'Linux host (x86_64 or ARM64). A policy pass may leave full acceptance '
                          'incomplete. Check the saved report and any pending post-clean status.'],
                'warning': None,
                'examples': ['kervlo dev verify', 'kervlo dev verify --with-smoke --progress=auto']},
 'dev runs': {'about': 'Inspect or remove retained test runs.',
              'usage': ['kervlo dev runs COMMAND [ARGS...]'],
              'commands': {'list': 'List retained runs.',
                           'show ID': 'Show the result and retained evidence.',
                           'logs ID': 'List available logs.',
                           'clean ID': 'Remove the test environment but keep evidence.',
                           'purge ID': 'Remove both the environment and evidence.'},
              'notes': ['Set id to a full Run ID, e.g. 20270102T090000Z-12ab34cd56ef. A successful '
                        'lookup may show a failed, interrupted or indeterminate run.'],
              'examples': ['kervlo dev runs list', 'kervlo dev runs show "$id"']},
 'dev runs list': {'about': 'List retained runs.',
                   'usage': ['kervlo dev runs list'],
                   'notes': ['A successful lookup may show a failed, interrupted or indeterminate run. '
                             'An inaccessible entry causes exit 1. A readable INDETERMINATE result '
                             'alone does not.'],
                   'examples': ['kervlo dev runs list']},
 'dev runs show': {'about': 'Show the saved outcome and evidence.',
                   'usage': ['kervlo dev runs show ID'],
                   'notes': ['For this example, set id to a full Run ID from kervlo dev runs list. A '
                             'successful lookup may show a failed, interrupted or indeterminate run.'],
                   'examples': ['kervlo dev runs show "$id"']},
 'dev runs logs': {'about': 'List retained log locations and status.',
                   'usage': ['kervlo dev runs logs ID'],
                   'notes': ['For this example, set id to a full Run ID from kervlo dev runs list. A '
                             'successful lookup may show a failed, interrupted or indeterminate run.'],
                   'examples': ['kervlo dev runs logs "$id"']},
 'dev runs clean': {'about': 'Remove the test environment while preserving evidence.',
                    'usage': ['kervlo dev runs clean ID [--dry-run] [-y]'],
                    'notes': ['For this example, set id to a full Run ID from kervlo dev runs list.'],
                    'warning': 'Legacy runs cannot be cleaned. Stop all users of this environment '
                               'before removal.',
                    'examples': ['kervlo dev runs clean "$id" --dry-run']},
 'dev runs purge': {'about': 'Remove the test environment and its saved evidence.',
                    'usage': ['kervlo dev runs purge ID [--dry-run] [-y]'],
                    'notes': ['For this example, set id to a full Run ID from kervlo dev runs list.'],
                    'warning': 'Purging also deletes saved evidence. Stop all users of this environment '
                               'before removal.',
                    'examples': ['kervlo dev runs purge "$id" --dry-run']}}


ROOT_USAGE = "kervlo COMMAND [ARGS...]"
RAW_WARNING = ("Raw output may expose credentials, paths and arguments on recorded terminals, shared tmux or "
               "SSH sessions, CI with a PTY and redirected stderr. Keep captures private. "
               "Use --progress=compact or --progress=full when sharing.")
SHORT = ("Install packages", "Update active packages", "List recipes and builds", "Compare upstream versions",
         "Preview build order", "Check prerequisites", "Verify installed builds", "Switch builds",
         "Stop exporting commands", "Restore previous builds", "Remove installed builds", "Remove unused builds",
         "Clear managed caches", "Reset builds and caches", "Choose Python and link CLI", "Print shell code",
         "Validate recipes offline", "Run isolated tests")


def root_help(parser, w):
    lines = []
    def label(name, text):
        pad = 12 if w >= 60 else 8
        for i, line in enumerate(console.wrap(text, w - pad - 1)):
            lines.append(console.paint((name if not i else "").ljust(pad), "34") + line)
    label("Usage", ROOT_USAGE)
    descriptions = iter(SHORT)
    registered = next(action.choices for action in parser._actions if isinstance(action, argparse._SubParsersAction))
    for group, commands in GROUPS.items():
        if w < 60:
            lines.append(console.paint(group, "34"))
        for i, (command, description) in enumerate(commands.items()):
            short = next(descriptions)
            if command not in registered:
                continue
            prefix = "" if w < 60 else console.paint(("" if i else group).ljust(12), "34")
            name = command.ljust(12 if w < 60 else 13)
            lines.append(prefix + console.paint(name, "1") + (description if w >= 80 else short))
    label("Help", "-h, --help    kervlo COMMAND --help    e.g. kervlo install --help")
    label("Select", "NAME or NAME:BUILD-ID (4-64 lowercase hex digits). No NAME@VERSION.")
    label("Exit", "0 success   1 failure   2 usage error   130 interrupted")
    return lines


def render_help(parser, stream):
    w = min(80, console.width(stream) or 80)
    cmd = parser.prog.removeprefix("kervlo ")
    if cmd == "kervlo":
        return "\n".join(root_help(parser, w)) + "\n"
    info = COMMANDS[cmd]
    lines = console.wrap(info["about"], w - 1)
    pad = "    " if w >= 60 else "  "
    budget = w - 1 - len(pad)

    def section(title):
        lines.extend(["", console.heading(title)])

    def columns(title, pairs):
        section(title)
        offset = max(map(len, pairs)) + 3
        for name, text in pairs.items():
            if title == "Options":
                styled = re.sub(r"(?<!\S)--?[\w-]+", lambda m: console.paint(m[0], "36"), name)
            else:
                styled = console.paint(name, "1") if title == "Commands" else name
            if budget - offset < 25:
                lines.append(pad + styled)
                lines.extend(pad + "  " + line for line in console.wrap(text, budget - 2))
            else:
                for i, line in enumerate(console.wrap(text, budget - offset)):
                    lines.append(pad + (styled + " " * (offset - len(name)) if not i else " " * offset) + line)

    section("Usage")
    for usage in info["usage"]:
        lines.extend(pad + line for line in console.wrap(usage, budget, usage=True))
    if "commands" in info:
        columns("Commands", info["commands"])
    options = {}
    for action in sorted(parser._actions, key=lambda a: a.dest == "help"):
        if not action.option_strings or action.help == argparse.SUPPRESS:
            continue
        key = action.option_strings[-1]
        group = ", ".join(action.option_strings)
        if action.nargs != 0:
            group += " " + (action.metavar or action.dest.upper())
        options[group] = OPTIONS.get(cmd + " " + key, OPTIONS.get(key, action.help))
    columns("Options", options)
    if cmd in ("dev build", "dev verify"):
        columns("Progress", MODES)
    for note in info.get("notes", ()):
        lines.append("")
        lines.extend(pad + line for line in console.wrap(note, budget))
    if "warning" in info:
        section("Warning")
        lines.extend(pad + line for line in console.wrap(info["warning"] or RAW_WARNING, budget))
    section("Examples")
    for example in info["examples"]:
        if len(example) <= budget:
            lines.append(pad + example)
        else:
            lines.extend(pad + line for line in " \\\n".join(console.wrap(example, budget - 2)).splitlines())
    return "\n".join(lines) + "\n"


def command_error(message):
    # Only parser-recognized paths and fixed diagnoses may reach the terminal.
    cmd = ""
    for word in sys.argv[1:4]:
        candidate = (cmd + " " + word).strip()
        if candidate not in COMMANDS and candidate != "setup":
            break
        cmd = candidate
    usage = COMMANDS[cmd]["usage"][0] if cmd in COMMANDS else ROOT_USAGE
    next_step = ("kervlo " + cmd).rstrip() + " --help"
    reason = "Invalid arguments"
    if len(sys.argv) == 1 or sys.argv[1:] == ["recipe"]:
        reason = "Expected a command"
    elif cmd == "dev build":
        if message == "--all cannot be combined with names":
            reason = "Choose package names or --all"
        elif "--acceptance" in sys.argv and "--functional" in sys.argv:
            reason = "Choose --functional or --acceptance"
        elif re.fullmatch(r"unrecognized arguments: --(?:al|fun|ac)", message):
            reason = "Unknown option " + message.split()[-1]
        if reason != "Choose --functional or --acceptance":
            usage = usage.replace(" [--functional | --acceptance]", "")
    if re.fullmatch(r"(?:Expected NAME:BUILD-ID|Invalid selector) at argument [0-9]+", message):
        reason = message
        next_step = "kervlo list"
    elif message in ("Use full build IDs with --yes", "conflicting --progress values",
                     "conflicting --format values", "specify --with-smoke only once",
                     "specify each execution option only once", "specify names or --all"):
        reason = message
    elif re.fullmatch(r"argument --(?:jobs|link-jobs): expected an integer from 1 to 1024", message):
        reason = message
    return console.screen("Command error", [("Error", reason), ("Usage", usage),
                                            ("Next", next_step, "copy")], sys.stderr)
