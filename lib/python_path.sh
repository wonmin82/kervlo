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
    local format='^([0-9]+:[0-9]+):([0-9]+):([0-9]+):([a-fA-F0-9]+):([0-9]+):([0-9]+):'
    [[ $raw =~ $format ]] || return 1
    file_id=${BASH_REMATCH[1]}
    owner=${BASH_REMATCH[2]}
    group=${BASH_REMATCH[3]}
    bits=${BASH_REMATCH[4]}
    links=${BASH_REMATCH[5]}
    size=${BASH_REMATCH[6]}
    mode=$((16#$bits))
    # Directory membership and timestamps can change independently of
    # this path. Compare device, inode, owner, group and full mode only.
    stamp=$raw
    if (( (mode & 0170000) == 0040000 )); then
        stamp=$file_id:$owner:$group:$mode
    fi
}

owned_directory() {
    (( owner == EUID && (mode & 0177022) == 0040000 )) && [[ -x $1 ]]
}

read_setting() {
    # The reader inherits path, stamp and size from load_setting.
    local before=$stamp length=$size data
    metadata - && [[ $stamp == "$before" ]] || return 1
    # A NUL delimiter or a full buffer is an error. At EOF, even shells
    # that discard NUL bytes must account for every byte of the input.
    IFS= read -r -d '' -n 4097 data <&9
    [[ $? == 1 ]] || return 1
    [[ ${#data} == "$length" ]] && metadata - && [[ $stamp == "$before" ]] &&
        metadata "$path" && [[ $stamp == "$before" ]] || return 1
    data=${data%$'\n'}
    portable_path "$data" && printf '%s\n' "$data"
}

# Send the actual background job's PID on the control pipe. Bash 3.2
# cannot reliably identify a process substitution with $!. Only the
# validated path enters command substitution, after the byte checks.
send_setting() {
    local result reader
    result=$(
        # If the receiver has already timed out, reap the reader here too.
        trap '' PIPE
        read_setting 8>&- </dev/null 9<"$path" &
        reader=$!
        printf '%s\n' "$reader" >&8 || kill -KILL "$reader"
        wait "$reader"
    ) || result=''
    printf '%s\n' "$result"
}

receive_setting() {
    local reader value
    IFS= read -r -t 2 reader && [[ $reader =~ ^[1-9][0-9]*$ ]] || return 1
    if ! IFS= read -r -t 3 value; then
        # SIGKILL interrupts even the FIFO open. The sender owns wait,
        # so the caller never enters an unbounded wait after the deadline.
        kill -KILL "$reader" 2>/dev/null
        # Allow a bounded drain of the sender's final line after wait.
        IFS= read -r -t 1 value
        return 1
    fi
    printf '%s\n' "$value"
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
                    [[ -r $path ]] || return 1
                # Keep supervision alive through a terminal interrupt. Only
                # the enclosing launcher handles it, after this bounded read.
                saved=$(
                    trap '' INT HUP TERM
                    receive_setting < <(send_setting 8>&1 2>/dev/null)
                ) && portable_path "$saved" || return 1 ;;
        esac
    done
}

literal_link() {
    # Preserve trailing newlines in the actual link text.
    link_text=$(readlink "$1" 2>/dev/null && printf .) || return 1
    link_text=${link_text%$'\n.'}
}

# Only a case variant needs a lookup. Compare the entries themselves,
# including symlinks, as in dev_runs.managed_name. Return 2 on uncertainty.
directory_name() {
    local actual=$1 expected=$2 canonical=${1%/*}/$2 reference
    [[ ${actual##*/} != "$expected" ]] || return 0
    case $expected:${actual##*/} in
        shims:[sS][hH][iI][mM][sS]|.venv:.[vV][eE][nN][vV]|bin:[bB][iI][nN]) ;;
        *) return 1 ;;
    esac
    metadata "$canonical" || { [[ $? == 2 ]] && return 1; return 2; }
    reference=$file_id
    metadata "$actual" || return 2
    [[ $reference == "$file_id" ]]
}

stable_location() {
    local location=$1 folder marker part prefix='' rest
    # Relative link targets may insert redundant separators and dot components.
    while [[ $location == *//* || $location == */./* ]]; do
        location=${location//\/\//\/}
        location=${location//\/.\//\/}
    done
    folder=${location%/*}
    rest=${folder#/}
    while [[ -n $rest ]]; do
        part=${rest%%/*}
        prefix+=/$part
        directory_name "$prefix" shims
        [[ $? == 1 ]] || return 1
        [[ $rest == */* ]] || break
        rest=${rest#*/}
    done
    directory_name "${folder%/*}" .venv
    case $? in
        0) directory_name "$folder" bin; [[ $? == 1 ]] || return 1 ;;
        2) return 1 ;;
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
    local rest=${1#/} parent='' part path hops=0 inspected=$1
    portable_path "$1" && stable_location "$1" || return 1
    metadata / && host_mode || return 1
    python_stamp=$stamp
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
            (( ++hops <= 40 && (owner == EUID || owner == 0) )) || return 1
            python_stamp+="|$stamp"
            if [[ -z $rest && $path != "$inspected" ]]; then stable_location "$path" || return 1; fi
            literal_link "$path" || return 1
            python_stamp+=":$link_text"
            [[ $link_text != /* ]] || parent=''
            rest=${link_text#/}${rest:+/}$rest
            inspected=$parent/$rest
            stable_location "$inspected" || return 1
        elif [[ -n $rest ]]; then
            host_mode && (( (mode & 0170000) == 0040000 )) && [[ -x $path ]] || return 1
            python_stamp+="|$stamp"
            parent=$path
        else
            host_mode && (( (mode & 0177000) == 0100000 )) &&
                [[ -f $1 && -x $1 && $1 -ef $path ]] || return 1
            python_stamp+="|$stamp"
            [[ $path == "$inspected" ]] || stable_location "$path" || return 1
            return 0
        fi
    done
    return 1
}
