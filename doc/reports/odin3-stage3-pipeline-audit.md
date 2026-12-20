# Odin 3 — Stage 3 Composition Pipeline & Overlay Audit Report

**Date:** 2026-12-19
**Device:** AYN Odin 3 (SM8750 / Adreno 830, 8 CPUs: `0–5` @ 3.53 GHz, `6–7` @ 4.09 GHz, 14.9 GiB RAM), Armada OS `20261218.f5af3ab`, Linux `7.2.6`
**Game:** Valheim (Steam AppID `892970`, build `27032906`), macOS arm64 depot under `machlator-dev` `0.4.74` (patches `0012` XRandR 120 Hz + `0013` `addScheduledHandler:` submit-time dispatch), 1920×1080 SDR Vulkan swapchain
**Compositor / Overlay:** `terra-gamescope 3.17.0^1-1.121815.fc44.armada` (`--force-orientation right --custom-refresh-rates 60,120 --xwayland-count 2 --steam`), `mangohud 0.8.4-1.fc44.armada` (`mangoapp`, GLX/Freedreno on Xwayland `:0`), `mesa 26.3.1-1.fc44.armada`
**Plan:** `doc/plans/mangohud-overhead.md` (Stage 3, hypotheses `H1`–`H9`)
**Raw dataset (git-ignored, 100 files / 33.7 MB):** `artifacts/mangohud-overhead/stage3-valheim/` (`README.md`, `results.json`, `context/*`, `cases/01-A0-off` … `16-B0-off-b`)
**Collector script:** `tools/scratch/overlay_stage3_collect.py`

---

## 1. Executive Summary

A 16-case, 14.4-minute full-pipeline capture at 100% GPU saturation (`1100 MHz` max OPP, 100% residency, static complex Valheim scene) resolves all nine Stage 3 hypotheses (`H1`–`H9`) and uncovers the **actual mechanism** behind the residual MangoHud FPS drop on Armada `20261218`:

1. **Zero GPU composition, zero DRAM/LLC bandwidth slowdown on Valheim's shaders.**
   - `mangoapp` renders UBWC buffers (`0x500000000000001`) that scan out directly on a dedicated VIG inline-rotated DPU plane (`plane-1` / `sspp_1`, `rotation=8`). `gamescope` GPU time is **0.00 ms/s** in every direct-scanout case.
   - Dividing Valheim's `drm-engine-gpu` by actual frames *rendered* (`began/s` from `Frame timer 10.0s`) proves Valheim's GPU cost per rendered frame is **unchanged to within 0.05%** when `mangoapp` turns on (`12.258 → 12.265 ms` in early ABBA; `11.373 → 11.370 ms` in late ABBA — even on Preset 2 at +50% DPU `bw_ctl`).
2. **Yet `preset=4` still drops *shown* FPS by −1.54 to −3.05 FPS (−2.0% to −3.9%), 6×–15× more than `mangoapp`'s `2.15 ms/s` (0.22%) GPU time.**
   - **Root cause:** `mangoapp` redraws and calls `SwapBuffers` at full game rate even on text-only presets (`887 write syscalls/s`, `836 voluntary ctx switches/s`, `+58 ms/s` `mangoapp` CPU, `+16 ms/s` `Xwayland :0` CPU, `+14 ms/s` `gamescope` CPU). Because `GAMESCOPE_DISABLE_ASYNC_FLIPS=1` (and `msm` KMS has no async flips), `mangoapp` updates landing between Valheim frames trigger **+11 to +16 extra standalone DRM atomic commits/sec** (`78.7 → 91.4 flips/s`), consuming vblank slots on the 120 Hz panel and delaying Gamescope's release of Valheim's swapchain images.
   - Valheim's `began/s` barely moves (`87.89 → 87.59/s`, −0.3%), while **discarded frames (`began − shown`) jump from `9.2 → 11.9 frames/s` (`10.5% → 13.6%`)**.
   - **Cross-check:** `A3-p3` (`1.24 ms/s` `mangoapp` GPU, `+15.15` extra flips/s → `14.0%` dropped, `75.96 FPS`) vs. adjacent `A5-sigstop` (`0` extra flips/s → `11.5%` dropped, `78.41 FPS`) at identical `began/s` (`88.4` vs `88.6/s`) and identical `11.28 ms/began` proves **−2.45 FPS comes from extra overlay flips/present contention, not GPU shader cost**.
3. **Permanent blank Steam-overlay placeholder doubles hidden-overlay DPU bandwidth (`2,186 → 4,373 MB/s`).**
   - X11 window `0x2400035` (`AR24 1920×1080` UBWC, `plane-2`, `0/49` FB changes — static transparent) stays mapped whenever the Steam overlay is hidden. Armada's Gamescope patch `0042` only drops it when planes refuse it; on Odin 3's 4-VIG DPU it is never refused, wasting **2.19 GB/s** of continuous 120 Hz scanout bandwidth in every game.
4. **Two additional bugs discovered in the raw dumps:**
   - **`mangoapp` 79-socket FD leak:** PID `3577` held 79 open anonymous `socket:[...]` FDs (`fd 15..90`, `fd_count=126` total after 2h45m), risking `RLIMIT_NOFILE` exhaustion over long sessions.
   - **Machlator / Unity 120 Hz presentation & Steam QAM FPS cap gaps (`H9`):**
     - Even with `mangoapp` `SIGSTOP`ped, Valheim renders `88.6 frames/s` (`11.28 ms/frame`) and only displays `78.4 FPS` — still throwing away **~10 rendered frames/sec (~11%)** due to `CVDisplayLink` / 3-image swapchain / `in_flight` wait contention.
     - Setting `GAMESCOPE_FPS_LIMIT=60` had **zero effect** on Valheim (`B0–B4` all ran `75.6–78.8 FPS`): Machlator's Linux host never reads `GAMESCOPE_FPS_LIMIT` into `gfx::metal::set_fps_limit()`, and Gamescope's WSI layer did not throttle Machlator's XCB FIFO swapchain.


---

## 2. Full 16-Case Dataset Summary

All 16 cases ran at fixed `1080×1920 @ 120 Hz`, GPU `1100 MHz` (100% residency), CPUs `0–5 @ 2227 MHz` / `6–7 @ 2246 MHz`, battery `Full`. `logFPS` is exact `Δframes/Δt` from timestamped `Present frame #N` lines in `context/machlator_run.log`; `began/s` is from `Frame timer 10.0s`; `ms/beg` is `vGPU / began_s`.

