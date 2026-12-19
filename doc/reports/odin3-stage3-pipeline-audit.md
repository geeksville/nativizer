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
- **Preset 4 dual-LM split:** `352×768` rotates to `768×352+312+0`, crossing `x=540` (the dual `540×1920` layer-mixer boundary), bumping DPU `core_clk_rate` from **269 → 417 MHz (+55%)** and `bw_ctl` +18.3% (`4,373 → 5,174 MB/s`). Keeping preset 4 height `≤540 px` (e.g., `≤512 px` → `x ≥ 568`) keeps it inside mixer 1 at 269 MHz.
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
| **2** | `armada-os/armada` (`gamescope`) | Coalesce `mangoapp`-only commits onto the next game commit when the game is actively presenting (>30 FPS) | Recovers **+1.5 to +3.0 FPS** uncapped with overlay on; eliminates `+12–16` extra DRM commits/s; fixes `stats.pipe` FPS inflation |
| **3** | `armada-os/armada` (`mangohud`) | Dirty-check / throttle `mangoapp` GLX redraws (2–4 Hz on text presets 1–3; 10–15 Hz on preset 4 graph) + fix 79-socket FD leak + fix `nis_steam_sharpness` warning | Cuts **`~80 ms/s` CPU** across `mangoapp`/`Xwayland`/`gamescope`; cuts `mangoapp` GPU `<0.2 ms/s`; fixes FD leak |
| **4** | `armada-os/armada` (`gamescope`) | Unconditionally drop the static transparent `1920×1080` Steam-overlay placeholder (`0x2400035`) when Steam overlay is hidden (extending patch `0042`) | **−50% DPU memory bandwidth** (`4,373 → 2,186 MB/s`) in *every* game, overlay on or off |
| **5** | `armada-os/armada` (`mangohud`) | Keep preset 4 vertical height `≤540 px` (avoids `x=540` dual-LM split) and shrink preset 2 width to text bounds (instead of `1920×64`) | Drops preset 4 DPU clock **`417 → 269 MHz` (−35%)**; cuts preset 2 `bw_ctl` by **~1.5–2.0 GB/s** |
| **6** | `armada-os/armada` (OS packaging / `gamescope`) | Grant `cap_sys_nice` to `/usr/bin/gamescope` and investigate the `18–23 ms/s` forced-composition GPU bubble | Recovers ~1–1.5 FPS whenever scaling / FSR / Steam overlay requires GPU composition |
