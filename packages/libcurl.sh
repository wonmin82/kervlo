# shellcheck shell=bash
# shellcheck disable=SC2034
version=8.24.0
url=https://github.com/curl/curl/releases/download/curl-8_24_0/curl-8.24.0.tar.xz
sha256=fc2186817a3966cc99567da5d7284bcd5ed0538d654a634f666ebeeeebe4b174
provenance=https://api.github.com/repos/curl/curl/releases/assets/854168773
upstream=https://api.github.com/repos/curl/curl/releases/latest
tag_pattern='^curl-([0-9]+_[0-9]+_[0-9]+)$'
adapter=autotools
build=(pkgconf)
runtime=(openssl zlib zstd)

recipe_prepare() {
    configure_args=(
        "--with-openssl=$KERVLO_DEP_OPENSSL" "--with-zlib=$KERVLO_DEP_ZLIB"
        "--with-zstd=$KERVLO_DEP_ZSTD" --enable-shared --disable-static
        --without-libpsl --without-libidn2 --without-brotli --without-libssh
        --without-libssh2 --without-nghttp2 --without-nghttp3 --without-ngtcp2
        --without-gssapi --disable-ldap --disable-ldaps --disable-manual
    )
}