| # | Case | `logFPS` | `began/s` | Drop (`%`) | `dr/beg` | `vGPU` ms/s | `ms/beg` | `gGPU` ms/s | `mGPU` ms/s | Flips/s | Extra flips/s | `mCPU` ms/s | `gCPU` ms/s | `xwCPU` ms/s | DPU MHz | `bw_ctl` MB/s | Planes |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `A0-off` | 75.13 | 80.98 | 7.2% | 555.6 | 999.5 | 12.342 | 0.00 | 0.00 | 75.20 | +0.07 | 5.8 | 42.6 | 12.0 | 269 | 4373 | 2 |
| 2 | `A4-p4` | 73.68 | 80.80 | 8.8% | 549.2 | 995.9 | 12.326 | 0.00 | 2.11 | 85.40 | +11.73 | 63.4 | 53.8 | 27.2 | 417 | 5174 | 3 |
| 3 | `A4-p4-b` | 74.35 | 81.60 | 8.9% | 546.8 | 995.8 | 12.203 | 0.00 | 2.13 | 87.04 | +12.69 | 63.0 | 55.4 | 27.0 | 417 | 5174 | 3 |
| 4 | `A0-off-b` | 75.98 | 82.08 | 7.4% | 552.9 | 999.2 | 12.173 | 0.00 | 0.00 | 75.97 | −0.01 | 5.6 | 42.6 | 12.0 | 269 | 4373 | 2 |
| 5 | `A1-p1` | 75.29 | 81.53 | 7.7% | 554.5 | 997.4 | 12.233 | 0.00 | 0.71 | 87.30 | +12.00 | 48.0 | 57.0 | 28.0 | 269 | 4446 | 3 |
| 6 | `A2-p2` | 75.73 | 84.23 | 10.1% | 495.0 | 997.1 | 11.837 | 0.00 | 1.05 | 88.76 | +13.03 | 50.2 | 56.0 | 27.0 | 269 | **6559** | 3 |
| 7 | `A3-p3` | 75.96 | 88.37 | 14.0% | 404.1 | 997.1 | 11.284 | 0.00 | 1.24 | 91.11 | +15.15 | 52.3 | 59.5 | 28.0 | 269 | 4774 | 3 |
| 8 | `A5-sigstop` | 78.41 | 88.60 | 11.5% | 401.7 | 999.3 | 11.279 | 0.00 | 0.00 | 78.42 | +0.01 | 0.0 | 43.8 | 8.0 | 269 | 4373 | 2 |
| 9 | `A6-forcecomp` | 76.48 | 84.73 | 9.7% | 399.7 | 956.1 | 11.284 | 25.11 | 0.00 | 76.45 | −0.03 | 4.7 | 41.0 | 11.2 | 269 | **2186** | 1 |
| 10 | `A6b-forcecomp-p4` | 74.82 | 83.38 | 10.3% | 400.5 | 944.8 | 11.332 | 30.01 | 2.22 | 85.40 | +10.58 | 59.7 | 49.3 | 26.5 | 269 | **2186** | 1 |
| 11 | `A0-off-hdr0` | 78.28 | 88.03 | 11.1% | 402.7 | 999.2 | 11.350 | 0.00 | 0.00 | 78.21 | −0.08 | 6.0 | 45.3 | 12.5 | 269 | 4373 | 2 |
| 12 | `A4-p4-hdr0` | 75.81 | 87.63 | 13.5% | 403.8 | 995.6 | 11.361 | 0.00 | 2.18 | 90.67 | +14.85 | 68.7 | 61.3 | 29.5 | 417 | 5174 | 3 |
| 13 | `B0-off` | 78.75 | 88.18 | 10.7% | 409.7 | 999.6 | 11.337 | 0.00 | 0.00 | 78.67 | −0.08 | 6.3 | 45.2 | 12.3 | 269 | 4373 | 2 |
| 14 | `B4-p4` | 75.56 | 87.70 | 13.8% | 413.0 | 995.9 | 11.356 | 0.00 | 2.17 | 91.23 | +15.68 | 65.3 | 58.5 | 28.3 | 417 | 5174 | 3 |
| 15 | `B4-p4-b` | 75.76 | 87.47 | 13.4% | 421.4 | 995.7 | 11.383 | 0.00 | 2.17 | 91.52 | +15.76 | 65.8 | 59.0 | 28.5 | 417 | 5174 | 3 |
| 16 | `B0-off-b` | 78.66 | 87.60 | 10.2% | 428.6 | 999.4 | 11.409 | 0.00 | 0.00 | 78.68 | +0.02 | 6.3 | 45.5 | 12.8 | 269 | 4373 | 2 |

*Scene plateau note:* Valheim's in-game time-of-day shifted lighting/shadows during `A2-p2`, dropping `dr/beg` cleanly from ~`553` (`A0..A1`, ~`12.25 ms/beg`) to ~`404` (`A3..B0`, ~`11.35 ms/beg`). Both ABBA blocks (`A` and `B`) lie strictly inside flat plateaus, so both ABBA deltas are clean and unconfounded.

### Clean Pairwise & ABBA Comparisons

| Comparison | `logFPS` Δ | `began/s` Δ | `ms/beg` Δ | Extra Flips/s | Total Overlay CPU Δ (`m+g+xw`) |
| --- | --- | --- | --- | --- | --- |
| **A-ABBA** (`A4-p4` vs `A0-off`) | **−1.54 (−2.04%)** | −0.33 (−0.4%) | +0.007 (+0.05%) | +10.64 | **+84.6 ms/s** |
| **B-ABBA** (`B4-p4` vs `B0-off`) | **−3.05 (−3.87%)** | −0.30 (−0.3%) | −0.003 (−0.03%) | +12.70 | **+88.5 ms/s** |
| **HDR0** (`A4-p4-hdr0` vs `A0-off-hdr0`) | **−2.47 (−3.16%)** | −0.40 (−0.5%) | +0.011 (+0.10%) | +12.46 | **+95.7 ms/s** |
| **ForceComp** (`A6b` vs `A6`) | **−1.66 (−2.17%)** | −1.35 (−1.6%) | +0.048 (+0.43%) | +8.95 | **+78.6 ms/s** |

---

## 3. Detailed Findings by Hypothesis (`H1`–`H9`)

### H1 — `mangoapp` buffer format / modifier → **RULED OUT (already fast-path)**
- `dumps_end.framebuffers` and `dumps_end.planes` prove Freedreno GLX on Xwayland `:0` produces **UBWC (`0x500000000000001`)** framebuffers for every `mangoapp` preset (`64×64`, `1920×64`, `352×288`, `352×768`).
- Gamescope assigns `mangoapp` directly to `plane-1` (`sspp_1`, `rotation=8`, `stage=2`), with `gamescope` GPU **0.00 ms/s** across all direct-scanout cases.

