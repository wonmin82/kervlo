# shellcheck shell=bash
# shellcheck disable=SC2034
version=6.6
url=https://invisible-island.net/archives/ncurses/ncurses-6.6.tar.gz
sha256=355b4cbbed880b0381a04c46617b7656e362585d52e9cf84a67e2009b749ff11
upstream=https://invisible-island.net/archives/ncurses/
tag_pattern='ncurses-([0-9]+\.[0-9]+)\.tar\.gz"'
adapter=autotools
build=(pkgconf@3.0.11)
configure_args=(--enable-widec --enable-pc-files --with-normal --without-shared --without-debug
                --without-ada --without-cxx-binding --without-tests --without-manpages
                --disable-db-install)
recipe_prepare() {
    configure_args+=("--with-pkg-config-libdir=$KERVLO_PREFIX/lib/pkgconfig"
                    "--with-default-terminfo-dir=/usr/share/terminfo"
                    "--with-terminfo-dirs=/usr/share/terminfo:/lib/terminfo:/etc/terminfo")
    export CFLAGS="$CFLAGS -fPIC"
}
