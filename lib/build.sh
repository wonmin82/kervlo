#!/bin/bash
# Accept only the engine's Git prerequisite check in a private build.
# These guards catch accidental direct use. Trust comes from the engine's
# prior verification of the dependency, tools, worker and environment.
if [[ $# != 1 || $1 != curl-config || $EUID == 0 || $- != *p* ||
      ${KERVLO_WORK-} != /* || $PWD != "$KERVLO_WORK"/source/* ||
      $PWD != "${KERVLO_SOURCE-}" || $PATH != "$KERVLO_WORK/tools" ||
      ${KERVLO_DEP_LIBCURL-} != /*/libcurl/* ]]; then
    exit 2
fi
curl_config=$KERVLO_DEP_LIBCURL/bin/curl-config
if [[ ! -f $curl_config || -L $curl_config || -L ${curl_config%/*} || ! -x $curl_config ]]; then
    printf 'kervlo: invalid managed curl-config at %s\n' "$curl_config" >&2
    exit 1
fi

# Compare whole lines including line endings. Preserve a failed query's
# status even if the comparison also fails.
check_report() {
    local -a result
    "$curl_config" "$1" | cmp - <(printf '%s\n' "$2")
    result=("${PIPESTATUS[@]}")
    if (( result[0] != 0 )); then
        printf 'kervlo: managed curl-config %s failed\n' "$1" >&2
        exit "${result[0]}"
    fi
    if (( result[1] != 0 )); then
        printf 'kervlo: unexpected managed curl-config %s report\n' "$1" >&2
        exit "${result[1]}"
    fi
}

check_report --libs "-L$KERVLO_DEP_LIBCURL/lib -lcurl"
check_report --vernum 081800