### H2 — Full-screen overlay plane scanout bandwidth → **CONFIRMED (blank Steam-overlay placeholder + Preset 2/4 shapes)**
- **Blank Steam-overlay placeholder (`0x2400035`):** `plane-2` (`AR24 1920×1080` UBWC, `fb=279`, `0` transitions in 50 s) stays active in every direct-scanout case (hidden or visible), accounting for **2,186 MB/s out of 4,373 MB/s (50%)** of hidden-overlay `bw_ctl` and `llcc_mc` display votes (`4.37 → 2.19 GB/s` in `A6-forcecomp` when collapsed to 1 `XR30` plane).
- **Preset 4 dual-LM split (mechanism corrected 2026-12-20, see §5.4):** `352×768` rotates to `768×352+312+0`, bumping DPU `core_clk_rate` from **269 → 417 MHz (+55%)** and `bw_ctl` +18.3% (`4,373 → 5,174 MB/s`). The trigger is the msm DPU plane's rotation scale factor (`src_height/dst_height = 768/352` truncating to 2 in `_dpu_plane_calc_bw`, and ``H² > 1080·W`` in `_dpu_plane_calc_clk`), not the `x=540` layer-mixer boundary: live probes show `352×640` at 290 MHz and `352×576`/`352×512` at 269 MHz. Keeping preset 4 height `≤512 px` stays at 269 MHz and the 1× vote.
- **Preset 2 horizontal bar outlier:** `1920×64` rotates to `64×1920+1016+0`, spanning all 1920 vertical lines and voting **+2,186 MB/s (+50% `bw_ctl` → `6,559 MB/s`)** — as much DPU bandwidth as a full `1920×1080` game surface. Armada's `mangohud` patch `0011` does not shrink preset 2's 1920 px width to its text bounds.
- **No GPU shader slowdown from DPU bandwidth:** Even at `6,559 MB/s`, `ms/beg` did not rise. The cost of excess DPU `bw_ctl` / 417 MHz clock is **SoC display-subsystem / DRAM power**, not GPU shader stalls.

### H3 — `CAP_SYS_NICE`, GPU ring contention & forced-composition bubble → **PARTIALLY CONFIRMED**
- `getcap /usr/bin/gamescope` is empty (`CapEff=0000000000000000`); all 11 Gamescope threads run `SCHED_OTHER` (`policy=0`, `nice=-20`), not `SCHED_FIFO`/`RR`, and boot journal confirms `No CAP_SYS_NICE, falling back to regular-priority compute and threads`.
- **Forced-composition GPU bubble (`A6` / `A6b`):** When Gamescope runs `cs_composite_blit` (`25.11 ms/s` in `A6`, `30.01 ms/s` in `A6b`), Valheim's `drm-engine-gpu` drops from `999.3 → 956.1 ms/s` (**−43.2 ms/s**, 1.72× Gamescope's own GPU time), leaving **`18.8 ms/s` of unutilized GPU time** (`sumGPU = 981.2 ms/s`; `977.0 ms/s` in `A6b`, `23 ms/s` bubble). Valheim's `vMcyc / vGPU` ratio rises from `1.1000 → 1.1220–1.1269 GHz` (> max OPP `1.100 GHz`, indicating overlapping multi-client fence/cycle accounting in `msm` drm-fdinfo when GPU contexts contend).

### H4 — `mangoapp` redraw rate & redundant GLX swaps → **CONFIRMED (#1 overlay bottleneck)**
- Even on **Preset 1 (single FPS number)**, `mangoapp` executes full GLX/ImGui redraws at game framerate:
  - `mangoapp` main thread (`tid 3577`): `0 → 39.4 ms/s` (`p1`) / `53.0–54.5 ms/s` (`p4`)
  - `Xwayland :0` (`tid 3534`): `5.0 → 20.9 ms/s` (`+16 ms/s`)
  - `gamescope` (`xwm` + `wl` + `kms` + `img`): `42.6 → 57.0–59.0 ms/s` (`+14 ms/s`)
  - `mangoapp` syscalls: `syscr 10 → 211–362/s`, `syscw 164 → 871–893/s`, `voluntary_ctxt_switches 16 → 819–836/s`, `nonvoluntary_ctxt_switches 0.4 → 72–79/s`.
- Every swap dirties the overlay surface (`plane-1` FB cycles across all 3 buffers in 22–34 of 39 1 Hz samples on every preset `1..4`) and triggers **+11 to +16 extra DRM commits/s** (`H6`).

### H5 — `mangoapp` sensor polling & bugs → **MINOR CPU (~3 ms/s), MAJOR FD LEAK**
- Per-thread CPU breakdown shows sensor polling is tiny: `mangohud-hwinfo` = `2.2 ms/s`, `mangohud-gpufd` = `0.6–0.7 ms/s`, `mangoapp` IPC thread (`tid 3680`, `do_msgrcv`) = `5.3–6.7 ms/s`. **~85–90% of `mangoapp` CPU (`40–54 ms/s`) is the ImGui/GLX render loop (`tid 3577`)**, not sensor reads.
- **Socket FD leak:** `mangoapp` (`pid 3577`) holds **79 open `socket:[...]` FDs** (`fd 15..90`, total `126` FDs vs only 3 sockets visible in `ss -xp`), suggesting leaked unconnected/closed unix sockets across the session.
- **Config/log spam:** `Unknown option 'nis_steam_sharpness'` logged on every config reload (17× during the run); `/sys/class/powercap/` and `ram temp sensors` errors logged at boot.

| **ForceComp vs Direct (off)** (`A6` vs `A5,A0-hdr0`) | **−1.87 (−2.38%)** | −3.59 (−4.1%) | −0.031 (−0.27%) | −0.03 | −1.3 ms/s |
| **HDR0 vs HDR1 (off)** (`A0-hdr0` vs `B0-off`) | −0.46 (−0.59%) | −0.15 (−0.2%) | +0.013 (+0.11%) | 0.00 | 0.0 ms/s |
| **SIGSTOP vs hidden** (`A5` vs `A0-hdr0,B0-off`) | −0.11 (−0.13%) | +0.50 (+0.6%) | −0.065 (−0.57%) | +0.09 | **−11.9 ms/s** |


### H6 — 120 Hz + `GAMESCOPE_DISABLE_ASYNC_FLIPS=1` double commits → **CONFIRMED**
- Kernel `debug/core_irq` (`IRQ=[0,8]` and `IRQ=[12,2]`) matches `flips/s` 1:1: `75–78.7/s` with overlay hidden vs **`85.4–91.5/s`** with any preset visible (**+11 to +16 extra commits/s**).
- Because `msm` KMS performs synchronous vblank-aligned atomic commits, every standalone overlay commit occupies a 120 Hz vblank slot, delaying Gamescope's buffer-release of Valheim's previous frame and increasing Unity's swapchain drop rate (`began − shown`) by **+1.2 to +2.7 frames/s** (−1.5 to −3.0 shown FPS).

