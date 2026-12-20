# PR: feat: shrink overlay scanout bandwidth on msm handhelds

Branch: `geeksville/armada:h2-overlay-bandwidth` (commits `858324c`, `90faa0d`; base `armada-os/armada` `f5af3ab`)
Open a PR: https://github.com/geeksville/armada/pull/new/h2-overlay-bandwidth

## Why

Stage 3 pipeline measurements on the AYN Odin 3 (SM8750, 1080x1920 @ 120 Hz) found three overlay layouts that inflate the msm DPU scanout bandwidth vote (`bw_ctl`), and for preset 4 also the DPU core clock:

1. **Hidden Steam overlay placeholder.** While the Steam overlay is hidden, Gamescope paints a blank 1920x1080 AR24 layer in its slot (`temporaryHackyBlankImage` in `steamcompmgr.cpp`). On Odin 3's four VIG pipes the planes accept it, so every frame scans out a second full-screen plane - 2.19 GB/s of extra DPU bandwidth in every game, overlay on or off.
2. **Preset 2 horizontal bar.** MangoHud preset 2 draws a 1920 px wide bar because `horizontal_stretch` defaults on. On the rotated panel that becomes a 64x1920 scanout spanning the full panel height, voting another 2.19 GB/s. (`horizontal_stretch=0` in current MangoHud also computes a bad width - it subtracts 64 px per column from one cell's width.)
3. **Preset 4 height.** Preset 4 (`full`, `frame_timing_detailed`, `debug`, 8 per-core text rows) is 352x768. The msm DPU scales a rotated plane's clock and bandwidth votes by `src_height / dst_height` (integer `mult_frac` truncation), so at 768 px the HUD bandwidth vote doubles (401 -> 802 MB/s) and the DPU core clock rises from 269 to 417 MHz.

## What

- `system_files/usr/share/gamescope-session-plus/sessions.d/steam`: export `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` (existing Gamescope patch `0033`). The Steam overlay's real plane is still added when it opens.
- MangoHud patch `0012`: for preset 2 set `horizontal_stretch=0`, measure the real table width after `EndTable()` (`win->DC.CursorMaxPos.x - win->Pos.x + WindowPadding.x`), and fix the matching `TOP_CENTER` / `BOTTOM_CENTER` offsets. A config `horizontal_stretch=1` still overrides.
- MangoHud patch `0013`: on `msm_dpu` / `msm_drm` GPUs, preset 4 uses `core_bars=1`, `frame_timing_detailed=0`, `debug=0`, giving a 352x512 HUD instead of 352x768 while keeping GPU, CPU cores, memory, battery, FPS, frametime and upscaler rows.

## Testing

AYN Odin 3, Armada `20261218.f5af3ab`, Linux `7.2.6`, stock `/usr/bin/gamescope` (`3.17.0-ogc1`), Valheim `892970` build `27032906` under `machlator-dev 0.4.74-dev+gd5088dd`, 1920x1080 SDR Vulkan at 120 Hz, GPU at 1100 MHz. 5-case collector run with `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` and the patched `mangoapp` (raw data: `artifacts/mangohud-overhead/h2-validation/` in the nativizer repo):

| Case | Before: planes / HUD FB / DPU clk / `bw_ctl` | After: planes / HUD FB / DPU clk / `bw_ctl` | `bw_ctl` change |
| --- | --- | --- | ---: |
| `A0-off` (hidden overlay) | 2 (`XR24 1920x1080` + blank `AR24 1920x1080`) / - / 269 MHz / 4,372,808 | **1** (`XR24 1920x1080`) / - / 269 MHz / **2,186,404** | **-50.0%** |
| `A1-p1` (Preset 1) | 3 / `64x64` / 269 MHz / 4,445,688 | **2** / `64x64` / 269 MHz / **2,259,284** | **-49.2%** |
| `A2-p2` (Preset 2) | 3 / `1920x64` (`64x1920+1016+0`) / 269 MHz / 6,559,212 | **2** / **`1312x64`** (`64x1312+1016+0`) / 269 MHz / **3,680,447** | **-43.9%** |
| `A3-p3` (Preset 3) | 3 / `352x288` (`288x352+792+0`) / 269 MHz / 4,773,649 | **2** / `352x288` / 269 MHz / **2,587,245** | **-45.8%** |
| `A4-p4` (Preset 4) | 3 / `352x768` (`768x352+312+0`) / **417 MHz** / 5,174,490 | **2** / **`352x512`** (`512x352+568+0`) / **269 MHz** / **2,587,245** | **-50.0%** (clock **-35.5%**) |

- `gamescope` GPU stayed 0.00 ms/s in every case; direct scanout preserved.
- Preset 2 positions: top-left `1312x64`, top-center `1344x64` (`64x1344+1016+288`), bottom-center `1344x56` (`56x1344+0+288`), top-right `1312x64` (`64x1312+1016+608`); explicit `horizontal_stretch=1` restores `1920x64`.
- Preset cycle `4 -> 2 -> 4` settles cleanly; no DRM/dmesg errors.
- All 13 MangoHud patches `git am` cleanly on MangoHud v0.8.4; `packages/build-local.sh mangohud` builds `mangohud-0.8.4-1.fc44.armada.aarch64.rpm` (1,937,599 bytes, sha256 `3db76b966bb45571534a7b3c6485958cd15fd8d915b83512c0203b7cf0071e9d`); screenshots of presets 2 and 4 checked for clipped text.
- Not yet exercised: opening/closing the Steam overlay/QAM with the physical Steam button on Odin 3 (synthetic Shift+Tab did not open the overlay; with 4 VIG pipes there is room for game + mangoapp + overlay).

---

# Investigation notes: H2 overlay bandwidth on Odin 3

## Setup

- **Device / OS:** AYN Odin 3 (SM8750, Adreno 830, 1080x1920 @ 120 Hz portrait panel rotated right), Armada `20261218.f5af3ab`, Linux `7.2.6`.
- **Compositor / overlay:** stock `/usr/bin/gamescope` `3.17.0-ogc1` (the shelved external-overlay-coalescing build and its `GAMESCOPE_BIN` override were reverted first), MangoHud `0.8.4` (`mangoapp`) from `packages/mangohud` base `0011`.
- **Game:** Valheim `892970` build `27032906` under `machlator-dev 0.4.74-dev+gd5088dd` (Stage 4 presentation fixes), 1920x1080 SDR Vulkan swapchain at 120 Hz, GPU at 1100 MHz.
- **Harness:** `tools/scratch/overlay_stage3_collect.py` (nativizer repo).
  - Baseline (`artifacts/mangohud-overhead/stage3-valheim/`): stock gamescope, stock mangoapp.
  - H2 run (`artifacts/mangohud-overhead/h2-validation/`): stock gamescope + `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` + patched mangoapp built from the two new patches; 5 collector cases (`01-A0-off` .. `05-A3-p3`), manual probes in `probe/geometry-variants.txt`, screenshots `probe/screenshot-preset2-1312x64.png` and `probe/screenshot-preset4-352x512.png`.
- **Related docs:** `doc/plans/h2-overlay-bandwidth-fixes.md` (implementation plan + verified DPU math), `doc/reports/odin3-stage3-pipeline-audit.md` (Stage 3 audit: §3 H2, §4 items 4-5, §5.4 H2 validation), `artifacts/h2-armada-changes/` (patches, spec/PATCHES copies, RPM, session diff).

## Root causes and code

### WS1 - hidden Steam overlay placeholder

- `src/steamcompmgr.cpp` pushes a `vulkan_get_hacky_blank_texture()` layer into the `overlay` slot when `overlay->opacity == 0` ("to avoid stutter when toggling the overlay on"). Armada Gamescope patch `0033` gates this on `GAMESCOPE_NO_BLANK_OVERLAY_LAYER` via `PaintBlankOverlayPlaceholder()`, and patch `0042` only drops the marked placeholder (`WithoutBlankPlaceholders()`) after `drm_prepare()` fails.
- Because Odin 3's SM8750 DPU has 4 VIG inline-rotator pipes (`sspp_0..3`), `drm_prepare()` succeeds with the blank `1920x1080` `AR24` layer on `plane-2` (`fb=279`, `allocated_by=gamescope-xwm`); it is only dropped on devices whose planes cannot fit it (SM8250 offline rotator, Retroid Pocket Duo). It costs 2.19 GB/s continuously in every game.
- Fix: `export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` in `system_files/usr/share/gamescope-session-plus/sessions.d/steam` (sourced by `gamescope-session-plus` before gamescope is built; verified via `/proc/<gamescope>/environ`). No new Gamescope C++ patch.

### WS2 - preset 2 horizontal width

- `src/overlay_params.cpp`: `horizontal_stretch` defaults true, and `presets()` `case 2` adds `horizontal=1` but not `horizontal_stretch=0`. `src/overlay.cpp` therefore sets `window_size.x = io.DisplaySize.x` (1920). Patch `0011`'s `fit_window()` bounds all ImGui vertices, including the 1920-wide background quad, so the X11 window stays `1920x64`.
- Upstream's `horizontal_stretch=0` branch computes `ImGui::GetContentRegionAvail().x - (table_columns * 64)`, which is invalid (one cell's remaining width minus 64 px per column); `position_layer()` uses the same `table_columns * 64` offset for `TOP_CENTER` / `BOTTOM_CENTER`.
- Patch `0012`:
  - `overlay_params.cpp` `case 2`: `add_to_options(params, "horizontal_stretch", "0")`.
  - `overlay.cpp` `render_imgui()`: after `EndTable()`, when `horizontal && !horizontal_stretch`, use `win->DC.CursorMaxPos.x - win->Pos.x + ImGui::GetStyle().WindowPadding.x` clamped to `[64, DisplaySize.x]` (`ImGuiTableFlags_NoHostExtendX` sets `CursorMaxPos.x` from `ColumnsAutoFitWidth`).
  - `overlay.cpp` `position_layer()`: `TOP_CENTER` / `BOTTOM_CENTER` use `(width / 2) - (window_size.x / 2)` without the bogus offset.
