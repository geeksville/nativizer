# Investigation Plan: MangoHud (`mangoapp`) Overlay Overhead & Gamescope Composition Pipeline on AYN Odin 3 (Armada OS)

**Status:** Stages 0, 1 (capped + uncapped), 3 and Machlator Stage 4 (`0014`–`0016`) complete (2026-12-19) — grounded in live inspection of `odin3` (`Armada 20261218.f5af3ab`) and the current `armada-os/armada` Gamescope/MangoHud/kernel patch stack.
- Stage 1 Valheim A/B report: `doc/reports/odin3-valheim-mangohud.md`
- Stage 3 full-pipeline audit report (`H1–H9` scorecard + ranked optimizations + §5 Stage 4 validation): `doc/reports/odin3-stage3-pipeline-audit.md`
- Machlator Stage 4 implementation plan (Unity frame-drop elimination + Linux `GAMESCOPE_FPS_LIMIT` support): `doc/plans/machlator-presentation-fixes.md` — implemented as `mac-experiment/patches/common/fixes/0014`–`0016`, validated on `odin3` (Valheim 120 Hz uncapped `86.9–87.2` FPS overlay-hidden / `85.9–86.0` FPS preset 4 at 100% GPU, dropped frames `7–14% → 1.6–2.9%`; conditional `0017` not needed).
- Armada Gamescope Stage 4b implementation plan (coalesce `mangoapp`-only commits onto the next game commit): `doc/plans/gamescope-coalesce-mangoapp.md` — **SHELVED (2026-12-19)**; validated (extra DRM flips `+7–14/s → 0/s`, fixes `stats.pipe` over-reporting) but post-Stage-4 FPS gain ≤0.3 FPS, so the PRs are not submitted.
- Armada H2 implementation plan (blank Steam-overlay placeholder + MangoHud Preset 2 width + Preset 4 height): `doc/plans/h2-overlay-bandwidth-fixes.md` — implemented and validated 2026-12-20 (`doc/reports/odin3-stage3-pipeline-audit.md` §5.4).

---

## 1. Background & Problem Statement

Older Reddit / handheld reports describe turning on the MangoHud / SteamOS performance overlay (`mangoapp`) under Gamescope on Armada OS / AYN Odin 3 costing on the order of **~9 FPS**, plausibly due to memory bandwidth and how the overlay is composited into the final rotated frame.

Before assuming the cost is still ~9 FPS or guessing *why*, we need a **controlled, hardware-grounded measurement** on the current Odin 3 stack — starting with **Valheim** (AppID `892970`) — comparing **MangoHud hidden (`no_display` / preset 0) vs. shown (presets 1–4)**, followed by a systematic audit of the full **game → `mangoapp` → Gamescope → `msm` DPU** composition pipeline to identify which stages still burn GPU time, memory bandwidth, CPU time, or frame-pacing slack on Odin 3.

### Important discovery from pre-plan recon (2026-12-19)

Armada OS has **very recently landed a major optimization series** (Dec 16–18, 2026) directly targeting overlay composition overhead, and **it is already installed on `odin3`** (`terra-gamescope 3.17.0^1-1.121815.fc44.armada` and `mangohud 0.8.4-1.fc44.armada`, both built 2026-12-18):

- **Kernel (`msm` DPU 12.0, SM8750):**
  - `0066`: True SSPP **inline rotation v2.0.1** on all 4 VIG pipes (`sspp_0..3`, max pre-rotation height 1088, **requires UBWC** modifier `0x500000000000001`).
  - `0077`: Per-plane **IGC (257×1D) + 17³ 3D LUT** color pipelines on those 4 VIG pipes via LUTDMA.
- **Gamescope (`terra-gamescope`):**
  - `0021`: Per-plane color management via `msm` plane color pipelines (allows mixed HDR/SDR direct scanout).
  - `0038`: Direct Auto HDR on the game plane.
  - `0041`: Composite **only the overlays** into a panel-oriented (`1080×1920`) partial image when direct scanout is refused, keeping the game on its inline-rotated plane.
  - `0042`: Drop the hidden Steam overlay blank placeholder when planes refuse it.
  - `0043`: Carry composited SDR frames' color transform on the plane's LUTs rather than in the composite shader.
  - `0045`: Crop the partial-overlay compute shader dispatch to the union of the current and previous overlay bounding rects (instead of full `1080×1920`).
  - `0046`: Preserve an external overlay window's `(x, y)` geometry in `steamcompmgr`.
  - `0047`: Present rotated partial overlays asynchronously without blocking the DRM commit on the overlay composite.
- **MangoHud (`mangoapp`):**
  - `0009`: Throttle `mangoapp` to at most **one render per game frame** (fixes flat-out rendering).
  - `0011`: Resize the `mangoapp` X11 window to tightly wrap its ImGui draw bounds (32 px grid) instead of a full `1920×1080` / `1280×800` transparent surface.

**Scope:** only **Vulkan games** (Machlator, FEX-emulated Vulkan, or native ARM64 Vulkan) and **FEX-emulated DX12 games** (Proton + DXVK/vkd3d-proton). OpenGL games are out of scope — they are unlikely to be what users run and do not exercise the Vulkan/DX12 presentation paths. (`mangoapp`'s own GLX/Gallium renderer is still in scope as the overlay's renderer, not as a target game.)

