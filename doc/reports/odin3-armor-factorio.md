# Armor vs FEX on Factorio 2.1.28 (odin3, armada-proton) — Stage 3 results

**Date:** 2026-12-24
**Device:** AYN Odin 3 (Snapdragon 8 Elite "Oryon", 8 cores; Armada OS `20261223.840e62f`, Linux 7.2.6 aarch64)
**Game:** Factorio AppID `427520`, Steam **Windows depot**, `Factorio 2.1.28 (build 88205, win64, steam)`
(Steam appmanifest content build `27438880`), `bin/x64/factorio.exe` sha256 `ae13b15ab558…7fe70f`
**Runtime:** `armada-proton experimental-11.0-20261203b-armada-11.0-20261203-7`; prefix
`/run/media/armada/sd512/steamapps/compatdata/427520/pfx`
**Save:** factoriobench map `flame_Sla 10k - 10x1000spm Belt Module`
`4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504` (13,362,251 B; sha256 = file name,
verified)
**Workload:** headless `--benchmark <save> --benchmark-ticks 1000 --benchmark-runs 5
--benchmark-verbose all --benchmark-sanitize --mod-directory <empty>` via `proton runinprefix`
(`DISPLAY` unset), **3 AB/BA blocks**, engines:
- `fex` — stock armada-proton (`HKLM\…\Wow64\amd64` = `libarm64ecfex.dll`)
- `armor-proven` — Armor `libarm64ecarmor.dll`/`libwow64armor.dll` in the prefix system32 + registry
  with `ARMOR_TSO=proven` (default)
- `armor-game` — same with `ARMOR_TSO=game` (FEX-like vector/`REP` TSO relaxation)

Power profile: **Performance** during the run (restored to Balanced afterwards). Each batch is
wrapped by the static `benchwrap` (wall, rusage, perf cycles/instructions, peak RSS); engine
identity was confirmed from the guest's `/proc/<pid>/maps` on every run
(`libarm64ecfex.dll` only for fex, `libarm64ecarmor.dll` only for Armor).
**Harness/results:** `tools/factorio_bench.py`; raw data in git-ignored
`artifacts/armor-game/factorio/` (`raw.jsonl`, `meta.json`, `report.md`, `bench-run.log`,
`summaries/`).

## Verdict

On Factorio's 10k-SPM belt-module simulation, **FEX is faster than Armor in armada-proton**:
Armor-proven reaches **98.3 UPS** best-of-5 (median of 3 blocks) vs **117.6 UPS** for FEX — a
median paired delta of **−16.6 % UPS** (blocks: −16.6 / −24.4 / −16.4 %; the −24.4 % block had a
single 398 ms tick hitch in one Armor run). Armor's relaxed TSO variant (`armor-game`) was **not**
better: **91.0 UPS** median (**−22.7 %**). Correctness is identical — all 27 measured runs
produced the same Factorio simulation checksum `3032546987`.

This reverses Stage 2's scalar CLI results (CoreMark −16 %, Dhrystone −69 % wall in Armor's
favour): Factorio is a large, memory-heavy C++ simulation where Armor runs the same host
instruction count (≈ +0.8 %) but achieves lower IPC — median tick time +21 % (10.40 vs 8.60 ms),
whole-batch cycles +6.4–8.6 %, peak RSS +2.5 %. Relaxing vector/`REP` TSO (Armor's `game`
profile) did not help, so the gap is not just the TSO default mismatch seen on STREAM in Stage 2.

## Per-block results (1000 ticks × 5 runs per batch)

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

Block 1's `armor-proven` batch (88.4 UPS) was an outlier: one run had a 398 ms tick (also visible
in the tick stats) and every block-1 Armor batch ran ~5–10 % below blocks 0/2; FEX was 117.0–117.8
in all blocks. Per-run times are in `artifacts/armor-game/factorio/raw.jsonl` (e.g. fex
8.49–8.71 s; armor-proven 10.17–10.79 s except the block-1 batch 11.31–11.54 s; armor-game
10.11–11.90 s).

## Medians across the 3 blocks

| Engine | UPS best | UPS median | wall s | cycles (G) | instr (G) | peak RSS (MB) | checksum |
|---|---:|---:|---:|---:|---:|---:|---|
| fex | **117.6** | 116.6 | 94.3 | 339.8 | 739.0 | 2123 | 3032546987 |
| armor-proven | 98.3 | 96.7 | 102.4 | 363.4 | 744.5 | 2178 | 3032546987 |
| armor-game | 91.0 | 89.3 | 105.5 | 370.6 | 777.4 | 2178 | 3032546987 |

