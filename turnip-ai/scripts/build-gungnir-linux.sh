#!/usr/bin/env bash
# Build a glibc/aarch64/msm Mesa Turnip driver from Gungnir's portable hunks and
# lay it out as an Armada *user driver* folder, ready to be picked per game.
#
# Runs ON THE DEVICE. The host only needs podman + a way to fetch the tarball;
# everything else (dnf deps, extract, patch, meson, ninja) happens inside
# Armada's pinned Fedora builder, which has `patch`.
#
#   turnip-ai/scripts/build-gungnir-linux.sh                 # -> ~/turnip-ai/out/gungnir
#   GUNGNIR_PATCH=/path/0001-*.patch  ...                    # use a local patch
#   MESA_URL=<tarball> ./build-gungnir-linux.sh              # override the source
#   WITH_ARMADA_PATCHES=/path/to/mesa/patches ./build-...sh  # also apply Armada's series
#
# Output: $OUT/<name>/{aarch64/libvulkan_freedreno.so, icd.aarch64.json,
#                       flatpak.aarch64.json, meta.json, variant.json}
# Next: turnip-ai/scripts/install-armada-driver.sh  (copies it to ~/.local/...)
set -euo pipefail

WORK=${WORK:-$HOME/turnip-ai}
OUT=${OUT:-$WORK/out}
MESA_BASE_COMMIT=${MESA_BASE_COMMIT:-cad5ef5553b83009f6e5c805011b653bd72a46db}
MESA_URL=${MESA_URL:-https://gitlab.freedesktop.org/mesa/mesa/-/archive/${MESA_BASE_COMMIT}/mesa-${MESA_BASE_COMMIT}.tar.gz}
MESA_TAR=$WORK/$(basename "$MESA_URL")
BUILDER=${BUILDER_IMAGE:-registry.fedoraproject.org/fedora@sha256:0c6072366ebf8ea1c8c0f3a118aad3e9a9247d3065d499e54d62968f69351966}
# Armada's baseline tuning; SM8550 lacks bf16 and SM8750/Oryon lacks SVE.
ARMADA_MARCH=${ARMADA_MARCH:--march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78}
DRIVER_NAME=${DRIVER_NAME:-gungnir}
GUNGNIR_REPO=${GUNGNIR_REPO:-https://github.com/portaps/Gungnir.git}

command -v podman >/dev/null || { echo "build-gungnir-linux: podman is required" >&2; exit 2; }
mkdir -p "$WORK" "$OUT"

# 1. Gungnir patch (the portable hunks).
PATCH=${GUNGNIR_PATCH:-}
if [[ -z "$PATCH" ]]; then
    [[ -d "$WORK/gungnir-src/.git" ]] || git clone --depth 1 "$GUNGNIR_REPO" "$WORK/gungnir-src"
    PATCH=$(find "$WORK/gungnir-src/patches" -name '*.patch' | sort | head -1)
fi
[[ -f "$PATCH" ]] || { echo "build-gungnir-linux: no Gungnir patch found" >&2; exit 2; }
PATCH_REL=${PATCH#"$WORK"/}   # path as seen inside the container (/w)
echo "build-gungnir-linux: Gungnir patch = $PATCH"

# 2. Fetch the Mesa tarball (host needs only python3/curl).
[[ -f "$MESA_TAR" ]] || {
    echo "build-gungnir-linux: downloading $MESA_URL"
    python3 -c 'import sys,urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' \
        "$MESA_URL" "$MESA_TAR"
}

# 3. Extract + patch + build inside the builder; $WORK is mounted at /w.
mkdir -p "$WORK/.dnf-cache" "$WORK/.dnf-lib"
podman run --rm --platform linux/aarch64 \
    --volume "$WORK:/w:Z" --volume "$OUT:/out:Z" \
    --volume "$WORK/.dnf-cache:/var/cache/dnf:Z" --volume "$WORK/.dnf-lib:/var/lib/dnf:Z" \
    -e MARCH="$ARMADA_MARCH" -e NAME="$DRIVER_NAME" -e BASE="$MESA_BASE_COMMIT" \
    -e PATCH_REL="$PATCH_REL" -e ARMADA_REL="${WITH_ARMADA_PATCHES:+${WITH_ARMADA_PATCHES#"$WORK"/}}" \
    "$BUILDER" bash -c '
    set -euo pipefail
    dnf -y --setopt=install_weak_deps=False install \
        python3 meson ninja-build gcc gcc-c++ python3-mako python3-yaml python3-ply \
        python3-packaging python3-setuptools \
        bison flex patchelf pkgconf-pkg-config zlib-devel libzstd-devel expat-devel \
        libdrm-devel patch glslang file binutils \
        libX11-devel libXext-devel libxcb-devel libxshmfence-devel libXrandr-devel \
        libXfixes-devel libXdamage-devel libXxf86vm-devel xorg-x11-proto-devel \
        wayland-devel wayland-protocols-devel libxkbcommon-devel >/dev/null
    src="/w/mesa-$BASE"
    if [ ! -d "$src/src" ]; then
        rm -rf /w/.x; mkdir -p /w/.x
        tar -xf "/w/mesa-$BASE.tar.gz" -C /w/.x
        mv /w/.x/* "$src"; rmdir /w/.x
    fi
    cd "$src"
    if [ ! -f .turnip-ai-patched ]; then
        if [ -n "${ARMADA_REL:-}" ]; then
            for p in $(ls /w/"$ARMADA_REL"/*.patch | sort); do
                echo "applying Armada patch $(basename "$p")"
                patch -p1 --forward --no-backup-if-mismatch < "$p" || true
            done
        fi
        echo "applying Gungnir patch /w/$PATCH_REL"
        patch -p1 --forward --fuzz=3 --no-backup-if-mismatch < "/w/$PATCH_REL"
        touch .turnip-ai-patched
    else
        echo "tree already patched (.turnip-ai-patched present); skipping patch"
    fi
    id=$(printf "%s" "gungnir-linux-$BASE" | sha1sum | cut -d" " -f1)
    meson setup build --buildtype=release -Db_ndebug=true -Dstrip=true \
        -Dgallium-drivers= -Dvulkan-drivers=freedreno -Dvulkan-beta=true \
        -Dfreedreno-kmds=msm -Dplatforms=x11,wayland \
        -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dopengl=false -Dllvm=disabled \
        -Ddisplay-info=disabled -Dspirv-tools=disabled -Dvideo-codecs= \
        -Dc_args="$MARCH" -Dcpp_args="$MARCH" -Dtu-build-id="$id"
    ninja -C build
    lib=build/src/freedreno/vulkan/libvulkan_freedreno.so
    icd=build/src/freedreno/vulkan/freedreno_icd.aarch64.json
    [ -f "$lib" ] || { echo "no libvulkan_freedreno.so produced" >&2; exit 1; }
    file "$lib"
    objdump -p "$lib" | grep -E "NEEDED|SONAME" || true
    objdump -p "$lib" | grep -q libc.so.6 || { echo "not a glibc build" >&2; exit 1; }
    install -D -m 0755 "$lib" "/out/$NAME/aarch64/libvulkan_freedreno.so"
    install -D -m 0644 "$icd" "/out/$NAME/icd.aarch64.json"
'

# 4. Driver-folder metadata.
name="$DRIVER_NAME"
printf '{"label": "Gungnir (0.03 port)", "version": "27.0.0-devel"}\n' >"$OUT/$name/variant.json"
printf '{"schemaVersion": 1, "name": "Gungnir (0.03 port)", "author": "turnip-ai", "packageVersion": "0.1.0", "libc": "glibc", "mesaVersion": "27.0.0-devel", "mesaCommit": "%s", "libraryName": "libvulkan_freedreno.so"}\n' \
    "$MESA_BASE_COMMIT" >"$OUT/$name/meta.json"
sed -E 's#"library_path" *: *"[^"]*"#"library_path" : "/usr/lib/aarch64-linux-gnu/GL/host/turnip/'"$name"'/aarch64/libvulkan_freedreno.so"#' \
    "$OUT/$name/icd.aarch64.json" >"$OUT/$name/flatpak.aarch64.json"

echo "build-gungnir-linux: done -> $OUT/$name"
ls -la "$OUT/$name" "$OUT/$name/aarch64"
