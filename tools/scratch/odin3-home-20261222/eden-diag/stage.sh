#!/bin/bash
# 1) harness (with --tex-size), 2) fix + FREE/USE-instrumented libgallium
set -e
bash /var/home/armada/eden-diag/repro-build.sh
F=/var/home/armada/mesa-build/mesa-26.3.1/src/freedreno/drm/freedreno_ringbuffer_sp.c
grep -q fd_free_log "$F" || python3 /var/home/armada/eden-diag/mesa-instrument-submit-free.py "$F"
T=/var/home/armada/mesa-build/mesa-26.3.1
MESA_SYM_WORK=/var/home/armada/mesa-build MESA_TARBALL=/var/home/armada/mesa-build/mesa-26.3.1.tar.xz bash /var/home/armada/eden-diag/mesa-sym-build.sh
mkdir -p /var/home/armada/mesa-fix-instr
cp -f "$(ls -t $T/build/src/gallium/targets/dri/libgallium-*.so | head -1)" /var/home/armada/mesa-fix-instr/libgallium-26.3.1.so
echo "fix symbols in objects: $(grep -ac fd_batch_defer_cleanup $T/build/src/gallium/drivers/freedreno/libfreedreno.a)"
echo "logger in output: $(grep -ac fd_free_log /var/home/armada/mesa-fix-instr/libgallium-26.3.1.so)"
sha256sum /var/home/armada/mesa-fix-instr/libgallium-26.3.1.so
echo STAGE-DONE
