#!/bin/bash
# Setup alone may prompt, enumerate candidates or probe a Python before exec.

# Inputs from bin/kervlo and metadata outputs from python_path.sh.
declare entry caller_path saved stamp owner link_text python_stamp

setup_destinations() {
    local path
    portable_path "$HOME" && [[ $HOME == "$(CDPATH='' cd -P -- "$HOME" && pwd -P)" ]] ||
        fail 'setup requires a canonical HOME. Retry ./bin/kervlo setup from the original checkout.'
    load_setting && [[ -n $setting_stamp ]] ||
        fail 'cannot verify HOME or ~/.config/kervlo/python. Inspect both before retrying setup from the original checkout.'
    setting_stamp+="|$saved"
    for path in "$HOME/.local" "$HOME/.local/bin" "$HOME/.local/bin/kervlo"; do
        metadata "$path" || { [[ $? == 2 ]]; return; }
        setting_stamp+="|$stamp"
        if [[ $path == */kervlo ]]; then
            [[ -L $path && $owner == "$EUID" ]] && literal_link "$path" &&
                [[ $link_text == "$entry" && $path -ef $entry ]] || return 1
        else
            owned_directory "$path" || return 1
        fi
    done
}

changed() {
    fail 'setup path or interpreter changed during selection. Inspect it, then run ./bin/kervlo setup from the original checkout'
}

recheck_setup() {
    setup_destinations && [[ $setting_stamp == "$initial" ]] || changed
    inspect_python "$python" && [[ $python_stamp == "$selected" ]] || changed
}

probe_python() {
    local result
    recheck_setup
    # Reserve both verdicts so a program that just exits zero cannot pass.
    (cd / && /usr/bin/env -i PATH="$PATH" LC_ALL=C "$python" -I -S -B -c \
        'import sys; sys.exit(41 if (3, 11) <= sys.version_info[:2] < (4, 0) else 42)') \
        </dev/null >/dev/null 2>&1
    result=$?
    [[ $result != 130 ]] || exit 130
    recheck_setup
    case $result in
        41) return 0 ;;
        42)
            printf '%s\n' 'kervlo: unsupported Python. Choose Python 3.11+ in the 3.x series' >&2
            rejected+=("$python")
            rejected_stamps+=("$selected") ;;
        *) printf '%s\n' 'kervlo: Python startup check failed' >&2 ;;
    esac
    return 1
}

known_unsupported() {
    local i
    for i in "${!rejected[@]}"; do
        if [[ $1 -ef ${rejected[i]} ]]; then return 0; fi
    done
    return 1
}

add_candidate() {
    local i
    inspect_python "$1" && ! known_unsupported "$1" || return
    for i in "${!paths[@]}"; do
        [[ $1 -ef ${paths[i]} ]] || continue
        if [[ $2 == "${sources[i]}" && ${paths[i]} == */python3 && $1 == */python3.* ]]; then
            unset 'paths[i]' 'sources[i]' 'snapshots[i]'
            break
        fi
        return
    done
    paths+=("$1")
    sources+=("$2")
    snapshots+=("$python_stamp")
}

