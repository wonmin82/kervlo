# shellcheck shell=bash
# shellcheck disable=SC2034
version=3.5.10
url=https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz
sha256=809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
provenance=https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz.sha256
upstream='https://api.github.com/repos/openssl/openssl/tags?per_page=100'
tag_pattern='(?m)^openssl-(3\.5\.[0-9]+)$'
adapter=custom
host=(make perl)

recipe_build() {
    local target cert_root=/etc/ssl
    case "$KERVLO_OS:$KERVLO_ARCH" in
        Darwin:arm64) target=darwin64-arm64-cc ;;
        Darwin:x86_64) target=darwin64-x86_64-cc ;;
        Linux:arm64) target=linux-aarch64 ;;
        Linux:x86_64) target=linux-x86_64 ;;
        *) return 1 ;;
    esac
    if [[ $KERVLO_OS == Linux ]]; then
        cert_root=${KERVLO_OPENSSLDIR:?missing fixed OpenSSL directory}
        if [[ -d /etc/pki/tls ]]; then
            [[ $cert_root == /etc/pki/tls ]] || return 1
        else
            [[ $cert_root == /etc/ssl ]] || return 1
        fi
    fi
    "$KERVLO_HOST_PERL" ./Configure "$target" "--prefix=$KERVLO_PREFIX" "--openssldir=$cert_root" --libdir=lib \
        no-shared no-module no-tests -fPIC
    make_build
    make "DESTDIR=$KERVLO_DESTDIR" install_sw
}
