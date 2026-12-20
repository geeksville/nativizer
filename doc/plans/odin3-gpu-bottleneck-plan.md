# Plan: General GPU-Bound FPS Optimization on Odin 3 / Armada OS (Stray Capture Analysis & Execution Plan)

**Date:** 2026-12-20  
**Evidence analyzed:**
- `artifacts/perf-capture/20261220-175311-stray/` (1 Hz session logger + 8 s busy snapshot on `odin3`, Armada `20261218.f5af3ab`, Linux `7.2.6`)
- Corresponding Machlator run log on `odin3`: `/run/media/armada/sd512/steamapps/compatdata/1332010/machlator/logs/machlator_2026-12-20_09-53-16.log` (and prior longer run `machlator_2026-12-18_19-24-31.log`)
- Machlator source (`mac-experiment/machlator/`, base `d5088dd` / `3588441`) and Armada Turnip (`armada-turnip` 0.2.2, `Mesa 27.0.0-devel` commit `3cab3758`)

**Goal:** Improve FPS when the Adreno 830 GPU is saturated (100% busy at 1100 MHz), focusing exclusively on **cross-game software-stack improvements** (Machlator Metal->Vulkan runtime, AIR->SPIR-V translator, Turnip/ir3 driver & config, and Armada compositor/overlay hygiene) — no Stray-specific hacks.

---

## 1. What the Stray Capture Proves (and What It Cannot Yet Show)

### 1.1 Headline numbers from `20261220-175311-stray`

Stray (`1332010`, UE 4.27 macOS arm64 depot running under `machlator-dev 0.4.74-dev+gd5088dd` + `armada-turnip` Mesa `27.0.0-devel` + `MACHLATOR_MTLFX_UPSCALER=sgsr2`) enters a **solidly GPU-saturated steady state** from `+28 s` through `+55.5 s`, including the 8 s `busy` snapshot (`+47–55 s`):

| Metric | Busy snapshot (`perf-capture`) | Matching Machlator 10 s windows (`09:53:58` / `09:54:08`) | Meaning |
| --- | ---: | ---: | --- |
| Frame rate | **42.8 FPS** (`stats.pipe`), **42.9 flips/s** | **33.4 / 33.3 FPS** (30.0 ms/frame, 334–335 frames / 10 s) | Real GPU frame time is **~23.4–30.0 ms/frame** (scene-dependent); **zero** dropped/extra flips (`+0.10/s`) |
| Game GPU busy (`drm-fdinfo`) | **999.8 ms/s (100.0% of wall)** | **GPU busy 100%** (29.9–30.0 ms/frame) | Purely GPU-bound |
| GPU clock & residency | **1100 MHz (100.0% at max OPP)** | — | No thermal/clock throttling (`69 °C` GPU, `62.6 °C` CPU) |
| GPU idle gaps (CPU starvation) | — | **0.0 ms/frame (0.0% of time, 0.0 gaps)** | CPU is **not** starving the GPU; `waitUntilCompleted = 0`, `pipeline compile = 0 ms`, `AIR->SPIR-V = 0 ms` |
| Game CPU | **1.88 / 8 cores** (busiest thread 22%) | **1.91 cores** across 72 threads | Plenty of CPU headroom; not CPU/FEX-bound |
| Compositor (`gamescope`) GPU | **0.00 ms/s** | — | Direct scanout works (`plane-0 XR24 1920×1080 UBWC rot=8`) |
| Overlay (`mangoapp`) GPU / CPU | **0.45 ms/s** / 0.020 cores | — | Negligible GPU time (<0.05%) |
| DPU `bw_ctl` | **6,559 MB/s** (3 UBWC planes: game + preset-2 `1920×64` + blank placeholder `1920×1080`) | — | Captured on stock Armada before PR #1150 (`GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` cuts 2.19 GB/s) |

**What this immediately rules out for the GPU-saturated regions:**
- **Not Gamescope composition:** `gamescope` GPU is `0.00 ms/s`, direct inline-rotated scanout is active.
- **Not CPU / thread pacing / swapchain / Machlator presentation stalls:** `GPU gaps = 0.0 ms/frame`, `present call = 0.41 ms`, `in_flight wait = 0.0 ms`, `waitUntilCompleted = 0`.
- **Not thermal throttling:** GPU is pinned at `1100 MHz` 100% of the window at `69 °C`.
- **Not shader compilation hitching in steady state:** `pipeline compile = 0 ms`, `AIR->SPIR-V = 0 ms`, 706 shaders warm in disk cache `v70`.
- **Not MetalFX upscaler backend:** `MACHLATOR_MTLFX_UPSCALER=sgsr2` is already active (2-pass SGSR 2 upscaling `960×540 -> 1920×1080`).

### 1.2 Concrete red flags ALREADY visible in the Machlator run log

Even without GPU timestamps enabled, Machlator's built-in 10 s counters from the same Stray run (`09:53:58` & `09:54:08`) expose **five general, non-game-specific GPU-side waste patterns**:

