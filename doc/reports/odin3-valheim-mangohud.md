# Odin 3 — Valheim MangoHud Overlay Overhead (Stage 0/1 Report)

**Date:** 2026-12-19
**Device:** AYN Odin 3 (SM8750 / Adreno 830, 8 CPUs, 14.9 GiB RAM), Armada OS `20261218.f5af3ab`, Linux `7.2.6`
**Game:** Valheim (Steam appid `892970`, build `27032906`), macOS arm64 depot under `machlator-dev` 0.4.74; 1920x1080 Vulkan swapchain
**Compositor:** `terra-gamescope 3.17.0^1-1.121815.fc44.armada` (gamescope patches `0041`–`0047`; kernel `0066` inline rotation, `0077` plane color pipelines), `mesa 26.3.1-1.fc44.armada`
**Overlay:** `mangohud 0.8.4-1.fc44.armada` (`mangoapp`; patches `0009` throttling, `0011` HUD-sized window)
**Plan:** `doc/plans/mangohud-overhead.md` (Stage 0 + Stage 1)
**Harness:** `tools/scratch/overlay_bench.py` (Stage 0 deliverable)
**Raw artifacts (git-ignored):** `artifacts/mangohud-overhead/stage1-valheim/` (`01-V0-off` … `11-V4-fl0`, `results.json`, `report.md`), plus `stage1-v5b/` and smoke runs.

## 1. Method

- **Case window:** 60 s per case at 1 Hz; first 10 s ignored → 50 steady samples per case.
- **Overlay control:** wrote the existing `$MANGOHUD_CONFIGFILE` directly (`control=mangohud` + `no_display` or `preset=N`), never waking Steam QAM; restored the original baseline (`preset=4`, including `fsr_steam_sharpness=5`/`nis_steam_sharpness=10`) after every case. Gamescope root atoms (`GAMESCOPE_COMPOSITE_FORCE`, `GAMESCOPE_FPS_LIMIT`) were saved/restored around cases that touched them.
- **Order:** ABBA for the headline pair `V0-off` (hidden) ↔ `V4-p4` (preset 4, full HUD + frametime graph); single sweeps for presets 1–3 (`V1-p1`, `V2-p2`, `V3-p3`), frozen-overlay (`V5-killed`), forced full composition (`V6-forcecomp` hidden, `V6b` with preset 4), and uncap probe (`V4-fl0`, `GAMESCOPE_FPS_LIMIT=0`). Supplemental `V5b-sigstop-hidden` (20 s) hid the overlay first, then froze `mangoapp` (`SIGSTOP`) to compare against `V0-off` (hidden but running).
- **Scene:** busy in-game world `oner1`, static camera/character (user moved there for this run); Valheim is capped at 60 FPS under Machlator (see §5).
- **Telemetry (1 Hz):**
  - `drm-fdinfo` GPU active time/cycles for Valheim, `gamescope`, `mangoapp`, `steamwebhelper`, `Xwayland` (`/proc/<pid>/fdinfo`).
  - Machlator `Present frame` rate (last-run.txt) as the independent real game-FPS source; Gamescope `stats.pipe` fps/focus (shown to over-report when the overlay is live — see §4).
  - DRM plane layout from `/sys/kernel/debug/dri/1/state` (format, UBWC modifier `0x500000000000001`, inline rotation `rotation=8`, zpos/stage, SSPP pipe, color pipeline, CRTC rect).
  - DPU `core_clk_rate` per second (`debug/core_perf/core_clk_rate`, no kernel warning) and `crtc-0/state` (`bw_ctl`, `max_per_pipe_ib`) read **once per case** (reading `crtc-0/state` at 1 Hz logs a `dpu_crtc_get_intf_mode` kernel `WARN`).
  - Interconnect votes (`llcc_mc` / `display-subsystem` / `gpu`), GPU `trans_stat` OPP residency, per-process CPU, thermal zones, battery state, and `mangoapp`/Valheim X11 window geometry.
- **Caveats:** GPU at 1100 MHz max OPP (100% residency); battery was `Full`/charging throughout, so battery power is not used as a metric here. Valheim's own GPU load drifted upward ~2% over the 12-minute session as GPU temperature rose (79.7 → 83.8 °C); ABBA bookends absorb that drift.

