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
optional_interpreters=('share/vim/vim92/tools/vim132:/bin/csh')
host=(perl)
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

recipe_finish() {
    # Vim installs the channel demo and rewrites two tool shebangs using the build PATH.
    "$KERVLO_PYTHON" - <<'PYTHON'
import os
from pathlib import Path

runtime_tools = Path(os.environ["KERVLO_IMAGE"]) / "share/vim/vim92/tools"
worker_tools = Path(os.environ["KERVLO_WORK"]) / "tools"
for name, old, new in (
    ("demoserver.py", "/usr/bin/python", os.environ["KERVLO_PYTHON"]),
    ("efm_perl.pl", worker_tools / "perl", os.environ["KERVLO_HOST_PERL"]),
    ("mve.awk", worker_tools / "awk", os.environ["KERVLO_HOST_AWK"]),
):
    script = runtime_tools / name
    if script.resolve(strict=True) != script or not script.is_file():
        raise SystemExit(f"unexpected Vim runtime tool: {script}")
    with script.open("r+b") as stream:
        if os.fstat(stream.fileno()).st_nlink != 1:
            raise SystemExit(f"unexpected hard link for Vim runtime tool: {script}")
        data = stream.read()
        expected = b"#!" + os.fsencode(old)
        if data.split(b"\n", 1)[0].split(maxsplit=1)[:1] != [expected]:
            raise SystemExit(f"unexpected Vim runtime tool interpreter: {script}")
        stream.seek(0)
        stream.write(b"#!" + os.fsencode(new) + data[len(expected):])
        stream.truncate()
PYTHON
}
