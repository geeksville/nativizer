#!/bin/bash
# Rebuild the validated fix from the already-patched tree (incremental).
# NB: the tree build dir was configured with the source at /w/mesa-26.3.1, so the
# PARENT must be mounted at /w (mounting the tree itself breaks meson regeneration).
set -e
P=/var/home/armada/mesa-build
podman run --rm -v "$P:/w:Z" -w /w/mesa-26.3.1 registry.fedoraproject.org/fedora:44 bash -c "
  set -e
  dnf -y --setopt=install_weak_deps=False install ninja-build gcc gcc-c++ byacc bison flex meson python3-mako python3-yaml python3-ply python3-setuptools pkgconf-pkg-config libdrm-devel libX11-devel libXext-devel libxcb-devel libxshmfence-devel libXrandr-devel libXfixes-devel libXdamage-devel libXxf86vm-devel xorg-x11-proto-devel wayland-devel wayland-protocols-devel libxkbcommon-devel zlib-devel libzstd-devel expat-devel >/dev/null
  ninja -C build src/gallium/targets/dri/libgallium-26.3.1.so
"
mkdir -p /var/home/armada/mesa-fix-test
cp -f "$P/mesa-26.3.1/build/src/gallium/targets/dri/libgallium-26.3.1.so" /var/home/armada/mesa-fix-test/
echo "fix symbol present: $(grep -ac fd_batch_defer_cleanup /var/home/armada/mesa-fix-test/libgallium-26.3.1.so)"
sha256sum /var/home/armada/mesa-fix-test/libgallium-26.3.1.so
echo FIXBUILD-DONE