## Paired deltas (per block, armor/fex − 1)

| Engine | Block | UPS best % | UPS median % | wall % | cycles % | instr % | peak RSS % |
|---|---:|---:|---:|---:|---:|---:|---:|
| armor-proven | 0 | −16.6 | −17.2 | +8.8 | +6.3 | +0.8 | +2.6 |
| armor-proven | 1 | −24.4 | −24.0 | +11.7 | +8.6 | +0.8 | +2.6 |
| armor-proven | 2 | −16.4 | −17.0 | +8.3 | +6.4 | +0.9 | +2.4 |
| armor-game | 0 | −22.7 | −24.0 | +18.2 | +12.4 | +8.4 | +10.0 |
| armor-game | 1 | −22.9 | −22.3 | +10.9 | +7.5 | +0.7 | +2.6 |
| armor-game | 2 | −15.9 | −16.9 | +9.2 | +10.0 | +5.3 | +2.6 |

Median per-block delta: **armor-proven −16.6 % UPS** (−17.0 % UPS median), **armor-game −22.7 %**.

## Tick-level statistics (Factorio `--benchmark-verbose all` avg/min/max lines, median of 15 runs)

| Engine | avg ms/tick | min ms/tick | max ms/tick (median) | worst single tick |
|---|---:|---:|---:|---:|
| fex | **8.60** | 5.54 | 22.96 | 28.1 ms |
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

## Findings

1. **FEX wins this workload** by ~17 % UPS (median). Armor executes almost the same number of host
   instructions (~+0.8 %, ~+744.5 G vs 739.0 G per batch) but costs ~+6–9 % cycles — lower IPC on
   this code.
2. **`ARMOR_TSO=game` is worse here**, not better (91.0 vs 98.3 UPS). The relaxed vector/`REP`
   policy did not recover the gap and produced the highest instruction counts (up to +8.4 %).
3. **Block variance** on Armor is larger than FEX (±~10 % across blocks; one 398 ms tick hitch)
   vs FEX's 117.0–117.8 UPS stability. AB/BA pairing + medians are used accordingly.
4. Memory: peak RSS +2.4–2.6 % for Armor (≈ 2.12 → 2.18 GB) in the normal batches; the first
   armor-game batch peaked at 2.34 GB.
5. No thermal throttling in these batches: CPU temperatures at batch end 59.8–69.5 °C, cooling
   state 0 on every run; device was on the Performance power profile.
6. Correctness: identical save checksum (`3032546987`) and `--benchmark-sanitize` passed on every
   run of all three engines; map/version/mod isolation identical.

## Caveats

- Measured only the **Windows/Proton** path (Wine ARM64EC: `libarm64ecfex.dll` vs
  `libarm64ecarmor.dll`). Factorio's Linux ELF path via `armor-linux` was not tested; the macOS
  arm64 depot under Machlator is the later Stage 4.
- `cycles`/`instructions`/peak RSS cover the whole batch process (proton+wine+translator+5 runs
  with load), not just the 5 measured tick windows; tick-level numbers come from Factorio's own
  `avg/min/max` per run.
- One 5-run batch per engine per block, 3 blocks, single device; Armor's block-1 outlier is kept
  in the tables (no outlier removal).
- Cold first-run effects are small here because `UPS best` uses the best of 5 runs inside one
  process; a 100-tick single-run probe was much slower for Armor (47.4 vs 76.7 UPS) due to
  translation warm-up, so short runs are not representative.

## Reproduce

```sh
# on odin3, with ~/armor-game/factorio/{factorio_bench.py,armor-dlls/*,map.zip} and
# ~/armor/bench/bin/arm64/benchwrap in place:
armada-power profile performance
python3 ~/armor-game/factorio/factorio_bench.py \
    --engines fex,armor:proven,armor:game --blocks 3 --ticks 1000 --runs 5 --keep-logs
armada-power profile balanced
```

Device state afterwards: power profile **Balanced**; prefix registry back to
`libarm64ecfex.dll`/`libwow64fex.dll` and the Armor DLLs removed from
`pfx/drive_c/windows/system32`; `system.reg` backup kept as `system.reg.factorio-bench.orig`;
nothing in `steamapps/common` touched.
