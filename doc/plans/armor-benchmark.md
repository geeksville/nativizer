# Armor vs FEX — compute benchmarks on odin3 (Stage 2 findings)

**Status:** all 7 benchmark apps complete (2026-12-24, 00:56:54Z → 00:57:56Z) — 70 measured runs, 0 failures.
**Device:** AYN Odin 3, Oryon 8 cores, power profile **Performance** during the run (cpu6/7 max 4,089,600 kHz; `armada-power` restored to Balanced afterwards), Linux `7.2.6` aarch64.
**Engines:** `armor-linux` from `armor/` @ `44e58b8` (sha256 `e74eddc8…65aa50`), `ARMOR_TSO=proven`; FEX `/usr/bin/FEX` (package `fex-emu-2611^20261111git4f9c1f1`, sha256 `af7213ab…60663`) with its shipped defaults.
**Method:** same static x86-64 guest binaries for both engines; one discarded warmup per engine/app; 5 AB/BA interleaved pairs; single-thread apps pinned to Prime CPU 6 (`cpu_capacity` 1024); `benchwrap` measures wall (`CLOCK_MONOTONIC`), CPU (`wait4` rusage), peak RSS (`ru_maxrss`), and `perf_event_open` cycles/instructions (kernel excluded, inherit=1). Every run uses a cold translator (no `.armorcache`, no FEX disk cache) — startup/translation time is inside wall.
**Raw data / scripts:** `armor/benchmarks/` (branch `odin3-benchmarks`) — `README.md`, `tools/fetch.sh`, `run.py`, `analyze.py`, `results/odin3-20261224/{raw.jsonl,meta.json,report.md,tool-sha256.txt,build-info.json}`.
**Reproduce:**
```sh
python3 ~/armor/bench/run.py --bench-dir ~/armor/bench --out results/raw.jsonl \
    --pairs 5 --warmups 1 --cpu 6 --engines fex,armor
python3 ~/armor/bench/analyze.py results/raw.jsonl
```
Temps during the run 64.5–91.5 °C, `cooling_device2` state 0–2 (thermal throttling possible in later runs; AB/BA pairing cancels drift).

## Summary (paired median deltas, armor/fex − 1)

| Benchmark (workload) | armor | fex | wall | cycles | instr | peak RSS | benchmark's own metric |
|---|---:|---:|---:|---:|---:|---:|---|
| CoreMark 1.01 (10,000 iters) | 371.6 ms | 442.7 ms | **−16.0 %** | **−21.6 %** | −9.5 % | −19.3 % (8.6 vs 10.7 MB) | 32.8k vs 23.0k iter/s (**+42.3 %**) |
| Dhrystone 2.1 (20 M passes) | 485.9 ms | 1546.5 ms | **−68.6 %** | **−70.4 %** | −0.8 % | −19.3 % (8.5 vs 10.6 MB) | 41.2 M vs 12.9 M Dhrystones/s (derived) |
| zstd 1.5.6 `-b3 -i1` (1 MiB text) | 2249 ms* | 2162 ms* | +4.1 %* | −2.1 % | +11.1 % | −10.9 % (16.4 vs 18.5 MB) | compress 778 vs 383 MB/s (**+102.8 %**), decompress 1601 vs 1388 (+15.4 %) |
| primesieve 13.0 (π(1e10), 1 thread) | 775.2 ms | 740.5 ms | +4.7 % | 0.0 % | −6.9 % | −15.9 % (12.6 vs 15.0 MB) | own sieve 0.656 vs 0.727 s (−9.8 %) |
| STREAM (8 M × 10 iters) | 286.2 ms | 233.3 ms | **+22.6 %** | +15.3 % | −3.6 % | −1.0 % (191.7 vs 193.6 MB) | Triad 46.8 vs 46.9 GB/s (−0.2 %) |
| c-ray 0.6.2 (320×240, 5 spp, 1 thread) | 344.8 ms | 337.5 ms | +2.0 % | **−18.2 %** | +69.0 % | −16.6 % (13.5 vs 16.2 MB) | – |
| c-ray 8 threads | 266.3 ms | 112.7 ms | **+137.0 %** | −5.8 % | +74.9 % | −9.7 % (15.7 vs 17.4 MB) | cpu 461 vs 409 ms (+12.3 %) |

