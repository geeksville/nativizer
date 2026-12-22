#!/bin/bash
# Restore the pristine source, apply the FREE+USE instrumenter, rebuild, install.
set -uo pipefail
D=/var/home/armada/eden-diag; W=/var/home/armada/mesa-sym; RUN=/var/home/armada/mesa-sym-run
SRC=$W/mesa-26.3.1/src/freedreno/drm/freedreno_ringbuffer_sp.c
cp -f "$D/pristine/freedreno_ringbuffer_sp.c" "$SRC"
echo "restored pristine source ($(wc -l < $SRC) lines)"
python3 "$D/mesa-instrument-submit-free.py" "$SRC" || exit 1
grep -n "fd_free_check_use\|fd_free_note_free" "$SRC" | head -4
bash "$D/mesa-sym-build.sh"
echo "build rc=$?"
cp -f "$W/symbolised-libgallium-26.3.1.so" "$RUN/libgallium-26.3.1.so"
ls -la "$RUN/libgallium-26.3.1.so"; sha256sum "$RUN/libgallium-26.3.1.so"
