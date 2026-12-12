# shellcheck shell=bash
# shellcheck disable=SC2034
version=2.65
url=https://storage.googleapis.com/git-repo-downloads/repo-2.65
sha256=1211b57b57e4122a9c546295a59b37d24068f1164d0e87bef096d5323c413e4f
signature='https://storage.googleapis.com/git-repo-downloads/repo-2.65.asc 8BB9AD793E8E6153AF0F9A4416530D5E920F5C65'
provenance=https://gitlab.e.foundation/e/os/docker-lineage-cicd/-/blob/d7edbf2cdc98be2acfadcaec53759dc7ab5513ba/Dockerfile.community
upstream='https://gerrit.googlesource.com/git-repo/+refs/tags?format=JSON'
tag_pattern='"v([0-9]+\.[0-9]+(?:\.[0-9]+)?)":'
adapter=script
external=(python)
runtime=(git)
bin=(repo)

recipe_build() {
    mkdir -p "$KERVLO_IMAGE/bin" "$KERVLO_IMAGE/libexec/android-repo"
    install -m 644 "$KERVLO_SOURCE" "$KERVLO_IMAGE/libexec/android-repo/repo"
    cat > "$KERVLO_IMAGE/bin/repo" <<SCRIPT
#!/bin/sh
PATH="$KERVLO_DEP_GIT/bin:\$PATH"
export PATH
exec "$KERVLO_PYTHON" -E -s "$KERVLO_PREFIX/libexec/android-repo/repo" "\$@"
SCRIPT
    chmod 755 "$KERVLO_IMAGE/bin/repo"
}
