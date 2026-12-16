# Phase 4 measurement route (verified 2026-12-15)

How to capture **FPS + CPU/RAM/power** for the Enshrouded A/B (a Proton game, so
there is no JVM to swap — this is a pure "run + measure" job).

## Findings

- **`nativizer` 0.1.0 is installed on the device** (`~/bin/nativizer`).
- For a command with **no JVM**, nativizer declines to swap and — **without
  `--observe`** — just `exec`s it: `decision=fallback-no-jvm-in-command`, **no
  report**. So a bare `nativizer … %command%` would *not* measure Enshrouded.
- **With `--observe`** it takes the supervised path and measures. Verified:
  ```
  SteamAppId=1203620 NATIVIZER_GAMESCOPE_STATS=/run/user/1000/gamescope-stats/stats.pipe \
    ~/bin/nativizer --measure --observe --json --ignore-start=0 --fps=gamescope \
    --report /tmp/nz4b run -- sleep 8
  ```
  produced `sources.fps = "gamescope"`, `metrics.fps.avg = 30.8`, and
  `gamescope = { "focus_appid": 1203620, "focus_pct": 100.0 }` — i.e. the FPS
  **focus gate matches the appid** (my raw reads had shown `focus=steam`, but
  nativizer's reader resolves it to `1203620`).
- The gamescope stats pipe is at `/run/user/1000/gamescope-stats/stats.pipe`
  (symlink → `gamescope.<rand>`). Over SSH `XDG_RUNTIME_DIR` is empty, so set
  `NATIVIZER_GAMESCOPE_STATS=<path>`; inside a Steam launch `XDG_RUNTIME_DIR` *is*
  set, so `--fps=auto` finds it.

## Proposed launch option (per game, in Steam)

Wrap Armada's launcher (which applies the per-game driver) **inside** nativizer:

```
nativizer --measure --observe --ignore-start 60 --fps=auto /usr/libexec/armada/armada-game-launch %command%
```

- `--observe` = run the command untouched (no runtime swap) + measure.
- `--ignore-start 60` = drop the operator's ~1 min scene-setup window.
- `--fps=auto` = gamescope stats pipe first.

The report lands in `~/.local/state/nativizer/measure/last-report.json` (fetch it
over SSH after each run).

## A/B procedure (3 drivers × 1 scene)

For each driver `D ∈ {stable, user:armada-turnip, user:gungnir}`:

1. `per-game-driver.sh 1203620 D` (root write; restores after).
2. Launch from Steam; **warm up** (discard) — a driver switch changes Turnip's
   `tu-build-id`, so the first run is a cold shader cache. Consider one throwaway
   run per driver, or a generous `--ignore-start`.
3. Operator navigates to the test scene; the timed window starts after 60 s.
4. Quit; fetch `last-report.json`; save under
   `artifacts/benchmarks/1203620/odin3/<driver>/`.
5. Restore `user:gungnir` afterwards.

Compare with `.clinerules/skills/benchmarking/scripts/compare.py`.

## Open items

- Confirm FPS sampling rate is adequate (`count` was low in the 8 s probe).
- Decide whether to edit the per-game Steam launch option directly
  (`localconfig.vdf`, user-writable but risky while Steam runs) or do it in the UI.
