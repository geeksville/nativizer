#!/bin/bash
# Apply the fence-lifecycle instrumentation to the pristine+instrumented tree and rebuild (incremental).
set -e
T=/var/home/armada/mesa-sym/mesa-26.3.1
W=/var/home/armada/mesa-sym
python3 /var/home/armada/eden-diag/mesa-instrument-fences.py "$T"
podman run --rm -v "$W:/w:Z" -w /w/mesa-26.3.1 registry.fedoraproject.org/fedora:44 bash -c "
  set -e
  dnf -y --setopt=install_weak_deps=False install ninja-build gcc gcc-c++ byacc bison flex meson python3-mako python3-yaml python3-ply python3-setuptools pkgconf-pkg-config libdrm-devel libX11-devel libXext-devel libxcb-devel libxshmfence-devel libXrandr-devel libXfixes-devel libXdamage-devel libXxf86vm-devel xorg-x11-proto-devel wayland-devel wayland-protocols-devel libxkbcommon-devel zlib-devel libzstd-devel expat-devel >/dev/null
  ninja -C build src/gallium/targets/dri/libgallium-26.3.1.so
"
mkdir -p /var/home/armada/mesa-fence
cp -f "$T/build/src/gallium/targets/dri/libgallium-26.3.1.so" /var/home/armada/mesa-fence/
echo "size: $(stat -c %s /var/home/armada/mesa-fence/libgallium-26.3.1.so)  FENCE-CREATE: $(grep -ac FENCE-CREATE /var/home/armada/mesa-fence/libgallium-26.3.1.so)  WAIT-NULL: $(grep -ac FENCE-WAIT-NULL /var/home/armada/mesa-fence/libgallium-26.3.1.so)"
echo FENCE-BUILD-DONE
