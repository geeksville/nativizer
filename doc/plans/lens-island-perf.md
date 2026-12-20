# Plan: Len's Island (1335830) performance capture on Odin 3

**Date:** 2026-12-20
**Target:** Steam appid `1335830` ("Len's Island"), build `27405001`, installed in
`/run/media/armada/sd512/steamapps/common/Len's Island`.
**Runtime:** macOS arm64 depot (Unity 2021.3.45f2 Mono — `Len's Island.app`,
`UnityPlayer.dylib` + `libmonobdwgc-2.0.dylib`) running under the dev
Machlator compat tool (`machlator-dev`) on `odin3` (SM8750 / Adreno 830, Armada
OS, `armada-turnip` Mesa 27.0.0-devel). The startup SIGSEGV seen on 2026-12-17
is fixed upstream (`steam_bridge.cpp` copies the whole `ISteamClient` vtable;
see `mac-experiment/recon/05-lens-island-crash-2026-12-17.md`).

## Goal

Collect one complete `perf-capture` session on a busy game scene so a senior
analysis pass can identify optimization targets across the stack:

- the game / Unity 2021.3 Mono runtime under Machlator (draw calls, vertex load,
  shader cost, `ir3` occupancy/spills, per-pass GPU timings),
- the AIR → SPIR-V translator and `ir3`/Turnip driver (GPU profile, `GPU top`,
  `GPU rt`, driver shader stats, GMEM vs sysmem, LRZ disable reasons),
- Armada compositor / DPU and measurement sanity (gamescope GPU ms/s, overlay
  planes, `bw_ctl`, `core_clk_rate`, GPU frequency residency, thermal/power).

## Procedure (using the `perf-capture` harness)

1. **Resolve the app** (no launch):
   `python3 tools/perf_capture.py resolve --app "Len's Island"`
   (confirmed: appid `1335830`, build `27405001`).
2. **Start the session with GPU deep-dive logging:**
   `python3 tools/perf_capture.py start --app "Len's Island" --gpu-profile --turnip-trace --wait 20`
   - `--gpu-profile` adds `MACHLATOR_PERF_DIAG=1` temporarily to the app's entry
     in `/etc/armada/game-tweaks.json` (auto-restored on `stop`) so Machlator
     logs `GPU profile per frame`, `GPU top`, `GPU rt`, `ir3` driver stats and
     (on a second run) hot `IR3` assembly dumps.
   - `--turnip-trace` adds `TU_DEBUG=perf`, `MESA_GPU_TRACES=print`,
     `TU_GPU_TRACEPOINT=-all,render_pass`, `MESA_GPU_TRACEFILE=...` so the
     snapshot collects Turnip `u_trace` per-pass GMEM/sysmem + LRZ reasons.
   - The logger records 1 Hz `samples.ndjson` for the whole session.
3. **Wait for the boot screen (do not send input):**
   Scripted `A` presses at 1/s are unreliable (they can land on the wrong
   screen — e.g. open the Steam overlay, `GAMESCOPE_FOCUSED_APP=769`). Instead,
   leave the controller untouched and wait for the app's boot/loading screen,
   which already pegs the GPU (`game_gpu=1000 ms/s` at `1100 MHz`, ~15 FPS,
   `gamescope_gpu=0.00 ms/s`, `focus=1335830`). Poll `status` until that steady
   state is reached (about 50 s after launch).
4. **Capture a 30 s boot-screen snapshot:**
   `python3 tools/perf_capture.py snapshot --label boot --seconds 30`
   (context, DRM/DPU dump start/end, per-process samples, logs including
   Machlator run log and bounded `mesa_gpu_trace.txt`).
5. **Stop and pull artifacts:**
   `python3 tools/perf_capture.py stop --cleanup-remote`
   → `artifacts/perf-capture/<session>/report.md`, `summary.json`, raw samples,
   snapshots and logs (git-ignored). The game is left running; stop it from
   Steam afterwards.

## Data captured for analysis

- **`report.md` / `summary.json`**: FPS (`gamescope stats.pipe` + the automatic
  MangoHud-inflation caveat), DRM flips/s, game GPU ms/s (`drm-fdinfo`), per
  process/thread CPU, RSS, GPU frequency/residency, temperatures, battery/GPU
  power, DPU plane layout (`fmt/modifier/rot/sspp/allocated_by`), `core_clk_rate`,
  `bw_ctl`, interconnect votes.
- **Machlator GPU profile** (`--gpu-profile`): `Frame pacing 10s` (FPS, GPU busy
  ms/frame, cmdbufs, CPU stalls), `GPU profile per frame` (render passes /
  compute / other ms), `GPU top` rows (hot shaders/passes with draws/verts and
  ms/frame), `GPU rt` rows (render targets by first attachment), `ir3` driver
  stats (`mwpc`, `ru`, `hru`, `ic`, `pic`, `sc`/`lc` spills), `Barriers`,
  `LRZ stencil`, `Visibility results`, `Waits/passes`.
- **Turnip `u_trace`** (`--turnip-trace`): per-pass kind GMEM vs sysmem times,
  draw counts, UBWC status, LRZ disable reasons (`FS writes depth or has
  side-effects`, `stencil write based on depth test`, etc.).
- **Logs**: dmesg, journal (user/kernel), Steam console/perf/controller logs,
  Machlator logs (`--data <dir>/logs`), `process_table.tsv`, DRM debugfs dumps.
