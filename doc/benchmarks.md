# Benchmarks: native ARM64 runtime vs. legacy FEX

This document records validated benchmark runs. Three comparison classes are
supported (see `.clinerules/skills/benchmarking/SKILL.md` for the full
procedure, tools and pitfalls):

- **Class A — Interactive Steam game** (below): **native** ARM64 runtime swap
  (`nativizer` decides `swap`) vs. **legacy** depot x86 runtime under FEX
  (`--observe`). Both runs are wrapped by `nativizer` and sampled with the same
  measurement code (`--measure`), so CPU, RAM, power and (when focused) FPS are
  directly comparable.
- **Class B — Headless CLI compute**: FEX vs Armor (`armor-linux`) vs native
  ARM64 on identical static x86-64 binaries (CoreMark, Dhrystone, zstd,
  primesieve, STREAM, c-ray 1t/8t), run with `armor/benchmarks/run.py`
  (`benchwrap` rusage + PMU cycles/instructions).
- **Class C — Deterministic game simulation**: Factorio 2.1.28 `--benchmark` on
  the factoriobench map, comparing FEX, Armor (`ARMOR_TSO=proven|game`),
  Machlator (macOS arm64 depot) and official Linux ARM64 headless, run with
  `tools/factorio_bench.py`.

Results are grouped by benchmark/game, then by device. For Class A use
`.clinerules/skills/benchmarking/scripts/compare.py` (or
`just compare-reports legacy.json native.json`) to produce the tables; paste
them here unchanged. Classes B/C use their own `report.md`/`raw.jsonl` outputs
(linked below).

## Method in one paragraph

**Class A (interactive Steam games):** per run the same depot/build, save and
scene, the same duration (default **5 min**) and warm-up (30 s), on the same
power source and performance profile. The canonical route launches the game
through Steam with the launch option
`nativizer --measure [--observe] --ignore-start=30 %command%` from Game Mode, so
gamescope can attribute FPS to the app. Reports are the JSON emitted by
`nativizer` (`last-report.json`); raw copies are kept under
`artifacts/benchmarks/<appid>/<device>/<mode>/` (git-ignored).

**Classes B and C (headless translator/simulation benchmarks):** identical
guest binaries (or the same save/build for Factorio), identical workload
parameters, an AB/BA block order under one power profile (Performance, restored
to Balanced), checksum/known-output gating on every run, and `benchwrap`
wall/rusage/PMU cycles/instructions/peak RSS. See `SKILL.md` Class B/C sections
for tool commands and record formats.

Only differences at or above these thresholds are listed; everything smaller is
treated as noise:

| Metric | Threshold |
| --- | --- |
| FPS, frame time | 3 % |
| Game CPU (cores, %), energy/frame, power, FPS/W, CPU-ms/frame | 5 % |
| Game RSS/PSS | 3 % |
| CPU/GPU temperature | 2 % |
| CPU/GPU clock (context only) | 5 % |

A negative Δ means the native run is lower; "native better" is computed per
metric (lower CPU/power/RAM/temps, higher FPS/FPS-W). Watts are only comparable
within the same `power_basis` (SoC rails vs. battery vs. GPU), and FPS requires
`gamescope.focus_appid` to equal the app id.

## Results

### Class A — Interactive Steam games (`nativizer` swap vs FEX)

_No native-vs-legacy pair has been recorded yet._ Native-only spot checks are in
`doc/plans/steamframe.md`; they are not A/B results and are deliberately not
reproduced here.

When the first pair is captured, the entry takes this shape (game → device →
dated entry, newest first):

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
| ...compare.py output... |

**Summary:** ...compare.py summary...

