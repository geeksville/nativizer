# Factorio 2.1.28 on odin3 — FEX vs Armor vs Machlator vs Native ARM64 (Stage 3 + Stage 4)

**Date:** 2026-12-24
**Device:** AYN Odin 3 (Snapdragon 8 Elite "Oryon", 8 cores; Armada OS `20261223.840e62f`, Linux 7.2.6 aarch64)
**Save:** factoriobench map `flame_Sla 10k - 10x1000spm Belt Module`
`4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504` (13,362,251 B; sha256 = file name,
verified)
**Workload:** headless `--benchmark <save> --benchmark-ticks 1000 --benchmark-runs 5
--benchmark-verbose all --benchmark-sanitize --mod-directory <empty>`, **3 AB/BA blocks** per
session, power profile **Performance** during runs (restored to Balanced afterwards), wrapped by
`benchwrap` (wall, rusage, perf cycles/instructions, peak RSS).

**Binaries & runtimes (all Factorio `2.1.28`, build `88205`, identical simulation checksum `3032546987`):**
- **Stage 3 (Windows x64 depot under `armada-proton experimental-11.0-20261203b-armada-11.0-20261203-7`,
  prefix `/run/media/armada/sd512/steamapps/compatdata/427520/pfx`, `proton runinprefix`, `DISPLAY` unset):**
  `Factorio 2.1.28 (build 88205, win64, steam)` (`bin/x64/factorio.exe` sha256 `ae13b15ab558…7fe70f`):
  - `fex` — stock armada-proton (`HKLM\…\Wow64\amd64` = `libarm64ecfex.dll`)
  - `armor-proven` — Armor `libarm64ecarmor.dll`/`libwow64armor.dll` in prefix `system32` + registry, `ARMOR_TSO=proven`
  - `armor-game` — same with `ARMOR_TSO=game` (relaxed vector/`REP` TSO)
- **Stage 4 (native ARM64 vs macOS ARM64 under Machlator, interleaved 3 AB/BA blocks):**
  - `machlator` — Steam **macOS depot** `Factorio 2.1.28 (build 88205, mac-arm64, steam)`
    (`factorio.app/Contents/MacOS/factorio` universal x86_64+arm64, sha256 `463cdebac3c1…f638e92`)
    under `machlator-dev 0.5.93-dev+g8db20c3+fixes` (`machlator` sha256 `8c84815ed1c7…9d11e756`,
    `--log /dev/null`, `DISPLAY=:0`)
  - `native` — official Linux ARM64 Factorio `2.1.28 (build 88205, linux-arm64, headless)`
    (`https://factorio.com/get-download/2.1.28/headless/linux-arm64`, `bin/arm64/factorio` sha256
    `8a07a4cfd1d3…378ec3`), run directly on odin3

**Harness/results:** `tools/factorio_bench.py`; raw data in git-ignored
`artifacts/armor-game/factorio/` (Stage 3: `raw.jsonl`, `meta.json`, `report.md`, `summaries/`;
Stage 4: `stage4/stage4-{raw.jsonl,meta.json,report.md,run.log}`, `stage4/summaries/`).

## Verdict

- **Native ARM64 and Machlator crush both x86-64 translators** by ~66–79 % UPS, executing **~3×
  fewer host instructions** (244–257 G vs 739–777 G), **~33–40 % fewer cycles**, and **~300–400 MB
  less peak RSS** than Wine + FEX/Armor:
  - **Machlator (macOS arm64):** **210.6 UPS** best / **207.9 UPS** median (**+79.0 %** vs FEX; 46.4 s wall)
  - **Native Linux ARM64:** **195.1 UPS** best / **167.6 UPS** median (**+65.9 %** best vs FEX; 52.6 s wall)
  - **FEX (Windows x64 / Proton):** **117.6 UPS** best / **116.6 UPS** median (baseline; 94.3 s wall)
  - **Armor-proven (Windows x64 / Proton):** **98.3 UPS** best / **96.7 UPS** median (**−16.6 %** paired vs FEX; 102.4 s wall)
  - **Armor-game (Windows x64 / Proton):** **91.0 UPS** best / **89.3 UPS** median (**−22.7 %** paired vs FEX; 105.5 s wall)
- Between the two x86-64 translators (Stage 3, same Windows binary), **FEX beats Armor by ~17 %
  UPS**; Armor executes almost the same host instruction count (+0.8 %) at lower IPC (+6–9 % batch
  cycles, +21 % median tick time), and `ARMOR_TSO=game` is slower still.
