#!/bin/bash
# fix + FREE/USE instrumentation, for the USE=0 regression check
set -e
T=/var/home/armada/mesa-build/mesa-26.3.1
F=$T/src/freedreno/drm/freedreno_ringbuffer_sp.c
python3 /var/home/armada/eden-diag/mesa-instrument-submit-free.py "$F"
MESA_SYM_WORK=/var/home/armada/mesa-build MESA_TARBALL=/var/home/armada/mesa-build/mesa-26.3.1.tar.xz bash /var/home/armada/eden-diag/mesa-sym-build.sh
mkdir -p /var/home/armada/mesa-fix-instr
cp -f "$(ls -t $T/build/src/gallium/targets/dri/libgallium-*.so | head -1)" /var/home/armada/mesa-fix-instr/libgallium-26.3.1.so
echo "fix symbol in tree objects: $(grep -ac fd_batch_defer_cleanup $T/build/src/gallium/drivers/freedreno/libfreedreno.a 2>/dev/null) (want >=1)"
echo "instr logger in output: $(grep -ac fd_free_log /var/home/armada/mesa-fix-instr/libgallium-26.3.1.so) (want >=1)"
sha256sum /var/home/armada/mesa-fix-instr/libgallium-26.3.1.so
echo FIX-INSTR-DONE
