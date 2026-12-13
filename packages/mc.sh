# shellcheck shell=bash
# shellcheck disable=SC2034
version=4.8.33
url=https://ftp.osuosl.org/pub/midnightcommander/mc-4.8.33.tar.xz
sha256=cae149d42f844e5185d8c81d7db3913a8fa214c65f852200a9d896b468af164c
provenance=https://ftp.osuosl.org/pub/midnightcommander/mc-4.8.33.sha256
upstream=https://ftp.osuosl.org/pub/midnightcommander/
tag_pattern='mc-([0-9]+\.[0-9]+\.[0-9]+)\.sha256"'
adapter=autotools
host=(perl)
build=(pkgconf)
runtime=(glib ncurses libssh2)
configure_args=(--with-screen=ncursesw --without-x --without-gpm-mouse
                --with-search-engine=glib --enable-vfs-sftp --disable-vfs-undelfs --disable-nls)
bin=(mc mcedit mcview)
man=(share/man/man1/mc.1 share/man/man1/mcedit.1 share/man/man1/mcview.1)
helpers=(kervlo-mc-wrapper-path)

recipe_prepare() {
    # man2hlp runs during the build. Optional VFS helpers use upstream's portable shebangs.
    export PERL_FOR_BUILD="$KERVLO_HOST_PERL" PERL="/usr/bin/env perl" PYTHON="/usr/bin/env python3"
}

recipe_finish() {
    mkdir -p "$KERVLO_IMAGE/share/kervlo"
    install -m 644 "$KERVLO_IMAGE/libexec/mc/mc-wrapper.sh" \
        "$KERVLO_IMAGE/share/kervlo/kervlo-mc-wrapper-path"
}
