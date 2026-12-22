#!/bin/bash
# Instrument fd_submit_sp_destroy() in our pristine Mesa tree, rebuild, and
# install the instrumented lib for the next run. Pristine copies are kept so
# the sha256 quoted in the report stays verifiable.
set -uo pipefail
D=/var/home/armada/eden-diag
W=/var/home/armada/mesa-sym
RUN=/var/home/armada/mesa-sym-run
SRC=$W/mesa-26.3.1/src/freedreno/drm/freedreno_ringbuffer_sp.c
mkdir -p "$D/pristine"
for f in symbolised-libgallium-26.3.1.so symbolised-libgallium.nm; do
    [ -f "$D/pristine/$f" ] || cp -f "$W/$f" "$D/pristine/$f"
done
[ -f "$D/pristine/freedreno_ringbuffer_sp.c" ] || cp -f "$SRC" "$D/pristine/freedreno_ringbuffer_sp.c"
echo "--- pristine copies ---"; ls -la "$D/pristine"
echo "--- instrumenting ---"
python3 "$D/mesa-instrument-submit-free.py" "$SRC" || exit 1
grep -n "fd_free_log" "$SRC" | head -4
echo "--- rebuilding (incremental) ---"
bash "$D/mesa-sym-build.sh"
echo "build rc=$?"
cp -f "$W/symbolised-libgallium-26.3.1.so" "$RUN/libgallium-26.3.1.so"
echo "--- installed ---"
ls -la "$W/symbolised-libgallium-26.3.1.so" "$W/symbolised-libgallium.nm" "$RUN/libgallium-26.3.1.so"
sha256sum "$RUN/libgallium-26.3.1.so"
