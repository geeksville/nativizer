# Investigation: game-targeted Turnip tuning for Enshrouded

Status: **plan** (2026-12-16). Supersedes the "port Gungnir's patch series" track
(closed: ~4 % on Enshrouded, `recon/06` + `PLAN.md` Phase 4). This is the *method*
Gungnir used — instrument the driver, find where **this game** loses time, craft a
targeted change — applied to Enshrouded instead of a Switch emulator.

## What we know / start from

- Enshrouded runs on **Vulkan via winevulkan → Turnip** (a Windows `.exe` under
  FEX + `armada-proton`). Driver picks are per-game (`games.1203620.turnipDriver`).
- ~**32 fps** on `user:gungnir`, ~**31 fps** on vanilla Mesa 27; the SoC runs
  **92–98 °C** (near throttling) — so run-to-run noise is real.
- The device has **almost no profiling tooling**: no `perf`, `perfetto`,
  `gfxreconstruct`, `renderdoc`, `fdperf`. Only `pw-top`. Building/obtaining these
  is part of the work (see §Tooling).
- Assumption to test: Gungnir's wins came from *Asterwake's* workload (thousands of
  small occlusion-queried, vertex-heavy passes). Enshrouded is a normal GPU-bound
  game; its bottleneck is probably different or non-existent (shader/bandwidth).

## Hypothesis space (ranked; the funnel decides which is true)