- **Stack**: Unity 2021.3.45f2 Mono under `machlator-dev`; `armada-turnip` is
  the active Turnip driver (`/etc/armada/game-tweaks.json`: `1335830`).

## Session result (2026-12-20)

**Captured session:** `20261220-210343-len-s-island`
(`artifacts/perf-capture/20261220-210343-len-s-island/`, 12 MB) — 104 logger
samples, one 30 s snapshot `20261220-210448-boot` (`--label boot`).
The app was left untouched after launch: no controller input, no menu
navigation. The boot screen itself pegs the GPU continuously, so this snapshot
is the hand-off dataset.

Two earlier sessions (`20261220-210028-len-s-island` and
`20261220-210317-len-s-island`) came from the scripted-A-press attempt and have
**no snapshots** (only logger samples); they were superseded because the A
presses landed on the wrong screen (`GAMESCOPE_FOCUSED_APP=769`). Their
artifact directories are still present locally but are not the deliverable.

### Boot-screen snapshot headline numbers (`20261220-210448-boot`, 30 s, 30 samples)

| Metric | Value |
| --- | --- |
| FPS (`gamescope stats.pipe`) | 16.7 (min 16.6, max 16.8); DRM flips/s 16.7 |
| Game GPU ms/s (`drm-fdinfo`) | 1000.8 (100.1% of wall) — GPU fully saturated |
| GPU frequency | 1100 MHz, 100% residency |
| Game CPU | 0.67 cores of 8; RSS 2127 MB |
| gamescope / mangoapp / Xwayland GPU | 0.00 / 0.23 / 0.00 ms/s |
| DPU | core clk 269.0 MHz, `bw_ctl` 6,559,212 kB/s, 3 UBWC planes |
| Temps | CPU 61.1 °C, GPU 66.1 °C |
| Machlator frame pacing (10 s) | 16.23 fps, 62 ms/frame, 3406 draws/frame, 45 render passes/frame, 59 attachments (load 17, clear 21, store 59), 652 cmdbufs, max submit→done 234.6 ms, CPU stalls `waitUntilCompleted` 0 |

Hot GPU work (Machlator `GPU top`): `0x100004b3` 1920×1080 fmt=97
(`vs:88a5f3fcb0e2+fs:64f61234b801` / `vs:76e7be65a92a+fs:9c7c512fad7c`) =
31.37 ms/frame (52.0%), 943 draws; `0x100004b5` 1920×1080 fmt=50 = 9.78 ms
(16.2%), 740 draws; same RT load=2 n=4 = 5.68 ms (9.4%), 1000 draws / 2.5 M
verts; `0x100004bb` **8192×8192** fmt=124 (shadow map) = 4.93 ms (8.2%),
211 draws; `0x100004bc` 1920×1080 fmt=37 fullscreen pass = 2.30 ms (3.8%).

Turnip `u_trace` (2841 passes, 3833.7 ms; 2771.9 GMEM / 1061.8 sysmem):

- 2013.7 ms (63×, avg 31.96 ms, 60543 draws) — 1920×1080 att=2 depth, GMEM,
  LRZ on but write disabled: `Stencil may kill fragments`.
- 628.7 ms (63×, avg 9.98 ms, 47502 draws) — 1920×1080 att=2 depth, **sysmem**,
  `w_off=Depth write + blending`.
- 364.7 ms (63×, avg 5.79 ms, 64233 draws) — 1920×1080 att=5, GMEM.
- 316.7 ms (63×, avg 5.03 ms, 13560 draws) — **8192×8192** att=1 depth, GMEM.
- 147.1 ms (63×, avg 2.33 ms, 63 draws) — 1920×1080 att=1 depth=false, sysmem
  (present/blit, "too few draws").
- LRZ warnings in the same window: 489× `Disabling LRZ write … 'stencil write
  based on depth test' at draw 2`; 163× `… 'Stencil may kill fragments' at draw
  1`; 163× `… 'Depth write + blending' at draw 1`; 163× `Disabling LRZ because
  'Depth attachment isn't loaded or cleared' at draw 0`; 163× `'Depth write +
  ALWAYS/NOT_EQUAL' at draw 2`.
- `Waits/passes`: `dispatch_semaphore blocked 120377 x 532.5 ms/frame`;
  barriers 17/frame counted plus 90 render-pass begin/end dependencies.

Threads (CPU ms/s): MainThread 156.7, `UnityGfxDeviceW` 136.4, Job.Workers
0–6 ≈ 45–47 each, CVDisplayLink 21.3 (mostly in `futex_do_wait` /
`hrtimer_nanosleep`). Driver reported by Machlator: `turnip Mesa driver`,
Mesa 27.0.0-devel (`armada-turnip`), Adreno 830; OpenGL renderer is not used
(Metal→Vulkan path).

Logs show no new errors: dmesg only two `Tainted: [W]=WARN` lines; journal
"interesting" lines are repeated MangoHud `Unknown option 'nis_steam_sharpness'`
messages. Overlay planes at snapshot: game `1920x1080` XR24 UBWC rot 8; MangoHud
`1920x64` AR24 UBWC rot 8; full-screen `1920x1080` AR24 blank overlay layer
(allocated by `gamescope-xwm`).

## Deliverable

The hand-off dataset is
`artifacts/perf-capture/20261220-210343-len-s-island/` (`report.md`,
`summary.json`, `context.json`, `samples.ndjson`, `snapshots/20261220-210448-boot/`
with `context.json`, `dump_start.json`, `dump_end.json`, `samples.ndjson`,
`summary.json` and `logs/`), plus this plan recording how it was produced.

