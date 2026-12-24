# Armor Optimization Plan (AYN Odin 3 / Snapdragon 8 Elite)

Date: 2026-12-24
Target hardware: AYN Odin 3 (Qualcomm Snapdragon 8 Elite / SM8750, Oryon 2× Prime + 6× Performance, ARMv9 / LSE + LSE2 + LRCPC2 + FlagM + FlagM2 + FRINTTS + AFP, 4 KiB pages, 2 MiB THP `[madvise]`, Armada OS)
Armor baseline: `geeksville/armor` (`44e58b8` / `odin3-benchmarks` `7692bdb`, upstream `turnipos/armor`)
Workloads analyzed:
- **Factorio 2.1.28** (build 88205, win64 `factorio.exe` 50 MB / 33.5 MB `.text`, no `/volatileMetadata` in `LOAD_CONFIG`), factoriobench save `4c5f6500…05504`, headless `--benchmark-ticks 1000 --benchmark-runs 3 --benchmark-sanitize`, checksum `3032546987` across every run.
- **Stage 2 CLI suite** on `armor-linux` (`c-ray 8t` and `STREAM`), Performance profile.

Related docs:
- Stage 1–4 plan: `doc/plans/armor.md`
- Stage 2 CLI benchmarks: `doc/plans/armor-benchmark.md`
- Stage 3–4 Factorio report: `doc/reports/odin3-armor-factorio.md`

---

## 1. Executive Summary of Diagnostic Findings

Before writing optimizations, we ran six targeted diagnostic suites on `odin3` (Performance profile) against Windows `factorio.exe` (via `armada-proton` `runinprefix`), native Linux ARM64 Factorio, and `armor-linux` (`c-ray`, `STREAM`) using `ARMOR_STATS=1`, `ARMOR_SAMPLE_RIP=1`, custom `perf_event_open` ARMv8 PMUv3 wrappers, `/proc/<pid>/smaps`, and an experimental `libarm64ecarmor.dll` build.

**The single biggest surprise:** our earlier guesses (TSO serialization, `max_insts=64`, `BarrierMode::Fence`, unaligned traps, SMC/recompilation churn) were **all refuted or tiny (<3%)**. Hardware PMU counters revealed the actual root cause of Armor's ~17% Factorio deficit against FEX:

> **Armor is frontend-bound by massive instruction-cache and iTLB thrashing caused by a 2.6× larger, window-interleaved code cache (`67.6 MiB` vs FEX's `26.3 MiB`) and 27% more retired branches.**

Specifically, across identical 3×1000-tick Factorio runs (`454 G` vs `451 G` retired instructions — within **+0.6%** of each other!):

| Hardware PMU Counter | Native ARM64 | FEX (`armada-proton`) | Armor (`proven`, warm) | Armor vs FEX |
| --- | ---: | ---: | ---: | ---: |
| Best 1000-tick run (ms) | 5,152 | 8,257 | 10,085 | **+22.1%** |
| Retired instructions | 149.0 G | 450.9 G | 453.8 G | +0.6% |
| CPU cycles | 118.7 G | 205.4 G | 216.8 G | +5.6% |
| **Backend stalls (`stall_backend`)** | — | **78.6 G** | **78.3 G** | **−0.4% (tied!)** |
| **Frontend stalls (`stall_frontend`)** | — | **39.5 G** | **63.3 G** | **+60.1% (+23.7 G cycles!)** |
| **iTLB page walks (`itlb_walk`)** | — | **25.8 M** | **711.9 M** | **27.6×** |
| **iTLB refills (`l1i_tlb_refill`)** | 2.6 M | 4.8 M | 191.0 M | **39.5×** |
| **L1I refills (`l1i_cache_refill`)** | 16.7 M | 96.3 M | 186.2 M | **1.93×** |
| **L1I long-latency misses (`l1i_cache_lmiss`)** | — | 46.2 M | 74.7 M | **1.62×** |
| **Retired branches (`br_retired`)** | 29.3 G | 56.0 G | 71.2 G | **+27.2%** |
| Branch mispredictions (`br_mis_pred`) | 235.5 M | 331.2 M | 315.8 M | **−4.7% (Armor wins)** |
| L1D refills (`l1d_cache_refill`) | 2,333 M | 2,275 M | 1,717 M | **−24.5% (Armor wins)** |
| L2D refills (`l2d_cache_refill`) | 1,341 M | 1,105 M | 790 M | **−28.6% (Armor wins)** |
| dTLB walks (`dtlb_walk`) | — | 197.3 M | 191.5 M | −3.0% (Armor wins) |
| Executable JIT RSS (`/proc/pid/smaps`) | 0 MiB | **26.3 MiB** (22.5 MiB THP) | **67.6 MiB** (67.6 MiB THP) | **2.57×** |

Look at those numbers:
1. **Armor's backend is already as fast as FEX's** (`stall_be` 78.3 G vs 78.6 G, L1D/L2D misses 25–29% *lower*, branch mispredictions 4.7% *lower*).
2. **100% of the cycle deficit is in `stall_frontend`: +23.7 billion frontend-stall cycles** (out of +11.4 G net total cycles — meaning Armor's data/branch execution actually beats FEX on the backend, and the frontend is giving it all back plus 17%).
3. **Why is `itlb_walk` 27.6× higher (`712 M` vs `25.8 M`) even though all 67.6 MiB of Armor's arena is backed by 2 MiB THP?**
   - **34 active 2 MiB huge pages** (`67.6 MiB / 2 MiB = 34` iTLB entries) vs **13 active 2 MiB pages** for FEX (`26.3 MiB / 2 MiB`).
   - Worse: Armor's arena (`cache.rs:WINDOW = 1 MiB`) packs **hot code up from the start and cold stubs down from the end of every 1 MiB window**. For Factorio's `119,421` regions:
     - `hot_kb = 24,151 KiB` (~207 B/region, including 16 B header + 24–40 B prologue)
     - `cold_kb = 39,118 KiB` (~335 B/region — **62% of the entire code arena is cold stubs interleaved every 1 MiB**)
   - So the 24 MiB of hot code is **diluted across ~64 MiB of virtual address space (33–34 separate 2 MiB TLB entries)** instead of living contiguously in **~12 2 MiB TLB entries**. Every 1 MiB window has ~380 KiB hot + ~640 KiB cold, pushing the hot working set past Oryon's L2 iTLB huge-page capacity (`712 M` walks).
   - Furthermore, cold-cache Armor (`ARMOR_CACHE=0`) had **24% fewer iTLB walks (`537 M` vs `710 M`)** than warm `.armorcache`, because on-demand JIT packs hot tick-loop regions next to each other temporally, whereas warm `.armorcache` loads all `119,421` regions (including startup/map-load code) together, scattering hot tick-loop code across all 33 huge pages.
   - And Armor has **+27.2% more retired branches (`71.2 G` vs `56.0 G`)** and **1.93× L1I refills (`186 M` vs `96 M`)**, from smaller regions, per-region prologues (`40–56 B × 119k = 5.5 MiB`), and indirect `blr` RAS-push calls.


---

## 2. Full Diagnostic Evidence (All Hypotheses Tested)

### 2.1 Runtime health & PE inspection (`diag1`)
- **`factorio.exe` PE `LOAD_CONFIG`:** size `0x140`, `VolatileMetadataPointer = 0x0` (no MSVC `/volatileMetadata`).
- **Armor startup banner (`ARMOR_SHIM_QUIET=0`):**
  ```text
  armorshim[32:36] armor: lse=1 lse2=1 lrcpc2=1 flagm=1 flagm2=1 frintts=1 afp=1 barrier=membarrier selftest=ok links=1 cache=1
  ```
  - All hardware features detected (`lse2`, `lrcpc2`, `flagm2`, `frintts`, `afp`).
  - `barrier=membarrier` (NOT `BarrierMode::Fence`).
  - `flushes=0`, `smc_faults=0`, `x87_top_misses=0`, `unaligned=71` cold / `0` warm (`unaligned_loaded=71`, `unaligned_retried=0`), `checked_pages=0`, `st_compiles=0` (Factorio is multi-threaded from early startup).
  - Warm `.armorcache` hit rate: **99.99%** (`disk_loaded=119,421`, `compiles=14`, `disk_load_ms=1125 ms`).
  - Cold compile (`ARMOR_CACHE=0`): `119,868` compiles in `5.24 s` (`max 5 ms`), `unlinks=4,224` (from the 71 unaligned re-translations), `hot_kb=24,370`, `cold_kb=39,519`.
- **Conclusion:** Zero runtime bugs, zero SMC/unaligned storms, zero `membarrier` fallback.

### 2.2 TSO, `max_insts`, and feature-knob ablations (`diag1`, `diag2`, `diag3`)

Every run below is 3×1000 ticks, Performance profile, identical checksum `3032546987`.

| Suite | Case | Best 1k-tick (ms) | UPS (best) | All 3 runs (ms) | Cycles | Instr | IPC | Takeaway |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| `diag1` | `fex-default` | 8,059 | 124.1 | 8700, 8059, 8218 | 204.8 G | 450.4 G | 2.20 | FEX baseline |
| `diag1` | `fex-notso` (`TSOEnabled=0`) | 8,113 | 123.3 | 8167, 8223, 8113 | 199.5 G | 420.9 G | 2.11 | **TSO costs FEX only ~2.6% cycles / ~0–1% UPS** on Oryon |
| `diag1` | `fex-maxinst64` (`MaxInst=64`) | 8,407 | 118.9 | 8630, 8407, 8661 | 214.0 G | 478.7 G | 2.24 | Shrinking FEX to 64 insts costs **+4.5% cycles / −4.2% UPS** |
| `diag1` | `armor-proven` (warm) | 9,755 | 102.5 | 10032, 9755, 10046 | 215.3 G | 455.1 G | 2.11 | Warm Armor baseline |
| `diag1` | `armor-game` (warm) | 9,685 | 103.3 | 9905, 10109, 9685 | 214.6 G | 454.4 G | 2.12 | Warm `game` ≈ `proven` (no regression once warm) |
| `diag2` | `proven-base` (`CACHE=0`) | 9,990 | 100.1 | 10173, 9990, 10124 | 235.5 G | 509.8 G | 2.16 | Cold Armor baseline |
| `diag2` | `ARMOR_PDATA=0` | 9,720 | 102.9 | 10415, 9720, 10052 | 233.1 G | 505.4 G | 2.17 | `.pdata` frame proofs neutral/noise on Factorio |
| `diag2` | `ARMOR_INLINE_RAS=0` | 10,037 | 99.6 | 10277, 10356, 10037 | 250.6 G | 521.4 G | 2.08 | Inline RAS saves **~6.4% cycles** |
| `diag2` | `ARMOR_IC=0` | 10,000 | 100.0 | 10369, 10069, 10000 | 237.0 G | 517.2 G | 2.18 | IC saves ~1.5% instr |
| `diag2` | `ARMOR_L1_INDIRECT=0` | 9,683 | 103.3 | 10113, 9856, 9683 | 234.8 G | 509.7 G | 2.17 | L1 indirect neutral (slightly smaller code without it) |
| `diag2` | `ARMOR_LOOPS=0` | 10,020 | 99.8 | 10545, 10020, 10177 | 238.3 G | 537.8 G | 2.26 | In-region loops save 5.5% instr / ~1.2% cycles |
| `diag2` | `ARMOR_TSO=strict` | 10,270 | 97.4 | 10848, 10270, 10287 | 248.5 G | 544.3 G | 2.19 | Stack/proven TSO relaxation saves ~5.5% cycles |
| `diag3` | `exp-proven-64` (`CFG 24/2048`) | 10,094 | 99.1 | 10203, 10250, 10094 | 235.9 G | 510.6 G | 2.16 | Larger CFG caps grow `hot_kb` `24.4→25.7 MiB` |
| `diag3` | `exp-proven-256` (`CFG 24/2048`) | 9,705 | 103.0 | 10150, 9705, 9921 | 235.4 G | 511.9 G | 2.17 | ~+2–3% UPS, but `hot+cold` grows `63.9→69.3 MiB` |
| `diag3` | `exp-proven-500` (`CFG 24/2048`) | 9,771 | 102.3 | 10023, 9979, 9771 | 236.5 G | 513.7 G | 2.17 | Same region count (114k vs 114k); compile `5.2→7.5 s` |
| `diag3` | `exp-plain-64` (`UnsoundPlain`) | 9,804 | 102.0 | 10098, 9804, 10728 | 236.6 G | 511.6 G | 2.16 | **Dropping ALL TSO on Armor gains ~0% cycles** |
| `diag3` | `exp-plain-256` (`UnsoundPlain`) | 9,522 | 105.0 | 10661, 9522, 9968 | 239.5 G | 523.3 G | 2.18 | Confirms Oryon `ldapur`/`stlur` is NOT the bottleneck |

**Key conclusions from `diag1`–`diag3`:**
1. **TSO is NOT the Factorio bottleneck on Oryon.** Turning off *all* TSO (`Policy::UnsoundPlain` on Armor, `TSOEnabled=0` on FEX) changes total cycles by 0–2.6%. Oryon's hardware LRCPC2 (`ldapur`/`stlur`) is nearly free on Factorio's pointer-chasing workload.
2. **Raising `max_insts` / `MAX_CFG_BLOCKS` alone helps only ~2–3%** because it *expands* the code footprint (`hot_kb` `24.4 → 26.7 MiB`, `cold_kb` `39.5 → 42.6 MiB`) on a workload that is already choking on iTLB/L1I capacity. Regions only fell `119.9k → 114.0k` (−4.9%), because Factorio's functions are short, branch-heavy, and full of `CALL`s (each `CALL` ends a region in Armor's frontend).
3. **Why warm `armor-game` matched `armor-proven` here:** once warm, both emit essentially identical code on scalar-heavy Factorio (`455.1 G` vs `454.4 G` instructions, `9.75` vs `9.68 s` best).


### 2.3 Hot RIP profile & codegen inspection (`ARMOR_SAMPLE_RIP=1` + `llvm-mc`)

The top sampled Factorio RIPs (`4,857` samples, 100% inside `factorio.exe`) are flatly distributed — top 8 RIPs account for only ~17% of samples (classic huge-working-set C++ simulation: transport belts, inserters, entity updates, allocator):
- `0x2047d0` (3.3%), `0x205180` (3.2%), `0x204b4d` (3.1%), `0x3ff3a2` (1.9%), `0x3fd4be` (1.5%), `0x48fc90` (1.5%), `0x20ca38` (1.5%), `0x3fe9f1` (1.5%).
- Translating those 10 hot RIPs with `armor-core` (`spills=0` on all 10!) showed:
  - **154–230 A64 instructions (616–920 B)** for the top regions, with **22–41 branches** each.
  - **Redundant codegen bloat spotted immediately in `0x2047d0`, `0x204b4d`, and `0x117f66b`:**
    1. **Stack-pointer adjustment emitted twice per `push`/`sub rsp`**:
       ```asm
       sub x11, x9, #8
       sub sp, x9, #8
       stlur x27, [x9, #-8]
       sub x11, x11, #8
       sub sp, x9, #16
       stlur x26, [x9, #-16]
       sub x10, x11, #136
       sub sp, x9, #152
       ```
       `sub x11` is dead (`sp` is already updated from `x9`!), AND `push rbx; push rdi; sub rsp, 0x88` emits 3 separate `sub sp` instructions instead of coalescing `sp` updates (6 instructions → 3–4).
    2. **Direct `CALL` overhead (`0x204b4d`, `0x117f66b`):** every guest `call` emits 10+ instructions for pushing RIP + materializing dead flags (`strb w11, [x28,#200]; eor; eor; strb; cmp; cset; cmn; rmif`) + `ldr x16,[x28,#1608]; blr x16` (indirect RAS push glue!) + `bl <cold_stub>; b <next>`.
    3. **Dead flag materialization before `CALL`:** `0x204b4d` and `0x117f66b` materialize PF/AF/CF into `[x28, #200/201]` right before a Windows x64 `call` (ABI guarantees flags are caller-clobbered / dead across `CALL`).
    4. **Per-region fixed overhead:** every one of the 119,421 regions gets a `16 B` header + `24–40 B` prologue (`~5.5 MiB` inside `hot_kb`) + cold exit stubs (~`335 B`/region = **`39.1 MiB` of `cold_kb`**).

### 2.4 Why `itlb_walk` is 27.6× higher (`diag5`, `diag6`, `smaps3`)

Comparing `/proc/<pid>/smaps` of `factorio.exe` while actively running ticks:
- **FEX:** two RWX code arenas (`16 MiB` + `32 MiB`), total RSS **`26,300 KiB` (`25.7 MiB`)**, of which **`22.5 MiB` (11 × 2 MiB THP)** is huge-paged.
- **Armor:** one `1 GiB` RWX code arena (`7ffebe000000-7ffefde00000`), total RSS **`67,584 KiB` (`66.0 MiB`)**, **100% backed by 33 × 2 MiB THP** (`AnonHugePages=67584 kB`).
- **`diag6` THP & cache-order sweep:**
  - `armor-warm-thp1` (`CACHE=1 THP=1`): `9,865 / 9,871 / 9,945 ms`, `215.1 G` cycles, `itlb_walk=709.9 M`, `l1i_refill=182.3 M`.
  - `armor-warm-thp0` (`CACHE=1 THP=0`): `10,791 / 10,876 / 10,033 ms`, `232.4 G` cycles (**+8.0% cycles**), `itlb_walk=722.0 M`, `l1i_refill=186.8 M`.
  - `armor-cold-thp1` (`CACHE=0 THP=1`): `10,397 / 9,937 / 9,865 ms`, `234.8 G` cycles (includes 5.2 s cold JIT), **`itlb_walk=537.0 M` (−24% vs warm)**.
- **Interpretation:** Even with 2 MiB THP active on all 66 MiB, Armor's hot code spans **33 distinct 2 MiB huge pages** (64 × 1 MiB windows interleaved with 39 MiB of cold stubs). That sits just past Oryon's L2 iTLB huge-page capacity (likely 16–32 entries), causing continuous capacity thrashing (`710 M` walks). Warm `.armorcache` makes it 32% worse than cold JIT because it loads startup/map-load regions alongside simulation regions across all 33 huge pages. FEX's entire JIT cache fits in **13 × 2 MiB pages** (`25.7 MiB`), staying inside the L2 iTLB (`25.8 M` walks — **27.6× fewer**).

### 2.5 Stage 2 CLI diagnostics (`c-ray 8t` & `STREAM`)

1. **`c-ray 8t` (`cray_diag2.sh`) — mystery solved:**
   - On a heavier 40-sample scene, **Armor crushes FEX on 8 threads too**:
     - `native 8t`: `193 ms` render (`206 ms` wall), `2.56 G` cycles.
     - **`armor-proven 8t`: `376 ms` render (`727 ms` wall), `5.27 G` cycles (`−50%` cycles vs FEX).**
     - **`armor-game 8t`: `318 ms` render (`649 ms` wall), `5.01 G` cycles (`−53%` cycles vs FEX).**
     - `fex 8t`: `643 ms` render (`704 ms` wall), `10.63 G` cycles.
   - Steady-state 8-thread scaling in Armor is **4.55×** (`1.71 s → 376 ms`), matching native (**4.24×**) and beating FEX render throughput by **1.71×–2.02×**.
   - **Why Stage 2 showed `+137%` wall on the 5-sample scene:** `armor-linux` spends **~100–200 ms in startup/compile + `sys_ns` (`99–137 ms` kernel time vs FEX's `8–20 ms`)**, which dwarfed the 77 ms 5-sample render (`77 ms render + 197 ms overhead = 274 ms wall`).
2. **`STREAM` (`stream_tso.sh`) — mystery solved:**
   - `Triad` memory bandwidth is **identical** across all four (`46.0–46.3 GB/s`; `ARMOR_TSO=game` gives `46.05 GB/s`, `290 ms` vs `299 ms` proven).
   - The +22% wall gap (`290 ms` vs FEX `251 ms` vs native `230 ms`) is **entirely `sys_ns`: `74–84 ms` on Armor vs `36 ms` on FEX / `40 ms` on native** — `armor-linux` process startup / syscall overhead on a short 230 ms run, not TSO.


---

## 3. Prioritized Optimization Roadmap (`armor-optim`)

Ordered strictly by **expected impact / engineering effort** based on our PMU and profiler measurements. Target: close and beat FEX on Factorio (**`100 → 125+ UPS`**, `+25%` or more) while shrinking code-cache RAM by >2× and cutting `armor-linux` startup `sys_ns`.

### Priority 1 — Separate Hot and Cold Arenas (Eliminate 1 MiB Window Interleaving) — **TESTED & REFUTED (2026-12-24)**
- **Experiment executed:** Implemented full 64 MiB hot/cold window split (`WINDOW = 64 MiB`, deduplicated hot→cold `b` trampolines for conditional branches, hot-tail IC literals, `adrp+add` cold→hot site addresses, prologue `cbnz`→`b slow`, `CODEGEN_REV=19`, all 282 unit tests passing, Factorio checksum `3032546987` verified), plus two control builds (`nosplit` contiguous regions, and `sideexit` keeping `lower.rs:3202` early side-exits inline in hot code).
- **Measured PMU results on `odin3` (Factorio 3×1000 ticks, Performance profile):**

| Build | Best 1k-tick (ms) | Cycles | `stall_fe` | `itlb_walk` | `l1i_refill` | `br_retired` | `hot_kb` / `cold_kb` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `fex-default` | 8,350 | 204.8 G | 37.3 G | **27.0 M** | 93.0 M | 55.9 G | 26.3 MiB total |
| `armor-base-warm` (1 MiB win) | 9,721 | 215.3 G | 60.6 G | 712.0 M | 180.9 M | 71.1 G | 24.2 / 39.1 MiB |
| `armor-m1-warm` (64 MiB win) | 9,910 | 218.0 G | 62.0 G | **1,895.2 M (+2.66×!)** | 179.8 M | 73.8 G | 24.5 / 40.2 MiB |
| `base-cold` (1 MiB win) | 9,838 | 235.5 G | 63.8 G | 545.1 M | 232.2 M | 83.8 G | 24.4 / 39.5 MiB |
| `nosplit-cold` (inline cold) | 9,819 | 245.5 G | 63.2 G | 551.6 M | 301.1 M | 89.2 G | 24.4 / 39.5 MiB |
| `sideexit-cold` (inline side-exit) | 9,953 | 236.0 G | **61.7 G** | **532.3 M** | **221.0 M (−4.8%)** | 83.3 G | 25.4 / 38.5 MiB |
| `base-ras0` (`ARMOR_INLINE_RAS=0`) | 11,009 | 263.1 G | 71.8 G | **2,246.1 M (+4.1×!)** | 219.4 M | 92.3 G | — |

- **Critical new insight (why `itlb_walk` jumped 2.66× with 64 MiB windows and 4.1× with `INLINE_RAS=0`):**
  1. **The "cold" slab is NOT actually cold during Factorio execution!** Factorio takes **early side-exits** (`lower.rs:3200`, placed in `TrapBegin..TrapEnd` = cold!) and **polymorphic indirect-branch L1 probes** (`ic_l1_cold`, placed in `self.stubs` = cold!) continuously on hot ticks.
  2. When hot and cold were separated by 64 MiB (`armor-m1`), every jump into a hot side-exit or `ic_l1_cold` jumped ~40 MiB away into a *different* 2 MiB huge page and then jumped back — **2.66× MORE `itlb_walk`s (`1.90 B` vs `712 M`)** and +2.6 G extra branches from the trampolines!
  3. Moving just the `lower.rs:3200` early side-exits back into the hot stream (`sideexit-cold`) **immediately reduced `stall_fe` (−2.1 G), `l1i_refill` (−11.2 M / −4.8%), and `itlb_walk` (−13 M)** even though `hot_kb` grew by 1 MiB.
  4. **Even bigger smoking gun (`base-ras0`):** disabling `ARMOR_INLINE_RAS` jumped `itlb_walk` by **+1.70 BILLION walks (`545 M → 2,246 M`, +4.1×)** while `l1i_refill` actually *dropped*! That means **`itlb_walk` on Oryon is being massively amplified by indirect branches / `br`/`ret`/glue bounces or crossing between `glue` (in 4 KiB pages at `lo - 4096`) and the 2 MiB THP arena**, OR Oryon's iTLB hardware prefetcher / huge-page predictor penalizes frequent jumps between the glue page (`GLUE_AREA = 4096` at the start of the `code_mem` VMA, which cannot be 2 MiB THP-aligned!) and the arena!
     - **WAIT — check `armor.rs:hugepage_advise`:** `code_mem` starts with `GLUE_AREA = 4096`, and `lo = (addr + 2 MiB - 1) & !(2 MiB - 1)` skips the first partial 2 MiB page! Every glue routine (`glue.ret`, `glue.ras_push`, `glue.l2_probe`, `glue.indirect_exit`, `glue.arm_fp`) lives on a **4 KiB non-THP page**, AND every `br`/`ret` across the 64 MiB arena or into glue triggers page walks!
- **Decision:** Discard the 64 MiB hot/cold split (`odin3-optim` deleted; branch clean).
- **Follow-up branch-type PMU breakdown (`br_diag.sh`, Factorio 3×1000 ticks, Performance, warm cache) — ROOT CAUSE PROVED:**

| Hardware PMU Counter | FEX (`armada-proton`) | Armor (`proven`, warm) | Delta (Armor − FEX) |
| --- | ---: | ---: | ---: |
| Retired instructions | 450.6 G | 453.4 G | +2.8 G (+0.6%) |
| CPU cycles | 205.6 G | 221.4 G | +15.8 G (+7.7%) |
| Frontend stalls (`stall_frontend`) | 31.9 G | 53.2 G | **+21.3 G (+66.8%)** |
| Frontend stall slots (`stall_slot_frontend`) | 290.6 G | 415.2 G | **+124.6 G slots** |
| **Total branches (`br_retired`)** | **55.86 G** | **71.08 G** | **+15.21 G (+27.2%)** |
| **Direct/cond branches (`br_immed_retired`)** | **48.92 G** | **65.72 G** | **+16.80 G (+34.3%)** |
| Return branches (`br_return_retired`) | 4.56 G | 4.58 G | +0.02 G (+0.4% — tied) |
| Non-return indirect (`br`/`blr`, derived) | 2.38 G | 0.78 G | **−1.60 G (−67%, Armor wins)** |
| Branch mispredictions (`br_mis_pred_retired`) | 328.1 M | 311.9 M | **−16.1 M (−4.9%, Armor wins)** |

- **Why `itlb_walk` was a red herring and `br_immed_retired` is the real bottleneck:**
  - Tripling `itlb_walk` in M1 (`+1.18 B` walks) only added `+1.39 G` `stall_fe` cycles (~1.2 cycles/walk — Oryon's `itlb_walk` counts speculative/prefetcher walks, not 20-cycle page-table stalls). Similarly, increasing `l1i_refill` by +30% in `nosplit-cold` added 0 `stall_fe`.
  - Meanwhile, **100%+ of Armor's +15.2 B branch surplus is `+16.80 B` extra direct/conditional branches (`br_immed_retired`)** (Armor actually beats FEX by 3× on indirect `br`/`blr` and by 4.9% on mispredictions!).
  - With **4.58 billion guest `CALL`/`RET` pairs** in the 3×1000-tick run, Armor's exact `+16.80 B` surplus decomposes cleanly into four concrete codegen mechanisms:
    1. **`inline_ras_ret` double branch (`lower.rs:15024, 15034`):** emits BOTH `cbnz x9, slow` (4.58 B) AND `cbz lr, slow` (4.58 B) = **9.16 B** `br_immed` branches. The second `cbz lr, slow` exists only to guard slot-0 `{RAS_EMPTY, 0}` on X64; initializing slot 0's host pointer to a 2-instruction `ras_underflow` stub (`add x23, x23, #16; b glue.ret`) eliminates **4.58 B branches** (27% of the surplus) with zero soundness loss!
    2. **`CALL` continuation trampoline (`cont: b next_region`, `lower.rs:12697`):** because Armor ends regions at every `CALL`, every single `ret x30` lands on an unconditional `b next_region` (**~4.3 B** extra taken branches + BTB entries). Continuing regions past `CALL` (or pushing `next_region` directly / leaf inlining) removes both the `cont:` jump and the extra `fp_entry` check on `is_call_cont` (`cache.rs:5365`).
    3. **Per-region prologue checks (`poll_entry` `cbnz` + `fp_entry` `cbz`):** entered on every backward branch/call and every `is_call_cont` / FP transition (**~2–3 B** `br_immed` branches).
- **Tier-1 prototype tested (`odin3-tier1`: drop `cbz lr, slow` via `glue.ras_underflow` sentinel + inline `lower.rs:3200` side-exits; paired ABBA warm-cache Factorio 3×1000 ticks, checksum `3032546987`):**

| Case | Wall (s) | Cycles | Instr | `br_retired` | `br_immed` | `stall_fe` | `l1i_refill` | `hot_kb` / `cold_kb` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `base-warm-1` | 64.83 | 219.3 G | 454.0 G | 71.19 G | 65.83 G | 54.56 G | 178.7 M | 24.0 / 38.9 MiB |
| `base-warm-2` | 65.21 | 218.8 G | 454.5 G | 71.30 G | 65.91 G | 54.91 G | 179.4 M | 24.0 / 38.9 MiB |
| `t1-warm-2` | **63.98** (−1.6%) | 219.9 G (+0.4%) | **450.6 G (−0.8%)** | **67.23 G (−4.0 B)** | **61.84 G (−4.0 B)** | 55.98 G (+1.2 G) | **166.9 M (−6.8%)** | 24.9 / 37.9 MiB |

- **Takeaway (why −4.0 B not-taken branches didn't move `stall_fe`):**
  - Removing `cbz lr, slow` cleanly cut **`4.0 billion` instructions and `4.0 billion` `br_immed` branches** (`65.9 → 61.8 B`) and inlining side-exits cut `l1i_refill` by **−6.8%** (`179 → 167 M`), yet **`stall_fe` did NOT drop** (`54.7 → 56.0 G`) and cycles stayed flat (`219.0 → 219.9 G`)!
  - Why? **`cbz lr, slow` is a *not-taken* conditional branch** — on Oryon's 8-wide frontend, a predicted *not-taken* branch costs 0 fetch-redirect bubbles! What actually causes `stall_frontend` (`+21.3 G` vs FEX) is **TAKEN branches** (`b` / `bl` / `b.cond` taken / `ret`) — every *taken* branch ends the fetch block and injects a fetch-target bubble (or BTB capacity miss across Armor's `24.0 MiB` hot + `38.9 MiB` cold = `63 MiB` working set vs FEX's `26 MiB`).
  - That narrows the **only** changes that can actually close the `+21.3 G` `stall_fe` gap to things that eliminate **taken** branches and shrink the total executed code footprint:
    1. **Eliminate the `cont: b next_region` taken branch after every `CALL`** (`~4.3 B` *taken* unconditional branches + 4.3 B extra BTB redirects + `is_call_cont` prologue entry) by compiling regions past direct `CALL`s or inlining small leaf callees.
    2. **Eliminate `poll_entry` / `fp_entry` prologue overhead** (`40–56 B/region × 119k = 5.5 MiB` of dead/rare bytes inside the hot L1I/BTB stream) and shrink total translated code (`63 MiB → ~26–30 MiB` like FEX) via larger multi-block / multi-call regions.
  - Note: both of those are multi-day structural compiler changes in `armor-core` / `armor-runtime` (not small peepholes). Reverted `odin3-tier1` cleanly; keep the `ras_underflow` idea as a clean `-1 insn / -1 branch` cleanup whenever touching `inline_ras_ret`, but don't expect it to move Factorio UPS on its own.

### Priority 2 — Shrink Per-Region Code Footprint (`hot_kb` 24→16 MiB & `cold_kb` 39→15 MiB)
- **Target gap:** **`l1i_cache_refill` 186 M → ~110 M**, **`br_retired` 71.2 G → ~58 G**, expected **+6% to +10% Factorio UPS** (stacks with Priority 1).
- **Concrete changes:**
  1. **Move `HEADER` (16 B) + `PROLOGUE` (24–40 B) out of the hot instruction stream (`cache.rs`, `glue.rs:88-104`):**
     - Currently every region puts **40–56 B** of header/prologue directly before `entry` inside `hot_kb` (`5.5 MiB` = 23% of `hot_kb`!). Linked branches jump straight to `entry`, yet those 40–56 cold bytes pollute every 64 B L1I cache line.
     - Move `PROLOGUE` (`b slow`, `arm_fp_stub`, `poll_entry`, `fp_entry`) to the Cold sub-region and look up `RegionInfo` via a compact out-of-band address index (binary search / 2-level table on `entry`, already used for fault mapping) instead of an inline 16 B header. Result: **~5.5 MiB (−23%) removed from `hot_kb`** and denser L1I lines.
  2. **Eliminate dead flag materialization before `CALL` (`frontend/mod.rs`, `lower.rs`):**
     - `0x204b4d` and `0x117f66b` emit 6–8 instructions (`strb [x28,#200]; eor; eor; strb [x28,#201]; cmp; cset; cmn; rmif`) to save PF/AF/CF right before a guest `CALL`.
     - Extend `entry_flags_live` / cross-region flag liveness across `CALL` edges (or lazily skip dead flags when target clobbers flags — almost 100% of Win64 ABI functions).
  3. **Coalesce `push`/`pop`/`sub rsp` stack adjustments (`lower.rs` / `opt`):**
     - In `0x2047d0`, `push rbx; push rdi; sub rsp, 0x88` emits 3 `sub sp` instructions plus 2 dead `sub x11` instructions. Fold consecutive SP decrements and DCE the dead temporaries (saves 3–5 instructions per function prologue).
  4. **Eliminate indirect `blr x16` RAS-push at every guest `CALL` (`ec.rs`, `lower.rs`, `glue.rs`):**
     - Every guest `CALL` currently executes `ldr x16, [x28, #1608]; blr x16` (indirect call to `W_GLUE_RAS_PUSH`) + `bl` to target — two extra host branches per call, driving a major share of Armor's **+15.2 G extra retired branches** (`71.2 G` vs FEX `56.0 G`).
     - Replace with a direct `bl` to an island veneer or a 4-instruction inline circular-buffer RAS push (or hardware `bl`/`ret` matching where safe).
  5. **Compress `cold_kb` (`39.1 MiB`, 335 B/region):**
     - Deduplicate/compress unlinked exit stubs (`adr + movz/movk + b`) using a compact per-region/per-block metadata table or shared dispatch stub so `.armorcache` shrinks from 88 MB to ~25–30 MB and cold-arena RSS drops by >25 MiB.


### Priority 3 — Profile-Guided / Execution-Order `.armorcache` Layout
- **Target gap:** **`itlb_walk` extra +32% penalty on warm cache (`710 M` warm vs `537 M` cold)**, expected **+2% to +4% Factorio UPS** on warm runs (improves L1I/L2I spatial locality even after Priority 1).
- **Root cause (`diag6`):**
  - Warm `.armorcache` (`119,421` regions) loads and publishes every cached region upfront in bulk order, interleaving one-shot startup/map-deserialization blocks right between hot tick-loop blocks.
  - Cold JIT (`ARMOR_CACHE=0`) naturally compiles startup blocks first and tick-loop blocks together later, producing 24% fewer `itlb_walk`s (`537 M` vs `710 M`).
- **Concrete design:**
  1. **Lazy / demand-published `.armorcache` (or 2-tier hot/warm loading):** Index `.armorcache` records by RVA on load, and **only copy/publish a region into the Hot code arena on first execution miss** (or publish in execution-heat order using a 1-bit hotness flag recorded at `ProcessTerm`, placing linked/gameplay regions first and startup-only regions last).
  2. Bonus: lazy publish from `.armorcache` also cuts `disk_load_ms` (`1,125 ms`) and avoids polluting the hot arena with unused code when switching saves.

### Priority 4 — Region / CFG Scope Expansion (Re-test *After* Priorities 1 & 2)
- **Target gap:** **−5% to −10% retired branches**, **+3% to +5% Factorio UPS** once the code cache no longer overflows the L2 iTLB.
- **Why defer until after P1 & P2:**
  - In `diag3`, raising `max_insts` `64→256` and `MAX_CFG_BLOCKS` `8→24` gave +2.9% UPS (`100.1 → 103.0 UPS`) *despite* adding `+5.4 MiB` to the already-thrashing arena (`63.9 → 69.3 MiB`).
  - Meanwhile, shrinking FEX from `MaxInst=500 → 64` (`diag1`) cost FEX **−4.2% UPS (`124.1 → 118.9`)** and **+6.3% instructions (`450 G → 479 G`)**, proving larger regions pay off once the iTLB fits.
  - In Factorio, the real region-size limiter was **stopping regions at every direct `CALL`** (raising `max_insts` only reduced regions `119.9k → 114.0k`).
- **Concrete design (after P1/P2):**
  1. **Small-callee inlining (1-level, ≤16 guest instructions, leaf functions):** Factorio's C++ entity/belt/vector getters are tiny leaf functions called millions of times per tick. Inlining leaf callees ≤16 insts (via the existing `FetchSpanFn` superblock mechanism) eliminates both the `CALL`+`RET` RAS push/pop branches and exit overhead while cutting total region count.
  2. Re-tune `max_insts` (`128` or `256`) and `MAX_CFG_BLOCKS` (`16`) once Hot/Cold are split.

### Priority 5 — `armor-linux` Process Startup & Syscall Overhead (`c-ray 8t` & `STREAM`)
- **Target gap:** **`c-ray 8t` short-run wall `274 ms → ~120 ms`**, **`STREAM` wall `290 ms → ~240 ms`** (`sys_ns` `84–137 ms → ~20–35 ms`).
- **Root cause (`cray_diag2`, `stream_tso`):**
  - Steady-state 8-thread `c-ray` compute in Armor is already **1.71×–2.02× faster than FEX** (`376/318 ms` vs `643 ms`), and `STREAM` Triad bandwidth is tied (`46.1 GB/s`).
  - The Stage 2 CLI wall regressions came from **`sys_ns` = 74–137 ms** on `armor-linux` vs **8–36 ms** on FEX.
- **Concrete investigation & fix:**
  1. Instrument syscall counts & wall time inside `crates/armor-linux/` (`mprotect`, `mmap`, `membarrier`, `futex`, `rt_sigprocmask`) on `stream` and `c-ray 8t`.
  2. Likely culprits: per-4 KiB-page `mprotect` on static ELF `.text` instead of coalesced segment protection; `Cache::code` `SpinLock` yield contention during an 8-thread cold-compile burst; eager arena/THP setup on short-lived binaries.


### Priority 6 — Lower-ROI / Deferred Items (Explicitly *Not* Factorio Bottlenecks)
- **Inline L1 indirect lookup (`ARMOR_L1_INDIRECT`):** In `diag2`, disabling it was slightly *faster* on Factorio (`9,683 ms` vs `9,990 ms` best, same cycles) because it shrank hot code size. Audit hot-code size of inline L1 indirect probes vs a shared glue stub.
- **Multi-block linear-scan RA (`backend/ra.rs`):** All 10 top Factorio RIPs had `spills=0` under Armor's single-pass RA, and Armor's L1D/L2D refills are already **25–29% lower** than FEX's. Defer unless another workload shows heavy spills.
- **Scalar TSO relaxation:** Do **not** chase unsound scalar TSO relaxation for Factorio — Oryon's LRCPC2 makes scalar TSO nearly free (~0–2% total cycles). Keep `Policy::Proven` as the sound default.

---

## 4. Recommended Execution Order & Verification Loop

Each optimization should be developed on a branch in `armor/`, cross-built via `tools/build-armor-dll.sh --standalone` (~25 s fast iteration on `libarm64ecarmor.dll`) or `tools/armor-build.sh` (full bundle), and verified on `odin3` with:

1. **Correctness gate:**
   - `cargo test --workspace` in `armor/`
   - Factorio `--benchmark-sanitize` checksum must remain **`3032546987`** on every run.
   - `armor-linux` guest tests (`t2_libc`, `t4_pthread`, `t5_smc`, `t2_dyn`).
2. **PMU + throughput gate (`perf_event_open` ARMv8 PMUv3 + Factorio 3×1000 ticks, Performance profile):**
   - Track `best_ms` / `UPS`, `cycles`, `instructions`, `stall_fe`, `stall_be`, `itlb_walk`, `l1i_refill`, `br_retired`, and `hot_kb`/`cold_kb`/`exec_RSS`.
3. **Milestone sequence:**
   - **M1 (Audit + P1):** Add `cold_bytes` breakdown counter + implement contiguous **Hot / Cold arena split** (remove 1 MiB interleaving). Target: `itlb_walk < 80 M`, Factorio **~110–116 UPS**.
   - **M2 (P2a):** Move `HEADER` + `PROLOGUE` out of hot stream (`hot_kb` −23%) + peephole `push`/`sub rsp` coalescing + dead flags before `CALL`. Target: `l1i_refill < 130 M`, Factorio **~118–124 UPS (FEX parity)**.
   - **M3 (P2b + P3):** Replace indirect `blr` RAS push with direct/inline RAS + demand/heat-ordered `.armorcache` publish + audit `ARMOR_L1_INDIRECT` hot size. Target: `br_retired < 60 G`, Factorio **≥ 125 UPS (beats FEX)**.
   - **M4 (P4):** Leaf-callee inlining (≤16 insts) + re-tune `max_insts`/`MAX_CFG_BLOCKS` on the un-thrashed iTLB.
   - **M5 (P5):** Profile and cut `armor-linux` `sys_ns` (`84–137 ms → <30 ms`) and re-run the Stage 2 CLI suite (`armor/benchmarks/run.py`) to turn `c-ray 8t` and `STREAM` green.
   - **M6 (Final A/B):** Full 3-block AB/BA Factorio validation via `tools/factorio_bench.py` and update `doc/reports/odin3-armor-factorio.md` + `doc/plans/armor-benchmark.md`.