- A user config `horizontal_stretch=1` in `MangoHud.conf`/`MANGOHUD_CONFIG` still overrides the preset default (config is parsed after `presets()`).

### WS3 - preset 4 height and the msm DPU vote

- `src/overlay_params.cpp` `presets()` `case 4`: `full=1` enables 8 per-core `core_load` text rows (`core_bars=0` from `full` reset list) plus `frame_timing_detailed=1` (125 px ImPlot graph) and `debug=1` (gamescope App/Latency graphs), giving `352x768` on Odin 3.
- Patch `0013`: inside the existing `for (auto gpu : gpus->available_gpus)` loop in `case 4` (same place as the AMD handheld quirks), when `gpu->driver == "msm_dpu" || "msm_drm"`, add `core_bars=1`, `frame_timing_detailed=0`, `debug=0`. Preset 4 becomes `352x512` on Odin 3 (`core_bars` replaces the 8 text rows with one 50 px histogram).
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

## Collector measurements (before/after)

Same Valheim build/scene family, GPU 100% at 1100 MHz, 120 Hz.

| Case | Stage 3 planes; HUD FB @ crtc; clk; `bw_ctl` (kB/s) | H2 planes; HUD FB @ crtc; clk; `bw_ctl` (kB/s) | Δ `bw_ctl` |
| --- | --- | --- | ---: |
| `A0-off` (hidden overlay) | 2 (`XR24 1920x1080`; blank `AR24 1920x1080` `fb=279` @ `1080x1920+0+0`, `sspp_1`); 269.03 MHz; 4,372,808 | **1** (`XR24 1920x1080` @ `1080x1920+0+0`, `sspp_0`); 269.03 MHz; **2,186,404** | **-50.0%** |
| `A1-p1` (Preset 1) | 3; `64x64` @ `64x64+1016+0`; 269.03 MHz; 4,445,688 | **2**; `64x64` @ `64x64+1016+0`; 269.03 MHz; **2,259,284** | **-49.2%** |
| `A2-p2` (Preset 2) | 3; `1920x64` @ `64x1920+1016+0`; 269.03 MHz; 6,559,212 | **2**; **`1312x64`** @ `64x1312+1016+0`; 269.03 MHz; **3,680,447** | **-43.9%** |
| `A3-p3` (Preset 3) | 3; `352x288` @ `288x352+792+0`; 269.03 MHz; 4,773,649 | **2**; `352x288` @ `288x352+792+0`; 269.03 MHz; **2,587,245** | **-45.8%** |
| `A4-p4` (Preset 4) | 3; `352x768` @ `768x352+312+0`; **417.40 MHz**; 5,174,490 | **2**; **`352x512`** @ `512x352+568+0`; **269.03 MHz**; **2,587,245** | **-50.0%** (clk **-35.5%**) |

