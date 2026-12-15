#!/bin/bash
# Build Mesa 26.3.1 (freedreno only) for aarch64 with the hash_table_search
# NULL-table guard and install it as ~/mesa-fix/libgallium-26.3.1.so, ready to be
# injected per-process with LD_LIBRARY_PATH.
#
# Runs on the device: the builder image is Armada's pinned Fedora container
# (packages/toolchain.env), the source is the exact tarball Armada's packaging
# uses (packages/mesa/BASE.env), and the object tree lives in ~/mesa-build so a
# stopped run resumes.
#
#   tools/mesa-fix-build.sh              # full: extract, patch, configure, build
#   SKIP_CONFIGURE=1 tools/mesa-fix-build.sh
set -euo pipefail

WORK=${MESA_WORK:-$HOME/mesa-build}
FIX=${MESA_FIX:-$HOME/mesa-fix}
SRC=$WORK/mesa-26.3.1
TARBALL=${MESA_TARBALL:-$WORK/mesa-26.3.1.tar.xz}
SONAME=${GALLIUM_SONAME:-libgallium-26.3.1.so}
# The pinned builder image from packages/toolchain.env is a trimmed base (no
# python3), which Mesa's meson cannot use; use a stock fedora image of the same
# generation for this local, test-only build.
BUILDER=${BUILDER_IMAGE:-fedora:44}
GUARD=$HOME/nativizer/mesa-hash-guard.py

mkdir -p "$WORK" "$FIX"
[[ -f "$TARBALL" ]] || { echo "mesa-fix-build: missing $TARBALL" >&2; exit 2; }
[[ -d "$SRC" ]] || tar -xf "$TARBALL" -C "$WORK"
python3 "$GUARD" "$SRC/src/util/hash_table.c"
grep -n -B2 -A2 'if (!ht->table)' "$SRC/src/util/hash_table.c" | head -8

podman run --rm --platform linux/aarch64 \
    --volume "$WORK:/w:Z" \
    --workdir /w "$BUILDER" bash -c 'set -euo pipefail
        dnf -y install python3 python3-packaging python3-setuptools python3-mako python3-yaml python3-ply bison byacc flex >/dev/null 2>&1 || true
        python3 -V
        dnf -y --setopt=install_weak_deps=False install \
            python3 meson ninja-build gcc gcc-c++ python3-mako python3-yaml python3-ply pkgconf-pkg-config patchelf \
            libdrm-devel libX11-devel libXext-devel libxcb-devel libxshmfence-devel libXrandr-devel \
            libXfixes-devel libXdamage-devel libXxf86vm-devel xorg-x11-proto-devel \
            wayland-devel wayland-protocols-devel libxkbcommon-devel \
            zlib-devel libzstd-devel expat-devel >/dev/null
        cd /w/mesa-26.3.1
        if [[ -f build/build.ninja ]]; then
            meson setup --reconfigure build --buildtype=release \
                -Dgallium-drivers=freedreno -Dvulkan-drivers= -Dllvm=disabled \
                -Dplatforms=x11 -Dglx=dri -Dopengl=true -Dgles2=disabled -Degl=disabled -Dgbm=disabled
        else
            meson setup build --buildtype=release \
                -Dgallium-drivers=freedreno -Dvulkan-drivers= -Dllvm=disabled \
                -Dplatforms=x11 -Dglx=dri -Dopengl=true -Dgles2=disabled -Degl=disabled -Dgbm=disabled
        fi
        T=$(ninja -C build -t targets all 2>/dev/null | grep -oE "^src/gallium/libgallium[^:]*\.so[^:]*" | head -1 || true)
        echo "mesa-fix-build: ninja target=${T:-<full build>}"
        if [[ -n "$T" ]]; then ninja -C build "$T"; else ninja -C build; fi
        ls -la build/src/gallium/libgallium*.so* || true'

LIB=$(find "$WORK/mesa-26.3.1/build" -name "libgallium*.so*" -type f | head -1)
[[ -n "$LIB" ]] || { echo "mesa-fix-build: no built libgallium found" >&2; exit 1; }
cp -f "$LIB" "$FIX/$SONAME"
podman run --rm --platform linux/aarch64 --volume "$FIX:/f:Z" "$BUILDER" \
    bash -c "patchelf --set-soname $SONAME /f/$SONAME && patchelf --print-soname /f/$SONAME"
echo "mesa-fix-build: installed $FIX/$SONAME"
ls -la "$FIX" | tr -s ' ' | cut -d' ' -f5,9
echo "mesa-fix-build: next -> launch with LD_LIBRARY_PATH=$FIX first"
