# PR: feat: shrink overlay scanout bandwidth on msm handhelds

Branch: `geeksville/armada:h2-overlay-bandwidth` (commits `858324c`, `8a7aeb5`; base `armada-os/armada` `f5af3ab`)
PR: https://github.com/armada-os/armada/pull/1150

## Why

Stage 3 pipeline measurements on the AYN Odin 3 (SM8750, 1080x1920 @ 120 Hz) found overlay layouts that inflate the msm DPU scanout bandwidth vote (`bw_ctl`), and for preset 4 also the DPU core clock:

1. **Hidden Steam overlay placeholder.** While the Steam overlay is hidden, Gamescope paints a blank 1920x1080 AR24 layer in its slot (`temporaryHackyBlankImage` in `steamcompmgr.cpp`). On Odin 3's four VIG pipes the planes accept it, so every frame scans out a second full-screen plane — 2.19 GB/s of extra DPU bandwidth in every game, overlay on or off. **Almost all of the savings here come from simply not fetching the large blank/black regions of this layer.**
2. **Preset 4 height.** Preset 4 (`full`, `frame_timing_detailed`, `debug`, 8 per-core text rows) is 352x768. The msm DPU scales a rotated plane's clock and bandwidth votes by `src_height / dst_height` (integer `mult_frac` truncation), so at 768 px the HUD bandwidth vote doubles (401 -> 802 MB/s) and the DPU core clock rises from 269 to 417 MHz.
3. **Preset 2 horizontal bar (left unchanged).** MangoHud preset 2 draws a 1920 px wide bar because `horizontal_stretch` defaults on; on the rotated panel that is a 64x1920 scanout. We prototyped a HUD-width-fitting patch but **discarded it** (see below).

## What

- `system_files/usr/share/gamescope-session-plus/sessions.d/steam`: export `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` (existing Gamescope patch `0033`). The Steam overlay's real plane is still added when it opens. **This is the main change and where almost all of the saving comes from.**
- MangoHud patch `0012` (renumbered from the earlier `0013`): on `msm_dpu` / `msm_drm` GPUs, preset 4 uses `core_bars=1`, `frame_timing_detailed=0`, `debug=0`, giving a 352x512 HUD instead of 352x768 while keeping GPU, CPU cores, memory, battery, FPS, frametime and upscaler rows.

### Discarded: preset 2 HUD-width fit (`0012-mangoapp-fit-the-horizontal-HUD-to-its-content.patch`)

We removed this patch from the branch. It changed generic MangoHud layout code (`overlay.cpp` and `overlay_params.cpp`: turning off `horizontal_stretch` for preset 2, measuring the table width after `EndTable()`, and fixing the top/bottom-center offsets). That looked too scary/invasive for a very small gain: it only shrank preset 2's bar (`1920x64` -> `1312x64`, 4.37 -> 3.68 GB/s, i.e. ~0.69 GB/s extra on preset 2 only) and did nothing for the other presets. Almost all of the savings come from simply not fetching the large black regions of the overlay layer (the blank placeholder plane above), so we kept this PR small and low-risk.

## Testing

AYN Odin 3, Armada `20261218.f5af3ab`, Linux `7.2.6`, stock `/usr/bin/gamescope` (`3.17.0-ogc1`), Valheim `892970` build `27032906` under `machlator-dev 0.4.74-dev+gd5088dd`, 1920x1080 SDR Vulkan at 120 Hz, GPU at 1100 MHz. Final-branch validation (2026-12-20) used `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` and `mangoapp` from the new RPM (raw data: `artifacts/mangohud-overhead/h2-pr1150-validation/validation.json`; Stage 3 baseline in `artifacts/mangohud-overhead/stage3-valheim/`):

| Case | Before: planes / HUD FB / DPU clk / `bw_ctl` | After: planes / HUD FB / DPU clk / `bw_ctl` | `bw_ctl` change |
| --- | --- | --- | ---: |
| `A0-off` (hidden overlay) | 2 (`XR24 1920x1080` + blank `AR24 1920x1080`) / - / 269 MHz / 4,372,808 | **1** (`XR24 1920x1080`) / - / 269 MHz / **2,186,404** | **-50.0%** |
| `A1-p1` (Preset 1) | 3 / `64x64` / 269 MHz / 4,445,688 | **2** / `64x64` / 269 MHz / **2,259,284** | **-49.2%** |
| `A2-p2` (Preset 2) | 3 / `1920x64` (`64x1920+1016+0`) / 269 MHz / 6,559,212 | **2** / `1920x64` (`64x1920+1016+0`) / 269 MHz / **4,372,808** | **-33.3%** |
| `A3-p3` (Preset 3) | 3 / `352x288` (`288x352+792+0`) / 269 MHz / 4,773,649 | **2** / `352x288` / 269 MHz / **2,587,245** | **-45.8%** |
| `A4-p4` (Preset 4) | 3 / `352x768` (`768x352+312+0`) / **417 MHz** / 5,174,490 | **2** / **`352x512`** (`512x352+568+0`) / **269 MHz** / **2,587,245** | **-50.0%** (clock **-35.5%**) |

