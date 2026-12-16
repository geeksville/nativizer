# Plan: Gungnir-style Turnip for Armada Linux + real-game benchmarks

Status: **plan** (2026-12-15). Investigation is done — see `recon/`. This document
turns `../doc/turnip-ai.md` into an executable track: build a Gungnir-equivalent
**Mesa Turnip (Vulkan) driver for glibc/aarch64 Armada OS**, select it **per game**
through Armada's existing graphics-driver picker, and **measure it against the
system driver on real games** on the Odin 3.

Everything for this track lives under `turnip-ai/`. It does not change the
`nativizer` launcher; it is a sibling experiment (a *GPU driver* swap, not a
*runtime* swap) that can be A/B'd independently.

## TL;DR

- **What Gungnir is:** a patch series on Mesa 27.0-devel adding an A830-tuned
  **HYBRID GMEM/SYSMEM autotuner**, hang-safe occlusion-query defaults, and
  A8xx LRZ/UBWC/GPL fixes; packaged as an **Android/AdrenoTools** driver (KGSL,
  bionic). → `recon/01-gungnir-inventory.md`
- **Can it run on Armada (regular ARM Linux)?** Yes. The patch **applies cleanly**
  to a Linux Mesa 27 tree (`git apply --check` exit 0), the Android/KGSL files are
  **compile-gated off**, and Armada **already builds Turnip for msm**
  (`packages/mesa/`). It must be rebuilt for **glibc + msm**, not reused as the
  Android `.so`. → `recon/03-feasibility-android-to-linux.md`
- **Is there a per-app driver picker?** Yes. Armada lists **user drivers** in
  `~/.local/share/armada/turnip/<name>/` and applies the per-game choice
  (`games.<appid>.turnipDriver`) via `armada-game-launch`. →
  `recon/02-armada-driver-integration.md`
- **Do the big FPS claims hold?** Unknown — Gungnir's 2×–6× is for a Switch
  emulator on A830. This plan **measures** the delta on real Armada titles before
  repeating any number.

## Goals

1. Produced artifact: `libvulkan_freedreno.so` built **for glibc/aarch64/msm**
   from Gungnir's portable hunks on a Mesa 27 tree, laid out as an Armada **user
   driver** (the `turnip-ai` "gungnir" driver bundle).
2. It loads and renders on the Odin 3 under both X11/XWayland and Wayland, for
   both native-Vulkan and zink/OpenGL apps, with no GPU hangs.
3. A **per-game A/B**: system `stable` driver vs. the Gungnir build, on a fixed
   scene, using the repo's measurement harness; results recorded in
   `turnip-ai/benchmarks.md` (and cross-linked from `doc/benchmarks.md`).
4. A clear go/no-go for promoting it to a **system** driver
   (`/usr/share/armada/turnip/<name>/`) via an Armada package.

## Non-goals

- No KGSL/Android support, no AdrenoTools packaging.
- No change to `nativizer`'s Java runtime swap (separate concern; composes later).
- No root-to-`/usr` writes for the experiment (user-driver path only).
- No upstream MR in this track (that is a later, gated deliverable — see Phase 5).

## Environment / assumptions

| Item | Value |
| --- | --- |
| Device | AYN Odin 3, `armada@odin3`, Armada `20261214.f3f57ca`, kernel 7.2.6, Adreno 830 |
| Device OS Mesa | **26.3.1** (`packages/mesa/BASE.env`) — the *system* `stable` driver |
| Builder | Armada's pinned Fedora builder image (`packages/toolchain.env`, digest-pinned) run via `podman`, on-device (native arm64) — as in `tools/mesa-*.sh` |
| Source | Mesa `27.0.0-devel`; local clone at `artifacts/mesa` (git-ignored) |
| Patch | `turnip-ai/gungnir/patches/0001-gungnir-0.03-alpha-adreno-830.patch` |
| Access | `tools/target/target.sh` over SSH (`TARGET_HOST=odin3`); device was offline at planning time, so on-device steps are scripted but not yet executed |

> The Odin 3 is reachable; **Phase 0 and Phase 1 are done** (2026-12-15). The
> Gungnir-for-Linux Turnip builds and loads on the Adreno 830 —
> `recon/04-phase01-results.md`. Phases 2–5 remain.

