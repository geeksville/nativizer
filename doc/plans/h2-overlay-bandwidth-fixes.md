# Implementation Plan: Fix H2 — Overlay Plane Scanout Bandwidth & DPU Clock Waste on Odin 3 / Armada OS

**Date:** 2026-12-19
**Target audience:** Junior coding agent executing independently
**Evidence source:** `doc/reports/odin3-stage3-pipeline-audit.md` (§1 item 3, §2, §3 H2, §4 items 4 & 5)
**Target repo:** `armada-os/armada` (fork `geeksville/armada`; never push/open PRs without explicit user approval — follow `armada/AGENTS.md` strictly)
**Primary test device:** AYN Odin 3 (`armada@odin3`, SM8750 / Adreno 830, `1080×1920 @ 120 Hz` right-rotated panel, `Armada 20261218.f5af3ab`+, Linux `7.2.6`)
**Outcome (2026-12-20):** PR #1150 (`geeksville/armada:h2-overlay-bandwidth`, commits `858324c` + `8a7aeb5`) ships **WS1 + WS3** (WS3 renumbered to patch `0012`). **WS2 (preset 2 HUD-width fit) was discarded** from the branch/PR — it changed generic MangoHud layout code for only ~0.69 GB/s preset-2-only extra gain; almost all savings come from WS1 (not scanning out the blank/black overlay placeholder regions). See `doc/reports/h2-overlay-bandwidth.md`.

---

## 0. Executive Summary — What H2 Is and What You Are Fixing

In Stage 3 testing on AYN Odin 3 (Valheim at 1920×1080 @ 120 Hz, inline-rotated direct scanout on `msm` DPU 12.0), three independent defects inflate Display Processing Unit (DPU) scanout memory bandwidth (`bw_ctl` / `llcc_mc`) and DPU core clock (`core_clk_rate`), wasting SoC/DRAM power on every frame:

| Workstream | Defect | Measured Baseline (Odin 3, 120 Hz) | Expected Result After Fix | Target in `armada` |
| --- | --- | --- | --- | --- |
| **WS1 (Highest impact — runs in *every* game, overlay hidden or shown)** | Gamescope paints a static transparent `1920×1080` `AR24` blank Steam-overlay placeholder on `plane-2` (`sspp_1`/`sspp_2`, `fb=279`) whenever the Steam overlay is hidden. On Odin 3 (4 VIG pipes), Armada patch `0042` never drops it because the planes accept it — doubling DPU memory bandwidth on every frame. | Hidden overlay (`A0-off`): **2 planes**, `bw_ctl = 4,373 MB/s`, `llcc_avg = 4.37 GB/s` (50% is the blank layer). | Hidden overlay (`A0-off`): **1 plane** (game only), `bw_ctl = 2,186 MB/s` (**−50%**), `llcc_avg = 2.19 GB/s`. | `system_files/usr/share/gamescope-session-plus/sessions.d/steam` (or `packages/gamescope/` fallback) |
| **WS2 (Preset 2 horizontal bar outlier)** | MangoHud Preset 2 enables `horizontal=1` while `horizontal_stretch` defaults to `true` (`src/overlay_params.cpp:874`), so `render_imgui()` sets the ImGui window width to `io.DisplaySize.x` (`1920 px`). Armada `mangohud` patch `0011` (`fit_window()`) bounds ImGui vertices including the 1920-wide background quad, so the X11 window stays `1920×64`. Rotated 270°, `1920×64` becomes `64×1920+1016+0`, spanning all 1,920 vertical lines and voting a **full-screen** `+2,186 MB/s`. | Preset 2 (`A2-p2`): `mangoapp` FB `1920×64`, `crtc_pos = 64×1920+1016+0`, overlay adds **`+2,186 MB/s`** (`bw_ctl` `4,373 → 6,559 MB/s`, `+50%`). | Preset 2 (`A2-p2`): `mangoapp` FB shrinks to actual content width (~`900–1300×64`), cutting Preset 2 overlay `bw_ctl` by **~35–55%** (`−0.8 to −1.2 GB/s`) with no visual clipping. | `packages/mangohud/` (new patch `0012-...`) |
| **WS3 (Preset 4 clock and bandwidth bump)** | MangoHud Preset 4 (`full=1`, `frame_timing_detailed=1` + `debug=1` + 8 individual `core_load` text rows) grows to `352×768` logical pixels. The msm DPU scales a rotated plane's bandwidth/clock vote by `src_height / dst_height` (`H / 352`, truncated by integer `mult_frac`), so `H ≥ 2W` (704 px) doubles the `bw_ctl` vote and `H² > 1080 × W` (≈617 px) pushes the DPU clock above the 269 MHz mode clock. | Preset 4 (`A4-p4`): `mangoapp` FB `352×768`, `crtc_pos = 768×352+312+0`, `core_clk_rate = 417 MHz`, overlay adds **`+802 MB/s`** (2× the 401 MB/s base vote). | Preset 4 (`A4-p4`): logical height **`≤ 512 px`** (`352×512`), **`core_clk_rate = 269 MHz` (−35%)**, overlay `bw_ctl` drops **`+802 → +401 MB/s` (−50%)**. | `packages/mangohud/` (new patch `0013-...`) |

### Important DPU Bandwidth Math (Understand Before Coding!)