## 2. Results (steady-state means)

| Case (window 60 s) | Mach FPS | DRM commits/s | Valheim GPU ms/s (ms/f) | gamescope GPU ms/s | mangoapp GPU ms/s | mangoapp CPU ms/s | DPU clk MHz | bw_ctl MB/s | Planes | mangoapp window |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `01 V0-off` (hidden) | 59.97 | 59.90 | 712.6 (11.88) | 0.00 | 0.00 | 3.0 | 269 | 4373 | 2 | 352x768 map=0 |
| `02 V4-p4` | 60.05 | 68.67 | 708.2 (11.79) | 0.00 | 2.21 | 29.4 | 417 | 5174 | 3 | 352x768 map=2 |
| `03 V4-p4` | 59.89 | 70.04 | 724.8 (12.10) | 0.00 | 2.21 | 29.6 | 417 | 5174 | 3 | 352x768 map=2 |
| `04 V0-off` (hidden) | 59.90 | 59.94 | 719.4 (12.01) | 0.00 | 0.00 | 3.0 | 269 | 4373 | 2 | 352x768 map=0 |
| `05 V1-p1` (64×64) | 59.78 | 66.15 | 714.4 (11.95) | 0.00 | 1.07 | 18.0 | 269 | 4446 | 3 | 64x64 map=2 |
| `06 V2-p2` (1920×64) | 59.75 | 65.18 | 719.9 (12.05) | 0.00 | 1.37 | 20.6 | 269 | **6559** | 3 | 1920x64 map=2 |
| `07 V3-p3` (352×288) | 59.88 | 66.30 | 722.8 (12.07) | 0.00 | 1.50 | 22.0 | 269 | 4774 | 3 | 352x288 map=2 |
| `08 V5-killed` (frozen preset-4 plane)* | 59.93 | 59.86 | 724.6 (12.09) | 0.00 | 0.00 | 0.0 | 417 | 5174 | 3 | 352x768 map=2 |
| `09 V6-forcecomp` (hidden) | 60.00 | 59.94 | 732.7 (12.21) | 19.54 | 0.00 | 3.0 | 269 | **2186** | 1 | 352x768 map=0 |
| `10 V6b-forcecomp-p4` | 59.97 | 72.52 | 731.1 (12.19) | 25.14 | 2.19 | 30.2 | 269 | 2186 | 1 | 352x768 map=2 |
| `11 V4-fl0` (`FPS_LIMIT=0`) | 59.88 | 68.24 | 729.3 (12.18) | 0.00 | 2.21 | 29.0 | 417 | 5174 | 3 | 352x768 map=2 |
| `V5b-sigstop-hidden` (20 s, hidden then SIGSTOP) | 59.77 | 59.65 | 730.2 (12.22) | 0.00 | 0.00 | 0.0 | 269 | 4373 | 2 | 352x768 map=0 |

\* `V5-killed` sent `SIGSTOP` immediately after writing `no_display`; `mangoapp` was frozen *before* it processed the config, so its `352×768` window stayed mapped as a static plane. It isolates a live-redrawing overlay from a static scanned-out overlay plane (see §4). The hidden+stopped check is `V5b` (or `V0-off` for hidden-but-running).

## 3. ABBA headline: `V0-off` vs `V4-p4`

| Metric | V0-off (seq 1 + 4 mean) | V4-p4 (seq 2 + 3 mean) | Delta |
| --- | --- | --- | --- |
| Machlator FPS | 59.94 | 59.97 | **+0.03 (+0.05%)** |
| DRM commits/s (`total_framecount`) | 59.92 | 69.36 | **+9.44 (+15.8%)** |
| Valheim GPU ms/s | 715.99 | 716.48 | +0.49 (+0.07%) |
| Valheim GPU ms/frame | 11.946 | 11.948 | +0.002 (+0.02%) |
| Valheim GPU Mcyc/frame | 13.143 | 13.144 | +0.001 (+0.01%) |
| gamescope GPU ms/s | 0.00 | 0.0003 | ~0 |
| mangoapp GPU ms/s | 0.00 | 2.21 | +2.21 |
| mangoapp CPU ms/s | 3.00 | 29.50 | +26.5 |
| gamescope CPU ms/s | 24.70 | 33.59 | +8.9 |
| DPU core clock | 269 MHz | 417 MHz | **+55%** |
| DPU `bw_ctl` | 4373 MB/s | 5174 MB/s | **+18.3%** |
| Display IC avg | 26.24 M | 31.05 M | +18.3% |
| Active DPU planes | 2 | 3 | +1 (`mangoapp` 352×768) |

