---
name: benchmarking
description: Benchmark a Steam game wrapped by nativizer on an ARM64 target and maintain doc/benchmarks.md. Use when asked to "benchmark <game> on <device>" (optionally with a per-run duration), or when a native-vs-FEX performance comparison is needed. Runs the game once natively and once through the legacy Intel/FEX path, captures the measurement report of each run, and records only the significant differences grouped by game and device.
---

# Benchmarking skill

Turn one request — *"benchmark Necesse on the frame, 10 min each"* — into two
measured runs, validated reports, and an updated `doc/benchmarks.md`.

The comparison is always **native ARM64 runtime (swap) vs. legacy Intel runtime
(observation, i.e. the depot's x86 JVM, under FEX)**. Both runs are wrapped by
`nativizer` so the measurement sampler is identical.

## Inputs

| Input | Default | Notes |
| --- | --- | --- |
| Game | *required* | Steam app id or profile name (Necesse = 1169040, Songs of Syx demo = 1279600, Space Haven = 979110). Ask if ambiguous. |
| Device | *required* | A `TARGET_HOST` (`frame` by default), i.e. an SSH alias handled by `tools/target/target.sh`. Record the model/SoC/GPU/OS from `target.sh check`. |
| Duration | **300 s (5 min)** per run | Excludes the warm-up. Use the same value for both runs. Shorter than ~60 s is noise; say so if asked. |
| Warm-up | 30 s (`--ignore-start=30`) | Skips menus/loading. Use the same scene for both runs. |
| Repeats | 1 | For a noisy game do 2–3 and alternate the order (native→legacy, then legacy→native) to cancel thermal drift. Report the median. |

If the user gives only a game and a device, use the defaults and state them in
the report. Always record what was actually used.

## How the two paths are invoked on an ARM64 target

- **Native** — `nativizer` decides `swap` (verified profile + ARM64 runtime +
  native overrides). Measure with `--measure` (default-on for supervised runs).
- **Legacy** — the original x86 command, i.e. the depot JRE running under FEX.
  `--observe` forces this path on aarch64. There are two ways to get FEX in the
  loop:
  1. **Device has a FEX `binfmt_misc` handler** (Armada OS style):
     `game-run` with `GAME_NATIVIZER_ARGS="--measure --observe ..."` works,
     because `exec` of the x86 `jre/bin/java` is handled by the kernel.
  2. **No binfmt handler** (Steam Frame, current device): only Steam can start
     FEX. Launch through Steam with the launch option
     `nativizer --measure --observe --ignore-start=30 %command%`
     (use `nativizer --measure --ignore-start=30 %command%` for the native run
     too if you want both runs to share the Steam/gamescope path).
     Then fetch the report with `scripts/fetch-report.sh`.

Check route 1 first: `target.sh game-run` with `--observe`; an
`Exec format error` in the log means use route 2.

### Which launcher for the run?

| | `tools/target/target.sh game-run` | Steam launch option |
| --- | --- | --- |
| Setup | one command, automated | edit Launch Options, restart Steam |
| Steam env / argv | set by `run-game.sh` from the depot | exactly Steam's |
| FPS on the Steam Frame | **no** — ssh launches do not take focus, so gamescope `focus=0` | yes, launched from Game Mode/Steam UI |
| Best for | CPU/RAM/power-only checks, route testing | the canonical A/B (FPS + every metric) |

On a device without gamescope, MangoHud works in-process and `game-run` can
produce FPS; on the Steam Frame use the **Steam launch-option route for both
runs** whenever FPS or energy-per-frame is part of the comparison. State which
route was used in `doc/benchmarks.md`; never compare an FPS-less run with one
that has FPS.

Never set `NATIVIZER_FORCE_SWAP=1` for a legacy run, and never use
`--no-measure` for either run.

## Preflight (both runs)

1. `tools/target/target.sh check <APPID>` — target reachable, game installed,
   note build id / host facts.
2. `tools/target/target.sh launcher-run fingerprint --appid <APPID>` — expect
   `match=true`, `decision=swap`, and for Steam games
   `steamworks_lib_kind=override` (or `--steam-stub` for a no-Steam smoke test,
   which is **not** a valid benchmark).
3. Delete stale crash logs beside the jar on the device (`hs_err_pid*.log`) —
   Necesse refuses to start while one is recent.
4. Quit any running game; wait for `pgrep -f <jar>` to be empty.
5. Note the environment that affects watts/FPS: AC vs. battery, charge level,
   performance profile, ambient temperature, and whether an update is pending.
6. Use the same save/scene and the same in-game settings for both runs.

## Procedure

Set variables so the same numbers are used everywhere:

```bash
APPID=1169040
DURATION=300          # seconds sampled, per run
WARMUP=30             # skipped at the start
DEVICE=${TARGET_HOST:-frame}
```

In Steam launch options, write the literal numbers (`--ignore-start=30`);
Steam does not expand shell variables.

### 1. Native run (first, per the default order)

Quick route (CPU/RAM/power; no gamescope FPS on the Frame):

```bash
TARGET_TIMEOUT=$((DURATION + 120)) \
GAME_NATIVIZER_ARGS="--measure --ignore-start=$WARMUP" \
tools/target/target.sh game-run "$APPID"
```

`game-run` prints the artifact directory; the report is
`<artifact-dir>/measure/last-report.json` (+ `.txt`, `last.csv`). The timeout
sends SIGTERM, which still writes the final report. Copy it to the stable path:

```bash
mkdir -p "artifacts/benchmarks/$APPID/$DEVICE/native"
cp <artifact-dir>/measure/last-report.json \
   "artifacts/benchmarks/$APPID/$DEVICE/native/"
```

Steam route (canonical, gives real FPS):

1. Launch Options: `nativizer --measure --ignore-start=$WARMUP %command%`
2. Restart Steam, launch from **Game Mode / Steam UI**, spend `DURATION`
   seconds in the scene after the warm-up, quit normally.
3. Fetch the report (same destination):

   ```bash
   .clinerules/skills/benchmarking/scripts/fetch-report.sh \
       "artifacts/benchmarks/$APPID/$DEVICE/native"
   ```

### 2. Legacy run (Intel x86 JVM under FEX)

Quick route (only if the device has a FEX `binfmt_misc` handler):

```bash
TARGET_TIMEOUT=$((DURATION + 120)) \
GAME_NATIVIZER_ARGS="--measure --observe --ignore-start=$WARMUP" \
tools/target/target.sh game-run "$APPID"
mkdir -p "artifacts/benchmarks/$APPID/$DEVICE/legacy"
cp <artifact-dir>/measure/last-report.json \
   "artifacts/benchmarks/$APPID/$DEVICE/legacy/"
```

Steam route (Steam Frame, and the canonical run):

1. Launch Options: `nativizer --measure --observe --ignore-start=$WARMUP %command%`
2. Restart Steam, launch from **Game Mode / Steam UI** (not `steam -applaunch`
   over ssh: the window may not take focus, which zeroes the gamescope FPS
   feed).
3. Spend `DURATION` seconds in the same scene after the warm-up, then quit
   normally; the SIGTERM handler writes the report.
4. Fetch it:

   ```bash
   mkdir -p "artifacts/benchmarks/$APPID/$DEVICE/legacy"
   .clinerules/skills/benchmarking/scripts/fetch-report.sh \
       "artifacts/benchmarks/$APPID/$DEVICE/legacy"
   ```

   (`fetch-report.sh --host <TARGET_HOST>` if the device is not `frame`.)
5. Remove the launch option when done, unless it is the user's normal setup.

Use the **same route for both runs** (same Steam/gamescope path, same FPS
source). Mixing `game-run` and Steam launches is a caveat, not a comparison.

### 3. Validate each report before comparing

```bash
python3 - <<'PY'
import json, sys
for p in sys.argv[1:]:
    d = json.load(open(p))
    w = d.get("window", {})
    print(p)
    print("  mode=%s complete=%s samples=%s duration=%.0fs fps_source=%s" % (
        d.get("mode"), d.get("complete"), w.get("samples"),
        w.get("duration_s") or 0, d.get("sources", {}).get("fps")))
    print("  startup_window=%s fallback=%s focus=%s" % (
        w.get("startup_window"), d.get("game", {}).get("fallback"),
        d.get("gamescope", {}).get("focus_appid")))
    for warning in d.get("warnings", []):
        print("  warning:", warning)
PY artifacts/benchmarks/$APPID/$DEVICE/*/last-report.json
```

Reject or re-run when:

- `complete` is false, `samples` is far below `DURATION`, or
  `startup_window` is true;
- `game.fallback` is set (the "native" run fell back to FEX);
- the run duration differs from the request (the report's `window.duration_s`);
- FPS is expected but `sources.fps` is null / `gamescope.focus_appid` is not the
  app id (launch from Game Mode);
- the power basis changed between runs (`derived.power_basis` soc vs battery) —
  note it, watts are not directly comparable across bases.

### 4. Compare and update doc/benchmarks.md

```bash
python3 .clinerules/skills/benchmarking/scripts/compare.py \
  "artifacts/benchmarks/$APPID/$DEVICE/legacy/last-report.json" \
  "artifacts/benchmarks/$APPID/$DEVICE/native/last-report.json" \
  --heading "Necesse (appid 1169040) — $DEVICE" \
  --context "2026-12-12 · build 27112537 · nativizer 0.1.0 · 300 s each · Game Mode launch"
```

(`just compare-reports <legacy.json> <native.json> --all` is the same command
through the Justfile.) Paste the output into `doc/benchmarks.md` under the game,
then the device. The script prints only differences at or above the thresholds
(see below), a metadata table, warnings, and a one-line summary; `--all` shows
everything. Keep the raw reports referenced in the doc (artifact path or copied
path).

## Significance policy

`compare.py` uses these per-metric thresholds; treat anything smaller as noise
and do not claim it as a win:

| Metric | Threshold |
| --- | --- |
| FPS, frame time | 3 % |
| Game CPU (cores, %), energy/frame, power, FPS/W, CPU-ms/frame | 5 % |
| Game RSS/PSS | 3 % |
| CPU/GPU temperature | 2 % |
| CPU/GPU clock (neutral, shown for context) | 5 % |

Rules:

- **Energy/frame and power** are the headline for battery life; do not compare
  total `energy_wh` between runs of different length (the script omits it).
- A lower CPU count/FPS/W difference is only meaningful if FPS is unchanged;
  check both rows.
- One run per side is an anecdote. For a claim, repeat and alternate order.
- Temps and clocks are diagnostic: if native looks slower and the legacy run had
  a higher clock or cooler package, suspect throttling/ordering, not the runtime.

## `doc/benchmarks.md` format

Structure is **game → device → dated entry**, newest entry first. One entry is
one validated native/legacy pair on one device:

```markdown
## Necesse (appid 1169040)

### Steam Frame — SteamOS 7.2.0 / Snapdragon SM8650 / Adreno 750

**2026-12-12 · build 27112537 · nativizer 0.1.0 · 300 s + 30 s warm-up · Steam Game Mode**

| Run | Legacy (FEX) | Native ARM64 |
| --- | --- | --- |
| mode | observe | swap |
| samples | 300 | 298 |
| duration | 300 s | 301 s |
| fps source | gamescope | gamescope |
| power basis | soc | soc |
| complete | yes | yes |

| Metric | Legacy (FEX) | Native ARM64 | Δ | Verdict |
| --- | --- | --- | --- | --- |
| ... paste from compare.py ... |

**Summary:** 4 metric(s) better, 0 worse (4 compared). FPS +2.4%. Energy/frame -18.2%.

Caveats: both runs on battery at 74%; GPU clock varied 490–670 MHz.
Raw: `artifacts/benchmarks/1169040/frame/{legacy,native}/last-report.json`.
```

Rules for the document:

- Group by game first (`## <Game> (appid <id>)`), then device
  (`### <Device> — <SoC> / <GPU> / <OS>`), then a dated entry.
- Paste the tables from `compare.py`; never re-type numbers. Edit only the
  heading context, caveats and (if needed) the summary wording.
- Record the build id and nativizer version — results are only comparable within
  a pinned depot/profile pair.
- Keep older entries; append a new dated entry instead of overwriting, and add a
  one-line verdict at the top of the device section when the picture is stable.
- Do not add rows below the significance thresholds. Put them in a sentence
  ("CPU clock, temperatures unchanged") if they matter.
- Keep raw reports under `artifacts/benchmarks/<appid>/<device>/<mode>/`
  (git-ignored) and reference the path.

## Pitfalls

- **`game-run` has no FPS on gamescope devices** (no focus). Use the Steam
  launch-option route for both runs when FPS/energy-per-frame matters.
- **`steam -applaunch` over ssh can also leave `focus=0`** — launch from Game
  Mode for the FPS attribution.
- **The native run must really be native**: check `mode == "swap"` and
  `game.fallback == null`. If it fell back, the report is a FEX run.
- **First minutes are shader compile/loading**: keep the 30 s warm-up, or
  discard the first repeat after a cold boot.
- **Necesse refuses to start with a recent `hs_err_pid*.log`** next to the jar
  (modal dialog). Delete those between runs.
- **Thermal drift**: alternate run order when repeating; compare clocks/temps
  and say so if the device throttled.
- **Power basis**: `derived.power_basis` may be `soc`, `battery` or `gpu`;
  watts are only comparable within the same basis. Note AC vs battery.
- **Scene consistency**: same save, resolution, settings and activity. A menu
  vs. late-game comparison is not a runtime comparison.
- **Don't benchmark the stub** (`--steam-stub`) or a forced swap
  (`NATIVIZER_FORCE_SWAP=1`) as "native"; those are dev smoke tests.
- **Duration**: if the report's `window.duration_s` is far from the request,
  the run was cut short (timeout/crash) — discard it.
- **AVG only**: `compare.py` uses averages. For 1 % lows / stutter use the CSV
  (`last.csv`) separately; say so if the user asks about frame pacing.

## Checklist

- [ ] Game, device, duration (default 300 s) and warm-up (30 s) confirmed.
- [ ] `target.sh check` + fingerprint (`decision=swap`, `steamworks_lib_kind=override`).
- [ ] Stale crash logs removed, no game running, update pending noted.
- [ ] Native run captured (swap), legacy run captured (observe) — same route,
      same scene, same duration.
- [ ] Reports validated (`complete`, samples, mode, fallback, FPS source,
      power basis).
- [ ] `compare.py` output pasted into `doc/benchmarks.md` under game → device,
      with build id, nativizer version and caveats.
- [ ] Raw reports kept in `artifacts/benchmarks/...` and referenced.
