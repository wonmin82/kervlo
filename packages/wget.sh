# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.25.0
url=https://ftp.gnu.org/gnu/wget/wget-1.25.0.tar.gz
sha256=766e48423e79359ea31e41db9e5c289675947a7fcf2efdcedb726ac9d0da3784
provenance=https://www.mail-archive.com/info-gnu%40gnu.org/msg03333.html
upstream=https://ftp.gnu.org/gnu/wget/
tag_pattern='wget-([0-9]+\.[0-9]+(?:\.[0-9]+)?)\.tar\.gz"'
adapter=autotools
host=(perl pod2man)
build=(pkgconf)
runtime=(openssl zlib pcre2)
bin=(wget)
man=(share/man/man1/wget.1)

recipe_prepare() {
    configure_args=("--with-ssl=openssl" "--with-libssl-prefix=$KERVLO_DEP_OPENSSL"
                    --without-libpsl --without-metalink --without-libuuid --disable-iri --disable-nls
                    --with-included-regex)
}
