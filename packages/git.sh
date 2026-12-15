# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.56.1
url=https://www.kernel.org/pub/software/scm/git/git-2.56.1.tar.xz
sha256=f0b0bf89264b9bd2e1c640363e7529643989da76281600473c50745cd34a607f
provenance=https://www.kernel.org/pub/software/scm/git/sha256sums.asc
upstream=https://www.kernel.org/pub/software/scm/git/
tag_pattern='git-([0-9]+\.[0-9]+\.[0-9]+)\.tar\.xz"'
adapter='make'
external=(perl)
perl_min=5.26.0
host=(perl cargo rustc)
patch=(cargo-worker.patch)
build=(pkgconf)
runtime=(libcurl expat zlib pcre2 openssl)
extra=('https://www.kernel.org/pub/software/scm/git/git-manpages-2.56.1.tar.xz 6ea093f15745a9ac85fe1b1d4fe488413d54e68d0fcb10bab62f047f362cf6de')
bin=(git git-upload-pack git-receive-pack git-shell)
man=(share/man/man1/git.1 share/man/man1/git-clone.1 share/man/man1/git-config.1
     share/man/man1/git-fetch.1 share/man/man1/git-push.1 share/man/man5/gitignore.5
     share/man/man7/gitrevisions.7)

recipe_prepare() {
    local curl_config="$KERVLO_DEP_LIBCURL/bin/curl-config"
    local curl_libs curl_version
    # The engine has already verified the exact libcurl inventory and runtime closure.
    if [[ ! -f $curl_config || -L $curl_config || -L ${curl_config%/*} || ! -x $curl_config ]]; then
        printf 'kervlo: expected the managed executable curl-config at %s\n' "$curl_config" >&2
        return 1
    fi
    if ! curl_libs=$("$curl_config" --libs) || ! curl_version=$("$curl_config" --vernum); then
        printf 'kervlo: managed curl-config query failed at %s\n' "$curl_config" >&2
        return 1
    fi
    # The pinned shared curl 8.24.0 recipe emits exactly these two linker arguments.
    if [[ $curl_libs != "-L$KERVLO_DEP_LIBCURL/lib -lcurl" || $curl_version != 081800 ]]; then
        printf 'kervlo: unexpected version or shared link flags from %s\n' "$curl_config" >&2
        return 1
    fi
    export RUSTFLAGS="-Lnative=$KERVLO_DEP_ZLIB/lib -Clinker=cc"
    make_args=(
        "prefix=$KERVLO_PREFIX" "CC=$CC" "AR=$AR" "CFLAGS=$CFLAGS" "CPPFLAGS=$CPPFLAGS"
        "LDFLAGS=$LDFLAGS" "PERL_PATH=$KERVLO_HOST_PERL" "PYTHON_PATH=$KERVLO_PYTHON"
        "CURLDIR=$KERVLO_DEP_LIBCURL" "CURL_CONFIG=$curl_config" "CURL_LDFLAGS=$curl_libs"
        "EXPATDIR=$KERVLO_DEP_EXPAT"
        "ZLIB_PATH=$KERVLO_DEP_ZLIB" "LIBPCREDIR=$KERVLO_DEP_PCRE2" "OPENSSLDIR=$KERVLO_DEP_OPENSSL"
        "PKG_CONFIG=$PKG_CONFIG" USE_LIBPCRE2=YesPlease NO_GETTEXT=YesPlease NO_TCLTK=YesPlease
        NO_INSTALL_HARDLINKS=YesPlease NO_CROSS_DIRECTORY_HARDLINKS=YesPlease
    )
}

recipe_finish() {
    "$KERVLO_PYTHON" - "$KERVLO_IMAGE/libexec/git-core/git-p4" <<'PYTHON'
import os
import stat
import sys
from pathlib import Path

script = Path(sys.argv[1])
if script.resolve(strict=True) != script or not stat.S_ISREG(script.lstat().st_mode):
    raise SystemExit(f"unsafe Git helper path: {script}")
with script.open("r+b") as stream:
    info = os.fstat(stream.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_mode & stat.S_IXUSR:
        raise SystemExit(f"expected an independent executable Git helper: {script}")
    first = stream.readline()
    expected = b"#!" + os.fsencode(os.environ["KERVLO_PYTHON"])
    if not first.startswith(expected) or first[len(expected):len(expected) + 1] not in (b" ", b"\t", b"\n"):
        raise SystemExit(f"unexpected git-p4 shebang: {script}")
    body = stream.read()
    stream.seek(0)
    stream.write(b"#!/usr/bin/env python3" + first[len(expected):] + body)
    stream.truncate()
PYTHON
    local manual
    for manual in "${man[@]}"; do
        mkdir -p "$KERVLO_IMAGE/${manual%/*}"
        install -m 644 "$KERVLO_EXTRA_0/${manual#share/man/}" "$KERVLO_IMAGE/$manual"
    done
}