- `gamescope` GPU stayed 0.00 ms/s; direct scanout preserved; `mangoapp` stayed alive through all five configs; no DRM/dmesg errors (only the benign `dpu_crtc_get_intf_mode` warning from reading `crtc-*/state`).
- Preset 2 still spans the full panel height. The discarded prototype (not in this PR) made it `1312x64` and `3,680,447` kB/s, i.e. only 0.69 GB/s lower than the `4,372,808` kB/s we get from dropping the placeholder alone.
- Steam overlay/QAM open/close with the physical Steam button was tested interactively on Odin 3; no issues observed.
- All 12 MangoHud patches (`0001`..`0012`) apply cleanly (`git am`) to MangoHud v0.8.4; `packages/build-local.sh mangohud` builds `mangohud-0.8.4-1.fc44.armada.aarch64.rpm` (1,935,928 bytes, sha256 `961dfbed4d6d7e02a6b53d15cd2abcef1652a9879c2e6d6a258b3e8c16405b50`).

---

# Investigation notes: H2 overlay bandwidth on Odin 3

## Setup

- **Device / OS:** AYN Odin 3 (SM8750, Adreno 830, 1080x1920 @ 120 Hz portrait panel rotated right), Armada `20261218.f5af3ab`, Linux `7.2.6`.
- **Compositor / overlay:** stock `/usr/bin/gamescope` `3.17.0-ogc1` (the shelved external-overlay-coalescing build and its `GAMESCOPE_BIN` override were reverted first), MangoHud `0.8.4` (`mangoapp`) from `packages/mangohud` base `0011` + patch `0012` (preset 4).
- **Game:** Valheim `892970` build `27032906` under `machlator-dev 0.4.74-dev+gd5088dd` (Stage 4 presentation fixes), 1920x1080 SDR Vulkan swapchain at 120 Hz, GPU at 1100 MHz.
- **Harness:** `tools/scratch/overlay_stage3_collect.py` (nativizer repo).
  - Baseline (`artifacts/mangohud-overhead/stage3-valheim/`): stock gamescope, stock mangoapp.
  - H2 design/validation run (`artifacts/mangohud-overhead/h2-validation/`): stock gamescope + `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` + experimental two-patch mangoapp (including the now-discarded preset 2 fit); 5 collector cases (`01-A0-off` .. `05-A3-p3`), manual probes in `probe/geometry-variants.txt`, screenshots `probe/screenshot-preset2-1312x64.png` and `probe/screenshot-preset4-352x512.png`.
  - Final PR #1150 branch validation (`artifacts/mangohud-overhead/h2-pr1150-validation/validation.json`): same setup, `mangoapp` from the rebuilt RPM containing only WS1 + preset 4 patch `0012`; all five preset configs checked (planes/crtc state), `mangoapp` alive, no DRM errors.
- **Related docs:** `doc/plans/h2-overlay-bandwidth-fixes.md` (implementation plan + verified DPU math), `doc/reports/odin3-stage3-pipeline-audit.md` (Stage 3 audit: §3 H2, §4 items 4-5, §5.4 H2 validation), `artifacts/h2-armada-changes/` (patches, spec/PATCHES copies, RPM, session diff).

## Root causes and code

### WS1 - hidden Steam overlay placeholder

- `src/steamcompmgr.cpp` pushes a `vulkan_get_hacky_blank_texture()` layer into the `overlay` slot when `overlay->opacity == 0` ("to avoid stutter when toggling the overlay on"). Armada Gamescope patch `0033` gates this on `GAMESCOPE_NO_BLANK_OVERLAY_LAYER` via `PaintBlankOverlayPlaceholder()`, and patch `0042` only drops the marked placeholder (`WithoutBlankPlaceholders()`) after `drm_prepare()` fails.
- Because Odin 3's SM8750 DPU has 4 VIG inline-rotator pipes (`sspp_0..3`), `drm_prepare()` succeeds with the blank `1920x1080` `AR24` layer on `plane-2` (`fb=279`, `allocated_by=gamescope-xwm`); it is only dropped on devices whose planes cannot fit it (SM8250 offline rotator, Retroid Pocket Duo). It costs 2.19 GB/s continuously in every game.
- Fix: `export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` in `system_files/usr/share/gamescope-session-plus/sessions.d/steam` (sourced by `gamescope-session-plus` before gamescope is built; verified via `/proc/<gamescope>/environ`). No new Gamescope C++ patch.