The DPU vote numbers come from `msm`'s `_dpu_plane_calc_bw()` and
`_dpu_plane_calc_clk()` (`drivers/gpu/drm/msm/disp/dpu1/dpu_plane.c`) with
`bw_inefficiency_factor = 120`, `clk_inefficiency_factor = 105` and
`min_prefill_lines = 35` for SM8750 (`dpu_12_0_sm8750.h`):

- `bw = src_width * vtotal * fps * 4 * scale_factor * 1.2` (bytes/s), where
  `scale_factor = mult_frac(src_height, 1, dst_height)` when `src_height > dst_height`
  and the integer `mult_frac` truncates (`768/352` = 2, `640/352` = 1).
- `clk = dst_width * vtotal * fps * (src_height / dst_height) * 1.05`; the CRTC
  clock is `max(mode_clk, max plane clk)` with
  `mode_clk = hdisplay * vtotal * fps * 1.05` = 269,030,160 Hz on `1080×1920@120`.
- For a rotated overlay of logical `W×H` the DPU sees `src_width = W`,
  `src_height = H`, `dst_height = W`, `dst_width = H`:
  - `H=768, W=352` → bw factor `352 × 2 = 704` → `+801,682 kB/s`, clk 417,404,368 Hz.
  - `H=640, W=352` → bw factor `352 × 1 = 352` → `+400,841 kB/s`, clk ≈290 MHz.
  - `H=576/512/288, W=352` → bw factor 352 → `+400,841 kB/s`, clk `max(...)` = 269 MHz (mode clock).
  - `W=64, H=64` → `+72,880 kB/s`.
  - `A2-p2` (`1920×64`, W=1920, H=64): `+2,186,404 kB/s`; its width `W` is the clock driver
    (`H=64 < W` so no scale factor).

So keeping preset 4's logical height `≤ 512 px` (on the 32 px `fit_window()`
grid, with room for the `"Remaining Time"` row on battery) keeps the plane
clock at 269 MHz and its bandwidth vote at the 1× rate. (Stage 3's
"crosses the x = 540 layer-mixer split" hypothesis was a coincidence of the
sizes measured then: live tests at 640/576/512 px and the kernel formulas show
the drivers are the rotation scale ratio and integer truncation.)

---

## 1. Ground Rules & Safety Constraints (Read First!)

1. **Read `armada/AGENTS.md` before writing any code, comment, or commit message.**
   - **Do NOT commit, push, open PRs, or post GitHub comments** unless the human explicitly asks. Leave changes in the working tree (or staged with `git add`) for human review.
   - **No AI/tool attribution trailers** (`Co-Authored-By:`, etc.) anywhere. Patch `From:` must be `Kevin Hester <kevinh@geeksville.com>`.
   - **Comments:** default to *no comment*. Only add a short one-line comment for a hidden constraint, upstream workaround, or invariant. No first-person ("we", "our"), no em/en dashes (`—`, `–`) in comments or `PATCHES.md`, no debug-session history.
   - **`PATCHES.md`:** every new patch under `packages/<pkg>/patches/` gets an entry with `source: armada` (no `notes:` for original Armada patches).
2. **Never mutate `/usr` on `odin3`!** Armada OS is an immutable bootc image.
   - Build inside a Fedora 44 arm64 podman container on `odin3` (see `.clinerules/skills/target-container-build/SKILL.md`).
   - Test Gamescope env/binary changes via `~/.config/gamescope-session-plus/sessions.d/steam`.
   - Test `mangoapp` by staging to `~/mh-test/bin/mangoapp` and overriding `PATH` in `~/.config/gamescope-session-plus/sessions.d/steam` (or restarting the user `mangoapp` process during fast iteration), and **always restore `~/.config/gamescope-session-plus/sessions.d/steam`** when done.
3. **Never write logs or build trees to `/tmp` on `odin3`** (`/tmp` is RAM-backed tmpfs). Use `~/h2-build/` on `/var/home/armada`.
4. **Never use `pkill -f` over SSH with a pattern that matches your SSH command line.**
5. **Do not break other Armada devices!** Armada supports SM8250 (offline rotator, 1 rotated plane), SM8550/SM8650/SM8750 (inline rotator, 4 VIG pipes), SM7750 (Retroid Pocket Duo), and landscape/portrait/left/right panels.
6. **Before committing anything to `nativizer`**, run `./tools/check-no-pii.sh`.

---

## 2. Workstream 1 (WS1): Eliminate the Blank Steam-Overlay Placeholder Plane

### 2.1 Root Cause in Code (Already Verified)

1. **`packages/gamescope/patches/0033-steamcompmgr-optional-blank-overlay-placeholder.patch`:**
   - Adds `PaintBlankOverlayPlaceholder()` in `src/steamcompmgr.cpp`:
     ```cpp
     static bool PaintBlankOverlayPlaceholder()
     {
         static const bool s_bPaint = !env_to_bool( getenv( "GAMESCOPE_NO_BLANK_OVERLAY_LAYER" ) );
         return s_bPaint;
     }
     ```
   - Gates both `nReservedLayers++` and the `vulkan_get_hacky_blank_texture()` fallback layer push on `PaintBlankOverlayPlaceholder()`.
   - Currently ONLY `Retroid Pocket Duo` / `Duo Lite Plus` set `export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` (`packages/gamescope-session/patches/0010` and `0014`).
