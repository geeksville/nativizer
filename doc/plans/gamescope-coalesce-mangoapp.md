# Implementation Plan: Coalesce `mangoapp`-Only Commits onto the Next Game Commit in Gamescope

**Status:** **SHELVED (2026-12-19)** — implemented and validated (Armada `0048`, OGC `28c60c7`), but the upstream PRs are **not being submitted**. After the Machlator Stage 4 presentation fixes (4 swapchain images), the remaining gain is ≤0.3 FPS (the residual ~1 FPS overlay cost is `mangoapp`'s per-frame redraw, item 3 in `doc/reports/odin3-stage3-pipeline-audit.md` §4). The branches stay parked on `geeksville/armada:coalesce-external-overlay` and `geeksville/gamescope:coalesce-external-overlay`; patches are kept in `artifacts/gamescope-coalesce-patches/`. Retained as a historical record and as the reference if we ever revisit the `stats.pipe` FPS over-reporting bug or `mangoapp` throttling.

**Date:** 2026-12-19
**Author / Evidence Source:** Stage 3 & Stage 4 Odin 3 Valheim (`892970`) pipeline audits (`doc/reports/odin3-stage3-pipeline-audit.md` §1–§5; raw data `artifacts/mangohud-overhead/stage3-valheim/` and `stage4-valheim/`)
**Target Upstream & Packaging Repos:**
- **Armada OS packaging PR (primary):** `armada-os/armada` → `packages/gamescope/patches/0048-steamcompmgr-coalesce-external-overlay-repaints.patch` (+ `packages/gamescope/PATCHES.md` + optional `%check` `%meson_test` addition in `packages/gamescope/build.sh`)
- **Upstream Gamescope PR (follow-up):** `OpenGamingCollective/gamescope` (the base pinned by Armada via `terrapkg/packages` `TERRA_COMMIT=96445611095dc1ac9aadf5eb520eb0bcbf7fec5c`, tag `3.17.0-ogc1` / commit `4246b87f49d6`) and/or `ValveSoftware/gamescope`
**Build & On-Device Testing Workflow:** Build inside a Fedora 44 arm64 podman container on `armada@odin3` (follow `.clinerules/skills/target-container-build/SKILL.md`), test non-destructively via `~/.config/gamescope-session-plus/sessions.d/steam` (`GAMESCOPE_BIN=...`) — **never overwrite `/usr/bin/gamescope`**.

---

## 0. Problem Statement & Ground-Truth Evidence

### What happens today on Odin 3 (`Armada 20261218.f5af3ab`)

When `mangoapp` is visible (any preset `1..4`) over an actively rendering game on a non-VRR fixed-refresh panel (`120 Hz` on Odin 3 with `GAMESCOPE_DISABLE_ASYNC_FLIPS=1` and `msm` KMS synchronous atomic commits):

1. Game presents frame `N` → `page_flip_handler` (`src/Backends/DRMBackend.cpp:925`) calls `mangoapp_output_update()` → SysV IPC sends the frame timing to `mangoapp` → `mangoapp` wakes up, renders an ImGui GLX frame, and calls `SwapBuffers` **a few milliseconds later** (between game frames `N` and `N+1`).
2. `mangoapp`'s buffer arrives in Gamescope's `steamcompmgr` thread and finishes its fence in `handle_done_commit()` (`src/steamcompmgr.cpp:8044-8048`):
   ```cpp
   // HACK: If VRR is active, prevent external overlays, i.e. mangoapp, from repainting the base plane
   if ( ( w == pFocus->externalOverlayWindow && w->opacity != TRANSLUCENT ) &&
        ( GetBackend()->GetCurrentConnector() && !GetBackend()->GetCurrentConnector()->IsVRRActive() ) )
   {
       hasRepaintNonBasePlane = true;
   }
   ```
3. On the very next 120 Hz vblank (`8.33 ms` later) — even when the game has **not** produced frame `N+1` yet — `FlipType::Normal` (`src/steamcompmgr.cpp:10854-10858`) unconditionally paints and submits a **standalone DRM atomic commit** solely to update `mangoapp`:
   ```cpp
   case FlipType::Normal:
   {
       bShouldPaint = vblank && ( hasRepaint || hasRepaintNonBasePlane || hasCursorRepaint || bForceSyncFlip );
       break;
   }
   ```
4. Inside `CDRMBackend::Commit()` (`src/Backends/DRMBackend.cpp:4924,5006`), `drmModeAtomicCommit()` submits a vblank-locked flip and **blocks `steamcompmgr` on `drm->uPendingFlipCount.wait()` until that vblank completes** (`page_flip_handler`).

### Measured cost on Odin 3 (Valheim `892970`, 100% GPU @ 1100 MHz, 120 Hz)

- **Stage 3 (3 swapchain images, `machlator-dev 7bcae60`):**
  - `A0-off` vs `A4-p4` ABBA: `75.56 → 74.02 FPS` (**−1.54 FPS / −2.04%**), extra DRM flips **`+10.6 to +15.8 / s`**.
  - `B0-off` vs `B4-p4` ABBA: `78.71 → 75.66 FPS` (**−3.05 FPS / −3.87%**), extra DRM flips **`+15.7 / s`**.
  - `A3-p3` (`1.24 ms/s` `mangoapp` GPU, `+15.15` extra flips/s) vs `A5-sigstop` (`0` extra flips/s): `75.96` vs `78.41 FPS` (**−2.45 FPS**) at **identical** Valheim `began/s` (`88.4` vs `88.6`) and **identical** `11.28 ms/began` GPU shader cost.
- **Stage 4 (after Machlator `0014`–`0016`, 4 swapchain images, `machlator-dev d5088dd`):**
  - `A0-off` ABBA mean **87.02 FPS** (flips/s `87.09`) vs `A4-p4` ABBA mean **85.94 FPS** (flips/s `93.39`, **+6.30 extra standalone flips/s**).
  - Remaining overlay penalty is **−1.08 FPS (−1.25%)** even with 4 swapchain images, `gamescope` GPU = `0.00 ms/s`, and `mangoapp` GPU = `2.26 ms/s` (only `0.23%` of GPU!).
- **Capped 60 FPS on 120 Hz panel (Stage 1):**
  - `V0-off` = `59.92 flips/s` vs `V4-p4` = `69.36 flips/s` (**+9.44 extra flips/s, +15.8%**).

---

## 1. Exact Design & Code-Level Semantics

### 1.1 Existing Precedent in `steamcompmgr.cpp` (Match Upstream Style)

`OpenGamingCollective/gamescope` (`3.17.0-ogc1`) already implements this exact coalescing pattern for cursor repaints under VRR:
- ConVar (`src/steamcompmgr.cpp:304`):
  ```cpp
  gamescope::ConVar<int> cv_adaptive_sync_cursor_min_fps(
      "adaptive_sync_cursor_min_fps", 30,
      "Content frame rate at or above which cursor repaints coalesce with content frames when adaptive sync is on. 0 = repaint the cursor immediately." );
  ```
- Timestamp (`src/steamcompmgr.cpp:10754` & `10949-10950`):
  ```cpp
  static uint64_t s_ulLastContentPaintTime = 0;
  ...
  if ( bPainted ) {
      if ( hasRepaint )
          s_ulLastContentPaintTime = get_time_in_nanos();
  ```
- Decision (`src/steamcompmgr.cpp:10874-10881`):
  ```cpp
  // Content at or above adaptive_sync_cursor_min_fps carries the cursor with its own frames.
  if ( !bShouldPaint && hasCursorRepaint && bVRRCanFlip ) {
      const int nCursorMinFPS = cv_adaptive_sync_cursor_min_fps;
      if ( nCursorMinFPS <= 0 ||
           get_time_in_nanos() - s_ulLastContentPaintTime >= 1'000'000'000ul / uint64_t( nCursorMinFPS ) ) {
          bShouldPaint = true;
      }
  }
  ```

### 1.2 Separate `hasRepaintExternalOverlay` from `hasRepaintNonBasePlane`

**Do NOT coalesce `hasRepaintNonBasePlane` wholesale.** Every other producer of `hasRepaintNonBasePlane` in `src/steamcompmgr.cpp` must continue to paint immediately:

| Line | Producer | Must paint immediately? |
| --- | --- | --- |
| `5299` | `decorationWindows` / `overrideUnderlayWindows` changed | **YES** (UI window change) |
| `6921` | Steam `overlayWindow` / `notificationWindow` opacity changed | **YES** (Steam QAM / toast opening/closing) |
| `8029` | `overlayWindow` (`STEAM_OVERLAY`, Steam QAM / Big Picture overlay) committed | **YES** — Steam QAM must stay snappy at 120 Hz over an active game |
| `8034` | `notificationWindow` committed | **YES** — toasts animate smoothly |
| `8047` | **`externalOverlayWindow` (`GAMESCOPE_EXTERNAL_OVERLAY`, i.e. `mangoapp`) committed** | **NO — COALESCE when game is actively presenting** |
| `8065` | `overrideWindow` / `overrideUnderlayWindows` / `decorationWindows` committed | **YES** (dropdowns, popups, IME, Xalia) |

Introduce a dedicated boolean flag right next to `hasRepaintNonBasePlane` (`src/steamcompmgr.cpp:1119`):
```cpp
bool hasRepaintExternalOverlay = false;
```
And a new ConVar near `cv_adaptive_sync_cursor_min_fps` (`src/steamcompmgr.cpp:304`) with an optional env override or standard ConVar plumbing:
```cpp
gamescope::ConVar<int> cv_external_overlay_coalesce_min_fps(
    "external_overlay_coalesce_min_fps", 30,
    "Content frame rate above which external overlay (mangoapp) repaints coalesce with content frames. 0 = repaint immediately." );
```
*(Wait — see §1.3 item 2 regarding 30.0 FPS capped games vs `> 30 FPS` jitter: adding `ulRefreshCycle / 2` slack or documenting default `30` vs `25` cleanly resolves boundary jitter.)*

And in `handle_done_commit()` (`src/steamcompmgr.cpp:8044-8048`):
```cpp
if ( ( w == pFocus->externalOverlayWindow && w->opacity != TRANSLUCENT ) &&
     ( GetBackend()->GetCurrentConnector() && !GetBackend()->GetCurrentConnector()->IsVRRActive() ) )
{
    hasRepaintExternalOverlay = true;
}
```
*(Note: Keep the existing `!IsVRRActive()` guard untouched so VRR behavior does not regress — or evaluate whether VRR should also be able to flush `hasRepaintExternalOverlay` when content stops! Under VRR today, `externalOverlayWindow` never sets `hasRepaintNonBasePlane` at all, so a paused game under VRR never updates `mangoapp`; keeping `!IsVRRActive()` preserves exact VRR behavior, while letting a clean helper handle `FlipType::Normal` and `FlipType::Async` first.)*

  - `stats.pipe` FPS (`paint_all()` `frameCounter` at `src/steamcompmgr.cpp:3145-3151`) inflates from `60.0` to `65–73` (and `86` → `93` uncapped) because `paint_all()` counts `mangoapp`-only repaints as frames!
- **Secondary benefit on SM8250 / partial-composite handhelds (Retroid Pocket 5, etc.):**

### 1.3 Pure Decision Helper (Unit-Testable with Catch2!)

Armada's Gamescope patches consistently extract small pure functions into headers (e.g., `src/focus_placement.h`, `src/Backends/DRMComposition.h`, `src/Utils/VBlankSchedule.h`) and add Catch2 unit tests in `tests/`. Follow that exact convention!

Create a small header, e.g. `src/Utils/OverlayCoalesce.h` (or add a clean inline helper in `src/Utils/VBlankSchedule.h` — a dedicated `src/Utils/OverlayCoalesce.h` is completely zero-conflict with upstream rebases!):

```cpp
#pragma once

#include <cstdint>

namespace gamescope
{
    // Decide whether a pending external-overlay-only (mangoapp) repaint should
    // trigger a standalone frame on this vblank, or stay deferred to coalesce
    // onto the next content frame.
    //
    // Returns true when the overlay should paint on its own:
    //   - nCoalesceMinFPS <= 0 (coalescing disabled)
    //   - ulLastContentPaintNs == 0 (no content frame painted yet)
    //   - ulNowNs < ulLastContentPaintNs (clock anomaly / defensive)
    //   - time since last content paint >= (1e9 / nCoalesceMinFPS) + ulHalfRefreshGrace
    inline bool ShouldFlushExternalOverlay(
        uint64_t ulNowNs,
        uint64_t ulLastContentPaintNs,
        int nCoalesceMinFPS,
        uint64_t ulRefreshCycleNs = 0 )
    {
        if ( nCoalesceMinFPS <= 0 || ulLastContentPaintNs == 0 || ulNowNs < ulLastContentPaintNs )
            return true;

        // Adding half a refresh cycle prevents 30.0 FPS capped games from oscillating
        // across the exact 33.333 ms boundary due to vblank wakeup jitter, while
        // still flushing sub-threshold / paused / stalled games promptly.
        const uint64_t ulThresholdNs = ( 1'000'000'000ul / uint64_t( nCoalesceMinFPS ) ) + ( ulRefreshCycleNs / 2 );
        return ( ulNowNs - ulLastContentPaintNs ) >= ulThresholdNs;
    }
}
```

### 1.4 Paint-Loop Wiring (`src/steamcompmgr.cpp:10850-10960`)

1. **In `FlipType::Normal` (`src/steamcompmgr.cpp:10854-10858`):**
   ```cpp
   case FlipType::Normal:
   {
       const bool bFlushExternalOverlay = hasRepaintExternalOverlay &&
           gamescope::ShouldFlushExternalOverlay(
               ulNow, s_ulLastContentPaintTime,
               cv_external_overlay_coalesce_min_fps,
               g_SteamCompMgrAppRefreshCycle );
       bShouldPaint = vblank && ( hasRepaint || hasRepaintNonBasePlane || bFlushExternalOverlay || hasCursorRepaint || bForceSyncFlip );
       break;
   }
   ```
   *(Note: `ulNow` is already captured at line `10557` in the same loop iteration, or call `get_time_in_nanos()` at the `switch` site so `ulNow >= s_ulLastContentPaintTime` is guaranteed even across long loop passes.)*
2. **In `FlipType::Async` (`src/steamcompmgr.cpp:10860-10868`):**
   - Look at `src/steamcompmgr.cpp:10839`: `if ( bHasOverlay ) eFlipType = FlipType::Normal;` already forces `Normal` whenever `externalOverlayWindow` has non-zero opacity! Still, for completeness if `FlipType::Async` is ever reached with `hasRepaintExternalOverlay`, handle it identically:
     ```cpp
     if ( vblank && !bShouldPaint && ( hasRepaintNonBasePlane ||
          ( hasRepaintExternalOverlay && gamescope::ShouldFlushExternalOverlay(
              ulNow, s_ulLastContentPaintTime,
              cv_external_overlay_coalesce_min_fps,
              g_SteamCompMgrAppRefreshCycle ) ) ) )
         nIgnoredOverlayRepaints++;
     ```
3. **In `FlipType::VRR` (`src/steamcompmgr.cpp:10885-10891`):**
   - `bRepeatFrame = !hasCursorRepaint && !hasRepaintNonBasePlane && !hasRepaintExternalOverlay;` (keeps Steam UI idle hold honest if `hasRepaintExternalOverlay` is ever set).
4. **Clearing state after `bPainted` (`src/steamcompmgr.cpp:10945-10960`):**
   ```cpp
   if ( bPainted )
   {
       GetBackend()->OnEndFrame();

       if ( hasRepaint )
           s_ulLastContentPaintTime = get_time_in_nanos();

       hasRepaint = false;
       hasRepaintNonBasePlane = false;
       hasRepaintExternalOverlay = false;
       hasCursorRepaint = false;
       nIgnoredOverlayRepaints = 0;
   ```
   **CRITICAL:** When `bShouldPaint` is `false` (deferred!), `bPainted` is `false`, so **`hasRepaintExternalOverlay` stays `true`**! On subsequent vblanks:
   - If the game produces a frame (`hasRepaint = true`), `paint_all()` runs once with BOTH the new game frame and the latest `mangoapp` buffer, then clears both `hasRepaint` and `hasRepaintExternalOverlay`.
   - If the game stalls/pauses/drops below `min_fps`, `ShouldFlushExternalOverlay()` turns `true` on the next vblank after the threshold elapses, `paint_all()` runs once to flush `mangoapp`, clears `hasRepaintExternalOverlay`, and does **not** touch `s_ulLastContentPaintTime`.
5. **Check the `bPendingPartialOverlay` + `force_repaint()` interaction (Armada patch `0047`, `DRMBackend.cpp:5672`):**
   - On SM8750 (Odin 3), `mangoapp` scans out directly on VIG `sspp_1` (so `m_PendingPartialOverlay` is never used).
   - On SM8250 (Retroid Pocket 5, offline rotator), Armada patch `0047` composites overlays asynchronously into `m_PendingPartialOverlay` and calls `force_repaint()` (`g_bForceRepaint = true`), which sets `bForceSyncFlip = true` on the next vblank.
   - Because coalescing prevents standalone `mangoapp` commits from entering `paint_all()` between game frames in the first place, SM8250 also avoids unnecessary partial-overlay composites between game frames! And when a game frame *does* carry a new `mangoapp` commit on SM8250, `0047`'s existing `force_repaint()` still works unchanged (no broken state machine).
   - **Bonus check for SM8250:** When `m_PendingPartialOverlay` finishes while a game is actively presenting (>30 FPS), `0047`'s `force_repaint()` currently forces a standalone flip just to swap in the finished partial overlay image. Keep `0047` untouched in this first patch (minimize blast radius and stay cleanly orthogonal); note it as an optional follow-up if SM8250 testing shows extra commits.

  - Eliminating standalone `mangoapp`-only `paint_all()` passes avoids extra partial-overlay composite + `force_repaint()` cycles (Armada patches `0041`/`0045`/`0047`) between game frames.


### 1.5 Edge Cases & Invariants Checklist (Verify Every One)

| # | Scenario | Expected Behavior | Why It Works (Verify in Code) |
| --- | --- | --- | --- |
| 1 | **Game presenting at 40–120 FPS (uncapped or capped)** | **0 extra standalone `mangoapp` DRM commits** (`flips/s == game FPS`); `mangoapp` updates cleanly on every game frame | `now - s_ulLastContentPaintTime < 33.3 ms + 4.17 ms` on intermediate vblanks; next game frame sets `hasRepaint = true`, calling `paint_all()` with latest `externalOverlay` commit |
| 2 | **Game capped at 30.0 FPS (60 Hz or 120 Hz panel)** | **0 extra standalone `mangoapp` commits** (no jitter oscillation at `33.33 ms`) | `ulRefreshCycleNs / 2` grace (`+4.17 ms` at 120 Hz, `+8.33 ms` at 60 Hz) absorbs 30 FPS vblank jitter; a genuinely late frame (`>37.5 ms` / `>41.7 ms`) flushes |
| 3 | **Game at 15–20 FPS or frozen/loading (0 FPS)** | `mangoapp` still updates at `~25–30 Hz` (or immediately on commit when idle) — HUD never freezes | `ulNow - s_ulLastContentPaintTime >= ulThresholdNs` becomes `true`; `bShouldPaint = true`; `s_ulLastContentPaintTime` is NOT updated when `hasRepaint == false` |
| 4 | **Toggling MangoHud `off ↔ preset 1..4` (show/hide/resize)** | Immediate update on next vblank (no 33 ms lag) | `handle_property_notify` (`opacityAtom`, line 6925) and `configure_win`/`map_win`/`unmap_win` (`MakeFocusDirty()`, line 10735) set **`hasRepaint = true`** |
| 5 | **Opening Steam QAM (`STEAM_OVERLAY`) or Steam Toast (`notificationWindow`)** | Immediate 120 Hz animation (never coalesced) | Sets `hasRepaintNonBasePlane = true`, NOT `hasRepaintExternalOverlay` |
| 6 | **`mangoapp` buffer release / Xwayland swapchain stall** | `mangoapp` never deadlocks waiting for `wl_surface::frame` or buffer release | `steamcompmgr_latch_frame_done` + `steamcompmgr_flush_frame_done` run on every `vblank` independent of `bShouldPaint` (`lines 10588–10625`); `handle_done_commit()` erases superseded commits from `w->commit_queue` (`line 8082`). Still verify on-device that `mangoapp` never stalls |
| 7 | **`stats.pipe` FPS accuracy** | `stats.pipe` `fps=` matches real game FPS (no longer inflated by `+6` to `+16` extra `mangoapp` flips/s) | `paint_all()` (`frameCounter`, line 3145) is only entered on real content frames while coalescing |
| 8 | **Multi-virtual-connector / SteamVR / PipeWire** | Matches existing `hasRepaintNonBasePlane` / `s_ulLastContentPaintTime` scoping (single-output on handhelds) | Same loop-level scoping as `hasRepaintNonBasePlane` and `s_ulLastContentPaintTime` |
| 9 | **Runtime A/B toggle (control arm for benchmarking)** | Setting `external_overlay_coalesce_min_fps = 0` restores exact pre-patch behavior | Check `src/convar.cpp` for how ConVars are set at runtime (`gamescopectl` / Lua / env); optionally allow `GAMESCOPE_EXTERNAL_OVERLAY_COALESCE_MIN_FPS` as initial value or test via ConVar |

### 1.6 Sanity Check on Spurious `hasRepaint = true` from `mangoapp`

During on-device testing, verify that `mangoapp` does **not** inadvertently trigger `hasRepaint = true` on every frame:
- `handle_property_notify()` (`opacityAtom`, line 6925) only fires on show/hide (not per-frame).
- `configure_win()` (`MakeFocusDirty()` → `hasRepaint = true`, line 6212) only fires when `mangoapp` calls `XMoveResizeWindow` — Armada's MangoHud patch `0011` only resizes when the HUD grows past its 32 px grid or stays smaller for >1.0 s.
- If `flips/s` on Valheim Preset 4 does **not** drop all the way down to `logFPS` (`~87.0 flips/s`), add a temporary one-line debug counter/log in `steamcompmgr.cpp` printing which flag (`hasRepaint`, `hasRepaintNonBasePlane`, `bFlushExternalOverlay`, `hasCursorRepaint`, `bForceSyncFlip`) caused a paint when the base plane `ulBasePlaneCommitID` did not change! That will immediately pinpoint any remaining spurious wake source.


---

## 2. Unit Tests (Catch2 / Meson)

Add `tests/test_overlay_coalesce.cpp` and register it in `tests/meson.build` (mirroring `test_focus_placement.cpp`, `test_drm_composition.cpp`, and `test_utils_vblank_schedule.cpp`):

1. **Coalescing disabled (`nCoalesceMinFPS <= 0`):** always returns `true` (`0` and `-1`).
2. **No prior content frame (`ulLastContentPaintNs == 0`):** returns `true` (never hides overlay before first frame).
3. **Active 60 FPS / 87 FPS content on 120 Hz (`ulRefreshCycleNs = 8'333'333`):**
   - `elapsed = 4 ms`, `8.33 ms`, `16.67 ms`, `33.33 ms` with `min_fps = 30` → returns `false` (coalesced).
4. **30.0 FPS capped content jitter tolerance (`ulRefreshCycleNs = 8'333'333` and `16'666'667`):**
   - At 120 Hz: `elapsed = 35 ms` (< `33.33 + 4.17 = 37.5 ms`) → `false`; `elapsed = 38 ms` → `true`.
   - At 60 Hz: `elapsed = 40 ms` (< `33.33 + 8.33 = 41.67 ms`) → `false`; `elapsed = 42 ms` → `true`.
5. **Low-FPS / stalled / idle content:**
   - `elapsed = 50 ms` (20 FPS) or `500 ms` (stalled) → returns `true` (overlay flushes promptly).
6. **Clock anomaly / unsigned underflow guard (`ulNowNs < ulLastContentPaintNs`):** returns `true` (never wraps or hangs).

Run unit tests inside the build container:
```bash
meson test -C build overlay_coalesce
```
And in `armada-os/armada` `packages/gamescope/build.sh`, check whether `%check` should also run `%meson_test overlay_coalesce` (currently line 71 runs `%meson_test auto_hdr`).

---

## 3. Non-Destructive On-Device Build & Test Workflow (`armada@odin3`)

Follow `.clinerules/skills/target-container-build/SKILL.md` strictly (no installs on host, `/usr` immutable, persistent tree under `$HOME` on `odin3`, never log to `/tmp`):

### 3.1 Prepare the Exact Armada Gamescope Source Tree on `odin3`

On `armada@odin3` (native aarch64 — fast builds, zero emulation):
1. Clone `https://github.com/armada-os/armada.git` (latest `main`) to `~/gs-build/armada` to get the exact current `packages/gamescope/TERRA.env` (`96445611...`), `packages/gamescope/patches/0001..0047`, and `packages/toolchain.env` (`BUILDER_IMAGE=registry.fedoraproject.org/fedora@sha256:0c607236...`, `ARMADA_MARCH="-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78"`).
2. Run a long-lived Fedora 44 podman container on `odin3` so `dnf builddep` is paid **once**, not per rebuild:
   ```bash
   podman run -d --name gs-dev -v /var/home/armada/gs-build:/w:Z \
     registry.fedoraproject.org/fedora@sha256:0c6072366ebf8ea1c8c0f3a118aad3e9a9247d3065d499e54d62968f69351966 \
     sleep infinity
   ```
3. Inside `gs-dev`, prepare the exact patched source tree (matching `packages/gamescope/build.sh` — `terrapkg/packages` at `TERRA_COMMIT` + `OpenGamingCollective/gamescope` tag `3.17.0-ogc1` + terra patches + Armada `0001..0047`), configured with `terra-gamescope.spec`'s exact meson flags:
   ```bash
   meson setup build --buildtype=release \
     --auto-features=enabled \
     -Dforce_fallback_for=vkroots,wlroots,libliftoff
   ```
4. Build **only** the binary + unit tests during iteration:
   ```bash
   ninja -C build src/gamescope tests/gamescope_tests
   meson test -C build overlay_coalesce
   ```
5. Stage the binary to `~/gs-test/gamescope-patched` (and keep an unpatched build `~/gs-test/gamescope-stock` or runtime ConVar `0` as the A/B control).

### 3.2 Safe Non-Destructive Swap via `GAMESCOPE_BIN` (Zero `/usr` Mutation)

Verified on `odin3` (`/usr/share/gamescope-session-plus/gamescope-session-plus:25-31,127-128`):
- `gamescope-session-plus` sources `~/.config/gamescope-session-plus/sessions.d/steam` and launches `$(get_gamescope_binary)`, which honors **`GAMESCOPE_BIN`**.
- Enable the test binary:
  ```bash
  mkdir -p ~/.config/gamescope-session-plus/sessions.d
  printf 'export GAMESCOPE_BIN=/var/home/armada/gs-test/gamescope-patched\n' \
    > ~/.config/gamescope-session-plus/sessions.d/steam
  ```
- **Ask the user before restarting `gamescope-session-plus@steam.service`!** (It restarts Steam Game Mode and closes any running game.)
  ```bash
  systemctl --user restart gamescope-session-plus@steam.service
  ```
- **Verify the patched binary actually loaded** before trusting any measurement:
  ```bash
  readlink -f /proc/$(pgrep -x gamescope-wl)/exe
  ```
  *(Must print `/var/home/armada/gs-test/gamescope-patched`, NOT `/usr/bin/gamescope`.)*
- **Instant revert to stock:**
  ```bash
  rm -f ~/.config/gamescope-session-plus/sessions.d/steam
  systemctl --user restart gamescope-session-plus@steam.service
  ```
- **Safety net:** `gamescope-session-plus` resets after 5 short failures (`/tmp/chimeraos-short-session-tracker`), and SSH remains completely unaffected even if gamescope fails to start.


---

## 4. Verification Matrix & Success Criteria

Ask the user to launch **Valheim (`892970`)** under `machlator-dev` into the same static demanding scene (remember: **never launch a game without asking the user first**, and stick to Valheim for this stage).

### 4.1 Primary Quantitative Benchmark (Valheim, 120 Hz)

Run `tools/scratch/overlay_stage3_collect.py` (saving to git-ignored `artifacts/mangohud-overhead/stage4-gamescope-coalesce/`):
- **Uncapped ABBA (`GAMESCOPE_FPS_LIMIT=0`, GPU 100% @ 1100 MHz):** `A0-off`, `A4-p4`, `A4-p4-b`, `A0-off-b`, `A5-sigstop`
- **Capped 60 FPS ABBA (`GAMESCOPE_FPS_LIMIT=60`):** `B0-off`, `B4-p4`, `B4-p4-b`, `B0-off-b`
- **Forced-composition cross-check (`A6-forcecomp`, `A6b-forcecomp-p4`):** confirms standalone overlay commits disappear under GPU composition too (and `gamescope` GPU ms/s stays flat or drops).

**Concrete Pass Criteria (compare against Stage 4 baseline in `doc/reports/odin3-stage3-pipeline-audit.md` §5.2):**

| Metric | Stage 4 Baseline (`gamescope` stock) | Target After Patch (`0048`) |
| --- | --- | --- |
| Extra standalone flips/s (`flips/s − logFPS`) at uncapped `A4-p4` | **+6.30 to +7.66 flips/s** (`93.4` vs `85.9 FPS`) | **`≈ 0.0` (±0.3 flips/s)** (`flips/s ≈ logFPS`) |
| Extra standalone flips/s at capped 60 FPS `B4-p4` | **+9.44 flips/s** (`69.4` vs `59.9 FPS`, Stage 1) | **`≈ 0.0` (±0.3 flips/s)** (`60.0 flips/s`) |
| Uncapped `A4-p4` vs `A0-off` ABBA FPS delta | **−1.08 FPS (−1.25%)** (Stage 3: −1.54 to −3.05 FPS) | **≤ −0.35 FPS (≤ −0.4%)** — only `mangoapp`'s ~2.2 ms/s (0.22%) GPU time remains |
| `stats.pipe` `fps=` with `preset=4` visible | Inflated (`~93` uncapped, `~65–73` at 60 FPS) | **Matches `logFPS` / real game FPS** |
| `gamescope` CPU delta (`A4-p4` − `A0-off`) | `+12.6 ms/s` (`48.6 → 61.2 ms/s`) | Reduced (fewer `paint_all()` + DRM atomic commits) |
| `CVDisplayLink` skipped ticks / dropped frames | `2.6–2.9%` dropped at `A4-p4` vs `1.7–2.2%` `A0-off` | Matches `A0-off` (`~1.7–2.2%`) |

### 4.2 Interactive & Edge-Case Verification (Manual + Scripted)

1. **Live FPS cap sweep (`GAMESCOPE_FPS_LIMIT` = `60 → 40 → 30 → 20 → 0 → 60`):**
   - At `60`, `40`, and `30` FPS: `flips/s ≈ logFPS` (~0 extra standalone commits), `mangoapp` HUD numbers & frametime graph update smoothly on screen.
   - At `20` FPS (below threshold): `mangoapp` still updates smoothly (flushes via threshold, never freezes).
2. **Static / Paused / Steam Big Picture UI:**
   - Pause Valheim or return to Steam Big Picture UI (0–5 FPS static): confirm `mangoapp` HUD still updates (clock/temps/battery/FPS drop to idle) with no freeze.
3. **Show / Hide / Preset Switching (`no_display` ↔ `preset=1..4`):**
   - Toggling overlay on/off or changing presets responds immediately (next vblank, no stuck stale overlay).
4. **Steam QAM & Notifications (`STEAM_OVERLAY` / `notificationWindow`):**
   - Press the QAM / Steam button while Valheim is running at 60–87 FPS: confirm Steam QAM slides in smoothly at full 120 Hz (NOT throttled by `externalOverlay` coalescing!).
5. **Control check (`external_overlay_coalesce_min_fps = 0`):**
   - Confirm disabling the ConVar immediately restores the `+6` to `+15` extra standalone flips/s, proving our patch is the causal variable.

---

## 5. Packaging & Upstream PR Preparation — **SHELVED, not executed**

*(The patch files and fork branches listed below exist as parked artifacts; no PRs were opened.)*

### 5.1 Armada OS Packaging PR (`armada-os/armada`)

1. **Generate the clean patch** against Armada's exact Gamescope base (`3.17.0-ogc1` + terra patches + Armada `0001..0047`), authored as `Kevin Hester <kevinh@geeksville.com>`:
   - Filename: `packages/gamescope/patches/0048-steamcompmgr-coalesce-external-overlay-repaints.patch`
   - Commit message follows Armada's style (see commit `e73133f` / `0041`–`0047`): clear problem statement, mechanism, edge-case handling (30 FPS grace, Steam QAM unaffected, idle/low-FPS fallback, ConVar escape hatch), and **exact before/after Odin 3 ABBA numbers** (FPS, flips/s, `stats.pipe`, `gamescope` CPU, `drm-fdinfo` GPU ms/s).
2. **Update `packages/gamescope/PATCHES.md`** (append `0048` with `source: armada`, matching the exact bullet format in `PATCHES.md`).
3. **Optionally update `packages/gamescope/build.sh` `%check`:** add `%meson_test overlay_coalesce` alongside `%meson_test auto_hdr` so CI runs the new Catch2 suite on every Gamescope rebuild!
4. **Verify full RPM build via Armada's own contract:**
   - Run `packages/build-local.sh gamescope` inside `~/gs-build/armada` on `odin3` (native aarch64) to prove the spec, patch application (`%autosetup -p1`), `%check` (`meson test`), and `anda build` produce a clean `terra-gamescope-*.aarch64.rpm` with zero fuzz/warnings.
5. **Fork / Branch / PR:**
   - Push branch (e.g. `fix/gamescope-coalesce-mangoapp`) to `geeksville/armada` and open PR against `armada-os/armada:main`.
   - Also check `OpenGamingCollective/gamescope` (`main` has moved past `3.17.0-ogc1`, e.g., `extraExternalOverlayWindows` landed in later commits — check `handle_done_commit()` on OGC `main`!) if submitting an upstream PR directly to `OpenGamingCollective/gamescope` as well.

### 5.2 Cleanup & Repo Hygiene

- Reclaim large build trees on `odin3` once verified (`podman rm -f gs-dev`, delete `~/gs-build` if no further Gamescope patches are queued; keep `~/gs-test/gamescope-patched` only if still needed, and restore `~/.config/gamescope-session-plus/sessions.d/steam` before handing the device back unless the user wants to keep running the test build).
- Update `doc/reports/odin3-stage3-pipeline-audit.md` (append Stage 4b validation table), `doc/plans/mangohud-overhead.md`, and `.clinerules/activeContext.md`.
- Run `tools/check-no-pii.sh` before committing anything in `nativizer`.
