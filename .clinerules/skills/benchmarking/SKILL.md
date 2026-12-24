---
name: benchmarking
description: Benchmark games and translators on an ARM64 target (nativizer native swap vs FEX, plus headless FEX vs Armor vs Machlator vs native ARM64 comparisons) and maintain doc/benchmarks.md. Use when asked to "benchmark <game> on <device>", to compare FEX vs native vs Machlator/Armor, or to run the Factorio CLI benchmark or the C (`armor/benchmarks/`) compute suite.
---

# Benchmarking skill

Turn a benchmarking request into measured runs, validated reports, and an
updated `doc/benchmarks.md`.

There are **three kinds of comparison** in this repo; pick the right one before
running anything:

| Class | Question | Tools | Output |
| --- | --- | --- | --- |
| **A — Interactive Steam game** (below) | Does `nativizer`'s native ARM64 runtime swap beat the depot's FEX runtime on the same game? | `nativizer --measure [--observe]`, `scripts/compare.py`, Steam Game Mode | `last-report.json` → `doc/benchmarks.md` |
| **B — Headless CLI compute** | Is one x86→ARM translator (FEX vs Armor `armor-linux`) faster on the same static x86-64 C binaries, and how close to native ARM64? | `armor/benchmarks/` (`tools/fetch.sh`, `run.py`, `analyze.py`, `wrap/benchwrap.c`) | `raw.jsonl` + `report.md` → referenced in `doc/benchmarks.md` |
| **C — Deterministic game simulation** | FEX vs Armor vs Machlator (macOS arm64 depot) vs native Linux ARM64 on a reproducible game benchmark | `tools/factorio_bench.py` (Factorio `--benchmark`, factoriobench map) | `raw.jsonl`, `meta.json`, `report.md` → referenced in `doc/benchmarks.md` |

`tools/perf_capture.py` (the `perf-capture` skill) is **not** a benchmark: it
snapshots an interactive game to attribute bottlenecks (gamescope/DRM/DPU/Mesa).
Use it for *why*, and the tools here for *how much*. Building Armor, swapping
its DLLs into a Proton prefix, or diagnosing a translator slowdown belongs in
`armor-translator`; this skill only covers the measurement and record.

**Class A** compares two runs of `nativizer` itself (native ARM64 runtime swap
vs. legacy x86 runtime under FEX), both wrapped by `nativizer` so the
measurement sampler is identical. **Classes B and C** compare engines/translators
directly at the CLI, with benchwrap/PMU metrics and result checksums.

## Class A — Interactive Steam game (`nativizer` swap vs FEX)