Caveats: both runs on battery at 74 %; GPU clock varied 490–670 MHz.
Raw: `artifacts/benchmarks/1169040/frame/{legacy,native}/last-report.json`.
```

### Class B — Headless CLI compute (`armor/benchmarks/`)

**odin3 — Snapdragon 8 Elite / Oryon 8 cores / Armada OS `20261223.840e62f` / Linux 7.2.6 aarch64**

**2026-12-24 · Armor `44e58b8` (`armor-linux`, `ARMOR_TSO=proven`) vs FEX `fex-emu-2611^20261111git4f9c1f1` (defaults) · cold translator · 5 AB/BA pairs + 1 warmup · prime CPU 6 pinned (c-ray 8t unpinned) · Performance profile (restored Balanced)**

| Benchmark | Armor wall | FEX wall | Δ wall | Δ cycles | Δ instr | Δ RSS | Own metric |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| CoreMark 1.01 (10k iters) | 371.6 ms | 442.7 ms | **−16.0%** | **−21.6%** | −9.5% | −19.3% | 32.8k vs 23.0k iter/s (+42.3%) |
| Dhrystone 2.1 (20 M passes) | 485.9 ms | 1546.5 ms | **−68.6%** | **−70.4%** | −0.8% | −19.3% | 41.2 M vs 12.9 M /s (derived) |
| zstd 1.5.6 `-b3 -i1` | 2249 ms* | 2162 ms* | +4.1%* | −2.1% | +11.1% | −10.9% | compress 778 vs 383 MB/s (**+102.8%**) |
| primesieve 13.0 (π(1e10)) | 775.2 ms | 740.5 ms | +4.7% | 0.0% | −6.9% | −15.9% | sieve 0.656 vs 0.727 s (−9.8%) |
| STREAM (8M × 10) | 286.2 ms | 233.3 ms | **+22.6%** | +15.3% | −3.6% | −1.0% | Triad 46.8 vs 46.9 GB/s (−0.2%) |
| c-ray 1t (320×240, 5 spp) | 344.8 ms | 337.5 ms | +2.0% | **−18.2%** | +69.0% | −16.6% | – |
| c-ray 8t | 266.3 ms | 112.7 ms | **+137.0%** | −5.8% | +74.9% | −9.7% | later 40-spp steady state: Armor 376/318 ms vs FEX 643 ms (1.71–2.02× faster) |

\* zstd `-i1` wall time is fixed by design; compare throughput. Repeats 1 warmup
per engine/app; AB/BA pairs; temperatures 64.5–91.5 °C (`cooling_device2` 0–2).
STREAM/c-ray short-run wall deltas are dominated by cold-translator startup
`sys_ns` (Armor 74–84 ms vs FEX 36 ms), not steady-state compute.
Detailed findings: `doc/plans/armor-benchmark.md`. Raw:
`armor/benchmarks/results/odin3-20261224/{raw.jsonl,meta.json,report.md}`.

### Class C — Deterministic game simulation (Factorio 2.1.28, factoriobench map)

**odin3 — Snapdragon 8 Elite / Oryon 8 cores / Armada OS `20261223.840e62f` / Linux 7.2.6 aarch64**

**2026-12-24 · Factorio `2.1.28 build 88205`, factoriobench `flame_Sla 10k - 10x1000spm Belt Module` (`4c5f6500…05504`), checksum `3032546987` on all 75 runs · 3 AB/BA blocks × 5 runs × 1000 ticks · Performance profile (restored Balanced)**

| Engine | Binary / runtime | UPS best | vs FEX | UPS median | wall s (batch) | cycles G | instr G | peak RSS MB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **machlator** | macOS arm64 `factorio.app` via `machlator-dev 0.5.93-dev+g8db20c3+fixes` | **210.6** | **+79.0%** | **207.9** | 46.4 | 226.5 | 257.2 | 1809 |
| **native** | official Linux ARM64 headless (`bin/arm64/factorio`) | **195.1** | **+65.9%** | 167.6 | 52.6 | 205.3 | **244.4** | **1723** |
| **fex** | Win64 `factorio.exe` via `armada-proton` (stock FEX) | 117.6 | — | 116.6 | 94.3 | 339.8 | 739.0 | 2123 |
| **armor-proven** | Win64 + `libarm64ecarmor.dll` (`ARMOR_TSO=proven`) | 98.3 | −16.6% paired | 96.7 | 102.4 | 363.4 | 744.5 | 2178 |
| **armor-game** | Win64 + `libarm64ecarmor.dll` (`ARMOR_TSO=game`) | 91.0 | −22.7% paired | 89.3 | 105.5 | 370.6 | 777.4 | 2178 |

Note: `machlator`/`native` are different OS/ISA builds than the Windows x64
`fex`/`armor` runs — cross-platform deltas include compiler/runtime differences,
not only translator overhead. Detailed findings: `doc/reports/odin3-armor-factorio.md`;
raw in git-ignored `artifacts/armor-game/factorio/` (+ `stage4/`); official native
Factorio submission (180.281 UPS): <https://factoriobench.com/result/72f09df0-97ed-4c8a-a82f-36ded8485a75>.

**Format for new Class B/C entries:** benchmark/game → device (SoC/GPU/OS/date) →
metric table with engine/runtime + SHA-256, best **and** median, wall/cycles/
instructions/peak RSS, checksum; link the detailed `report.md`/`raw.jsonl`.
