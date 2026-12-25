# Skills moved to `armada-tools`

The general ARM64/Armada skills that used to live here now live in the
**`armada-tools`** repository (`.clinerules/skills/`):

| Skill | What it covers |
| --- | --- |
| `benchmarking` | Class A/B/C benchmarking method, thresholds, `compare.py` (the `compare.py` + `fetch-report.sh` scripts are kept here for `just compare-reports`) |
| `perf-capture` | generic Steam-game performance capture (`perf_capture.py`) |
| `debug-stacked-runtimes` | which layer owns a failure (Wine/FEX/driver/compositor) |
| `target-container-build` | podman container builds/patches on the device |
| `mac-on-arm-linux` | Machlator (macOS arm64 games) |
| `armor-translator` | Armor translator builds/swap/diagnostics |
| `reverse-engineering` | reimplementing/stubbing vendor natives |

`nativizer` keeps only its own project docs (`doc/user-guide.md`,
`doc/plans/`), the benchmarking `compare.py` copy, and this pointer.