\* zstd `-i1` runs for at least one second per iteration, so its wall time is roughly fixed by design; compare its throughput metric, not wall.

## Per-app findings

### CoreMark 1.01 — integer / state machine / list+matrix
`coremark 0x0 0x0 0x66 10000` (known CRCs 0xe714/0x1fd7/0x8e3a verified on every run).
- **Armor −16.0 % wall, −21.6 % cycles, −9.5 % instructions, −19.3 % RSS.** Throughput 32,787 vs 23,042 iterations/s (+42 %).
- Armor's advantage here is real and stable (5/5 pairs); machine-code shape is leaner (fewer host instructions and cycles).

### Dhrystone 2.1 — integer ALU / pointer chasing / string copy
`dhrystone`, 20,000,000 passes fed on stdin (known final values verified). 20 M passes finish in 0.49 s (armor) / 1.55 s (fex), below Dhrystone's own 2 s gate, so it does not print its "Dhrystones per Second" line; derived rate 41.2 M vs 12.9 M/s.
- **Armor −68.6 % wall, −70.4 % cycles, −19.3 % RSS**, instructions basically equal (−0.8 %).
- The largest win in the suite: FEX spends ~3× the cycles here while executing nearly the same instruction count — Armor's per-instruction cost (flags/memory model) is much lower on this tight, branch-heavy loop. (FEX ran with its Armada defaults — `TSOEnabled=1`, vector/memcpy relaxed; Armor ran `proven`.)

### zstd 1.5.6 — compression / decompression (`zstd -b3 -i1` on deterministic 1 MiB corpus)
- **Compression throughput 778 vs 383 MB/s (+102.8 %)**, decompression 1601 vs 1388 MB/s (+15.4 %). Peak RSS −10.9 %.
- zstd's own benchmark minimises wall time to ≥1 s, so wall is ~equal (+4.1 %); cycles/instructions were recorded over that window and show Armor doing ~2× the work in the same wall time with 11 % more instructions.
- Checksum: compressed size and ratio matched between engines (verified in the output summary).

### primesieve 13.0 — branchy integer sieve (single thread)
`primesieve --threads=1 --no-status 1e10` → π(1e10) = 455,052,511 verified.
- **Own sieve time 0.656 vs 0.727 s (−9.8 %)**; cycles equal (0.0 %), instructions −6.9 %, RSS −15.9 %.
- Total wall is +4.7 % (775 vs 741 ms) because the ~0.7 s sieve sits on top of ~0.05–0.08 s process start; Armor's cold translation of the binary costs more wall than FEX's here (see cross-cutting notes).
- Useful data point: Armor's in-sieve timer says it finishes the actual work 10 % sooner while total wall is 5 % longer → **startup/translation overhead is the difference** on short benchmarks.

### STREAM — memory bandwidth (Copy/Scale/Add/Triad, 8 M-element arrays × 10)
- **Triad throughput identical: 46.8 vs 46.9 GB/s (−0.2 %)**, but **wall +22.6 % and cycles +15.3 %** for Armor.
- The gap is the memory-ordering policy: Armor's `proven` default keeps vector and `REP` stores TSO-ordered; FEX's Armada `default` profile runs with `VectorTSOEnabled=0` / `MemcpySetTSOEnabled=0` (relaxed) while Armor only relaxes those in `ARMOR_TSO=game`/`ARMOR_PROFILE=game`. STREAM's kernels are vector copy/scale loops, exactly the access class where the two defaults differ.
- Worth a follow-up run with `--armor-tso game` to compare like-for-like; not done in this pass.