### Interpretation

1. **Zero GPU composition on the current stack.** With any `mangoapp` preset shown, Gamescope scans out **three direct planes**, all UBWC (`0x500000000000001`) and inline-rotated (`rotation=8`, 270°), on separate VIG SSPPs:
   - `sspp_0`: Valheim game plane `XR24 1920×1080`
   - `sspp_1`: `mangoapp` overlay `AR24` at its tight HUD window (preset 1 `64×64`, preset 2 `1920×64`, preset 3 `352×288`, preset 4 `352×768`), positioned by patch `0011`
   - `sspp_2`: blank Steam-overlay placeholder `AR24 1920×1080` (present even when the Steam overlay is hidden)
   `gamescope` GPU time is **0.00 ms/s**; `mangoapp` renders the HUD in `1.07–2.21 ms/s` (≤0.3% of the GPU at 1.1 GHz). Patch `0011` window shrinking works as designed (preset windows match the HUD bounds).
2. **No measurable cost to Valheim's own GPU work.** ABBA shows Valheim's GPU ms/s and GPU cycles/frame unchanged to within 0.1% when preset 4 is shown ⇒ no detectable DRAM/LLC bandwidth contention on the game in this scene (the DPU bandwidth vote rises, but the GPU's own execution time does not).
3. **FPS is unchanged (60.0 in every case).** Valheim runs at a hard 60 FPS here due to Machlator's told-60-Hz cap (and Steam's `GAMESCOPE_FPS_LIMIT=60`); see §5. Because the GPU has ~28% headroom at 60 FPS (~716 ms/s of 1000 ms/s), this run alone cannot reveal an FPS loss from a fully GPU-bound scenario — but the measured GPU work (`gamescope` 0 ms/s + `mangoapp` 2.2 ms/s) is far too small to explain a ~9 FPS drop on this stack.
4. **Residual costs that are real and worth optimizing (Stage 3):**
   - **DPU bandwidth vote / clock:** preset 4 adds +18.3% `bw_ctl` and pushes DPU core clock from 269 → 417 MHz (+55%). Preset 2's horizontal `1920×64` HUD (which rotates to a physical `64×1920` full-height strip) adds **+50% `bw_ctl` (4373 → 6559 MB/s)** despite being only 122,880 px — see §4.
   - **Extra DRM commits:** live `mangoapp` raises DRM commits from ~59.9/s to ~65–72/s (+15.8% ABBA; instantaneous 60–91/s) while the game still presents exactly 60.0 fps — see §4.
   - **CPU:** `mangoapp` costs ~29.5 ms/s visible vs 3.0 ms/s hidden (+26.5 ms/s ≈ 2.6% of one core); `gamescope` +8.9 ms/s.
5. **Hidden overlay has no cost:** `V0-off` (hidden while `mangoapp` runs) and `V5b` (hidden, `mangoapp` SIGSTOPped) both show 2 planes, DPU 269 MHz/4373 MB/s, commits ~59.9/s, and 0 GPU for `mangoapp` (only ~3 ms/s CPU difference).

## 4. Overlay shape, live commits, and the blank placeholder

### 4.1 Preset shape vs DPU cost
All presets cost ≤1.5 ms/s GPU except preset 4 (2.21 ms/s), but their DPU footprint differs sharply:

