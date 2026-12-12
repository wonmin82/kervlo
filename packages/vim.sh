# shellcheck shell=bash
# shellcheck disable=SC2034
version=9.2.1514
url=https://github.com/vim/vim/archive/refs/tags/v9.2.1514.tar.gz
sha256=64e9ac6cd9e3901dd52580ea813cb6e3ff4ae4ecb8eec02a291425777fac0a6b
upstream=https://api.github.com/repos/vim/vim/tags
tag_pattern='(?m)^v([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=autotools
build=(pkgconf@3.0.11)
runtime=(ncurses@6.6)
bin=(vim vimdiff)
man=(share/man/man1/vim.1 share/man/man1/vimdiff.1)

recipe_prepare() {
    configure_args=(--with-features=huge --enable-multibyte --enable-cscope
        --with-tlib=ncursesw --without-x --disable-gui --disable-nls
        --disable-selinux --disable-smack --disable-luainterp --disable-python3interp
        --disable-rubyinterp --disable-tclinterp --disable-perlinterp
        "--with-local-dir=$KERVLO_WORK/empty-local")
    if [[ $KERVLO_OS == Darwin ]]; then
        configure_args+=(--with-mac-arch=current)
    fi
    CPPFLAGS="$CPPFLAGS -I$KERVLO_DEP_NCURSES/include/ncursesw"
    export CPPFLAGS
}
