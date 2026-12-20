# PR draft: `feat(armada-turnip): add A8xx HYBRID autotune heuristic`

- **Branch:** `geeksville/armada:a8xx-hybrid-autotune` at `09e6fa15`, based on `armada-os/armada:main` at `89b95eb`; the working tree is the `armada/` submodule of this repo.
- **Changes:** new `packages/armada-turnip/patches/0034-tu-autotune-a8xx-hybrid-heuristic.patch` (118 insertions, 1 deletion in `tu_autotune.cc`) and one `PATCHES.md` entry (commit `09e6fa15`).
- **Status:** pushed to the fork; open the PR at https://github.com/geeksville/armada/pull/new/a8xx-hybrid-autotune against `armada-os/armada:main`.

---

## PR body

### Summary

Port [Gungnir's](https://github.com/portaps/Gungnir) (MIT-licensed) zero-overhead `HYBRID` autotune heuristic into `armada-turnip`'s
`tu_autotune.cc` and make it the default on Adreno A8xx (A6xx/A7xx keep
`BANDWIDTH`). On A8xx this avoids multi-tile GMEM passes replaying vertex shaders
per tile or running a serial hardware binning pass, eliminating a large
(15-40%) frame-time cliff on vertex-heavy multi-tile render passes while leaving
single-tile passes in GMEM.

Gungnir's reddit post [here](https://www.reddit.com/r/OdinHandheld/comments/1ylxp5p/ocarina_of_time_60_fps_odin_3_max/)
### Problem

On Adreno A8xx, Turnip leaves concurrent binning disabled by default. When a
render pass does not fit the 12 MB GMEM on A830 it is split into 2-14 tiles:

- 2 tiles: every vertex shader runs twice, with no binning pass.
- 3+ tiles: a serial hardware binning pass runs before tile 0.

Upstream's default `BANDWIDTH` autotuner models only pixel bandwidth
(`samples_passed` and attachment bytes/pixel) and is blind to vertex-shader
replay. It therefore selects GMEM for multi-tile LOAD+STORE and high-draw
passes, which can cost more to shade than the sysmem traffic it avoids.

Measured example (Len's Island, Unity 2021.3, 1920x1080 boot screen, A830 at
1100 MHz, 100% GPU): `RP#20` (`1920x1080`, `RGBA16F+D32S8`, `load=1`, 961 draws,
295k vertices, ~90% vertex-bound) runs in 3-tile GMEM under stock `BANDWIDTH` and
takes **31.96 ms/frame**; the same pass in SYSMEM takes **14.14 ms/frame**
(-17.8 ms, whole frame 61.6 -> 43.0 ms, 16.25 -> 23.26 FPS).

### Solution

`packages/armada-turnip/patches/0034-tu-autotune-a8xx-hybrid-heuristic.patch`
source: `https://github.com/portaps/Gungnir/blob/1d613c027b8070d88b77ac2ecdf8bc9a04baaa6a/patches/0001-gungnir-0.03-alpha-adreno-830.patch`
(extracted HYBRID hunks only; no other Gungnir changes such as cmd_buffer or
bindless hunks are included).

- New `algorithm::HYBRID = 5`, `ALGO_STR(HYBRID)`, and `TU_AUTOTUNE_ALGO=hybrid`.
- Default algorithm is `HYBRID` when `device->physical_device->info->chip >= 8`,
  `BANDWIDTH` otherwise. Explicit `TU_AUTOTUNE_ALGO` and `drirc`
  `autotune_algo` overrides still win; `TU_AUTOTUNE_ALGO=bandwidth` restores the
  previous A8xx default.
- Decisions in `get_optimal_mode()` (early return, zero profiling BOs /
  timestamps):
  - no GMEM pixels -> SYSMEM;
  - multi-tile with occlusion queries -> SYSMEM (A8xx safe OQ
    `WFI + CP_BARRIER(1)` runs once instead of once per tile);
  - CCU-fit working set (`<= info->num_ccu *
    info->props.sysmem_per_ccu_depth_cache_size`, 1.5 MiB on A830 = 6 x 256 KiB)
    -> SYSMEM;
  - multi-tile (`tile_count > 1`): LOAD+STORE (`has_load`) -> SYSMEM;
    `drawcall_count >= 32` -> SYSMEM; otherwise fresh low-draw multi-tile -> GMEM;
  - single tile: fresh (no load) -> GMEM; split with OQ -> SYSMEM; transient
    (`gmem_bandwidth_per_pixel <= sysmem_bandwidth_per_pixel`) -> GMEM; very
    heavy split (`drawcall_count >= 256`) -> GMEM; other split -> SYSMEM.
- The CCU-fit threshold is computed from `info->num_ccu` and
  `info->props.sysmem_per_ccu_depth_cache_size` instead of hard-coding A830's
  1.5 MiB, so other A8xx parts (A810, A825, A829, A840, ...) scale automatically.
- Patch applies cleanly with `patch -p1 --fuzz=0` on `BASE.env`'s Mesa main pin
  (`27.0.0-devel`, `3cab3758`) after patches `0001`-`0033`.
- `PATCHES.md`: `source:` Gungnir commit URL above, `affects:` A8xx (Turnip only;
  A6xx/A7xx stay on `BANDWIDTH`), `notes:` extracted HYBRID hunks only, defaulted
  on A8xx via `info->chip >= 8`, CCU-fit computed from `info->num_ccu *
  info->props.sysmem_per_ccu_depth_cache_size`.

### Build verification

- Built inside Armada's pinned Fedora builder image
  (`registry.fedoraproject.org/fedora@sha256:0c6072366ebf8ea1c8c0f3a118aad3e9a9247d3065d499e54d62968f69351966`)
  with `ARMADA_MARCH="-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78"`,
  `turnip_meson` and `FLATPAK_CFLAGS` from `turnip-flatpak.sh`.
- `check_flatpak_portable` passes.
- `libvulkan_freedreno.so` sha256
  `81c960042c88387cee54271f5943975bb3e40268d85f57259ad294dd05916543`
  (10,080,952 bytes).

### Test environment

- AYN Odin 3 (Snapdragon 8 Elite / Adreno 830), Armada `20261218.f5af3ab`,
  Linux `7.2.6` aarch64, Mesa Turnip `27.0.0-devel` (`3cab3758`), baseline
  `armada-turnip` 0.2.2 installed as a user driver and selected per game with
  `turnipDriver: user:armada-turnip` vs `user:armada-turnip-hybrid`.
- 20-60 s snapshots at fixed scenes (no controller input unless noted); GPU
  saturated at 1100 MHz unless noted. `stats.pipe` = gamescope FPS counter;
  `DRM flips/s` = actual CRTC `total_framecount` delta; Machlator
  `Frame pacing` = runtime present counter.

### Results

| Game and scene | Stock `armada-turnip` | Patched `armada-turnip-hybrid` | Delta | Notes |
| --- | ---: | ---: | ---: | --- |
| **Len's Island** (1335830, 1920x1080 boot screen, Unity 2021.3, ABBA) | 16.25 / 16.31 FPS (Machlator `Frame pacing`), 61.6 / 61.3 ms/frame, `RP#20` 31.96-31.98 ms GMEM | 23.26 / 22.76 FPS, 43.0 / 43.9 ms/frame, `RP#20` 14.14 ms SYSMEM | **+41.3% FPS** (mean, +6.73 FPS), -18.0 ms/frame | `TU_AUTOTUNE_ALGO=bandwidth` control on the patched binary: 16.10 FPS, 62.1 ms/frame, `RP#20` 31.97 ms GMEM (matches stock). `RP#2` G-buffer 5.79 -> 4.98 ms; `RP#18` shadow 5.03 -> 5.16 ms; `RP#3` 10.24 -> 9.99 ms. |
| **Stray** (1332010, in-game scene, 960x540 internal + upscaler, 100% GPU) | 34.06 FPS, 29.4 ms/frame, main G-buffer 8.49 ms | 34.31 FPS, 29.1 ms/frame, main G-buffer 8.36 ms | **+0.7% FPS**, -0.3 ms/frame | Stock `BANDWIDTH` already routed the heavy multi-tile passes (`960x540` 8-att G-buffer, `6144x2048` shadow) to SYSMEM. The remaining GMEM pass (`960x540` depth, 3.74 ms) is single-tile and stays GMEM under HYBRID (`1-tile heavy split gmem`). |
| **Valheim** (892970, 1366x768, ~75-81% GPU) | G-buffer pass (`1366x768 att=5`, 8.5k draws) 2.91 ms; GPU 11.7 ms/frame | G-buffer 2.43 ms; GPU 11.2 ms/frame | **G-buffer -16.5%**, GPU -4.3% | Multiple multi-tile passes moved to SYSMEM (`multi-tile vertex-heavy sysmem` / `multi-tile split sysmem`). Capture was partly CPU-bound, so total FPS is not a clean comparison. |
| **Enshrouded** (1203620, 1920x1080, custom Vulkan engine via Proton/FEX + wine, `droiddeck-proton 11.0-100`, 100% GPU) | 22.10 FPS `stats.pipe` (21.71-22.23), DRM flips 21.67/s, `game_gpu` 987.0 ms/s, CPU 3.90 cores, RSS 2258 MB | 24.35 FPS `stats.pipe` (17/20 samples 24.77, then 21.94), DRM flips 22.14/s, `game_gpu` 1002.2 ms/s, CPU 3.99 cores, RSS 3022 MB | **+10.2% `stats.pipe` FPS**, **+2.2% DRM flips** (+0.47/s) | Single A/B with player-triggered 20 s snapshots (right-stick R3). Stock was attached to an already-running game, hybrid was a fresh relaunch; no `u_trace`; RSS differs (2258 vs 3022 MB), so the flips delta (+2.2%) is the conservative read. |

No regressions were measured in any tested title; GPU-bound runs stayed at
1100 MHz with gamescope GPU 0.00 ms/s.

### Which kinds of games benefit, and which do not

**Expected to benefit**

- Games whose frame time is dominated by multi-tile render passes (working set
  larger than GMEM; > 12 MB on A830) that are LOAD+STORE or high-draw
  (>= 32 draws) with non-trivial vertex work. On A8xx, concurrent binning is
  disabled, so GMEM either replays vertex shaders per tile (2 tiles) or runs a
  serial hardware binning pass (3+ tiles); HYBRID uses SYSMEM and shades vertices
  once.
- Typical patterns: native 1080p+ rendering without dynamic resolution or an
  upscaler, Unity Built-in Deferred/Forward scenes with many forward-lit grass /
  foliage / instanced draws (Len's Island: 961 draws, 295k vertices in one pass),
  DX11-era ports, multi-tile shadow passes, and other engines that do not
  explicitly ask for sysmem.
- Small passes (<= 1.5 MiB CCU-fit) and fresh single-tile passes still stay in
  GMEM, so simple UI/post/lighting passes are not pushed to DRAM.

**Neutral or little benefit expected**

- Games where stock `BANDWIDTH` already puts the heavy multi-tile passes in
  SYSMEM: e.g. sub-native internal resolution with an upscaler (Stray at
  960x540) or wide multi-attachment G-buffers that the bandwidth model already
  rejects.
- Compute-bound engines and compute shaders: the autotuner only controls render
  pass GMEM/SYSMEM, not compute dispatches. Enshrouded's custom Vulkan engine is
  compute-heavy, which is the most likely reason its measured delta is a few
  percent rather than the 40% seen on Len's Island.
- CPU-bound scenes (Valheim): render-pass time drops (G-buffer -16.5%) but total
  FPS is limited elsewhere.
- Non-A8xx GPUs: A6xx/A7xx keep `BANDWIDTH`, unchanged.

### Override and compatibility

- `TU_AUTOTUNE_ALGO=bandwidth` restores the previous A8xx default (verified:
  16.10 FPS / `RP#20` 31.97 ms GMEM on Len's Island, matching stock).
- `TU_AUTOTUNE_ALGO=hybrid` is accepted on any GPU; explicit
  `TU_AUTOTUNE_ALGO` and `drirc` `autotune_algo` settings still override the
  default.

### Measurement records (nativizer repo)

- Write-up and per-pass analysis: `doc/plans/lens-optim.md` (Track L1).
- Raw parsed results: `artifacts/turnip-l1-hybrid/validation.json`; captures
  under `artifacts/perf-capture/`:
  - Len's Island: `20261220-210343-len-s-island`, `20261220-220825-len-s-island`,
    `20261220-221042-len-s-island`, `20261220-221238-len-s-island`,
    `20261220-221426-len-s-island` (bandwidth control)
  - Stray: `20261220-221607-stray`, `20261220-221921-stray`
  - Valheim: `20261220-222205-valheim`, `20261220-222510-valheim`
  - Enshrouded: `20261220-224621-enshrouded`, `20261220-224905-enshrouded`

### Checklist

- [x] Patch applies with `patch -p1 --fuzz=0` on the `BASE.env` pin after patches
      `0001`-`0033`
- [x] Built in Armada's pinned builder image; `check_flatpak_portable` passes
- [x] Tested on AYN Odin 3 (Adreno 830): Len's Island (ABBA + override control),
      Stray, Valheim, Enshrouded
- [x] `TU_AUTOTUNE_ALGO=bandwidth` restores stock decisions on A8xx
- [x] Committed `0034-tu-autotune-a8xx-hybrid-heuristic.patch` + `PATCHES.md` on
      `geeksville/armada:a8xx-hybrid-autotune` (`09e6fa15`)
- [ ] Open PR against `armada-os/armada:main`