- Between the two native-ISA ARM64 builds (Stage 4, paired AB/BA), **Machlator beat the official
  Linux ARM64 headless binary by +7.8 % UPS best (+23.9 % UPS median, −11.5 % wall)** despite using
  +5.2 % more instructions and +10.8 % more cycles (higher throughput/parallelism across the batch).
- Correctness is identical across all 5 engines and all 75 runs (15 batches × 5 runs): simulation
  checksum **`3032546987`**.

## Summary medians across the 3 blocks (all 5 engines)

| Engine | Binary / runtime | UPS best | vs FEX | UPS median | wall s | cycles (G) | instr (G) | peak RSS (MB) | checksum |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| **machlator** | mac-arm64 (`machlator-dev 0.5.93`) | **210.6** | **+79.0 %** | **207.9** | **46.4** | 226.5 | 257.2 | 1809 | 3032546987 |
| **native** | linux-arm64 headless | **195.1** | **+65.9 %** | 167.6 | 52.6 | **205.3** | **244.4** | **1723** | 3032546987 |
| **fex** | win64 (`armada-proton` FEX) | 117.6 | — | 116.6 | 94.3 | 339.8 | 739.0 | 2123 | 3032546987 |
| armor-proven | win64 (`armada-proton` Armor, `proven`) | 98.3 | −16.5 % | 96.7 | 102.4 | 363.4 | 744.5 | 2178 | 3032546987 |
| armor-game | win64 (`armada-proton` Armor, `game`) | 91.0 | −22.6 % | 89.3 | 105.5 | 370.6 | 777.4 | 2178 | 3032546987 |

## Per-block results (1000 ticks × 5 runs per batch)

### Stage 3 — Windows x64 via armada-proton (FEX vs Armor)

| Block | Engine | UPS best | UPS med | wall s | cycles (G) | instr (G) | peak RSS (MB) | max tick (ms) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | fex | 117.8 | 116.8 | 94.1 | 341.7 | 739.0 | 2124 | 28.1 |
| 0 | armor-proven | 98.3 | 96.7 | 102.4 | 363.4 | 744.5 | 2178 | 25.3 |
| 0 | armor-game | 91.0 | 88.8 | 111.2 | 384.0 | 800.9 | 2336 | 25.8 |
| 1 | armor-game | 90.2 | 89.3 | 105.5 | 365.3 | 744.3 | 2178 | 26.2 |
| 1 | armor-proven | 88.4 | 87.4 | 106.3 | 369.1 | 745.0 | 2178 | 26.2 |
| 1 | fex | 117.0 | 115.0 | 95.1 | 339.8 | 739.2 | 2123 | 25.6 |
| 2 | fex | 117.6 | 116.6 | 94.3 | 336.9 | 738.0 | 2122 | 25.9 |
| 2 | armor-proven | 98.4 | 96.8 | 102.2 | 358.5 | 744.4 | 2173 | 25.3 |
| 2 | armor-game | 98.9 | 96.8 | 103.0 | 370.6 | 777.4 | 2178 | 25.6 |

Block 1's `armor-proven` batch (88.4 UPS) was an outlier, and every block-1 Armor batch ran ~5–10 %
below blocks 0/2; FEX was 117.0–117.8 in all blocks. Per-run times are in
`artifacts/armor-game/factorio/raw.jsonl`.

### Stage 4 — Native Linux ARM64 vs macOS ARM64 under Machlator

| Block | Engine | runs ms | UPS best | UPS med | wall s | cycles (G) | instr (G) | peak RSS (MB) | max tick (ms) |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | native | 5118.7, 5860.2, 6284.0, 6229.0, 6177.9 | 195.4 | 161.9 | 52.6 | 205.3 | 244.4 | 1723 | 17.8 |
| 0 | machlator | 4748.2, 4810.4, 4760.3, 4749.5, 4774.9 | 210.6 | 210.1 | 46.0 | 226.3 | 257.2 | 1809 | 17.3 |
| 1 | machlator | 4795.8, 4823.8, 4846.9, 4831.4, 4793.8 | 208.6 | 207.3 | 46.5 | 227.6 | 257.2 | 1808 | 15.8 |
| 1 | native | 5151.6, 5933.3, 6318.8, 5964.8, 6227.2 | 194.1 | 167.6 | 52.6 | 205.4 | 244.4 | 1724 | 17.9 |
| 2 | native | 5125.7, 5958.6, 6037.0, 6167.2, 5738.6 | 195.1 | 167.8 | 50.9 | 199.2 | 244.4 | 1722 | 17.6 |
| 2 | machlator | 4718.7, 4814.3, 4811.0, 4818.6, 4804.4 | 211.9 | 207.9 | 46.4 | 226.5 | 257.2 | 1810 | 17.4 |

