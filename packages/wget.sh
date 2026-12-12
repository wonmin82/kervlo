# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.25.0
url=https://ftp.gnu.org/gnu/wget/wget-1.25.0.tar.gz
sha256=766e48423e79359ea31e41db9e5c289675947a7fcf2efdcedb726ac9d0da3784
upstream=https://ftp.gnu.org/gnu/wget/
tag_pattern='wget-([0-9]+\.[0-9]+(?:\.[0-9]+)?)\.tar\.gz"'
adapter=autotools
build=(pkgconf@3.0.11)
runtime=(openssl@3.5.10 zlib@1.4 pcre2@10.49)
bin=(wget)
man=(share/man/man1/wget.1)

recipe_prepare() {
    configure_args=("--with-ssl=openssl" "--with-libssl-prefix=$KERVLO_DEP_OPENSSL"
                    --without-libpsl --without-libidn2 --disable-nls --without-gpgme
                    --with-included-regex)
}
