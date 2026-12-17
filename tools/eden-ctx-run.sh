#!/bin/bash
# Pristine driver + FREE/USE instrumentation + context/batch instrumentation
# (+ optionally should_defer() -> false), then build and install.
#   tools/eden-ctx-run.sh [--no-defer]
set -uo pipefail
D=/var/home/armada/eden-diag
W=/var/home/armada/mesa-sym
SRC=$W/mesa-26.3.1
FILES="src/freedreno/drm/freedreno_ringbuffer_sp.c
src/freedreno/drm/freedreno_ringbuffer_sp.h
src/freedreno/drm/freedreno_ringbuffer.c
src/gallium/drivers/freedreno/freedreno_batch.c
src/gallium/drivers/freedreno/freedreno_batch.h
src/gallium/drivers/freedreno/freedreno_context.c
src/gallium/drivers/freedreno/freedreno_context.h"
TARBALL=${MESA_TARBALL:-/var/home/armada/mesa-build/mesa-26.3.1.tar.xz}
SHA_EXPECT=4e4e438eac7b840a9383988cbb7c08dad8041da544b9319fc26d319fa7348961
cp -f /var/home/armada/mesa-sym-run/libgallium-26.3.1.so "$D/libgallium-shipped-fix.so" 2>/dev/null
[ -f "$TARBALL" ] || { echo "ERROR: no tarball" >&2; exit 1; }
[ "$(sha256sum "$TARBALL" | cut -d' ' -f1)" = "$SHA_EXPECT" ] || { echo "ERROR: tarball sha mismatch" >&2; exit 1; }
TMP=$(mktemp -d)
for f in $FILES; do
    tar -xf "$TARBALL" -C "$TMP" "mesa-26.3.1/$f" || { echo "ERROR: cannot extract $f" >&2; exit 1; }
    cp -f "$TMP/mesa-26.3.1/$f" "$SRC/$f"
done
rm -rf "$TMP"
fix1=$(grep -c fd_batch_flush_deferred "$SRC/src/gallium/drivers/freedreno/freedreno_context.c" || true)
pins=$(grep -c pins_submit "$SRC/src/freedreno/drm/freedreno_ringbuffer_sp.h" || true)
echo "pristine: fix1=$fix1 pins=$pins"
[ "$fix1" = 0 ] && [ "$pins" = 0 ] || { echo "ERROR: not pristine" >&2; exit 1; }
python3 "$D/mesa-instrument-submit-free.py" "$SRC/src/freedreno/drm/freedreno_ringbuffer_sp.c" || exit 1
python3 "$D/mesa-instrument-contexts.py" "$SRC" "$@" || exit 1
grep -n "fd_diag_log(\"" "$SRC/src/gallium/drivers/freedreno/freedreno_context.c" "$SRC/src/gallium/drivers/freedreno/freedreno_batch.c" | head -4
grep -n "return false;" "$SRC/src/freedreno/drm/freedreno_ringbuffer_sp.c" | head -2
bash "$D/mesa-sym-build.sh"
echo "build rc=$?"
cp -f "$W/symbolised-libgallium-26.3.1.so" /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
sha256sum /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
