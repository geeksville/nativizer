# Gungnir — inventory and analysis

Reference clone: `turnip-ai/gungnir/` (github.com/portaps/Gungnir, tag `v0.03-Alpha`,
release commit `8de90c7`, MIT). This file records what it actually is so the plan
in `../PLAN.md` is grounded in the source, not the marketing README.

## 1. What it is

A **custom Mesa Turnip (Vulkan) driver** for Qualcomm **Adreno 830** (Snapdragon 8
Elite, id `0x44050000`), packaged for **Android** via **AdrenoTools** (the emulator
loads the `.so` inside its own sandbox — no root, no system modification). It is
*not* a new driver: it is a **patch series on top of upstream Mesa**, tuned for
high-draw-count workloads (Switch / Switch 2 emulation, e.g. the Asterwake emulator).

| Fact | Value |
| --- | --- |
| Mesa base commit | `cad5ef5553b83009f6e5c805011b653bd72a46db` (`MESA_BASE_COMMIT`) |
| Mesa version at base | 27.0.0-devel |
| Vulkan version | 1.4.370 |
| Patch | `patches/0001-gungnir-0.03-alpha-adreno-830.patch` (3248 lines, 30 files) |
| Build system | meson + ninja, **Android NDK r29**, API 35, minApi 30 |
| KMD | **KGSL** (`-Dfreedreno-kmds=kgsl`) |
| Packaging | AdrenoTools zip: `libvulkan_freedreno.so` + `meta.json` |
| License | MIT (upstream Mesa is MIT/Expat) |
| CI | `.github/workflows/build.yml` (ubuntu-latest, NDK r29, zips a release) |

## 2. What the patch contains (by area)

30 files. Split by whether a Linux/glibc build even compiles them:

### Portable (21 files — built on every platform, this is the real value)

- `src/freedreno/vulkan/tu_autotune.cc`  — new **HYBRID** algorithm (12 hunks)
- `src/freedreno/vulkan/tu_cmd_buffer.cc` — feeds `rp_state` to the hybrid heuristic (10 hunks)
- `src/freedreno/vulkan/tu_cmd_buffer.h`, `tu_device.cc`, `tu_image.cc`,
  `tu_lrz.cc`, `tu_pipeline.cc`, `tu_query_pool.cc`, `tu_queue.h`, `tu_shader.cc`,
  `tu_clear_blit.cc`, `tu_knl.h`
- `src/freedreno/common/freedreno_devices.py` (33 hunks), `freedreno_dev_info.h`
- `src/freedreno/ir3/ir3_spill.c`, `ir3_nir.c`, `ir3_nir.h`, `ir3_lower_subgroups.c`
- `src/compiler/nir/nir_lower_explicit_io.c`
- `src/vulkan/runtime/vk_pipeline_cache.c`, `vk_physical_device.h`

### Build (1 file)

- `meson.build` — drops `-Werror=gnu-empty-initializer` (portability; harmless)

### Android-only (8 files — meson-gated off on Linux/msm, cannot break a Linux build)

- `src/freedreno/vulkan/tu_knl_kgsl.cc` (28 hunks — the biggest single file)
- `src/util/u_gralloc/*` (7 files: `u_gralloc.c`, `_fallback.c`, `_internal.h`,
  `u_gralloc.h`, `meson.build`, and **new** `u_gralloc_aimapper.c` — the only
  `new file mode` in the patch)
- `src/vulkan/runtime/vk_android.c`
- `include/android_stub/cutils/native_handle.h`

Gate proof (in `artifacts/mesa`): `src/freedreno/vulkan/meson.build:132` adds
`tu_knl_kgsl.cc` only for the KGSL build; line 137 adds `tu_knl_drm_msm.cc` +
`tu_knl_drm.cc` for **msm**. `src/util/u_gralloc/meson.build` gates on
`dep_android` / `dep_android_ui` / `dep_android_mapper4`. So the Android-only
files are simply not compiled on Armada.

## 3. The optimizations (what we actually want)

Grouped by what they change:

