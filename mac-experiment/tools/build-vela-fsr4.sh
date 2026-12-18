#!/usr/bin/env bash
# Builds Vela's FSR 4 provider for aarch64 as libvela_fsr4.so — the library Machlator's MetalFX temporal
# scaler loads (runtime/graphics/vela/vela_fsr4.hpp, upstream PR #71, kImplVela4).
#
#   ./build-vela-fsr4.sh                     # fetch the pinned Vela commit, build, print the result
#   ./build-vela-fsr4.sh --install           # ... and stage it on $MAC_HOST for Machlator to find
#   ./build-vela-fsr4.sh --vela-commit SHA   # another Vela commit (or VELA_COMMIT=…)
#
# Why this exists instead of using Vela's own build:
#   Vela's plugin ships the fsr4vk provider as a *Windows* DLL (assets/sgsr3/amd_fidelityfx_upscaler_vk.dll,
#   built by provider/build.sh -> build/dll_build_prv.sh with MinGW) and its Linux FSR 4 path is the NPU
#   *Vulkan layer* (assets/npu/libVkLayer_VELA_npu.so + fsr4npud), not a dlopen'd FFX provider. Machlator is the
#   Vulkan implementor, so it hosts the provider itself and looks for a native aarch64 libvela_fsr4.so:
#   MLR_VELA_FSR4_LIB, else <machlator dir>/libvela_fsr4.so, else ~/homebrew/plugins/upscale/assets/linux/.
#   This script builds that library from Vela's provider/ sources (which vendor fsr4vk @391f62b + Vela's overlay).
#
# Two deliberate differences from the Windows build (build/dll_build_prv.sh):
#   * no FSR4_EMBEDDED_ASSETS: native/embedded-assets.hpp includes <windows.h> and reads the bundle out of the PE
#     resource table (FindResourceW/LoadResource), so embedding cannot compile on Linux. Without it the provider
#     reads its shaders/models from the directory named by FSR4_VK_ASSET_ROOT, which Machlator sets itself from
#     <lib dir>/vela-fsr4-assets — so the fsr411 bundle is staged as a sidecar (see --install).
#   * a version script keeps the export table to the five FFX entry points. -static-libstdc++ would otherwise
#     export the C++ runtime's __cxa_* symbols, which could interpose on Machlator's own (libc++) C++ runtime.
#
# Licences: the provider is GPL-3.0 (Vela) over fsr4vk (GPLv3, github.com/dvj5411/fsr4vk); the FSR 4.1.1 shader
# and model bundles it loads are AMD's (MIT). See Vela's LICENSING.md / THIRD_PARTY_NOTICES.md and
# assets/licenses/fsr4vk/ in the installed plugin. The built library is git-ignored (artifacts/); redistribute it
# with those notices. Inputs pinned: the Vela commit, Vulkan-Headers v1.4.367 (commit-checked), GCC 13.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
exp=$(cd "$here/.." && pwd)
artifacts=$exp/artifacts/vela-fsr4
docker=${DOCKER:-docker}
host=${MAC_HOST:-odin3}

VELA_REPO=${VELA_REPO:-https://github.com/zrprod9-cmyk/vela.git}
# v0.31.0 (2026-12-18): provider/ = fsr4vk @391f62b + Vela's overlay/ and vela_assets/fsr411.
VELA_COMMIT=${VELA_COMMIT:-0c5ac9461f0311f99dd48163baf0925c8ce69917}
install=0
while [ $# -gt 0 ]; do
  case $1 in
    --install) install=1; shift ;;
    --vela-commit) VELA_COMMIT=${2:?--vela-commit needs a sha}; shift 2 ;;
    -h|--help) sed -n '2,26p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "build-vela-fsr4.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done
short=$(printf %s "$VELA_COMMIT" | cut -c1-7)
src=$exp/artifacts/vela-src/$short
out=$artifacts/$short
mkdir -p "$out"

# --- provider sources at the pinned commit (sparse: only provider/) -------------------------------------------
if [ ! -d "$src/provider" ]; then
  echo "build-vela-fsr4.sh: fetching Vela $short into artifacts/vela-src/$short"
  rm -rf "$src"
  git clone --filter=blob:none --sparse -q "$VELA_REPO" "$src" || { echo "clone failed" >&2; exit 1; }
  git -C "$src" sparse-checkout set provider >/dev/null
fi
git -C "$src" fetch -q origin "$VELA_COMMIT" 2>/dev/null
if ! git -C "$src" cat-file -e "$VELA_COMMIT^{commit}" 2>/dev/null; then
  echo "build-vela-fsr4.sh: $VELA_COMMIT is not in $VELA_REPO" >&2; exit 1
fi
git -C "$src" -c advice.detachedHead=false checkout -q "$VELA_COMMIT"
echo "build-vela-fsr4.sh: Vela $short ($(git -C "$src" log -1 --format=%cI))"

# --- the FFX-only export list ---------------------------------------------------------------------------------
cat > "$out/libvela_fsr4.map" <<'MAP'
{
  global:
    ffxCreateContext;
    ffxDestroyContext;
    ffxDispatch;
    ffxQuery;
    ffxConfigure;
  local:
    *;
};
MAP

# --- build in Vela's own base image (ubuntu:24.04), cross-compiled to aarch64 ----------------------------------
cat > "$out/build-in-container.sh" <<'INNER'
#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
VKH_TAG=v1.4.367
VKH_COMMIT=9fbc2a782ee3f8a4db64e7d991e23da75e893f44
dpkg --add-architecture arm64
sed -i 's|^URIs: http://archive.ubuntu.com/ubuntu/|URIs: http://archive.ubuntu.com/ubuntu/\nArchitectures: amd64|; s|^URIs: http://security.ubuntu.com/ubuntu/|URIs: http://security.ubuntu.com/ubuntu/\nArchitectures: amd64|' /etc/apt/sources.list.d/ubuntu.sources
cat >> /etc/apt/sources.list.d/ubuntu.sources <<'X'

