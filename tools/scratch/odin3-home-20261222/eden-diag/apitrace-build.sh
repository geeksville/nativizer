#!/bin/bash
# Build apitrace (aarch64, no GUI) in the Fedora container; install wrappers + CLI to ~/apitrace.
set -e
W=/var/home/armada/apitrace-build
mkdir -p "$W"
podman run --rm -v "$W:/w:Z" -w /w registry.fedoraproject.org/fedora:44 bash -c "
  set -e
  dnf -y --setopt=install_weak_deps=False install cmake ninja-build gcc gcc-c++ git python3 zlib-devel libpng-devel libX11-devel libX11-xcb libxcb-devel libXau-devel libXdmcp-devel libXext-devel libXi-devel libXrandr-devel xorg-x11-proto-devel mesa-libGL-devel mesa-libEGL-devel libglvnd-devel libbsd-devel snappy-devel >/dev/null
  [ -d /w/apitrace ] || git clone https://github.com/apitrace/apitrace.git /w/apitrace
  cd /w/apitrace
  git submodule update --init --depth 1 --recursive
  cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DENABLE_GUI=OFF -DENABLE_X11=ON -DENABLE_EGL=ON -DENABLE_GLES=ON
  ninja -C build 2>&1 | tail -5
  ls -l build/wrappers/glxtrace.so build/apitrace 2>/dev/null
"
mkdir -p /var/home/armada/apitrace
cp -f "$W"/apitrace/build/wrappers/glxtrace.so /var/home/armada/apitrace/ 2>/dev/null || true
cp -f "$W"/apitrace/build/wrappers/egltrace.so /var/home/armada/apitrace/ 2>/dev/null || true
cp -f "$W"/apitrace/build/apitrace /var/home/armada/apitrace/ 2>/dev/null || true
ls -l /var/home/armada/apitrace/ | head
echo APITRACE-BUILD-DONE
