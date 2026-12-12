# shellcheck shell=bash
# shellcheck disable=SC2034
version=9.2.1514
url=https://github.com/vim/vim/archive/refs/tags/v9.2.1514.tar.gz
sha256=64e9ac6cd9e3901dd52580ea813cb6e3ff4ae4ecb8eec02a291425777fac0a6b
provenance=https://github.com/Homebrew/homebrew-core/blob/875183f3fc353f8490960ce84e6544f005b7bb38/Formula/v/vim.rb
upstream=https://api.github.com/repos/vim/vim/tags
tag_pattern='(?m)^v([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=autotools
external=(python-embed)
build=(pkgconf)
runtime=(ncurses lua)
bin=(vim vimdiff)
man=(share/man/man1/vim.1 share/man/man1/vimdiff.1)

recipe_prepare() {
    configure_args=(--with-features=huge --enable-multibyte --enable-cscope
        --with-tlib=ncursesw --without-x --disable-gui --disable-nls
        --disable-selinux --disable-smack --enable-luainterp --enable-fail-if-missing --enable-python3interp=dynamic
        --disable-rubyinterp --disable-tclinterp --disable-perlinterp
        "--with-local-dir=$KERVLO_PREFIX")
    configure_args+=("--with-lua-prefix=$KERVLO_DEP_LUA")
    configure_args+=("--with-python3-command=$KERVLO_PYTHON" "--with-python3-config-dir=$KERVLO_PYTHON_CONFIG")
    export vi_cv_path_plain_lua="$KERVLO_DEP_LUA/bin/lua"
    export vi_cv_dll_name_python3="$KERVLO_PYTHON_LIBRARY"
    if [[ $KERVLO_OS == Darwin ]]; then
        configure_args+=(--with-mac-arch=current)
    fi
    CPPFLAGS="$CPPFLAGS -I$KERVLO_DEP_NCURSES/include/ncursesw"
    export CPPFLAGS
}
