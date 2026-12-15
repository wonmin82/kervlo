# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.12.1
url=https://github.com/mesonbuild/meson/releases/download/1.12.1/meson-1.12.1.tar.gz
sha256=ab0a6ca09f8ef70c564c8241fb5a23957886a0b53fb58412b5e07eaf07dba743
provenance=https://api.github.com/repos/mesonbuild/meson/releases/assets/582426309
upstream=https://api.github.com/repos/mesonbuild/meson/releases/latest
tag_pattern='^([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=custom
external=(python)
native=no
python_min=3.10

recipe_build() {
    mkdir -p "$KERVLO_IMAGE/share/meson" "$KERVLO_IMAGE/bin"
    cp -R meson.py mesonbuild "$KERVLO_IMAGE/share/meson/"
    cat > "$KERVLO_IMAGE/bin/meson" <<SCRIPT
#!/bin/sh
exec "$KERVLO_PYTHON" -E -s -B "$KERVLO_PREFIX/share/meson/meson.py" "\$@"
SCRIPT
    chmod 755 "$KERVLO_IMAGE/bin/meson"
}
