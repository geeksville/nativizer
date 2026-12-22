#!/bin/bash
# host-side: run the container build, collect the ASAN libgallium + libasan.so.8
set -e
P=/var/home/armada/mesa-sym
podman run --rm -v "$P:/w:Z" registry.fedoraproject.org/fedora:44 bash /w/asan-inner.sh
mkdir -p /var/home/armada/mesa-asan
cp -f "$P/mesa-26.3.1/build/src/gallium/targets/dri/libgallium-26.3.1.so" /var/home/armada/mesa-asan/
cp -f "$P/asan-lib/"* /var/home/armada/mesa-asan/ 2>/dev/null || true
ls -l /var/home/armada/mesa-asan/ | head -6
echo ASAN-BUILD-DONE
