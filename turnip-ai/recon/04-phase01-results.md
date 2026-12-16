# Phase 0 & 1 results (2026-12-15)

Executed on the AYN Odin 3 (`armada@odin3`) via SSH. Build log archived at
`artifacts/turnip-ai/build-gungnir-linux.log` (git-ignored).

## Phase 0 — device + baseline facts

| Fact | Value |
| --- | --- |
| Device | AYN Odin 3, `armada@odin3`, Armada **20261214.f3f57ca**, kernel **7.2.6**, 8 CPUs, 14 GB RAM (89 GB free on `/var/home`) |
| GPU | **Adreno 830**, `deviceID 0x44050000`, vendorID `0x5143` |
| Kernel DRM driver | **`msm_dpu`** (`/dev/dri/card1`, `/dev/dri/renderD128`) — msm, not kgsl |
| Vulkan **loader** (instance) | 1.4.341 |
| **System `stable` driver** | Mesa **26.3.1**, `driverName="turnip Mesa driver"`, `driverInfo="Mesa 26.3.1"`, apiVersion 1.4.363, Turnip `libvulkan_freedreno.so` = 15,345,280 B |
| Mesa RPMs | `mesa-{filesystem,dri-drivers,libgbm,libEGL,libGL,vulkan-drivers}-26.3.1-1.fc44.armada.aarch64` |
| Instances/layers | gamescope WSI, MangoHud, Steam overlay/fossilize (arm64/64/32), Vela NPU; `VK_LUNARG_direct_driver_loading`, Wayland/XCB/Xlib surfaces |
| GPU1 | **llvmpipe** (Mesa 26.3.1, LLVM 22.1.8) — software fallback present |
| Pre-existing **user driver** | `~/.local/share/armada/turnip/armada-turnip/` = **vanilla Mesa 27.0.0-devel** (glibc, commit `3cab3758`, 10,080,880 B, not stripped). Contains the stock autotune algos (`bandwidth`/`prefer_gmem`/`prefer_sysmem`/`profiled_imm`) but **no `hybrid`** ⇒ a ready-made **`baseline`** control, unrelated to Gungnir |
| Tooling | podman 5.8.11, git 2.56.1, python3 3.14.10; **no `patch`/`file` on the host** (bootc) — so build steps run in the container |

Takeaways that shaped the build: host is **msm + glibc + X11/Wayland**, so the
driver must be built `-Dfreedreno-kmds=msm -Dplatforms=x11,wayland` (confirmed);
a **Mesa 27-devel glibc Turnip already runs here** (the `armada-turnip` user
driver), which de-risks the whole approach.

## Phase 1 — build a glibc/msm Turnip from Gungnir's hunks

Script: `turnip-ai/scripts/build-gungnir-linux.sh` (device-side). Sequence that
worked (after four iterations fixing host/builder gaps): fetch Mesa tarball at the
Gungnir base commit on the host, then **inside Armada's pinned Fedora builder**:
`dnf` deps → extract → `patch -p1` Gungnir's patch → `meson` → `ninja`.

Builder deps that had to be added to a minimal `fedora` image (each was a real
failure, now baked into the script):

- `patch` (not on the host), `glslang` (provides `glslangValidator`, needed because
  `with_freedreno_vk ⇒ with_bvh`), `python3-packaging` + `python3-setuptools`
  (Fedora 3.14 has no `distutils`), and `file`/`binutils` (verification) — plus the
  X11/Wayland dev headers the `platforms=x11,wayland` build needs.
- Patching is idempotent via a `.turnip-ai-patched` sentinel (a bare re-run of
  `patch --forward` on an already-patched tree exits non-zero and would abort).

### Result

```
~/turnip-ai/out/gungnir/
├── aarch64/libvulkan_freedreno.so   11,167,544 B  sha256 bb9da89198d6377b4f827b6fc2ea11e4a9b2cc6173823a861d8f3e9af1ef18ac
├── icd.aarch64.json                 api_version 1.4.370
├── flatpak.aarch64.json             (library_path rewritten for the GL.host mount)
├── meta.json                        Mesa 27.0.0-devel, commit cad5ef5, glibc
└── variant.json                     label "Gungnir (0.03 port)"
```

- **glibc/aarch64** ✅ — `NEEDED`: `libc.so.6 libm.so.6 libgcc_s.so.1
  libstdc++.so.6 libdrm.so.2 libxcb*.so libwayland-client.so.0 libX11-xcb.so.1
  libxshmfence.so.1 libz.so.1 libzstd.so.1 libexpat.so.1`; `SONAME
  libvulkan_freedreno.so`. Passes Armada's `is_arm64_glibc` gate.
- Gungnir's portable hunks applied; `tu_autotune.cc` has 13 `hybrid` refs.

### Load test (proves the artifact runs on the GPU)

`VK_DRIVER_FILES=<manifest → our .so> vulkaninfo --summary`:

```
GPU0:
    apiVersion   = 1.4.370
    driverVersion= 26.99.99
    deviceName   = Turnip Adreno (TM) 830
    driverID     = DRIVER_ID_MESA_TURNIP
    driverInfo   = Mesa 27.0.0-devel
```

The binary contains **12 `hybrid`** occurrences (Gungnir's HYBRID autotuner) and
the **`TU_OQ_NO_WFI`** knob — i.e. Gungnir's occlusion-query default is in. The
system `stable` driver has neither.

## Status vs. the plan

- **Phase 0 — done** (facts above).
- **Phase 1 — done** (driver builds, is glibc/msm, and loads on the Adreno 830).
- **Phase 2** (install as `user:gungnir`, select per game) and **Phase 3** (smoke
  soak) are next; the load test above already satisfies most of Phase 3's first
  bullet.

## Next actions

1. Install via `turnip-ai/scripts/install-armada-driver.sh` → appears as
   `user:gungnir`; select per game (`per-game-driver.sh <appid> user:gungnir`).
2. Phase 3: render a native-Vulkan title **and** a zink/OpenGL title; hang soak
   with/without `TU_OQ_NO_WFI=1`.
3. Phase 4: A/B `stable` (26.3.1) vs `user:armada-turnip` (vanilla 27) vs
   `user:gungnir` (27 + Gungnir) on real games.

## Notes / gotchas

- The host has no `patch`/`file`; keep build logic inside the container.
- `podman run --rm` re-installs dnf deps each run; a persistent
  `/var/cache/libdnf5` mount would speed iteration (dnf5 moved the cache path).
- The first Mesa build took ~6–8 min on 8 cores; re-runs are incremental.
