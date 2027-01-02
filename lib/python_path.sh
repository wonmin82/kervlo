#!/bin/bash
# Sourced only by the checkout launcher, with the system PATH and C locale.

fail() {
    printf 'kervlo: %s\n' "$1" >&2
    exit 1
}

portable_path() {
    [[ $1 == /* && -n ${1//\//} && $1 != *[!a-zA-Z0-9/._+-]* &&
       /$1/ != */./* && /$1/ != */../* && ${#1} -le 4095 ]]
}

missing_status() {
    case $1 in
        *': No such file or directory') return 2 ;;
        *': Not a directory') return 3 ;;
        *) return 1 ;;
    esac
}

# Return 2 only for ENOENT. Keep errors and untrusted names off the terminal.
# Use fstat on stdin on BSD, and follow the descriptor link on Linux.
metadata() {
    local raw bits
    if [[ $OSTYPE == darwin* ]]; then
        if [[ $1 == - ]]; then
            raw=$(stat -f '%d:%i:%u:%g:%Xp:%l:%z:%m:%c' <&9 2>&1) || return 1
        else
            raw=$(stat -f '%d:%i:%u:%g:%Xp:%l:%z:%m:%c' "$1" 2>&1) || {
                missing_status "$raw"
                return
            }
        fi
    else
        if [[ $1 == - ]]; then
            raw=$(stat -Lc '%d:%i:%u:%g:%f:%h:%s:%y:%z' /dev/fd/9 2>&1) || return 1
        else
            raw=$(stat -c '%d:%i:%u:%g:%f:%h:%s:%y:%z' "$1" 2>&1) || {
                missing_status "$raw"
                return
            }
        fi
    fi
    local format='^[0-9]+:[0-9]+:([0-9]+):([0-9]+):([a-fA-F0-9]+):([0-9]+):([0-9]+):'
    [[ $raw =~ $format ]] || return 1
    owner=${BASH_REMATCH[1]}
    group=${BASH_REMATCH[2]}
    bits=${BASH_REMATCH[3]}
    links=${BASH_REMATCH[4]}
    size=${BASH_REMATCH[5]}
    mode=$((16#$bits))
    stamp=$raw
}

owned_directory() {
    (( owner == EUID && (mode & 0177022) == 0040000 )) && [[ -x $1 ]]
}

read_setting() {
    # path is the checked entry from load_setting.
    local before=$stamp length=$size data
    metadata - && [[ $stamp == "$before" ]] || return 1
    # A NUL delimiter or a full buffer is an error. At EOF, even shells
    # that discard NUL bytes must account for every byte of the input.
    if IFS= read -r -d '' -n 4097 data <&9; then
        return 1
    fi
    [[ ${#data} == "$length" ]] && metadata - && [[ $stamp == "$before" ]] &&
        metadata "$path" && [[ $stamp == "$before" ]] || return 1
    saved=${data%$'\n'}
    portable_path "$saved"
}

load_setting() {
    local path
    saved=''
    setting_stamp=''
    [[ ${HOME-} == /* && $HOME != / ]] || return 0
    metadata "$HOME" || {
        case $? in
            2|3) return 0 ;;
            *) return 1 ;;
        esac
    }
    if (( (mode & 0170000) != 0040000 )); then
        [[ ! -L $HOME ]]
        return
    fi
    owned_directory "$HOME" || return 1
    setting_stamp=$stamp
    for path in "$HOME/.config" "$HOME/.config/kervlo" "$HOME/.config/kervlo/python"; do
        metadata "$path" || { [[ $? == 2 ]]; return; }
        setting_stamp+="|$stamp"
        case $path in
            */.config) owned_directory "$path" || return 1 ;;
            */kervlo) owned_directory "$path" && (( mode == 0040700 )) || return 1 ;;
            */python)
                (( owner == EUID && mode == 0100600 && links == 1 && size > 0 && size <= 4096 )) &&
                    [[ -r $path ]] && read_setting 2>/dev/null 9<"$path" || return 1 ;;
        esac
    done
}

literal_link() {
    # Preserve trailing newlines in the actual link text.
    link_text=$(readlink "$1" 2>/dev/null && printf .) || return 1
    link_text=${link_text%$'\n.'}
}

stable_location() {
    local location=$1 folder marker
    while [[ $location == *//* ]]; do location=${location//\/\//\/}; done
    folder=${location%/*}
    case "$folder/" in
        */.venv/bin/|*/shims/*) return 1 ;;
    esac
    for marker in "$folder/pyvenv.cfg" "${folder%/*}/pyvenv.cfg"; do
        metadata "$marker" && return 1
        [[ $? == 2 ]] || return 1
    done
    return 0
}

host_mode() {
    (( (owner == 0 || owner == EUID) && !(mode & 2) )) || return 1
    if (( mode & 020 )); then
        [[ $owner == "$UID" && $UID == "$EUID" && $group == "$(id -g)" && $group == "$(id -rg)" ]] || return 1
    fi
}

# Walk each alias component, including parent links and relative targets.
# The snapshot binds a menu entry to its spelling, hops and final file.
inspect_python() {
    local rest=${1#/} parent='' part path hops=0
    portable_path "$1" && stable_location "$1" || return 1
    metadata / && host_mode || return 1
    python_stamp=''
    while [[ -n $rest ]]; do
        part=${rest%%/*}
        if [[ $rest == */* ]]; then rest=${rest#*/}; else rest=''; fi
        case $part in
            ''|.) continue ;;
            ..) parent=${parent%/*}; continue ;;
        esac
        path=$parent/$part
        metadata "$path" || return 1
        if (( (mode & 0170000) == 0120000 )); then
            if [[ -z $rest ]]; then stable_location "$path" || return 1; fi
            (( ++hops <= 40 && (owner == EUID || owner == 0) )) && literal_link "$path" || return 1
            python_stamp+="|$stamp:$link_text"
            [[ $link_text != /* ]] || parent=''
            rest=${link_text#/}${rest:+/}$rest
            stable_location "$parent/$rest" || return 1
        elif [[ -n $rest ]]; then
            host_mode && (( (mode & 0170000) == 0040000 )) && [[ -x $path ]] || return 1
            python_stamp+="|$stamp"
            parent=$path
        else
            host_mode && (( (mode & 0177000) == 0100000 )) &&
                [[ -f $1 && -x $1 && $1 -ef $path ]] || return 1
            python_stamp+="|$stamp"
            stable_location "$path" || return 1
            return 0
        fi
    done
    return 1
}
