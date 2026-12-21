# Enshrouded (AppID `1203620`) — Can Vulkan / Turnip Optimizations Add ≥10 FPS on Odin 3?

**Date:** 2026-12-20  
**Target device:** AYN Odin 3 (Snapdragon 8 Elite / Adreno 830, 1100 MHz max GPU OPP, 15 GiB unified LPDDR5X, Armada OS, Linux `7.2.6`)  
**Evidence analyzed:**
- Saved perf-capture sessions:
  - `artifacts/perf-capture/20261220-224621-enshrouded/` (`armada-turnip` stock, `BANDWIDTH` autotune)
  - `artifacts/perf-capture/20261220-224905-enshrouded/` (`armada-turnip-hybrid`, `HYBRID` autotune)
- Currently running Enshrouded instance on `odin3` (PID `16369`, `droiddeck-proton` + FEX `fast` profile + `armada-turnip` Mesa `27.0.0-devel` `3cab3758`), including live `drm-fdinfo`, `/proc/<pid>/environ`, `/proc/<pid>/maps`, per-thread CPU, `/proc/meminfo`, `nativizer` measurement report (`~/.local/state/nativizer/measure/last-report.json`), `enshrouded.log`, and `local_settings.json`
- Armada's Turnip patch stack (`armada/packages/armada-turnip/PATCHES.md`, patches `0001`–`0034`) and our Machlator Metal→Vulkan optimization records (`doc/plans/lens-optim.md`, `doc/plans/odin3-gpu-bottleneck-plan.md`, `doc/reports/pr-lens-l2.md`)

---

## 1. Executive Answer

**Short answer: No — pure Vulkan/Turnip driver/compiler optimizations *alone* are very unlikely to add ≥10 FPS (+41–45%, cutting GPU frame time from ~41–45 ms down to ~29–31 ms) on the currently running Enshrouded instance.**

Realistic expectation from **general Vulkan/Turnip/ir3 optimizations** on Enshrouded is **+2 to +5 FPS (+8% to +22%)**, *not* +10 FPS — **unless** one of two things turns out to be true in a single `u_trace` + shader-dump profiling pass:

1. **An unexpected Turnip pathology is burning ≥8–12 ms/frame** (the two credible suspects are: **(a)** Enshrouded using Armada's compute-emulated `VK_EXT_mesh_shader` (`0020-tu-emulate-mesh-shaders.patch`) or software `VK_KHR_ray_query` — both exposed by `armada-turnip` and absent any "device does not support" log line in `enshrouded.log` — or **(b)** `robustBufferAccess` / `robustImageAccess` + LRZ disable + GMEM/sysmem mis-selection burning >10 ms/frame).
2. **You combine driver/compiler gains with the two biggest *non-driver* levers visible right now on the running instance:**
   - The game is currently running the **`High` preset** (`shadows: High`, `dynamicGi: High`, `reflections: High`, `water: High`, `fog: High`, `ssao: High`, `tessellation: High`, `pointLightShadows: High`, `fsr3: Quality` → `1280×720` upscaled to `1920×1080`, `HDR` enabled, **`7.56 GB` VRAM allocated** → **`94.3%` system RAM used, ~783 MB swapped**!).
   - **`VK_LAYER_VELA_npu` / `VK_LAYER_VELA_npusr`** (already installed on `odin3` at `~/.local/share/vulkan/implicit_layer.d/`!) or FSR 3 `Balanced`/`Performance` + `Medium`/`Performance` GI/fog/shadows easily delivers **+10 to +20 FPS** because the GPU is 100% saturated by genuine shading/GI/voxel/FSR3 work.

**Bottom line on the exact question ("analogous optimizations to what we learned with Metal/Machlator, at the Vulkan/Turnip level"):**
Most of our biggest Metal→Vulkan wins (`+53%` on Len's Island, `+26–33%` on NMS, `+15%` on Valheim) came from **removing translation overhead that Machlator itself introduced** (missing UBOs on BDA-emulated Metal constant buffers, `is_nonneg` failing on `msl_to_air` allocas, `promote_const_buffer_allocas` fixing Apple-AIR struct copies, Machlator's 300 barriers/frame, `in_flight::wait` / 3-image swapchain). **Enshrouded is a *native Vulkan 1.4* Windows engine** (`enshrouded.exe` → `winevulkan.so` → `libvulkan_freedreno.so` — **no DXVK, no VKD3D-Proton, no Machlator!**). Its SPIR-V already comes straight from Keen's shader compiler with real Vulkan UBOs/SSBOs, descriptor indexing, `VK_KHR_dynamic_rendering`, `VK_KHR_present_wait2`, and native barriers. Turnip/ir3 is already running near-bare-metal — leaving much less "translator fat" to trim.

---

## 2. What the Saved Captures & Live Instance Prove

### 2.1 Snapshot + Live Telemetry Summary

| Source | Driver | `stats.pipe` FPS | DRM flips/s | GPU busy (`fdinfo`) | GPU freq | Game CPU | Game RSS / VRAM | Sys RAM used | Temps (CPU / GPU) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |
| Saved `20261220-224621` (`selftest-wait`, 5 s) | `armada-turnip` (stock `BANDWIDTH`) | 21.0 | 22.0 | 986.4 ms/s (98.6%) | 1100 MHz (99.2%) | 4.00 / 8c | 2344 MB | — | 96.7 / 92.1 °C |
| Saved `20261220-224621` (`enshrouded-stock`, 20 s) | `armada-turnip` (stock `BANDWIDTH`) | **22.1** | **21.7** | **987.0 ms/s (98.7%)** | 1100 MHz (99.7%) | 3.90 / 8c | 2258 MB | — | 95.4 / 92.3 °C |
| Saved `20261220-224905` (`enshrouded-hybrid`, 20 s) | `armada-turnip-hybrid` (`HYBRID`) | **24.3** *(+10.2%)* | **22.1** *(+2.2%)* | **1002.2 ms/s (100.2%)** | 1100 MHz (100%) | 3.99 / 8c | 3022 MB | — | 96.1 / 91.6 °C |
| **Live running PID `16369`** (`nativizer`, 241 s steady state + 5 s live probe) | `armada-turnip` (stock `0.2.2`, `3cab3758`) | **24.45** *(p50 24.48, 40.9 ms/f)* | — | **997.4 ms/s (99.7%)** | 1100 MHz (100%) | **3.75 / 8c** *(busiest thread `keen GameServer` 64%)* | 3062 MB RSS / **8.01 GiB GPU resident** | **94.3%** *(873 MB avail, 783 MB swapped)* | 85–88 / 85–88 °C |

### 2.2 Critical Facts Discovered About Enshrouded's Live Stack

1. **Purely GPU-bound (`99.7–100.2%` GPU at `1100 MHz`):**
   - `enshrouded.exe` main thread spends only `326 ms/s` on CPU and is visibly blocked in `drm_syncobj_array_wait_timeout` (waiting on the GPU).
   - Total CPU across all 11 active threads is `3.75 / 8` cores (`keen GameServer` `643 ms/s`, six `keen Task-Default` workers `343–503 ms/s` each, `SoundMixer` `180 ms/s`). Even with CPU capped at `2.23 GHz` by `conservative` governor (`hwmax` 3.53/4.09 GHz), CPU has headroom — **FEX is NOT the bottleneck today**, though cutting GPU frame time by ≥35% (to 35+ FPS) *would* push `keen GameServer` (~64% at 24.4 FPS) near saturation unless CPU clocks ramp above 2.23 GHz.
   - `gamescope` GPU is **`0.00 ms/s`** (direct UBWC scanout on `plane-0 XB30 1920×1080 rot=8`); `mangoapp` is `0.18–0.19 ms/s`. Nothing to gain in the compositor/overlay.
2. **Native Vulkan 1.4 directly on Turnip — NO DXVK / NO VKD3D-Proton / NO Machlator:**
   - `/proc/16369/maps` maps `winevulkan.so` → `/var/home/armada/.local/share/armada/turnip/armada-turnip/libvulkan_freedreno.so` (Mesa `27.0.0-devel`, `3cab3758`, Vulkan 1.4.368) directly. Zero D3D11/D3D12 translation layer is involved; `vk_pipeline_cache.bin` is `49 MiB` of Turnip IR3 pipelines.
3. **Look at what the engine is actually rendering on `odin3` right now (`enshrouded.log` + `local_settings.json`):**
   - Because `"useDefaultRenderSettings": true` fell back to `"preset": "High"` for unrecognized device `'Turnip Adreno (TM) 830'`, Enshrouded is running **all High desktop settings**:
     - `render size: (1280, 720)` → `upscaled size: (1920, 1080)` via **FSR 3 Quality** (`antiAliasing: Fsr3`, `fsr3: Quality`), HDR10 `A2B10G10R10` (`XB30` plane).
     - Active scene features logged at line 1499:
       `OcclusionCulling, Shadows, Vfx, Fog, Bloom, Sdf, DetailScattering, Gi, GrassMovement, Ssao, DynamicHeightmap, ContactShadows2, Fsr3, StochasticScreenSpaceReflections, ManyLightsShadows, GpuBvh, SnowDisplacement, Water, BrickRenderer, FrostedGlass, WorldSdf`
     - Heavy volumetric GI probe atlases (`512×512`, `2048×2048` ×2, `4096×2048`, `1536×1536`, `512×64×16`), bilateral fog grid `(40, 23, 64)`, `2,938` VFX compute pipelines, `shadows: High`, `pointLightShadows: High`, `tessellation: High`, `voxelMeshQuality: High`.
4. **Heavy VRAM + unified-memory footprint (`8.01 GiB` GPU resident, `94.3%` system RAM):**
   - `enshrouded.log` allocates **`7.56 GiB`** of `deviceLocal` Type #0 memory (`fdinfo` reports `8,014,160 KiB` resident), leaving `MemAvailable = 873 MiB` and pushing `783 MiB` into swap (`si/so` non-zero, `audio_client_ma` order-0 page allocation failure in `dmesg` during the `224621` capture).
5. **Two major red flags in `enshrouded.log` specific to Turnip:**
   - **Red Flag A — `robustBufferAccess = enabled`, `robustImageAccess = enabled`, `nullDescriptor = enabled`** (`enshrouded.log` lines 744–746). On Turnip/ir3, enabling robustness constrains bounds-checked descriptor paths and UBO range promotion.
   - **Red Flag B — `armada-turnip` exposes compute-emulated `VK_EXT_mesh_shader` (`0020-tu-emulate-mesh-shaders.patch`) AND software `VK_KHR_ray_query` / `VK_KHR_acceleration_structure`**, and `enshrouded.exe` imports both (`vkCmdDrawMeshTasks*`, `vkCmdTraceRays*`, `vkCmdBuildAcceleration*`, `GpuBvh`). Crucially, `enshrouded.exe` has fallback warning strings `[graphics] device does not support all required mesh shaders!` and `[graphics] device does not support ray query!` — **and NEITHER warning appeared in `enshrouded.log`!** That strongly suggests Enshrouded may have opted into Turnip's **compute-emulated mesh-shader ring + sysmem-forced vertex-pull path** (or ray-query BVH traversal) instead of its traditional vertex/compute path.
6. **What is *missing* from our saved Enshrouded captures so far:**
   - Neither `20261220-224621` nor `20261220-224905` had `--turnip-trace` (`TU_DEBUG=perf`, `MESA_GPU_TRACES=print`, `TU_GPU_TRACEPOINT=-all,render_pass,compute`) or `IR3_SHADER_DEBUG` enabled. We do **not** yet have the per-render-pass / per-compute-dispatch ms breakdown (like we did for Len's Island and Stray). That 5-minute capture is Phase 0 below.


---

## 3. Mapping Every Metal/Machlator Trick We Learned to Vulkan/Turnip

To get **+10 FPS** from `24.4 FPS` (`40.9 ms/frame`) → **`34.4+ FPS` (`≤29.0 ms/frame`)**, we must shave **`≥11.9 ms/frame` (−29.1%)** off GPU execution time (or from `22.1 FPS` / `45.2 ms` → `32.1 FPS` / `31.2 ms`, **`−14.0 ms/frame` / −31%**).

### 3.1 Direct Metal→Vulkan Analogues

| Metal / Machlator trick (what worked & gain) | Analogue in Vulkan / Turnip for Enshrouded? | Realistic upside | Verdict |
| --- | --- | --- | --- |
| **1. `HYBRID` A8xx autotune** (`armada-turnip` `0034`, **+41% Len's Island**, +16% Valheim G-buffer) | **YES — already built & partially tested.** `224905` showed `+2.2%` DRM flips / `+10.2%` `stats.pipe` (`22.1 → 24.3 FPS`) — smaller than Len's Island because Enshrouded is compute+GI+deferred-heavy rather than 3-tile multi-pass GMEM vertex replay. | **+0.5 to +2.5 FPS** *(−1 to −4 ms/f)* | **Test cleanly in Phase 0; NOT +10 FPS alone** |
| **2. Selective `uvec4` loop UBOs** (`pr-lens-l2` `0005`, **+6.8% Len's Island**) | **NO.** That fixed a Machlator-only gap (Metal constant buffers lowered to global BDA `ldg`). Enshrouded sends native Vulkan `UNIFORM_BUFFER` descriptors; Turnip's `ir3_nir_analyze_ubo_ranges` + `push_ubo_with_preamble` already emits `ldc.k` / `ldc.u`. | **~0 ms** *(small upside only if `robustBufferAccess` inhibits UBO promotion)* | **N/A (already native)** |
| **3. `is_nonneg` scalar allocas + `(x*C)/C` fold** (`pr-lens-l2` `0004`, **−1.0 ms Len's Island**) | **Mostly NO.** Fixed `msl_to_air` / HLSLcc translator output. Enshrouded compiles directly to SPIR-V and Mesa NIR (`nir_opt_algebraic`, `nir_opt_range_analysis`, `nir_opt_copy_prop_vars`) already handles those patterns. | **<0.3 ms** | **Low** |
| **4. Spill elimination / RA** (NMS `optimize/0003`, **−3.5 ms / +30%**) | **Maybe (small-to-medium) at the `ir3` RA / scheduler level.** If Enshrouded's giant GI/SSR/water/voxel shaders spill (`sc > 0` / `lc > 0`) or run at `mwpc=2..4`, `ir3` scheduling / register-pressure work could save real ms. Needs shader stats dump first. | **0 to +3 FPS** *(0–5 ms/f if hot shaders spill badly)* | **Inspect in Phase 0** |
| **5. `StageArgs` vectorization + Early Preamble (`ep=1`)** (Stray `0001` + Armada `0019`) | **Already active in `armada-turnip`!** Patch `0019-tu-ir3-assume-speculatable-loads.patch` already sets `assume_speculatable = true` for `descriptorIndexing` / `partiallyBound`. | **Already banked** | **Already in `armada-turnip`** |
| **6. Barrier storm & `HOST_READ` UCHE flushes** (Stray Track 1) | **Mostly NO.** Enshrouded has its own Vulkan render-graph barriers (not Machlator's 300 conservative barriers/frame); `0025-tu-skip-flush-invalidate-of-host-coherent-memory.patch` is already applied. | **0 to +1.5 FPS** *(only if Turnip over-flushes on `dynamic_rendering` / compute↔gfx)* | **Low-to-medium** |
| **7. Presentation fixes (`in_flight`, 4th swapchain)** (Valheim **+15%**) | **NO.** GPU is `99.7–100.2%` busy (`0%` idle gaps), `tripleBuffering: true`, `VK_KHR_present_wait2` active. | **0 ms** | **N/A** |
| **8. MetalFX FSR 3.1 → SGSR 2** (NMS `optimize/0001`, **−1.95 ms, 4× faster**) | **YES — strong Vulkan-layer analogue!** Enshrouded runs **FSR 3 Quality** (`720p → 1080p`) on the Adreno 830 GPU (~2.5–5 ms/frame). **`VK_LAYER_VELA_npu` / `VK_LAYER_VELA_npusr`** (Hexagon NPU upscalers) are already installed on `odin3`! | **+2 to +4 FPS** from upscaler offload alone; **+8 to +18 FPS** combined with lower internal render res | **High (Vulkan layer, not pure Turnip)** |
| **9. Turnip `LRZ` fixes** (Stray Track 4A / Len's Island L3) | **Maybe (medium).** If Turnip disables LRZ early on Enshrouded's depth prepass / G-buffer (`tu_lrz.cc` `FS writes depth or has side-effects` or `tu_ignore_frag_depth_direction`), `TU_DEBUG=nolrz` + `u_trace` measures the ceiling in 30 s. | **0 to +2.5 FPS** *(0–4 ms/f)* | **Test in Phase 0** |


### 3.2 Vulkan / Turnip-Specific Suspects Unique to Enshrouded (Not Present in Metal Games)

These are the **only** Turnip/Vulkan-layer mechanisms with a plausible shot at meaningful FPS gains on Enshrouded without lowering game quality settings:

| Suspect | Mechanism on Adreno 830 / `armada-turnip` | Realistic upside | Effort to test |
| --- | --- | --- | --- |
| **A. Emulated `VK_EXT_mesh_shader` (`0020`) & software `VK_KHR_ray_query`** | Armada's patch `0020` emulates task/mesh shaders via compute dispatches writing a device-wide ring + a generated vertex-pull VS, forcing every pass with mesh draws into **sysmem** with extra ring memory traffic and barriers. `enshrouded.exe` imports both `vkCmdDrawMeshTasks*` and `vkCmdTraceRays*`/`GpuBvh` and has non-mesh/non-RT fallbacks, yet logged **zero** "does not support" messages. If Enshrouded actually uses emulated mesh shaders or ray queries here, hiding `VK_EXT_mesh_shader` / `VK_KHR_ray_query` via a tiny Vulkan layer or Turnip env var could swing frame time sharply. | **0 to +10 FPS** *(wild card — #1 thing to check!)* | Very low (10-line env/layer test) |
| **B. `robustBufferAccess` + `robustImageAccess` + `nullDescriptor`** | Explicitly enabled by Enshrouded (`enshrouded.log:744–746`). Forces bounds-checked descriptor paths and inhibits aggressive UBO promotion / load optimizations in `tu_shader.cc` / `ir3`. Testing `tu_allow_oob_indirect_ubo_loads=true` or stripping `robustBufferAccess`/`robustImageAccess` in a test layer checks exact cost. | **+0.5 to +2.5 FPS** *(~2–6%)* | Very low (drirc / tiny layer) |
| **C. A8xx Concurrent Binning (`conbin`) / newer upstream Mesa main** | Concurrent binning is off by default on A8xx in `3cab3758`, forcing multi-tile GMEM passes to either replay VS or bail to sysmem (`0034` HYBRID). Upstream Mesa main is actively landing A8xx / `ir3` improvements (concurrent binning, A8xx scheduling, ray-query / BVH traversal, `ir3` RA). | **+1 to +4 FPS** | Medium–high (Mesa rebase / `conbin` debug) |
| **D. `ir3` shader spills / wave occupancy / subgroup size** | Enshrouded compiles `2,938` VFX compute pipelines + GI/SSR/water/voxel shaders (`49 MiB` pipeline cache), with `shaderFloat16=VK_TRUE` and `0021-ir3-support-half-wave-subgroups.patch`. If hot GI/SSR/fog shaders spill registers (`sc/lc > 0`) or run at low `mwpc`, `tu_restrict_subgroup_size_64` or targeted `ir3` RA/spill fixes could reclaim several ms. | **0 to +3 FPS** | Low to check (`IR3_SHADER_DEBUG`), medium–high to fix |
| **E. VRAM budget & `tu_override_uncached_as_cache_coherent=true`** | Enshrouded allocates **`7.56 GiB` (`8.01 GiB` resident)** on a 15 GiB handheld, pushing system RAM to **94.3%** with `783 MiB` swapped (`dmesg` showed order-0 page allocation failures). Testing a tighter `VK_EXT_memory_budget` report (~5–6 GiB) or `tu_override_uncached_as_cache_coherent=false` checks whether memory pressure / coherency overhead is costing bandwidth or frame pacing. | **0 to +2 FPS** + eliminates swap hitches/OOM risk | Very low (env/layer test) |
| **F. Turnip `LRZ` + UBWC on Enshrouded's deferred / voxel passes** | Check via `u_trace` whether any major render pass drops LRZ (`tu_lrz.cc` bug or `tu_ignore_frag_depth_direction=true`) or drops UBWC compression on a large G-buffer / shadow / GI target. | **0 to +2.5 FPS** | Very low (`TU_DEBUG=perf,nolrz`) |


---

## 4. Why "+10 FPS from Vulkan/Turnip Alone" Is Unlikely — The Budget Math

On the live Odin 3 instance (`24.45 FPS` = **`40.9 ms/frame`** at 1100 MHz, 99.7% GPU busy):

- To reach **`34.5 FPS`** (+10 FPS): GPU frame time must drop by **`−11.9 ms/frame` (−29.1%)**.
- To reach **`35.0 FPS`** (+10.5 FPS): GPU frame time must drop by **`−12.3 ms/frame` (−30.1%)**.

Compare where our previous wins actually came from:
- **Len's Island (`+8.6 FPS`, `+53%`):** **`+7.0 FPS` (`−18.0 ms`)** came from fixing a single broken GMEM autotune decision (`3×` tile replay of a 200-iteration vertex loop in `RP#20`), and **`+1.6 FPS` (`−2.7 ms`)** came from fixing Machlator's own Metal→SPIR-V BDA constant-buffer lowering (`pr-lens-l2`).
  - On Enshrouded, we **already tested `HYBRID` autotune** (`20261220-224905-enshrouded`) and got **+2.2% DRM flips / +10.2% `stats.pipe`** (~0.5–2.2 FPS), not +41%.
  - And Enshrouded has **no Machlator / DXVK / VKD3D translator** generating artificial BDA/alloca/barrier fat.
- **No Man's Sky (`+13–16 FPS`, `+26–33%`):** Machlator AIR alloca-copy spill bug (`−3.5 ms`) + swapping 8-pass FSR 3.1 → 2-pass SGSR 2 (`−1.95 ms`).
- **Valheim (`+11.4 FPS`, `+15%`):** Machlator's own presentation pipeline stalling on `in_flight::wait` + 3-image swapchain.

**Only two paths can realistically reach ≥+10 FPS on Enshrouded:**
1. **The Wild Card (pure Vulkan/Turnip):** Suspect A proves that Enshrouded actually opted into `armada-turnip`'s compute-emulated `VK_EXT_mesh_shader` (`0020`) or software `VK_KHR_ray_query` for terrain/GI, burning **8–15 ms/frame** of emulation overhead — hiding those extensions forces Keen's native VS/compute path and wins big immediately.
2. **The Practical Path (Vulkan upscaler offload + sane handheld defaults + Turnip fixes):**
   - Today Enshrouded is running **`High` preset** (`shadows/dynamicGi/fog/ssao/reflections/tessellation/pointLightShadows: High`, `fsr3: Quality`, `720p → 1080p`) only because Keen's engine didn't recognize `'Turnip Adreno (TM) 830'` and fell back to `High`.
   - Combining **Turnip `HYBRID` (+1–2.5 FPS)** + **Vulkan-layer / drirc tweaks (+1–3 FPS)** + **offloading FSR 3 upscale to Hexagon NPU (`VK_LAYER_VELA_npu`/`npusr`) or lowering `High → Balanced/Medium` GI/fog/shadows (+10–18 FPS)** comfortably clears **35–45 FPS** while also pulling VRAM back from `8.01 GiB` out of swap.
   - **CPU ceiling note:** At `24.4 FPS`, `keen GameServer` uses `64.3%` of one core at `2.23 GHz` (`conservative` governor, `hwmax 3.53/4.09 GHz`). Above `~35–38 FPS`, `GameServer` will approach 100% of one core at `2.23 GHz` unless CPU frequency scales up (watch thermals: currently `85–88 °C` CPU/GPU under 100% GPU).


---

## 5. Recommended Investigation Plan (Measure First, Zero Guessing)

Before writing a single line of Mesa/Turnip code, run **Phase 0 (~15 minutes, zero rebuilds)** on one fixed static scene in Enshrouded (stand still looking over a busy valley/base, trigger snapshots with R3 via `tools/perf_capture.py snapshot --wait-to-capture`):

### Phase 0 — Get the Missing Turnip `u_trace` Breakdown + Zero-Code A/B Sweep

1. **Run E0 — Baseline with Turnip `u_trace` (render passes + compute dispatches):**
   - Launch with `--turnip-trace` plus `TU_GPU_TRACEPOINT=-all,render_pass,compute` (include `compute` because Enshrouded runs heavy GI/fog/FSR3/VFX compute dispatches).
   - **What E0 immediately answers:**
     - Exact split of the `40.9 ms/frame`: **Render passes ms vs. Compute dispatches ms vs. FSR3 ms**.
     - Whether Enshrouded is emitting **mesh-shader compute dispatches** (from patch `0020`) or **ray-query / BVH dispatches**.
     - For every major render pass: resolution, attachment count, **GMEM vs. sysmem** choice, `sysmemReason`, **UBWC** status, and **`LRZ` / `lrzDisableReason`**.
2. **Run E1 — `armada-turnip-hybrid` (`~/l1-turnip-artifact/`) vs. `TU_DEBUG=sysmem` vs. `TU_DEBUG=gmem` vs. `user:gungnir`:**
   - Controlled same-scene A/B (fixing the caveat from our earlier `224621`/`224905` attach-vs-relaunch test) using **DRM flips/s** and `u_trace` total frame ms (not just `stats.pipe`, which MangoHud flips can inflate).
3. **Run E2 — `TU_DEBUG=nolrz` on the E1 winner:**
   - Immediately bounds the LRZ upside (`0 ms` vs. `2–4 ms`), avoiding wasted work like Len's Island L3.
4. **Run E3 — Hide `VK_EXT_mesh_shader` & `VK_KHR_ray_query` (THE WILD CARD):**
   - Test with **stock system Mesa 26.3.1** (or a 30-line `VK_LAYER` / one-line Turnip env var disabling `EXT_mesh_shader` and `KHR_ray_query` / `KHR_acceleration_structure`) and check `enshrouded.log` for `[graphics] device does not support all required mesh shaders!` / `ray query!`.
   - **Decision gate:** If hiding emulated mesh shaders / ray queries drops frame time by `≥5 ms/f`, we have a **huge, general Turnip/Armada win** (either optimize `0020` / make mesh-shader emulation opt-in per-game, or fix its sysmem/ring bottleneck).
5. **Run E4 — Check `robustBufferAccess` + `tu_override_uncached_as_cache_coherent` + `tu_restrict_subgroup_size_64`:**
   - Test `tu_allow_oob_indirect_ubo_loads=true`, `tu_override_uncached_as_cache_coherent=false`, and `tu_restrict_subgroup_size_64=true` via drirc/env.
6. **Run E5 — Upscaler & preset ceiling check (separate from pure Turnip):**
   - Measure `VK_LAYER_VELA_npusr` (`VELA_NPUSR=1`) and/or `fsr3: Performance` / `preset: Balanced` on the exact same camera angle to quantify the non-driver headroom and confirm where `keen GameServer` CPU becomes the bottleneck.

### Phase 1 — Only If Phase 0 Finds a ≥3 ms Driver Target

- **If E0/E3 proves `0020` mesh-shader emulation is active and slow:** benchmark disabling `VK_EXT_mesh_shader` for Enshrouded (or optimizing `0020`'s ring/barriers/indirect path in `armada-turnip`).
- **If E0 shows hot GI/SSR/voxel compute/fragment shaders with spills (`sc/lc > 0`) or low `mwpc`:** dump those pipelines via `IR3_SHADER_DEBUG=disasm` / `VK_KHR_pipeline_executable_properties` (Enshrouded already queries it) and check for an `ir3` RA/spill or NIR optimization (the true Vulkan analogue of our NMS `0003` win).
- **If E0 shows multi-tile G-buffer/deferred passes forced into slow GMEM or slow sysmem:** evaluate `armada-turnip` `0034` (`HYBRID`) tuning or rebasing `armada-turnip` onto latest upstream Mesa main for A8xx concurrent binning (`conbin`) and `ir3` improvements.
- **If E0 shows LRZ disabled at draw 1 of depth prepass / G-buffer AND E2 proves LRZ saves ≥2 ms:** fix the specific `tu_lrz.cc` false positive (general Mesa/Turnip upstream patch).

---

## 6. Summary Verdict

| Question | Answer |
| --- | --- |
| Can pure Vulkan/Turnip optimizations (analogous to our Metal/Machlator tricks) add **≥+10 FPS** on the currently running Enshrouded (`24.4 → 34.4+ FPS`)? | **Probably NO (~2–5 FPS realistic)** — Enshrouded is native Vulkan 1.4 directly on Turnip (no Machlator/DXVK/VKD3D translator overhead to strip, and `0019` early-preamble + `0025` flush skip are already in `armada-turnip`). |
| What is the **one** pure-Turnip wild card that *could* deliver +5 to +10 FPS? | **Suspect A (`0020-tu-emulate-mesh-shaders.patch` & `VK_KHR_ray_query`)**: verify in E0/E3 whether Enshrouded opted into Turnip's compute-emulated mesh-shader ring / software ray query instead of its native VS/compute fallback. |
| How do we reliably get **≥+10 FPS (35–45 FPS)** on Enshrouded on Odin 3? | Combine **Turnip `HYBRID` (`0034`) + Phase 0 driver fixes** with **Hexagon NPU upscaling (`VELA_NPUSR`) and/or stepping off the accidental `High` default preset** (`fog`/`dynamicGi`/`shadows`/`tessellation` → `Medium`/`Balanced`, which also fixes the `8.01 GiB` VRAM / `94.3%` RAM swap pressure). |
| Next immediate step (if we pursue Enshrouded) | Run **Phase 0 (E0–E4)** with `TU_GPU_TRACEPOINT=-all,render_pass,compute` on one fixed scene to get the exact render-pass vs. compute ms breakdown and test Suspect A in ~15 minutes. |