1. **Massive pipeline-barrier & cache-flush storm — ~324 GPU synchronization points per frame (~10,800/sec):**
   - `Barriers 10.0s per frame: 189.3–190.4 counted`:
     - `compute/blit finish = 64.0/frame` (includes `cb_host_barrier_locked` issuing `ALL_COMMANDS -> HOST` with `VK_ACCESS_MEMORY_WRITE_BIT -> HOST_READ_BIT` at the end of **every** command buffer — 15 command buffers/frame — plus `cenc_finish_dispatch` / `flush_compute_writes_locked` issuing `COMPUTE|TRANSFER -> ALL_COMMANDS` with broad access masks)
     - `dispatch after other work = 47.0/frame` (47 serial compute encoders/frame, each doing a full `TRANSFER|COLOR|VS|FS|HOST -> COMPUTE` barrier)
     - `blit in = 37.0/frame` (`ALL_COMMANDS -> TRANSFER` with `MEMORY_WRITE_BIT`)
     - `dispatch c->c = 19.0/frame`
     - `cmdbuf start = 15.0/frame` (`ALL_COMMANDS -> ALL_COMMANDS`, `MEMORY_WRITE -> MEMORY_READ|WRITE` at the start of **every** command buffer; 5,010–5,025 cmdbufs / 10 s = **15.0 cmdbufs/frame**)
     - `image layout = 4–5/frame`, `init batch = 2.3/frame`
   - **Plus `133.9–134.5` external render-pass subpass dependencies/frame** (`67 render passes/frame × 2`), each carrying broad `srcStageMask`/`dstStageMask` (`COLOR|FS|VS|COMPUTE|TRANSFER|DS -> INDIRECT|VERTEX_INPUT|COLOR|FS|VS|DS`).
   - On Adreno/Turnip, broad `ALL_COMMANDS` / `HOST` / `MEMORY_WRITE` barriers trigger **UCHE cache cleans/invalidations and WFI (Wait-For-Idle) pipeline drains**. Draining the GPU pipeline and flushing UCHE ~100–300 times per frame on a 30 ms frame can burn **3–8 ms/frame (10–25% of frame time)** across *every* Metal/UE/Unity title under Machlator.

2. **All 67 render passes/frame store 100% of their 104 attachments — AND GMEM vs. sysmem on Linux Turnip is unverified:**
   - `Waits/passes 10.0s: render passes/frame 67.2: attachments 104.1 (load 56.1, clear 19.0, store 104.1)`. Every single attachment (`104/104`) is `STORE`, and `56.1` are `LOAD`.
   - **Subtle Linux host quirk** in `runtime/game/game_runner.cpp:1933–1946`: on Android, Machlator forces `TU_DEBUG=sysmem` for Turnip (noting sysmem was ~3 ms faster and avoided GMEM artifacts on v27 A8xx), **but on Linux `cfg.vk_driver_lib` is empty** (system loader picks `armada-turnip/libvulkan_freedreno.so` via ICD), so `turnip` evaluates to `false`! Linux is therefore running default Turnip autotune — neither measured against `TU_DEBUG=sysmem` nor `TU_DEBUG=gmem` nor `TU_AUTOTUNE_ALGO=profiled|prefer_sysmem|prefer_gmem`, and it also skips creating `shader_cache/driver_cache`.

3. **50% of G-buffer passes lose Adreno LRZ (Low-Resolution Z early-reject) writes:**
   - `LRZ stencil 10.0s`: `G-buffer passes 668: 668 with stencil tags, 334 of them lose LRZ writes` (82 draws/frame have `other depth-dependent stencil`: specifically `front/back cmp=7 pass=5 (INVERT) wmask=0x01` and `cmp=2 fail=1 zfail=1 pass=1 (ZERO) wmask=0x01` with `depth write=0`).
   - Losing LRZ writes in half the G-buffer passes (1 per frame — Stray runs 2 G-buffer passes/frame, `19.7M` depth-only + `8.2M` G-buffer vertices/frame) forces full fragment shading on occluded pixels. Notice `fail=ZERO, zfail=ZERO, pass=ZERO` with `depth_write=0` does **not** actually depend on the depth test — if Turnip's `tu_lrz.cc` disables LRZ writes on depth-independent stencil ops, fixing that in Mesa/Turnip helps **every** deferred Vulkan/DX12/Metal game on Adreno.

4. **129 hardware occlusion queries/frame with `VK_QUERY_CONTROL_PRECISE_BIT` (`43,122` queries / 10 s):**
   - `Visibility results 10.0s: 204.0/frame: Boolean 0, Counting 43122, Disabled 25205 | GPU queries begun 43122`.
   - Every UE4/Metal `MTLVisibilityResultModeCounting` query sets `VK_QUERY_CONTROL_PRECISE_BIT` (`metal_runtime_rec_draw_dispatch.inl:883`) and copies results back after the pass. Testing whether precise queries force extra `ZPASS` flushes or block binning/LRZ on Turnip is a direct, general measurement.

5. **Uncompressed render targets / storage images (`Image compression: NONE`):**
   - The log flags several large render targets/storage textures where Turnip disabled UBWC compression (`R8Unorm_sRGB 8160×8160`, `R8Unorm 1024×1024`, `R8Unorm 1280×605`, `R16Float 512×512`) due to `MUTABLE_FORMAT` / `size-class list` or `usage 0x9f` (`STORAGE_BIT` + `COLOR_ATTACHMENT`). Missing UBWC on large attachments multiplies DRAM bandwidth on Adreno 830.

6. **Critical data gap in `20261220-175311-stray` (why we need one targeted follow-up capture before writing code):**
   - `perf_diagnostics=0` and `TU_DEBUG=perf` were **OFF** during that capture!
   - We know the GPU is 100% busy for `23–30 ms/frame` across 67 render passes + 66 compute dispatches + 15 cmdbufs, **but we do NOT yet know the per-pass / per-shader GPU time breakdown** (`GPU profile` / `GPU top` timestamps, Turnip `MESA_GPU_TRACES=print` GMEM vs. sysmem per-pass times + `lrzDisableReason`, and `ir3` shader register/spill/wave occupancy stats for the hottest shaders).
   - Just like in our No Man's Sky sprint (`optimize/0001–0003`, where GPU timestamps + `ir3` stats caught SSR taking 4.46 ms from 144/720 spills -> 0.44 ms for +30% FPS), **per-pass GPU timing + `ir3` stats on a busy scene will immediately pinpoint which passes and stack layers own the 30 ms.**

---

## 2. Multistage Investigation & Optimization Plan

