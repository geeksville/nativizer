# Plan: Len's Island (1335830) Performance Analysis & Optimization Plan on Odin 3

**Date:** 2026-12-20  
**Evidence analyzed:**
- `artifacts/perf-capture/20261220-210343-len-s-island/` (104 logger samples + 30 s steady-state boot-screen snapshot `20261220-210448-boot`, `--gpu-profile --turnip-trace`, no controller input)
- `artifacts/perf-capture/20261220-210343-len-s-island/logs/machlator_run.log` (full Machlator `0.5.20` + `optimize/0001–0002` GPU profile, `IR3` assembly dumps, Vulkan call accounting, `MLR_MESA` warnings, `Geometry top`, `LRZ stencil`, `Present`)
- `artifacts/perf-capture/20261220-210343-len-s-island/logs/mesa_gpu_trace.txt` (63 complete frames / 2,841 Turnip `u_trace` render passes)
- `artifacts/perf-capture/20261220-210343-len-s-island/shaders/` (16 hot MSL source + SPIR-V pairs pulled from `machlator_2026-12-20_13-03-48_shaders/`)
- Phase 2 sessions (2026-12-20, same boot screen): `20261220-234348-len-s-island` (snapshot `p2-sysmem`, GPU profile with sorted PSOs + `GPU pass PSOs` + automatic shader dumps), `20261220-234723-len-s-island` (hot-pipeline full IR3 for the 3 RP#20 workhorses + `machlator_texdump` of the third pair; `logs/machlator_full.log`), `20261220-234951-len-s-island` (`machlator_skip_passes` per-shader A/B). Structured summary: `artifacts/perf-capture/phase2-lens-island-shaders.json`
- `doc/plans/odin3-gpu-bottleneck-plan.md` (prior Stray UE4 findings on the same Odin 3 stack) and `mac-experiment/machlator/` + `armada-turnip` / `gungnir` Turnip sources (`tu_autotune.cc`, `tu_lrz.cc`, `ir3_legalize.c`).

**Goal:** Explain **exactly** why Len's Island runs at **16.7 FPS (60.8–61.6 ms/frame)** on Odin 3's Adreno 830 (`1100 MHz`), separate **stack/driver/translator bugs** (general cross-game fixes) from **game-side Unity shader/asset pathology**, and lay out a concrete, measurement-gated optimization plan.

---

## 1. Executive Summary

Len's Island on its untouched boot screen is **100% GPU-bound at 16.7 FPS (`~61.3 ms/frame`)** on Adreno 830 pinned at `1100 MHz` (`100.0%` max-OPP residency, `66.1 °C` GPU, `61.1 °C` CPU). Everything above the GPU is completely idle/healthy:

| Layer | Measured value (`20261220-210448-boot`) | Verdict |
| --- | --- | --- |
| Frame rate | **16.7 FPS** (`stats.pipe` & DRM flips/s both `16.7`, extra flips `+0.03/s`); Machlator `16.25 fps` (`61.6 ms/frame`) | Pure GPU limit; no flip inflation or frame drops |
| Game GPU busy (`drm-fdinfo`) | **1000.8 ms/s (100.1% of wall)**; `GPU gaps = 0.0 ms/frame (0.0%)` | GPU pipeline is 100% full every ms |
| Game CPU | **0.67 / 8 cores** (`MainThread 16%`, `UnityGfxDeviceW 14%`, 7 `Job.Workers` ~5% each, `CVDisplayLink 1%`) | Massive CPU headroom; not CPU-bound |
| Machlator runtime / stalls | `waitUntilCompleted = 0`, `pipeline compile = 0 ms`, `AIR->SPIR-V = 0 ms`, `recording lock waited = 0.0 ms`, `present call = 0.49 ms`, `barriers = 17/frame` (tiny!), `occlusion queries = 0` | Machlator CPU/sync/present path is clean |
| Compositor / Overlay | `gamescope GPU = 0.00 ms/s` (direct UBWC scanout), `mangoapp GPU = 0.23 ms/s` | Zero compositor bottleneck (PR #1150 removes the blank 2.19 GB/s overlay plane) |
| Compute / MetalFX | Compute `0.02 ms/frame` (2 dispatches), MetalFX `0` encodes | **99.97% of the 61.3 ms frame is graphics render passes** |

### The 5 Render Passes That Own 91% of the 61.3 ms Frame

Inspecting one complete frame in `mesa_gpu_trace.txt` (Frame 1743: `60.76 ms` across 45 render passes) alongside Machlator's `GPU top` and the 16 dumped MSL shaders reveals the entire Unity 2021.3 Built-in Deferred + Forward pipeline:

| # | Pass (Frame order) | RT & Format | `u_trace` ms (Machlator ms) | % of frame | Draws / Verts | Turnip mode & binning | What Unity is actually drawing |
| ---: | --- | --- | ---: | ---: | ---: | --- | --- |
| **1** | **RP#20** (Forward lit + Deferred Dir Light + Sky) | `0x100004b3` `1920×1080` `RGBA16F` + `D32S8` (`load=1`, `0/12/12` B/px) | **31.97 ms** (`31.37–32.94 ms`) | **52.6%** | **961 draws**, `294.8k verts` (`306.7 v/draw`) | **GMEM `3×(1920×384)`**, `cb=globally disabled`, `lrz_woff@1='Stencil may kill fragments'` | Draw 0: Deferred Directional Light (`fs:64f61234b801`, 1 quad); Draw 1: TOD Sky (`vs:76e7be65a92a`, 1 dome); **Draws 2..960 (~959 draws, ~294k verts): forward-lit grass/foliage/transparents!** |
| **2** | **RP#3** (Grass/Foliage cutout depth/alpha pass) | `0x100004b5` `1920×1080` `BGRA8_sRGB` + `D32S8` (`load=1`, `0/8/8` B/px) | **9.98 ms** (`9.78–10.28 ms`) | **16.4%** | **754 draws**, `231.2k verts` (`306.6 v/draw`) | **sysmem**, `lrz_woff@1='Depth write + blending'` | Grass (`vs:5334b5a99409+fs:a1ac3725e839`) + Foliage (`vs:781412fc5464+fs:71b6d408b30f`). **`vs:5334b5a99409` executes an unconditional 200-iteration `_BendData[200]` + `_BendDataSquare[200]` loop per vertex!** |
| **3** | **RP#2** (Opaque G-buffer) | `0x100004b5` `1920×1080` 4×Color + `D32S8` (`clear=24`, `store=24` B/px) | **5.79 ms** (`5.68–5.95 ms`) | **9.5%** | **1,020 draws**, `2,584k verts` | **GMEM `6×(960×384)`**, `cb=globally disabled`, `LRZ=true` | Terrain 4-splat G-buffer (`vs:f9c4da092f1a+fs:703d5ff80203` / `c723c09e84d2`, 9 tex samples each) + static meshes |
| **4** | **RP#18** (Directional Shadow Map) | `0x100004bb` **`8192×8192`** `D16_UNORM` (`2/0/2` B/px) | **5.02 ms** (`4.93–5.19 ms`) | **8.3%** | **215 draws**, `1,027k verts` | **GMEM `14×(1248×4096)`**, `cb=partial LRZ fast clear`, `LRZ=true` | Cascaded shadow atlas rendered at **8192×8192** (`vs:852b2801ffb1` / `93ec562edf72` instanced trees/props) |
| **5** | **RP#19** (NGSS Screen-Space Soft Shadows) | `0x100004bc` `1920×1080` `RGBA8` (`4/0/4` B/px) | **2.34 ms** (`2.30–2.41 ms`) | **3.8%** | **1 draw** (fullscreen quad) | **sysmem** (`Too few draws to tune`), `LRZ=false` | `fs:d4dee17c8195`: Next-Gen Soft Shadows (NGSS) 2-loop PCF filter (`NGSS_TEST_SAMPLERS_DIR` + `NGSS_FILTER_SAMPLERS_DIR`) sampling the `8192×8192` shadow map |
| **6** | **All other 40 passes** (6× `128²` + 6× `256²` point-light cubemaps, deferred local lights, bloom, post-process, UI, present) | various | **5.66 ms** | **9.3%** | ~454 draws | mostly `sysmem` (`Too few draws to tune`) | Well-behaved (`128²`×6 = `0.48 ms`, `256²`×6 = `0.36 ms`, bloom 11 passes = `0.44 ms`, present = `0.09 ms`) |
| | **Total** | | **60.76 ms** | **100%** | **3,404 draws**, **5.27M indices** | `72.3%` GMEM (`43.9 ms`) / `27.7%` sysmem (`16.8 ms`) | |


---

## 2. Deep-Dive Findings (Root Causes Ranked by Evidence)

### Finding 1 (HUGE — General Turnip / Autotune Bug): `armada-turnip` Forces Multi-Tile GMEM on a 32 ms Split Load+Store Pass (`RP#20`), Likely Adding **10–18 ms/frame**

Look at the smoking-gun comparison between **RP#20** and **RP#3**:

- **RP#3** (`0x100004b5`, `1920×1080` `BGRA8 + D32S8`, `load=1`, **754 draws**, **231,198 verts** = **306.6 verts/draw**): Turnip ran it in **sysmem** → **`9.98 ms`**.
- **RP#20** (`0x100004b3`, `1920×1080` `RGBA16F + D32S8`, `load=1`, **961 draws**, **294,774 verts** = **306.7 verts/draw**): Turnip ran it in **3-tile GMEM (`3× 1920×384`) with `cbDisableReason=globally disabled`** → **`31.97 ms`!**

Notice three concrete facts:
1. Both passes have the **exact same vertex-per-draw density (`306.7` vs `306.6` verts/draw)** — `RP#20` has only **1.27×** the vertices and draws of `RP#3`, yet costs **3.20×** the GPU time (`31.97 ms` vs `9.98 ms`)!
2. On **Adreno 830**, concurrent binning is globally disabled (`cbDisableReason=globally disabled` in `u_trace`). When `armada-turnip`'s default autotuner routes a multi-tile `LOAD+STORE` vertex-heavy pass (`RP#20`: 3 tiles, `961` draws, `295k` verts; `RP#2`: 6 tiles, `1,020` draws, `2.58M` verts; `RP#18`: 14 tiles, `215` draws, `1.03M` verts) into **GMEM**, Turnip pays:
   - A **serial hardware binning pass** (re-running the heavy Binning VS — including any 200-iteration grass loop — before tile 0 even begins),
   - **Per-tile vertex shader replay** across every tile the mesh touches (up to 3× on `RP#20`, 6× on `RP#2`, 14× on `RP#18`),
   - **Full-screen GMEM unresolve + resolve bandwidth** on `RP#20` (`12 B/px` load + `12 B/px` store ≈ 50 MB/frame) even though the targets already live in sysmem,
   - **The exact same failure mode measured on Stray Phase 0 (`TU_DEBUG=gmem` regressed Stray by −23.7% / +10.1 ms/frame)**.
3. **Why did `armada-turnip` pick GMEM here when it picked sysmem on Stray?**
   - `armada-turnip` (`Mesa 27.0.0-devel` `3cab3758`) does **not** have `TU_AUTOTUNE_ALGO=hybrid` (verified via binary strings: only `bandwidth`, `profiled`, `profiled_imm`, `prefer_sysmem`, `prefer_gmem`).
   - Meanwhile, **`user:gungnir`** (`mesa-cad5ef55`, already installed on `odin3`!) implements `algorithm::HYBRID` as its default specifically for Adreno 830 (`tu_autotune.cc:1950–2040`), whose exact rules route **all three** of Len's Island's multi-tile heavy GMEM passes (`RP#20` 3-tile `has_load` + 961 draws, `RP#2` 6-tile 1020 draws, `RP#18` 14-tile 215 draws) to **SYSMEM**, while keeping single-tile passes in GMEM.
   - **Caveat to verify empirically:** `RP#20` is `1920×1080` `RGBA16F` + `D32S8` (`12 B/px`) with grass overdraw and `lrz_woff@1`. GMEM keeps overdraw in 12 MB on-chip SRAM at the cost of 2×–4× VS replay; SYSMEM runs VS **1×** at the cost of DRAM overdraw traffic. A zero-code 30 s A/B (`TU_DEBUG=sysmem` and `user:gungnir` HYBRID) will measure the exact ms delta of `RP#20`, `RP#2`, and `RP#18` immediately.


---

### Finding 2 (HUGE — Translator + Game Shader Interaction): The 200-Iteration Per-Vertex Grass-Bending Loop (`vs:5334b5a99409`) Pays Heavy 64-Bit BDA Overhead Every Iteration

Inspecting the dumped MSL (`0005_xlatMtlMain_vs_5334b5a9940972b3.air.bc`) and its `IR3` disassembly (`vs:5334b5a99409+fs:a1ac3725e839`) uncovered why `RP#3` takes **10.0 ms** (and likely why `RP#20` takes **32.0 ms**):

1. **Game shader pathology:** Unity's grass shader (`VGlobals_Type`, total size `~6.7 KiB`) contains two 200-element uniform arrays, `float4 _BendData[200]` and `float4 _BendDataSquare[200]`, and runs an **unconditional `while (i < 200)` loop per vertex** (even on the boot screen):
   - `231,198` verts in `RP#3` × `200` iterations = **`46.2 million` loop iterations/frame** (`2.54 billion` ALU/SFU ops + `92.5 million` 128-bit loads/frame) — **in `RP#3` alone!**
   - If the `294,774` verts in `RP#20` run a forward-lit variant of this same grass shader in 3-tile GMEM (Binning VS + up to 3× Rendering VS), that multiplies to **`~120–240 million` loop iterations/frame**!
2. **Machlator AIR→SPIR-V / Turnip codegen penalty inside that loop (`air_lower_memory.cpp:1760–1817`):**
   Look at the actual `IR3` generated for lines 154–171 of `vs:5334b5a99409` **inside the 200-iteration inner loop**:
   ```asm
   l218:
     mov.u32u32 r54.x, c16.z            ; load guard mask (shared)
     shlm r54.x, 2, r53.w, r54.x        ; (i << 2) & mask
     shl.b r54.x, r54.x, 2              ; * 4 bytes
     add.u r54.y, c16.x, r54.x          ; 64-bit BDA low add
     cmps.u.lt hr48.x, r54.y, c16.x     ; 64-bit carry flag!
     ashr.b r54.x, r54.x, 31            ; sign-extend! (dyn_signed=true!)
     cov.u16s32 r48.y, hr48.x           ; convert carry to u32!
     add.u r54.x, c16.y, r54.x          ; 64-bit high add
     add.u r54.x, r54.x, r48.y          ; + carry
     add.u r53.w, r53.w, 1              ; i++
     cmps.s.ge up0.x, r53.w, 200
     (ss)mov.u32u32 r5.y, r54.y         ; copy shared -> GPR (needed by ldg!)
     mov.u32u32 r5.z, r54.x
     (rpt5)nop                          ; 6 STALL CYCLES BEFORE EVERY ldg!!
     ldg.u32 r5.w, g[r5.y+256], 4       ; global memory load (NOT constant cache!)
     ldg.u32 r8.x, g[r5.y+3456], 4      ; global memory load (NOT constant cache!)
     (sy)add.f ...                      ; FULL SY MEMORY STALL EVERY ITERATION!
   ```
   **Four general Machlator/Turnip codegen inefficiencies stack here:**
   - **(a) `dyn_signed = true` on a masked non-negative offset (`air_lower_memory.cpp:1789–1817`):** Because `is_nonneg()` cannot prove `u_xlati9` (`0..199`) is non-negative, it emits `OpSConvert` + 64-bit signed carry-add (`9` extra instructions per iteration!) and prevents Turnip's 32-bit unsigned `ldg.a.u32 g[base + off32]` form. Yet line 1789 **already masks `words` with `bv.guard_mask`** (`OpBitwiseAnd`): whenever `(bv.guard_mask & 0xE0000000u) == 0`, `masked << 2` is guaranteed positive and `< 2 GiB`, so `dyn_signed` can be cleared cleanly for **every guarded dynamic buffer index in every Machlator shader**!
   - **(b) Global `ldg.u32` instead of constant-cache UBO `ldc.u32`:** `VGlobals` is a `~6.7 KiB` `constant [[buffer(0)]]`. On Turnip, `vk_context.cpp:1106` disables `ubo_cbuffers_` globally (`driver_is_qualcomm_` only, citing push-descriptor overhead on 1,500 simple draws/frame in Lies of P). Because `ldg.u32` reads global memory into GPRs (forcing `(ss)` + shared→GPR `mov` + `(rpt5)nop` = 6 stall cycles per iteration and `(sy)` memory stalls), a shader that **loops 200× over a small `constant` buffer** pays a massive penalty compared to constant-cache `ldc.u32` into shared registers. Enabling `ubo_cbuffers_` selectively (only for shaders with dynamically-indexed loops over `constant [[buffer(0..7)]]`) avoids the 1,500-push tax while giving looped uniform reads full constant-cache speed!
   - **(c) `early_preamble = false` (`ep=0`) on 100% of Machlator shaders:** Verified in `ir3_legalize.c:2561`: Adreno 830 has `has_early_preamble = True`, but `ldg.u32` in the preamble uses GPRs (`r0..r47`), setting `gpr_in_preamble = true` and disqualifying early preamble on every shader.
   - **(d) Unfolded `(x * 6) / 6` integer division in `fs:71b6d408b30f` (RP#3 instanced foliage FS):** `0008_xlatMtlMain_fs_71b6d408b30f9375.air.bc` lines 60–61 emit `u_xlati0 = u_xlati0 * 0x6; ... [u_xlati0 / 6]`. Because Machlator's MSL→AIR→SPIR-V did not fold `(x * C) / C -> x`, Turnip compiled a **20-instruction software divide-by-6** (`mull.u`, `madsh.m16`, `mul.u24 0xaaab`, `mul.s24 0x2aaa`, `sad.s32`) **per pixel**, bloating a 15-instruction alpha-test shader to `106` instructions (`68 nops`, `ecsos_SY=126`).


---

### Finding 3 (MEDIUM — Real Turnip `LRZ` Bug on Read-Only Stencil Draws): `tu_lrz.cc:1504` Kills RP-Wide LRZ Writes on Draw 0 of `RP#20`

The `MLR_MESA` log fires **1,141 LRZ warnings per 10 s (~7 per frame)**, directly hitting the two biggest render passes:

1. **`RP#20` (`31.97 ms`, `0x100004b3`):** `lrz_woff@1 = 'Stencil may kill fragments'` (`163×/10s`, once per frame).
   - **Why it fires (`tu_lrz.cc:1494–1506`):** Draw 0 of `RP#20` is Unity's Deferred Directional Light (`vs:88a5f3fcb0e2+fs:64f61234b801`), a fullscreen quad with **stencil test enabled** (`cmp != ALWAYS` to skip sky pixels) and **`z_write_enable = false`**. Yet Turnip's `tu_lrz.cc:1504` unconditionally disables LRZ writes for the **entire rest of the render pass**:
     ```cpp
     if (cmd->vk.dynamic_graphics_state.ds.stencil.test_enable) {
        bool frag_may_be_killed_by_stencil = ...;
        if (frag_may_be_killed_by_stencil) {
           tu_lrz_disable_write_for_rp(cmd, "Stencil may kill fragments");
        }
     }
     ```
   - **Why this is a general Mesa/Turnip bug:** Because Draw 0 has `z_write_enable == false`, it does **not** write depth or LRZ — it cannot make LRZ diverge from the depth buffer. Calling `tu_lrz_disable_write_for_rp()` poisons Draws 2..960 (the ~959 forward-rendered grass/foliage draws with `295k` verts that DO write depth), preventing earlier grass draws from updating LRZ to reject later occluded grass draws!
   - **Fix check in `tu_lrz.cc:1504`:** Gating on `if (frag_may_be_killed_by_stencil && z_write_enable)` stops read-only stencil-tested deferred lighting quads from killing LRZ writes for subsequent forward draws — a 1-line upstream Mesa/Turnip fix helping every Unity Built-in Deferred and UE4/5 game on Adreno.
2. **`RP#3` (`9.98 ms`, `0x100004b5`):** `lrz_woff@1 = 'Depth write + blending'` (`163×/10s`, `tu_lrz.cc:1539–1542`). Note that `RP#3` is a cutout pass (`discard_fragment()` already disables LRZ writes per-draw), so the ceiling here is likely small; `TU_DEBUG=nolrz` will bound it immediately.
3. **Lesson from Stray Track 4A:** Always measure **`TU_DEBUG=nolrz`** first before building any Turnip patch, so we know how much LRZ actually saves on `RP#20` and `RP#3`.

---

### Finding 4 (MEDIUM — Game / Desktop-Ultra Settings): `8192×8192` Shadow Map + NGSS (`7.36 ms`, `12.1%`) + Full `1920×1080` Native Render Resolution

Unlike Stray (`960×540` internal + SGSR 2 upscale), Len's Island renders at **native `1920×1080`** with ultra desktop shadows:
- **`RP#18` (`5.02 ms`, `8.3%`):** **`8192×8192`** directional shadow map (`67.1M` depth pixels, `128 MiB` `D16`, `14` GMEM tiles). Dropping shadows to `4096²` (4× fewer pixels) or `2048²` (16× fewer) directly shrinks both `RP#18` and `RP#19`'s texture-cache misses.
- **`RP#19` (`2.34 ms`, `3.8%`):** NGSS (`fs:d4dee17c8195`) runs two PCF sampling loops (`NGSS_TEST_SAMPLERS_DIR` + `NGSS_FILTER_SAMPLERS_DIR`) at full `1920×1080` over that `128 MiB` shadow map.
- **`1280×720` resolution probe** (via Steam `steamResolution` or Machlator render size) cleanly separates **pixel-bound** passes (`RP#19`, `RP#2`, fragment portion of `RP#20`) from **vertex-bound** passes (`RP#3` 200-iter grass VS, vertex portion of `RP#20`, `RP#18` `8192²` shadow map).

---

### Finding 5 (Confirmed NOT the Bottleneck — Do NOT Waste Time Here)

| Non-bottleneck | Exact measured proof in `20261220-210343-len-s-island` |
| --- | --- |
| **Pipeline barriers** | Only **`17.0` explicit barriers/frame** (vs `190/frame` in Stray, which gave `0.0 ms` when halved). |
| **Occlusion queries** | **`0` queries/frame** (`setVisibilityResultMode:offset: 0 times`). |
| **UBWC compression** | **100% UBWC active** on every render pass (`ubwc=y|y`, `yyyy|y`, `|y`, `y`; zero `NONE` lines). |
| **Register spills / wave occupancy** | **Zero spills (`sc=0 lc=0`)** and **maximum occupancy (`mwpc=16`, `ru=3..12`)** across every dumped hot shader. |
| **Late store actions** | Only `1.0` depth drop and `1.0` stencil drop per frame. |
| **CPU / `dispatch_semaphore` / `WaitForFences` / Present** | `WaitForFences = 61.52 ms/frame` and `dispatch_semaphore blocked 120,190 × 2163 ms/frame` are **consequences of the 61.6 ms GPU frame** (3 frames in flight: `commit to present = 179.5 ms`, `GPU gaps = 0.0 ms/frame`, CPU `0.68 cores`). |
| **Compute / Gamescope / MangoHud / PSO compiles** | Compute `0.02 ms/frame`, gamescope GPU `0.00 ms/s`, mangoapp `0.23 ms/s`, pipeline compile `0 ms`. *(Check whether `0002` Linux `driver_cache` fired — no `driver_cache` line appeared in `machlator_run.log`.)* |

---

## 3. One Data Gap to Close: What Runs in Draws 2..960 of `RP#20`?

Machlator's `g_pass_trace` (`metal_runtime_rec_render_encoder.inl:1260`) records the **first 5 unique PSOs bound in a pass**, not the most-drawn PSOs. In `RP#20` (`31.97 ms`, `961 draws`, `294.8k verts`), Draw 0 is the 1-quad Deferred Directional Light (`vs:88a5f3fcb0e2+fs:64f61234b801`) and Draw 1 is the 1-draw TOD Sky (`vs:76e7be65a92a+fs:9c7c512fad7c`), so Machlator dumped those two and **did not dump** the shaders executing Draws 2..960 (`vs:1759dee0ec43+fs:8406b0fb8c05`, `vs:4484b225e655+fs:7356cfc1d79a`, `vs:f58b0c1...`). Sorting `g_pass_trace` by draw/vertex count at `endEncoding` is a small general Machlator profiling fix that will expose the real workhorse shaders inside `RP#20` (and every future Unity/UE mixed pass).


---

## 4. Prioritized Execution Plan (Measurement-First, General Fixes Only)

All A/B tests run on the **untouched boot screen** (`focus=1335830`, `1100 MHz` 100%, 30 s snapshot after ~50 s warm-up, **zero controller input**), using Machlator's ground-truth `Frame pacing` FPS + Turnip `u_trace` per-pass ms.

### Phase 1 — Detailed Junior-Agent Execution Runbook (Zero-Code Diagnostic & Driver Sweep on Odin 3, ~20–25 min)

> **Purpose:** Self-contained, copy-pasteable runbook for a junior agent to execute Phase 1 on `odin3` (`armada@odin3`) with **zero code changes** to Machlator or Mesa. Follow the steps in exact order and verify every guard check.

#### 1. Rules & Pitfalls (READ BEFORE RUNNING ANYTHING)
1. **Zero controller input.** Do **not** run `perf_capture.py input` or press any button on the device. Every run measures the **untouched boot/title screen** once it reaches steady-state GPU saturation (`game_gpu >= 920 ms/s`, `gpu_clk=1100 MHz`, `focus=1335830`).
2. **Never use `pgrep -x machlator` to stop the game.** Machlator renames its main thread (`comm` becomes `tid_*`), so `pgrep -x machlator` returns nothing and leaves the old game alive (poisoning the next run). Always match full `args`: `ps -eo pid,args | grep "machlator-dev/machlator " | grep -v grep`.
3. **Always kill the game *after* `perf_capture.py stop --cleanup-remote`**, never before (`stop` restores `/etc/armada/game-tweaks.json` and pulls logs). Wait 3 s and confirm zero `machlator` processes remain before starting the next run.
4. **Use Machlator's `Frame pacing 10.0s` FPS + Turnip `u_trace` per-pass ms as ground truth**, not only `gamescope stats.pipe` (MangoHud standalone flips can inflate `stats.pipe`). Record both.
5. **User Turnip drivers require the `user:` prefix** in `--turnip-driver` (`user:gungnir`, `user:armada-turnip`, or `stable`). Without `user:`, Armada silently falls back to `stable`. Always check `Game-mapped Vulkan/Turnip libs:` in `report.md`.
6. **`TU_DEBUG` merging:** `tools/perf_capture.py` merges `--env TU_DEBUG=<flag>` with `--turnip-trace`'s `TU_DEBUG=perf` into `TU_DEBUG=perf,<flag>`. Confirm `TU_DEBUG=` in `report.md` (`Game env highlights:`) contains your flag after every run.
7. **Always verify clean state at the end:** `/etc/armada/game-tweaks.json` back to stock `1335830` (`turnipDriver: "user:armada-turnip"`, no temporary `env`), and `machlator-tool` restored with no `.bak-a4` left behind.

---

#### 2. Helper Shell Commands (Run From `/var/home/kevinh/development/games/nativizer`)

**Pre-flight check (run once before A1):**
```bash
# 1. Confirm no machlator process is already running on odin3
ssh -o ConnectTimeout=10 armada@odin3 'ps -eo pid,comm,args | grep "machlator-dev/machlator " | grep -v grep || echo "CLEAN: no machlator running"'

# 2. Confirm both user Turnip drivers exist on odin3
ssh -o ConnectTimeout=10 armada@odin3 'ls -la ~/.local/share/armada/turnip/'

# 3. Inspect current 1335830 entry in /etc/armada/game-tweaks.json
ssh -o ConnectTimeout=10 armada@odin3 'python3 -c "import json; d=json.load(open(\"/etc/armada/game-tweaks.json\")); print(json.dumps(d[\"games\"].get(\"1335830\"), indent=2))"'
```
Expected clean `1335830` entry: `enabled: true`, `steamCompatTool: "machlator-dev"`, `steamResolution: "Default"`, `turnipDriver: "user:armada-turnip"`, **no `"env"` key**. If a lingering `machlator` PID is found, stop it with the kill helper below first.

**Game-kill helper (run AFTER EVERY `perf_capture.py stop --cleanup-remote`):**
```bash
ssh -o ConnectTimeout=10 armada@odin3 '
pids=$(ps -eo pid,args | awk "/machlator-dev\/machlator / && !/awk/ {print \$1}")
if [ -n "$pids" ]; then
  echo "Stopping machlator PID(s): $pids"
  kill -TERM $pids 2>/dev/null || true
  sleep 4
  for p in $pids; do
    ps -p "$p" >/dev/null 2>&1 && kill -KILL "$p" 2>/dev/null || true
  done
  sleep 2
fi
ps -eo pid,comm,args | grep "machlator-dev/machlator " | grep -v grep || echo "CLEAN: game stopped"
'
```

**Standard per-run loop (after running `perf_capture.py start ...`):**
1. Wait **50 seconds** (`sleep 50`) with zero input, then run `python3 tools/perf_capture.py status`.
2. Confirm all four steady-state conditions:
   - `main_pid=<NEW_PID>` and `stack=machlator`
   - `atoms: focus=1335830`
   - `game_gpu >= 920 ms/s` and `gpu_clk=1100MHz`
   - `gamescope_gpu=0.00ms/s`
3. If `game_gpu < 900 ms/s`, `sleep 15` and poll `status` again (up to 90 s total). If it still hasn't saturated after 90 s, stop, pull logs, record the failure, and do not guess.
4. Capture the 30 s snapshot:
   ```bash
   python3 tools/perf_capture.py snapshot --label <LABEL> --seconds 30 --wait
   ```
   Confirm `snapshot state: done` and `samples=30`.
5. Stop session and pull artifacts:
   ```bash
   python3 tools/perf_capture.py stop --cleanup-remote
   ```
   Record the printed local path `artifacts/perf-capture/<SESSION_ID>/`.
6. Run the **Game-kill helper** above and `sleep 3` before starting the next run.

---

#### 3. Exact Test Matrix (Run A1 → A2 → A3 → A4, plus optional A5)

Baseline **A0** is already captured:
- **A0 (Baseline, already done):** session `20261220-210343-len-s-island`, snapshot `20261220-210448-boot` (`armada-turnip`, default autotune, `1920×1080`): Machlator **`16.25 FPS`** (`61.6 ms/frame`), `stats.pipe` `16.7 FPS`, `u_trace`: `RP#20=31.97 ms` (GMEM), `RP#3=9.98 ms` (sysmem), `RP#2=5.79 ms` (GMEM), `RP#18=5.02 ms` (GMEM), `RP#19=2.34 ms` (sysmem).

Execute the following runs in exact order:

##### Run **A1** — `TU_DEBUG=sysmem` on `armada-turnip` (Tests Finding 1: multi-tile GMEM VS replay)
- **Start command:**
  ```bash
  python3 tools/perf_capture.py start --app "Len's Island" --gpu-profile --turnip-trace \
    --env TU_DEBUG=sysmem --wait 25
  ```
- **Snapshot label:** `--label a1-sysmem --seconds 30 --wait`
- **Verify in pulled `report.md`:**
  - `Game env highlights:` contains `TU_DEBUG=perf,sysmem`
  - `Game-mapped Vulkan/Turnip libs:` contains `armada-turnip/libvulkan_freedreno.so`
  - Turnip `u_trace`: **0 GMEM passes** (100% sysmem)

##### Run **A2** — `user:gungnir` (default `TU_AUTOTUNE_ALGO=hybrid`) (Tests A830 HYBRID autotune)
- **Start command:**
  ```bash
  python3 tools/perf_capture.py start --app "Len's Island" --gpu-profile --turnip-trace \
    --turnip-driver user:gungnir --wait 25
  ```
- **Snapshot label:** `--label a2-gungnir-hybrid --seconds 30 --wait`
- **Verify in pulled `report.md`:**
  - `Game-mapped Vulkan/Turnip libs:` contains **`gungnir/libvulkan_freedreno.so`** (NOT `armada-turnip` and NOT `/usr/lib64/libvulkan_freedreno.so`)
  - `TU_DEBUG=perf`
  - Note in `u_trace` which passes `HYBRID` routed to `sysmem` vs `GMEM`

##### Run **A3** — `TU_DEBUG=nolrz` on the winning mode from A0/A1 (Tests Finding 3: LRZ ceiling)
- Pick the flag based on A1's result:
  - If **A1 (`sysmem`) beat A0 by `>= 1.0 FPS`**, run `--env TU_DEBUG=sysmem,nolrz`.
  - Otherwise (if A0 beat or tied A1), run `--env TU_DEBUG=nolrz`.
- **Start command (pick one):**
  ```bash
  # Case 1 (if A1 beat A0):
  python3 tools/perf_capture.py start --app "Len's Island" --gpu-profile --turnip-trace \
    --env TU_DEBUG=sysmem,nolrz --wait 25

  # Case 2 (if A0 beat or tied A1):
  python3 tools/perf_capture.py start --app "Len's Island" --gpu-profile --turnip-trace \
    --env TU_DEBUG=nolrz --wait 25
  ```
- **Snapshot label:** `--label a3-nolrz --seconds 30 --wait`
- **Verify in pulled `report.md`:** `TU_DEBUG=perf,...nolrz` and `u_trace` shows `LRZ=false` across passes.

##### Run **A4** — `1280×720` Resolution Probe (Separates Pixel/Fragment Cost vs. Vertex Cost)
Machlator accepts `--width 1280 --height 720` (`host_main.cpp:82–87`). Temporarily inject it into `machlator-tool` for A4 only, then restore immediately:
```bash
# 1. Back up machlator-tool and inject --width 1280 --height 720
ssh -o ConnectTimeout=10 armada@odin3 '
T=~/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator-tool
cp -a "$T" "${T}.bak-a4"
sed -i "s|exec \"\$here/machlator\" --data \"\$data\"|exec \"\$here/machlator\" --width 1280 --height 720 --data \"\$data\"|" "$T"
grep "exec " "$T"
'

# 2. Start A4 on the same driver/mode as A0 (armada-turnip default) for a 1:1 comparison
python3 tools/perf_capture.py start --app "Len's Island" --gpu-profile --turnip-trace --wait 25
# ... run standard per-run loop with --label a4-720p --seconds 30 --wait, then stop + kill game ...

# 3. IMMEDIATELY restore machlator-tool and verify
ssh -o ConnectTimeout=10 armada@odin3 '
T=~/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator-tool
mv -f "${T}.bak-a4" "$T"
grep "exec " "$T"
'
```
- **Verify in pulled `logs/machlator_run.log` & `report.md`:**
  - Startup line says `Render resolution (game screen): 1280x720` AND `u_trace` render passes show `1280x720` (if Unity overrode the window back to `1920x1080` from `.machlator_defaults.dat`, record that fact explicitly and do **not** hand-edit `.machlator_defaults.dat` without backing it up first).
  - If `1280x720` took effect: compare each pass ms vs A0 (`2.25×` pixel ratio) — ~2× drop = **fragment/pixel-fill bound**; flat (±15%) = **vertex/geometry bound** or fixed-res `8192×8192` shadow map.

##### Run **A5** (Optional — ONLY run if A1 `sysmem` was SLOWER than A0)
- **Start command:**
  ```bash
  python3 tools/perf_capture.py start --app "Len's Island" --gpu-profile --turnip-trace \
    --env TU_DEBUG=gmem --wait 25
  ```
- **Snapshot label:** `--label a5-gmem --seconds 30 --wait`
- **Verify:** `TU_DEBUG=perf,gmem` in `report.md` and `u_trace` shows `RP#3` running in GMEM.

---

#### 4. Result Extraction & Deliverable (Run After All Runs Complete)

Write a short Python extractor over the pulled session directories (`A0` = `20261220-210343-len-s-island`, plus your new `A1`–`A4` and optional `A5`) to produce:
1. **`artifacts/perf-capture/phase1-lens-island-ab.json`** (git-ignored)
2. A new **`### Phase 1 Results`** subsection appended right below this runbook in `doc/plans/lens-optim.md`.

**Every run row in the table & JSON must include:**
- Session ID & snapshot label
- Actual Vulkan driver mapped (`armada-turnip` vs `gungnir` vs system) & actual `TU_DEBUG` env from `report.md`
- Actual render resolution seen in `u_trace` (`1920x1080` vs `1280x720`)
- **Ground-truth FPS** (last steady-state `Frame pacing 10.0s:` line in `logs/machlator_run.log`) + GPU ms/frame
- `gamescope stats.pipe` FPS, DRM flips/s, `game_gpu ms/s`, `gpu_freq MHz` residency, `GPU temp C`
- Per-pass `u_trace` mean ms + mode (`GMEM` / `sysmem`) for all 5 major passes:
  - **RP#20** (`att=2, load=12/store=12`, `~961` draws — Forward/Lit)
  - **RP#3** (`att=2, load=8/store=8`, `~754` draws — Grass/Foliage cutout)
  - **RP#2** (`att=5, clear=24/store=24`, `~1020` draws — Opaque G-buffer)
  - **RP#18** (`8192x8192 att=1`, `~215` draws — Directional shadow map)
  - **RP#19** (`att=1 d=f, clear=4/store=4`, `1` draw — NGSS soft shadows)
  - Plus total `GMEM ms` vs `sysmem ms` per frame
- **Decision-gate callouts:** explicitly state which Tracks (**L1** Turnip `HYBRID`/sysmem, **L2** Machlator VS loop codegen, **L3** `tu_lrz.cc:1504`, **L4** FP16 fragment) **PASS** or **FAIL** their gate based on the numbers.
- **Free bonus check (`driver_cache`):** inspect `snapshots/*/context.json` and `logs/machlator_run.log` from A1/A2 to check whether `VK_DRIVER_FILES` is set and whether `shader_cache/driver_cache` is active on `odin3`.

**Final Cleanup Checklist (MUST all pass before finishing):**
- [ ] Zero `machlator` processes running on `odin3`
- [ ] `/etc/armada/game-tweaks.json` entry for `1335830` is clean (`turnipDriver: "user:armada-turnip"`, no temporary `env` keys like `MACHLATOR_PERF_DIAG`, `TU_DEBUG`, `MESA_GPU_TRACES`)
- [ ] `~/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator-tool` restored (no `--width 1280 --height 720`, no `.bak-a4` file)
- [ ] `artifacts/perf-capture/phase1-lens-island-ab.json` written and `doc/plans/lens-optim.md` updated with **Phase 1 Results**
- [ ] `tools/check-no-pii.sh` exits 0

**Phase 1 Exit Gate:** Exact ms/frame for `RP#20`, `RP#3`, `RP#2`, `RP#18`, `RP#19` across `armada-turnip` / `sysmem` / `gungnir HYBRID` / `nolrz` / `720p`, plus an unambiguous Vertex-vs-Fragment split for `RP#20` (`32 ms`) and `RP#3` (`10 ms`).

### Phase 1 Results (Completed 2026-12-20 on `odin3`)

**Deliverable:** `artifacts/perf-capture/phase1-lens-island-ab.json` (full per-pass breakdown + metrics for every run). Per-pass numbers below are Turnip `u_trace` cluster totals per frame (main pass + same-signature subpasses; 63 frames A0–A3, 66 frames A4/A4b) plus Machlator's last steady-state `Frame pacing 10.0s` FPS. Every run held GPU 100% (`game_gpu ≈ 999 ms/s`, `1100 MHz` 100% residency), `focus=1335830`, `gamescope GPU 0.00 ms/s`, with **zero controller input** on the untouched boot screen.

| Run | Session / snapshot | Driver | `TU_DEBUG` | Res | Machlator `Frame pacing` | `stats.pipe` FPS | `game_gpu` ms/s | `RP#20` ms/f | `RP#3` ms/f | `RP#2` ms/f | `RP#18` ms/f | `RP#19` ms/f | `u_trace` ms/f (GMEM / sysmem) |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **A0** | `20261220-210343-len-s-island` / `20261220-210448-boot` | armada-turnip | `perf` | 1920×1080 | **16.25 FPS** (62 ms) | 16.7 | 1000.8 | **33.34** (31.96 main, GMEM) | **10.24** | 5.79 (GMEM) | 5.03 (GMEM) | 2.33 | 60.85 (44.0 / 16.9) |
| **A1** | `20261220-213940-len-s-island` / `20261220-214053-a1-sysmem` | armada-turnip | `perf,sysmem` | 1920×1080 | **22.86 FPS** (44 ms) | 23.9 | 998.9 | **15.49** (14.13 main, sysmem) | **10.25** | 4.97 | 5.97 | 2.32 | 43.10 (0.0 / 43.1) |
| **A2** | `20261220-214151-len-s-island` / `20261220-214254-a2-gungnir-hybrid` | **gungnir** | `perf` | 1920×1080 | **23.24 FPS** (43 ms) | 24.1 | 998.3 | **15.47** (14.11 main, sysmem) | **10.26** | 4.95 | 5.21 | 2.37 | 42.38 (0.0 / 42.4) |
| **A3** | `20261220-214349-len-s-island` / `20261220-214449-a3-nolrz` | armada-turnip | `perf,sysmem,nolrz` | 1920×1080 | 23.20 FPS (43 ms) | 23.9 | 998.6 | 15.45 | 10.26 | 5.00 | 5.27 | 2.33 | 42.43 (0.0 / 42.4) |
| **A4** | `20261220-214546-len-s-island` / `20261220-214635-a4-720p` | armada-turnip | `perf` | 1280×720 | 19.86 FPS (50 ms) | 20.9 | 999.4 | 27.28 (26.63 main, GMEM) | 9.94 | 3.91 (GMEM) | 4.87 (GMEM) | 1.24 | 49.69 (36.4 / 13.3) |
| **A4b** | `20261220-214758-len-s-island` / `20261220-214850-a4b-720p-sysmem` | armada-turnip | `perf,sysmem` | 1280×720 | 27.26 FPS (37 ms) | 28.5 | 998.9 | 14.21 (13.57 main, sysmem) | 9.95 | 3.14 | 5.06 | 1.24 | 36.08 (0.0 / 36.1) |

*(A4b was run as an extra follow-up because A4's default autotune still picked GMEM at 720p, so A4 alone was not a clean vertex-vs-fragment probe. A5 (`TU_DEBUG=gmem`) was skipped because A1 beat A0.)*

**Per-run observations:**
- **A1 (1080p + `TU_DEBUG=sysmem`) vs A0:** Machlator FP **16.25 → 22.86 fps (+40.7%)**, `stats.pipe` **16.7 → 23.9 (+43.1%)**. `RP#20` main pass **31.96 → 14.13 ms avg (−17.83 ms)** as the 3-tile GMEM replay becomes 1× sysmem; `RP#2` 5.79 → 4.97; `RP#18` 5.03 → 5.97 (+0.94); `RP#3` (10.25) and `RP#19` (2.32) unchanged. All 2,841 passes sysmem.
- **A2 (`user:gungnir`, HYBRID autotune) vs A1:** matches forced sysmem without forcing it — `RP#20` 14.11 ms avg (`multi-tile split sysmem`), `RP#2` 4.95 and `RP#18` 5.21 (`multi-tile vertex-heavy sysmem`), 128²/256² cubemaps `ccu-fit sysmem`; FP 23.24 vs 22.86 fps.
- **A3 (`sysmem,nolrz`) vs A1:** identical within noise (FP 23.20 vs 22.86; `stats.pipe` 23.9 both; `RP#20` 15.45 vs 15.49; total 42.43 vs 43.10 ms/f).
- **A4 (720p default) vs A0:** `armada-turnip` still chose **GMEM** for `RP#20` (2 bins `768×736`, 26.63 ms avg), `RP#2` (3 bins, 3.97), `RP#18` (4.87). FP 19.86 / `stats.pipe` 20.9 — **worse than 1080p sysmem** (22.86/23.9) despite 2.25× fewer pixels.
- **A4b (720p sysmem) vs A1 (1080p sysmem), same mode/driver:** FP 27.26 vs 22.86 (+19.2%), `stats.pipe` 28.5 vs 23.9 (+19.5%). Effect of 2.25× fewer pixels: `RP#20` 15.49→14.21 (−8.3%), `RP#3` 10.25→9.95 (−2.9%), `RP#2` 4.97→3.14 (−36.8%), `RP#19` 2.32→1.24 (−46.6%), `RP#18` 5.97→5.06 (−0.91), total 43.10→36.08 ms/f.

**Vertex-vs-Fragment split (Exit Gate):**
- **RP#3 (10.2 ms):** flat from 1080p→720p in both default (10.24→9.94) and sysmem (10.25→9.95) → **~100% vertex/geometry-bound** (200-iter `_BendData` loop / BDA `ldg` overhead; independent of pixel count).
- **RP#20 (33.3 ms GMEM default; 15.5 ms sysmem):** in sysmem, 2.25× fewer pixels saves only 1.28 ms (8.3%) → **~90% vertex/draw-bound, ~10% fragment**. The other ~17.8 ms in default mode is the multi-tile GMEM VS replay itself.
- **RP#2 G-buffer (5.8 ms GMEM / 5.0 ms sysmem):** drops 36.8% at 720p → mixed pixel/vertex (~1.8 ms pixel-fill).
- **RP#19 NGSS (2.3 ms):** drops 46.6% at 720p → **pixel/fragment-bound** (small).
- **RP#18 8192² shadow (5.0 ms):** fixed resolution, ~unchanged across 1080p/720p.

**Decision gates:**
- **L1 — PASS (highest priority).** A1/A2 gain **+40.7% / +43.0% Machlator FP** and **+43.1% / +44.2% `stats.pipe`** at 1080p (threshold ≥10% met by ~4×). `user:gungnir`'s default `HYBRID` reaches the same/better result by routing multi-tile split/vertex-heavy passes to sysmem (`multi-tile split sysmem` RP#20, `multi-tile vertex-heavy sysmem` RP#2/RP#18, `ccu-fit sysmem` cubemaps) while still permitting GMEM elsewhere. Stray Phase 0 showed `sysmem`/`gungnir` +0.5%/+1.1% vs `armada-turnip` — no regression expected. **Action:** port `HYBRID` autotune (or this multi-tile policy) into `armada-turnip`; note that at 720p `armada-turnip` still picks GMEM and loses to 1080p sysmem, so the driver policy is the primary fix.
- **L2 — PASS.** `RP#3` (10 ms) is ~100% vertex-bound and `RP#20` (~15 ms sysmem) is ~90% vertex/draw-bound; resolution reduction alone cannot fix them. **Action:** proceed to Phase 2 (sort/dump the real `RP#20` workhorse shaders) and the Machlator `air_lower_memory` non-negative-offset + selective loop UBO + `(x*C)/C` fold work.
- **L3 — FAIL.** `nolrz` (A3) is indistinguishable from A1 (FP 23.20 vs 22.86 fps; `stats.pipe` 23.9 vs 23.9; `RP#20` 15.45 vs 15.49; `RP#3` 10.26 vs 10.25). LRZ ceiling ≈ 0 ms here → **do not** build the `tu_lrz.cc:1504` fix.
- **L4 — FAIL as primary (defer).** `A4`/`A4b` show total fragment/pixel cost is only ~7 ms of the 43.1 ms sysmem frame (36.08 ms/f at 720p); `RP#20` is not fragment-ALU bound. Safe FP16 stays low priority.
- **L5 — notes.** `driver_cache` **is active** on `odin3`: `VK_DRIVER_FILES` is set (`/var/home/armada/.cache/armada-turnip/armada-turnip.json:/usr/share/vulkan/icd.d/freedreno_icd…`), and `shader_cache/driver_cache/mesa_shader_cache_sf/.../foz_cache.foz` + `index` files were updated during these runs (13:41–13:46). No action needed. In-game defaults in `.machlator_defaults.dat`: `ShadowResolution=1`, `ShadowsEnabled=2`, `QualityIndex=1`; `8192²` shadow map (RP#18, ~5.0 ms) and NGSS (RP#19, 2.32→1.24 ms at 720p) remain separate game-settings levers.

**Final cleanup checklist (verified):**
- [x] Zero `machlator` processes running on `odin3`
- [x] `/etc/armada/game-tweaks.json` `1335830` restored (`turnipDriver: user:armada-turnip`, no `env`)
- [x] `machlator-tool` restored (no `--width 1280 --height 720`, no `.bak-a4`/`.bak-a4b`)
- [x] `artifacts/perf-capture/phase1-lens-island-ab.json` written and `Phase 1 Results` added here
- [x] `tools/check-no-pii.sh` exits 0

---

### Phase 2 — Identify & Profile the Real Shaders Inside `RP#20` (if `RP#20` remains >15 ms after Phase 1)

1. **General Machlator profiling improvement (`metal_runtime_diag_gpu.inl` / `metal_runtime_rec_render_encoder.inl`):** Sort `g_pass_trace` PSOs by draw/vertex count at `endEncoding` so `GPU top` and automatic shader dumps name the 959-draw forward shaders (`vs:1759dee0ec43+fs:8406b0fb8c05`, `vs:4484b225e655+fs:7356cfc1d79a`, etc.) instead of only Draw 0/1.
2. Inspect their MSL + `IR3` assembly for the 200-iteration `_BendData` loop, `(x * C) / C` division, texture stalls, or FP16 candidates.

### Phase 2 Results (Completed 2026-12-20 on `odin3`)

**1) General Machlator profiling improvement (`patches/common/optimize/0003-metal-sort-pass-PSOs-by-use-in-the-GPU-profile.patch`).** On the refreshed dev base `42dcb28` (`machlator-dev 0.5.38-dev+g42dcb28`), `g_pass_trace` tracks per-PSO draws/vertices (from `prof_draws`/`prof_verts` deltas at pipeline changes and endEncoding), sorts the pass description heaviest-first, and logs a one-time `GPU pass PSOs` line with the top 8 PSOs and counts. `GPU top` and `dump_heavy_shaders()` now name/dump the real workhorse PSOs instead of the first two bound. Validated on the Len's Island boot screen (session `20261220-234348-len-s-island`, snapshot `20261220-234456-p2-sysmem`, `armada-turnip`, `TU_DEBUG=perf,sysmem`, 1920×1080, 24.3 FPS `stats.pipe`, GPU `999.2 ms/s`):

- `GPU top 1`: **14.06 ms/frame (32.9%)**, `draws=957 verts=294k/frame`: `[rt id=0x100004b3 fmt=97 1920x1080 ... load=1 n=1 ds=130] vs:33e86e1b0c84+fs:5c005c3d3d00 vs:450ae43c341d+fs:87e1658cd076` (was Draw 0/1 deferred light + sky in Phase 1).
- Automatic dump wrote the first two pairs (`0001`–`0004`); a hot-pipeline + `machlator_texdump` pass (session `20261220-234723-len-s-island`) dumped the third pair (`0017`/`0018`) and full **VS / Binning VS / FS IR3** for all three pipelines. MSL + IR3 artifacts live in each session's `msl/` and `ir3/`; structured summary in `artifacts/perf-capture/phase2-lens-island-shaders.json`.
- The upstreamed `patches/common/fixes/0012`–`0016` were removed from the local series, `optimize/0002` was rebased onto the new `compiler_cache_tag()` code, and `patches/common/` is now `fixes/0017` + `optimize/0001`–`0003` (clean 131/131 build, installed as `machlator-dev 0.5.38-dev+g42dcb28`).

**2) The real workhorse shaders inside RP#20 (`0x100004b3`, 961 draws / 294,774 verts):**

| # | PSO (`vs` + `fs`) | Draws | Verts | % draws / verts | Role (MSL) | `machlator_skip_passes` GPU cost (session `20261220-234951-len-s-island`) |
| ---: | --- | ---: | ---: | ---: | --- | --- |
| 1 | `vs:33e86e1b0c84 + fs:5c005c3d3d00` | 537 | 153,204 | 55.9% / 52.0% | wind-bent grass; FS = ForwardBase + 2D shadow map + SH ambient + alpha test, 2 samples | `fs:5c00` skip: GPU busy **43.1 → 35.4 ms/frame (−7.7 ms)**; RP#20 **14.07 → 6.72 ms**; FPS **23.22 → 28.27 (+21.7%)** |
| 2 | `vs:450ae43c341d + fs:87e1658cd076` | 204 | 63,480 | 21.2% / 21.5% | wind-bent grass variant (vertex SH); FS = simple ForwardBase, 1 sample, no shadow | `fs:87e1` skip: GPU busy **−3.1 ms** (40.0); RP#20 **14.07 → 11.17 ms (−2.90 ms)**; FPS **24.98 (+7.6%)** |
| 3 | `vs:d796e5dd4504 + fs:d2d359b07efc` | 188 | 49,548 | 19.6% / 16.8% | wind-bent grass variant (`unity_WorldToLight`); FS = local light + `_LightTexture0` + 4-tap cube shadow `sample_compare` | `fs:d2d3` skip: **≈ −2.7 ms** (all-three minus single skips; mixed window) |
| 4 | `vs:fbdcf5cdb42a + fs:0692dfb3338e` | 15 | 8,970 | 1.6% / 3.0% | other forward | — |
| 5 | `vs:4484b225e655 + fs:7356cfc1d79a` | 5 | 2,796 | 0.5% / 0.9% | other forward | — |
| 6 | `vs:f58b0c1644ce + fs:cacc62239d5d` | 4 | 8,586 | 0.4% / 2.9% | other forward | — |
| 7 | `vs:1759dee0ec43 + fs:8406b0fb8c05` | 3 | 3,096 | 0.3% / 1.1% | other forward | — |
| 8 | `vs:76e7be65a92a + fs:9c7c512fad7c` | 1 | 3,840 | 0.1% / 1.3% | sky | — |

Top 3 = **929/961 draws (96.7%) and 266,232/294,774 verts (90.3%)**; top 8 = 957 draws / 293,520 verts (4 more draws in later PSOs, beyond the log's top-8 cut). The earlier Phase 1 names `vs:1759dee0ec43+fs:8406b0fb8c05` / `vs:4484b225e655+fs:7356cfc1d79a` were bind-order guesses from truncated `slow GPU unit` lines — they are 3-draw and 5-draw PSOs; the three heavy ones are `33e8`/`450a`/`d796`. (RP#3's breakdown: 754 draws / 231,198 verts, `vs:5334b5a99409+fs:a1ac3725e839` = 741 draws / 216,684 verts.)

Skipping all three workhorses together (`fs:5c00 fs:87e1 fs:d2d3`) moved **23.22 → 33.74 FPS (+45.3%)** and **43.1 → 29.6 ms/frame GPU (−13.5 ms)**; RP#20 drops out of the top 4, leaving RP#3 9.94 + 8192² shadow 4.98 + G-buffer 4.93 + NGSS 2.32 + others ~7.4 ms. The per-shader skip deltas scale with vertex counts (57.5% / 23.8% / 18.6% of top-3 verts vs 57% / 23% / 20% of measured deltas): the **vertex loop**, not the FS, owns the cost (`machlator_skip_passes` is diagnostic only; picture wrong on purpose).

**3) MSL + IR3 deep-dive (sessions `20261220-234723` / `20261220-234951`, full log `logs/machlator_full.log`):**

- **All three VS stages contain the same unconditional 200-iteration `_BendData[200]` / `_BendDataSquare[200]` loop per vertex:** `while (true) { if (u_xlati9 >= 0xc8) break; ... u_xlati9 += 1; }` reading `_BendData[i].xyz/.w` and `_BendDataSquare[i].xz/.ww/.y` (MSL `0001`/`0003`/`0017`). The three VS differ only in `VGlobals` layout and epilogue (SH/vertex-light, `unity_WorldToLight`, TEXCOORD outputs); the loop is identical apart from register numbers.
- **IR3 loop body = 59 instructions, identical in all three VS and all three `Binning VS` variants:** 2× `ldg.u32` (global memory vector loads at `g[r5.y+304]` and `g[r5.y+3504]`, i.e. `_BendData` / `_BendDataSquare`), `(rpt5)nop` (**6-cycle stall**) before the loads, 1 `(sy)` memory stall, 5 `(rptN)` stalls total, one `rcp` + `sqrt` + `rsq` per iteration, and an **8-instruction 64-bit signed BDA chain** (`shlm`, `shl.b`, `add.u`, `cmps.u.lt`, `ashr.b`, `cov.u16s32`, 2× `add.u`). The Track L2 `dyn_signed` + `ldg`→constant-cache issues are present in all three.
- **Dynamic loop volume (RP#20):** 294,774 verts × 200 iterations = **58.95M iterations/frame** (top 3 = 53.25M) → **3.48B loop instruction-slots/frame** at 59 instr/iter; RP#3 adds 231,198 verts × 200 = 46.24M iterations of the same loop. Removing ~8 instructions/iter of 64-bit BDA math is ≈ 0.5–0.6B instruction-slots/frame in RP#20; constant-cache `ldc` would also remove the `(rpt5)nop` + `(sy)` stalls per iteration.
- **Driver stats:** VS `ic=440/445/413` (`cs=1248/1280/1120`), Binning VS `ic=360` (`cs=960`), FS `ic=98/43/235`; all `hru=0`, `0 half`, `ep=0` (preamble 232/250/209 VS instr). **No FP16 candidate** in RP#20 (L4 stays deferred); **no `(x*C)/C` fold** in RP#20 (FS1/FS3 have real perspective/attenuation divides; the `u_xlati0 / 6` fold remains RP#3-only `fs:71b6d408b30f`). FS samples (2 / 1 / 6, no loops) are not the bottleneck: A4b showed 2.25× fewer pixels saves only 1.28 ms of RP#20 and skip deltas track vertices.
- **Phase 2 gate: PASS.** Real RP#20 shaders identified and profiled; RP#20's 13.5 ms forward cost is the 3× `_BendData` 200-iteration VS loop (~90% vertex, ~10% pixel). Proceed to **Track L2** targeting these shaders (plus RP#3's `vs:5334`); keep L4 deferred (`hru=0`, 0 half) and ignore LRZ (A3).

---

### Phase 3 — Targeted General Software-Stack Optimizations (Gated on Phase 1)

Validate every change on **Len's Island + Stray (and/or Valheim)** to guarantee cross-game benefit with zero regressions:

#### Track L1 — Turnip A830 Autotune (`HYBRID` / multi-tile GMEM policy) — ✅ IMPLEMENTED & VALIDATED (2026-12-20)
- **Trigger:** `A1`/`A2` gains **≥ 10% FPS** (≥ 5–6 ms/frame) on Len's Island without regressing Stray (Stray Phase 0 already showed `sysmem` / `gungnir` at +0.5% to +1.1% vs `armada-turnip`).
- **Implementation:** Ported Gungnir's zero-overhead `HYBRID` autotune heuristic onto `armada-turnip` (`Mesa 27.0.0-devel` `3cab3758`, `packages/armada-turnip/patches/0034-tu-autotune-a8xx-hybrid-heuristic.patch` + `PATCHES.md`), staged on Armada branch `a8xx-hybrid-autotune` in the `armada/` submodule (fork `geeksville/armada`, commit `09e6fa15`, rebased onto `armada-os/armada` `89b95eb`; copy in `artifacts/turnip-l1-hybrid/0034-tu-autotune-a8xx-hybrid-heuristic.patch`). Defaults to `HYBRID` on `info->chip >= 8` (leaving A6xx/A7xx on `BANDWIDTH`), computes the CCU-fit threshold dynamically from `info->num_ccu * info->props.sysmem_per_ccu_depth_cache_size` (1.5 MiB on A830), and preserves `TU_AUTOTUNE_ALGO` / `drirc` overrides. Built in Armada's pinned Fedora 44 podman container on `odin3` (`check_flatpak_portable` PASS, `sha256 81c96004…`, artifact kept in `~/l1-turnip-artifact/`).
- **Cross-game validation on `odin3` (`artifacts/turnip-l1-hybrid/validation.json`, 1100 MHz):**

  | Game & scene | Stock `armada-turnip` | Patched `armada-turnip-hybrid` | Delta | Notes |
  | --- | ---: | ---: | ---: | --- |
  | **Len's Island** (`1335830`, 1080p boot, ABBA) | 16.25 / 16.31 FPS (`61.6 / 61.3 ms/f`, `RP#20` 31.96–31.98 ms GMEM) | 23.26 / 22.76 FPS (`43.0 / 43.9 ms/f`, `RP#20` 14.14 ms sysmem) | **+41.3% FPS** (mean), −18.0 ms/f | `TU_AUTOTUNE_ALGO=bandwidth` control on patched binary: 16.10 FPS (`62.1 ms/f`, `RP#20` 31.97 ms GMEM) |
  | **Stray** (`1332010`, in-game scene, 100% GPU) | 34.06 FPS (`29.4 ms/f`, G-buffer 8.49 ms) | 34.31 FPS (`29.1 ms/f`, G-buffer 8.36 ms) | **+0.7% FPS** | Keeps `1-tile heavy split gmem` in GMEM; zero regression |
  | **Valheim** (`892970`, 1366×768, ~75–81% GPU) | G-buffer 2.91 ms, GPU 11.7 ms/f | G-buffer 2.43 ms, GPU 11.2 ms/f | **G-buf −16.5%**, GPU −4.3% | 8.5k-draw G-buffer routed to sysmem; zero regression |
  | **Enshrouded** (`1203620`, 1920×1080, `droiddeck-proton 11.0-100` + FEX/wine, GPU 100% @1100 MHz) | **22.10 FPS** `stats.pipe` (21.71–22.23); DRM flips **21.67/s**; `game_gpu` 987.0 ms/s; CPU 3.90 cores; RSS 2258 MB | **24.35 FPS** `stats.pipe` (17/20 samples 24.77 then 21.94); DRM flips **22.14/s**; `game_gpu` 1002.2 ms/s; CPU 3.99 cores; RSS 3022 MB | **+10.2% FPS** (`stats.pipe`), **+2.2% DRM flips** (+0.47/s) | Single A/B (`enshrouded-stock` `20261220-224621-enshrouded` vs `enshrouded-hybrid` `20261220-224905-enshrouded`), 20 s snapshots triggered by the player pressing right-stick R3 via the new `perf_capture.py --wait-to-capture`. Stock was attached to an already-running game, hybrid was a fresh relaunch; no `u_trace`; RSS differs (2.26 vs 3.02 GB), so the flips delta (+2.2%) is the conservative read. Zero regression. |

  - **Len's Island** control/ABBA detail: `TU_AUTOTUNE_ALGO=bandwidth` on the patched binary reverted cleanly to **16.10 FPS** (`62.1 ms/f`, `RP#20 = 31.97 ms` GMEM), proving the override works and the gain is 100% from `HYBRID`.
  - **Enshrouded** captures used the new `tools/perf_capture.py snapshot --wait-to-capture` (waits for `BTN_THUMBR` = 318; see `.clinerules/skills/perf-capture/SKILL.md`), sessions `20261220-224621-enshrouded` (`enshrouded-stock`) and `20261220-224905-enshrouded` (`enshrouded-hybrid`).
- **Cleanup:** Removed temporary `l1-build` container, `~/l1-turnip-build`, and the temporary user driver `~/.local/share/armada/turnip/armada-turnip-hybrid` (re-installed only for the Enshrouded test, then removed again); `odin3` restored to stock `user:armada-turnip` and clean `/etc/armada/game-tweaks.json`; built `.so` kept in `~/l1-turnip-artifact/`.

#### Track L2 — Machlator AIR→SPIR-V Dynamic-Index & Loop Uniform Codegen — ✅ IMPLEMENTED & VALIDATED (2026-12-20)
- **Trigger:** Phase 2 confirms `RP#20`'s 3 workhorses (`vs:33e8`/`450a`/`d796`, 537/204/188 draws, 96.7% of draws / 90.3% of verts, −13.5 ms GPU when skipped) and `RP#3`'s grass (`vs:5334`, 741 draws / 216,684 verts) all run the same 200-iteration `_BendData` loop. All 3 IR3 loop bodies are 59 instructions: 2× `ldg.u32` (global), `(rpt5)nop` + `(sy)` per iteration, and an 8-instruction 64-bit signed BDA chain. (`A4b` 720p also confirmed vertex-bound.)
- **Upstream PR:** `optimize/0004`–`0005` are rebased onto `b3499a1` (`0.5.44`) and pushed as `geeksville/Machlator:pr-lens-l2` (`19431dd` + `6de3ff1`, standalone `--no-patch` build 131/131 `machlator-6de3ff1`); PR body in `doc/reports/pr-lens-l2.md` (open at https://github.com/geeksville/Machlator/pull/new/pr-lens-l2). Local dev series also rebased onto `b3499a1` (`machlator-dev 0.5.44-dev+gb3499a1`).
- **Implementation (`mac-experiment/patches/common/optimize/0004`–`0005`, base `42dcb28` during validation, clean 131/131 build, installed as `machlator-dev 0.5.38-dev+g42dcb28`; local series now on `b3499a1`):**
  1. **`optimize/0004-air-prove-nonneg-scalar-allocas-and-fold-mul-div.patch` (`kShaderCacheVersion` `71 → 72`):**
     - **Non-negative scalar alloca tracking (`air_lower_memory.cpp:is_nonneg()`):** Note that `bv.guard_mask` is a runtime SSA `OpSelect(valid, 0xFFFFFFFF, 0x3FFF)`, so the compile-time mask check proposed earlier cannot clear `dyn_signed` — the true root cause was that `msl_to_air` lowers MSL loop counters (`int u_xlati9 = 0; ... u_xlati9 += 1`) as Function-storage allocas and `is_nonneg()` rejected all `LOAD`s. Tracking non-escaping `<=32`-bit integer allocas whose stores are all non-negative proves `u_xlati9 >= 0`, restoring Turnip's 32-bit unsigned `ldg.a.u32` (loop body `59 → 55` IR3 instructions, 0 64-bit carry ops) and enabling L2.2.
     - **Algebraic fold `(x * C) / C -> x` (`air_lower_ops.cpp:lower_binop()`):** For non-zero integer constants `C != -1`, traces through direct single-block scalar alloca `store → load` pairs; eliminates the software divide-by-6 in Unity HLSLcc instanced shaders (`fs:71b6d408b30f`: **`ic=106 → 64`**, `nc=68 → 41`, `ru=6 → 5`).
  2. **`optimize/0005-metal-selective-uvec4-loop-UBO-on-Turnip.patch` (cache variant bit `16384`):**
     - Enables push-descriptor UBOs (`kUboSet`) on Turnip in a **selective mode** (`ubo_cbuffers_dyn_only()`): only declares a UBO binding for `constant [[buffer(0..7)]]` slots that perform a 16-byte-strided dynamically indexed vec4 load inside a loop (simple shaders emit zero UBO bindings and zero push-descriptor updates; Qualcomm proprietary path unchanged).
     - Declares the selective block as **`uvec4[kUboWords/4]` (`ArrayStride 16`)** and emits one 128-bit `OpLoad<uvec4>` (clamped via `UMin`) for provably 16-byte-aligned dynamic vec4 loads (`guarded_dyn_align16`), lowering directly to **`2× ldc.u.offset0.4.imm.base2`** into shared registers (`r48..r55`) and dropping `ecsos_SY` from **`113 → 34`**. *(Measured finding: an initial scalar `uint[]` UBO layout caused Turnip to emit 4× `ldc.u.4` + 12× `sel.b32` per float4 — 132 instr/iter, 13.58 FPS — proving `uvec4[]` is essential on Turnip.)*
- **Validation on `odin3` (`artifacts/perf-capture/track-l2-validation.json`, 1100 MHz):**

  | Run / game | Session | Machlator `Frame pacing` | `stats.pipe` FPS | `u_trace` frame ms | `RP#20` ms | `RP#3` ms | VS loop IR3 / notes |
  | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
  | **Len's Island** baseline (`sysmem`, Phase 2) | `20261220-234348` | 23.27 FPS (43.0 ms) | 24.3 | 42.80 | 14.124 | 9.995 | 59 instr, `2× ldg.u32`, `bda64=3`, `ecsos_SY=113` |
  | **Len's Island** L2.1 only (`is_nonneg` allocas) | `20261221-000856` | 23.59 FPS (42.4 ms) | 24.3 | 42.23 | 13.693 (−0.43) | 9.477 (−0.52) | 55 instr, `2× ldg.a.u32`, `bda64=0` |
  | **Len's Island** L2.2 scalar `uint[]` UBO *(rejected)* | `20261221-001353` | 13.58 FPS (73.7 ms) | 14.2 | — | — | — | 132 instr, `8× ldc.u.4` + `sel.b32` storm (discarded) |
  | **Len's Island** L2 full (`0004`+`0005` clean build) | `20261221-003150` | **24.86 FPS (40.2 ms, +6.8%)** | **25.8 (+6.2%)** | **40.09 (−2.71 ms)** | **12.749 (−1.38 ms / −9.7%)** | **9.017 (−0.98 ms / −9.8%)** | **57 instr, `2× ldc.u.4`, `ecsos_SY=34`**, 360 UBO pushes/f (1310 skipped), 0 unknown, 0 align warns; `fs:71b6` `ic 106→64` |
  | **Stray** (`1332010`, 100% GPU, regression check) | `20261221-003436` | **35.03 FPS (28.6 ms)** | 45.7 *(over-reported)* | — | — | — | **Zero regression** (vs 34.06–34.31 FPS in L1); only **7.8 UBO pushes/frame** (81.9 skipped), 0 unknown, 0 GPL failures, 0 fallbacks |

  - Combined L1 + L2 on Len's Island (1080p boot): **16.25 FPS → 24.86 FPS (+53.0% ground-truth FPS; `60.85 → 40.09 ms/f`, −20.76 ms/f)**. Remaining ~21.8 ms across `RP#20` + `RP#3` is dominated by the game's unconditional 200-iteration per-vertex ALU/SFU (`sqrt`/`rsq`/`rcp` × 105M iters/frame).

#### Track L3 — Turnip `tu_lrz.cc:1504` Fix: Don't Kill RP-Wide LRZ Writes on Read-Only Stencil Draws
- **Trigger:** `A3` (`TU_DEBUG=nolrz`) shows meaningful LRZ savings on `RP#20`.
- **Action:** Gate `tu_lrz.cc:1504` on `if (frag_may_be_killed_by_stencil && z_write_enable)` so Draw 0's read-only Deferred Directional Light quad stops poisoning LRZ writes for Draws 2..960. Validate via Fedora podman Turnip build + ABBA on Len's Island & Stray.

#### Track L4 — Safe FP16 / `RelaxedPrecision` (Only if `A4` Shows Fragment-ALU Bound)
- All 15 non-NGSS dumped shaders are pure `f32` (`hru=0`), and the Phase 2 RP#20 workhorses (`vs:33e8`/`450a`/`d796` + FS) are all `hru=0` / `0 half` in driver stats and IR3. Only pursue guarded color/lighting FP16 if `A4` proves `RP#20` is fragment-ALU bound rather than vertex/overdraw bound.

#### Track L5 — Game / Armada Defaults & Cache Hygiene (Separate from Stack Fixes)
- Audit Len's Island's in-game graphics settings (Shadows `8192²` → `2048²`/`4096²` targets `7.4 ms` in `RP#18` + `RP#19`; 720p + Gamescope FSR targets pixel fill).
- Verify whether Machlator's `optimize/0002` Linux `driver_cache` fired on `odin3` (check `VK_DRIVER_FILES` inside the game process env).

---

## 5. Summary Table

| Track | Scope | Affected ms/frame | Effort | Gate |
| --- | --- | ---: | --- | --- |
| **Phase 1 Sweep** (`sysmem` / `gungnir HYBRID` / `nolrz` / `720p`) | Zero-code measurement | All `60.8 ms` | ~20 min | ✅ done (`A0`–`A4b`) |
| **Phase 2 — Identify & profile the real `RP#20` shaders** | General Machlator profiling (`optimize/0003`) + MSL/IR3 analysis | Names 3 workhorses (96.7% draws, 90.3% verts) = 13.5 ms; all share the 200-iter `_BendData` VS loop | Done | **PASS** |
| **L1 — Turnip `HYBRID` / multi-tile GMEM policy** | General (all Adreno 830 games) | Up to **`42.8 ms`** (`RP#20` + `RP#2` + `RP#18`) | Low | ✅ done (`A1`/`A2`) |
| **L2 — Machlator `ldg.a` + loop UBO (`ldc`) + `(x*C)/C` fold** | General (all Machlator games) | **`10–42 ms`** (`RP#3` + `RP#20` VS) | Medium | ✅ done (`0004`+`0005`: **+6.8% FPS**, −2.71 ms/f; Stray 0 reg) |
| **L3 — Turnip `tu_lrz.cc:1504` read-only stencil LRZ fix** | General upstream Mesa/Turnip | **`32.0 ms`** (`RP#20`) | Low (1-line fix) | ❌ `A3` FAIL (≈0 ms) |
| **L4 — Guarded FP16 / `RelaxedPrecision`** | General Machlator | Fragment-bound passes | Medium | ❌ `A4` FAIL; no RP#20 candidate |
| **L5 — In-game shadow/res settings + `driver_cache` check** | User / Armada defaults | **`7.4+ ms`** (`8192²` + NGSS) + fill | Trivial | After stack wins |

