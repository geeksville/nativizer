#!/bin/bash
# Build a *pristine*, symbolised libgallium-26.3.1.so with the same recipe and
# ISA flags as Armada's package, so the offsets in a core dump of the retail
# /usr/lib64/libgallium-26.3.1.so can be given function names.
#
# Runs on the device (podman + a Fedora aarch64 container). Nothing is patched:
# this is the unmodified upstream source, and Armada's Mesa patches touch
# turnip / A7xx Vulkan, not the freedreno gallium code that crashes.
# Acceptance test: the 64-byte windows at the crash offsets must be identical
# between this build and the library the game actually mapped.
#
#   tools/mesa-sym-build.sh     -> ~/mesa-sym/symbolised-libgallium-26.3.1.so
#                                  ~/mesa-sym/symbolised-libgallium.nm
set -euo pipefail
WORK=${MESA_SYM_WORK:-$HOME/mesa-sym}
TARBALL=${MESA_TARBALL:-$HOME/mesa-build/mesa-26.3.1.tar.xz}
BUILDER=${BUILDER_IMAGE:-fedora:44}
MARCH=${ARMADA_MARCH:-"-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78"}
mkdir -p "$WORK"
[ -f "$TARBALL" ] || { echo "mesa-sym-build: missing $TARBALL" >&2; exit 2; }
[ -d "$WORK/mesa-26.3.1" ] || tar -xf "$TARBALL" -C "$WORK"
podman run --rm -v "$WORK:/w:Z" -w /w "$BUILDER" bash -c "
  set -euo pipefail
  dnf -y install python3 python3-mako python3-yaml python3-ply python3-packaging python3-setuptools bison byacc flex >/dev/null 2>&1 || true
  dnf -y --setopt=install_weak_deps=False install python3 meson ninja-build gcc gcc-c++ python3-mako python3-yaml python3-ply pkgconf-pkg-config libdrm-devel libX11-devel libXext-devel libxcb-devel libxshmfence-devel libXrandr-devel libXfixes-devel libXdamage-devel libXxf86vm-devel xorg-x11-proto-devel wayland-devel wayland-protocols-devel libxkbcommon-devel zlib-devel libzstd-devel expat-devel >/dev/null
  cd /w/mesa-26.3.1
  if [ ! -f build/build.ninja ]; then
    meson setup build --buildtype=release \
      -Dgallium-drivers=freedreno -Dvulkan-drivers= -Dllvm=disabled \
      -Dplatforms=x11 -Dglx=dri -Dopengl=true -Dgles2=disabled -Degl=disabled -Dgbm=disabled \
      -Dc_args='$MARCH' -Dcpp_args='$MARCH'
  fi
  T=\$(ninja -C build -t targets all 2>/dev/null | grep -oE '^src/gallium/libgallium[^:]*\.so[^:]*' | head -1 || true)
  echo \"mesa-sym-build: target=\${T:-<full build>}\"
  if [ -n \"\$T\" ]; then ninja -C build \"\$T\"; else ninja -C build; fi
  LIB=\$(find build -name 'libgallium-*.so*' -type f -size +1M | head -1)
  case \"\$(head -c4 \"\$LIB\" | od -An -tx1 | tr -d ' ')\" in 7f454c46) : ;; *) echo \"mesa-sym-build: \$LIB is not an ELF\" >&2; exit 4 ;; esac
  cp -f \"\$LIB\" /w/symbolised-libgallium-26.3.1.so
  nm -n --defined-only /w/symbolised-libgallium-26.3.1.so > /w/symbolised-libgallium.nm
"
ls -la "$WORK/symbolised-libgallium-26.3.1.so"
echo "mesa-sym-build: $(wc -l < "$WORK/symbolised-libgallium.nm") symbols in symbolised-libgallium.nm"