| # | Hypothesis | If true, the lever is… | How the funnel sees it |
| --- | --- | --- | --- |
| H1 | GPU shader/bandwidth-bound (the game's own rendering) | FSR / settings / resolution — *not* driver | T1: GPU ~100 %, no toggle moves FPS |
| H2 | Thermal/power throttling (92–98 °C) | cooling / perf profile — *not* driver | T1: clock drops with temp; repeat cooler |
| H3 | Turnip render-pass inefficiency (GMEM↔sysmem thrash, splits, resolves) | **driver autotuner/driconf** (Gungnir's domain) | T2/T3: `gmem`/`sysmem`/autotune toggles move FPS |
| H4 | CPU/emulation-bound (FEX + winevulkan + driver submit) | runtime/CPU, *not* the GPU driver | T1: CPU ~saturated, GPU-idle gaps in the trace |
| H5 | One pathological pass/shader (shadows, alpha foliage, post) | shader/IR3 or a driconf fast-path | T4: one draw/pass dominates |

## T0 — Determinism and a fast iteration loop (do this first)

The canonical A/B is operator-bound and ~5 min + setup per data point. For R&D we
need **capture once, replay many**.

- **Reproducible scene:** pin one save, one route, one activity, one duration. The
  operator walks the same path each time (the ~1 min rush to the scene stays).
- **Frame capture → deterministic replay (the big lever):**
  - **gfxreconstruct** (LunarG) captures a Vulkan frame-range to a `.gfxr` file;
    `gfxrecon-replay` replays it deterministically (no game, no operator). Runs on
    Linux; needs an aarch64 build (build from source, or use the Android/arm64
    artifact if ABI-compatible — investigate). This turns each driver iteration
    into seconds.
  - **RenderDoc** has an aarch64 Linux build and its own replay/remote-capture;
    good for frame *inspection* even if slower to script.
  - Turnip's own `TU_DEBUG=rd` captures the freedreno command stream for driver-side
    analysis.
- **Deliverable:** a `.gfxr` capture + a one-command replay on the device whose
  frame time is stable, so T3/T5 iterate without the human.

## T1 — Localize the bottleneck (CPU vs GPU vs driver)

- **Perfetto GPU timeline.** Rebuild Turnip with tracing enabled
  (`-Dtools=...`/`u_trace`; Mesa's `MESA_GPU_TRACES=perfetto` + a `pps-producer`
  daemon) and capture 10–15 s of the repeatable scene. Read:
  - long CPU-submit → GPU-execute gaps ⇒ **CPU-bound** (H4);
  - GPU saturated with no gaps ⇒ **GPU-bound** (H1/H3/H5).
- **MangoHud (Qualcomm-patched).** Armada patches MangoHud for msm
  (`packages/mangohud/patches/000{1,2,10}*`); its GPU clock/load/power overlay
  gives a second opinion (nativizer's own `gpu_busy_percent` was unavailable).
- **`perf` on the FEX/wine/game threads** during a stutter — attribute time to
  emulation vs. driver vs. the game. Requires building/installing `perf`
  (kernel-matched; `dnf install perf` inside a container or build from the kernel
  source — the device is bootc/immutable, so prefer a container or `perf` built
  for kernel 7.2.6).
- **Deliverable:** "the frame is N % GPU / M % CPU; GPU clock state X" ⇒ which of
  H1–H5 is live.

## T2 — Characterize the render workload

From the Perfetto trace, quantify **per frame** (the exact patterns the AI flagged):

- render-pass count and their durations;
- **GMEM vs sysmem** passes (per-pass autotuner decision): frequent GMEM→sysmem
  fallbacks from big attachment footprints / subpasses / post chains;
- **pass splits** and **resolve / LOAD+STORE** traffic (short passes with stores);
- **LRZ** hits/misses; **UBWC** layout/modifier negotiation.

Tooling: the trace itself (`MESA_GPU_TRACES`), plus `TU_DEBUG` counters. Output: a
**ranked list of driver-visible inefficiencies Enshrouded triggers** — this is the
candidate list for T5.

## T3 — Cheap A/B toggles (which subsystem moves FPS?)

Run the *same* scene with **env overrides only** (no rebuild) and compare against
the recorded baseline. Start with the replay harness from T0 if available, else the
`nativizer --observe --ignore-start 120` harness:

| Knob | Env | Question it answers |
| --- | --- | --- |
| Autotuner algorithm | `TU_AUTOTUNE_ALGO=bandwidth|profiled|profiled_imm|prefer_gmem|prefer_sysmem|hybrid` | Is the default alg suboptimal for this pass structure? |
| Force tiling | `TU_DEBUG=gmem` / `sysmem` / `forcebin` | Is GMEM/sysmem choice or HW binning costing us? |
| LRZ | `TU_DEBUG=nolrz` | If nothing changes, depth pre-pass/alpha already defeats LRZ |
| Compression | `TU_DEBUG=noubwc` | Is UBWC adding/removing overhead or forcing fallbacks? |
| Sync/barriers | `TU_DEBUG=syncdraw`, `flushall` | Diagnostic extremes: is coarse sync hiding pass order? |
| Concurrency | `TU_DEBUG=crascpy`, `nocrc`, `noconform` | Constant-engine / concurrency effects |

**Decision rule:** the toggle(s) that move FPS ≥ threshold name the subsystem to
optimize (H3/H5). If **nothing** moves, the frame is shader/bandwidth-bound (H1) —
stop driver work and switch to FSR/settings/resolution.

## T4 — Frame-level inspection (drill into the offending pass)

- **RenderDoc / gfxreconstruct:** open the slow frame; count passes; find heavy
  draws, **overdraw**, alpha-tested foliage, shadow maps, post chains; inspect the
  biggest fragment shaders.
- **Shader diagnostics:** `TU_DEBUG=nir` + IR3 assembly dumps for the suspect
  shader (`IR3_SHADER_OVERRIDE_PATH` to test a variant); look for spills, low
  occupancy, huge unrolled loops.
- **GPU stalls:** `/sys/class/devcoredump/` + `TU_DEBUG=rd` for command-stream
  faults/stalls (vs. plain low FPS).
- **Deliverable:** the one effect (shadows / foliage / post / a specific material)
  that generates the cost.

## T5 — Craft a targeted mod (candidate levers, lowest-risk first)

1. **driconf / app-keyed default** — Armada already carries driconf patches
   (`packages/mesa/patches/0022`, `0023`) and Gungnir used app-keyed overrides.
   Cheapest, shippable, no per-frame cost: e.g. force an autotune algo, disable a
   path, or set a pipeline-cache policy *for `en.…` app id only*.
2. **Autotuner heuristic** derived from *our* trace (the Gungnir HYBRID idea, but
   tuned to Enshrouded's pass structure).
3. **Driver fast-path / bug-fix** if the trace shows a specific inefficiency
   (redundant flush, missed LRZ, bad UBWC format, serialising barrier).
4. **IR3/shader optimization** if a single shader is pathological.

Only pursue 3/4 if T1 said **GPU-bound *and* driver-limited**.

## T6 — Validate

A/B the mod with the **canonical harness** (Steam + `nativizer --observe
--ignore-start 120`, same scene, alternated repeats), record in `benchmarks.md`.
Significance thresholds per `.clinerules/skills/benchmarking`.

## Tooling to obtain/build

| Tool | Purpose | How |
| --- | --- | --- |
| `pps-producer` + Perfetto | GPU/render-pass timeline | Mesa build/run (`MESA_GPU_TRACES=perfetto`); Perfetto UI on the workstation |
| `u_trace` | per-pass GPU timing | Mesa build option (enable in the Turnip build) |
| gfxreconstruct | deterministic **replay** | build aarch64 Linux from source (LunarG); best-effort |
| RenderDoc | frame inspection | aarch64 Linux build (official or distro) |
| `perf` | CPU attribution | build for kernel 7.2.6 (container) — **not** installed on the device |
| MangoHud (msm) | GPU clock/load/power | already in Armada (`mangohud` + patches) |
| `fdperf` | freedreno GPU counters | build from Mesa `src/freedreno/tools` |
| `TU_DEBUG`, `TU_AUTOTUNE_ALGO` | A/B toggles | env only — no build |

## Success criteria & honesty

- **Win:** a measured, reproducible, ≥threshold gain on Enshrouded attributable to
  a specific, understandable change (ideally app-keyed/driconf), validated with
  alternated repeats.
- **Honest dead end:** if T1/T3 show the frame is shader/bandwidth-bound (H1) or
  emulation-bound (H4), the answer is "a Turnip mod won't fix this" and the
  recommendation moves to FSR / settings / resolution (or a different title).
  Recording that clearly is a valid, valuable outcome — it stops further effort.

## Risks

- **No win exists.** ~32 fps may be the genuine ceiling; the funnel is designed to
  decide this quickly rather than chase it.
- **Tooling effort dominates.** gfxreconstruct/RenderDoc on aarch64 Linux are
  real work; T0's replay harness is the highest-value first investment.
- **One-game tuning fragments the driver** — must stay app-keyed (driconf), never a
  global default; that is also the upstream-friendly shape.
- **Thermal noise** (92–98 °C) can mask small deltas — repeat, alternate order,
  and prefer the deterministic replay which removes the human and (mostly) the heat
  drift.

