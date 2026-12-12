# shellcheck shell=bash
# shellcheck disable=SC2034
version=10.49
url=https://github.com/PCRE2Project/pcre2/releases/download/pcre2-10.49/pcre2-10.49.tar.gz
sha256=929f0b20e62879252a15886b06c89f1edef61a363cbd5826fb041080a5e557ae
provenance=https://api.github.com/repos/PCRE2Project/pcre2/releases/assets/595404214
upstream=https://api.github.com/repos/PCRE2Project/pcre2/releases/latest
tag_pattern='^pcre2-([0-9]+\.[0-9]+)$'
adapter=autotools
configure_args=(--enable-jit --enable-shared --disable-pcre2grep-libz --disable-pcre2grep-libbz2
                --disable-pcre2test-libreadline --disable-pcre2test-libedit)
