#!/bin/bash
# Clean, NON-ASAN rebuild of the pristine+instrumented tree that also carries the teardown-origin tags.
# (The previous build retained Meson ASAN flags, so the library needed libasan and would not load.)
set -e
T=/var/home/armada/mesa-sym/mesa-26.3.1
W=/var/home/armada/mesa-sym
rm -rf "$T/build"
podman run --rm -v "$W:/w:Z" -w /w/mesa-26.3.1 registry.fedoraproject.org/fedora:44 bash -c "
  set -e
  dnf -y --setopt=install_weak_deps=False install ninja-build gcc gcc-c++ byacc bison flex meson python3-mako python3-yaml python3-ply python3-setuptools pkgconf-pkg-config libdrm-devel libX11-devel libXext-devel libxcb-devel libxshmfence-devel libXrandr-devel libXfixes-devel libXdamage-devel libXxf86vm-devel xorg-x11-proto-devel wayland-devel wayland-protocols-devel libxkbcommon-devel zlib-devel libzstd-devel expat-devel >/dev/null
  MARCH=\"-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78\"
  meson setup build --buildtype=release -Dgallium-drivers=freedreno -Dvulkan-drivers= -Dllvm=disabled -Dplatforms=x11 -Dglx=dri -Dopengl=true -Dgles2=disabled -Degl=disabled -Dgbm=disabled -Dc_args=\"\$MARCH\" -Dcpp_args=\"\$MARCH\"
  ninja -C build src/gallium/targets/dri/libgallium-26.3.1.so
"
mkdir -p /var/home/armada/mesa-teardown
cp -f "$T/build/src/gallium/targets/dri/libgallium-26.3.1.so" /var/home/armada/mesa-teardown/
echo "size: $(stat -c %s /var/home/armada/mesa-teardown/libgallium-26.3.1.so)  __asan: $(grep -ac __asan /var/home/armada/mesa-teardown/libgallium-26.3.1.so)  DEL_BATCH: $(grep -ac DEL_BATCH /var/home/armada/mesa-teardown/libgallium-26.3.1.so)"
ldd /var/home/armada/mesa-teardown/libgallium-26.3.1.so 2>/dev/null | grep -i "not found" || echo "no missing deps"
echo TEARDOWN-REBUILD-DONE
