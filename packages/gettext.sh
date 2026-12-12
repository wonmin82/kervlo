# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.0
url=https://ftp.gnu.org/gnu/gettext/gettext-1.0.tar.gz
sha256=85d99b79c981a404874c02e0342176cf75c7698e2b51fe41031cf6526d974f1a
upstream=https://ftp.gnu.org/gnu/gettext/
tag_pattern='gettext-([0-9]+\.[0-9]+(?:\.[0-9]+)?)\.tar\.gz"'
adapter=custom

recipe_build() {
    ./configure "--prefix=$KERVLO_PREFIX" "--libdir=$KERVLO_PREFIX/lib" \
        --disable-java --disable-csharp --without-emacs --disable-acl
    make -C gettext-runtime -j "$KERVLO_JOBS"
    make -C gettext-runtime "DESTDIR=$KERVLO_DESTDIR" install
}