### H7 — HDR / Per-plane `colorop` interaction → **RULED OUT for FPS; LUTs always active**
- Toggling `GAMESCOPE_DISPLAY_HDR_ENABLED=0` changed `GAMESCOPE_HDR_OUTPUT_FEEDBACK` `1 → 0`, with **zero FPS or GPU effect** (`78.75 → 78.28` off, `75.56 → 75.81` p4).
- All 3 active VIG SSPPs kept 1D LUT (`blob 273`) + 3D LUT (`blob 274`) active (`bypass=0`) under both `HDR=1` and `HDR=0`, executed in DPU LUTDMA hardware at 0 ms/s GPU cost.

### H8 — Forced full composition (`cs_composite_blit`) → **QUANTIFIED**
- Single `XR30 1920×1080` UBWC inline-rotated plane (`2,186 MB/s` `bw_ctl`, `269 MHz` DPU):
  - Hidden (`A6`): `gamescope` GPU `25.11 ms/s` (`0.33 ms/frame`), `logFPS 76.48` (−1.87 FPS vs direct scanout `78.35`).
  - Preset 4 (`A6b`): `gamescope` GPU `30.01 ms/s` (`+4.90 ms/s` = `+0.07 ms/frame`), `mangoapp` `2.22 ms/s`, `logFPS 74.82` (−1.66 FPS vs `A6`, −3.53 FPS vs direct-scanout `off`).
- Gamescope keeps 3 `1080×1920` `AR24` partial-overlay FBs + 3 `1920×1080` `XR30` composite FBs resident in DRM memory even during 100% direct scanout.

### H9 — Machlator / Valheim presentation pipeline → **TWO HIGH-VALUE MACHLATOR FIXES IDENTIFIED**
1. **Remaining ~10–14% wasted GPU frames (`88.6 began/s` → `78.4 shown/s` even with `mangoapp` `SIGSTOP`ped):**
   - With `0013` in place, `CVDisplayLink` callback time dropped from `8.2 ms → 3.0 ms` (and FPS jumped `50 → 78`), **but** `CVDisplayLink` still blocks ~`3.0 ms` avg (`18–25 ms` max) and skips `140–170` ticks/10s, while `Present 10.0s` shows `wait for the GPU (from commit) avg 16.0 ms` and `the game waited for the frame before (in_flight::wait) avg 4.4–5.0 ms`.
   - Three interacting mechanisms in Machlator cause this:
     - `mlr-drw-present` executes `in_flight::wait()` (`~4.5 ms` avg) synchronously inside `cb_commit()` of every `[drawable present]`, blocking the single `mlr-drw-present` worker thread AND delaying `fg_pacer::enqueue()` / `vkQueuePresentKHR` of subsequent drawables;
     - Only **3 swapchain images** exist (`minImageCount = 3`, `extra_swapchain_images_ = 0`) while `mlr-fg-pacer` waits `16 ms` for GPU completion *before* calling `vkQueuePresentKHR` (1 on screen + 1 in `mlr-fg-pacer` + 1 being blitted/acquired = 0 slack → `acquire_drawable_image()` polls in `500 µs` sleeps inside `CVDisplayLink`);
     - Unity's `TimerTick` (`NSTimer` at `8.333 ms`) is decoupled from `CVDisplayLink`/`nextDrawable`, so whenever `CVDisplayLink` stalls/skips, `MainValheimThre` + `UnityGfxDeviceW` still render a full `11.3 ms` frame that gets overwritten before it is shown.
   - Recovering those `~9–10 dropped frames/sec` is worth **+8 to +10 FPS (+11–13%)** in Valheim with zero visual change and zero extra power.
2. **Steam QAM `GAMESCOPE_FPS_LIMIT` does not cap Machlator games on Linux (`B0–B4`):**
   - `context.json` confirms Valheim loaded `libVkLayer_FROG_gamescope_wsi_aarch64.so` and `/tmp/gamescope-limiter.*` toggles between `1` (`FPS_LIMIT=60/40`) and `0` (`FPS_LIMIT=0`), yet `B0–B4` (`GAMESCOPE_FPS_LIMIT=60`) ran uncapped at `75.6–78.8 FPS`.
   - Machlator already has a Unity-aware frame limiter (`gfx::metal::set_fps_limit(fps)` → `frameworks::hold_frame_timer()` which holds `TimerTick` so Unity doesn't waste GPU rendering frames it won't show), used by Android — **the Linux host never wired `GAMESCOPE_FPS_LIMIT` (or an X11 root property watcher) into `set_fps_limit()`**.

---

## 4. Ranked Optimization Shortlist

