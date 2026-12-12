# shellcheck shell=bash
# shellcheck disable=SC2034
version=3.8a
url=https://github.com/tmux/tmux/releases/download/3.8a/tmux-3.8a.tar.gz
sha256=fabf29af2d69e2760f3d07aed912f281907290a25ec4459e31e4b8cff154d0c9
upstream=https://api.github.com/repos/tmux/tmux/releases/latest
tag_pattern='^([0-9]+\.[0-9]+[a-z]?)$'
adapter=autotools
build=(pkgconf@3.0.11)
runtime=(libevent@2.1.13-stable ncurses@6.6)
configure_args=(--disable-utf8proc --disable-utempter --disable-systemd --disable-cgroups
                --disable-jemalloc --disable-sixel)
bin=(tmux)
man=(share/man/man1/tmux.1)
