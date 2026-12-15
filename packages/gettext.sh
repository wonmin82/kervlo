# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.0
url=https://ftp.gnu.org/gnu/gettext/gettext-1.0.tar.gz
sha256=85d99b79c981a404874c02e0342176cf75c7698e2b51fe41031cf6526d974f1a
provenance=https://github.com/Homebrew/homebrew-core/blob/4ca01c6ade3318e8d32527a0c488219135877e49/Formula/g/gettext.rb
upstream=https://ftp.gnu.org/gnu/gettext/
tag_pattern='gettext-([0-9]+\.[0-9]+(?:\.[0-9]+)?)\.tar\.gz"'
adapter=custom
host=(make)

recipe_build() {
    ./configure "--prefix=$KERVLO_PREFIX" "--libdir=$KERVLO_PREFIX/lib" \
        --disable-java --disable-csharp --without-emacs --disable-acl
    make -C gettext-runtime -j "$KERVLO_JOBS"
    make -C gettext-runtime "DESTDIR=$KERVLO_DESTDIR" install
}