**What this means for our investigation:**
1. The classic ~9 FPS penalty may already be largely mitigated *when the fast path engages*, **or** specific Odin 3 / Valheim conditions (e.g., X11 `mangoapp` GLX linear/tiled buffer format, HDR/AutoHDR state, 120 Hz panel refresh, missing `CAP_SYS_NICE`, GPU ring contention without preemption, or a plane/modifier refusal forcing full or partial GPU composition) may still defeat the fast path or leave significant residual cost.
2. Live recon of `odin3` **already spotted concrete anomalies** worth verifying immediately (detailed in §2 and §5):
   - `gamescope` logs `No CAP_SYS_NICE, falling back to regular-priority compute and threads. Performance will be affected.` (`getcap /usr/bin/gamescope` is empty, although `GAMESCOPE_FORCE_VULKAN_REALTIME=1` is set in env — verify whether Adreno/Turnip actually grants realtime Vulkan queues or falls back, and whether CPU compositor threads lack RT priority).
   - `mangoapp` runs over **OpenGL / GLX (`libgallium-26.3.1.so`, Freedreno Gallium) on Xwayland `:0` with `mesa_glthread=true`** rather than Vulkan or direct Wayland — verify whether `mangoapp`'s swapchain buffer is **UBWC** or **linear** (SM8750 DPU inline rotation **requires UBWC**; a linear `mangoapp` buffer will always be refused for rotated direct scanout and trigger Gamescope's partial/full composite path).
   - Even while idle on Steam Big Picture with `preset=4` configured, `/sys/kernel/debug/dri/1/state` showed **two full-screen active planes** (`plane[68]` `1920×1080` UBWC rotated 270° via `sspp_0` + `plane[89]` `1080×1920` UBWC unrotated via `sspp_1`, total DPU bandwidth vote `3.42 GB/s`, `core_clk_rate=269 MHz`), confirming full-screen partial-overlay plane allocation is active and must be inspected **while Valheim is focused** across every preset.
   - `mangoapp` redraws **once per game frame** (every ~16–33 ms), even though most HUD counters update at 2–4 Hz and only the frametime graph needs per-frame updates.
   - `mangoapp` logs repeated errors (`Unknown option 'nis_steam_sharpness'`, `/sys/class/powercap/` missing, `failed to find known ram temp sensors`) and opens `/proc/<game_pid>/fdinfo/*` + sysfs nodes continuously.

---

## 2. Device & Target Baseline (Verified on `odin3`, 2026-12-19)

| Fact | Observed Value on `odin3` |
| --- | --- |
| Device / SoC | AYN Odin 3, Qualcomm SM8750 (Snapdragon 8 Elite), Adreno 830 (`160–1100 MHz`, 14 OPPs), 8 CPUs (`0–5` 3.53 GHz, `6–7` 4.09 GHz), 14.9 GiB RAM |
| OS / Kernel | Armada `20261218.f5af3ab`, Linux `7.2.6` aarch64 (`msm` 1.13.0, DPU rev `0xc0000000` / DPU 12.0) |
| Panel | Internal `DSI-1`, portrait `1080×1920@120 Hz` (modes `60,120`), `ARMADA_PANEL_ORIENTATION=right`, ICNA3520 OLED, HDR peak 650 nits (gamma 2.2 HDR output) |
| DPU Hardware | 10 DRM planes (`47, 68, 89` primary; `110..194` overlay; `215, 236` cursor), 4 VIG SSPPs (`sspp_1..4`, features `0x6da4`: inline rot v2.0.1 + QSEED3 + CSC + per-plane IGC/3D LUT via LUTDMA), 6 DMA SSPPs (`sspp_9..14`, no inline rot, no LUTs), 2 Layer Mixers (`540×1920` split), DSC active |
| Graphics Stack | Mesa `26.3.1-1.fc44.armada` (Turnip Vulkan for games/gamescope; Freedreno Gallium GL for `mangoapp`), `vulkan-loader 1.4.341` |
| Compositor | `terra-gamescope 3.17.0^1-1.121815.fc44.armada` (`--force-orientation right --custom-refresh-rates 60,120 --hdr-itm-target-nits 650 --xwayland-count 2 --steam`) |
| Overlay | `mangohud 0.8.4-1.fc44.armada` (`mangoapp`, config at `/tmp/mangohud.*`, controlled by Steam QAM presets `0..4`) |
| Key Live Env / Atoms | `GAMESCOPE_DISABLE_ASYNC_FLIPS=1`, `GAMESCOPE_EXPOSE_CLIENT_SAMPLEABLE_FORMATS=1`, `GAMESCOPE_FORCE_VULKAN_REALTIME=1`, `STEAM_GAMESCOPE_HDR_SUPPORTED=1`, `GAMESCOPE_DISPLAY_HDR_ENABLED=1`, `GAMESCOPE_FPS_LIMIT=60`, `GAMESCOPE_DYNAMIC_REFRESH=120`, `mesa_glthread=true` |
| Target Game (Stage 1–3) | **Valheim** (AppID `892970`, build `27032906`), macOS arm64 depot (`/run/media/armada/sd512/steamapps/common/Valheim/valheim.app`) running under **`machlator-dev`** (`0.4.74`, Vulkan/Turnip `1920×1080` `VK_FORMAT_B8G8R8A8_UNORM` SDR swapchain, 3 images, `flip: true`), launched via `/usr/libexec/armada/armada-game-launch %command%` |

### Available Non-Invasive Telemetry on `odin3` (Zero Root-Filesystem Modification)

All of the following were verified working over `ssh armada@odin3` (passwordless `sudo -n` works for `debugfs`):

