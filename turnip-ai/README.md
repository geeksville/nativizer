# turnip-ai — a Gungnir-style Turnip driver for Armada Linux (experiment)

This directory is the home of a **GPU-driver experiment**, separate from the
`nativizer` runtime swap. The question: can the *huge FPS gains* claimed by
[Gungnir](https://github.com/portaps/Gungnir) (a custom Mesa Turnip for the
Adreno 830) be reproduced on a **regular Armada ARM Linux** handheld (the AYN
Odin 3) by building the driver for **glibc/msm** and selecting it **per game**
through Armada's own graphics-driver picker?

**Short answers (details in the linked files):**

- Gungnir is an **Android/AdrenoTools** package built against **KGSL**; its value
  lives in the *portable* part of Mesa (Turnip + IR3 + NIR), and its patch
  **applies cleanly** to a Linux Mesa 27 tree. → `recon/01-gungnir-inventory.md`,
  `recon/03-feasibility-android-to-linux.md`
- **Yes, it can be built for regular Armada Linux** — Armada already builds Turnip
  for `-Dfreedreno-kmds=msm`, and the Android-only files compile out. →
  `recon/03-feasibility-android-to-linux.md`
- **Armada has a per-app driver picker** that accepts user-supplied drivers in
  `~/.local/share/armada/turnip/<name>/`. → `recon/02-armada-driver-integration.md`
- **The FPS gains did NOT transfer:** on Enshrouded (the chosen target), Gungnir is
  only **~4 %** ahead of vanilla Mesa 27 — nowhere near the Asterwake "2×–6×". We
  **stopped porting his patches verbatim** and pivoted to **game-targeted tuning**
  (adopt his *method*, find *this game's* bottleneck) → `PLAN.md` Phase 6,
  `recon/08-enshrouded-tuning-investigation.md`; results in `benchmarks.md`.

## Contents

| Path | What |
| --- | --- |
| `PLAN.md` | The plan: investigation → build → install → per-app select → real-game benchmarks |
| `recon/01-gungnir-inventory.md` | What Gungnir is; patch inventory (portable vs Android-only); the optimizations |
| `recon/02-armada-driver-integration.md` | Armada's per-app Turnip mechanism (exact files, env, config keys) |
| `recon/03-feasibility-android-to-linux.md` | The Android→Linux port analysis and evidence |
| `recon/04-phase01-results.md` | **Phase 0/1 results**: device facts + the working build (loads on the Adreno 830) |
| `recon/05-phase2-results.md` | **Phase 2 results**: installed as `user:gungnir`, Enshrouded selected, verified via `armada-game-launch` |
| `recon/06-phase3-results.md` | **Phase 3 results**: Enshrouded smoke on `user:gungnir` — renders, stable, no cores |
| `recon/07-phase4-route.md` | **Phase 4 route**: nativizer `--observe` + gamescope FPS, verified on Enshrouded |
| `recon/08-enshrouded-tuning-investigation.md` | **Phase 6 plan**: instrument → find Enshrouded's bottleneck → craft a targeted mod |
| `scripts/build-gungnir-linux.sh` | Device-side: build a glibc/msm Turnip from Gungnir's hunks |
| `scripts/install-armada-driver.sh` | Install the build as `user:<name>` in Armada |
| `scripts/per-game-driver.sh` | Set/clear `games.<appid>.turnipDriver` (the UI picker, scripted) |
| `scripts/set-steam-launch-option.py` | Edit a per-game Steam launch option in `localconfig.vdf` (Steam closed) |
| `benchmarks.md` | Measured driver results (Gungnir vs vanilla 27 on Enshrouded) |
| `gungnir/` | Reference clone of github.com/portaps/Gungnir (git-ignored; re-clone with the command below) |

Nothing here modifies the game depot or the OS image; the driver goes in the
user's XDG data dir and is picked per game.

## Re-clone the reference

`gungnir/` is not committed. To recreate it:

```bash
git clone --depth 1 https://github.com/portaps/Gungnir.git turnip-ai/gungnir
```

## Relationship to `nativizer`

`nativizer` swaps the game's **runtime** (JVM/native libs) and *measures* the
result. This track swaps the **GPU driver** and measures that. They compose: once
both are trusted, a Java game can run on a native JVM **and** a tuned Turnip, and
be measured as a single A/B. Benchmark methodology is shared with
`.clinerules/skills/benchmarking/`.

## Status

**Gungnir port: CONCLUDED — only ~4 % on Enshrouded, not worth it (2026-12-16).**
Phases 0–4 are done:

- **0/1** — a glibc/aarch64/msm Turnip built from Gungnir's hunks, **loading on the
  Adreno 830** (`~/turnip-ai/out/gungnir/aarch64/libvulkan_freedreno.so`).
- **2** — installed as **`user:gungnir`**, selectable per game via Armada; verified
  through the real `armada-game-launch`.
- **3** — **Enshrouded renders** on it (smoke pass, no hangs/cores).
- **4** — measured: `user:gungnir` **32.1 fps** vs `user:armada-turnip` (vanilla 27)
  **30.8 fps** → **+4.0 %**; the `stable` run was skipped. → `benchmarks.md`.

**New direction — Phase 6** (`recon/08-enshrouded-tuning-investigation.md`): stop
porting Gungnir's patches; **adopt his method and target *this game*** —
instrument (Perfetto/`u_trace`, MangoHud, `perf`), localize the bottleneck,
A/B the cheap `TU_DEBUG`/`TU_AUTOTUNE_ALGO` knobs, inspect frames
(RenderDoc/gfxreconstruct), then craft an app-keyed mod — or record the honest
dead end (likely shader/bandwidth-bound).