scan_directory() {
    local folder=$1 prior file name version='^python3\.[0-9]+$'
    portable_path "$folder" && [[ -d $folder && -r $folder && -x $folder ]] || return
    [[ $2 == standard || ! $folder -ef . ]] || return
    for prior in "${visited[@]}"; do
        [[ $prior != "$folder" ]] || return
    done
    visited+=("$folder")
    for file in "$folder"/python3*; do
        name=${file##*/}
        if [[ $name == python3 || $name =~ $version ]]; then
            add_candidate "$file" "$2"
        fi
    done
}

choose_python() {
    local paths=() sources=() snapshots=() visited=() numbers=()
    local folder rest=$caller_path: i count first answer number_prompt
    [[ -t 0 && -t 2 ]] || setup_hint 'selection required.' ' --python PATH'
    for folder in /usr/bin /bin /usr/sbin /sbin "$HOME/.local/bin" /usr/local/bin /opt/homebrew/bin; do
        scan_directory "$folder" standard
    done
    while [[ -n $rest ]]; do
        scan_directory "${rest%%:*}" PATH
        rest=${rest#*:}
    done
    while :; do
        count=0
        first=''
        for i in "${!paths[@]}"; do
            inspect_python "${paths[i]}" && [[ $python_stamp == "${snapshots[i]}" ]] || changed
            if known_unsupported "${paths[i]}"; then
                unset 'paths[i]'
                continue
            fi
            count=$((count + 1))
            numbers[i]=$count
            printf '  %3s  %-8s %s\n' "$count" "${sources[i]}" "${paths[i]}" >&2 || exit 1
            if [[ $count == 1 && ${sources[i]} == standard ]]; then first=1; fi
        done
        number_prompt=''
        if (( count )); then number_prompt='a number, '; fi
        printf 'Choose %san absolute Python path or q to cancel%s: ' \
            "$number_prompt" "${first:+ (Enter for 1)}" >&2 || exit 1
        if ! IFS= read -r answer || [[ $answer == q ]]; then
            printf '\\n  Cancelled  No changes made\\n' >&2
            exit 1
        fi
        [[ -n $answer ]] || answer=$first
        setup_destinations && [[ $setting_stamp == "$initial" ]] || changed
        for i in "${!rejected[@]}"; do
            inspect_python "${rejected[i]}" && [[ $python_stamp == "${rejected_stamps[i]}" ]] || changed
        done
        python=''
        for i in "${!paths[@]}"; do
            inspect_python "${paths[i]}" && [[ $python_stamp == "${snapshots[i]}" ]] || changed
            if [[ $answer == "${numbers[i]}" || $answer == "${paths[i]}" ]]; then
                python=${paths[i]}
                selected=${snapshots[i]}
            fi
        done
        if [[ -z $python ]]; then
            if ! inspect_python "$answer" || known_unsupported "$answer"; then
                printf '%s\n' 'kervlo: invalid choice or ineligible Python path' >&2
                continue
            fi
            python=$answer
            selected=$python_stamp
        fi
        probe_python && return 0
    done
}

check_selection() {
    if ! inspect_python "$python"; then
        printf '%s\n' 'kervlo: missing or ineligible Python. Use a stable absolute executable outside virtual environments and shims' >&2
        return 1
    fi
    selected=$python_stamp
    probe_python
}

prepare_setup() {
    local rejected=() rejected_stamps=()
    if [[ $# == 1 && ( $1 == -h || $1 == --help ) ]]; then
        trap 'exit 1' PIPE
        printf '%s\n' 'Check Python 3 (3.11 or later) and' \
            'link this checkout at' \
            '  ~/.local/bin/kervlo' \
            '' \
            '==> Usage' \
            '  kervlo setup [--python PATH]' \
            '' \
            '==> Options' \
            '  --python PATH' \
            '    Register a stable absolute path' \
            '    outside virtualenvs and shims.' \
            '  -h, --help' \
            '    Use alone to show help without' \
            '    starting Python.' \
            '' \
            'By default, check saved or system' \
            'Python. Prompt only if needed and' \
            'both stdin and stderr are terminals.' \
            'Use q to cancel.' \
            '' \
            '==> Examples' \
            '  kervlo setup --python /opt/bin/python' || exit 1
        exit 0
    fi
    if [[ $# != 0 && ( $# != 2 || $1 != --python || $2 == -* ) ]]; then
        printf '%s\n' '==> Command error' '' \
            '  Error   Invalid setup arguments' \
            '  Usage   kervlo setup [--python PATH]' \
            '  Next    kervlo setup --help' >&2
        exit 2
    fi
    trap 'exit 130' INT
    setup_destinations || fail 'preserve and inspect the conflicting or inaccessible CLI path. Retry ./bin/kervlo setup from the original checkout.'
    initial=$setting_stamp
    setup_args=(setup)
    if [[ $# == 2 ]]; then
        python=$2
        check_selection || exit 1
        setup_args+=(--python "$python")
    else
        python=${saved:-$(command -v python3)}
        if ! check_selection; then
            choose_python
            setup_args+=(--python "$python")
        fi
    fi
    if [[ -n ${KERVLO_PYTHON-} && $KERVLO_PYTHON != "$python" ]]; then
        printf '%s\n' 'kervlo: KERVLO_PYTHON still takes precedence in this shell. Use unset KERVLO_PYTHON to use the default' >&2
    fi
}
