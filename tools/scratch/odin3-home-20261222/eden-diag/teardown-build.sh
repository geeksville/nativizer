#!/bin/bash
# Apply the teardown-origin instrumentation to the pristine+instrumented tree and build it
# (the build script reconfigures without ASAN, so this is a plain logging build).
set -e
T=/var/home/armada/mesa-sym/mesa-26.3.1
python3 /var/home/armada/eden-diag/mesa-instrument-teardown-origin.py "$T"
MESA_SYM_WORK=/var/home/armada/mesa-sym MESA_TARBALL=/var/home/armada/mesa-build/mesa-26.3.1.tar.xz bash /var/home/armada/eden-diag/mesa-sym-build.sh
mkdir -p /var/home/armada/mesa-teardown
cp -f "$(ls -t $T/build/src/gallium/targets/dri/libgallium-*.so | head -1)" /var/home/armada/mesa-teardown/libgallium-26.3.1.so
echo "DEL_BATCH tag in output: $(grep -ac DEL_BATCH /var/home/armada/mesa-teardown/libgallium-26.3.1.so)"
echo "FREE/USE logger: $(grep -ac fd_free_log /var/home/armada/mesa-teardown/libgallium-26.3.1.so)"
sha256sum /var/home/armada/mesa-teardown/libgallium-26.3.1.so
echo TEARDOWN-BUILD-DONE
