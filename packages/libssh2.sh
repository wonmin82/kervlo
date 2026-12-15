# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.11.1
url=https://libssh2.org/download/libssh2-1.11.1.tar.xz
sha256=9954cb54c4f548198a7cbebad248bdc87dd64bd26185708a294b2b50771e3769
provenance=https://github.com/freebsd/freebsd-ports/blob/26d1ee8df82d589fb233b27ce1e9c66de999b60d/security/libssh2/distinfo
upstream=https://api.github.com/repos/libssh2/libssh2/releases/latest
tag_pattern='^libssh2-([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=autotools
build=(pkgconf)
runtime=(openssl zlib)

recipe_prepare() {
    configure_args=(--with-crypto=openssl "--with-libssl-prefix=$KERVLO_DEP_OPENSSL"
                    --with-libz "--with-libz-prefix=$KERVLO_DEP_ZLIB" --disable-examples-build)
}