1. **A8xx zero-overhead HYBRID autotuner** (new default; env `TU_AUTOTUNE_ALGO=
   hybrid|prefer_sysmem|prefer_gmem|bandwidth|profiled|profiled_imm`). A
   *heuristic* (no GPU profiling BOs, no `ZPASS_DONE`, no `CACHE_FLUSH_TS`) that
   chooses GMEM (tile memory / on-chip SRAM) vs SYSMEM (system memory) per render
   pass:
   - multi-tile **occlusion-queried** passes → SYSMEM, so A8xx's `WFI +
     CP_BARRIER(1)` runs **once** per query instead of `N_TILES` times (claimed 2×–6×);
   - multi-tile **vertex-heavy (≥32 draws)** and split `LOAD+STORE` → SYSMEM
     (A830 has concurrent binning off, so multi-tile GMEM doubles VS work or
     serializes HW binning);
   - small CCU-resident passes **≤1.5 MB** → SYSMEM;
   - **1-tile fresh cleared passes 1.5–12 MB** → GMEM (fits A830's 12 MB on-chip SRAM);
   - profiling paths **lock** after resolving so they stop emitting fences
     (atomic `locked`; skip BO alloc once locked).
2. **Hang-safe occlusion queries by default** — `TU_OQ_NO_WFI` defaults **false**,
   keeping `emit_counter_barrier<CHIP>` (WFI + `A8XX CP_BARRIER(1)`). Skipping it
   under a few thousand queries/frame + conditional rendering caused **2 s KGSL
   GPU hangs / `VK_ERROR_DEVICE_LOST`**.
3. **A8xx device info** — `cs_shared_mem_size` 32 K→**64 K** (applied to ~30 GPU
   entries in the `add_gpus` list, so not A830-only — scope any regression triage
   to it) and `cube_coord_hang_quirk = True` on `a8xx_base` (a cube-map
   direction with no face projection — NaN/zero — could hang the GPU).
4. **Asterwake patches ported to Mesa 27** — `pcache-ref` (`AWPC`) pipeline-cache
   referencing, anonymous-page `ZONE_MOVABLE` BO import (`DM_VK_IMG_ANON`) + 1 MiB
   pipeline suballocator, shader-memory + compute-state IB dedup,
   `TU_ENABLE_GPL=1` + quickcap (`IR3_OPT_MAX_ITERS=2`).
5. **A830 stability** — LRZ preservation across FS side-effects & sparse dynamic
   attachments; deferred CCU invalidates on compute dispatch; mutable UBWC
   (`E5B9G9R9` / missing `fmt_list`) + `ubwc_coherency_quirk`.
6. **Build/cache** — cross-compiled `-O3` + ThinLTO `-march=armv8.4-a+crc+lse+
   dotprod+fp16 -fno-plt --gc-sections`; deterministic `tu-build-id` hashed only
   over shader/compiler/device files so non-shader updates keep the on-device
   Vulkan pipeline cache.

## 4. App-level env (Asterwake) — *not* driver knobs

`configs/asterwake_odin3_env.txt` is a set of `DM_*` variables consumed by the
**Asterwake emulator**, not by Turnip (`DM_VK_MESH_EMU_SOA`, `DM_VK_UB_JOIN`,
`DM_VK_IMG_SAMP_MEMO`, …). It is evidence that Gungnir is tuned for a
high-occlusion, high-draw emulator workload — a different profile from nativizer's
Java/LWJGL games. Keep it as a hint for which Turnip paths matter; do not copy it
into Armada.

## 5. Why it can't be used as-is on Armada

`armada_turnip.py:is_arm64_glibc()` deliberately rejects anything that is not an
**ELF64 / AArch64 / links `libc.so.6`** — its comment: *"An Android build ships
under the same file name and would leave a game with no driver."* Gungnir's `.so`
is an **Android/bionic, KGSL** build (`-Dplatforms=android -Dandroid-stub=true
-Dfreedreno-kmds=kgsl`), so it is unusable on Armada's **glibc / msm / X11+Wayland**
stack. It must be **rebuilt from source for Linux** — see
`03-feasibility-android-to-linux.md`.