Types: deb
URIs: http://ports.ubuntu.com/ubuntu-ports/
Suites: noble noble-updates
Components: main universe
Architectures: arm64
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
X
apt-get update -qq -o Acquire::ForceIPv4=true >/dev/null
apt-get install -y -qq -o Acquire::ForceIPv4=true g++-aarch64-linux-gnu gcc-aarch64-linux-gnu libvulkan-dev:arm64 git python3 >/dev/null
aarch64-linux-gnu-g++ --version | head -1
git -c advice.detachedHead=false clone -q --depth 1 --branch "$VKH_TAG" https://github.com/KhronosGroup/Vulkan-Headers.git /tmp/vkh
[ "$(git -C /tmp/vkh rev-parse HEAD)" = "$VKH_COMMIT" ] || { echo "Vulkan-Headers $VKH_TAG is not $VKH_COMMIT"; exit 1; }
grep -m1 'VK_HEADER_VERSION ' /tmp/vkh/include/vulkan/vulkan_core.h

# Assemble exactly as the Windows build does: Vela's overlay over the vendored fsr4vk.
cp -r /src /w
cd /w
cp /ov/* /w/native/                                        # overlay/ov: Vela's changed provider files
cp /ov2/fsr412lite-blobs.hpp /ov2/fsr412lite-context.hpp /ov2/vela_npu_abi.h /ov2/vela_npu_ext.h \
   /ov2/vela_fg_abi.h /ov2/vela_vk_pipe_cache.h /gen/fsr412lite-npu-spv.hpp /gen/fsr4fu-spv.hpp \
   /gen/fsr4sr4-spv.hpp /w/native/                         # overlay/ov2 + overlay/gen
cp /ov2/provider/ffx_vk_provider.cpp /w/provider/ffx_vk_provider.cpp
find . -path ./.git -prune -o -type f \( -name '*.sh' -o -name '*.py' \) -print0 | xargs -0 sed -i 's/\r$//'

aarch64-linux-gnu-g++ -std=c++20 -O2 -shared -fPIC -ffunction-sections -fdata-sections -Wl,--gc-sections \
    -Wall -Wextra -Wno-missing-field-initializers \
    -I/tmp/vkh/include -Iamd-fidelityfx-sdk/Kits/FidelityFX/api/include \
    provider/ffx_vk_provider.cpp \
    -lvulkan -ldl -lpthread -static-libstdc++ -static-libgcc \
    -Wl,--version-script=/out/libvela_fsr4.map \
    -o /out/libvela_fsr4.so
aarch64-linux-gnu-strip --strip-unneeded /out/libvela_fsr4.so
echo -n 'exported ffx entry points: '
aarch64-linux-gnu-readelf --dyn-syms /out/libvela_fsr4.so | grep -c 'FUNC.*DEFAULT.*ffx'
echo -n 'exported symbols other than ffx: '
aarch64-linux-gnu-readelf --dyn-syms /out/libvela_fsr4.so | awk '$4=="FUNC" && $7!="UND" && $8 !~ /^ffx/' | wc -l
aarch64-linux-gnu-readelf -d /out/libvela_fsr4.so | grep NEEDED
INNER
chmod +x "$out/build-in-container.sh"

echo "build-vela-fsr4.sh: building in ubuntu:24.04 (needs network; ~2 min)"
$docker run --rm \
  -v "$src/provider/fsr4vk:/src:ro,Z" -v "$src/provider/overlay/ov:/ov:ro,Z" \
  -v "$src/provider/overlay/ov2:/ov2:ro,Z" -v "$src/provider/overlay/gen:/gen:ro,Z" \
  -v "$out:/out:Z" \
  ubuntu:24.04 bash /out/build-in-container.sh || { echo "build failed" >&2; exit 1; }
[ -f "$out/libvela_fsr4.so" ] || { echo "build-vela-fsr4.sh: no libvela_fsr4.so produced" >&2; exit 1; }
echo "build-vela-fsr4.sh: $out/libvela_fsr4.so ($(du -h "$out/libvela_fsr4.so" | cut -f1))"

# --- stage on the device, in the layout Machlator looks for ---------------------------------------------------
if [ "$install" = 1 ]; then
  # Vela's own dir for it: <lib dir>/libvela_fsr4.so + <lib dir>/vela-fsr4-assets/fsr411/{general,colors}.
  # Machlator sets FSR4_VK_ASSET_ROOT to that dir itself once it finds it (vela_fsr4.hpp).
  # rsync does not expand $HOME on the far side: ask the device once, then use absolute paths.
  rhome=$(ssh -o BatchMode=yes "$host" 'printf %s "$HOME"') || { echo "cannot reach $host" >&2; exit 1; }
  [ -n "$rhome" ] || { echo "build-vela-fsr4.sh: cannot reach $host" >&2; exit 1; }
  dst=$rhome/homebrew/plugins/upscale/assets/linux
  ssh -o BatchMode=yes "$host" "mkdir -p '$dst/vela-fsr4-assets'" || exit 1
  rsync -a "$out/libvela_fsr4.so" "$host:$dst/" || exit 1
  rsync -a "$src/provider/vela_assets/fsr411" "$host:$dst/vela-fsr4-assets/" || exit 1
  echo "build-vela-fsr4.sh: staged on $host:$dst (lib + vela-fsr4-assets/fsr411, $(du -sh "$src/provider/vela_assets/fsr411" | cut -f1))"
  echo "                   launch option: MLR_VELA_FSR4=1 %command%  (+ VELA_NPU=1 to run the network on the NPU)"
fi

