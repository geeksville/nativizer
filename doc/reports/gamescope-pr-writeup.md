# Gamescope External-Overlay Coalescing - Technical Notes & Measurement Summary (SHELVED)

> **Status: SHELVED (2026-12-19).** The Gamescope and Armada PRs are **not being submitted**. After the Machlator Stage 4 presentation fixes (4 swapchain images), coalescing yields ≤0.3 FPS (the remaining ~1 FPS overlay cost is `mangoapp`'s per-frame redraw), so the upstream maintenance cost is not justified. The branches stay parked on `geeksville/gamescope:coalesce-external-overlay` (`28c60c7`) and `geeksville/armada:coalesce-external-overlay` (`3d69dad`); patches are kept in `artifacts/gamescope-coalesce-patches/`. This file is retained as a historical engineering record.
>
> **Note (`AGENTS.md` compliance):** Upstream `OpenGamingCollective/gamescope`'s `AGENTS.md` prohibits AI coding agents from writing PR descriptions or opening/commenting on upstream PRs — humans fill out `.github/pull_request_template.md` manually.

## 1. Environment & Reproducer Facts

- **Device:** AYN Odin 3 (Snapdragon 8 Elite / Adreno 830, 1080x1920@120 Hz internal DSI-1 panel, rotated right to 1920x1080, non-VRR)
- **OS:** Armada `20261218.f5af3ab` (Linux `7.2.6` aarch64)
- **GPU / Driver:** Adreno 830, Mesa Turnip `26.3.1` (`turnip Mesa driver`, Vulkan `1.4.363`), KMS `msm` DPU (`card1`)
- **Backend:** Gamescope DRM backend (`GAMESCOPE_DISABLE_ASYNC_FLIPS=1`; KMS `msm` also logs `Immediate flips are not supported by the KMS driver`)
- **Stock version:** `gamescope version 3.17.0-ogc1+ (gcc 16.2.1)`
- **Patched version:** `gamescope-patched version 3.17.0-ogc1-2-gd04c5c3+ (gcc 16.2.1)` (Armada package commit `3d69dad`; upstream OGC `ogc` commit `28c60c7` on `f981a8c`)
- **Launch command:**
  ```text
  gamescope --force-orientation right --custom-refresh-rates 60,120 \
    --hdr-itm-target-nits 650 --fake-output-mm 177x100 --touch-gestures \
    --prefer-output *,DSI-1 --xwayland-count 2 --default-touch-mode 4 \
    --hide-cursor-delay 3000 --fade-out-duration 200 --steam \
    -R $XDG_RUNTIME_DIR/gamescope.*/startup.socket \
    -T $XDG_RUNTIME_DIR/gamescope.*/stats.pipe
  ```
- **Reproducer:** Run any game under Gamescope DRM with `mangoapp` enabled (preset 4) on a non-VRR or `GAMESCOPE_DISABLE_ASYNC_FLIPS=1` display. Compare DRM `total_framecount` rate (`/sys/kernel/debug/dri/1/crtc-0/status`) and `stats.pipe` `fps=` against actual game present rate while toggling `gamescopectl external_overlay_coalesce_min_fps 0` vs `30`.
- **Upstream check:** Confirmed the same unconditional `hasRepaintNonBasePlane = true` path exists in upstream `OpenGamingCollective/gamescope` (`ogc` `f981a8c`) and `ValveSoftware/gamescope` (`master` `f4e3e13c`) without distro or fork patches.

## 2. Rationale (Turnip / Adreno / Odin 3 Pipeline)

1. **Direct scanout is already working (0.00 ms/s Gamescope GPU):**
   - Full-pipeline instrumentation (`doc/reports/odin3-stage3-pipeline-audit.md`) showed that on Odin 3 / Turnip (`msm` DPU), `gamescope` spends **0.00 ms/s** on GPU composition with `mangoapp` preset 4 active. Both the game plane (inline-rotated `AR24` UBWC on `VIG0`) and the `mangoapp` plane (`AR24` on `DMA0`) scan out directly through hardware DPU planes and LUTDMA color pipelines.
   - DRAM/LLC shader bandwidth is unaffected (`ms/began` unchanged within ±0.05%).
2. **Why `mangoapp` still disrupted pacing and commit rate:**
   - Because `msm` KMS on Odin 3 has no VRR and does not support immediate/async flips (`GAMESCOPE_DISABLE_ASYNC_FLIPS=1`), Gamescope runs `FlipType::Normal`.
   - `handle_done_commit()` previously set `hasRepaintNonBasePlane = true` on every `externalOverlayWindow` (`mangoapp`) commit, so `FlipType::Normal` scheduled a standalone DRM atomic commit on whichever 120 Hz vblank `mangoapp` finished on.
   - Those overlay-only commits interleaved with the game's 60-87 FPS commits on the 120 Hz vblank grid, adding **+7 to +14 extra DRM commits/s** (`+11 to +16/s` in earlier Stage 3 runs), extra vblank wakeups in `gamescope`, and `stats.pipe` FPS over-reporting (e.g. `83.5 FPS` reported while the game ran at `68.9 FPS`).
3. **Why coalescing (`external_overlay_coalesce_min_fps`) is the right fix:**
   - Gamescope already coalesces cursor repaints onto content frames above `adaptive_sync_cursor_min_fps` (default 30) under VRR.
   - Tracking external-overlay repaints separately (`hasRepaintExternalOverlay`) and deferring them to the next content frame via `ShouldFlushExternalOverlay()` while content is active at or above `external_overlay_coalesce_min_fps` (default 30; 0 disables):
     - Eliminates standalone `mangoapp` DRM commits when content is running (>= 30 FPS).
     - Adds half a refresh cycle of grace (`ulRefreshCycleNs / 2`) so 30.0 FPS capped games do not oscillate across the 33.333 ms boundary on vblank jitter.
     - Still flushes promptly when content is slow (e.g. 20 FPS), paused, or stalled, or before any content frame has painted.
     - Keeps interactive Steam overlays (`overlayWindow`), notifications (`notificationWindow`), and overlay show/hide opacity transitions (`opacityAtom` sets `hasRepaint = true`) immediate.


## 3. Measurements on Odin 3 (Valheim, 100% Turnip GPU at 1.1 GHz, 120 Hz DSI-1)

Raw datasets: `artifacts/mangohud-overhead/stage4-valheim/` (stock Gamescope) and `artifacts/mangohud-overhead/stage4-gamescope-coalesce/` (patched Gamescope).

### 3.1 Stock vs Patched across modes (13-case matrix)

| Case | Stock Extra Flips/s (`flips/s - logFPS`) | Patched `logFPS` | Patched `flips/s` | Patched Extra Flips/s | `gGPU ms/s` | `mGPU ms/s` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `A0-off` (uncapped, hidden) | +0.08 | 87.43 | 87.46 | +0.03 | 0.00 | 0.00 |
| `A4-p4` (uncapped, preset 4) | **+7.70** | 86.21 | 86.17 | **-0.04** | 0.00 | 2.36 |
| `A4-p4-b` (uncapped, preset 4) | **+7.20** | 86.24 | 86.21 | **-0.03** | 0.00 | 2.33 |
| `A4-p4-hdr0` (HDR off, preset 4) | **+5.88** | 87.90 | 87.91 | **+0.01** | 0.00 | 2.42 |
| `A6-forcecomp` (forced composite, off) | - | 83.13 | 83.08 | -0.05 | 27.09 | 0.00 |
| `A6b-forcecomp-p4` (forced composite, p4) | - | 82.76 | 82.78 | **+0.02** | 28.66 | 2.37 |
| `B0-off` (60 FPS cap, off) | - | 59.95 | 59.95 | +0.00 | 0.00 | 0.00 |
| `B4-p4` (60 FPS cap, preset 4) | - | 59.92 | 59.91 | **-0.01** | 0.00 | 2.24 |

### 3.2 Live A/B/A Control (`gamescopectl external_overlay_coalesce_min_fps`, preset 4, uncapped)

| Setting | Game `logFPS` | DRM `flips/s` | Extra flips/s | `stats.pipe` `fps=` |
| --- | ---: | ---: | ---: | ---: |
| `30` (patched default) | 69.18 | 69.07 | **-0.12** | 70.25 |
| `0` (stock behavior) | 68.92 | 83.05 | **+14.13** | 83.50 (+14.6 over-report) |
| `30` (restored) | 57.78 | 57.86 | **+0.08** | 59.71 |

### 3.3 Live FPS-Limit Sweep (`coalesce=30`, preset 4)

| Target FPS | Game `logFPS` | DRM `flips/s` | Extra flips/s | Behavior |
| ---: | ---: | ---: | ---: | --- |
| 60 | 58.06 | 57.90 | -0.16 | Coalesced |
| 40 | 39.89 | 39.94 | +0.05 | Coalesced |
| 30 | 30.02 | 30.14 | +0.12 | Coalesced (half-refresh grace avoids jitter) |
| 20 | 20.00 | 22.35 | **+2.35** | Below 30 FPS threshold -> flushes promptly |
| 0 (uncapped) | 65.29 | 65.31 | +0.02 | Coalesced |

### 3.4 Unit & Package Verification

- Unit test `tests/test_overlay_coalesce.cpp` (6 Catch2 test cases covering disabled, no prior content, active 60-87 FPS, 30.0 FPS half-refresh grace at 120 Hz and 60 Hz, 20 FPS/stalled flush, and clock wrap): `meson test overlay_coalesce` -> **1/1 OK (0.02 s)**.
- Full Armada RPM build (`./packages/build-local.sh gamescope` on Odin 3): `meson test auto_hdr overlay_coalesce` -> **2/2 OK**, produced `terra-gamescope-3.17.0^1-1.122000.fc44.armada.aarch64.rpm`.
- Remaining ~1 FPS delta between `A4-p4` and `A0-off` is now isolated to `mangoapp` itself rendering every frame (`mGPU 2.36 ms/s`, `mCPU +69 ms/s`, `xwCPU +18 ms/s`), which is a separate follow-up in `mangoapp`.

## 4. Branches & Artifacts (parked — do not open PRs)

- **OpenGamingCollective/gamescope fork branch:** `geeksville/gamescope:coalesce-external-overlay` (`28c60c7`) — parked
- **Armada fork branch:** `geeksville/armada:coalesce-external-overlay` (`3d69dad`) — parked
- **Patch files (local, git-ignored):**
  - `artifacts/gamescope-coalesce-patches/0048-steamcompmgr-coalesce-external-overlay-repaints-with.patch`
  - `artifacts/gamescope-coalesce-patches/ogc-0001-steamcompmgr-coalesce-external-overlay-repaints-with.patch`