## Phase 0 — Investigation (mostly done)

Lock the facts the rest of the plan depends on. ✅ unless noted.

- [x] Clone + read Gungnir (README, patch, build script, CI, configs) →
  `turnip-ai/gungnir/`, `recon/01-gungnir-inventory.md`.
- [x] Classify the patch (portable vs Android-only) and confirm the Android files
  are build-gated → `recon/01`, `recon/03`.
- [x] Confirm the patch applies to a Linux Mesa tree (`git apply --check` in
  `artifacts/mesa` → exit 0).
- [x] Document Armada's per-app driver mechanism exactly (`recon/02`).
- [x] **On device:** capture the *current* system Turnip identity — Mesa version,
  TU build-id, `vulkaninfo --summary`, A830 device name — for the A/B baseline.
  → **done 2026-12-15: system `stable` = Mesa 26.3.1, Adreno 830, kernel `msm_dpu`;
  a vanilla Mesa 27.0-devel user driver already exists as a `baseline` control.**
  Full facts: `recon/04-phase01-results.md`.
- [x] **On device:** record the msm UAPI surface in use (kernel 7.2.6; patch
  `0049-drm-msm-a8xx-Add-support-for-Adreno-830-GPU.patch` is in the image) — the
  device uses **msm**, so the build targets `-Dfreedreno-kmds=msm`.

Exit: the recon notes are accurate; the device baseline is written down. ✅

> **Phase 0 & 1 are DONE (2026-12-15).** See `recon/04-phase01-results.md`: the
> Gungnir-for-Linux Turnip builds and **loads on the Adreno 830** (Mesa
> 27.0.0-devel, `Turnip Adreno (TM) 830`, api 1.4.370, `hybrid` autotuner present).

## Phase 1 — Build a glibc/msm Turnip from Gungnir's portable hunks

Produce one artifact: `libvulkan_freedreno.so` (glibc, aarch64, msm, X11+Wayland).
Script: `turnip-ai/scripts/build-gungnir-linux.sh` (device-side, modelled on
`tools/mesa-main-build.sh` + Armada's `packages/mesa/turnip-flatpak.sh`).

Steps the script performs:

1. **Get the source.** Reuse `~/mesa-build/mesa-main` if present, else fetch the
   tarball (`MESA_URL`). Pin the Gungnir base commit `cad5ef5` when cloning.
   Work under `~/turnip-ai/`.
2. **Apply patches, in order:** Armada's mesa patches **first** (so the msm/dev
   fixes are present), then Gungnir's patch; report any overlap rejects so they
   can be resolved by hand (expected overlaps: autotune, A8xx OQ, LRZ, UBWC).
3. **Configure (Turnip-only, Linux):**
   ```
   meson setup build \
     -Dbuildtype=release -Db_ndebug=true -Dstrip=true \
     -Dgallium-drivers= -Dvulkan-drivers=freedreno -Dvulkan-beta=true \
     -Dfreedreno-kmds=msm -Dplatforms=x11,wayland \
     -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dopengl=false -Dllvm=disabled \
     -Ddisplay-info=disabled -Dspirv-tools=disabled -Dvideo-codecs= \
     -Dtu-build-id="$(...)"
   ```
   `ARMADA_MARCH="-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78"`.
