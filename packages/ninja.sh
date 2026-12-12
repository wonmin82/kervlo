# shellcheck shell=bash
# shellcheck disable=SC2034
version=1.13.2
url=https://github.com/ninja-build/ninja/archive/refs/tags/v1.13.2.tar.gz
sha256=974d6b2f4eeefa25625d34da3cb36bdcebe7fbce40f4c16ac0835fd1c0cbae17
provenance=https://github.com/Homebrew/homebrew-core/blob/496a519bbc38ff1422399658e3c3fa80ba6ba91d/Formula/n/ninja.rb
upstream=https://api.github.com/repos/ninja-build/ninja/releases/latest
tag_pattern='^v([0-9]+\.[0-9]+\.[0-9]+)$'
adapter=bootstrap
patch=(bootstrap-jobs.patch)
bin=(ninja)

recipe_build() {
    python3 configure.py --bootstrap "--with-python=$KERVLO_PYTHON"
    mkdir -p "$KERVLO_IMAGE/bin"
    install -m 755 ninja "$KERVLO_IMAGE/bin/ninja"
}
