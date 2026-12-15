#!/usr/bin/env bash
# Rebuild ONLY wine's unix ntdll from the persistent Proton tree and install it
# into the armada-proton compat tool.
#
# The iteration loop for wine experiments is:
#   tools/wine-segv-teb-guard.py            (edit the patched tree)
#   tools/wine-rebuild.sh                   (~2-5 min: ntdll only)
#   rerun the game
#
# The tree comes from tools/armada-proton-build.sh; this script never touches the
# other components.  The replaced library is copied to $WORK/wine-prev first, so
# a bad experiment reverts with `cp`.
set -euo pipefail

ROOT=${ARMADA_SRC:-$HOME/armada-src}
PKG="$ROOT/packages/armada-proton"
WORK=${ARMADA_BUILD_WORK:-$HOME/armada-build}
CT=${ARMADA_COMPAT_DIR:-$HOME/.local/share/Steam/compatibilitytools.d/armada-proton}
BUILD="$WORK/tmp/proton-build"

[[ -f "$PKG/BASE.env" ]] || { echo "wine-rebuild: no armada checkout at $ROOT" >&2; exit 2; }
[[ -d "$BUILD" ]] || {
    echo "wine-rebuild: no Proton build tree at $BUILD" >&2
    echo "  run tools/armada-proton-build.sh once (full build) first" >&2
    exit 2
}
SDK=$(sed -n 's/^PROTON_SDK_IMAGE=//p' "$PKG/BASE.env")
[[ -n "$SDK" ]] || { echo "wine-rebuild: PROTON_SDK_IMAGE missing" >&2; exit 2; }

SRC=$(podman run --rm --platform linux/aarch64 \
    --volume "$ROOT:/src:Z" \
    --volume "$PKG:/work:Z" \
    --volume "$WORK/tmp:/tmp:Z" \
    --volume "$PKG/.ccache:/ccache:Z" \
    --env CCACHE_DIR=/ccache \
    --workdir /tmp/proton-build \
    "$SDK" bash -c 'set -euo pipefail
        rm -f .wine-source .wine-post-source
        target=dlls/ntdll/ntdll.so
        if ! make -C obj-wine-aarch64 -j"$(nproc)" "$target" CONTAINER=1 BASE_SOURCE_DATE_EPOCH="$(date +%s)"; then
            echo "wine-rebuild: narrow target failed, building all of wine" >&2
            make -j"$(nproc)" CONTAINER=1 BASE_SOURCE_DATE_EPOCH="$(date +%s)" wine
        fi
        find obj-wine-aarch64 dst-wine-aarch64 -name ntdll.so 2>/dev/null | head -1' | tail -n1)

[[ -n "$SRC" ]] || { echo "wine-rebuild: built ntdll.so not found" >&2; exit 1; }
# the container builds with /tmp/proton-build as the workdir, so $SRC is relative
# to $WORK/tmp/proton-build on the host
SRC="$WORK/tmp/proton-build/$SRC"
[[ -f "$SRC" ]] || { echo "wine-rebuild: missing build output: $SRC" >&2; exit 1; }

DST="$CT/files/lib/wine/aarch64-unix/ntdll.so"
mkdir -p "$WORK/wine-prev"
if [[ -f "$DST" ]]; then
    rm -f "$WORK/wine-prev/$(basename "$DST")"
    cp -a "$DST" "$WORK/wine-prev/$(basename "$DST")"
fi
rm -f "$DST"
cp -a "$SRC" "$DST"

echo "wine-rebuild: installed $DST"
printf '  %s  %s\n' "$(sha256sum "$DST" | cut -c1-12)" "$(basename "$DST")"
echo "wine-rebuild: previous library kept in $WORK/wine-prev"