The comparison is **native ARM64 runtime (swap) vs. legacy Intel runtime
(observation, i.e. the depot's x86 JVM, under FEX)**. Both runs are wrapped by
`nativizer` so the measurement sampler is identical.

### Inputs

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

## Class B — Headless CLI compute (`armor/benchmarks/`)

For **translator vs translator vs native** on identical static x86-64 binaries.
All scripts live in the `armor` submodule (`armor/benchmarks/`, branch
`odin3-benchmarks`); see `armor/benchmarks/README.md` for the full matrix.

| Name | Workload | Built-in check |
| --- | --- | --- |
| `coremark` | EEMBC CoreMark 1.01, 10,000 iterations, seeds `0x0 0x0 0x66` | Known CRC lines |
| `dhrystone` | Dhrystone 2.1, 20 M passes on stdin | Known final values |
| `zstd` | zstd 1.5.6 `-b3 -i1` on a deterministic 1 MiB corpus | Ratio; compare **compress MB/s**, not wall (`-i1` fixes wall ≥ 1 s) |
| `primesieve` | primesieve 13.0, π(1e10), 1 thread | `Primes: 455052511` |
| `stream` | STREAM, 8 M-element arrays × 10 iters | “Solution Validates”, Triad MB/s |
| `cray-1t`, `cray-8t` | c-ray 0.6.2 path tracer, 320×240, 5 spp, 5 bounces, 1 and 8 threads | Exit status + `Render finished` (PNG is nondeterministic) |

### Steps (device has no compiler)

1. On the workstation/devcontainer: `armor/benchmarks/tools/fetch.sh` (downloads and
   builds pinned `bin/x86_64/*`, `bin/arm64/*` native references, and
   `bin/arm64/benchwrap`).
2. Copy `benchmarks/{bin,tools,run.py,analyze.py}` to the device (e.g.
   `~/armor/bench/`), and build/install `armor-linux` (`tools/armor-build.sh`) to
   `~/armor/bin/armor-linux`. For code changes the fast iteration build is
   `armor/tools/build-armor-dll.sh --standalone` (~25 s for the DLL); see
   `armor-translator`.
3. On the device (Performance profile for peak throughput; restore Balanced):
   ```sh
   armada-power profile performance
   cd ~/armor/bench
   python3 run.py --bench-dir . --out results/odin3-$(date +%Y%m%d)/raw.jsonl \
       --pairs 5 --warmups 1 --cpu 6 --engines fex,armor
   python3 analyze.py results/odin3-YYYYMMDD/raw.jsonl
   armada-power profile balanced
   ```
   - `--engines fex,armor,native` adds the native ARM64 upper-bound reference.
   - `--armor-tso proven` (default) / `game` (FEX-relaxed parity for vector/REP) /
     `strict`; FEX runs its Armada shipped defaults (which relax vector/REP TSO).
     State the TSO mode — it changes STREAM-like results.
   - `--cpu 6` pins single-thread benchmarks to a Prime core (Odin 3: cpu6/cpu7
     `cpu_capacity` 1024, cpu0–5 836); `cray-8t` runs unpinned.
   - `--warmups 1` discards one JIT/code-cache warmup per engine/benchmark.
   - Default is a **cold translator** (no `.armorcache`/no FEX disk cache);
     startup and translation are inside `wall_ns`. For warm-cache runs set
     `ARMOR_LINUX_CACHE=<dir>` and say so.
   - `benchwrap` reports `wall_ns` (monotonic), `user_ns`/`sys_ns` (`wait4`),
     `maxrss_kb` (`ru_maxrss`), `cycles` and `instructions` (`perf_event_open`,
     `inherit=1`, `exclude_kernel=1`; `null` if unavailable). It includes process
     startup when the translator is cold.
4. Keep `raw.jsonl`, `meta.json` (uname, binary SHA-256s, pin CPU, TSO, tool
   hashes), `report.md`, `tool-sha256.txt` / `build-info.json` under
   `results/odin3-YYYYMMDD/` (committed per suite conventions).

### Reading the result

- Compare **paired medians** (AB/BA pairs cancel drift); report both best and
  median and check `hw` (`temp_c`, `cooling2_state`) — the Odin 3 reaches 91 °C
  in long suites.
- **Short workloads are startup-dominated**: c-ray 8t on the 5-sample scene
  spent ~200 ms in translator startup/`sys_ns` on a 77 ms render (cold); on a
  40-sample scene Armor's steady-state 8t render beat FEX 1.71–2.02×
  (`376`/`318` vs `643 ms`). Increase workload or repeats and separate steady
  state from `sys_ns`.
- `zstd -i1` wall is fixed by design; compare its printed MB/s.
- STREAM is DRAM-bandwidth bound: check Triad GB/s is tied before blaming TSO;
  remaining wall delta can be `sys_ns` (Armor `armor-linux` startup was
  74–84 ms vs FEX 36 ms on STREAM).

## Class C — Deterministic game simulation (`tools/factorio_bench.py`)

Factorio's built-in headless `--benchmark` on the community factoriobench map
`flame_Sla 10k - 10x1000spm Belt Module`
(`4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504`,
13,362,251 B, SHA-256 = filename; auto-downloaded and verified). Runs on the
device (default paths assume `odin3`).

### Engines (`--engines`)

| Spec | Meaning |
| --- | --- |
| `fex` | Stock `armada-proton` Windows x64 prefix: `HKLM\Software\Microsoft\Wow64\amd64` = `libarm64ecfex.dll`, `x86` = `libwow64fex.dll` |
| `armor:proven` / `armor:game` / `armor:strict` (`armor` = proven) | Copies `libarm64ecarmor.dll` + `libwow64armor.dll` into `pfx/drive_c/windows/system32` and switches `Wow64\amd64\|x86` to `libarm64ecarmor.dll` / `libwow64armor.dll`; passes `ARMOR_TSO=<mode>` |
| `machlator` | Steam **macOS arm64** depot `factorio.app/Contents/MacOS/factorio` under `machlator-dev` (`--data <tmp> --log /dev/null`, `DISPLAY=:0`, `DISABLE_VK_LAYER_VALVE_steam_fossilize_1=1`) |
| `native` | Official **Linux ARM64 headless** Factorio (`~/armor-game/factorio/native/factorio/bin/arm64/factorio`) |

The harness backs up `system.reg` once (`system.reg.factorio-bench.orig`), sets
and verifies the registry switch, copies/removes the Armor DLLs, watches
`/proc/<pid>/maps` to confirm the mapped DLL (`has_armor_dll`/`has_fex_dll`), and
restores stock FEX on exit. Nothing inside the Steam game directory is modified.

### Running (Performance profile; restore Balanced)

```sh
armada-power profile performance
python3 ~/armor-game/factorio/factorio_bench.py \
    --engines fex,armor:proven,armor:game --blocks 3 --ticks 1000 --runs 5 --keep-logs
# macOS arm64 via Machlator vs official Linux arm64 headless:
python3 ~/armor-game/factorio/factorio_bench.py \
    --engines native,machlator --blocks 3 --ticks 1000 --runs 5 --keep-logs \
    --out work/stage4-raw.jsonl --meta work/stage4-meta.json --report work/stage4-report.md
armada-power profile balanced
```

- `--probe` is a short smoke (`100 ticks, 1 run, 1 block`) — always probe first.
- Default work dir `~/armor-game/factorio/` holds the save, `armor-dlls/`,
  `work/`, and default `--benchwrap ~/armor/bench/bin/arm64/benchwrap`.
  `--factorio`, `--factorio-macos`, `--factorio-native`, `--machlator`,
  `--proton`, `--compat-data` (`.../compatdata/427520`), `--steam-client`,
  `--armor-dlls`, `--save` override paths.
- Passes `--mod-directory <empty tmp> --benchmark <save> --benchmark-ticks N
  --benchmark-runs R --benchmark-verbose all --benchmark-sanitize`; deletes temp
  mod dirs afterwards.
- Each batch is wrapped by `benchwrap` (`--label <engine> --output <log> --`),
  giving wall/rusage/cycles/instructions/peak RSS for the batch process;
  Factorio's `Performed N updates in X ms` lines give tick times.
  **UPS = ticks × 1000 / best_ms** (factoriobench schema 4; medians reported
  too). AB/BA blocks alternate engine order; `meta.json` records uname, version
  line, Factorio/machlator/native/armor DLL SHA-256s, per-batch `hw` (temp,
  `cooling2_state`).
- Correctness gate: every run prints `checksum: <n>` (`--benchmark-sanitize`);
  all runs/engines must share the same checksum (this map: `3032546987`). `ok`
  requires exit 0 and exactly `--runs` runs.

### Pitfalls learned on Odin 3

- `proton run` routes through `steam.exe` and **drops Factorio's stdout** — use
  `proton runinprefix`.
- Machlator mirrors guest stdout to `[I/MLR_STDIO]`/`[W/MLR_*]` lines; the
  harness filters those so each `Performed ...` is counted once, and passes
  `--log /dev/null` to avoid per-printf log cost.
- Armor DLL switching must go through the **prefix registry keys**
  (`Wow64\amd64` and `Wow64\x86` via `reg.exe /reg:64`), not only file copies;
  verify via `/proc/<pid>/maps` and `armor: stats` (with `ARMOR_STATS=1`).
- Cross-platform ratios (macOS/Windows vs Linux) include compiler/library/ISA
  differences, not only translator overhead — native ARM64 and Machlator both
  execute ~3× fewer instructions than Wine + FEX/Armor.
- Batch `cycles`/`instructions`/RSS cover the whole process (load + all runs),
  not just the measured tick windows; per-run numbers come from Factorio's own
  `avg/min/max`.
- Keep raw writes in git-ignored `artifacts/armor-game/factorio/…`; reference
  raw + `report.md` in `doc/benchmarks.md`.
- **factoriobench.com submission** (optional, done once for the native result):
  use their unmodified script (`benchmark.sh --factorio <native> --map <save>
  --ticks 1000 --runs 5 --yes`). On Odin 3 it reports CPU `Unknown CPU` because
  `/proc/cpuinfo` has no `model name` (the clock is still sampled, ~4090 MHz,
  memory 14.61 GiB); record the result URL and the `run_times_ms` in the report.

## Comparing across engines (FEX / Armor / Machlator / native ARM64)

Rules that apply whenever more than two of these are in one table:

1. **Same artifact where required**: FEX vs Armor must run the *same* Windows x64
   `factorio.exe` (same build, same checksum); `native` and `machlator` are
   necessarily different builds (Linux ARM64 headless / macOS arm64) — label
   binary + SHA-256 and never attribute cross-platform deltas purely to ISA.
2. **Same workload, scene/save, checksum**: same `--benchmark` save/ticks/runs,
   same `--mod-directory` isolation, same settings; every run must print the same
   simulation checksum. Any `ok:false`/checksum mismatch run is excluded.
3. **Same power profile and thermal state**: run the whole matrix on Performance
   (or Balanced) and restore afterwards; record max temp and `cooling2_state`;
   use AB/BA blocks + medians to cancel thermal drift (the Odin 3 throttles).
4. **Warm vs cold translator is a separate experiment**: Armor `.armorcache` cold
   compile vs warm cache changes `compile_ms`/startup (~5.2 s vs ~0.15 s); FEX
   may also cache. `ARMOR_CACHE=0` / fresh cache dir = cold; state which was used
   and never mix warm and cold in one comparison.
5. **TSO parity**: Armada's FEX defaults relax vector/`REP` TSO; Armor `proven`
   keeps them ordered. Include `armor:game` (or `--armor-tso game`) for
   like-for-like parity when diagnosing memory-ordering sensitive benchmarks
   (STREAM), and record each engine's `ARMOR_TSO`/`FEX_*` settings.
6. **Report best AND median, and paired deltas**: for Factorio report UPS
   best/median, wall, cycles, instructions, peak RSS, checksum per engine; for
   CLI report paired median deltas (wall/cycles/instr/RSS) plus the benchmark's
   own metric. Show per-block data when a block was an outlier.
7. **Baseline column is explicit**: mark the baseline (`fex` for x86-64
   translators, `native` whenever available); compute `%` vs baseline, never
   mix relative and absolute numbers in one column.

## PMU / microarchitectural diagnostics (Odin 3 / Oryon, ARMv8 PMUv3)

`perf` is **not installed** on odin3. Use `benchwrap`
(`armor/benchmarks/wrap/benchwrap.c`) or a tiny static aarch64 C wrapper built on
the devcontainer (`aarch64-linux-gnu-gcc -O2 -static`) using `perf_event_open`:

- `type = PERF_TYPE_HARDWARE` (`0`): `PERF_COUNT_HW_CPU_CYCLES` (0),
  `PERF_COUNT_HW_INSTRUCTIONS` (1).
- `type = 10` (armv8_pmuv3), raw `config` from
  `/sys/bus/event_source/devices/armv8_pmuv3*/events/<name>`:
  - `br_retired=0x0021`, `br_immed_retired=0x000d` (direct/conditional),
    `br_return_retired=0x000e`, `br_mis_pred_retired=0x0022`
  - `stall_frontend=0x0023`, `stall_backend=0x0024`,
    `stall_slot_frontend=0x003e`
  - `l1i_cache_refill=0x0001`, `l1i_cache_lmiss=0x4006`,
    `l1d_cache_refill=0x0003`, `l2d_cache_refill=0x0017`,
    `l1i_tlb_refill=0x0002`, `l1d_tlb_refill=0x0005`,
    `itlb_walk=0x0035`, `dtlb_walk=0x0034`
- Open with `disabled=1`, `exclude_kernel=1`, `exclude_hv=1`, `inherit=1`,
  `enable_on_exec=1`; fork/exec the benchmark, wait, then `read()` each fd.

**Interpretation lessons (avoid the false leads we hit):**
- **Do not treat `itlb_walk` or `l1i_refill` as a proxy for stall cycles.** On
  Oryon, 3× `itlb_walk` (+1.18 B) cost only ~1.2 cycles/walk in `stall_frontend`
  (likely speculative/prefetch walks), and +30 % `l1i_refill` produced zero
  `stall_frontend` change. `stall_frontend` tracks **taken branches + BTB
  capacity/fetch redirects**.
- Split branches: `br_immed_retired` vs `br_return_retired` vs derived
  non-return indirect (`br_retired − br_immed − br_return`) and
  `br_mis_pred_retired`. In Armor vs FEX Factorio, Armor executed 67 % fewer
  non-return indirect jumps and 4.9 % fewer mispredictions, but +16.8 B
  direct/conditional branches; the frontend gap (+21.3 G `stall_fe`) came from
  extra **taken** branches/BTB footprint.
- A predicted **not-taken** conditional branch costs ~0 fetch bubbles (removing
  4 B of them cut instructions/branches but moved no cycles); removing a **taken**
  branch (e.g. `cont: b next_region` after every guest `CALL`) or shrinking the
  hot/code footprint is what can move `stall_fe`.
- **Falsify first with a short probe** (`--probe`, `5–50 ticks`, `ARMOR_CACHE=0`,
  single build/engine) before investing days in a change; keep control builds
  (`nosplit`, inline/no-inline) in the same session under one power profile.
- Translator telemetry: `ARMOR_STATS=1` (compiles, `disk_loaded`, `compile_ms`,
  `hot_kb`, `cold_kb`, unlinks/SMC), `ARMOR_SAMPLE_RIP=1` (top guest RIPs),
  `ARMOR_CACHE=0`, `ARMOR_THP=0/1`, `ARMOR_SHIM_QUIET=0`; `/proc/<pid>/smaps`
  shows the JIT RWX arena and `AnonHugePages`.
- PMU counters include the whole batch process (translator startup + all runs).
  For per-tick attribution use Factorio's own `avg/min/max` or a warm cache.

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
- **Headless CLI (Class B) cold-start vs steady state**: a cold translator
  includes process start-up/JIT in `wall_ns` and `cycles`/`instructions`; very
  short runs (e.g. c-ray 8t at 5 spp) can be dominated by `sys_ns`/compile time
  rather than render speed. Use warmups/repeats, a bigger workload, and separate
  steady state from startup. Do not compare a warm `.armorcache`/
  `ARMOR_LINUX_CACHE` run against a cold FEX run (or vice versa).
- **Headless CLI TSO parity**: Armada's FEX defaults relax vector/`REP` TSO;
  Armor `ARMOR_TSO=proven` does not. Run `--armor-tso game` (or include it) for
  like-for-like STREAM/memcpy comparisons and record the setting.
- **`zstd -i1` wall time is fixed by design**: compare its printed MB/s, not
  `wall_ns`; `c-ray`/`STREAM` checks are exit/known-output based (PNG
  nondeterministic).
- **Factorio (Class C) launcher traps**: `proton run` drops Factorio's stdout —
  always `proton runinprefix`. Machlator needs `--log /dev/null`, `DISPLAY=:0`,
  `XDG_RUNTIME_DIR` and `DISABLE_VK_LAYER_VALVE_steam_fossilize_1=1`, and its
  `[I/MLR_*]`/`[W/MLR_*]` stderr copies must be filtered so each `Performed`
  line is counted once.
- **Factorio (Class C) prefix switch**: switching `libarm64ecfex.dll` ↔
  `libarm64ecarmor.dll` must update both `HKLM\Software\Microsoft\Wow64\amd64`
  and `...\x86` via `reg.exe /reg:64` **and** copy the DLL pair into
  `pfx/drive_c/windows/system32`. Confirm via `/proc/<pid>/maps`
  (`has_armor_dll`/`has_fex_dll`), back up `system.reg` first, and restore stock
  FEX on exit. Keep `--mod-directory` an empty temp dir and require the identical
  `checksum:` on every run.
- **Cross-engine fairness**: FEX vs Armor must use the same Windows binary/build;
  `machlator`/`native` are different OS/ISA builds, so label binary + SHA-256 and
  don't assign cross-platform deltas to the translator alone. Always restore the
  device to Balanced and clean temp dirs/caches/DLL copies afterwards.
- **PMU false leads**: do not rank fixes by `itlb_walk`/`l1i_refill` alone — use
  `stall_frontend`, `br_retired`, `br_immed_retired`, `br_return_retired`,
  `br_mis_pred_retired`, cycles/instructions and checksum-gated wall time.

## Checklist

- [ ] Class chosen (A interactive / B CLI compute / C Factorio simulation);
      inputs (game/tool, device, duration/ticks/runs/blocks) and power profile confirmed.
- [ ] Class A: `target.sh check` + fingerprint (`decision=swap`, `steamworks_lib_kind=override`).
- [ ] Class A: stale crash logs removed, no game running, update pending noted.
- [ ] Class A: native run captured (swap), legacy run captured (observe) — same route,
      same scene, same duration; reports validated (`complete`, samples, mode,
      fallback, FPS source, power basis).
- [ ] Class B: `armor/benchmarks/tools/fetch.sh` built and copied; `run.py`
      `--warmups/--pairs/--cpu` and `--engines` (`fex,armor[,native]`) recorded;
      `ARMOR_TSO`/warm-cache state recorded; `analyze.py` run.
- [ ] Class C: `tools/factorio_bench.py --probe` passed first; `--blocks/--ticks/
      --runs/--engines` run (same checksum all runs); prefix verified in
      `/proc/<pid>/maps` and restored to FEX; `report.md` + `raw.jsonl` saved.
- [ ] Thermal/power: Performance profile used and Balanced restored; temps and
      `cooling2_state` checked; AB/BA blocks used for drift.
- [ ] Class A: `compare.py` output pasted into `doc/benchmarks.md` under game → device,
      with build id, nativizer version and caveats.
- [ ] Class B/C: headline table + links to raw `report.md`/`raw.jsonl` recorded in
      `doc/benchmarks.md` (with binary/runtime + SHA-256s, best/median, RSS, checksum).
- [ ] Raw reports kept in `artifacts/...` and referenced; temp dirs/DLL copies/
      `.armorcache` cleaned; device state restored (Balanced, stock FEX prefix).
