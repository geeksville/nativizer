#!/bin/bash
# Restore the device-verified fix onto the current (instrumented) tree:
#   fix 1 = deferred batch teardown (already present)
#   fix 2 = ring-pinned submit (apply now)
# so the FREE/USE counter can validate the shipped fix.
set -uo pipefail
D=/var/home/armada/eden-diag
MB=/var/home/armada/mesa-build/mesa-26.3.1/src/gallium/drivers/freedreno
DST=/var/home/armada/mesa-sym/mesa-26.3.1
# revert the failed clean-variant edit
cp -f "$MB/freedreno_batch.c" "$DST/src/gallium/drivers/freedreno/freedreno_batch.c"
if grep -q "fd_submit_ref(batch->submit)" "$DST/src/gallium/drivers/freedreno/freedreno_batch.c"; then
    echo "ERROR: clean-variant edit still present" >&2; exit 1
fi
echo "reverted clean variant; fix-1 present: $(grep -c fd_batch_flush_deferred $DST/src/gallium/drivers/freedreno/freedreno_context.c)"
python3 "$D/mesa-fix-submit-pin.py" "$DST" || exit 1
echo "pins_submit in header: $(grep -c pins_submit $DST/src/freedreno/drm/freedreno_ringbuffer_sp.h)"
bash "$D/mesa-sym-build.sh"
echo "build rc=$?"
cp -f /var/home/armada/mesa-sym/symbolised-libgallium-26.3.1.so /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
sha256sum /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
