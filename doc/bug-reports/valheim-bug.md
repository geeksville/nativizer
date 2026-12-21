# Valheim (macOS depot) — ground renders too dark under Machlator

**Status:** root cause found, fixed, **human-verified on `odin3`**, and **merged upstream — [K1rAQu/Machlator#128](https://github.com/K1rAQu/Machlator/pull/128)** (`e1ae448`, merge `857a75d`; follow-up `2439b49` "no sRGB swapchain on Android or with generated frames"). The patch file `patches/common/fixes/0001` was deleted once upstream contained it; current dev build is `machlator-dev 0.5.49-dev+g2439b49` (`2439b49` + `optimize/0001`–`0003` + `jvm/0001`–`0002`) · **Date:** 2026-12-21
**Target:** odin3 (Armada OS, Adreno 830) · **Repro runtime:** `machlator-dev 0.5.47-dev+g898ebef` · **Fixed runtime:** `machlator-dev 0.5.48-dev+g325bd98` (upstream `325bd98` + `patches/common/fixes/0001` + `optimize/0001`–`0003` + `patches/jvm/fixes/0001`–`0002`), now upstream in `0.5.49-dev+g2439b49` · **Game:** Valheim, appid `892970`, build `27032906`,
macOS depot `valheim.app`, Unity **6000.0.85f2**, 1366×768 render → 1920×1080 window,
told 120 Hz, Steam `GAMESCOPE_FPS_LIMIT=60`, `GAMESCOPE_DISPLAY_HDR_ENABLED=1`.

## Root Cause (Updated 2026-12-21)

**Machlator dropped sRGB encoding on direct-swapchain presents when `CAMetalLayer.pixelFormat` is `MTLPixelFormatBGRA8Unorm_sRGB` (81).**

*Note on the earlier triage below:* the first-pass analysis inspected `rtdump_view.py`'s PNGs of the offscreen render targets (`050_rp143`, `051_rp144`), which were already bright and properly sRGB-encoded (mean luma **57/255**), and compared unflipped offscreen RTs against the upright final backbuffer. That misattributed the symptom to the shadow mask (`pass#87`) and screen-space AO (`pass#108`, `_AO_TemporalAccumm`).

What actually happened on screen:

1. Machlator created the SDR Vulkan swapchain unconditionally as **`VK_FORMAT_B8G8R8A8_UNORM` (`44`)** (`vk_context.cpp:1522`), even though the Odin 3 surface advertises `VK_FORMAT_B8G8R8A8_SRGB` (`50/0`) first:
   ```
   Surface formats: 50/0 44/0 ...
   Swapchain created: 1920x1080, fmt=44
   ```
2. Unity sets `CAMetalLayer.pixelFormat = MTLPixelFormatBGRA8Unorm_sRGB (81)` (`VkFormat 50`) and compiles its final blit PSO (`fshader`) targeting `c0 = 50`.
3. Because the game's `drawableSize` (`1920×1080`) matches the swapchain extent with no pre-rotation, HDR, or framegen, `next_drawable()` (`metal_runtime_present_drawable.inl:328–360`) bypassed `composite_backing_texture()` and handed the game the `VkFormat 44` (`UNORM`) swapchain image directly. (On non-16:9 Android phones like 2362×1080, `lw != sc_ext.width` always forced the composited path, where commit `170f5b7` / `blit_darkens()` + `present_copy.frag` `pc.srgb = 1` had already fixed sRGB encoding.)
4. When Unity ran its final blit pass (`fshader`: `tex.sample(...)` from the 1920×1080 `BGRA8Unorm_sRGB` backbuffer `0x10000018` into the drawable):
   - Machlator silently compiled a mismatched PSO variant (`machlator_2026-12-21_11-19-44.log:4089`):
     ```
     PSO variant for pass formats: pso c0=50 c1=0 c2=0 c3=0 ds=0 -> pass c0=44 c1=0 c2=0 c3=0 ds=0 (fs=fshader)
     ```
   - Sampling `0x10000018` (`VK_FORMAT_B8G8R8A8_SRGB`) hardware-decoded sRGB → linear ($x^{2.2}$).
   - Writing the linear fragment output to the `UNORM` swapchain (`VkFormat 44`) did **not** re-encode linear → sRGB.
   - Gamescope/display applied sRGB gamma a second time, crushing midtones and shadows (especially dark meadow grass: $0.25^{2.2} \approx 0.05$).
5. **Quantitative confirmation from the log's own `Flash probe` (which reads the presented `VkFormat 44` swapchain image):**
   - `f3433_ground` backbuffer `051_rp144` (intended sRGB bytes): 8×8 grid mean luma **55.8/255** (full-image **57.2**).
   - Same image after sRGB→linear decode with no re-encode: 8×8 grid mean luma **14.5/255** (full-image **16.0**).
   - Actual `Flash probe` logged on the presented swapchain image: **`brightness min 15 avg 16 max 18`**.
   - Menu frame `f1017`: intended **47.3**, linearised **14.9**, `Flash probe` logged **avg 12, max 16**.
   - The exact same `PSO variant for pass formats: pso c0=50 -> pass c0=44 (fs=fshader)` also occurred in **Len's Island** and **Thronefall**.

## Fix (`mac-experiment/patches/common/fixes/0001-metal-honor-sRGB-CAMetalLayer-pixelFormat-on-direct-.patch`)

- **`VkContext` (`vk_context.{hpp,cpp}`):** track `srgb_surface_` / `want_srgb_` / `srgb_active_` and prefer `VK_FORMAT_B8G8R8A8_SRGB` / `VK_FORMAT_R8G8B8A8_SRGB` (`SRGB_NONLINEAR`) in `create_swapchain()` when `want_srgb_` is set and `!hdr_out`.
- **`CAMetalLayer` (`metal_runtime_present_layer.inl`):** log the first 8 `setPixelFormat:` calls; call `update_layer_srgb()` to toggle `g_vk->set_srgb_swapchain()` and flag `g_srgb_dirty` when the surface offers sRGB; rebuild the SDR swapchain in `apply_surface_changes()` so direct draws into swapchain images get hardware sRGB encoding with zero extra copy pass and native `c0=50` PSO matching.
- **Fallback (`metal_runtime_present_drawable.inl`):** if a surface lacks an sRGB swapchain format (or a layer's sRGB flag disagrees with `from.format`), `srgb_mismatch` routes `next_drawable()` through `composite_backing_texture()` so `present_copy.frag` (`pc.srgb = 1`) encodes sRGB.
- **Composite copy safety (`metal_runtime_present.inl`):** in `record_composite_into()`, allow `vkCmdCopyImage` for UNORM → sRGB twin copies (`!src->srgb_image`, same size) so UNORM intermediate targets (e.g. LSFG) are not double-encoded by `vkCmdBlitImage`.

## Initial Triage Record (Historical — Superseded by Root Cause Above)

The original capture notes are kept below for completeness.

The player reports the meadow **ground looks much darker than it should**. Captured with the
generic `perf-capture` harness (`MACHLATOR_PERF_DIAG=1` + `MACHLATOR_SHADER_AUDIT=1`) on a
scene that shows it (standing at the starter shed, looking at the hill; frame `f3433`).

The frame is a Unity 6 **deferred** pipeline. **The ground is dark because the main
(directional/sun) light is not being applied to it: the screen-space main-light
shadow/visibility mask (`0x10000c9a`, written by `fs:45088b2ede7b`, pass #87) sits at its
`0.2` floor for 74 % of the frame, and the sun pass (`fs:f05a2544a384`, pass #88) adds light
proportional to that mask** — ~0 where the mask is 0.2, and large where it is 1.0. Two
further leads: a post/atmosphere pass (`fs:7dd49bb213f9`, pass #108) then cuts the HDR scene
by up to 3.7× on exactly the sunlit pixels, and Machlator's MSL compiler warns about
undefined **function constants** (`rp_output_remap_mask`, `has_base_vertex_instance`).
Shader translation itself is clean: 419 MSL libraries / 429 functions compiled with
**0 errors**, **0 AIR→SPIR-V warnings**, **0 fallbacks**.

## How the capture was taken

```bash
# temporary env in /etc/armada/game-tweaks.json for appid 892970 (restored by `stop`):
#   MACHLATOR_PERF_DIAG=1   -> GPU profile, hot-pipeline IR3, probe command files
#   MACHLATOR_SHADER_AUDIT=1 -> no disk-cache reads, every shader audited (AIR/SPIR-V/warnings dumped)
python3 tools/perf_capture.py start --app Valheim --gpu-profile --env MACHLATOR_SHADER_AUDIT=1
# ... player drove to the scene (see "Harness input note" below)
python3 tools/perf_capture.py snapshot --label ground --seconds 20
# render-target dumps of the problem scene (+ one later frame with depth), from the log dir:
#   printf 'ground\nhalf\n'         >  <data>/logs/machlator_rtdump      -> f3433_ground
#   printf 'ground2\ndepth\nhalf\n' >  <data>/logs/machlator_rtdump      -> f29553_ground2
python3 tools/perf_capture.py stop
```

Session `20261221-191939-valheim` (snapshot `20261221-192105-ground`). Game ran ~60 fps,
GPU ~86 % (≈14 ms/frame); the G-buffer pass is the top cost (2.46 ms/frame, 18 %).

**Harness input note (why A did not drive the menu):** `perf_capture.py input --button a
--interval 1.0` *did* reach Machlator — the log shows `Virtual gamepad -> game: buttons=0x1`
for each press — but every press is reported `0x1 was down ~150 ms, read by the game 0
times`: Valheim's `GameController` polling did not read the pad at that time, so the UI did
not advance. The player drove the game to the scene by hand. (Worth fixing separately;
evdev `Microsoft X-Box 360 pad 0` at `/dev/input/event12` is the writable device.)

## The frame in `machlator_rtdump_f3433_ground` (problem scene)

Pass numbers are the probe's `pass#N`. Sizes all render at 1366×768 unless noted.

| pass | shader | writes | reads (notable) | meaning |
| --- | --- | --- | --- | --- |
| 83 | `vs:2bad49e392af+fs:06049f26bfe6`, `vs:a9f0693bed8e+fs:5d3119232a4f` (+4 more) | 4 RTs + D32S8: `0x10000c94` albedo (BGRA8_SRGB), `0x10000c95` spec RGB + smoothness A (SRGBA8), `0x10000c96` normal (RGB10A2), `0x10000c92` HDR (`RGBA16F`) | — | deferred **G-buffer**, 133 draws |
| 84 | `fs:6e98815a65a1` | `0x10000c98` RGBA16F (`mean ≈ 0.0037`) | depth, G-buffer, 512² textures, 128³ + 64³ 3D textures | 3 draws, 1.08 ms (7.9 %) — volumetric/fog-like |
| 85 | `fs:2ae84825a651`, `fs:99ddd837248e`, `fs:f7d605af9b5a` | `0x10000c92` | — | 7 draws into the HDR scene |
| 86 | `vs:d0afb50da58d+fs:288b683e83c2` … | `0x10000c99` **D16 1024×512** | — | **directional shadow map**, 88 draws / 630 k verts |
| 87 | `vs:70c21e3534c7+fs:45088b2ede7b` | **`0x10000c9a` R8G8B8A8** | depth `0x10000c97`, shadow map `0x10000c99`, G-buffer att1/att2, 3D noise, LUTs, compare samplers | **main-light shadow / visibility mask** |
| 88 | `vs:0b232055a38b+fs:f05a2544a384` | `0x10000c92` | depth, **`0x10000c9a`**, G-buffer | **main directional light** |
| 89 | `vs:a821ae87fde1+fs:b7494ff984a2` | `0x10000c9a` (reused) | depth, G-buffer | 1 draw |
| 90 | `vs:a758bbea31d0+fs:1f58d1ff7d74` | `0x10000c92` | 1024²×6 BC7 **sky cubemap**, LUTs | sky/ambient |
| 92–100 | `fs:3acae242d147`, `fs:30cfbfeb3da9` | R32F halving chain (683×384 → 2×1) from depth | depth | depth pyramid |
| 101–103 | `fs:3fc19677afd4`, `bb208690b7c8`, `0968998b8f89` | RG16F `0x10000cd2` / `0x10000ca5` (R 0..1 mean 0.84, **G 4.6..65504 mean 1506**) | depth | depth pair, values look pathological |
| 104–107 | `898db3`, `6f8d57`, `574489`, `762c6e` | R8 / RGBA8 small targets (R8 targets all 0; `0x10000cd3` mean (0.765, 0.024, 0.212)) | | |
| 108 | `fs:7dd49bb213f9` | **`0x10000c92`** | depth, `0x10000cd3`, `0x10000cd6`, `0x10000cd4`, 256² R8 LUTs, 16×16 sRGB LUT, 2D arrays 256²×16 / ×6 | rewrites the HDR scene |
| 109–142 | `e012b9`, `a66e39`/`c66670`/`394f1e`, `8b65b4`/`711a15`/`74a76d`, `4a2d50`, `43a721`, … `df0781`, `e06cae`, `fef2bc` | post chain (`0x10000ca7`/`cab`, bloom, grading) | | |
| 143 | 21 draws incl. `fs:11f825`, `fa645a`, `dccb0b`, `4319a1`, `dec559`, `e58ffa` | **`0x1000001a` backbuffer** (BGRA8_SRGB 1366×768) + UI | | final composite (+1.96 ms, 14.3 %) |
| 144 | `fs:11b76f9f4920` | `0x10000018` 1920×1080 | backbuffer | blit to swapchain |

## Findings

### F1 (primary) — the main-light visibility mask is at its floor for 74 % of the frame

`pass#87` (`fs:45088b2ede7b`) writes the R8G8B8A8 mask `0x10000c9a` (R=G=B=A). Measured with
`tools/scratch/valheim-ground-probe.py` on the halved dump (683×384 = 262 144 texels):

```
vis  0x10000c9a (pass#87): floor<=0.25 74.0%   >0.9 10.6%   mean 0.326
vis histogram (rounded 0.1): {0.2: 194160, 0.3: 14749, 0.4: 7715, 0.5: 6513,
                              0.6: 3994, 0.7: 2852, 0.8: 2816, 0.9: 4035, 1.0: 25438}
```

Sky, hill, trees and most terrain sample **0.2**; only a slope band and the immediate
foreground are lit. `pass#88` (`fs:f05a2544a384`) adds the sun light in proportion to that
mask — the numbers below are linear HDR values of `0x10000c92` before vs after `pass#88`
(`pass#85` → `pass#88`):

| point | vis | HDR before sun | HDR after sun |
| --- | --- | --- | --- |
| `grass_front2` (500, 700) | **1.000** | 0.0299, 0.0715, 0.0199 | **0.2205, 0.2345, 0.0350** |
| `grass_midL` (142, 427) | 0.349 | 0.0406, 0.0502, 0.0513 | 0.2094, 0.1326, 0.0724 |
| `cloak` (669, 498) | 0.604 | 0.0212, 0.0296, 0.0402 | 0.0476, 0.0446, 0.0453 |
| `grass_botC` (711, 669) | 0.200 | 0.0361, 0.0509, 0.0763 | **0.0361, 0.0509, 0.0763** (unchanged) |
| `hill_mid` (854, 199) | 0.200 | 0.0177, 0.0495, 0.0261 | 0.0259, 0.0574, 0.0274 |
| `tree_TL` (285, 114) | 0.200 | 0.0217, 0.0349, 0.0163 | 0.0460, 0.0497, 0.0182 |

So a ground pixel the mask calls lit gets **+0.19 / +0.16 linear** from the sun pass; a
ground pixel at the 0.2 floor gets **nothing**. That is the dark ground.

Control frame (`machlator_rtdump_f29553_ground2`, 11:28:15, camera looking down from a
rock): the same mask averages **0.659** with 42.5 % of texels ≥0.95, the HDR scene after the
sun pass means (0.178, 0.181, 0.058) with max R 21.39 — so the pipeline *can* produce a
bright scene when the mask is high. The question is whether the mask (F1) is *wrong* for the
frame `f3433` view, or the scene really was in shadow there.

Facts for whoever checks the shadow path:
- shadow map `0x10000c99` is D16 1024×512 (one cascade), 88 draws / 630 k verts; a dump of
  the same pass in the control frame (`machlator_rtdump_f29553_ground2/png/009_rp159_…png`)
  shows plausible tree/hill silhouettes, and the probe's samples of the map are mostly 1 and
  0 (reversed-Z style).
- `pass#87` samples the shadow map through **compare samplers**: Machlator logs e.g.
  `Compare sampler id=0x20000002 '': compareFunction=6 filter=1/1` (`MTLCompareFunctionGreaterEqual`),
  `Sampler config #2: … addr=0/0/2 …`.
- The floor is exactly 0.2 across sky and shadowed geometry, so the shader clamps a
  visibility/attenuation term; `pass#87` also reads the G-buffer normal (`0x10000c96`) and
  `0x10000c95`.


### F2 — `pass#108` (`fs:7dd49bb213f9`) cuts the HDR scene by up to 3.7×

The same probe run gives the HDR value after `pass#108`:

| point | after sun (`pass#88`) | after `pass#108` |
| --- | --- | --- |
| `grass_front2` | 0.2205, 0.2345, 0.0350 | **0.0600, 0.0629, 0.0152** |
| `hill_mid` | 0.0259, 0.0574, 0.0274 | 0.0208, 0.0460, 0.0232 |
| whole-frame mean | 0.0537, 0.0670, 0.0389 | 0.0363, 0.0473, 0.0324 |

`pass#108` samples the depth buffer, `0x10000cd3` (683×384 RGBA8 mean 0.765, 0.024, 0.212),
`0x10000cd6` (341×192 R8, all zero), `0x10000cd4`, four 256² R8 LUTs, a 16×16 sRGB LUT and
two 2D arrays (256²×16 and 256²×6) — an atmosphere/fog/exposure-like pass. Its upstream
inputs look odd: `pass#101`–`103` write RG16F with R 0–1 (mean 0.84) and **G 4.6–65504
(mean 1506, i.e. half-float max)** and the R8 targets of `pass#104`–`106` are identically
zero; `machlator_probe` reports `probe: its pass output is all zero` for
`fs:898db39386db`, `fs:6f8d57be3c85`, `fs:5744890646c8`, `fs:762c6e83226e`,
`fs:7dd49bb213f9`, `fs:e012b94d8417` in the ground frame. Not yet clear whether `fs:7dd49b`
is a legitimate exposure/fog attenuation (in which case it exaggerates F1) or has its own
error.

### F3 — shader/translation audit is clean except undefined function constants

- MSL→AIR: **419 libraries, 429 functions, 0 errors**; `shader_cache/v72` (330 cached
  modules before the run; the audit run translated from source, not from the cache).
- AIR→SPIR-V: **0 fallbacks**, **0 `AIR2SPV` warnings** (all functions lowered; translation
  took 407 ms in the first 10 s).
- Only `[W/MSL]` warnings: **function constants read without a value** (Machlator uses 0;
  its own comment in `runtime/graphics/metal/msl_to_air.cpp:3472` says "Metal rejects a
  function whose undefined constant is read"):
  - `rp_output_remap_mask` (index 1) ×17, e.g.
    `xlatMtlMain: function constant rp_output_remap_mask (index 1) has no value and is read at 5:42: 0 is used`
  - `has_base_vertex_instance` (index 4) ×10, read at `101:63`, `92:63`, `91:63`, …
  - `mask` (index 120) ×5 from `clear_vs` / `clear_fs`.
- The specialisation log shows what Unity *did* pass, e.g.
  `Function 'xlatMtlMain' specialised (#4, vs:8785cc7edc57 …): #4=1` and
  `(#5, fs:2ae84825a651 …): #0=1985229328, #1=1985229328, #2=1, #3=0, #5=1` — whether
  Machlator drops values Unity sets for those functions (vs. Unity relying on a default
  Metal applies) is open. This is the only shader/metal warning in the run.
- No unimplemented Metal/ObjC selectors or unresolved render features (only the usual
  AVFoundation/Carbon placeholder imports and two benign `PlayerApplication currentEvent` /
  `PlayerWindowView mouseMoved:`).

### F4 — other data

- `pass#84` (`fs:6e98815a65a1`, 3 draws → `0x10000c98`, mean 0.0037) reads G-buffer + depth +
  512² textures + 128³/64³ 3D volumes — volumetric/fog-like, small numbers. Not implicated
  by the numbers, never checked against a reference.
- `pass#91` (`0x10000c9b` RG16F, 7 draws, ±4e-5 ≈ 0) and the R8 targets
  `0x10000cd6`/`cd7` are all-zero in both frames; treated as "no motion / no effect".
- Frame stats: ~60 fps, ~14 ms GPU; G-buffer pass #83 is hottest (2.46 ms/frame, 18.1 %,
  101 draws, 568 k verts), then the final composite (1.96 ms, 14.3 %), `pass#84` (1.08 ms,
  7.9 %), a second G-buffer variant (0.69 ms, 5 %).


## Candidate causes, in the order worth testing

1. **Main-light shadow/visibility (`fs:45088b2ede7b`, `pass#87` + shadow map `pass#86`)** —
   is the 0.2 floor right for this view? Tests:
   - `machlator_texdump` for `fs:45088b2ede7b` (dumps the shadow-map/depth textures it
     samples with format/size/min-max/hash) and `machlator_skip_passes` for
     `fs:45088b2ede7b` / `fs:f05a2544a384` to see the unshadowed brightness range.
   - Dump the SPIR-V (`MACHLATOR_DUMP_PIPELINES="fs:45088b2ede7b,fs:f05a2544a384"`) and
     check the compare-sampler lowering and the depth-compare direction
     (`compareFunction=6` = greaterEqual on a reversed-Z style D16 map).
   - Compare the shadow-map pass (`pass#86`, D16 1024×512, 1 cascade) with the mask pass's
     read of it.
2. **`pass#108` (`fs:7dd49bb213f9`)** — identify what it computes and check its inputs
   (`pass#101`–`107`, the RG16F target with mean G 1506 / half-float max, the all-zero R8
   targets). If it is exposure/atmosphere, the 3.7× drop on sunlit pixels is a second,
   independent error.
3. **Function constants** — check whether Unity's `MTLFunctionConstantValues` carries
   index 1/4/120 values Machlator fails to apply (compare the `specialised` line's key set
   with the constants the MSL declares) and whether `rp_output_remap_mask=0` routes
   `[[color(n)]]` outputs where Unity expects.

## Artifacts (git-ignored)

- `artifacts/valheim-bug/logs/machlator_2026-12-21_11-19-44.log` (3.2 MB: GPU profile,
  probe, IR3, `[W/MSL]`), `_unity.log`, `last-run.txt`
- `artifacts/valheim-bug/logs/machlator_2026-12-21_11-19-44_shaders/` — 30 dumped shaders
  (`.air.bc` + `.spv`): hot pipelines `vs:14dc1b48/fs:78c22dec`, `vs:eab30456/fs:a33f8334`;
  G-buffer `vs:2bad49/fs:06049f`, `vs:a9f069/fs:5d3119`; the all-zero-flagged shaders; the
  final-composite shaders.
- `artifacts/valheim-bug/logs/machlator_rtdump_f3433_ground/` — the problem frame's 62
  render-target copies (raw `.mrt` + `index.html` + `png/` + `montage.png`).
- `artifacts/valheim-bug/logs/machlator_rtdump_f29553_ground2/` — control frame with depth
  and the 1024×512 shadow map (`png/009_rp159_att0_1024x512_d59_…png`).
- `artifacts/valheim-bug/logs/machlator_probe_f3433_ground.txt` — the 16×16-texel probe
  values of all 702 sample sets (every pass and most inputs).
- `artifacts/perf-capture/20261221-191939-valheim/` — session snapshot (context, 1 Hz
  samples, logs, `report.md` / `summary.json`).
- `tools/scratch/valheim-ground-probe.py` — reproduces the `vis` histogram and the
  per-point before/after table from a rtdump directory.

The raw rtdump directories total ~260 MB and are git-ignored; the log excerpts and the
tables quoted here are the durable evidence.

