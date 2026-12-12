# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.56.1
url=https://www.kernel.org/pub/software/scm/git/git-2.56.1.tar.xz
sha256=f0b0bf89264b9bd2e1c640363e7529643989da76281600473c50745cd34a607f
provenance=https://www.kernel.org/pub/software/scm/git/sha256sums.asc
upstream=https://www.kernel.org/pub/software/scm/git/
tag_pattern='git-([0-9]+\.[0-9]+\.[0-9]+)\.tar\.xz"'
adapter='make'
external=(perl)
perl_min=5.26.0
host=(perl)
build=(pkgconf)
runtime=(libcurl expat zlib pcre2 openssl)
extra=('https://www.kernel.org/pub/software/scm/git/git-manpages-2.56.1.tar.xz 6ea093f15745a9ac85fe1b1d4fe488413d54e68d0fcb10bab62f047f362cf6de')
bin=(git git-upload-pack git-receive-pack git-shell)
man=(share/man/man1/git.1 share/man/man1/git-clone.1 share/man/man1/git-config.1
     share/man/man1/git-fetch.1 share/man/man1/git-push.1 share/man/man5/gitignore.5
     share/man/man7/gitrevisions.7)

recipe_prepare() {
    make_args=(
        "prefix=$KERVLO_PREFIX" "CC=$CC" "AR=$AR" "CFLAGS=$CFLAGS" "CPPFLAGS=$CPPFLAGS"
        "LDFLAGS=$LDFLAGS" "PERL_PATH=$KERVLO_HOST_PERL"
        "CURLDIR=$KERVLO_DEP_LIBCURL" "EXPATDIR=$KERVLO_DEP_EXPAT"
        "ZLIB_PATH=$KERVLO_DEP_ZLIB" "LIBPCREDIR=$KERVLO_DEP_PCRE2" "OPENSSLDIR=$KERVLO_DEP_OPENSSL"
        "PKG_CONFIG=$PKG_CONFIG" USE_LIBPCRE2=YesPlease NO_GETTEXT=YesPlease NO_TCLTK=YesPlease
        NO_INSTALL_HARDLINKS=YesPlease NO_CROSS_DIRECTORY_HARDLINKS=YesPlease
    )
}

recipe_finish() {
    local manual
    for manual in "${man[@]}"; do
        mkdir -p "$KERVLO_IMAGE/${manual%/*}"
        install -m 644 "$KERVLO_EXTRA_0/${manual#share/man/}" "$KERVLO_IMAGE/$manual"
    done
}