| Preset | `mangoapp` window | Physical CRTC rect (after 270° rotation) | `bw_ctl` | DPU clk | `mangoapp` GPU |
| --- | --- | --- | --- | --- | --- |
| hidden (`V0-off`) | — | — | 4373 MB/s | 269 MHz | 0.00 ms/s |
| `V1-p1` | 64×64 | `64×64+1016+0` (right half) | 4446 (+1.7%) | 269 MHz | 1.07 ms/s |
| `V2-p2` | 1920×64 | `64×1920+1016+0` (full height strip) | **6559 (+50.0%)** | 269 MHz | 1.37 ms/s |
| `V3-p3` | 352×288 | `288×352+792+0` (right half) | 4774 (+9.2%) | 269 MHz | 1.50 ms/s |
| `V4-p4` | 352×768 | `768×352+312+0` (crosses x=540 split) | 5174 (+18.3%) | **417 MHz (+55%)** | 2.21 ms/s |

- **Preset 4's 768-px physical width spans both `540×1920` layer mixers** (x=312..1080 crosses the x=540 split), matching the jump from 269 → 417 MHz DPU core clock. Presets 1–3 stay entirely in the right half (x ≥ 792) and keep 269 MHz.
- **Preset 2 (horizontal bar) is the bandwidth outlier:** rotating a full-width `1920×64` window yields a `64×1920` plane that costs exactly one extra full-screen-plane worth of DPU bandwidth (+2186 MB/s) despite its small pixel count — a clear Stage 3 target for cropping the DRM plane to the actual HUD rect / choosing a compact layout.

### 4.2 The blank Steam-overlay placeholder costs ~50% of hidden-overlay DPU bandwidth
- Hidden overlay (`V0-off`): 2 planes — Valheim `XR24 1920×1080` + blank Steam-overlay placeholder `AR24 1920×1080` → `bw_ctl` 4373 MB/s, Display IC avg 26.24 M.
- Forced composition (`V6-forcecomp`): 1 plane — `XR30 1920×1080` → `bw_ctl` **2186 MB/s** (-50%), Display IC avg 13.12 M.
- The transparent placeholder plane therefore accounts for roughly **half of the DPU bandwidth vote whenever the Steam overlay is hidden** — dropping/omitting it when nothing is visible is the top bandwidth optimization candidate (Stage 3 H2/H3).

### 4.3 Live `mangoapp` updates trigger extra DRM commits (and inflate `stats.pipe` fps)
- Hidden or frozen static overlay: **59.9 DRM commits/s** (`total_framecount`), matching Machlator's 60.0 game fps.
- Live `mangoapp` presets: **65–72 commits/s** (instantaneous 60–91/s) with `mangoapp` GPU only 1–2.2 ms/s; `V5-killed` (frozen with its preset-4 plane still mapped) returned to 59.9 commits/s while DPU clk/bw stayed 417 MHz/5174 MB/s. So the extra commits (~+9.4/s, +15.8%) come from **live overlay updates/flips**, not from the plane's presence.
- **Gamescope `stats.pipe fps` follows these extra commits and reports 65–73 when the overlay is live (vs 60.0 real game fps).** Do not use `stats.pipe fps` as the game-FPS source in MangoHud A/B tests; use Machlator's frame rate / DRM-independent counters.

### 4.4 Forced full composition calibration (`V6`/`V6b` — the old Reddit regime)
With `GAMESCOPE_COMPOSITE_FORCE=1`, Gamescope composites into a single `XR30 1920×1080` plane:
- Hidden: `gamescope` GPU **19.54 ms/s** (0.33 ms/frame), DPU 269 MHz / 2186 MB/s.
- Preset 4 shown: `gamescope` GPU **25.14 ms/s** (+5.60 ms/s = 0.09 ms/frame), `mangoapp` 2.19 ms/s, commits 72.5/s, DPU 269 MHz / 2186 MB/s.
- Valheim still holds 60.0 fps; Valheim GPU is ~731–733 ms/s vs adjacent direct-scanout `V4-fl0` 729.3 ms/s (+0.2–0.5%), total GPU ~752–758 ms/s (~76% of 1.1 GHz). Even fully GPU-composited, the overlay's GPU cost is only ~0.4 ms/frame on this stack/scene — not a ~9 FPS cost.

## 5. Why Valheim is capped at 60 FPS (important context for this report)

The user spotted that Valheim holds ~60 FPS while the GPU is only ~71% busy (~716 ms/s at 1100 MHz, ~11.9 ms/frame of a 16.7 ms budget). The cap is **not** the panel, Gamescope, or a GPU limit:

1. **Machlator tells the game 60 Hz** — `last-run.txt`: `Render resolution (game screen): 1920x1080, the game is told 60 Hz (the phone's screen: 60 Hz)`. In `mac-experiment/machlator`, `DisplayConfig::refresh_hz` defaults to `60.0f` (`runtime/frameworks/frameworks_core.hpp:16`) and `set_screen_rate()` is only called from the **Android** JNI bridge (`jni_bridge.cpp:961`). On the Linux host, `MLR_REFRESH_HZ` only feeds `HostWindow::refresh_hz_` → `cfg.display_hz` (framegen/log) and `game_runner.cpp:1641–1646` never copies it into `dc.refresh_hz`; Unity sees `NSScreen.maximumFramesPerSecond`/`CVDisplayLink` at 60 Hz and vsyncs there.
   - This is a likely Machlator Linux-host bug worth fixing (`MLR_REFRESH_HZ` → `frameworks::set_screen_rate()` / `dc.refresh_hz = cfg.display_hz`), **but** telling the game 120 Hz with Unity vsync would quantize ~83 fps GPU capacity to 60 fps anyway; a true uncapped test needs in-game V-Sync off (or a heavier scene / Vulkan/DX12 workload under Stage 2–3).
2. **Steam's Game Mode limiter sets the root atom `GAMESCOPE_FPS_LIMIT=60`.** Setting it to `0` (`V4-fl0`) left Machlator at 59.88 FPS ⇒ not the binding cap. `localconfig.vdf` has an `AppTargetFrameRate` map (values 120/30/30 for three hashed app ids) but none matches Valheim.
3. **Panel/Gamescope output is 120 Hz:** `crtc-0/status` reports `1080×1920` mode at `vblank fps:120`, `GAMESCOPE_DISPLAY_REFRESH_RATE_FEEDBACK=120`, `GAMESCOPE_DYNAMIC_REFRESH=120`.
4. **GPU is at max OPP 1100 MHz (100% residency)**; ~28% headroom is left idle waiting on the 60 Hz vblank.

**Implication for Stage 1 (capped):** with a 60 FPS cap and ~28% GPU headroom, an overlay costing ~2 ms/s GPU cannot reduce FPS; the observed **0.0 FPS delta** is therefore consistent with the measured tiny GPU work but does not by itself rule out FPS loss on a saturated/uncapped GPU workload. It *does* rule out the old ~9 FPS penalty on this Armada 20261218 stack for a GPU-headroom Vulkan title, since Gamescope GPU work is 0.00 ms/s and `mangoapp` only ~2.2 ms/s. The real remaining costs here are DPU bandwidth/clock, extra DRM commits, and a bit of CPU (§4).

## 5b. Uncapped Regime A Follow-up (120 Hz, 100% GPU-saturated at ~75 FPS)

To test the exact same scene (`oner1`, static camera) under **zero GPU headroom**, we fixed two Machlator bugs (`mac-experiment/patches/common/fixes/0012` and `0013`) and ran with `GAMESCOPE_FPS_LIMIT=0`:

1. **`0012` (Linux XRandR refresh rate):** queries `libXrandr.so.2` via `dlopen` (120 Hz on Odin 3) and calls `frameworks::set_screen_rate(cfg.display_hz)` so `DisplayConfig::refresh_hz` and `CVDisplayLink` run at 120 Hz (`8.333 ms` ticks).
2. **`0013` (`addScheduledHandler:` dispatch on submit):** initially, telling Valheim (Unity 6000.0.85) 120 Hz actually *dropped* shown FPS from `60.0 → ~50.1 FPS` while GPU hit 100% (`80 frames/s` rendered by `TimerTick`, only `50 frames/s` shown — 37% discarded). Root cause: Unity blits to `CAMetalDrawable` on `CVDisplayLink` and calls `[drawable present]` inside `addScheduledHandler:`. Machlator ran `scheduled_handlers` on `mlr-mtl-done`, serialized behind earlier frames' `vkWaitForFences()` (~17 ms backlog), locking all 3 swapchain images and stalling `nextDrawable`. Dispatching `scheduled_handlers` on submit (`mlr-mtl-sched`) immediately restored full GPU throughput: **~76–77 FPS shown** (both with `MAILBOX` and with default `FIFO`, `0` frames wasted on swapchain stalls).

