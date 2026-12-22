#!/bin/bash
# Device-side driver for the "is the flush path the only wrong place?" experiment.
#
#  1. restore the seven driver files from the pristine tarball (drops the shipped
#     fix: no deferred teardown, no ring pins),
#  2. re-apply the FREE/USE instrumentation (logging only),
#  3. apply experiment A'' (the flush job hands its submit reference to the batch
#     teardown),
#  4. rebuild and install, keeping a copy of the shipped-fix library.
#
# Runs on the device: tools/eden-exp-run.sh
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

cp -f /var/home/armada/mesa-sym-run/libgallium-26.3.1.so "$D/libgallium-shipped-fix.so" 2>/dev/null

TARBALL=${MESA_TARBALL:-$W/../mesa-build/mesa-26.3.1.tar.xz}
SHA_EXPECT=4e4e438eac7b840a9383988cbb7c08dad8041da544b9319fc26d319fa7348961
[ -f "$TARBALL" ] || { echo "ERROR: no tarball at $TARBALL" >&2; exit 1; }
sha=$(sha256sum "$TARBALL" | cut -d' ' -f1)
[ "$sha" = "$SHA_EXPECT" ] || { echo "ERROR: tarball sha mismatch: $sha" >&2; exit 1; }
echo "tarball ok: $TARBALL"
TMP=$(mktemp -d)
for f in $FILES; do
    tar -xf "$TARBALL" -C "$TMP" "mesa-26.3.1/$f" || { echo "ERROR: cannot extract $f" >&2; exit 1; }
done
for f in $FILES; do
    [ -f "$TMP/mesa-26.3.1/$f" ] || { echo "ERROR: not extracted: $f" >&2; exit 1; }
    cp -f "$TMP/mesa-26.3.1/$f" "$SRC/$f"
done
rm -rf "$TMP"
fix1=$(grep -c fd_batch_flush_deferred "$SRC/src/gallium/drivers/freedreno/freedreno_context.c" || true)
pins=$(grep -c pins_submit "$SRC/src/freedreno/drm/freedreno_ringbuffer_sp.h" || true)
instr=$(grep -c fd_free_log "$SRC/src/freedreno/drm/freedreno_ringbuffer_sp.c" || true)
echo "pristine: fix1=$fix1 pins=$pins instr=$instr"
if [ "$fix1" != "0" ] || [ "$pins" != "0" ]; then
    echo "ERROR: pristine restore failed (fix1=$fix1 pins=$pins) - aborting" >&2
    exit 1
fi

python3 "$D/mesa-instrument-submit-free.py" "$SRC/src/freedreno/drm/freedreno_ringbuffer_sp.c" || exit 1
python3 "$D/mesa-exp-flush-ref.py" "$SRC" || exit 1
grep -n "flush_ref_held" "$SRC/src/freedreno/drm/freedreno_ringbuffer_sp.c" "$SRC/src/gallium/drivers/freedreno/freedreno_batch.c" | head -4

bash "$D/mesa-sym-build.sh"
echo "build rc=$?"
cp -f "$W/symbolised-libgallium-26.3.1.so" /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
sha256sum /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
