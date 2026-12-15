#!/usr/bin/env bash
# Patch wine's aarch64-unix ntdll with the "no TEB in the signal handler" guard
# and rebuild ONLY that module — in the order that actually works.
#
# Why the order matters: Proton's build regenerates $BUILD/src-wine (the tree the
# object files compile from) from the armada checkout, so a patch applied to
# src-wine *before* the source step is silently wiped (learned the hard way:
# the first attempt installed a clean ntdll.so).  So:
#   1. drop the source stamps and let the build regenerate src-wine (and build),
#   2. apply the guard to src-wine,
#   3. make again *without* dropping stamps -> only our file recompiles,
#   4. install the module into the compat tool (previous copy kept).
set -euo pipefail

ROOT=${ARMADA_SRC:-$HOME/armada-src}
PKG="$ROOT/packages/armada-proton"
WORK=${ARMADA_BUILD_WORK:-$HOME/armada-build}
CT=${ARMADA_COMPAT_DIR:-$HOME/.local/share/Steam/compatibilitytools.d/armada-proton}
BUILD="$WORK/tmp/proton-build"
GUARD="$HOME/nativizer/wine-segv-teb-guard.py"
SDK=$(sed -n 's/^PROTON_SDK_IMAGE=//p' "$PKG/BASE.env")

run_container() { # args: shell snippet (run with /tmp/proton-build as cwd)
    podman run --rm --platform linux/aarch64 \
        --volume "$ROOT:/src:Z" \
        --volume "$PKG:/work:Z" \
        --volume "$WORK/tmp:/tmp:Z" \
        --volume "$PKG/.ccache:/ccache:Z" \
        --env CCACHE_DIR=/ccache \
        --workdir /tmp/proton-build \
        "$SDK" bash -c "set -euo pipefail
            make() { command make CONTAINER=1 BASE_SOURCE_DATE_EPOCH=\$(date +%s) \"\$@\"; }
            $1"
}

echo "wine-patch-build: step 1/4 - regenerate src-wine and build (unpatched)"
if [[ "${SKIP_REGEN:-0}" == 1 ]]; then
    echo "wine-patch-build: SKIP_REGEN=1 - using the existing src-wine (fast path)"
else
    run_container 'rm -f .wine-aarch64-source .wine-aarch64-post-source; make -j"$(nproc)" wine' >/tmp/wine-step1.log 2>&1 \
        || { tail -5 /tmp/wine-step1.log >&2; echo "wine-patch-build: step 1 failed" >&2; exit 1; }
fi

echo "wine-patch-build: step 2/4 - apply the guard to src-wine"
python3 "$GUARD" --src "$BUILD/src-wine/dlls/ntdll/unix/signal_arm64.c"
touch "$BUILD/src-wine/dlls/ntdll/unix/signal_arm64.c"

echo "wine-patch-build: step 3/4 - rebuild only dlls/ntdll"
run_container 'make -j"$(nproc)" wine' >/tmp/wine-step3.log 2>&1 \
    || { tail -5 /tmp/wine-step3.log >&2; echo "wine-patch-build: step 3 failed" >&2; exit 1; }

SRC="$BUILD/obj-wine-aarch64/dlls/ntdll/ntdll.so"
[[ -f "$SRC" ]] || { echo "wine-patch-build: no build output at $SRC" >&2; exit 1; }
if ! grep -aq "without a TEB" "$SRC"; then
    echo "wine-patch-build: built ntdll.so does NOT contain the guard - aborting" >&2
    exit 1
fi

echo "wine-patch-build: step 4/4 - install into $CT"
DST="$CT/files/lib/wine/aarch64-unix/ntdll.so"
mkdir -p "$WORK/wine-prev"
[[ -f "$DST" ]] && { rm -f "$WORK/wine-prev/ntdll.so"; cp -a "$DST" "$WORK/wine-prev/ntdll.so"; }
rm -f "$DST"
cp -a "$SRC" "$DST"
echo "wine-patch-build: installed ${DST#/var/home/armada}"
printf '  %s  guard present: %s\n' "$(sha256sum "$DST" | cut -c1-12)" "$(grep -aq 'without a TEB' "$DST" && echo yes || echo no)"
