# shellcheck shell=bash
# shellcheck disable=SC2034
version=8.24.0
url=https://github.com/curl/curl/releases/download/curl-8_24_0/curl-8.24.0.tar.xz
sha256=fc2186817a3966cc99567da5d7284bcd5ed0538d654a634f666ebeeeebe4b174
provenance=https://api.github.com/repos/curl/curl/releases/assets/854168773
upstream=https://api.github.com/repos/curl/curl/releases/latest
tag_pattern='^curl-([0-9]+_[0-9]+_[0-9]+)$'
adapter=autotools
host=(perl)
build=(pkgconf)
runtime=(openssl zlib zstd)

recipe_prepare() {
    # curl's configure and Automake targets use CPPFLAGS for managed headers.
    # Drop the duplicate include suffix supplied for adapters that need it.
    if [[ -n $CPPFLAGS ]]; then
        export CFLAGS="${CFLAGS%" $CPPFLAGS"}" CXXFLAGS="${CXXFLAGS%" $CPPFLAGS"}"
    fi
    configure_args=(
        "--with-openssl=$KERVLO_DEP_OPENSSL" "--with-zlib=$KERVLO_DEP_ZLIB"
        "--with-zstd=$KERVLO_DEP_ZSTD" --enable-shared --disable-static
        --without-libpsl --without-libidn2 --without-brotli --without-libssh
        --without-libssh2 --without-nghttp2 --without-nghttp3 --without-ngtcp2
        --without-gssapi --disable-ldap --disable-ldaps --disable-manual
    )
}

recipe_finish() {
    # curl-config records configure's original CFLAGS, including the worker path map.
    "$KERVLO_PYTHON" - <<'PYTHON'
import os
import re
from pathlib import Path

script = Path(os.environ["KERVLO_IMAGE"]) / "bin/curl-config"
if script.resolve(strict=True) != script or not script.is_file():
    raise SystemExit(f"unexpected curl-config artifact: {script}")
with script.open("r+b") as stream:
    if os.fstat(stream.fileno()).st_nlink != 1:
        raise SystemExit(f"unexpected hard link for curl-config: {script}")
    lines = stream.read().splitlines(keepends=True)
    reports = [index + 1 for index, line in enumerate(lines[:-1]) if line.strip() == b"--configure)"]
    if len(reports) != 1:
        raise SystemExit(f"missing or ambiguous curl-config --configure branch: {script}")
    report = reports[0]
    if not re.fullmatch(rb'[ \t]*echo "[^\r\n]*"\r?\n', lines[report]):
        raise SystemExit(f"unexpected curl-config --configure report: {script}")
    mapping = b" -ffile-prefix-map=" + os.fsencode(os.environ["KERVLO_WORK"]) + b"=."
    lines[report] = re.sub(rb"('(?:CFLAGS|CXXFLAGS)=[^']*?)" + re.escape(mapping) + rb"(?=[ \t'])",
                           rb"\g<1>", lines[report])
    stream.seek(0)
    stream.write(b"".join(lines))
    stream.truncate()
PYTHON
}