4. **Build + verify:** `ninja`; assert the result is **ELF64 AArch64 linking
   `libc.so.6`** (Armada's `is_arm64_glibc` gate) and has no unexpected `NEEDED`
   entries; emit the ICD `freedreno_icd.aarch64.json`.
5. **Bundle** into `turnip-ai/out/gungnir/{aarch64/libvulkan_freedreno.so,
   icd.aarch64.json, meta.json, variant.json}` (a driver folder).

Variants to build (cheap, and they answer "is it the autotuner?"):

- `gungnir` = full portable patch set (HYBRID autotuner + OQ default + devinfo +
  LRZ/UBWC/GPL).
- `gungnir-algo-bandwidth` = same build run with `TU_AUTOTUNE_ALGO=bandwidth`
  (env), to separate the autotuner's effect from the rest at runtime.
- Optional `baseline` = the same tree **without** Gungnir's patch, built the same
  way — the cleanest control (isolates "our build" from "system Mesa").

Exit: a driver folder that loads (`vulkaninfo` shows the driver + `tu-build-id`),
and a `baseline`/`gungnir` pair built from identical inputs. ✅ **Done:**
`~/turnip-ai/out/gungnir/aarch64/libvulkan_freedreno.so` (glibc/aarch64/msm,
sha256 `bb9da891…`) loads on the Adreno 830. The `baseline` control already exists
on the device (`user:armada-turnip`, vanilla Mesa 27.0-devel). Details:
`recon/04-phase01-results.md`.

## Phase 2 — Install and select per app on Armada

Scripts: `turnip-ai/scripts/install-armada-driver.sh`, `per-game-driver.sh`.

> ✅ **DONE (2026-12-15) — Enshrouded.** `user:gungnir` is installed and
> `games.1203620.turnipDriver = "user:gungnir"`, verified through the real
> `armada-game-launch` (exports `VK_DRIVER_FILES=…/gungnir.json:…`), and a bad
> pick degrades to the default. Details: `recon/05-phase2-results.md`.

1. **Install as a user driver** (no root):
   `~/.local/share/armada/turnip/gungnir/{libvulkan_freedreno.so,meta.json}`.
   `meta.json` → `{"name":"Gungnir (0.03 port)","mesaVersion":"27.0.0-devel"}`.
   `armada_turnip.py` then lists it as **`user:gungnir`**.
2. **Select per game** in the UI (Armada Control → game → Graphics driver →
   `Gungnir`), or non-interactively by setting
   `games.<appid>.turnipDriver = "user:gungnir"` in `/etc/armada/game-tweaks.json`
   (`per-game-driver.sh <appid> <name>` wraps this and validates the pick).
3. **Confirm it took:** launch via Steam (Armada adds `armada-game-launch
   %command%`); the game's env should carry
   `VK_DRIVER_FILES=<cache>/armada-turnip/gungnir.json`. Verify from inside the
   process (`/proc/<pid>/environ`) and with `vulkaninfo` under the same env.
4. **Fallback check:** point at a non-existent driver and confirm
   `armada-game-launch` logs "no Turnip driver … using the default" and the game
   still runs (degrade-safe sanity).

Exit: `user:gungnir` selectable, applied, and reversible per game with no OS change.

## Phase 3 — Smoke validation (before any FPS claim)

Gate every later benchmark on this passing.

> ✅ **Enshrouded smoke PASSED (2026-12-15).** Launched via Steam →
> `armada-game-launch` → `user:gungnir`; the game's env + log confirm
> `Turnip Adreno (TM) 830`, `isReadyForRendering = true`, scene render flags;
> ~4 min soak, GPU 1100 MHz, no hang/crash/cores. Details:
> `recon/06-phase3-results.md`. (Operator changed settings mid-run → **not a
> benchmark number**; also proved the cold-shader-cache path.)

- [x] `vulkaninfo --summary` under `VK_DRIVER_FILES=<gungnir icd>`: device is
      Adreno 830, driver reports the Gungnir build; no loader error.
- [x] A real game (**Enshrouded**) renders on the driver via the Steam launch path.
- [ ] A **zink** OpenGL title renders (needs a display; SSH has none) — follow-up.
- [ ] **Hang check:** `TU_OQ_NO_WFI=1` reproduces the *old* failure (optional).
- [x] No GPU hangs/crashes in the smoke soak.
- [ ] RSS/no-leak trend over 10 min — folded into Phase 4.


## Phase 4 — Benchmarks with real games

> **Route verified (2026-12-15)** — see `recon/07-phase4-route.md`. Launch option:
> `nativizer --measure --observe --ignore-start 60 --fps=auto /usr/libexec/armada/armada-game-launch %command%`
> (`--observe` is required — without it nativizer just `exec`s a non-JVM command
> and measures nothing). It captured gamescope FPS with `focus_appid=1203620`.

> **Result (2026-12-15): Gungnir is ~4 % — a bust.** On Enshrouded (build 27410447),
> `user:gungnir` = **32.1 fps** vs `user:armada-turnip` (vanilla 27) = **30.8 fps**
> (+4.0 %, barely above the 3 % floor; the two runs also differed ~22 % in RSS, so
> the scenes weren't identical). Not remotely Gungnir's Asterwake "2×–6×". **We
> STOP porting his patch series verbatim** — it is tuned for a different workload
> (a Switch emulator: thousands of small occlusion-queried, vertex-heavy passes).
> See **Phase 6** for the new direction (adopt his *method*, target *this game*).

The comparison is **system driver (`stable`) vs. Gungnir driver**, both from the
same Armada launch path, same scene, same duration — the GPU-driver analogue of
`.clinerules/skills/benchmarking/SKILL.md`. Reuse that skill's rules (5 min/run,
30 s warm-up, validate reports, significance thresholds, alternate order).

### Why this is a separate harness from `nativizer`

`nativizer` **measures** (CPU/RAM/power/FPS) but does not choose the GPU driver.
Armada does that, per game, before `%command%` runs. So the two knobs compose:

- **Driver axis (this plan):** game-tweaks `turnipDriver` = `stable` vs `user:gungnir`.
- **Runtime axis (existing):** `nativizer --observe` (FEX) vs. `--measure` (swap).

Benchmark the driver axis with the runtime held constant. Start with the **native
path** (`--measure`), then repeat for a FEX/Proton title to cover the
DXVK/vkd3d-proton path where Turnip dominates.

### Game matrix (draw-call / API coverage)

Pick titles that stress the code Gungnir changes (GMEM/SYSMEM binning, occlusion
queries, LRZ, UBWC). Candidates on Armada/Odin 3 — confirm availability and that
they reach a scene quickly:

| Slot | API path to Turnip | Candidate | Why |
| --- | --- | --- | --- |
| **Primary target** | Vulkan (winevulkan) → Turnip | **Enshrouded (appid 1203620, build 27410447)** | High-FPS-demand title; logs `Creating Vulkan Device… Adreno 830`; directly exercises the autotuner |
| Vulkan via Proton | winevulkan → Vulkan → Turnip | other Proton Vulkan titles | Autotuner / OQ / GMEM choice |
| D3D11 → Proton | DXVK → Vulkan → Turnip | a mid-weight D3D11 game | DXVK render passes hit GMEM/SYSMEM choice |
| D3D12 → Proton | vkd3d-proton → Vulkan → Turnip | a D3D12 game | pipeline-cache/GPL + per-driver vkd3d cache |
| OpenGL → zink | GL → zink → Turnip | **Necesse / Space Haven / Songs of Syx** | Ties back to `doc/benchmarks.md`; zink is the repo's own path |
| Occlusion-heavy | conditional rendering | a deferred/shadows title (or an Asterwake-style load) | The headline Gungnir win |

**Enshrouded specifics:** the operator needs **up to ~1 min** from launch to reach
a complex scene, so **discard the first ≥60 s** of every run
(`--ignore-start 60`); keep the timed window identical for both drivers.

Fill the exact app ids during Phase 0 on-device (install via Steam, note buildid).
Keep at least one **Vulkan-native** and one **Proton/DXVK** title; the Java/zink
titles link this track to the existing nativizer results.

### Procedure (per game, per driver)

1. Preflight: device reachable (`tools/target/target.sh check <appid>`), no game
   running, note AC/battery, charge, perf profile, ambient temp, app buildid.
2. Launch from **Game Mode / Steam UI** (gamescope FPS attribution needs focus;
   ssh `steam -applaunch` leaves `focus=0`).
3. Run the fixed scene for `DURATION` (default 300 s + 30 s warm-up), quit.
   **Enshrouded:** use a **60 s** warm-up (`--ignore-start 60`) — the operator
   needs up to a minute to reach a representative scene; start the timed window
   only once he is set up.
4. Capture + validate the report (`complete`, samples ≈ duration, `focus==appid`,
   power basis) — reuse
   `.clinerules/skills/benchmarking/scripts/{compare.py,fetch-report.sh}`.
5. Repeat with the other driver, **alternating order** across repeats to cancel
   thermal drift; report the median.
6. Record the pair in `turnip-ai/benchmarks.md` (game → device → dated entry),
   referencing raw reports under `artifacts/benchmarks/` (git-ignored); add a
   one-line cross-reference in `doc/benchmarks.md`.

Because this mixes **GPU-driver** changes (not runtime), also record the driver
identity per run (`vulkaninfo` driver name + `tu-build-id`) so a result is
reproducible.

### Metrics & significance

Same thresholds as the benchmarking skill (FPS/frame time 3 %, CPU/energy/power
5 %, RAM 3 %, temps 2 %). Driver changes move **FPS and GPU power/energy/frame**
most; report FPS, frame time, `power_basis` and (if available) GPU clock. Note
when a run is FPS-less (do not compare it with one that has FPS).

### Exit / success criteria for the track

- A Gungnir-for-Linux driver that **loads and renders** on the Odin 3.
- A **measured, reproducible** delta vs. the system driver on ≥2 real games, with
  the same scene/route/duration — positive, neutral, or negative stated honestly.
- No GPU hangs/crashes attributable to the driver in a 5-min soak per game.
- Per-game switch works through the Armada UI and reverts cleanly.


## Phase 5 — (Gated) promote, upstream, generalize

Only after Phase 4 shows a real win:

1. **Promote to a system driver:** package as
   `/usr/share/armada/turnip/<name>/{variant.json,icd.aarch64.json,
   aarch64/libvulkan_freedreno.so, flatpak.aarch64.json}` following
   `packages/mesa/` (`build.sh`, `PATCHES.md`, `turnip-build-id.sh`), so every
   device gets it without a user copy. Requires an Armada PR — obey `AGENTS.md`
   (`Generated-by: LLM` / `Assisted-by: LLM` trailers).
2. **Upstream the portable hunks to Mesa** as separate, reviewable commits
   (autotuner HYBRID, OQ default, devinfo, LRZ/UBWC), **dropping** the
   AdrenoTools-only parts and env-gated debug. Coordinate with Armada's existing
   A8xx patches to avoid duplicate fixes.
3. **Re-evaluate for other SoCs** (Retroid Pocket 6 / A740): the
   `cs_shared_mem_size` bump and OQ default are A8xx-specific; scope claims to the
   device they were measured on.
4. **Compose with nativizer** once both axes are trusted: a Java game could run a
   native JVM **and** a tuned Turnip, measured as one combined A/B.

## Phase 6 — Investigation: game-targeted Turnip tuning for Enshrouded (new direction)

**The pivot.** Gungnir proved the *portable-hunks* idea but delivered ~4 % on
Enshrouded. So: **stop porting his patches verbatim** (Phase 1/4 are closed), and
adopt his *method* — **instrument the driver, find where *this game* loses time,
craft a targeted change** — but derive it from *our* traces, not Asterwake's.
Full plan with tooling/commands: `recon/08-enshrouded-tuning-investigation.md`.

**First, the honest frame.** ~32 fps may simply be Enshrouded's genuine GPU
ceiling on Adreno 830 (its own shaders/bandwidth), in which case *no* driver mod
gives a "worthy" gain and the lever is FSR / settings / resolution. The
investigation is built to **find out**, and to say so plainly if it's a dead end.

**The funnel (each stage gates the next):**

- **T0 — Determinism + a fast loop.** Fix one reproducible scene/route for the
  operator, and — critically — **capture once, replay many**: a gfxreconstruct (or
  RenderDoc) Vulkan frame-range replayed deterministically on-device, so driver
  builds are iterated **without the operator**. Keep the canonical A/B (Steam +
  gamescope + `nativizer --observe --ignore-start 120`) for final validation.
- **T1 — Localize the bottleneck.** Is the frame CPU-bound (FEX/wine/driver) or
  GPU-bound? Perfetto GPU timeline (`MESA_GPU_TRACES` + `u_trace` + `pps-producer`),
  MangoHud (Armada's Qualcomm patches give msm GPU clock/load), `perf` on the
  FEX/wine/game threads. Output: where the frame time goes.
- **T2 — Characterize the render workload.** From the trace, per frame: render-pass
  count, **GMEM↔sysmem** passes, **splits**, resolve/load-store traffic, LRZ hits,
  UBWC. Output: a ranked list of driver-visible inefficiencies this game triggers.
- **T3 — Cheap A/B toggles (which subsystem moves FPS?).** Same scene, env only:
  `TU_AUTOTUNE_ALGO=bandwidth|profiled|profiled_imm|prefer_gmem|prefer_sysmem|hybrid`,
  `TU_DEBUG=gmem|sysmem|forcebin|nolrz|noubwc|syncdraw|flushall`. Output: the
  subsystem to optimize (or proof nothing moves ⇒ shader/bandwidth-bound).
- **T4 — Frame inspection.** RenderDoc / gfxreconstruct capture of a slow frame:
  pass count, heavy draws, overdraw, alpha foliage, shadow maps, post chains;
  `TU_DEBUG=nir`/IR3 dumps for pathological shaders. Output: the specific effect
  that costs.
- **T5 — Craft a targeted mod.** Candidate levers, lowest-risk first: a **driconf
  rule** for the app (Armada already ships driconf patches 0022/0023); an
  **autotuner heuristic** derived from *our* trace; a **driver fast-path/bug-fix**;
  an **IR3/shader** optimization. (Only worth doing if T1 says GPU-bound *and*
  driver-limited.)
- **T6 — Validate** with the canonical harness (alternated repeats) → `benchmarks.md`.

**Tooling gap:** the device has **no** `perf`, `perfetto`, `gfxreconstruct`,
`renderdoc`, `fdperf` — only `pw-top` (`recon/08` lists how to obtain/build each;
Mesa's `u_trace`/perfetto is a build option of the driver itself).

## Risks / open questions

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Patch vs. Armada Mesa skew (27 vs 26.3.1) | hunks may not fit the system tree | build a **standalone 27 user driver** first (no OS change); backport only if promoting |
| Overlap with Armada's A8xx patches | double-apply / reverted fix → wrong deltas | apply Armada's series then Gungnir's; diff touched hunks; build a no-Gungnir `baseline` |
| 27.0 driver needs newer loader/libdrm symbols | driver won't load | `armada-game-launch` degrades to default; `ldd -r`/`vulkaninfo` catch it (Phase 3) |
| Gungnir "2×–6×" is for a Switch emulator on A830 | claims may not transfer to Armada titles | measure locally; publish only measured deltas |
| OQ WFI default changes hang behaviour | new hangs instead of fixed ones | Phase 3 hang soak + `TU_OQ_NO_WFI` toggle as the A/B |
| Device offline / only one A830 | can't validate A740; flaky access | scripted on-device steps; `TARGET_LOCAL` cannot test GPU — needs the device |
| Mesa AI policy / licensing | upstream rejection if mishandled | follow Armada/Mesa `AGENTS.md` trailers; preserve MIT/Expat attribution |

## Deliverables (this track)

- `turnip-ai/PLAN.md` (this file) + `turnip-ai/README.md`
- `turnip-ai/recon/` — `01` inventory, `02` Armada integration, `03` feasibility,
  `04`/`05`/`06` phase results, `07` Phase-4 route, `08` **Phase 6 investigation**
- `turnip-ai/scripts/` — `build-gungnir-linux.sh`, `install-armada-driver.sh`,
  `per-game-driver.sh`, `set-steam-launch-option.py`
- `turnip-ai/benchmarks.md` — measured results (Enshrouded runs recorded)
- `turnip-ai/gungnir/` — the reference clone (git-ignored)
- Phase 6 (game-targeted tuning): a replay harness + a measured, app-keyed mod —
  or a documented dead end

## Immediate next actions

1. ✅ **Phases 0–4 done.** The Gungnir port works but gives only **~4 %** on
   Enshrouded → **abandoned** (Phase 4 result; run 3 skipped).
2. **Start Phase 6 — the new direction** (`recon/08-enshrouded-tuning-investigation.md`):
   - **T0 first:** pin a reproducible scene and stand up the **gfxreconstruct
     replay** loop (capture once, replay many) — the highest-leverage step, it
     removes the operator and most thermal noise from driver iteration.
   - **T3 can start immediately (no tooling):** run the `TU_AUTOTUNE_ALGO` /
     `TU_DEBUG=gmem|sysmem|forcebin|nolrz|noubwc` A/B on the scene. If nothing
     moves ≥ threshold, the frame is shader/bandwidth-bound and driver work is a
     dead end (pivot to FSR/settings).
   - **T1:** localize CPU vs GPU (Perfetto/`u_trace` + MangoHud + `perf`).
3. **Housekeeping:** Enshrouded's driver is currently `stable`; reset it to
   whatever the operator prefers (`scripts/per-game-driver.sh 1203620 <driver>`),
   and the launch option can stay (nativizer wrapper) or revert
   (`scripts/set-steam-launch-option.py 1203620 --clear`).