- Extra flip / FPS context from the H2 collector run (uncapped, not a controlled FPS benchmark): `A0-off` 90.59, `A4-p4` 88.16, `A1-p1` 89.24, `A2-p2` 86.17, `A3-p3` 86.15; `gamescope` GPU `0.00 ms/s` in all five cases (`mangoapp` 0.76-1.83 ms/s, valheim ~98x-99x ms/s).
- Per-plane vote sanity: after fixes `A0-off` = game only `2,186,404`; `A1-p1` = game + `72,880`; `A2-p2` = game + `1,494,043`; `A3-p3` / `A4-p4` = game + `400,841`.
- Preset 2 manual probes (`probe/geometry-variants.txt`): top-left `1312x64` @ `64x1312+1016+0` (3,680,447); top-center `1344x64` @ `64x1344+1016+288` (3,716,887); bottom-center `1344x56` @ `56x1344+0+288` (3,716,887); top-right `1312x64` @ `64x1312+1016+608` (3,680,447); `horizontal_stretch=1` -> `1920x64` @ `64x1920+1016+0` (4,372,808). Preset cycle `4 -> 2 -> 4` settles cleanly, no DRM errors.

## Build / validation

- All 13 MangoHud patches (`0001`..`0013`) `git am` cleanly on MangoHud v0.8.4.
- `packages/build-local.sh mangohud` on `odin3` built `mangohud-0.8.4-1.fc44.armada.aarch64.rpm`, 1,937,599 bytes, sha256 `3db76b966bb45571534a7b3c6485958cd15fd8d915b83512c0203b7cf0071e9d`.
- Device `odin3` restored to stock after testing: `~/.config/gamescope-session-plus/sessions.d/steam` removed, stock `/usr/bin/gamescope` + `/usr/bin/mangoapp` running, `mh-dev` container and `~/h2-build*`/`~/mh-test` removed.
- Armada branch: `geeksville/armada:h2-overlay-bandwidth` (`858324c`, `90faa0d` off `f5af3ab`).

## Open items

- Physical Steam-button QAM / Steam overlay open-close test on `odin3` (visual stutter/flicker check when the real overlay plane replaces the removed blank placeholder). Synthetic Shift+Tab via XTest did not open the Steam overlay. With 4 VIG pipes there is room for game + `mangoapp` + overlay = 3 planes.
- Item 3 from the audit (`mangoapp` per-frame redraw: ~+90 ms/s CPU, +6-16 extra standalone DRM commits/s under `GAMESCOPE_DISABLE_ASYNC_FLIPS=1`) is untouched; the coalescing fix for that was shelved.

