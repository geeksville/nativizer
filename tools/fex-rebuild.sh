#!/usr/bin/env bash
# Rebuild ONLY FEX from the persistent Proton tree and install it into the
# armada-proton compat tool.
#
# The iteration loop for FEX experiments is:
#   edit  $ARMADA_BUILD_WORK/tmp/proton/FEX/...      (the Armada-patched tree)
#   tools/fex-rebuild.sh                             (~2-4 min: no wine/dxvk/gst)
#   rerun the game
#
# The tree comes from tools/armada-proton-build.sh; this script never touches
# the other components. The replaced libraries are copied to
# $ARMADA_BUILD_WORK/fex-prev first, so a bad experiment reverts with `cp`.
set -euo pipefail

ROOT=${ARMADA_SRC:-$HOME/armada-src}
PKG="$ROOT/packages/armada-proton"
WORK=${ARMADA_BUILD_WORK:-$HOME/armada-build}
CT=${ARMADA_COMPAT_DIR:-$HOME/.local/share/Steam/compatibilitytools.d/armada-proton}
BUILD="$WORK/tmp/proton-build"

[[ -f "$PKG/BASE.env" ]] || { echo "fex-rebuild: no armada checkout at $ROOT" >&2; exit 2; }
[[ -d "$BUILD" ]] || {
    echo "fex-rebuild: no Proton build tree at $BUILD" >&2
    echo "  run tools/armada-proton-build.sh once (full build) first" >&2
    exit 2
}
SDK=$(sed -n 's/^PROTON_SDK_IMAGE=//p' "$PKG/BASE.env")
[[ -n "$SDK" ]] || { echo "fex-rebuild: PROTON_SDK_IMAGE missing" >&2; exit 2; }

# The source stamps make Proton re-copy FEX into src-fex; without removing them
# an edited tree is silently ignored.
podman run --rm --platform linux/aarch64 \
    --volume "$ROOT:/src:Z" \
    --volume "$PKG:/work:Z" \
    --volume "$WORK/tmp:/tmp:Z" \
    --volume "$PKG/.ccache:/ccache:Z" \
    --env CCACHE_DIR=/ccache \
    --workdir /tmp/proton-build \
    "$SDK" bash -c 'set -euo pipefail
        rm -f .fex-source .fex-post-source .fex_unixlib-source .fex_unixlib-post-source
        make -j"$(nproc)" CONTAINER=1 BASE_SOURCE_DATE_EPOCH="$(date +%s)" fex fex_unixlib'

install_file() {
    local src=$1 dst=$2
    if [[ ! -f "$src" ]]; then
        echo "fex-rebuild: missing build output: $src" >&2
        return 1
    fi
    mkdir -p "$(dirname "$dst")" "$WORK/fex-prev"
    if [[ -f "$dst" ]]; then
        # The libraries are read-only, so the copy cannot overwrite them.
        rm -f "$WORK/fex-prev/$(basename "$dst")"
        cp -a "$dst" "$WORK/fex-prev/$(basename "$dst")"
    fi
    rm -f "$dst"
    cp -a "$src" "$dst"
    printf '  %s  %s\n' "$(sha256sum "$src" | cut -c1-12)" "${dst#"$CT"/}"
}

install_file "$BUILD/dst-fex-aarch64/lib/wine/aarch64-windows/libwow64fex.dll" \
    "$CT/files/lib/wine/aarch64-windows/libwow64fex.dll"
install_file "$BUILD/dst-fex-arm64ec/lib/wine/aarch64-windows/libarm64ecfex.dll" \
    "$CT/files/lib/wine/aarch64-windows/libarm64ecfex.dll"
install_file "$BUILD/dst-fex_unixlib-aarch64/lib/wine/aarch64-unix/libwow64fex.so" \
    "$CT/files/lib/wine/aarch64-unix/libwow64fex.so"
install_file "$BUILD/dst-fex_unixlib-aarch64/lib/wine/aarch64-unix/libarm64ecfex.so" \
    "$CT/files/lib/wine/aarch64-unix/libarm64ecfex.so"

echo "fex-rebuild: installed into $CT"
echo "fex-rebuild: previous libraries kept in $WORK/fex-prev"
echo "fex-rebuild: trace switches: FEX_TRACE_SMC=1 [FEX_TRACE_MAX=n] [FEX_TRACE_WATCH=a,b]"