2. **`packages/gamescope/patches/0042-drm-scan-out-without-the-blank-overlay-placeholder-when-it-does-not-fit.patch`:**
   - Marks the placeholder (`layer->blankPlaceholder = true`) and adds `WithoutBlankPlaceholders()` in `src/Backends/DRMBackend.cpp`.
   - **Why it does NOT help Odin 3:** `0042` only calls `WithoutBlankPlaceholders()` *after* `drm_prepare()` fails. Because Odin 3's SM8750 DPU has 4 VIG inline-rotator pipes (`sspp_0..3`), `drm_prepare()` *succeeds* with the blank `1920×1080` `AR24` layer on `plane-2`, so Gamescope scans out 8.4 MB × 120 Hz = **2.19 GB/s of transparent zeros** continuously while playing any game.
3. **Why Gamescope originally added `temporaryHackyBlankImage` (critical regression risk to test!):**
   - Upstream comment in `src/steamcompmgr.cpp:3658`: `// To avoid stutter when toggling the overlay on`. On some desktop GPUs (specifically older AMD `amdgpu` DC), adding a DRM plane on the fly triggered a bandwidth/modeset hiccup.
   - **You MUST test whether toggling Steam Overlay / Quick Access Menu (QAM) on and off causes any stutter, flicker, black frame, or compositor fallback on Odin 3 with `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1`!**

- **Key takeaway:** On a rotated portrait panel (`1080×1920`), **logical width `W`** becomes **panel scanline span `crtcH`** and scales the bandwidth vote, while **logical height `H`** becomes `crtcW` and drives the clock vote `H × vtotal × fps × H/W × 1.05` and the integer `mult_frac(H,1,W)` bandwidth scale factor. Keeping `H ≤ 512` keeps the DPU at 269 MHz and the 1× vote.


### 2.2 Step-by-Step Execution Plan for WS1

#### Step 1A: Zero-build live test on `odin3` (5 minutes)

`GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` is **already compiled into stock `/usr/bin/gamescope` on `odin3` via patch `0033`!** Test it before writing any C++:

1. On `odin3`, first run `tools/scratch/gamescope-revert-odin3.sh` (if not yet run) so stock `/usr/bin/gamescope` is active.
2. Create `~/.config/gamescope-session-plus/sessions.d/steam` containing:
   ```bash
   export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1
   ```
   and restart Game Mode (`systemctl --user restart gamescope-session-plus@steam.service` or reboot).
3. Launch Valheim (or any fullscreen Vulkan game in Game Mode) and check via SSH:
   - Verify `/proc/$(pidof gamescope)/environ` contains `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1`.
   - Read `/sys/kernel/debug/dri/1/state` and `/sys/kernel/debug/dri/1/crtc-0/state` with MangoHud **hidden** (`preset=0`):
     - **Expected:** Only **1 active plane** (`plane-0`, `XR24 1920×1080`, `sspp_0`). `plane-2` / `fb=279` blank `AR24 1920×1080` is **GONE**.
     - **Expected:** `bw_ctl` drops **`4372808k` → `2186404k` (−50.0%)**, `llcc_mc` avg drops **`4.37 → 2.19 GB/s`**, `core_clk_rate` stays `269 MHz`, `gamescope` GPU stays `0.00 ms/s`.
   - With MangoHud **shown** (`preset=1..4`):
     - **Expected:** Only **2 active planes** (game + `mangoapp`), never 3.
4. **Stutter / Transition Regression Test (mandatory!):**
   - While Valheim runs at 60 FPS and uncapped (~87 FPS), press the **Steam** button and **QAM (`...`)** button 10+ times each, trigger a Steam toast notification (screenshot or volume OSD), and toggle MangoHud presets `0 → 4 → 0`.
   - Inspect visually AND check `journalctl --user -u gamescope-session-plus@steam` + `dmesg`:
     - Verify zero black flash, zero >1-vblank hiccup, zero `drmModeAtomicCommit` failures / `EINVAL`, and zero stuck GPU composition (`gGPU` returns to `0.00 ms/s` and active planes return to **1 plane / `2,186 MB/s`** after QAM closes).
5. **Measure battery / SoC power delta (bonus validation):**
   - Unplugged on battery at fixed screen brightness, static Valheim scene capped at 60 FPS, overlay hidden: capture 60 s with `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=0` vs `1` and record `bw_ctl`, `llcc_avg`, `disp_avg`, `power_w`, and `logFPS`.

#### Step 1B: Choose the Armada Implementation (Decision Gate)

- **Option A (Preferred — zero new Gamescope C++ patch, benefits all Armada handhelds):**
  - Every Armada target is a Qualcomm `msm` DPU handheld (SM7750, SM8250, SM8550, SM8650, SM8750). None are desktop AMD DC boards, SM8250 already drops the placeholder via `0042`, and SM7750 already disables it via `0033`.
  - Add `export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` to **`system_files/usr/share/gamescope-session-plus/sessions.d/steam`** (with one short ASCII comment per `armada/AGENTS.md`: `# Skip the hidden Steam overlay blank plane to avoid an extra full-screen DPU scanout.`).
  - Verify `gamescope-session-plus` sources `sessions.d/steam` *before* constructing `GAMESCOPECMD` (`packages/gamescope-session/patches/0004` confirms it does, with `set -a`; still verify `/proc/$(pidof gamescope)/environ` live!).
  - Users retain an easy opt-out (`export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=0` in `~/.config/gamescope-session-plus/sessions.d/steam`).
  - Do **not** add a C++ patch just to avoid allocating the 8.4 MB unused `temporaryHackyBlankImage` texture unless asked (unused memory costs 0 B/s of DPU bandwidth).
