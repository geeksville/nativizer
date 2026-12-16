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
- Whether the FPS gains transfer to real Armada games is **to be measured** →
  `PLAN.md` Phase 4, results in `benchmarks.md`.

## Contents

| Path | What |
| --- | --- |
| `PLAN.md` | The plan: investigation → build → install → per-app select → real-game benchmarks |
| `recon/01-gungnir-inventory.md` | What Gungnir is; patch inventory (portable vs Android-only); the optimizations |
| `recon/02-armada-driver-integration.md` | Armada's per-app Turnip mechanism (exact files, env, config keys) |
| `recon/03-feasibility-android-to-linux.md` | The Android→Linux port analysis and evidence |
| `scripts/build-gungnir-linux.sh` | Device-side: build a glibc/msm Turnip from Gungnir's hunks |
| `scripts/install-armada-driver.sh` | Install the build as `user:<name>` in Armada |
| `scripts/per-game-driver.sh` | Set/clear `games.<appid>.turnipDriver` (the UI picker, scripted) |
| `benchmarks.md` | Measured system-driver vs. Gungnir results (to be filled in) |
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

Plan + reconnaissance + first-cut scripts (2026-12-15). The Odin 3 was offline
when this was written, so no build has been run yet — Phase 0/1 are the next
actions. See `PLAN.md` → "Immediate next actions".
