#!/bin/bash
# Build one gallium driver library in a Fedora container *on the target*, and stage
# the .so for LD_LIBRARY_PATH/LIBGL_DRIVERS_PATH use. Intended to be run on the
# device (no compiler on the host), or over ssh:  ssh dev 'bash -s' < build-libgallium.sh
#
# Usage: build-libgallium.sh [TREE] [OUTDIR]
#   TREE   a *configured* meson tree (default ~/mesa-sym/mesa-26.3.1)
#   OUTDIR where to copy the artifact    (default ~/mesa-fix)
# Env: BUILD_IMAGE (default fedora:44), CONTAINER_NAME (reuse a long-lived container)
set -euo pipefail

TREE=${1:-$HOME/mesa-sym/mesa-26.3.1}
OUT=${2:-$HOME/mesa-fix}
IMAGE=${BUILD_IMAGE:-registry.fedoraproject.org/fedora:44}
NAME=${CONTAINER_NAME:-}
DEPS='ninja-build gcc gcc-c++ byacc bison flex meson
      python3-mako python3-yaml python3-ply python3-setuptools python3-packaging'
export DEPS   # passed into the container with -e, evaluated there (not expanded here)

[ -d "$TREE/build" ] || {
  echo "no $TREE/build - configure the tree first (see tools/mesa-sym-build.sh, GALLIUM_DRIVERS=...)" >&2
  exit 1
}
mkdir -p "$OUT"

# Inner script: install deps, find the libgallium target, build just it.
read -r -d '' INNER <<'EOS' || true
set -e
dnf -y --setopt=install_weak_deps=False install $DEPS
TGT=$(ninja -C build -t targets all | grep -oE 'src/gallium/targets/dri/libgallium[^:]*\.so' | head -1)
[ -n "$TGT" ] || { echo "no libgallium target in build/ (configure it, then retry)" >&2; exit 1; }
echo "building $TGT"
CONTAINER=1 BASE_SOURCE_DATE_EPOCH=$(date +%s) ninja -C build "$TGT"
EOS

# -lc is deliberately NOT used: it resets PATH inside Valve's SDK image.
if [ -n "$NAME" ]; then
  podman exec -e DEPS="$DEPS" -w "$TREE" "$NAME" bash -c "$INNER"
else
  podman run --rm -e DEPS="$DEPS" -v "$TREE:$TREE:Z" -w "$TREE" "$IMAGE" bash -c "$INNER"
fi

SO=$(ls -t "$TREE"/build/src/gallium/targets/dri/libgallium-*.so | head -1)
cp -f "$SO" "$OUT/"
echo "staged: $OUT/$(basename "$SO")  $(stat -c %s "$SO") bytes  sha256 $(sha256sum "$SO" | cut -c1-16)…"