Note on `native` within-batch spread: run 1 of each `native` batch was consistently fastest
(~5.12–5.15 s → ~195 UPS), while runs 2–5 ran ~5.74–6.32 s (~162–168 UPS median); `machlator` held
4.72–4.85 s across all 15 runs (~208–212 UPS).

## Paired deltas

### Stage 3 — Armor vs FEX (per block, armor/fex − 1)

| Engine | Block | UPS best % | UPS median % | wall % | cycles % | instr % | peak RSS % |
|---|---:|---:|---:|---:|---:|---:|---:|
| armor-proven | 0 | −16.6 | −17.2 | +8.8 | +6.3 | +0.8 | +2.6 |
| armor-proven | 1 | −24.4 | −24.0 | +11.7 | +8.6 | +0.8 | +2.6 |
| armor-proven | 2 | −16.4 | −17.0 | +8.3 | +6.4 | +0.9 | +2.4 |
| armor-game | 0 | −22.7 | −24.0 | +18.2 | +12.4 | +8.4 | +10.0 |
| armor-game | 1 | −22.9 | −22.3 | +10.9 | +7.5 | +0.7 | +2.6 |
| armor-game | 2 | −15.9 | −16.9 | +9.2 | +10.0 | +5.3 | +2.6 |

Median paired delta: **armor-proven −16.6 % UPS** (−17.0 % UPS median), **armor-game −22.7 %**.

### Stage 4 — Machlator vs Native Linux ARM64 (per block, machlator/native − 1)

| Block | UPS best % | UPS median % | wall % | cycles % | instr % | peak RSS % |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | +7.8 | +29.8 | −12.6 | +10.2 | +5.2 | +5.0 |
| 1 | +7.5 | +23.7 | −11.5 | +10.8 | +5.2 | +4.9 |
| 2 | +8.6 | +23.9 | −8.7 | +13.7 | +5.2 | +5.1 |

Median paired delta: **machlator +7.8 % UPS best** (+23.9 % UPS median, −11.5 % wall, +10.8 %
cycles, +5.2 % instructions, +5.0 % peak RSS).

## Tick-level statistics (Factorio `--benchmark-verbose all` avg/min/max lines, median of 15 runs)

| Engine | avg ms/tick | min ms/tick | max ms/tick (median) | worst single tick |
|---|---:|---:|---:|---:|
| **machlator** | **4.80** | **3.37** | **15.71** | **17.4 ms** |
| **native** | 5.96 | 4.02 | 17.37 | 17.9 ms |
| fex | 8.60 | 5.54 | 22.96 | 28.1 ms |
| armor-proven | 10.40 | 6.75 | 25.46 | 26.2 ms |
| armor-game | 11.18 | 7.26 | 25.82 | 398.0 ms |

## factoriobench.com cross-check

The unmodified `https://factoriobench.com/scripts/benchmark.sh` was run once against a small
wrapper that execs `proton runinprefix factorio.exe` (`--map <local save> --ticks 1000 --runs 1
--no-submit --no-clock`). It parsed the save hash, version line and the `Performed 1000 updates in
11511.283 ms` line correctly and printed `Result: 86.871 UPS` / `Factorio: 2.1.28 (build 88205,
win64, steam)` — confirming our parsing and metric definition match the community harness. (That
single run happened after the power profile was restored to Balanced, hence slower than the
Performance-profile numbers above; `UPS = ticks*1000/best_ms` is identical to our computation.)

## factoriobench.com submission — native Linux ARM64 (2026-12-24 04:43 UTC)

Submitted the native Linux ARM64 result to factoriobench.com through the unmodified
`benchmark.sh` (`--factorio ~/armor-game/factorio/native/factorio/bin/arm64/factorio --map
<save.zip> --ticks 1000 --runs 5 --yes`, Performance profile, clock sampling enabled):