### c-ray 0.6.2 — floating-point path tracer
Embedded sphere-only scene (`tools/c-ray-scene.json`, 320×240, 5 samples, 5 bounces). Output PNG is not bit-reproducible, so the check is exit status + "Render finished"/"Wrote" markers.
- **1 thread:** wall +2.0 % (345 vs 338 ms), but **−18.2 % cycles with +69 % instructions and −16.6 % RSS**. Armor's code gen is instruction-heavier per guest op (vector/FP lowering) yet executes cheaper (fewer cycles) — "more instructions, higher IPC".
- **8 threads:** wall **+137 %** (266 vs 113 ms) with CPU time only +12.3 % and cycles −5.8 %. This is **not** extra work — it is poor parallel scaling: Armor took 2.4× FEX's elapsed time while its CPU time was only 1.13× (FEX's 8-thread wall is 3.6× below its CPU time, Armor's only 1.7×). Likely contention in Armor's translation/code-cache path when 8 threads hit new code simultaneously (or its thread dispatch); a candidate to investigate for real games, which are multi-threaded.

## Cross-cutting observations
1. **Armor is clearly faster on scalar integer/control workloads** (CoreMark −16 %, Dhrystone −69 % wall) and has ~10–19 % lower peak RSS everywhere (code cache + maps; the gap is largest on the small static binaries).
2. **Memory-ordering defaults are not equivalent.** FEX's Armada default relaxes vector/`REP` TSO; Armor `proven` does not. STREAM (+15 % cycles) is the visible cost. `ARMOR_TSO=game` (FEX-relaxed parity) is the right setting for a like-for-like comparison and for games that care about copy loops.
3. **Cold-start translation matters for short runs.** primesieve does 10 % less sieve time yet 5 % more total wall; c-ray-1t is only +2 % wall despite −18 % cycles. Armor's per-process translation/startup is a bit heavier (no `.armorcache` was used). Warm `ARMOR_LINUX_CACHE` (stage 1 measured 89 % hit on `/bin/ls`) should remove most of this for repeated runs.
4. **Multi-thread scaling is Armor's weak spot in this first look** (c-ray 8t +137 % wall with flat cycles/work). Needs a targeted look before trusting Armor on multithreaded games.
5. Thermal: temps reached 91.5 °C with cooling state 2 during the suite even in Performance profile; AB/BA pairing and medians limit drift, but keep runs short and check `hw` in `raw.jsonl`.

## Caveats
- One session, 5 pairs, one device (odin3), Performance profile; TSO policies differ by default (above). Numbers are relative translator comparisons on the same binaries, not absolute hardware scores.
- FEX ran the system `/usr/bin/FEX` with its defaults; Armor ran `armor-linux ARMOR_TSO=proven`. Neither used a disk cache.
- Dhrystone's own printed rate requires ≥2 s; the suite ran 20 M passes (0.5–1.5 s) and the derived rate is shown instead.
- c-ray image output is nondeterministic; correctness is exit-status/log-based.

## Follow-ups worth doing (not in this pass)
- `ARMOR_TSO=game` and `ARMOR_TSO=strict` sweeps on the same suite (explains STREAM and maybe zstd/c-ray).
- Warm-cache repeat (`ARMOR_LINUX_CACHE=DIR`, FEX disk cache) to separate translation from execution.
- Investigate c-ray 8-thread scaling (per-thread compile contention?) and retest with a real multithreaded game in Stage 3.
- Optionally add `ARMOR_STATS=1` compile counts per run to quantify the startup cost.

## Next stage
Stage 3 (updated 2026-12-24): **Factorio** (`427520`, Steam Windows depot 2.1.28 via armada-proton) —
FEX vs Armor using Factorio's CLI `--benchmark` mode and the factoriobench map
`4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504` (UPS + cycles/RSS); Machlator is
the later Stage 4 (macOS depot) and Armada per-title selection is Stage 5 — see `doc/plans/armor.md`.