### Uncapped ABBA + forced-composition results (`artifacts/mangohud-overhead/stage1-valheim-uncapped/`)

60 s per case, first 10 s ignored (50 steady samples); GPU 100% busy at 1100 MHz (`gpuss0` 97.8–100.4 °C, no clock throttling). Exact Mach FPS is `Δframes/Δt` from Machlator's timestamped `Present frame` log over the same steady window.

| Seq / Case | Exact Mach FPS | Reported Mach FPS | DRM commits/s | Valheim GPU ms/s (ms/f) | gamescope GPU ms/s | mangoapp GPU ms/s | mangoapp CPU ms/s | DPU clk MHz | `bw_ctl` MB/s | Planes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `01 V0-off` (hidden) | 75.15 | 74.81 | 75.11 | 999.3 (13.36) | 0.00 | 0.00 | 6.2 | 269 | 4373 | 2 |
| `02 V4-p4` (preset 4) | 74.51 | 74.59 | 85.83 | 995.3 (13.34) | 0.00 | 2.15 | 65.2 | 417 | 5174 | 3 |
| `03 V4-p4` (preset 4) | 74.78 | 75.56 | 85.69 | 995.7 (13.18) | 0.00 | 2.16 | 65.6 | 417 | 5174 | 3 |
| `04 V0-off` (hidden) | 76.28 | 76.83 | 76.31 | 999.2 (13.00) | 0.00 | 0.00 | 5.8 | 269 | 4373 | 2 |
| **`V0-off` ABBA mean** | **75.72** | **75.82** | **75.71** | **999.25 (13.18)** | **0.00** | **0.00** | **6.0** | **269** | **4373** | **2** |
| **`V4-p4` ABBA mean** | **74.65** | **75.08** | **85.76** | **995.50 (13.26)** | **0.00** | **2.16** | **65.4** | **417** | **5174** | **3** |
| **ABBA Δ (`V4-p4` vs `V0-off`)** | **−1.07 (−1.4%)** | **−0.75 (−1.0%)** | **+10.05 (+13.3%)** | **−3.75 (−0.4%)** | **0.00** | **+2.16** | **+59.4** | **+55%** | **+18.3%** | **+1** |
| `05 V6-forcecomp` (hidden) | 74.34 | 74.97 | 74.35 | 953.7 (12.72) | 24.26 | 0.00 | 5.8 | 269 | 2186 | 1 |
| `06 V6b-forcecomp-p4` | 72.78 | 72.63 | 81.65 | 947.4 (13.04) | 28.03 | 2.19 | 63.2 | 269 | 2186 | 1 |

### Uncapped Regime A takeaways

1. **Direct-scanout overlay FPS cost under 100% GPU saturation is ~0.7–1.1 FPS (−1.0% to −1.4%).** `gamescope` GPU remains **0.00 ms/s** (3 UBWC inline-rotated planes), `mangoapp` takes **2.16 ms/s** GPU (~0.2% of the GPU), and Valheim's GPU share drops by 3.75 ms/s (`999.3 → 995.5 ms/s`). The old ~9 FPS penalty is definitively gone on Armada `20261218` even at 100% GPU load.
2. **Forced full composition (`V6`/`V6b`) adds a real ~1.6–2.9 FPS penalty at 100% GPU load:** `V6-forcecomp` (hidden) runs at `74.34 FPS` (`gamescope` 24.26 ms/s) and `V6b-forcecomp-p4` drops to `72.78 FPS` (`gamescope` 28.03 ms/s + `mangoapp` 2.19 ms/s = 30.2 ms/s, −2.94 FPS / −3.9% vs `V0-off` direct scanout). Preserving direct scanout saves ~2–3 FPS under GPU saturation.
3. **`mangoapp` CPU scales sharply with framerate:** from `29.5 ms/s` at 60 FPS up to **`65.4 ms/s`** at 75 FPS (+59.4 ms/s vs hidden `6.0 ms/s`), while `gamescope` CPU rises `43.3 → 55.7 ms/s` (+12.4 ms/s) and extra DRM commits stay `+10.05/s` (`75.7 → 85.8/s`).
4. **Control check on `FIFO` vs `MAILBOX`:** relaunching with `0013` on default Vulkan `FIFO` (no `MLR_PRESENT_UNLOCKED`) still achieved `75.6–76.6 FPS` (`767 shown` / `830 began`, 100% GPU busy) — confirming `0013` alone fixes the Unity 120 Hz stall.