1. **Exact FPS & focus:** `/run/user/1000/gamescope-stats/stats.pipe` (`fps=<float>`, `focus=<appid>`) **plus** Machlator's own per-frame / 5 s perf log (`MACHLATOR_PERF_DIAG=1` or Valheim's `last-run.txt`) as an independent FPS/frametime source that does not depend on `mangoapp` or Gamescope stats.
2. **Exact per-process GPU time & GPU cycles (kernel `drm-fdinfo`):** `/proc/<pid>/fdinfo/*` exposes `drm-engine-gpu: <ns>`, `drm-cycles-gpu`, `drm-maxfreq-gpu: 1100000000 Hz`, and `drm-resident-memory` separately for:
   - **Valheim / Machlator**
   - **`gamescope`** (exact compositor GPU cost in ms/s and ms/frame)
   - **`mangoapp`** (exact HUD rendering GPU cost in ms/s and ms/frame)
   - **`steamwebhelper`** (to verify Steam UI isn't silently repainting during tests)
3. **Exact DRM plane & composition state:** `sudo cat /sys/kernel/debug/dri/1/state`, `/sys/kernel/debug/dri/1/crtc-0/status`, and `/sys/kernel/debug/dri/1/framebuffer` show in real time:
   - Whether Valheim is scanning out **directly** (`1` plane, `1920×1080` UBWC, `rotation=8`) or **composited** (`1080×1920` rotated output image) or **partial-overlay composited** (game on `plane-1` + `1080×1920` partial overlay on `plane-2`).
   - Exact pixel format (`AR24`, `XR30`, etc.), modifier (`0x500000000000001` UBWC vs `0x0` linear), `src`/`dst` rects, `sspp` assignments, colorop LUT state (`bypass=0/1`), and `vblank fps` / `total_framecount`.
4. **DPU clock & memory interconnect bandwidth votes:**
   - `/sys/kernel/debug/dri/1/crtc-0/state` → `core_clk_rate`, `bw_ctl` (kB/s), `max_per_pipe_ib` (read sparingly — see §5 note).
   - `/sys/kernel/debug/interconnect/interconnect_summary` → `llcc_mc@interconnect-1` bandwidth votes per client (`ae00000.display-subsystem`, `3d00000.gpu`, etc.).
   - `/sys/class/devfreq/3d00000.gpu/{cur_freq,trans_stat}` → GPU frequency residency across all 14 OPPs (`160–1100 MHz`).
5. **CPU, thermals, and power:**
   - `/proc/<pid>/stat` & `/proc/<pid>/task/*/stat` for per-thread CPU usage of `Valheim`, `gamescope`, `mangoapp`, and `Xwayland`.
   - `/sys/class/thermal/thermal_zone*` (`cpu-*`, `gpuss0..7`, `ddr-thermal`, `battery`).
   - `/sys/class/power_supply/battery/{status,current_now,voltage_now,power_now}` (measure battery watts unplugged/discharging, and measure pure FPS under a consistent thermal/power state).
6. **Built-in Gamescope diagnostic toggles (no rebuild required):**
   - `xprop -display :0 -root -f GAMESCOPE_COMPOSITE_DEBUG 32c -set GAMESCOPE_COMPOSITE_DEBUG 1` (visual markers whenever GPU compositing happens).
   - `xprop -display :0 -root -f GAMESCOPE_COMPOSITE_FORCE 32c -set GAMESCOPE_COMPOSITE_FORCE 1` (A/B forced full composition vs. direct scanout).
   - `GAMESCOPE_FPS_LIMIT` atom (to test uncapped GPU-bound vs. 60 FPS capped vs. 120 Hz).
   - `MANGOHUD_CONFIGFILE` (`/tmp/mangohud.*`) edits + `inotify` reload (instant, scriptable toggling of `no_display` vs. `preset=1|2|3|4` without touching the QAM overlay, which would itself add a Steam overlay layer).
   - Gamescope ConVars / debug flags (`--debug-layers`, `composite_timing`, `drm_plane_luts`, `drm_output_luts`, `--force-composition-rotation`) for Stage 3/4 deep dives.

> **Critical measurement trap to avoid:** Toggling MangoHud via the Steam Quick Access Menu (QAM) leaves Steam's overlay window active during the transition and can alter focus/repaints. Writing directly to the active `$MANGOHUD_CONFIGFILE` (backed up first and restored after) toggles `no_display` ↔ `preset=1..4` cleanly without waking Steam's UI, while also verifying real QAM-selected presets match.



---

## 3. Multistage Investigation Plan

### Stage 0 — Measurement Harness & Experimental Controls (0.5 day)

**Goal:** Build a lightweight, repeatable, zero-interference SSH measurement script (`tools/scratch/overlay_bench.py`) so every run produces comparable CSV/JSON evidence with minimal observer effect.

1. **Telemetry collector script (runs over SSH at 1 Hz, <1% CPU on a single little core):**
   - Samples simultaneously every 1.0 s:
     - Gamescope `stats.pipe` FPS and `focus`.
     - `drm-fdinfo` deltas (`drm-engine-gpu` ns/s → **GPU ms/s** and **GPU ms/frame**, `drm-cycles-gpu`, `drm-resident-memory`) for: game PID, `gamescope`, `mangoapp`, `steamwebhelper`, `Xwayland`.
     - CPU time deltas (`utime + stime` in cores and ms/s) for the same processes + top `gamescope`/`mangoapp` threads.
     - DRM composition snapshot from `/sys/kernel/debug/dri/1/state` and `crtc-0/status`: active plane count, each plane's `fb`, `size`, `format`, `modifier`, `rotation`, `sspp`, `src`/`dst`, `color-pipeline`, plus `vblank` / `total_framecount` delta (exact flips/sec).
     - `llcc_mc` interconnect summary, GPU `cur_freq` + `trans_stat` residency delta, plus once-per-run `crtc-0/state` (`core_clk_rate`, `bw_ctl`).
     - `mangoapp` X11 window geometry (`x, y, w, h, map_state`) via `libX11` ctypes to verify patch `0011` window shrinking is working.
     - `gpuss*`, `cpu*`, `ddr` temperatures and battery `current_now * voltage_now` (if discharging).
   - Output: structured JSON + per-second CSV under git-ignored `artifacts/mangohud-overhead/<timestamp>-<label>/` (redacted of any SteamID/PII per `.clinerules/privacy-rules.md`).
2. **Controlling confounds (mandatory before trusting any FPS delta):**
   - **Uncapped vs. capped runs:** Odin 3 currently has `GAMESCOPE_FPS_LIMIT=60` and `GAMESCOPE_DYNAMIC_REFRESH=120`. If Valheim is pinned at a 60 FPS cap, an overlay cost won't show up in FPS (it will hide in GPU ms/s, GPU frequency, or battery draw). Therefore we run **two regimes**:
     - **Regime A — Uncapped / GPU-bound (`GAMESCOPE_FPS_LIMIT=0`, 120 Hz):** exposes true FPS loss directly (the classic "9 FPS drop" metric).
     - **Regime B — Capped 60 FPS (`GAMESCOPE_FPS_LIMIT=60`):** exposes power, GPU clock, frametime variance / missed vblanks, and headroom cost in normal handheld play.
   - **Thermal & clock stability:**
     - Record Armada power profile (e.g., Performance / Balanced — state explicitly in the report).
     - Warm up Valheim for **60 s** in a deterministic, static camera scene (e.g., a fixed meadow/forest/base vantage point with dense foliage/shadows/water so Valheim is solidly GPU-bound at ~40–70 FPS uncapped — not a menu or a 120 FPS skybox).
     - Alternate run order in **ABBA** pairs (`OFF → ON → ON → OFF`) across 60 s steady-state windows (first 10 s ignored after each toggle) to cancel out thermal drift, day/night/weather lighting shifts in Valheim, or background Steam activity.
     - If Valheim's dynamic weather/time-of-day shifts scene cost too much over 5 minutes, lock time/weather via Valheim console (`devcommands`, `tod 0.5`, `env Clear`) *or* verify the two `OFF` bookends agree within ±1%.
   - **Verify clean Steam state:** Confirm `steamwebhelper` GPU time is ~0 ms/s and no Steam overlay/notification window is mapped during steady state.

**Deliverable:** Reproducible bench script + verified dry-run capture showing all telemetry fields populated.

---

### Stage 1 — Valheim A/B Report: MangoHud Hidden vs. Shown (1 day)

**Goal:** Produce a definitive, quantitative report answering *"How much does turning MangoHud on actually cost on Odin 3 today in Valheim, and where does every millisecond go?"*

#### Test Matrix (Valheim, AppID `892970`, 1920×1080, Machlator)

| Case ID | MangoHud State | Config written to `$MANGOHUD_CONFIGFILE` | Purpose |
| --- | --- | --- | --- |
| `V0-off` | Hidden | `no_display` | Baseline (direct scanout expected) |
| `V1-p1` | Preset 1 (FPS only, horizontal bar) | `preset=1` | *Optional — not needed in future runs* (measured 2026-12-19; minimal overlay) |
| `V2-p2` | Preset 2 (compact horizontal bar) | `preset=2` | *Optional — not needed in future runs* (measured 2026-12-19; horizontal bar) |
| `V3-p3` | Preset 3 (compact vertical / stats) | `preset=3` | *Optional — not needed in future runs* (measured 2026-12-19; medium overlay) |
| `V4-p4` | Preset 4 (full stats + frametime graph) | `preset=4` | Worst-case overlay (matches current `odin3` config) |
| `V5-killed` | `mangoapp` stopped/paused | `SIGSTOP` `mangoapp` while `V0-off` | Verify whether idle `mangoapp` (`no_display`) has any residual cost |
| `V6-forcecomp` | Hidden + `GAMESCOPE_COMPOSITE_FORCE=1` | `no_display` + forced full composition | Calibration ceiling: cost of full-screen GPU composition on Odin 3 |

Run `V0-off` ↔ `V4-p4` in **ABBA** order for both **Regime A (uncapped)** and **Regime B (60 FPS cap)**, plus single steady-state sweeps of `V5`, `V6`. (`V1-p1`, `V2-p2`, `V3-p3` were covered in the 2026-12-19 run and do not need to be tested in future runs.) Also repeat one `V0-off` ↔ `V4-p4` check with **HDR/AutoHDR toggled** (off vs. on) if Valheim/Odin 3 engages HDR output (`GAMESCOPE_DISPLAY_HDR_ENABLED=1` was active at idle).

#### Required Output Report (recorded in `doc/reports/odin3-valheim-mangohud.md` and linked here)

For every case, report:
1. **Throughput & Pacing:** Mean FPS (`stats.pipe` + Machlator/DRM flip rate), worst 1 s FPS, frame time delta (ms/frame), and FPS delta vs. `V0-off` (both absolute FPS and % of frame time).
2. **GPU Time Attribution (`drm-fdinfo`):**
   - Valheim GPU ms/s & ms/frame
   - `gamescope` GPU ms/s & ms/frame
   - `mangoapp` GPU ms/s & ms/frame
   - GPU frequency distribution (`cur_freq` avg, % time at `1100 MHz` max OPP)
3. **DRM / DPU Composition State:**
   - Exact active planes (`1` vs `2` vs `3`), each plane's resolution, format, modifier (UBWC vs linear), rotation (`ROTATE_0` vs `ROTATE_270`), SSPP pipe (`VIG` vs `DMA`), and color pipeline status.
   - `mangoapp` window size (`W×H` at `+X,+Y`) and actual overlay FB size.
   - DPU `core_clk_rate` and `bw_ctl` (kB/s) delta, plus `llcc_mc` interconnect vote delta.
4. **CPU & System Cost:**
   - CPU cores / ms/s for `mangoapp` (split by render thread vs. `mangohud-gpufd` / `mangohud-hwinfo`), `gamescope`, `Xwayland`, and Valheim.
   - Battery power draw delta (W) and energy per frame (mJ/frame) if measured on battery.
5. **Attribution Verdict:** Decompose the measured FPS / frame-time delta into:
   - *(a) Direct GPU work* (`mangoapp` GL render + `gamescope` Vulkan composite ms/frame)
   - *(b) GPU scheduling / ring-contention / preemption stalls* (unexplained frame-time increase > `(a)` when GPU is busy)
   - *(c) Memory bandwidth / LLC contention* (Valheim's *own* GPU ms/frame increasing even though Valheim draws the exact same scene)
   - *(d) CPU / polling / Xwayland / compositor wakeup overhead*
   - *(e) Direct-scanout breakage* (did `plane-1` drop from direct rotated scanout to full composition?)

> **Why component (c) is the sharpest test of the Reddit hypothesis:** `drm-fdinfo` measures Valheim's *own* GPU cycles and GPU active nanoseconds. If Valheim's GPU cycles/frame increase at fixed clock when the overlay turns on, that directly quantifies **DRAM/LLC memory bandwidth contention** from the extra DPU plane scanout / composite traffic — cleanly separating memory bandwidth contention from GPU shader time (`gamescope` + `mangoapp` ns/s) and CPU/sync stalls.

---

### Stage 2 — (Defer for now!) Cross-Check Beyond Valheim (0.5 day)

**Scope:** Vulkan only — Machlator / FEX-emulated Vulkan / native ARM64 Vulkan, and FEX-emulated DX12 (Proton + DXVK/vkd3d-proton). OpenGL games are out of scope.

**Goal:** Ensure Stage 1 findings aren't an artifact of Valheim or Machlator (Metal→Vulkan translation).

Run a compact `V0-off` vs `V4-p4` ABBA check on **one additional Vulkan workload on `odin3`**:
1. **A second Vulkan game**: another Machlator title, a FEX-emulated Vulkan game, or a FEX-emulated DX12 game (Proton + DXVK/vkd3d-proton) at 1080p SDR and (if supported) HDR.
2. **A Vulkan compute/graphics shader pair** (bandwidth-heavy vs. ALU-heavy; optional if Stage 1 shows Valheim's own GPU ms/frame rising): cleanly distinguishes **DRAM bandwidth pressure** from **GPU preemption/ring serialization**.

**Deliverable:** Confirmation of which overhead terms are universal to Odin 3 / Gamescope / MangoHud vs. specific to Valheim/Machlator.



---

### Stage 3 — Deep-Dive Audit of the Composition Pipeline on Odin 3 (1–2 days)

**Goal:** Map every stage of the live Odin 3 frame presentation pipeline and pinpoint every bottleneck — both when MangoHud is active **and** in general gameplay (overlays off, Steam overlay open, scaled/FSR/SGSR, HDR/AutoHDR).

Walk the pipeline end-to-end and test each hypothesis with a targeted experiment:

```text
[Game (Vulkan — Machlator / FEX-emulated; DX12 via FEX + Proton)]
   │  (1) WSI swapchain (Xwayland :1 or Wayland, explicit sync, format/UBWC)
   ▼
[mangoapp (GLX/Gallium on Xwayland :0)]
   │  (2) Sensor polling (fdinfo/sysfs/proc) + ImGui GL render + X11 window resize
   ▼
[Gamescope (steamcompmgr + libliftoff + Vulkan composite)]
   │  (3) Layer planning (liftoff, rotation, color pipelines, blank placeholder)
   │  (4) Partial/Full Vulkan compute composite (cs_composite_blit, queue priority, barriers, sync)
   ▼
[Linux DRM/KMS msm DPU 12.0]
   │  (5) SSPP fetch (VIG inline rotation, UBWC, QSEED3, LUTDMA IGC+3D LUT, bw_ctl)
   │  (6) Dual-LM blend (2×540×1920) → DSC → DSI-1 1080×1920@120 Hz
```

#### Specific Pipeline Stages & High-Value Optimization Hypotheses (`H1–H9`)

| # | Pipeline Stage | Concrete Hypothesis / Mechanism on Odin 3 | How to Verify Empirically |
| --- | --- | --- | --- |
| **H1** | **`mangoapp` buffer format / modifier → forced partial composite** | `mangoapp` renders via **OpenGL/GLX on Xwayland `:0`** (`libgallium` Freedreno). If its Xwayland DMA-BUF is **linear** (`modifier=0x0`) or lacks UBWC, SM8750 DPU's inline rotator (patch `0066`) **refuses** it (`ROTATE_270` requires UBWC). Even though SM8750 has **4 VIG inline-rotator pipes** (unlike SM8250's 1 offline rotator), a non-UBWC `mangoapp` buffer forces Gamescope into patch `0041`/`0045` partial Vulkan composition instead of **zero-GPU 2-plane direct scanout** (Game on VIG0 + `mangoapp` on VIG1, both inline-rotated by DPU). | Inspect `/sys/kernel/debug/dri/1/framebuffer` and run Gamescope with `--debug-layers` (or check if `plane-2` is `1080×1920` composite vs. `mangoapp`'s small `W×H` window). Compare GPU time when `mangoapp` scans out directly vs. partial composite. |
| **H2** | **Full-screen (`1080×1920`) partial overlay plane scanout bandwidth** | Even with patch `0045` cropping the **GPU write** of `outputImagesPartialOverlay` to the HUD bounding box, the DPU **still allocates and scans out a full `1080×1920` ARGB8888 UBWC plane** (`~8.4 MB` framebuffer) across the entire screen at **120 Hz** (even when the game is at 40–60 FPS). While UBWC compresses solid transparent (`0x00000000`) tiles heavily, DPU `bw_ctl` and `sspp_1` still fetch UBWC metadata/tiles over the whole `1080×1920` viewport every 8.33 ms (`120 Hz`). **Optimization target:** Set the partial-overlay DRM plane's `SRC`/`CRTC` rect to **only the occupied HUD bounding box** (e.g., `1080×64` for horizontal bar or `320×480` for preset 4) instead of full `1080×1920`, slashing DPU fetch area and `bw_ctl` by **75–95%**. | Compare `/sys/kernel/debug/dri/1/crtc-0/state` (`bw_ctl`, `core_clk_rate`) and `interconnect_summary` with `V0-off` (1 plane) vs. `V1-p1` / `V4-p4` (2 planes). Check `plane-2`'s `src`/`dst` rects in `dri/1/state`. |
| **H3** | **Adreno GPU ring contention / missing preemption & `CAP_SYS_NICE`** | Gamescope logs `No CAP_SYS_NICE, falling back to regular-priority compute and threads` at boot. Even with `GAMESCOPE_FORCE_VULKAN_REALTIME=1`, check whether Turnip/msm actually honors `VK_QUEUE_GLOBAL_PRIORITY_REALTIME_EXT` (and whether Adreno 830 kernel preemption is enabled or single-ring). Also check whether Gamescope's `gamescope-wl`/`gamescope-kms`/`gamescope-xwm` threads (currently `TS` nice `-20`, not `RR`/`FIFO`) suffer scheduling jitter, and whether patch `0047`'s `force_repaint()` wakes the compositor at **120 Hz** while an overlay composite is pending. | Check `drm_vblank` / `total_framecount` flip rate in `crtc-0/status` during `V0-off` vs `V4-p4` (does flip rate jump from ~50 Hz to 120 Hz?). Check `gamescope` Vulkan `composite_timing` ConVar and `drm-engine-gpu` wait/stall vs. execution time. Test granting `CAP_SYS_NICE` or inspecting Turnip priority support. |
| **H4** | **`mangoapp` redraw rate & redundant per-frame GL work** | Patch `0009` throttles `mangoapp` to **1 render per game frame** (40–120 Hz), and `mangoapp` runs GLX + ImGui + `glClear` + `glfwSwapBuffers` every game frame even when no text changed (e.g., presets 1–3 with no frametime graph, or preset 4 when sensor polling is 500 ms). Every `mangoapp` swap marks the overlay commit dirty (`commitID` changes), defeating Gamescope patch `0041`'s **partial-overlay reuse cache** and triggering a GPU blit + DPU flip every single game frame. | Measure `mangoapp` swap rate (via `drm-fdinfo` + `gamescope` partial-composite count) across presets `1..4`. Test throttling `mangoapp` redraws to the metric update rate (`2–10 Hz`) or skipping `SwapBuffers` when HUD text/graph is unchanged — watch Gamescope's partial-composite cache hit ~95%+ and GPU ms/s drop near zero. |
| **H5** | **`mangoapp` CPU / sysfs / `/proc/<pid>/fdinfo` polling overhead** | `mangoapp` keeps `mangohud-gpufd` and `mangohud-hwinfo` threads polling `/proc/<pid>/fdinfo/*` (scanning FDs of Steam/game processes), `/sys/devices/.../devfreq/cur_freq`, thermal zones, battery, and failing repeatedly on missing `/sys/class/powercap/` and RAM temp sensors. On CPU-limited games (or under FEX/Machlator), this can cause cache/scheduler interference or syscall spikes. | Measure `mangoapp` per-thread CPU (`/proc/<pid>/task/*/stat`), wakeups/sec (`voluntary_ctxt_switches`), and test `preset=4` with vs. without `gpu_stats`/`cpu_power`/`vram` enabled. |
| **H6** | **120 Hz refresh rate & `GAMESCOPE_DISABLE_ASYNC_FLIPS=1` interaction** | Odin 3 runs `DSI-1` at `1080×1920@120 Hz` with `GAMESCOPE_DISABLE_ASYNC_FLIPS=1` (and kernel `Immediate flips are not supported by the KMS driver`). Whenever a game runs below 120 FPS (e.g., 45–60 FPS) with an updating overlay, check whether `mangoapp` + patch `0047`'s `force_repaint()` doubles DRM atomic commits (one for the game frame, another on the next 8.33 ms vblank for the finished partial overlay), doubling DPU commit/IRQ overhead and keeping `bw_ctl`/clocks elevated. | Compare `total_framecount` (flips/sec) in `crtc-0/status` vs. game FPS (`stats.pipe`) for `V0-off` vs `V4-p4` at both 120 Hz and 60 Hz panel refresh. |
| **H7** | **HDR / AutoHDR / Per-plane Color Pipeline (`colorop`) interaction** | On `odin3`, `GAMESCOPE_DISPLAY_HDR_ENABLED=1` and `drm: Using plane IGC + 3D LUT color pipelines` are active by default. Check whether SDR Valheim (`VK_FORMAT_B8G8R8A8_UNORM`) + `mangoapp` hits any color-pipeline fallback (forcing full GPU composition, running 3D LUT in the composite shader, or causing LUTDMA reloads on plane reassignment when `mangoapp` appears/disappears). Also check `GAMESCOPE_EXPOSE_CLIENT_SAMPLEABLE_FORMATS=1` (set whenever `ARMADA_HDR_NITS != 0`): does exposing non-scanout-compatible formats let games/clients pick a format that breaks direct scanout? | Inspect `dri/1/state` (`color-pipeline`, `bypass=0/1`, `fb` format/modifier) under Valheim SDR, Valheim + AutoHDR, and HDR off (`GAMESCOPE_DISPLAY_HDR_ENABLED=0`). |
| **H8** | **Gamescope Vulkan composite shader (`cs_composite_blit`) & UBWC / layout transitions** | When composition *does* happen (partial overlay, Steam QAM, non-integer scaling, FSR/SGSR, or `GAMESCOPE_COMPOSITE_FORCE=1`), measure exact Vulkan composite GPU cost (`composite_timing` / `drm-fdinfo`) on Adreno 830. Check: (a) does `prepareDestImage(keepContents=true)` in patch `0045` cause UBWC decompression or extra layout-transition flushes/clears on Turnip? (b) Does `cs_composite_blit`'s rotated 8×8 compute store pattern hurt Turnip UBWC tile coalescing? (c) Does `outputImagesPartialOverlay` stay UBWC when written via `VK_IMAGE_USAGE_STORAGE_BIT` on Turnip? | Inspect `outputImagesPartialOverlay` modifier in `dri/1/framebuffer` (`0x500000000000001` vs `0x0`), measure `V6-forcecomp` and `V4-p4` `gamescope` GPU ms/frame via `drm-fdinfo`, and check Turnip UBWC behavior for rotated compute storage writes. |
| **H9** | **Machlator / Valheim-specific presentation overhead (swapchain & pre-rotation)** | Valheim's Machlator log shows `Swapchain: 1920x1080 VkFormat 44 ... preTransform=0x1, pre-rotation not needed` and `Gamescope WSI` (`flip: true`). Verify that Valheim's swapchain images actually get UBWC modifier `0x500000000000001` and hit direct inline-rotated scanout when `mangoapp` is off (`V0-off`). If Valheim is *already* compositing even with `mangoapp` off, isolate that first. | Check `dri/1/state` during `V0-off`: is `plane[68]` scanning out Valheim's `1920×1080` UBWC `AR24` directly (`rotation=8`), or is it scanning out a Gamescope-composited `1080×1920` image (`rotation=1`)? |


---

### Stage 4 — Prototype & Validate Highest-ROI Optimizations (2–4 days, gated on Stage 1–3 evidence)

**Rule:** Only build/test optimizations targeting bottlenecks *proven* by Stages 1–3 (do not optimize a 0.1 ms stage while ignoring a 4 ms stage). Use the `target-container-build` workflow (Fedora podman container on `odin3` or cross-build) so the immutable Armada OS root is never mutated until validated.

Candidate optimization tracks (prioritized *after* Stage 3 numbers come in):

1. **Track A — Eliminate unnecessary GPU composition for `mangoapp` (if H1 triggers):**
   - Enable UBWC / Wayland native surface (or GLX/Vulkan swapchain with UBWC modifier) for `mangoapp` so SM8750's 2nd VIG inline-rotator pipe (`sspp_1`) scans out `mangoapp` **directly at its tight `W×H` window size with zero Gamescope GPU composition**.
2. **Track B — Crop the partial-overlay DRM plane to the HUD bounding box (if H2 shows significant DPU/bandwidth cost):**
   - Instead of scanning out a full `1080×1920` partial-overlay plane over the whole panel at 120 Hz, crop the DRM plane `src_rect`/`crtc_rect` (or allocate a compact overlay surface) to the active overlay bounding box, reducing DPU scanout pixels and `bw_ctl` by ~75–95%.
3. **Track C — Smart `mangoapp` redraw throttling / dirty-check (if H4 shows high `mangoapp` + `gamescope` GPU ms/s):**
   - Skip `mangoapp` GL rendering + `SwapBuffers` when no displayed metric/graph pixel changed since the last render (e.g., cap text-only presets `1–3` to the metric update interval `~2–4 Hz`, and optionally cap preset 4 graph redraws to `10–15 Hz`). Gamescope's existing patch `0041` reuse cache then drops compositor GPU work to **0 ms/s** on unchanged frames.
4. **Track D — Compositor scheduling, sync, and Vulkan/Turnip composite efficiency (if H3 / H6 / H8 dominate):**
   - Investigate `CAP_SYS_NICE` / RT scheduling for Gamescope threads + real Adreno 830 queue priority/preemption behavior.
   - Audit `cs_composite_blit` transposed store memory-access pattern for rotated partial/full composites (e.g., shared-memory tiled transpose or coalesced output orientation so Turnip writes contiguous UBWC tiles).
   - Audit `force_repaint()` / 120 Hz double-commit behavior when `mangoapp` updates asynchronously at sub-120 FPS.
5. **Track E — `mangoapp` polling hygiene (if H5 shows measurable CPU/syscall cost):**
   - Stop retrying missing `/sys/class/powercap/` and RAM temp sensors on Qualcomm/ARM64; reduce `/proc/<pid>/fdinfo` rescan frequency; fix `nis_steam_sharpness` config warning.

Each candidate optimization is validated with the **exact same Stage 0/1 ABBA Valheim benchmark** (+ Stage 2 cross-check) and reported as before/after deltas (FPS, GPU ms/s per process, DPU `bw_ctl`, flips/s, power W) ready for upstream PRs to `armada-os/armada` (`gamescope` and/or `mangohud`).

---

## 4. Concrete Execution Checklist & Milestones

| Milestone | Exit Criteria | Artifacts |
| --- | --- | --- |
| **M0: Bench Harness Ready** | Single command captures 1 Hz FPS, per-process `drm-fdinfo` GPU ms/s, DRM plane/modifier/rotation state, DPU `bw_ctl`/clock, GPU OPP residency, CPU, temps, and `mangoapp` window rect cleanly over SSH. | `tools/scratch/overlay_bench.py`, dry-run JSON/CSV under `artifacts/mangohud-overhead/` |
| **M1: Valheim Baseline Report** | Complete ABBA data for `V0-off` vs `V4-p4` (uncapped + 60 FPS cap; `V1–V3` optional, measured 2026-12-19) + `V5`/`V5b` + `V6-forcecomp`. Exact FPS delta and root-cause time breakdown (game GPU vs `gamescope` GPU vs `mangoapp` GPU vs bandwidth vs pacing). | `doc/reports/odin3-valheim-mangohud.md` (linked here) |
| **M2: Cross-Game Verification** | Second non-Machlator workload confirms whether findings are general to Odin 3 Gamescope/MangoHud. | Summary table added to report |
| **M3: Pipeline Bottleneck Ranking** | Hypotheses `H1–H9` each marked **Confirmed (quantified ms/frame & FPS impact)** or **Ruled out**, ranked by expected FPS/wattage win vs. engineering complexity. | Ranked optimization shortlist |
| **M4: Prototype & A/B Proof** | Top 1–2 optimizations prototyped (container build, non-destructive test on `odin3`), verified visually + numerically via ABBA benchmark, and prepared as clean upstreamable patches for `armada-os/armada`. | Patches + before/after benchmark table |

---

## 5. Pre-Plan Recon Findings Summary (2026-12-19, `odin3` Idle Desktop)

Captured directly from `armada@odin3` while preparing this plan (kept here so Stage 0/1 starts from verified facts rather than assumptions):

- **Active DRM planes at idle (Steam Big Picture, `preset=4` configured, `mangoapp` window currently `1×1`):**
  - `plane[68]` (`sspp_0`, VIG0): `fb=272`, `1920×1080`, `AR24`, modifier `0x500000000000001` (UBWC), `rotation=8` (`ROTATE_270` inline rotation), `color-pipeline=74` (active 1D+3D LUT), `dst=1080×1920+0+0`.
  - `plane[89]` (`sspp_1`, VIG1): `fb=282`, `1080×1920`, `AR24`, modifier `0x500000000000001` (UBWC), `rotation=1` (`ROTATE_0`), `color-pipeline=95` (active 1D+3D LUT), `dst=1080×1920+0+0`.
  - `crtc-0`: `1080×1920@120 Hz`, dual LM (`2 × 540×1920`), DSC enabled, `core_clk_rate=269 MHz`, `bw_ctl=3,416,256 kB/s`.
  - `plane[89]` is a full-screen `1080×1920` (`8.4 MB`) UBWC buffer (`fb=281/282/283`, 3-deep ring = Gamescope's `outputImagesPartialOverlay`) even while `mangoapp`'s X11 window (`0x400007`) is `1×1` — directly motivating **H1** and **H2**.
- **Realtime priority warning at Gamescope boot:**
  - `No CAP_SYS_NICE, falling back to regular-priority compute and threads. Performance will be affected.`
  - `getcap /usr/bin/gamescope` returned empty; `gamescope` threads run `TS` nice `-20`.
- **`mangoapp` graphics backend:**
  - Maps `libGL.so.1`, `libGLX_mesa.so.0`, `libgallium-26.3.1.so` (OpenGL/GLX over Xwayland `:0`, `mesa_glthread=true`), `drm-client-id=37`, actively consuming `drm-engine-gpu` on `renderD128`.
- **Kernel `drm-fdinfo` works out of the box on `odin3`:**
  - Both `gamescope` (`drm-client-id=30`) and `mangoapp` (`drm-client-id=37`) report nanosecond-resolution `drm-engine-gpu` and `drm-cycles-gpu` against `drm-maxfreq-gpu: 1100000000 Hz`.
- **Minor kernel debugfs note:** Reading `/sys/kernel/debug/dri/1/crtc-0/state` logged a non-fatal kernel `WARNING` in `dpu_crtc_get_intf_mode` (seen in `dmesg`); prefer `/sys/kernel/debug/dri/1/state`, `crtc-0/status`, and `interconnect_summary` for 1 Hz polling, and read `crtc-0/state` once per run to avoid spamming `dmesg`.

---

## 6. Stage 0 & Stage 1 Execution Results (2026-12-19)

**Stage 0 (harness)** is implemented in `tools/scratch/overlay_bench.py` (indexed in `tools/scratch/README.md`): a host-side orchestrator streaming a stdlib-only 1 Hz collector over ssh, with per-case config/atom/SIGSTOP control and baseline restore; artifacts under git-ignored `artifacts/mangohud-overhead/`. Smoke-tested and used for the full Stage 1 run.

**Stage 1 (Valheim `892970` / Machlator 0.4.74, 60 s windows, 10 s ignored):** complete report at **`doc/reports/odin3-valheim-mangohud.md`**; raw results in `artifacts/mangohud-overhead/stage1-valheim/` (11 cases + `stage1-v5b/`). Headline ABBA (`V0-off` hidden vs `V4-p4` preset 4):
- **FPS:** 59.94 vs 59.97 (0.0 delta — Valheim is capped at 60 FPS by Machlator telling the game 60 Hz; `GAMESCOPE_FPS_LIMIT=0` did not uncap it; panel/Gamescope is 120 Hz; GPU 1100 MHz max OPP ~71% busy).
- **GPU:** `gamescope` **0.00 ms/s** in all direct-scanout cases (3 UBWC/inline-rotated VIG planes: Valheim `XR24 1920×1080` + `mangoapp` `AR24` tight window + blank Steam-overlay placeholder `AR24 1920×1080`); `mangoapp` 1.07–2.21 ms/s (preset 1–4); Valheim's own GPU 715.99 vs 716.48 ms/s (+0.07%) and cycles/frame identical (no bandwidth contention on the game).
- **DPU/commits/CPU:** preset 4 raises `bw_ctl` 4373 → 5174 MB/s (+18.3%) and DPU clock 269 → 417 MHz (+55%; later corrected mechanism in `doc/reports/odin3-stage3-pipeline-audit.md` §5.4: rotation scale factor `768/352`, not the `x=540` mixer boundary); preset 2's full-width `1920×64` (rotates to `64×1920`) costs **6559 MB/s (+50%)**; blank placeholder ≈ half of hidden-overlay `bw_ctl` (forced composition: single `XR30` plane 2186 MB/s); live `mangoapp` adds ~+9.4 DRM commits/s (+15.8%) and inflates Gamescope `stats.pipe` fps to ~65–73 (real 60); `mangoapp` CPU 3 → 29.5 ms/s.
- **Forced composition** (`GAMESCOPE_COMPOSITE_FORCE=1`, the old Reddit regime): `gamescope` 19.54 ms/s hidden / 25.14 ms/s with preset 4 (+0.09 ms/frame), still 60.0 FPS. `V5b` hidden+SIGSTOP equals `V0-off`.

**Scope edit (2026-12-19):** this investigation targets **Vulkan only** (Machlator / FEX-emulated / native ARM64 Vulkan) and **FEX-emulated DX12** (Proton + DXVK/vkd3d-proton); OpenGL games are out of scope.
