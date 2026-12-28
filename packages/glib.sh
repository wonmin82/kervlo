# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.90.2
url=https://download.gnome.org/sources/glib/2.90/glib-2.90.2.tar.xz
sha256=edf473b4f5ee70a31d2410622ee605dc4a2c8c46dbc0ec53c9abbaf3960232fd
provenance=https://download.gnome.org/sources/glib/2.90/glib-2.90.2.sha256sum
upstream='https://gitlab.gnome.org/api/v4/projects/GNOME%2Fglib/repository/tags?per_page=30'
tag_pattern='(?m)^([0-9]+\.[0-9]*[02468]\.[0-9]+)$'
adapter=custom
build=(meson ninja pkgconf)
runtime=(pcre2 libffi zlib gettext)

meson_args=(
        -Dtests=false -Dnls=disabled -Ddocumentation=false -Dman-pages=disabled
        -Dintrospection=disabled -Dselinux=disabled -Dlibmount=disabled
        -Dlibelf=disabled -Ddtrace=disabled -Dsystemtap=disabled -Dsysprof=disabled
)

recipe_build() {
    local meson="$KERVLO_DEP_MESON/bin/meson"
    export NINJA="$KERVLO_DEP_NINJA/bin/ninja"
    "$meson" setup "$KERVLO_WORK/build" "$KERVLO_SOURCE" "--prefix=$KERVLO_PREFIX" --libdir=lib \
        --wrap-mode=nofallback --buildtype=release --default-library=shared \
        "${meson_args[@]}"
    "$meson" compile -C "$KERVLO_WORK/build" -j "$KERVLO_JOBS"
    "$meson" install -C "$KERVLO_WORK/build" --no-rebuild "--destdir=$KERVLO_DESTDIR"
}