## 6. Stage 3 follow-ups proposed by these measurements

1. **Drop or shrink the blank Steam-overlay placeholder plane** (`AR24 1920×1080`, ~2186 MB/s `bw_ctl`, ~half of hidden-overlay DPU bandwidth) when no Steam overlay is visible — the single biggest DPU bandwidth win.
2. **Crop rotated overlay planes to the HUD rect / avoid bad shapes:** the horizontal `1920×64` preset (`V2-p2`) costs +50% `bw_ctl` (6559 MB/s) while `352×288` costs +9.2%; cropping the DRM plane's `src`/`dst` to the actual bounding box (and/or placing ≤540-px-wide HUDs inside one mixer half) should remove most of the extra DPU vote and avoid the 269→417 MHz DPU clock jump seen with preset 4 crossing the x=540 split.
3. **Coalesce live overlay updates / reduce extra DRM commits:** live `mangoapp` adds ~+9.4 commits/s (+15.8%) and inflates Gamescope `stats.pipe` fps. Throttling/dirty-checking `mangoapp` redraws (beyond patch `0009` one-render-per-game-frame) or avoiding extra commits could cut DPU commit/IRQ overhead without changing the visual result.
4. **`mangoapp` CPU (~29.5 ms/s visible vs 3 ms/s hidden):** reduce polling (missing `/sys/class/powercap`, RAM temp retries, fdinfo rescans) to lower the 2.6%-of-a-core tax.
5. **Uncapped/GPU-bound validation (Stage 2–3, Vulkan/DX12 only per plan scope):** measure another Vulkan workload — Machlator/FEX-emulated Vulkan or FEX-emulated DX12 (DXVK/vkd3d-proton) — ideally GPU-saturated; fix or work around Machlator's Linux-host 60 Hz told-rate (`MLR_REFRESH_HZ` not reaching `dc.refresh_hz`) and/or turn Valheim V-Sync off to measure actual uncapped FPS impact.
6. **Measurement note:** use independent game-FPS counters (Machlator `Present frame`, or a game's own frame counter) alongside `stats.pipe`; `stats.pipe fps` is a Gamescope present/commit rate and over-reports by ~10–20% while `mangoapp` is live.

## 7. Reproduction & artifacts

- **Harness:** `tools/scratch/overlay_bench.py` (Stage 0; indexed in `tools/scratch/README.md`). Example:
  ```bash
  ./tools/scratch/overlay_bench.py --label stage1-valheim --window 60 --ignore 10 \
    --case 'V0-off={"mode":"off"}' --case 'V4-p4={"mode":"preset","preset":4}' \
    --order V0-off,V4-p4,V4-p4,V0-off ...
  ```
- **Artifacts (git-ignored):**
  - `artifacts/mangohud-overhead/stage1-valheim/` — `01-V0-off` … `11-V4-fl0`, each with `raw.json`, `samples.csv`, `summary.json`, plus combined `results.json` and auto-generated `report.md`.
  - `artifacts/mangohud-overhead/stage1-v5b/01-V5b-sigstop-hidden/` — supplemental hidden-then-SIGSTOP comparison (20 s window).
  - `artifacts/mangohud-overhead/smoke*/` — harness dry-runs.
- **Device restored:** baseline config `preset=4` restored, `GAMESCOPE_COMPOSITE_FORCE=0`, `GAMESCOPE_FPS_LIMIT=60`, `mangoapp` running/visible, Valheim still running.
- **Kernel debugfs caveat:** `/sys/kernel/debug/dri/1/crtc-0/state` logs a `dpu_crtc_get_intf_mode` kernel `WARN` on each read; the harness reads it once per case for `bw_ctl`, and reads `debug/core_perf/core_clk_rate` at 1 Hz for the per-second DPU clock (no warning).