| Priority | Repo / Component | Change | Expected Impact |
| --- | --- | --- | --- |
| **1** | `Machlator` (implementation plan: `doc/plans/machlator-presentation-fixes.md`) | Eliminate remaining ~10% Unity/Metal frame drops (`mlr-drw-present` / `in_flight` / swapchain image count / `TimerTick` pacing) + wire Linux `GAMESCOPE_FPS_LIMIT` watcher into `set_fps_limit()` | **+8–10 FPS (+11–13%)** uncapped in Valheim; working Steam QAM 30/40/60 FPS cap with zero wasted GPU work |
| **2** | `armada-os/armada` (`gamescope`, implementation plan: `doc/plans/gamescope-coalesce-mangoapp.md`) | **SHELVED (2026-12-19)** — coalesce `mangoapp`-only commits onto the next game commit when the game is actively presenting (>30 FPS) | Recovers **+1.5 to +3.0 FPS** uncapped with overlay on (Stage 3; ~**+1.1 FPS** remaining post-Stage 4); eliminates `+6–16` extra DRM commits/s; fixes `stats.pipe` FPS inflation. Validated (§5.3) but **not submitted** — post-Stage-4 gain is ≤0.3 FPS; item 3 (`mangoapp` redraw throttle) fixes the actual cause |
| **3** | `armada-os/armada` (`mangohud`) | Dirty-check / throttle `mangoapp` GLX redraws (2–4 Hz on text presets 1–3; 10–15 Hz on preset 4 graph) + fix 79-socket FD leak + fix `nis_steam_sharpness` warning | Cuts **`~80 ms/s` CPU** across `mangoapp`/`Xwayland`/`gamescope`; cuts `mangoapp` GPU `<0.2 ms/s`; fixes FD leak |
| **4** | `armada-os/armada` (`gamescope` / `sessions.d`, implementation plan: `doc/plans/h2-overlay-bandwidth-fixes.md` WS1) | **VALIDATED (2026-12-20)** — drop the static transparent `1920×1080` Steam-overlay placeholder (`temporaryHackyBlankImage`, `fb=279`) when Steam overlay is hidden (`export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` in `system_files/usr/share/gamescope-session-plus/sessions.d/steam`; uses patch `0033`) | **−50% DPU memory bandwidth** (`4,373 → 2,186 MB/s`) in *every* game, overlay on or off |
| **5** | `armada-os/armada` (`mangohud`, implementation plan: `doc/plans/h2-overlay-bandwidth-fixes.md` WS3; WS2 dropped) | **VALIDATED (2026-12-20; PR #1150 `858324c`+`8a7aeb5`)** — patch `0012` (renumbered from `0013`): preset 4 on msm uses `core_bars=1`, `frame_timing_detailed=0`, `debug=0` so the HUD is `352×512`. The preset 2 HUD-width fit (`WS2`) was **discarded from the PR** as too invasive for ~0.69 GB/s preset-2-only extra | Preset 4 DPU clock **`417 → 269 MHz` (−35%)**, HUD `bw_ctl` **`802 → 401 MB/s` (−50%)**; preset 2 stays full-width `1920×64` (`6,559 → 4,373 MB/s` from the placeholder fix alone, **−33%**) |
| **6** | `armada-os/armada` (OS packaging / `gamescope`) | Grant `cap_sys_nice` to `/usr/bin/gamescope` and investigate the `18–23 ms/s` forced-composition GPU bubble | Recovers ~1–1.5 FPS whenever scaling / FSR / Steam overlay requires GPU composition |

---

## 5. Stage 4 — Machlator presentation fixes (`0014`–`0016`) validated (2026-12-19)

Implemented `doc/plans/machlator-presentation-fixes.md` as three patches on top of `0012`+`0013` (local submodule branch `pr-presentation`, commits `39fdad3`, `6c4875f`, `5ae59a9`; `patches/common/fixes/0014`–`0016`) and installed `machlator-dev 0.4.74-dev+gd5088dd` (7 patches, `126/126`, unstripped) on `odin3`:

- **`0014` Linux `GAMESCOPE_FPS_LIMIT` / `MLR_FPS_LIMIT`** — reads gamescope's root-window `CARDINAL` property on `:0` when the game is on `:1` (`--xwayland-count 2`), follows `XCB_PROPERTY_CHANGE` live and calls `gfx::metal::set_fps_limit()`; `MLR_FPS_LIMIT` overrides and locks it.
- **`0015` drawable-present worker** — `skip_in_flight_wait` on the `mlr-drw-present` command buffer (skip `in_flight::wait()` and low-latency delay; still `in_flight::push()` and `fg_pacer` wait-for-GPU); applies the `"present"` thread policy to `mlr-drw-present`.
- **`0016` 4th swapchain image** — `create_swapchain()` requests 4 images instead of the surface's minimum 3 when `extra_swapchain_images_ == 0` and `maxImageCount` allows it, and logs the surface range (`3..0` on Turnip/XCB; Gamescope WSI reports `minImageCount: 4`).
- **`0017` (conditional TimerTick backpressure) was NOT implemented**: the Stage 4 decision gate dropped frames to 1.6–2.9% (mean 2.2%, max 2.9% < the 4% threshold).

### 5.1 Fix 1 live verification (Valheim demanding scene + NMS)

| Check | Result |
| --- | --- |
| initial read (Valheim on `:1`, atom on `:0`) | `machlator: FPS limit 60 (GAMESCOPE_FPS_LIMIT)` → `Frame rate limit: 60 fps (16.67 ms per game frame; was 0)` → `Frame timer 10.0s: 600 began; held by the frame rate limit`, `Present 10.0s: 600`; `vGPU 659.1 ms/s` (vs `999.1 ms/s` uncapped) |
| live toggle `GAMESCOPE_FPS_LIMIT=40` | `machlator: GAMESCOPE_FPS_LIMIT = 40`, `Frame rate limit: 40 fps (25.00 ms ...; was 60)`, `Frame timer 10.0s: 400 began`, `Present 10.0s: 401` |
| live toggle `0` (uncapped) | `GAMESCOPE_FPS_LIMIT = 0`, `Frame rate limit: off (was 40 fps)`, ~88–89 began/s, `vGPU 999.1 ms/s` |
| live toggle back to `60` | `GAMESCOPE_FPS_LIMIT = 60`, `Frame rate limit: 60 fps (was 0)` |
| non-Unity `NMS 275850` (new build) | booted, 4 images requested, `FPS limit 60 (GAMESCOPE_FPS_LIMIT)`; 40 → `Present frame fps=40.0` (398 presents/10 s), 0 → `off`, ~48–51 FPS uncapped, 20 → `Frame rate limit: 20 fps (50.00 ms)` and `fps=20.0`, 60 → natural ~49–51 FPS; no crash/SIGSEGV (its 30 FPS in-game cap was removed for the test) |

No `MLR_FPS_LIMIT` was present in either game's environment (verified `/proc/<pid>/environ`); the 60 FPS cap seen after the benchmark is Steam QAM's `GAMESCOPE_FPS_LIMIT=60` baseline atom (restored by the collector), which `0014` now honors.

### 5.2 Stage 4 uncapped dataset vs Stage 3 baseline

Raw data: `artifacts/mangohud-overhead/stage4-valheim/` (7 cases, ~375 s; `machlator-dev 0.4.74-dev+gd5088dd`; same world `oner1`, static camera; `context/machlator_last-run.txt` + `machlator_run.log`). `logFPS` is from `Present frame #N` timestamps; `began/s` from `Frame timer 10.0s`.

| Case | Stage 3 `logFPS` | Stage 4 `logFPS` | Δ | `began/s` (S3 → S4) | drop % (S3 → S4) | `ms/began` (S3 → S4) | CV avg ms (S3 → S4) | CV skipped/10 s (S3 → S4) | in_flight ms (S3 → S4) | flips/s (S4) | vGPU ms/s (S4) | mGPU ms/s (S4) | mCPU ms/s (S4) | DPU MHz / `bw_ctl` (S4) |
| --- | ---: | ---: | ---: | --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| `A0-off` | 75.14 | **86.86** | **+11.72 (+15.6%)** | 81.0 → 88.8 | 7.3% → 2.2% | 12.333 → 11.246 | 2.70 → 0.46 | 122.8 → 4.2 | 4.98 → 0.0 | 86.99 | 999.1 | 0.00 | 6.4 | 269 / 4,372,808 |
| `A4-p4` | 73.89 | **85.87** | **+11.98 (+16.2%)** | 81.0 → 88.5 | 8.8% → 2.9% | 12.298 → 11.252 | 3.06 → 0.56 | 150.6 → 6.0 | 4.78 → 0.0 | 93.53 | 995.6 | 2.25 | 72.6 | 417 / 5,174,490 |
| `A4-p4-b` | 74.30 | **86.00** | **+11.70 (+15.7%)** | 81.6 → 88.3 | 9.0% → 2.6% | 12.200 → 11.272 | 3.03 → 0.46 | 154.2 → 4.6 | 4.62 → 0.0 | 93.25 | 995.6 | 2.28 | 74.2 | 417 / 5,174,490 |
| `A0-off-b` | 76.06 | **87.18** | **+11.12 (+14.6%)** | 82.2 → 88.6 | 7.4% → 1.7% | 12.161 → 11.270 | 2.78 → 0.45 | 139.6 → 2.2 | 4.84 → 0.0 | 87.19 | 998.9 | 0.00 | 6.6 | 269 / 4,372,808 |
| `A5-sigstop` | 78.46 | **87.09** | **+8.63 (+11.0%)** | 88.6 → 88.7 | 11.4% → 1.8% | 11.282 → 11.267 | 3.12 → 0.46 | 167.2 → 3.8 | 4.38 → 0.0 | 87.01 | 999.1 | 0.00 | 0.0 | 269 / 4,372,808 |
| `A0-off-hdr0` | 78.25 | **86.16** | **+7.91 (+10.1%)** | 88.1 → 88.3 | 11.2% → 2.5% | 11.345 → 11.312 | 3.12 → 0.44 | 159.0 → 2.2 | 4.53 → 0.0 | 86.18 | 999.1 | 0.00 | 6.7 | 269 / 4,372,808 |
| `A4-p4-hdr0` | 75.80 | **84.37** | **+8.57 (+11.3%)** | 87.6 → 85.8 | 13.5% → 1.6% | 11.368 → 11.611 | 3.06 → 0.46 | 158.5 → 3.5 | 4.25 → 0.0 | 90.33 | 995.6 | 2.28 | 75.5 | 417 / 5,174,490 |

**Key results:**
- **Overlay hidden (`A0-off` ABBA mean): 87.02 FPS vs 75.60 in Stage 3 (+11.4 FPS, +15.1%)** at the same GPU load (`999 ms/s`, 100% residency) — every rendered frame is now shown within 1.7–2.2% (Stage 3 dropped 7.3–7.4%).
- **Preset 4 (`A4-p4` ABBA mean): 85.94 FPS vs 74.10 in Stage 3 (+11.8 FPS, +16.0%)**; the remaining `A4-p4` vs `A0-off` ABBA cost is **−0.99 / −1.18 FPS (mean −1.08 FPS, −1.25%)**, down from −1.25 / −1.76 FPS (mean −1.50, −2.0%) in Stage 3.
- **`CVDisplayLink 10.0s`**: callback avg `2.7–3.1 ms → 0.44–0.56 ms`, skipped ticks `122.8–180 → 2.2–6.0 / 10 s`; `in_flight::wait` `4.2–6.0 → 0.0 ms`; `Present` wait-for-GPU avg 17.4–18.2 ms; present intervals min 0.2–0.3 ms (17–28 of ~860 under 6 ms within the transition windows) / max 23–38 ms.
- **`A5-sigstop` 87.09 FPS = `A0-off` 87.02 FPS** (hidden `mangoapp` still costs ~0 FPS, only ~6 ms/s CPU vs 0).
- **`A4-p4-hdr0`** shows slight thermal/scene drift (`ms/began` 11.611 vs 11.25–11.31), matching Stage 3's late-run drift; DPU/GPU/bandwidth numbers otherwise unchanged (`bw_ctl` 4373 → 5174 MB/s, DPU 269 → 417 MHz on preset 4, still write-only DPU cost, `gamescope` GPU 0.00 ms/s).
- **Residual cost is now Armada-side** (`mangoapp` still adds +6.3–6.6 extra DRM commits/s at preset 4, CPU `+90 ms/s` across `mangoapp`+`gamescope`+`Xwayland`): the Armada items 2–6 in §4 remain, while the Machlator frame-drop issue is resolved (Fix 4 `0017` not needed).

### 5.3 Stage 4b — Gamescope external-overlay coalescing validation (`0048`) — **SHELVED (2026-12-19)**

> **Outcome:** validated but **not submitted upstream**. Post-Stage-4 the remaining overlay penalty is `mangoapp`'s per-frame redraw (`mGPU 2.36 ms/s`, `+90 ms/s` CPU), which coalescing does not address; the patch's only standalone value is fixing `stats.pipe` FPS over-reporting. Branches remain parked on `geeksville/armada:coalesce-external-overlay` and `geeksville/gamescope:coalesce-external-overlay`. Reverting `odin3` to stock `/usr/bin/gamescope` (removing the `GAMESCOPE_BIN` session override, `gs-dev`, `~/gs-build`, `~/gs-test`) is scripted in `tools/scratch/gamescope-revert-odin3.sh` (run when the device is online; reboot / restart Game Mode to pick up stock gamescope).

Implemented `doc/plans/gamescope-coalesce-mangoapp.md` on top of the exact Armada Gamescope base (`3.17.0-ogc1` + terra patches + Armada `0001`–`0047`), adding `src/Utils/OverlayCoalesce.h`, `external_overlay_coalesce_min_fps` (default 30, 0 = disabled), `hasRepaintExternalOverlay` tracking in `src/steamcompmgr.cpp`, and Catch2 unit tests `tests/test_overlay_coalesce.cpp` (`meson test overlay_coalesce` 1/1 OK). Deployed as `~/gs-test/gamescope-patched` (`3.17.0-ogc1-2-gd04c5c3`) via `~/.config/gamescope-session-plus/sessions.d/steam`.

Raw data: `artifacts/mangohud-overhead/stage4-gamescope-coalesce/` (13 cases, same world/scene; note in-game weather/daylight shifted during `A0-off-b` → `A5-sigstop`, and rain started before the live sweep below).

| Case | `logFPS` | `flips/s` | Extra flips/s | Stage 4a Extra flips/s | `vGPU ms/s` | `gGPU ms/s` | `mGPU ms/s` | `mCPU ms/s` | `gCPU ms/s` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `A0-off` | 87.43 | 87.46 | `+0.03` | `+0.08` | 998.7 | 0.00 | 0.00 | 6.8 | 49.6 |
| `A4-p4` | 86.21 | 86.17 | **`−0.04`** | `+7.70` | 993.9 | 0.00 | 2.36 | 76.0 | 61.4 |
| `A4-p4-b` | 86.24 | 86.21 | **`−0.03`** | `+7.20` | 994.9 | 0.00 | 2.33 | 75.8 | 61.4 |
| `A0-off-b` | 90.34 | 90.36 | `+0.02` | `−0.03` | 998.4 | 0.00 | 0.00 | 6.6 | 47.6 |
| `A5-sigstop` | 90.06 | 89.96 | `−0.09` | `−0.01` | 998.5 | 0.00 | 0.00 | 0.0 | 45.5 |
| `A6-forcecomp` | 83.13 | 83.08 | `−0.05` | — | 949.4 | 27.09 | 0.00 | 5.5 | 45.2 |
| `A6b-forcecomp-p4` | 82.76 | 82.78 | **`+0.02`** | — | 942.5 | 28.66 | 2.37 | 66.3 | 55.3 |
| `A0-off-hdr0` | 89.31 | 89.22 | `−0.09` | `+0.07` | 998.6 | 0.00 | 0.00 | 6.5 | 48.0 |
| `A4-p4-hdr0` | 87.90 | 87.91 | **`+0.01`** | `+5.88` | 993.1 | 0.00 | 2.42 | 74.8 | 61.8 |
| `B0-off` (60 cap) | 59.95 | 59.95 | `+0.00` | — | 651.5 | 0.00 | 0.00 | 3.2 | 24.0 |
| `B4-p4` (60 cap) | 59.92 | 59.91 | **`−0.01`** | — | 644.2 | 0.00 | 2.24 | 29.5 | 30.7 |
| `B4-p4-b` (60 cap) | 59.98 | 59.97 | **`−0.01`** | — | 641.7 | 0.00 | 2.26 | 30.0 | 30.3 |
| `B0-off-b` (60 cap) | 59.97 | 59.97 | `−0.01` | — | 640.0 | 0.00 | 0.00 | 3.2 | 25.0 |


**Live A/B/A toggle & FPS-limit sweep (`gamescopectl external_overlay_coalesce_min_fps`, rain scene, preset 4):**
- `coalesce=30` (patched): `logFPS 69.18`, `flips/s 69.07` (**`−0.12` extra/s**), `stats_fps 70.25`.
- `coalesce=0` (stock control): `logFPS 68.92`, `flips/s 83.05` (**`+14.13` extra/s**), `stats_fps 83.50` (over-reporting by +14.6 FPS).
- `coalesce=30` (restored): `logFPS 57.78`, `flips/s 57.86` (**`+0.08` extra/s**), `stats_fps 59.71`.
- Live `GAMESCOPE_FPS_LIMIT` sweep at `coalesce=30`:
  - `60`: `58.06` logFPS / `57.90` flips/s (`−0.16` extra/s)
  - `40`: `39.89` logFPS / `39.94` flips/s (`+0.05` extra/s)
  - `30`: `30.02` logFPS / `30.14` flips/s (`+0.12` extra/s — half-refresh grace prevents jitter oscillation)
  - `20`: `20.00` logFPS / `22.35` flips/s (`+2.35` extra/s — below 30 FPS threshold, overlay flushes promptly as designed)
  - `0` (uncapped): `65.29` logFPS / `65.31` flips/s (`+0.02` extra/s)

**Takeaways & remaining gap:**
- Coalescing completely eliminates standalone `mangoapp` DRM commits (`+7–14/s → 0/s`) across direct scanout, HDR=0, force-composite, and 30/40/60/uncapped modes, and fixes `stats.pipe` FPS over-reporting (`83.5 → 70.2` at `69.2` actual FPS).
- Residual `A4-p4` vs `A0-off` FPS delta is now purely `mangoapp`'s per-frame Vulkan render + CPU/Xwayland wakeup cost (`mGPU 2.36 ms/s`, `mCPU +69 ms/s`, `gCPU +13 ms/s`, `xwCPU +18 ms/s`) — i.e. **item 3 (`mangoapp` redraw-rate throttle)** is what will remove the remaining ~1 FPS cost.
- Exported patches (`artifacts/gamescope-coalesce-patches/`): Armada `0048-steamcompmgr-coalesce-external-overlay-repaints-with.patch` (`geeksville/armada:coalesce-external-overlay`) and OGC `ogc-0001-steamcompmgr-coalesce-external-overlay-repaints-with.patch` (`geeksville/gamescope:coalesce-external-overlay`).

**Separate finding — why Valheim started capped at 60 FPS with QAM Frame Limit "off":**
- Steam's `systemperfmanager.txt` logs `Set FPS limit enabled: 0`, `Set FPS limit: 60`, `YldUpdateFPSLimitIfNecessary restoring fps limit to: 60` on every session start and app focus switch (`config.vdf` `Perf/GameProfiles/App/769 = 0x103c`, field 2 `fps_limit = 60`, with `is_fps_limit_enabled` unset/false).
- On Armada (`STEAM_GAMESCOPE_DYNAMIC_FPSLIMITER=1`), Steam's modern QAM uses the Wayland `gamescope_control.set_app_target_refresh_cycle` protocol (which updates `g_nSteamCompMgrTargetFPS` and `GAMESCOPE_LIMITER_FEEDBACK` / `GAMESCOPE_LIMITER_FILE`), **not** the legacy `GAMESCOPE_FPS_LIMIT` X11 atom. Steam still leaves `GAMESCOPE_FPS_LIMIT = 60` on `:0` as a stale value even when `is_fps_limit_enabled = 0`.
- Furthermore, in Gamescope's `paint_all()`, `update_app_target_refresh_cycle()` runs every frame and overwrites `g_nSteamCompMgrTargetFPS` from `g_nCombinedAppRefreshCycleOverride` (the Wayland protocol state), so `xprop GAMESCOPE_FPS_LIMIT` changes do not persist in Gamescope when `set_app_target_refresh_cycle` is in use.
- **Implication for Machlator `0014` (`pr-8fps`):** Machlator `0014` reads the X11 `GAMESCOPE_FPS_LIMIT` atom unconditionally, so on Armada it picks up Steam's stale `60` even when Steam's frame limiter is disabled. Machlator `0014` needs a follow-up to gate `GAMESCOPE_FPS_LIMIT` on `GAMESCOPE_LIMITER_FEEDBACK != 0` (or `GAMESCOPE_LIMITER_FILE`) — or read the Wayland `gamescope_limiter` state — so "Disable Frame Limit" in QAM leaves Machlator uncapped.

### 5.4 H2 validation — blank Steam-overlay placeholder + Preset 4 height (2026-12-20; PR #1150)

Implemented and validated the H2 fixes from `doc/plans/h2-overlay-bandwidth-fixes.md` on `odin3` (Armada `20261218.f5af3ab`, Linux `7.2.6`, stock `/usr/bin/gamescope` with the shelved coalescing build removed, Valheim `892970` build `27032906` under `machlator-dev 0.4.74-dev+gd5088dd`, `1920×1080` SDR Vulkan swapchain at 120 Hz). Final PR #1150 branch: `geeksville/armada:h2-overlay-bandwidth` commits `858324c` + `8a7aeb5` (PR description updated 2026-12-20):

- **WS1 (`armada` `system_files/usr/share/gamescope-session-plus/sessions.d/steam`):** `export GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` — uses existing Gamescope patch `0033` to skip the hidden Steam-overlay placeholder plane on every msm handheld. **This is where almost all of the saving comes from** (not fetching the large blank/black overlay placeholder plane).
- **WS2 (`0012-mangoapp-fit-the-horizontal-HUD-to-its-content.patch`) — DISCARDED from the PR:** the experimental patch changed generic MangoHud layout code (`overlay.cpp`/`overlay_params.cpp`: preset 2 `horizontal_stretch=0`, real width after `EndTable()`, fixed center offsets). It shrank preset 2 from `1920×64` to `1312×64` (`4,372,808` → `3,680,447` kB/s), but only saved ~0.69 GB/s extra on preset 2 and nothing elsewhere; considered too scary/invasive for that small gain, so it was removed from the branch (commit `8a7aeb5` contains only WS1 + WS3).
- **WS3 (`armada` `packages/mangohud/patches/0012-mangoapp-keep-preset-4-out-of-the-msm-DPU-scale-step.patch`, renumbered from `0013`):** in `presets()` `case 4`, for `gpu->driver == "msm_dpu" || "msm_drm"`, add `core_bars=1`, `frame_timing_detailed=0`, `debug=0`; the HUD becomes `352×512`.

**Data (final branch raw: `artifacts/mangohud-overhead/h2-pr1150-validation/validation.json`; earlier two-patch experimental run + probes/screenshots under `artifacts/mangohud-overhead/h2-validation/`; compare Stage 3 `artifacts/mangohud-overhead/stage3-valheim/`):**

| Case | Stage 3 planes / HUD FB / `core_clk` / `bw_ctl` | Final PR #1150 planes / HUD FB / `core_clk` / `bw_ctl` | Δ `bw_ctl` |
| --- | --- | --- | ---: |
| `A0-off` (hidden overlay) | 2 (`XR24 1920×1080` + blank `AR24 1920×1080`) / — / 269 MHz / 4,372,808 | **1** (`XR24 1920×1080`) / — / 269 MHz / **2,186,404** | **−50.0%** |
| `A1-p1` (Preset 1) | 3 / `64×64` / 269 MHz / 4,445,688 | **2** / `64×64` / 269 MHz / **2,259,284** | **−49.2%** |
| `A2-p2` (Preset 2) | 3 / `1920×64` (`64×1920+1016+0`) / 269 MHz / 6,559,212 | **2** / `1920×64` (`64×1920+1016+0`, full width) / 269 MHz / **4,372,808** | **−33.3%** |
| `A3-p3` (Preset 3) | 3 / `352×288` (`288×352+792+0`) / 269 MHz / 4,773,649 | **2** / `352×288` / 269 MHz / **2,587,245** | **−45.8%** |
| `A4-p4` (Preset 4) | 3 / `352×768` (`768×352+312+0`) / **417 MHz** / 5,174,490 | **2** / **`352×512`** (`512×352+568+0`) / **269 MHz** / **2,587,245** | **−50.0%** (clock **−35.5%**) |

- The discarded prototype (historical `h2-validation/`, not in PR) gave `A2-p2` = `1312×64` / `3,680,447` kB/s (−43.9%), only 0.69 GB/s below the placeholder-only result.
- Uncontrolled collector FPS context from the earlier two-patch H2 run (not re-measured in the final validation): `A0-off` 90.59, `A4-p4` 88.16, `A1-p1` 89.24, `A2-p2` 86.17, `A3-p3` 86.15; `gamescope` GPU `0.00 ms/s` in every case.

**Why the DPU clock/bw thresholds occur (verified against `drivers/gpu/drm/msm/disp/dpu1/dpu_plane.c` and live 640/576/512 px probes):**
- `_dpu_plane_calc_bw()` = `src_width × vtotal × fps × 4 × scale_factor × 1.2`; `scale_factor = mult_frac(src_height, 1, dst_height)` when `src_height > dst_height` (integer truncation: for a rotated `W=352` HUD, `768/352 → 2`, `640/352 → 1`).
- `_dpu_plane_calc_clk()` = `dst_width × vtotal × fps × (src_height / dst_height) × 1.05`, and `core_clk = max(mode_clk = 1080 × 1977 × 120 × 1.05 = 269,030,160 Hz, max plane clk)`.
- For `W=352`, the HUD vote doubles at `H ≥ 2W = 704 px` and its clock exceeds the mode clock at `H² > 1080 × 352` (≈617 px). Live probes: `352×768` → 417 MHz / +802 MB/s; `352×640` → 290 MHz / +401 MB/s; `352×576` and `352×512` → 269 MHz / +401 MB/s. `352×512` (with 32 px `fit_window()` grid and headroom for the battery `Remaining Time` row) is therefore safely inside the 269 MHz / 1× region.
- **Discarded prototype preset 2 width probes (historical; not in final PR):** default `1312×64`; `position=top-center` `1344×64` at `64×1344+1016+288`; `bottom-center` `1344×56` at `56×1344+0+288`; `top-right` `1312×64` at `64×1312+1016+608`; explicit `horizontal_stretch=1` restores `1920×64` (`4,372,808 kB/s`). Cycle `preset 4 → 2 → 4` settles cleanly; no `dmesg` DRM errors. With the placeholder dropped and no preset 2 patch, preset 2 is `1920×64` at `4,372,808 kB/s` (final branch validation).
- **Visual check:** `probe/screenshot-preset4-352x512.png` (Time, GPU, CPU, CPU Cores bars, VRAM, RAM, network, BATT, UPSCALER, GAMESCOPE, Frametime min/max graph, Display Hz) for the kept WS3 patch; `probe/screenshot-preset2-1312x64.png` belongs to the discarded prototype.
- **RPM verification (final branch):** all 12 MangoHud patches (`0001`..`0012`) apply cleanly (`git am` and the RPM's `patch --fuzz=0`) to MangoHud v0.8.4; `packages/build-local.sh mangohud` on `odin3` produced `mangohud-0.8.4-1.fc44.armada.aarch64.rpm` (1,935,928 bytes, sha256 `961dfbed4d6d7e02a6b53d15cd2abcef1652a9879c2e6d6a258b3e8c16405b50`, rc 0). Runtime check on `odin3`: extracted RPM `mangoapp` launched by Game Mode with `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1`; all five preset configs produced the expected planes/clocks, `mangoapp` stayed alive, no DRM/dmesg errors beyond the benign `dpu_crtc_get_intf_mode` warning. Armada changes are commits `858324c` + `8a7aeb5` on `h2-overlay-bandwidth`, force-pushed to `geeksville/armada`; PR #1150 updated; copies (patch, spec, `PATCHES.md`, session diff, rebuilt RPM) are under `artifacts/h2-armada-changes/`.
- **Steam/QAM overlay buttons:** open/close with the physical Steam button was tested interactively on `odin3` by the human (no caveat remains).
- **Not addressed here:** item 3 (`mangoapp` per-frame redraw CPU / extra DRM flips) remains unchanged.
