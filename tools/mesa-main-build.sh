#!/bin/bash
# Build Mesa *main*'s libgallium (freedreno, GL/X11) for aarch64 and install it as
# ~/mesa-fix/libgallium-26.3.1.so (SONAME patched), to test whether main's flush
# serialisation fixes the submit-bo-table crash (doc/plans/eden-fex-crash.md §17).
set -euo pipefail
WORK=${MESA_WORK:-$HOME/mesa-build}
FIX=${MESA_FIX:-$HOME/mesa-fix}
TAR=$WORK/mesa-main.tar.gz
SRC=$WORK/mesa-main
URL=${MESA_URL:-https://gitlab.freedesktop.org/mesa/mesa/-/archive/main/mesa-main.tar.gz}
BUILDER=${BUILDER_IMAGE:-fedora:44}
SONAME=libgallium-26.3.1.so
mkdir -p "$WORK" "$FIX" "$WORK/out"
if [ ! -f "$TAR" ]; then
  echo "mesa-main-build: downloading $URL"
  python3 -c 'import sys,urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "$URL" "$TAR"
fi
[ -d "$SRC" ] || tar -xf "$TAR" -C "$WORK"
rm -f "$WORK/out/$SONAME"
podman run --rm --platform linux/aarch64 --volume "$WORK:/w:Z" --workdir /w "$BUILDER" bash -c '
  set -euo pipefail
  dnf -y install python3 python3-packaging python3-setuptools python3-mako python3-yaml python3-ply bison byacc flex >/dev/null 2>&1 || true
  dnf -y --setopt=install_weak_deps=False install python3 meson ninja-build gcc gcc-c++ patchelf pkgconf-pkg-config libdrm-devel libX11-devel libXext-devel libxcb-devel libxshmfence-devel libXrandr-devel libXfixes-devel libXdamage-devel libXxf86vm-devel xorg-x11-proto-devel zlib-devel libzstd-devel expat-devel >/dev/null
  cd /w/mesa-main
  if [ -f build/build.ninja ]; then
    meson setup --reconfigure build --buildtype=release -Dgallium-drivers=freedreno -Dvulkan-drivers= -Dllvm=disabled -Dplatforms=x11 -Dglx=dri -Dopengl=true -Dgles2=disabled -Degl=disabled -Dgbm=disabled
  else
    rm -rf build
    meson setup build --buildtype=release -Dgallium-drivers=freedreno -Dvulkan-drivers= -Dllvm=disabled -Dplatforms=x11 -Dglx=dri -Dopengl=true -Dgles2=disabled -Degl=disabled -Dgbm=disabled
  fi
  ninja -C build
  LIB=$(find build -name "libgallium*.so*" -type f -size +5M | head -1)
  echo "mesa-main-build: built $LIB"
  cp -f "$LIB" /w/out/libgallium-26.3.1.so
  patchelf --set-soname libgallium-26.3.1.so /w/out/libgallium-26.3.1.so
  echo -n "mesa-main-build: soname -> "; patchelf --print-soname /w/out/libgallium-26.3.1.so
  ls -la /w/out/'
cp -f "$WORK/out/$SONAME" "$FIX/$SONAME"
echo "mesa-main-build: installed $FIX/$SONAME"
ls -la "$FIX" | tr -s ' ' | cut -d' ' -f5,9