- **Result: 180.281 UPS** — run times `5546.899, 6410.005, 6403.730, 6548.907, 6517.808 ms`
  (best-of-5); map `4c5f6500…`; `Factorio 2.1.28 (build 88205, linux-arm64, headless)`;
  CPU `Unknown CPU` (the script reads `/proc/cpuinfo` `model name`, which this kernel does not
  emit); memory `14.61 GiB`; highest sampled CPU clock `~4090 MHz` (5 samples,
  `scaling_cur_freq`).
- Result page: <https://factoriobench.com/result/72f09df0-97ed-4c8a-a82f-36ded8485a75>
- Log: `artifacts/armor-game/factorio/stage4/native-submit.log`.
- Consistent with Stage 4's native rows (195.1 UPS best / 167.6 median across 3 blocks; the site
  records `ticks*1000/best_ms` for one 5-run session).

## Findings

1. **Native ARM64 execution (Machlator / Linux ARM64) is ~1.66–1.79× faster than FEX** on this
   workload (210.6 / 195.1 vs 117.6 UPS best), cutting executed host instructions by **~65–67 %**
   (244–257 G vs 739 G), cycles by **~33–40 %**, wall time by **~44–51 %**, and peak RSS by
   **~314–400 MB**.
2. **Machlator beat the official Linux ARM64 headless binary** (+7.8 % UPS best, +23.9 % UPS
   median, −11.5 % wall), staying flat at 4.72–4.85 s across all 5 runs per batch while `native`
   slowed from ~5.13 s on run 1 to ~5.74–6.32 s on runs 2–5.
3. **Between the two x86-64 translators, FEX wins** by ~17 % UPS (median). Armor executes almost
   the same number of host instructions (~+0.8 %, 744.5 G vs 739.0 G per batch) but costs ~+6–9 %
   cycles — lower IPC on this code.
4. **`ARMOR_TSO=game` is worse here**, not better (91.0 vs 98.3 UPS). The relaxed vector/`REP`
   policy did not recover the gap and produced the highest instruction counts (up to +8.4 %).
5. **Memory:** `native` 1.72 GB < `machlator` 1.81 GB < `fex` 2.12 GB < `armor-proven` 2.18 GB.
6. **Thermals:** Stage 3 batches finished at 59.8–69.5 °C (cooling state 0); Stage 4 batches hit
   72.6–91.9 °C (cooling state 0 on blocks 0/2, state 1 on both engines in block 1).
7. **Correctness:** identical save checksum (`3032546987`) and `--benchmark-sanitize` passed on
   every run of all five engines; map/version/mod isolation identical.

## Caveats

- Stage 3 (`fex`, `armor-proven`, `armor-game`) and Stage 4 (`native`, `machlator`) were collected
  in two separate 3-block sessions on the same device and power profile (Performance), because the
  Steam Windows depot was replaced with the Steam macOS depot between stages.
- `machlator` and `native` are different platform builds (Apple clang macOS arm64 vs Wube's Linux
  arm64 headless build) and `fex`/`armor` run the Windows x64 MSVC build under Wine; cross-platform
  ratios reflect both ISA/translator overhead and compiler/library differences.
- `cycles`/`instructions`/peak RSS cover the whole batch process (runtime + 5 runs with load), not
  just the 5 measured tick windows; tick-level numbers come from Factorio's own `avg/min/max` per
  run.
- One 5-run batch per engine per block, 3 blocks, single device; all runs are kept (no outlier
  removal).

## Reproduce

```sh
# Stage 3 (Windows depot via armada-proton):
armada-power profile performance
python3 ~/armor-game/factorio/factorio_bench.py \
    --engines fex,armor:proven,armor:game --blocks 3 --ticks 1000 --runs 5 --keep-logs
armada-power profile balanced

# Stage 4 (macOS depot via machlator-dev + official Linux arm64 headless build):
armada-power profile performance
python3 ~/armor-game/factorio/factorio_bench.py \
    --engines native,machlator --blocks 3 --ticks 1000 --runs 5 --keep-logs \
    --out work/stage4-raw.jsonl --meta work/stage4-meta.json --report work/stage4-report.md
armada-power profile balanced
```

Device state afterwards: power profile **Balanced**; Steam Factorio install remains on the macOS
depot (`factorio.app`); native headless tarball/binary kept in `~/armor-game/factorio/native/`.