- **Option B (Fallback — ONLY if Step 1A shows real QAM-open stutter on Odin 3):**
  - Investigate *why* QAM-open stuttered. If a reserved placeholder plane is genuinely required on `msm`, shrink `vulkan_create_debug_blank_texture()` (`src/rendervulkan.cpp:3280`) from `1920×1080` to `64×64` (1:1 unscaled at `(0,0)`, `blackBorder = false`). That drops its DPU `bw_ctl` from `2,186 MB/s` down to `73 MB/s` (**−96.7%**) while keeping the plane allocated. Only pursue Option B if Option A fails Step 1A's stutter test.


---

## 3. Workstream 2 (WS2): Shrink MangoHud Preset 2 (`horizontal`) Width to Actual Content Bounds

### 3.1 Root Cause in Code (Already Verified in MangoHud `v0.8.4`)

Trace every line that turns Preset 2 into a `1920×64` full-width bar:

1. **`src/overlay_params.cpp:874`:** Default initialization sets:
   ```cpp
   params->enabled[OVERLAY_PARAM_ENABLED_horizontal_stretch] = true;
   ```
2. **`src/overlay_params.cpp:1316-1333` (`case 2:` in `presets()`):**
   - Sets `horizontal=1`, `legacy_layout=0`, `fps=1`, `table_columns=20`, `frame_timing=1`, `cpu_stats=1`, `gpu_stats=1`, `ram=1`, `vram=1`, `battery=1`, `hud_no_margin=1`, `gpu_power=1`, `cpu_power=1`, `battery_watt=1`, `battery_time=1`.
   - Does **NOT** set `horizontal_stretch=0`.
3. **`src/overlay.cpp:681-682` (`render_imgui()`):**
   ```cpp
   } else if (real_params->enabled[OVERLAY_PARAM_ENABLED_horizontal]) {
       window_size = ImVec2(io.DisplaySize.x, real_params->height);
   ```
   This forces the ImGui `"Main"` window background rectangle to `1920 px` wide (`io.DisplaySize.x`).
4. **Upstream bug trap in `src/overlay.cpp:713-716` and `389-403`!** Look closely:
   ```cpp
   // src/overlay.cpp:713-716 (BROKEN upstream formula!):
   if(!real_params->enabled[OVERLAY_PARAM_ENABLED_horizontal_stretch]) {
       float content_width = ImGui::GetContentRegionAvail().x - (real_params->table_columns * 64);
       window_size = ImVec2(content_width, real_params->height);
   }
   ```
   **DO NOT just set `horizontal_stretch=0` without fixing that formula!**
   - `ImGui::GetContentRegionAvail().x` inside the last table column is the remaining width in one cell, NOT the rendered table width! Subtracting `table_columns * 64` produces a **garbage/negative width**.
   - `position_layer()` at `src/overlay.cpp:389-403` also has a broken `content_width = real_params->table_columns * 64` offset for `TOP_CENTER` / `BOTTOM_CENTER`!
5. **`packages/mangohud/patches/0011-mangoapp-fit-the-overlay-window-around-the-HUD.patch` (`src/app/main.cpp:fit_window()`):**
   - `fit_window()` computes `[x0, y0, x1, y1]` over **all** `ImDrawVert` vertices in `draw_data->CmdLists`.
   - Because ImGui draws the translucent background quad across `[0, 0, window_size.x, window_size.y]` = `[0, 0, 1920, ~36]`, `x1` is always `1920.0f`, so `fit_window()` rounds up to `1920×64`.

### 3.2 Exact Fix Design for WS2

Fix ImGui horizontal auto-sizing cleanly in `src/overlay.cpp` + `src/overlay_params.cpp` so both the translucent background box AND `fit_window()` tightly wrap the rendered horizontal HUD elements:

1. **Measure the true horizontal content width in `src/overlay.cpp` (`render_imgui()`):**
   - When `real_params->enabled[OVERLAY_PARAM_ENABLED_horizontal] && !real_params->enabled[OVERLAY_PARAM_ENABLED_horizontal_stretch]`:
     - In Dear ImGui, `ImGui::GetCurrentWindow()->DC.CursorMaxPos.x` is the exact maximum X coordinate reached by all widgets/tables inside the window (what ImGui's own `AlwaysAutoResize` computes).
     - Right after `ImGui::EndTable()` (replacing lines 713–716):
       ```cpp
       if (real_params->enabled[OVERLAY_PARAM_ENABLED_horizontal] &&
           !real_params->enabled[OVERLAY_PARAM_ENABLED_horizontal_stretch]) {
           ImGuiWindow* win = ImGui::GetCurrentWindow();
           float content_w = (win->DC.CursorMaxPos.x - win->Pos.x) + ImGui::GetStyle().WindowPadding.x;
           window_size.x = std::clamp(content_w, 64.0f, io.DisplaySize.x);
       }
       ```
     - **Important check (also evaluate `ImGuiWindowFlags_AlwaysAutoResize`):**
       - Remember `src/overlay.cpp:681-682` sets `window_size = ImVec2(io.DisplaySize.x, real_params->height);` *before* `ImGui::Begin("Main")` runs, while `position_layer()` ran *before* `render_imgui()` using the previous frame's `window_size`.
       - Verify during live testing that when a number widens (e.g., `99 FPS → 100 FPS` or `9.9W → 12.4W`), `ImGui::BeginTable(..., ImGuiTableFlags_NoClip | ImGuiTableFlags_SizingFixedFit | ImGuiTableFlags_NoHostExtendX)` still expands `DC.CursorMaxPos.x` beyond the previous `window_size.x` so `window_size.x` grows immediately (triggering `render()`'s settling pass in `src/app/main.cpp:422-432`).
       - If `SetNextWindowSize` clips `CursorMaxPos.x` on growth, pass `ImGuiWindowFlags_AlwaysAutoResize` to `ImGui::Begin("Main", ...)` when `horizontal && !horizontal_stretch` (skipping `SetNextWindowSize` in `position_layer()` for that case, and reading `window_size = ImGui::GetWindowSize()` before `ImGui::End()`). Pick whichever passes both growth and shrink tests cleanly with zero jitter or right-edge clipping!
2. **Fix `position_layer()` (`src/overlay.cpp:389-403`):**
   - For `LAYER_POSITION_TOP_CENTER` and `LAYER_POSITION_BOTTOM_CENTER`, remove the broken `float content_width = (real_params->table_columns * 64);` branch when `!horizontal_stretch`. Once `window_size.x` is the real bar width, `(width / 2) - (window_size.x / 2)` centers it accurately.
3. **Disable full-screen stretch by default for Preset 2 (`src/overlay_params.cpp`, `case 2:`):**
   - Add `add_to_options(params, "horizontal_stretch", "0");` inside `case 2:` of `presets()`.
   - Verify in `parse_overlay_config()` (`src/overlay_params.cpp:1030-1035`) and `parse_overlay_env()` that user-supplied `horizontal_stretch=1` in `MangoHud.conf` or `MANGOHUD_CONFIG` still overrides the preset default!
4. **Verify interaction with `fit_window()` (`0011`):**
   - No changes should be needed in `fit_window()`. Once the ImGui background quad is ~`1000–1200 px` wide, `fit_window()` automatically resizes the X11 window to `ceil(content_w / 32) * 32 × 64` (saving **~0.8–1.2 GB/s** of DPU `bw_ctl` and ~40–47% of `mangoapp` fill rate).
   - Check that no draw-list item (such as `horizontal_separator()` or logging dot) emits vertices past `window_size.x`.


---

## 4. Workstream 3 (WS3): Keep MangoHud Preset 4 Height ≤ 512 px (Stay at 269 MHz and 1× Vote)

### 4.1 Why Preset 4 Currently Hits 768 px and Bumps the DPU Clock/Bandwidth Vote

1. **The msm DPU cliff on `1080×1920 @ 120 Hz` handhelds (verified formula, see the DPU math section above):**
   - For a rotated HUD of logical `W×H` the DPU sees `src_width = W`, `src_height = H`, `dst_width = H`, `dst_height = W`.
   - `bw = W × vtotal × fps × 4 × mult_frac(H, 1, W) × 1.2` → for `W=352` the vote doubles once `H ≥ 2W = 704 px` (`768/352` truncates to 2, `640/352` to 1).
   - `clk = H × vtotal × fps × H/W × 1.05`, and `core_clk = max(mode_clk = 269,030,160 Hz, plane clk)` → the HUD clock exceeds the mode clock once `H² > 1080 × 352` (≈617 px). Live probes: `352×768 → 417 MHz / +802 MB/s`, `352×640 → 290 MHz / +401 MB/s`, `352×576` and `352×512 → 269 MHz / +401 MB/s`.
   - Because `fit_window()` snaps to **`32 px` multiples**, a target of `y1 ≤ 480 px` plugged-in (so the `"Remaining Time"` row on battery still fits `≤ 512 px`) keeps `H ≤ 512`, comfortably under both the 704 px bandwidth step and the ~617 px clock step.

2. **What is inside Preset 4 right now that makes it `768 px` tall?**
   Inspect `src/overlay_params.cpp:1350-1384` (`case 4:` in `presets()`) and `src/hud_elements.cpp`:
   - `full=1` enables `gpu_stats`, `cpu_stats`, `core_load` (**8 separate CPU0..CPU7 vertical rows on Odin 3!**), `vram`, `ram`, `network`, `battery` (+ `"Remaining Time"` row when discharging!), `fan`, `fsr`/`UPSCALER`, `hdr`, `fps`, `gpu_name`, `vulkan_driver`, `refresh_rate`, `time`, etc.
   - `frame_timing_detailed=1` forces the `ImPlot` frametime graph to **`125 px` tall** (`src/hud_elements.cpp:1007`) instead of `50 px`.
   - `debug=1` adds `gamescope_frame_timing()` (`src/hud_elements.cpp:1328-1405`), which draws **two more 50 px graphs** (`App` + `Latency`) with headers/spacers (~`160 px`) whenever gamescope debug timings are populated.
   - `font_size = 24` (`font_scale = 1.0`).
   - Total height on Odin 3 (`8 cores`): ~`740–768 px` → `fit_window()` snaps to `352×768`.

### 4.2 Step-by-Step Design for WS3 (Inspect Live First, Then Trim Cleanly)

#### Step 3A: Measure exact per-section pixel heights on `odin3`

Before editing layout options, instrument or screenshot Preset 4 on `odin3` (log `func.name` and `ImGui::GetCursorPosY()` delta per element in `render_imgui()` for one frame) so you have exact pixel numbers for an 8-core SM8750:
1. How many pixels does `core_load` take with `core_bars=0` (8 text rows) vs `core_bars=1` (1 histogram, `50 px` at `src/hud_elements.cpp:540`)? Expect **~150–180 px saved** immediately!
2. How many pixels does `frame_timing` take with `frame_timing_detailed=1` (`125 px` plot) vs `frame_timing_detailed=0` (`50 px` plot) or a `64 px` detailed plot?
3. Does `debug=1` (`gamescope_frame_timing`: `App` + `Latency` graphs) actually draw on `odin3`?
4. Which desktop-only rows (`gpu_fan`, `gpu_junction_temp`, `gpu_voltage`, `gpu_mem_temp`, `gpu_power_limit`, `time`, `gpu_name`, `vulkan_driver`, `network`) actually render on `odin3`, and how tall is each?

#### Step 3B: Apply the minimal readable trim to hit `y1 ≤ 480 px` plugged-in (`≤ 512 px` on battery)

- **Preserve readability and SteamOS Preset 4 expectations:** Keep GPU, CPU (all 8 cores visible!), RAM/VRAM, battery/wattage/remaining-time, FPS, frametime graph with min/max, HDR/UPSCALER/refresh info.
- **Recommended levers (apply in this order until `y1 ≤ 480 px` plugged-in so discharging battery's extra `+24 px` `"Remaining Time"` row still stays `≤ 512 px`):**
  1. **`add_to_options(params, "core_bars", "1");`** in `case 4:` (or Qualcomm/handheld branch in `case 4:` — note `src/overlay_params.cpp:1380-1392` already has a handheld-specific block inside `case 4:` for Steam Deck / Z1 APUs!). Replaces 8 vertical text lines with one clean 8-bar histogram (~`−150 px`).
  2. **Compact the frametime graph:** either set `frame_timing_detailed=0` (`125 → 50 px`, saves `75 px`, keeps the `min/max` header + full ImPlot frametime graph) OR reduce the detailed plot height from `125` to `64–72 px` if the Y-axis tick labels remain crisp and legible.
  3. **Check `debug=1` (`gamescope_frame_timing`) and dead desktop rows:** if `App`/`Latency` graphs render (~`160 px`) or dead/blank rows appear on `msm` (`gpu_fan`, `gpu_junction_temp`, `gpu_voltage`, `gpu_mem_temp`, `gpu_power_limit`), disable dead sensors just like lines 1384–1391 already do for AMD handheld APUs.
  4. **Last resort only if still > 480 px:** slightly tighten `font_scale` (e.g. `0.9`) or `cellpadding_y` — avoid making text hard to read on a 6-inch screen if levers 1–3 already reach `≤ 480 px`!
- **Hard invariant to verify ON BATTERY (discharging!) AND plugged-in:**
  - `mangoapp` window height **`≤ 512 px`** (`352×480` or `352×512`).
  - `crtc_pos` on Odin 3 has **`crtcX ≥ 540`** (e.g., `512×352+568+0` or `480×352+600+0`).
  - `/sys/kernel/debug/dri/1/crtc-0/state` reports **`core_clk_rate: 269030160` (`269 MHz`)**, NOT `417404368` (`417 MHz`).
  - Preset 4 `bw_ctl` delta over game-only is **`~+401 MB/s`** (single LM), NOT `+802 MB/s` (dual LM).


---

## 5. Build, Deploy & Test Workflow on `odin3`

Follow `.clinerules/skills/target-container-build/SKILL.md` for all container builds.

### 5.1 Pre-flight on `odin3`

```bash
# 1. Confirm odin3 is reachable and shelved Gamescope test build is reverted:
ssh armada@odin3 'bash -s' < tools/scratch/gamescope-revert-odin3.sh
# (If sessions.d/steam was removed, reboot or restart Game Mode so stock /usr/bin/gamescope is active.)

# 2. Verify stock state:
ssh armada@odin3 'gamescope --version | head -1; rpm -q terra-gamescope mangohud; df -h /var/home'
```

### 5.2 Fast Incremental Build Loop for `mangohud` (`mangoapp`) on `odin3`

Do **not** run a full RPM build on every C++ tweak. Build inside a persistent Fedora 44 arm64 podman container on `odin3` (mirrors `packages/mangohud/build.sh` and `packages/toolchain.env`):

1. Clone `armada-os/armada` (latest `main`) into `~/h2-build/armada` on `odin3`.
2. Clone `flightlessmango/MangoHud` tag `v0.8.4` into `~/h2-build/MangoHud` and apply `packages/mangohud/patches/0001`..`0011` with `git am` (exact Armada base).
3. Start a persistent builder container using Armada's pinned image from `packages/toolchain.env`:
   ```bash
   BUILDER_IMAGE=registry.fedoraproject.org/fedora@sha256:0c6072366ebf8ea1c8c0f3a118aad3e9a9247d3065d499e54d62968f69351966
   podman run -d --name mh-dev -v /var/home/armada/h2-build:/w:Z "$BUILDER_IMAGE" sleep infinity
   ```
4. Inside `mh-dev`, install the `BuildRequires` from `packages/mangohud/mangohud.spec` (`dnf -y install meson ninja-build gcc-c++ git-core vulkan-headers glslang-devel nlohmann-json-devel spdlog-devel glfw-devel libX11-devel libxkbcommon-devel wayland-devel mesa-libGL-devel libdrm-devel python3-mako dbus-devel libstdc++-static`) and build `src/mangoapp` with the exact spec flags:
   ```bash
   meson setup build \
     -Dmangoapp=true -Dmangohudctl=true -Dinclude_doc=false \
     -Duse_system_spdlog=enabled -Dwith_wayland=enabled \
     -Dwith_xnvctrl=disabled -Dtests=disabled -Dwith_fex=true
   ninja -C build src/mangoapp
   ```
5. **Non-destructive live test of patched `mangoapp` on `odin3`:**
   - Stage the binary to `~/mh-test/bin/mangoapp`.
   - Check `ps -o pid,ppid,args -p $(pidof mangoapp)` to confirm how `mangoapp` was launched.
   - Cleanest full-session test: prepend `export PATH="/var/home/armada/mh-test/bin:$PATH"` in `~/.config/gamescope-session-plus/sessions.d/steam` and restart Game Mode (`systemctl --user restart gamescope-session-plus@steam.service`). Verify `readlink -f /proc/$(pidof mangoapp)/exe` prints `/var/home/armada/mh-test/bin/mangoapp`.
   - For rapid layout iteration without restarting Game Mode, capture `tr '\0' '\n' < /proc/$(pidof mangoapp)/environ`, stop `mangoapp`, and re-launch `~/mh-test/bin/mangoapp` with the exact same `DISPLAY=:0`, `MANGOHUD_CONFIGFILE`, and `GAMESCOPE_WAYLAND_DISPLAY` — then confirm via `/sys/kernel/debug/dri/1/state` that Gamescope re-attaches `plane-1` cleanly.
6. **Final RPM build verification (mandatory before finishing!):**
   - Export your MangoHud patch(es) with `git format-patch` (`From: Kevin Hester <kevinh@geeksville.com>`), register each in `packages/mangohud/mangohud.spec` (`Patch12:` etc.) and `packages/mangohud/PATCHES.md` (`source: armada`).
   - Run `packages/build-local.sh mangohud` inside `~/h2-build/armada` on `odin3` and verify a clean `mangohud-0.8.4-1.fc44.armada.aarch64.rpm` builds with zero patch fuzz or errors.
   - If WS1 only edits `system_files/usr/share/gamescope-session-plus/sessions.d/steam`, run `bash -n` and `shellcheck` on it (plus any tests under `armada/tests/`). If Option B touched `packages/gamescope/`, run `packages/build-local.sh gamescope`.


---

## 6. Verification Matrix & Hard Acceptance Criteria

Capture before/after data on `odin3` (Valheim at 1920×1080 @ 120 Hz, using `tools/scratch/overlay_stage3_collect.py` or a targeted preset sweep) covering **both plugged-in AND discharging on battery**:

| Case | Baseline (Stage 3) | Target After H2 Fixes | Required |
| --- | --- | --- | --- |
| **`A0-off` (hidden overlay, WS1)** | 2 planes (`XR24` + blank `AR24`), `bw_ctl = 4,373 MB/s`, `llcc = 4.37 GB/s`, DPU `269 MHz` | **1 plane** (`XR24` only), **`bw_ctl = 2,186 MB/s` (−50%)**, `llcc = 2.19 GB/s`, DPU `269 MHz`, `gGPU = 0.00 ms/s` | Yes |
| **`A1-p1` (Preset 1, WS1)** | 3 planes, `bw_ctl = 4,446 MB/s`, DPU `269 MHz` | **2 planes**, **`bw_ctl = 2,259 MB/s` (−49%)**, DPU `269 MHz`, `gGPU = 0.00 ms/s` | Yes |
| **`A2-p2` (Preset 2, WS1+WS2)** | 3 planes, `mangoapp` `1920×64` (`crtc 64×1920`), `bw_ctl = 6,559 MB/s`, DPU `269 MHz` | **2 planes**, `mangoapp` width **`< 1400 px`** (tight to content, e.g. `~1024–1216×64`), **`bw_ctl ≤ 3,600 MB/s` (−45%+)**, DPU `269 MHz`, zero clipped text | Yes |
| **`A3-p3` (Preset 3, WS1)** | 3 planes, `352×288`, `bw_ctl = 4,774 MB/s`, DPU `269 MHz` | **2 planes**, `352×288`, **`bw_ctl = 2,587 MB/s` (−46%)**, DPU `269 MHz`, `gGPU = 0.00 ms/s` | Yes |
| **`A4-p4` (Preset 4 plugged-in, WS1+WS3)** | 3 planes, `352×768` (`crtcX=312`), **`bw_ctl = 5,174 MB/s`**, **DPU `417 MHz`** | **2 planes**, height **`≤ 512 px`** (`crtcX ≥ 568`), **`bw_ctl ≤ 2,600 MB/s` (−50%)**, **DPU `269 MHz` (−35%)**, `gGPU = 0.00 ms/s` | Yes |
| **`A4-p4` (Preset 4 ON BATTERY, WS1+WS3)** | Not tested in Stage 3 (adds `"Remaining Time"` row!) | **2 planes**, height STILL **`≤ 512 px`** (`crtcX ≥ 568`), **DPU `269 MHz`**, zero clipped rows | Yes |
| **Steam Overlay & QAM open/close ×10 (WS1)** | — | Zero visual stutter/flicker, zero `EINVAL`/`dmesg` errors, returns cleanly to **1 plane / `2,186 MB/s`** | Yes |
| **Preset 2 with explicit `horizontal_stretch=1` (WS2)** | `1920×64` | User override still stretches to `1920×64` | Yes |
| **Preset 2 positions (`top-left`, `top-center`, `bottom-center`, `top-right`) (WS2)** | — | Properly aligned and unclipped in all 4 positions | Yes |
| **Preset cycle `0 → 1 → 2 → 3 → 4 → 0` + `A6-forcecomp`** | — | Direct scanout (`gGPU = 0.00 ms/s`) on all presets; `fit_window()` resizes cleanly with no stuck geometry | Yes |

---

## 7. Pitfalls & Gotchas (Read Before Starting)

1. **Do NOT confuse `0x2400035` (Steam Big Picture's X11 window) with `plane-2` (`fb=279`)!**
   - `0x2400035` is Steam's mapped X11 window on `:0`; `plane-2` (`fb=279`, `AR24 1920×1080`) is Gamescope's **internal** `temporaryHackyBlankImage` pushed in `steamcompmgr.cpp:3654` (`vulkan_get_hacky_blank_texture()`) whenever the Steam overlay is hidden. `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` suppresses that internal blank layer.
2. **Do NOT set `horizontal_stretch=0` without fixing `src/overlay.cpp:713-716`!**
   - Upstream MangoHud's `GetContentRegionAvail().x - (table_columns * 64)` formula is broken and yields negative/corrupt widths. Replace it with real measured content width (`DC.CursorMaxPos.x` or `AlwaysAutoResize`) and also remove the bogus `table_columns * 64` offset in `position_layer()` (`src/overlay.cpp:389-403`).
3. **`fit_window()` rounds up to 32 px multiples, and the DPU vote is stepped**
   - Preset 4's logical height `H` drives both the clock (`H × vtotal × fps × H/W × 1.05`) and the integer `mult_frac(H,1,W)` bandwidth factor; keep the final 32-px-snapped height `≤ 512 px` (`y1 ≤ 512.0f`, targeting `≤ 480 px` plugged-in so the battery `"Remaining Time"` row still fits `≤ 512 px`). Both `H=512` and `H=576` measured 269 MHz / 1× vote, but 512 leaves margin.
4. **`fit_window()` has a 1-second shrink timer:**
   - When switching presets (e.g., Preset 4 → Preset 2 → Preset 1), wait >2 s before dumping `/sys/kernel/debug/dri/1/state` so the shrink hysteresis finishes.
5. **Keep changes separated into two clean tracks:**
   - **Track 1 (WS1 — Gamescope/session):** standalone, tiny, zero MangoHud risk, gives −50% DPU bandwidth in *every* game.
   - **Track 2 (WS2 + WS3 — MangoHud):** cleanly scoped to `packages/mangohud/`, verified with `packages/build-local.sh mangohud`.

---

## 8. Deliverables Checklist (Before Handing Back for Review)

- [ ] **Live verification data** saved under git-ignored `artifacts/mangohud-overhead/h2-validation/` (`dumps_end.json` for `A0-off`, `A1-p1`, `A2-p2`, `A3-p3`, `A4-p4` plugged-in, `A4-p4` on battery, plus QAM toggle log).
- [ ] **Clean Armada working-tree changes** (left uncommitted/staged per `armada/AGENTS.md` for human review):
  - WS1: `system_files/usr/share/gamescope-session-plus/sessions.d/steam` (or `packages/gamescope/` patch if Option B was needed), live-tested with zero QAM stutter.
  - WS2 + WS3: `packages/mangohud/patches/0012-...patch` (and `0013-...patch` if split), `packages/mangohud/mangohud.spec`, `packages/mangohud/PATCHES.md`, verified via `packages/build-local.sh mangohud`.
  - Every comment, patch commit message, and `PATCHES.md` entry audited against `armada/AGENTS.md` (plain ASCII, no first person, no AI trailers, `From: Kevin Hester <kevinh@geeksville.com>`).
- [ ] **Results summary** appended to `doc/reports/odin3-stage3-pipeline-audit.md` (before/after table matching §6), and `.clinerules/activeContext.md` updated.
- [ ] **Device cleaned up** (`podman rm -f mh-dev`, `~/h2-build` / `~/mh-test` removed, temporary `~/.config/gamescope-session-plus/sessions.d/steam` reverted unless human asks to keep it).
- [ ] `./tools/check-no-pii.sh` passes in `nativizer`.
