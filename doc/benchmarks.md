# Benchmarks: native ARM64 runtime vs. legacy FEX

This document records validated A/B runs of a game under `nativizer`:

- **native** — the ARM64 runtime swap (`nativizer` decides `swap`);
- **legacy** — the depot's x86 Intel runtime under FEX (`--observe`).

Both runs are wrapped by `nativizer` and sampled with the same measurement code
(`--measure`), so CPU, RAM, power and (when the window is focused) FPS are
directly comparable. Results are grouped by game, then by device.

The procedure, preflight checks and pitfalls live in the skill:
`.clinerules/skills/benchmarking/SKILL.md`. Run
`.clinerules/skills/benchmarking/scripts/compare.py` (or
`just compare-reports legacy.json native.json`) to produce the tables; paste
them here unchanged.

## Method in one paragraph

Per run: the same depot/build, save and scene, the same duration (default
**5 min**) and warm-up (30 s), on the same power source and performance profile.
The canonical route launches the game through Steam with the launch option
`nativizer --measure [--observe] --ignore-start=30 %command%` from Game Mode, so
gamescope can attribute FPS to the app. Reports are the JSON emitted by
`nativizer` (`last-report.json`); raw copies are kept under
`artifacts/benchmarks/<appid>/<device>/<mode>/` (git-ignored).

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