### WS2 - preset 2 horizontal width (discarded, not in PR)

- `src/overlay_params.cpp`: `horizontal_stretch` defaults true, and `presets()` `case 2` adds `horizontal=1` but not `horizontal_stretch=0`. `src/overlay.cpp` therefore sets `window_size.x = io.DisplaySize.x` (1920). Patch `0011`'s `fit_window()` bounds all ImGui vertices, including the 1920-wide background quad, so the X11 window stays `1920x64`.
- Upstream's `horizontal_stretch=0` branch computes `ImGui::GetContentRegionAvail().x - (table_columns * 64)`, which is invalid; `position_layer()` uses the same offset for `TOP_CENTER` / `BOTTOM_CENTER`.
- The experimental patch changed `overlay.cpp` and `overlay_params.cpp` (preset 2 `horizontal_stretch=0`, width from `DC.CursorMaxPos.x` after `EndTable()`, center offsets). It shrank preset 2 from `1920x64` to `1312x64` (`4,372,808` -> `3,680,447` kB/s), but only on preset 2 and only by ~0.69 GB/s beyond the placeholder fix. Because it touched generic MangoHud layout code for that small incremental gain, it was removed from the branch (commit `8a7aeb5` contains only WS1 + WS3).

### WS3 - preset 4 height and the msm DPU vote

- `src/overlay_params.cpp` `presets()` `case 4`: `full=1` enables 8 per-core `core_load` text rows (`core_bars=0` from `full` reset list) plus `frame_timing_detailed=1` (125 px ImPlot graph) and `debug=1` (gamescope App/Latency graphs), giving `352x768` on Odin 3.
- Patch `0012`: inside the existing `for (auto gpu : gpus->available_gpus)` loop in `case 4` (same place as the AMD handheld quirks), when `gpu->driver == "msm_dpu" || "msm_drm"`, add `core_bars=1`, `frame_timing_detailed=0`, `debug=0`. Preset 4 becomes `352x512` on Odin 3 (`core_bars` replaces the 8 text rows with one 50 px histogram).
- `352x512` leaves room for the battery `Remaining Time` row (+1 text row, grid-snapped to <= `544 px`, still below both DPU steps: 617 px clock, 704 px bandwidth). The 512 px measurement was on AC where the battery showed the plug icon (no Remaining Time row).


## DPU vote formulas (verified from kernel source)

From `drivers/gpu/drm/msm/disp/dpu1/dpu_plane.c` (`_dpu_plane_calc_bw`, `_dpu_plane_calc_clk`) and `catalog/dpu_12_0_sm8750.h` (`bw_inefficiency_factor = 120`, `clk_inefficiency_factor = 105`, `min_prefill_lines = 35`):

- `bw = src_width * vtotal * fps * bpp * scale_factor * 1.2` (bytes/s), where `bpp = 4` for `XR24`/`AR24`, and when `src_height > dst_height` `scale_factor = mult_frac(src_height, 1, dst_height)` (integer truncation: `768/352 -> 2`, `640/352 -> 1`). `bw_ctl` = sum of plane votes, rounded as kB/s.
- `clk = dst_width * vtotal * fps * (src_height / dst_height) * 1.05`; CRTC `core_clk_rate = max(mode_clk, max plane clk)`, with `mode_clk = 1080 * 1977 * 120 * 1.05 = 269,030,160 Hz` on `1080x1920@120`.
- For a rotated HUD `W x H` the DPU sees `src_width = W`, `src_height = H`, `dst_width = H`, `dst_height = W`. With `W = 352`:

| H | bw factor `W * mult_frac(H,1,W)` | HUD `bw_ctl` vote | plane clk (incl. 1.05) | CRTC clk (max) |
| ---: | ---: | ---: | ---: | ---: |
| 768 | `352 x 2 = 704` | `+801,682 kB/s` | 417.4 MHz | **417.4 MHz** (measured 417,404,368) |
| 640 | `352 x 1 = 352` | `+400,841 kB/s` | 289.9 MHz | **289.9 MHz** (printed 290 MHz) |
| 576 | 352 | `+400,841 kB/s` | 234.8 MHz | **269.0 MHz** (mode clock) |
| 512 | 352 | `+400,841 kB/s` | 185.5 MHz | **269.0 MHz** (mode clock) |
| 288 | 352 | `+400,841 kB/s` | 71.7 MHz | **269.0 MHz** (mode clock) |
| 64 (64x64) | 64 | `+72,880 kB/s` | 15.9 MHz | 269.0 MHz |