**Guiding rule:** Measure first, rank by measured ms/frame saved, implement only **general** improvements (Machlator runtime, AIR->SPIR-V translator, Turnip/Mesa, or Armada defaults) and validate every change with an A/B on **at least two games** (e.g., Stray UE4 + Valheim Unity or No Man's Sky, plus a FEX+Proton DX12/Vulkan title for Turnip/Armada changes) to prove cross-game benefit.

### Phase 0 — Fix the Capture Gap: One Targeted Profiling Run (0.5 day)

Before changing runtime/driver code, collect a **GPU-breakdown capture** on Stray (and one non-UE control) in a static GPU-bound scene (`100% GPU`, `1100 MHz`, uncapped):

1. **Pass A — Machlator GPU timestamps + shader stats (`MACHLATOR_PERF_DIAG=1`):**
   - Already supported on Linux (`linux/host/host_main.cpp:323`).
   - Captures:
     - Per-render-target & per-compute-pass GPU timestamps (`GPU profile`, `GPU top` — exact ms/frame for G-buffer, shadow maps, lighting, SSR/post-process, compute passes, SGSR 2 upscaling, swapchain pass).
     - Turnip `VK_KHR_pipeline_executable_properties` shader stats (**SGPR/VGPR count, `max_waves_per_core`, register spills/fills, instruction count**) for the hottest VS/FS/CS shaders.
     - `vkCmd*` call accounting and recording-lock timings.
2. **Pass B — Turnip GPU render-pass trace (`TU_DEBUG=perf` + `MESA_GPU_TRACES=print` + `TU_GPU_TRACEPOINT=-all,render_pass`):**
   - Expose `MACHLATOR_TU_DEBUG` / `MACHLATOR_TU_AUTOTUNE` env vars in `linux/host/host_main.cpp` (tiny 5-line host patch; currently `cfg.tu_debug` / `cfg.tu_autotune_algo` are only reachable from the Android launcher UI) **or** pass `TU_DEBUG=perf MESA_GPU_TRACES=print TU_GPU_TRACEPOINT=-all,render_pass MESA_GPU_TRACEFILE=...` directly in Steam launch options.
   - Captures for every one of the 67 render passes:
     - Exact **GMEM vs. sysmem** choice and Turnip's fallback reason (`sysmemReason`)
     - Exact **LRZ state** (`lrz`, `lrzDisableReason`, `lrzWriteDisableReason`)
     - Exact GPU duration per pass kind.
3. **Pass C — Zero-code A/B sweeps on the same static scene** (~30 s each, no rebuild):
   - **GMEM vs. sysmem vs. autotune:** default autotune vs. `TU_DEBUG=sysmem` vs. `TU_DEBUG=gmem` vs. `TU_AUTOTUNE_ALGO=profiled`.
   - **Turnip driver A/B:** `armada-turnip` (`Mesa 27.0.0-devel` `3cab3758`) vs. system `/usr/lib64/libvulkan_freedreno.so` (`Mesa 26.3.1`) vs. `gungnir`.

**Exit criteria for Phase 0:** A single breakdown accounting for >=85% of the `23–30 ms/frame` GPU budget across passes, the hottest shaders with `ir3` wave occupancy / register spills, and exact GMEM/sysmem/driver A/B FPS numbers.

---

### Phase 0 Results (Completed 2026-12-20 on `odin3`, Stray `1332010` static 100%-GPU scene)

**Tooling upgrades landed alongside Phase 0 (`tools/perf_capture.py`, `tools/perf_capture_remote.py`, `.clinerules/skills/perf-capture/SKILL.md`):**
- Added `--gpu-profile` (`MACHLATOR_PERF_DIAG=1`), `--turnip-trace` (`TU_DEBUG=perf`, `MESA_GPU_TRACES=print`, `TU_GPU_TRACEPOINT=-all,render_pass`, `MESA_GPU_TRACEFILE=...`), `--env KEY=VAL`, and `--turnip-driver NAME` to `perf_capture.py start` (temporary per-appid overrides in `/etc/armada/game-tweaks.json`, backed up and auto-restored on `stop`, with large raw `mesa_gpu_trace.log` deleted before tarring).
- Added Machlator GPU profile / `ir3` stats / `MLR_MESA` warning parsing, Turnip `u_trace` GMEM-vs-sysmem + LRZ summarization, game-mapped Vulkan ICD reporting, and an automatic `gamescope stats.pipe` over-reporting caveat whenever MangoHud's standalone flips inflate `stats_fps` vs. runtime `Frame pacing` FPS.

**Critical measurement finding — `gamescope stats.pipe` FPS inflation with MangoHud visible:**
Because `mangoapp` submits standalone DRM overlay flips and stock `gamescope` counts every commit in `stats.pipe`, `stats.pipe` over-reported Stray's true present rate by **+9.5 to +19.9 FPS** (`42.4–45.0 FPS` reported vs. `32.9–33.3 FPS` real in sysmem/default, and `45.0 FPS` reported vs. `25.13 FPS` real in `TU_DEBUG=gmem`). All Phase 0 comparisons below use Machlator's ground-truth `Frame pacing` (`frames / 10 s`, matching `Present frame #` and `GPU busy ms/frame`).

#### P0.1 — Zero-Code A/B Sweep (`artifacts/perf-capture/phase0-stray-ab.json`)

All runs at `1100 MHz` (100% max-OPP residency), `100%` GPU busy, identical scene (`~3,170–3,214 draws/frame`, `0 ms` pipeline compile, `0` `waitUntilCompleted`):

| Case | Driver loaded | Real FPS (`Frame pacing`) | GPU ms/frame | Render passes ms | Compute ms | Other (SGSR2) ms | `stats.pipe` (inflated) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline_default` (autotune) | `armada-turnip` Mesa 27.0.0-devel | **32.92** | 30.4 ms | — | — | — | 42.4 |
| `tu_sysmem` (`TU_DEBUG=sysmem`) | `armada-turnip` Mesa 27.0.0-devel | **33.09** (+0.5%) | 30.2 ms | 27.22 ms | 2.38 ms | 0.74 ms | 43.5 |
| `tu_gmem` (`TU_DEBUG=gmem`) | `armada-turnip` Mesa 27.0.0-devel | **25.13** (**−23.7%**) | **39.8 ms** | **37.32 ms** | 2.35 ms | 0.74 ms | 45.0 |
| `tu_autotune_profiled` | `armada-turnip` Mesa 27.0.0-devel | **33.01** (+0.3%) | 30.3 ms | — | — | — | 42.5 |
| `driver_stable_26_3_1` | System Mesa `26.3.1` | **33.13** (+0.6%) | 30.2 ms | — | — | — | 42.9 |
| `driver_gungnir` | `user:gungnir` Mesa 27.0.0-devel (`cad5ef55`) | **33.29** (+1.1%) | 30.0 ms | — | — | — | 42.8 |

**What Pass C rules out / proves:**
- **Driver version is NOT the bottleneck:** `armada-turnip` (27.0.0-devel), `stable` (26.3.1), and `gungnir` (27.0.0-devel) are all within **±0.4 FPS (1.1%)**.
- **Forcing GMEM is strongly harmful (−23.7%, +10.1 ms/frame on render passes):** G-buffer jumps `9.32 -> 15.36 ms` (+6.04 ms) and shadow atlas jumps `8.01 -> 10.59 ms` (+2.58 ms) because 8-attachment G-buffer + 6144×2048 shadow atlas tile-load/store overhead exceeds sysmem cost.
- **Default Turnip autotune already chooses sysmem for ~95% of passes** (`2,541` sysmem vs. `120` GMEM in `u_trace`), matching `TU_DEBUG=sysmem` within 0.2 ms/frame — while still keeping the `960×540` depth prepass (`3.87 ms`) in GMEM. Fixing Linux Turnip detection in `game_runner.cpp:1933` should **not** blindly force `TU_DEBUG=sysmem`; keep autotune and fix `shader_cache/driver_cache` detection.

#### P0.2 — Exact Per-Pass GPU Breakdown (`20261220-183614-stray` + `20261220-184035-stray`, `29.3–30.3 ms/frame`)

90% of total GPU frame time is in **render passes (`26.3–27.2 ms`)**, with compute only `2.3–2.4 ms` (7.8%) and SGSR 2 upscaling `0.74 ms` (2.5%). **Three render targets account for 79% of all render-pass GPU time (~21.7 ms/frame):**

| Rank | Render target | GPU ms/frame (default / sysmem / gmem) | % of RPs | Passes / draws / verts | Turnip `u_trace` mode & LRZ status |
| ---: | --- | ---: | ---: | --- | --- |
| **1** | **G-buffer** `0x10001736` `960×540` `fmt=122` `n=7 +ds` (8 att, 32 B/px load+store, all UBWC) | **9.32** / 9.32 / 15.36 ms | **34–35%** | 6.0 passes (5 load), ~586 draws, **~8.2M verts** | **`sysmem`**, **`LRZ=false`** (`FS writes depth or has side-effects (TODO: fix for gpu-direction-tracking case)` at draw ~490) |
| **2** | **Shadow atlas** `0x10002076` `6144×2048` `fmt=124` `n=0 +ds` (D16, UBWC) | **7.19** / 8.01 / 10.59 ms | **27–29%** | 4.0 passes (3 load), ~980 draws, **~10M+ verts** | **`sysmem`**, `LRZ=true` (3 sub-passes: `3.58 + 3.22 + 0.89 ms`) |
| **3** | **Depth prepass** `0x100011a7` `960×540` `fmt=130` `n=0 +ds` (D32S8, UBWC) | **4.29** / 4.35 / 4.45 ms | **16%** | 5.0 passes (4 load), ~666 draws | **`GMEM`**, **`LRZ=false` AT DRAW 1** (`FS writes depth or has side-effects (TODO: fix for gpu-direction-tracking case)`) |
| **4** | **Tiny 48×48 RT** `0x0` `48×48` `fmt=97` `n=2` (UBWC) | **1.43** / 1.43 / 1.76 ms | **5.4%** | **8.0 passes/frame**, 8 draws (`180 µs/draw`) | `sysmem (Too few draws to tune)`, `16 B/px` — **barrier/RP overhead dominated** |
| **5** | **Lighting / Post / Other RTs** (`960×540` lighting `0.69 ms`, decals/stencil `0.51+0.46 ms`, `60×34` 573 draws `0.47 ms`, `1920×1080` swapchain `0.38+0.18 ms`, ~35 tiny passes) | **~4.1 ms** | **15%** | ~44 passes/frame | Mostly `sysmem`, `Too few draws to tune`; `960×540` `att=4` (`0.56 ms`) & `att=2` (`0.36 ms`) hit `w_off='stencil write based on depth test'` |
| **6** | **Compute (`66–72` dispatches/frame)** | **2.28–2.38 ms** | — | 66–72 dispatches (idle lanes 0.3%) | Top CS: `cs:f3c4a9b65f45` (`0.55 ms`, `tg=8x8x1`) |
| **7** | **SGSR 2 MetalFX upscale** (`960×540 -> 1920×1080`) | **0.74 ms** | — | 1 unit | Already optimal |

#### P0.3 — Three Major Root-Cause Discoveries from the `u_trace` + `IR3` Dumps

1. **DISCOVERY A — Turnip disables LRZ at draw 1 of the 3.9–4.3 ms Depth Prepass AND mid-way through the 9.3 ms G-buffer (`13.6 ms/frame` affected):**
   - `u_trace` + `MLR_MESA` logs show **672–676 times per 10 s (~2×/frame)**:
     `TU: warning: Disabling LRZ because 'FS writes depth or has side-effects (TODO: fix for gpu-direction-tracking case)' at draw 1`
     - On `960×540` **depth prepass** (`3.87 ms`, 548 draws, `GMEM`): `lrzDisabledAtDraw=1` — no LRZ buffer is built for the scene, and the prepass loses early-Z rejection.
     - On `960×540` **G-buffer** (`8.62 ms`, 591 draws, `sysmem`): `lrzDisabledAtDraw=490`.
   - Dumped SPIR-V of the hottest G-buffer fragment shaders (`fs:54b619e8eb1a`, `fs:5810d8369768`) and shadow FS (`fs:4c321c3e5ee9`) have **zero** `DepthReplacing`, **zero** `OpImageWrite`, **zero** atomics, and **zero** `OpStore` to `PhysicalStorageBuffer`/`StorageBuffer`.
   - Two suspects to check in Track 4A: (a) an alpha-tested/dithered shader (`OpDemoteToHelperInvocationEXT`) or missing `NonWritable` on a BDA block triggering `writes_memory`/`has_side_effects`, and/or (b) upstream Turnip `tu_lrz.cc` `(TODO: fix for gpu-direction-tracking case)` on Adreno `a7xx`/`a8xx` (a general Mesa fix helping every deferred Vulkan/DX12/Metal game).
   - *(By contrast, `stencil write based on depth test` only hit `0.56 + 0.36 = 0.92 ms/frame` of decal/stencil passes.)*

2. **DISCOVERY B — `ir3` dumps show ZERO spills (`sc=0 lc=0`) and good occupancy (`mwpc=12..16`), BUT giant preambles (`pic=439..593`, `ep=0`, `num_ubos=0`) + 51 scalar `ldg.u32 ..., 1` loads per draw:**
   - Top 4 hot pipelines (`20261220-184035-stray`, `20261220-184145-stray`):
     - `vs:8849d9a58f1c+fs:54b619e8eb1a` (G-buffer #1): `VS[mwpc=16 ic=485 ru=12 hru=0 sc=0 lc=0 pic=439]` `FS[mwpc=12 ic=576 ru=16 hru=0 sc=0 lc=0 pic=593]` `BinVS[ic=245 pic=273]`
     - `vs:d6030c8e3128+fs:5810d8369768` (G-buffer #2): `VS[mwpc=16 ic=429 ecsos_SY=474 sc=0 lc=0 pic=262]` `FS[mwpc=12 ic=712 ecsos_SY=398 sc=0 lc=0 pic=583]`
     - `vs:37d3fb2b432b+fs:4c321c3e5ee9` (Shadow #1): `VS[mwpc=16 ic=230 sc=0 lc=0 pic=239]` `FS[mwpc=16 ic=113 sc=0 lc=0 pic=165]`
     - `vs:4605fecd546f+fs:4b44a33e182f` (G-buffer #3): `VS[mwpc=16 ic=260 ecsos_SY=401 pic=222]` `FS[mwpc=12 ic=641 ecsos_SY=288 pic=547]`
   - **Root causes in the assembly:**
     - `num_ubos: 0` on every dumped shader: Machlator's UBO path did not trigger on Stray's UE4 constant buffers, so uniforms go through word-by-word 32-bit BDA `OpLoad` (`emit_root_load` forces 4-byte alignment on Turnip), yielding `556–593`-instruction `ep=0` preambles (`51` scalar `ldg.u32 ..., 1` + `226` `mov.u32u32` + `77` `stc.u32` + `14` `sam`) across `2,200+` draws/frame.
     - High `SY` memory-stall cycles (`ecsos_SY=398–474`) in VS/FS bodies from per-vertex BDA loads with per-word `min.u` bounds clamps across `~18–20M` vertices/frame.
     - `hru=0` and `f16_type=0` across all 7 dumped shaders: UE4 macOS desktop shaders are authored in `f32` (not an AIR `f16 -> f32` widening bug).
     - **UBWC is already active** (`ubwc=yyyyyyy|y`, `ubwc=|y`, `ubwc=yyy|y`) on every major RT; only one `0.16 ms` R8 pass is `ubwc=n`. Track 2 UBWC is demoted.

3. **DISCOVERY C — Tiny render passes + ~300 barriers/frame burn measurable ms (`48×48` RT = `1.43 ms` for 8 single-quad draws):**
   - `GPU rt 4` (`48×48` `fmt=97` `n=2`, 8 passes × 1 draw) takes **`1.43 ms/frame` (`180 µs/draw`)**, and ~44 small post-process passes total `~4.1 ms/frame` alongside `165–190` explicit barriers + `135` render-pass dependencies per frame. Directly validates **Track 1**.

#### P0.4 — Re-Ranked Optimization Priority After Phase 0

| Priority | Track | Affected Frame Time (Stray) | General Cross-Game Benefit | Concrete First Action |
| ---: | --- | ---: | --- | --- |
| **#1** | **Track 1 — Machlator Barrier / UCHE Flush Reduction** (`cb_host_barrier_locked`, `kBarCbStart`, `compute/blit finish`, broad `VkSubpassDependency`) | **~300 syncs/frame** (`48×48` RT alone = `1.43 ms` for 8 quads; affects all 67 RPs + 66 CS) | **Every** Machlator game | Prototype dirty-tracked host/compute/blit barriers + narrower subpass dependencies; A/B on Stray + Valheim + NMS. |
| **#2** | **Track 4A — Restore LRZ in Depth Prepass & G-buffer (`FS writes depth or has side-effects` at draw 1)** | **`13.6 ms/frame`** (`4.3 ms` prepass + `9.3 ms` G-buffer) | **Every** deferred game on Adreno 830 (Turnip fix helps Proton/DX12/Vulkan + Machlator) | Identify draw 1 shader in depth prepass & draw 490 in G-buffer; inspect Machlator SPIR-V (`NonWritable`/discard) AND Turnip `tu_lrz.cc` (`TODO: fix for gpu-direction-tracking case`). |
| **#3** | **Track 3 — Enable UBO / Vectorized Constant Loads & Shrink `ir3` Preambles (`pic=439–593`, `ep=0`, `num_ubos=0`, 51 scalar `ldg.u32 ..., 1`)** | **`21.7 ms/frame`** (G-buffer + Shadow + Prepass, `2,200+` draws, `~20M` verts) | **Every** Machlator game on Turnip/Adreno | Audit why `air_lower_interface.cpp`'s UBO path yielded `num_ubos=0` on UE4 shaders; coalesce adjacent scalar BDA `ldg` into `vec4` (`ldg.u32 ..., 4`) and check `Early Preamble` (`ep=1`). |
| **#4** | **Track 4B — Occlusion Queries (`129/frame` `PRECISE_BIT`) + Stencil LRZ Writes (`0.92 ms`)** | **~1–2 ms/frame** | Machlator + Turnip | A/B dropping `PRECISE_BIT` / batching visibility copy; check Turnip `tu6_stencil_written_based_on_depth_test` for `depth_write=0, zfail==pass`. |
| **Demoted** | **Track 2 (UBWC + GMEM/sysmem) & Track 5 (Driver swap)** | **<0.4 ms/frame** | — | Big RTs already use UBWC; default Turnip autotune already beats forced GMEM by +31% and matches forced sysmem; 26.3.1 / `armada-turnip` / `gungnir` are within ≤1.1%. Keep only Linux `shader_cache/driver_cache` detection fix (`game_runner.cpp:1933`). |

---

### Phase 1 — High-ROI General Attack Surfaces (Prioritized by Evidence & Cross-Game Impact)

Based on the Stray logs + our proven Machlator/Turnip wins on NMS & Valheim, here are the **six general software-stack tracks** to prioritize once Phase 0 gives exact ms/frame numbers:

#### Track 1 — Eliminate Unnecessary GPU Pipeline Drains & UCHE Cache Flushes in Machlator (`~324` sync points/frame)
- **Where:** `mac-experiment/machlator/runtime/graphics/metal/` (`metal_runtime_rec_cmd_buffer.inl`, `metal_runtime_rec_draw_dispatch.inl`, `metal_runtime_submit_commit.inl`, `metal_runtime_rec_render_encoder.inl`).
- **Why this is huge and completely general:** Every Metal game under Machlator pays these barriers:
  1. **`cb_host_barrier_locked()` on every command buffer (`15/frame`):** Records `ALL_COMMANDS -> HOST` (`VK_ACCESS_MEMORY_WRITE_BIT -> HOST_READ_BIT`) at the end of *every* command buffer (`metal_runtime_submit_commit.inl:312,336`), even when no CPU-visible buffer was written or no CPU readback is pending. On Adreno/Turnip, `HOST_READ_BIT` forces a full UCHE writeback flush to RAM.
  2. **`kBarCbStart` at the start of every command buffer (`15/frame`):** Unconditionally records `ALL_COMMANDS -> ALL_COMMANDS` (`MEMORY_WRITE -> MEMORY_READ|WRITE`) at `vkBeginCommandBuffer` (`metal_runtime_rec_cmd_buffer.inl:103`), even when earlier work was already ordered or independent.
  3. **Coarse `compute/blit finish` (`64/frame`) and `blit in` (`37/frame`) barriers:** `flush_compute_writes_locked()` uses `VK_PIPELINE_STAGE_ALL_COMMANDS_BIT` and `VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT`; `xfer_begin_locked()` uses `ALL_COMMANDS -> TRANSFER` (`MEMORY_WRITE_BIT`). Tracking dirty producer stages/buffers and coalescing adjacent blit/compute barriers avoids repeated WFI + UCHE invalidations.
  4. **Over-broad external render-pass `VkSubpassDependency` masks (`134/frame`):** `deps[0]` and `deps[1]` include `VERTEX_SHADER_BIT`, `TRANSFER_BIT`, `COMPUTE_SHADER_BIT`, `DRAW_INDIRECT_BIT`, `VERTEX_INPUT_BIT` unconditionally on every pass, even simple post-process / UI / shadow passes. Narrowing dependencies using tracked dirty producer stages removes redundant WFI stalls between consecutive render passes.
- **Validation:** Measure barrier count + GPU frame time before/after on Stray (UE4), Valheim (Unity), and NMS (Forge); check zero visual corruption + `MACHLATOR_VK_VALIDATION` smoke test.

#### Track 2 — Turnip GMEM vs. Sysmem Policy & Render-Pass Bandwidth Hygiene (`67` passes, `104` stores/frame)
- **Where:** Machlator Linux host (`linux/host/host_main.cpp`, `runtime/game/game_runner.cpp`) + `metal_runtime_rec_render_encoder.inl` + Turnip (`TU_DEBUG` / `TU_AUTOTUNE_ALGO`).
- **What to investigate & fix:**
  1. **Fix Turnip detection on Linux & pick the optimal default mode:** `game_runner.cpp:1933` currently misses Turnip on Linux because `cfg.vk_driver_lib` is empty when using the system loader. Benchmark `sysmem` vs. `gmem` vs. Turnip `autotune` (`bandwidth`, `profiled`, `profiled_imm`, `prefer_sysmem`, `prefer_gmem`) across Stray, Valheim, and NMS in Phase 0 Pass C.
  2. **Preserve UBWC compression on render targets & storage images:** Investigate why Turnip logs `Image compression: ... NONE - the driver keeps it uncompressed` on large textures (`8160×8160`, `1024×1024`, `1280×605`, `512×512`). In Machlator, avoid adding `VK_IMAGE_CREATE_MUTABLE_FORMAT_BIT` or unnecessary `VK_IMAGE_USAGE_STORAGE_BIT` / incompatible format-list entries when a texture only needs sRGB/linear views or attachment+sampled usage. Keeping UBWC active on large attachments is a major Adreno bandwidth win across all games.
  3. **Honoring `DONT_CARE` loads/stores:** Check whether transient depth/stencil/color attachments are unnecessarily stored across engines (especially when GMEM binning is active).

#### Track 3 — AIR -> SPIR-V Codegen & Turnip `ir3` Register Pressure / Occupancy Optimization
- **Where:** `mac-experiment/machlator/runtime/graphics/metal/air_*.cpp` (`air_const_hoist.cpp`, `air_lower*.cpp`).
- **Why this is proven high-ROI:** On No Man's Sky, two general AIR->SPIR-V passes (`optimize/0002` uniform chain rotation + `optimize/0003` `promote_const_buffer_allocas`) cut SSR from **4.46 ms -> 0.44 ms (10× faster)** by eliminating `144/720` `ir3` register spills and lifting wave occupancy `mwpc 4 -> 16`.
- **What to do with Phase 0's `MACHLATOR_PERF_DIAG=1` shader stats:**
  1. Pull the top 10 most expensive fragment/compute shaders (by GPU ms/frame) across Stray (UE4) and Valheim (Unity).
  2. Inspect their Turnip `ir3` stats (`max_waves_per_core`, `half_regs`, `full_regs`, `spills`, `fills`, `ss_stalls`, `sy_stalls`, `instructions`).
  3. Turn recurring inefficiencies — register spills, low wave occupancy (`mwpc <= 4`), unnecessary `f16 -> f32` widening (halves Adreno 830 ALU throughput & doubles VGPRs), redundant BDA address math, or un-vectorized loads — into **general AIR->SPIR-V compiler passes**.

#### Track 4 — Adreno LRZ Preservation & Occlusion-Query Cost
- **Where:** `mac-experiment/machlator/runtime/graphics/metal/metal_runtime_rec_draw_dispatch.inl` + Mesa Turnip `src/freedreno/vulkan/tu_lrz.cc`.
- **What to investigate:**
  1. **LRZ write loss in G-buffer passes (50% of G-buffer passes in Stray):** Phase 0's `TU_DEBUG=perf` trace will show whether the `334/668` G-buffer passes losing LRZ writes actually cost ms/frame in the base/lighting passes. Inspect the 3 logged stencil draw states (`cmp=7 pass=INVERT wmask=0x01` and `cmp=2 fail/zfail/pass=ZERO wmask=0x01`, all with `depth write=0`) against Turnip's `tu_lrz.cc` (`tu6_stencil_written_based_on_depth_test`). If Turnip disables LRZ writes even when `depth_write=0` and `zfail == pass` (depth-independent stencil op — `fail=ZERO, zfail=ZERO, pass=ZERO` does not depend on the depth test), **that is a general Mesa/Turnip fix** helping every Vulkan/DX12/Metal deferred renderer on Adreno.
  2. **Precise occlusion queries (`129/frame`):** Test whether `VK_QUERY_CONTROL_PRECISE_BIT` on `MTLVisibilityResultModeCounting` (when engines only check `result > 0`, as UE4 HZB/occlusion culling does) forces extra `ZPASS` flushes or prevents LRZ/binning on Turnip.

#### Track 5 — Turnip / Mesa Driver Stack & Configuration (Cross-API: Machlator + FEX/Proton DX12/Vulkan + Native Vulkan)
- **Where:** Armada Turnip (`~/.local/share/armada/turnip/armada-turnip` Mesa 27.0.0-devel `3cab3758` vs. system Mesa 26.3.1 vs. Mesa `main`) and Armada OS defaults.
- **What to check:**
  1. Compare `armada-turnip` (`3cab3758`, Dec 16) vs. stock `Mesa 26.3.1` vs. latest Mesa `main` (via the `target-container-build` skill if newer Gen8 / Adreno 830 Turnip or `ir3` compiler optimizations landed upstream).
  2. Verify **Steam overlay Vulkan layer overhead** (`DISABLE_VK_LAYER_VALVE_steam_overlay_1=1` A/B on `steamoverlayvulkanlayer.so`).
  3. Verify **Mesa shader disk cache (`MESA_DISK_CACHE_DATABASE`)**: Stray's Machlator log shows `shader_cache/driver_cache/` was skipped (due to `turnip=false` on Linux in `game_runner.cpp:1933`) while Steam sets `MESA_DISK_CACHE_SINGLE_FILE=1` (`mesa_shader_cache_sf`).

#### Track 6 — Armada Compositor / Overlay & Memory Bandwidth (Lower Priority for 30–45 FPS GPU-Bound Games)
- **Already done:** PR #1150 (`GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` + Preset 4 `352×512`) removes 2.19 GB/s of permanent DPU scanout bandwidth across every game (`6.56 -> 4.37 GB/s` in Stray's preset-2 config).
- **Remaining Armada item (Stage 3 item 3):** `mangoapp` redraw throttling + 79-socket FD leak + `nis_steam_sharpness` journal spam (334 lines in Stray's log). Worth ~1 FPS at 85+ FPS, ~0.2–0.4 FPS at 33–43 FPS, so lower priority than Tracks 1–4 for heavy GPU-bound games.

---

## 3. Recommended Execution Order & Decision Gates

| Step | Action | Expected Effort | What We Learn / Gate |
| --- | --- | --- | --- |
| **Step 1 (Data capture — ✅ DONE 2026-12-20)** | Collected GPU-profiled + Turnip `u_trace` captures and zero-code A/B sweep on Stray (`1332010`) on `odin3` (see **Phase 0 Results** above). | Done | Accounted for 95%+ of the `30.2 ms/frame` GPU budget, captured `IR3` assembly for the top 4 pipelines, ruled out driver version / forced GMEM / UBWC / `ir3` spills, and identified **Barriers (#1)**, **LRZ kill at draw 1 (#2)**, and **giant `num_ubos=0` preambles (#3)** as the real targets. |
| **Step 2 (Track 1 + Track 3 — ✅ TESTED 2026-12-20)** | (a) **Track 1 (Barriers):** Tested cutting explicit barriers nearly in half (`189.6 -> 91.6/frame`: deferred compute/blit flushes across `endEncoding`/render-pass begin, conditional `cb_host_barrier_locked`, skipped `kBarCbStart`, dropped `deps[1]`). **Result: 0.0–0.1 ms/frame net gain (`33.73–34.76` off vs `33.86–33.91` on; `48×48` RT stayed `1.43 ms`)** — Turnip already coalesces adjacent idle flushes and the `48×48` cost is pass/fragment work, not barriers! Reverted barrier patch (no benefit, unnecessary hazard risk). (b) **Track 3 (AIR->SPIR-V StageArgs vectorization + Linux `driver_cache`):** Replaced per-slot 64-bit `OpIAdd` + `OpConvertUToPtr` in `bind_parameters()` with a single shared `Block { NonWritable uint[] }` deref (`emit_stage_args_word()`, `patches/common/optimize/0001`, shader cache `v71`) + Linux `VK_DRIVER_FILES` Turnip `driver_cache` detection (`patches/common/optimize/0002`). **Result:** Turnip/NIR now emits 128-bit `ldg.u32 g[r+256], 4` vector loads instead of 20–30 scalar `ldg.u32 ..., 1` + 64-bit carry adds, shrinking hot preambles **15–30%** (G-buffer FS `pic` `583 -> 416–445`, CS `1dd9fba6` `310 -> 243`, `7113aec9` `179 -> 153`, `084daeec` `188 -> 161`), improving Stray busy-scene FPS **`32.9–33.1 -> 33.54–34.76 FPS` (+2–5%)** with clean visuals and `driver_cache` active. (c) Also tested Machlator's existing `kExpRelaxedMath` (FP16 fragment pass) on Stray: **−0.2 ms/frame and severe visual corruption** — rejected/reverted. | Done | **Track 1 is empirically closed (barriers are NOT the bottleneck on Adreno 830/Turnip).** **Track 3's StageArgs vectorization + Linux `driver_cache` are kept as clean upstreamable patches (`patches/common/optimize/0001–0002`).** Next high-leverage target is **Track 4A (LRZ killed at draw 1 of the `4.3 ms` depth prepass & draw 490 of the `9.3 ms` G-buffer = `13.6 ms/frame`)**. |
| **Step 3 (Track 4A — ✅ TESTED & CLOSED 2026-12-20)** | Root-caused `FS writes depth or has side-effects (TODO: fix for gpu-direction-tracking case)` in Armada Turnip's `src/freedreno/vulkan/tu_lrz.cc:1388–1395` (`3cab3758`): Stray's draw 1 of the depth prepass (and draw ~569 of G-buffer) uses a `DepthReplacing` (`writes_pos=1, no_earlyz=0, zwrite=1, op=3`) shader while `prev_direction == TU_LRZ_UNKNOWN` under GPU direction tracking, causing `tu_lrz_invalidate()` to kill LRZ for the whole pass. Also found a real A8XX bug in `tu_lrz.cc:852` (`FIXME hard-coding A7XX here and below is wrong!` reading `fd_lrzfc_layout<A7XX>::br_cur_buffer` / `depth_clear_val` at wrong offsets on A830 when `reuse_previous_state` is true in sysmem). Built patched `armada-turnip` in Fedora podman on `odin3` (patch saved in `artifacts/turnip-lrz-experiment/0034-tu-lrz-preserve-lrz-on-fs-depth-and-a8xx-fc-layout.patch`, `check_flatpak_portable` OK). **Results (`artifacts/perf-capture/t4a-stray-ab.json`, `t4a-nolrz-ab.json`, `t4a-abba-v2.json`):** (1) Patched Turnip cleanly restored `LRZ=true` on **both** depth prepass and G-buffer (`0` LRZ invalidations, visually clean). (2) However, **the `TU_DEBUG=nolrz` ceiling test proved LRZ as a whole is worth only ~0.6 FPS on Stray** (`nolrz` `33.22 FPS` vs stock `33.82 FPS`, `G-buffer` `8.99 vs 9.12 ms`, `prepass` `4.18 vs 4.29 ms`, `shadow` `8.00 vs 7.66 ms`) because UE4 already runs a full Z-prepass (`depth_cmp=EQUAL` in G-buffer, which Turnip hardware skips LRZ for anyway!) and shadow maps are already `LRZ=true`. (3) Clean ABBA of stock vs. patched Turnip (`t4a-abba-v2.json`): stock `33.70 / 34.44` (mean **34.07 FPS**) vs. `lrz_v2` `33.59 / 33.77` (mean **33.68 FPS**, −0.39 FPS within thermal/scene noise). **Not worth shipping to Armada Turnip** for Stray's FPS (note: the A8XX `fd_lrzfc_layout<CHIP>` fix in `tu_lrz_before_sysmem_br` is a genuine correctness fix for A8xx sysmem LRZ reuse, saved in `artifacts/turnip-lrz-experiment/`). | Done | **All major software-stack bottlenecks on Stray are now measured & bounded:** barriers (~0 ms), GMEM/sysmem (autotune already optimal; forced GMEM −23.7%), driver version (≤1.1%), UBWC (already active on big RTs), `ir3` spills (0 spills, `mwpc=12–16`), LRZ (~0.6 FPS total ceiling). The remaining `29.0–29.7 ms/frame` on Stray is genuine UE4 workload (`~20M` vertices/frame across G-buffer `9.1 ms` + `6144×2048` shadow atlas `7.5 ms` + Z-prepass `4.2 ms` + `2.3 ms` compute + `0.75 ms` SGSR 2). |
| **Step 4 (Track 4B — Optional)** | `VK_QUERY_CONTROL_PRECISE_BIT` A/B (`129/frame`) and `stencil write based on depth test` (`0.92 ms` total across small decal passes) — low ceiling (<0.5 ms). | Optional | Only pursue if a non-UE4 game shows higher query/stencil-LRZ cost. |

---

## 4. What Data Is Missing & How to Collect It

The existing `20261220-175311-stray` capture **is useful**: it confirms pure GPU saturation (`999.8 ms/s`, `1100 MHz`, `0.0 ms` CPU starvation, `0.00 ms/s` gamescope) and its Machlator log exposes the 324 barriers/frame, 104 attachment stores/frame, 50% LRZ write loss, 129 precise occlusion queries/frame, uncompressed RTs, and the Linux Turnip-detection bug.

What it **lacks** is per-pass GPU time and per-shader `ir3` stats (because `MACHLATOR_PERF_DIAG=1` and `TU_DEBUG=perf` were off). Before editing any runtime/driver code, collecting **one short follow-up capture** on a static GPU-bound Stray scene (and optionally one GPU-bound FEX+Proton DX12/Vulkan game if you also want cross-API Turnip data) with:
- `MACHLATOR_PERF_DIAG=1`
- `TU_DEBUG=perf MESA_GPU_TRACES=print TU_GPU_TRACEPOINT=-all,render_pass`
- plus quick 30 s A/Bs (`TU_DEBUG=sysmem` vs. default vs. `TU_DEBUG=gmem`)

will give exact milliseconds per pass so we attack the biggest real bottleneck first.