- Thresholds for `W = 352`: bandwidth vote doubles at `H >= 2W = 704 px`; plane clock exceeds the 269 MHz mode clock when `H^2 > 1080 * 352 = 380,160` -> `H > 616.6 px`. `352x512` therefore sits comfortably below both steps.
- **Correction of the Stage 3 explanation:** the `x = 540` dual Layer-Mixer boundary was a coincidence of the sizes measured then (`352x768` vs `352x288`/`64x64`). Live probes at 640/576/512 px (`clk = 290 / 269 / 269 MHz`) and the kernel formulas show the real drivers are the rotation scale ratio and the integer `mult_frac` truncation.

## Measurements (Stage 3 before vs final PR #1150 branch)

Same Valheim build/scene family, GPU 100% at 1100 MHz, 120 Hz. Final branch data: `artifacts/mangohud-overhead/h2-pr1150-validation/validation.json` (fresh run with the rebuilt RPM containing patch `0012` only).

| Case | Stage 3 planes; HUD FB @ crtc; clk; `bw_ctl` (kB/s) | Final branch planes; HUD FB @ crtc; clk; `bw_ctl` (kB/s) | Δ `bw_ctl` |
| --- | --- | --- | ---: |
| `A0-off` (hidden overlay) | 2 (`XR24 1920x1080`; blank `AR24 1920x1080` `fb=279` @ `1080x1920+0+0`, `sspp_1`); 269.03 MHz; 4,372,808 | **1** (`XR24 1920x1080` @ `1080x1920+0+0`, `sspp_0`); 269.03 MHz; **2,186,404** | **-50.0%** |
| `A1-p1` (Preset 1) | 3; `64x64` @ `64x64+1016+0`; 269.03 MHz; 4,445,688 | **2**; `64x64` @ `64x64+1016+0`; 269.03 MHz; **2,259,284** | **-49.2%** |
| `A2-p2` (Preset 2) | 3; `1920x64` @ `64x1920+1016+0`; 269.03 MHz; 6,559,212 | **2**; `1920x64` @ `64x1920+1016+0`; 269.03 MHz; **4,372,808** | **-33.3%** |
| `A3-p3` (Preset 3) | 3; `352x288` @ `288x352+792+0`; 269.03 MHz; 4,773,649 | **2**; `352x288` @ `288x352+792+0`; 269.03 MHz; **2,587,245** | **-45.8%** |
| `A4-p4` (Preset 4) | 3; `352x768` @ `768x352+312+0`; **417.40 MHz**; 5,174,490 | **2**; **`352x512`** @ `512x352+568+0`; **269.03 MHz**; **2,587,245** | **-50.0%** (clk **-35.5%**) |

- Per-plane vote sanity: final branch `A0-off` = game only `2,186,404`; `A1-p1` = game + `72,880`; `A2-p2` = game + `2,186,404` (full-width preset 2 bar); `A3-p3` / `A4-p4` = game + `400,841`.
- The discarded prototype (historical `artifacts/mangohud-overhead/h2-validation/`, not in PR) gave `A2-p2` = `1312x64` / `3,680,447` kB/s, i.e. only 0.69 GB/s lower than just dropping the placeholder; its preset-position probes and uncontrolled FPS context (`A0-off` 90.59, `A4-p4` 88.16, `A1-p1` 89.24, `A2-p2` 86.17, `A3-p3` 86.15; `gamescope` GPU `0.00 ms/s`) are kept under `h2-validation/`. Geometry probes (`probe/geometry-variants.txt`) also confirm that `horizontal_stretch=1` with the placeholder dropped gives `1920x64` at `4,372,808` kB/s.

## Build / validation

- All 12 MangoHud patches (`0001`..`0012`) apply cleanly (`git am` and the RPM's `patch --fuzz=0`) on MangoHud v0.8.4.
- `packages/build-local.sh mangohud` on `odin3` built `mangohud-0.8.4-1.fc44.armada.aarch64.rpm`, 1,935,928 bytes, sha256 `961dfbed4d6d7e02a6b53d15cd2abcef1652a9879c2e6d6a258b3e8c16405b50`, rc 0.
- Runtime check on `odin3` (2026-12-20): extracted the rebuilt RPM's `mangoapp` (`/var/home/armada/mh-test/bin/mangoapp`), enabled `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` + that PATH via the session override and restarted Game Mode, launched Valheim `892970`; all five preset configs produced the planes/clocks in the table above, `mangoapp` stayed alive, and there were no DRM/dmesg errors beyond the benign `dpu_crtc_get_intf_mode` warning from reading `crtc-*/state`.
- Steam overlay/QAM open/close with the physical Steam button was tested interactively on Odin 3 by the human; no caveat remains.
- Device `odin3` restored to stock after testing: session override removed, stock `/usr/bin/gamescope` + `/usr/bin/mangoapp` running, `~/h2-build` / `~/mh-test` removed.
- Armada branch: `geeksville/armada:h2-overlay-bandwidth` (`858324c`, `8a7aeb5`; force-pushed off `f5af3ab`); PR #1150 description updated.

