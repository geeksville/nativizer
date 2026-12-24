# Armor — x86-64/i386→AArch64 translator on odin3: build, benchmark, game compare, Armada per-title selection

**Date:** 2026-12-24
**Target device:** AYN Odin 3 (Snapdragon 8 Elite "Oryon", 8 cores, max 4089 MHz, Adreno 830,
Armada OS `20261223.840e62f`, kernel 7.2.6, 1920x1080 120 Hz)
**Submodule:** `armor/` → `https://github.com/geeksville/armor` (fork of `https://github.com/turnipos/armor`,
GPL-3.0-only, Rust 1.99.1, edition 2024)
**Related:** `doc/plans/armor-benchmark.md` (Stage 2 findings), `armada/` submodule (per-title
launch path), `doc/plans/eden-fex-crash.md` (FEX pitfalls),
`.clinerules/skills/armor-translator/` (build, prefix swap, diagnostics),
`.clinerules/skills/target-container-build/` (device podman builds),
`.clinerules/skills/perf-capture/` (game capture), `tools/perf_capture.py`.

---

## Goal & scope

Evaluate **Armor** as a replacement for **FEX-Emu** on odin3 and integrate it into Armada as a
per-title option. Five stages, each usable on its own; we may stop at any stage.

| Stage | Deliverable | Stop gate |
| --- | --- | --- |
| 1 | `armor/` submodule builds for odin3; `armor-linux` + both Wine DLLs produced & smoke-run | builds clean, runs x86-64 test binaries on odin3 |
| 2 | Standard C/C++ CLI benchmarks under FEX vs Armor (time, CPU cycles, peak memory) committed in the armor repo | repeatable results table with pinned inputs |
| 3 | **Factorio** FEX vs Armor via armada-proton (Wine ARM64EC: `libarm64ecfex.dll` vs `libarm64ecarmor.dll`), CLI `--benchmark` on the factoriobench map (UPS, cycles, RSS) | both engines complete the CLI benchmark; Armor loaded and compared |
| 4 | (later, optional) Factorio vs **Machlator** (macOS arm64 depot, reference ceiling) | Machlator reference column added |
| 5 | Armada per-title `translator: "armor"` (game-tweaks + launcher + Decky UI) | a title runs under Armor via Armada, switchable back to FEX |

Non-goals: kernel anti-cheat titles (Armor does not support them), AVX-512, x87 f80 precision
(Armor keeps x87 as `f64`), 16 KiB-page hosts, upstreaming Armor itself.

---

## What Armor is (verified from the repo, 2026-12-24)

- Crates: `armor-core` (x86 decode with `iced-x86`, SSA IR, TSO policy, AArch64 lowering),
  `armor-pdata`, `armor-runtime` (code cache, SMC, faults, `.armorcache`), and three frontends:
  `armor-arm64ec` / `armor-wow64` (standalone Wine CPU DLLs) and `armor-linux` (static-PIE ELF runner).
- Toolchain: `rust-toolchain.toml` pins **Rust 1.99.1**, components `rustfmt`/`clippy`, targets
  `arm64ec-pc-windows-msvc`, `aarch64-pc-windows-msvc`. `armor-linux` additionally needs
  `aarch64-unknown-linux-musl` (its `build.sh` runs `rustup target add`).
- `armor-linux` build: `crates/armor-linux/build.sh [OUT]` → static-PIE, stripped, byte-reproducible,
  self-checked (ET_DYN, EM_AARCH64, no PT_INTERP, lowest PT_LOAD at 0; linker wrapper
  `crates/armor-linux/tools/static-pie-ld.sh` uses `rust-lld` from the rustup sysroot).
  Usage: `armor-linux [--rootfs DIR] [--strace] [--argv0 NAME] [--] <elf> [args...]`.
  Static binaries run **without** a rootfs; dynamic glibc programs need `--rootfs`.
  `ARMOR_LINUX_CACHE=DIR` enables the persistent `.armorcache`; `ARMOR_STATS=1` prints compile/cache
  counters at exit; `ARMOR_MAPS_CHECK=1` and `ARMOR_SAMPLE=SECS` are extra diagnostics.
- Wine DLLs: `tools/build-armor-dll.sh --standalone [OUT]` → `libarm64ecarmor.dll` (imports only
  `ntdll.dll`, checks 0 `__chkstk` with `llvm-objdump`, checks imports with
  `tools/check-pe-imports.sh`); `crates/armor-wow64/build.sh --standalone [OUT]` →
  `libwow64armor.dll` (imports `ntdll.dll` + `wow64.dll`). Scripts state they build on
  **macOS or Linux**. `verify/wine` has a 29-program x64 + 1 i686 Wine suite.
- Selection API (same as Windows/Wine): copy the DLLs to the prefix `system32` and set registry
  `HKLM\Software\Microsoft\Wow64\amd64` (default) = `libarm64ecarmor.dll` and
  `HKLM\Software\Microsoft\Wow64\x86` = `libwow64armor.dll` (README quick start).
- Knobs: `Knobs::from_env` (`crates/armor-runtime/src/knobs.rs`). `ARMOR_TSO=strict|proven|game`,
  `ARMOR_PROFILE=game` (vector + `REP` TSO relaxed), `ARMOR_VECTOR_TSO`, `ARMOR_MEMCPY_TSO`,
  `ARMOR_STACK_TSO`, `ARMOR_TSO_FORWARD`, `ARMOR_VMETA`, `ARMOR_HW_TSO`, `ARMOR_PDATA`,
  `ARMOR_AVX`, `ARMOR_LOOPS`, `ARMOR_IC`, `ARMOR_STATS`, `ARMOR_SAMPLE_RIP`, `ARMOR_BUILD_TAG`.
  Some switches fall back to `FEX_*` variables, but **`FEX_APP_CONFIG` (Armada's per-game JSON)
  is not read** — per-game Armada settings must be translated to `ARMOR_*` env vars.
- Established results (Armor's own docs, reference only): same-build matched RP6 advantages over
  FEX are ~5–7 % power at equal FPS, better 1 % lows on some titles; faster warm starts via
  `.armorcache`; Linux-frontend `t6_bench` vs QEMU comparison. Its `docs/MATCHED-BENCHMARKS.md`
  defines the paired-evidence protocol we should borrow (pinned hashes, AB/BA schedule, process
  identity proof, medians + paired deltas).

---

## odin3 baseline (what exists today)

- **FEX**: `/usr/bin/FEX` (package `fex-emu-2611^20261111git4f9c1f1`), Config `/usr/share/fex-emu/`,
  rootfs `ArchLinux.sqsh` (1.36 GB) + `ArmadaMesa.sqsh`. Steam's x86-Linux compat tool:
  `/run/media/armada/sd512/steamapps/common/FEX-Emu/` (`fex-compat-tool`, `FEXCompatTool`,
  `usr/bin/{FEX,FEXBash,FEXServer,…}`, `ConfigTemplate.json`) and
  `SteamLinuxRuntime_4-arm64` next to it; `armada-game-launch` sets `FEX_APP_CONFIG` from
  `/usr/share/armada/fex-profiles.json` (`default`/`fast`/`compatible`) using
  `~/.cache/armada-fex/<appid>.<pid>.json`.
- **Armada Proton** (`~/.local/share/Steam/compatibilitytools.d/armada-proton`):
  `files/lib/wine/aarch64-windows/{libarm64ecfex.dll (5.7 MB), libwow64fex.dll (5.2 MB)}` and
  `aarch64-unix/{libarm64ecfex.so, libwow64fex.so}` (71 KB unix stubs). Steam games have per-app
  prefixes at `compatdata/<appid>/pfx`, so per-title emulator selection via the prefix registry is
  naturally isolated per game.
- **Games**: main library has little; `/run/media/armada/sd512` holds 40+ titles, most installed as
  **macOS `.app` depots** for Machlator (Valheim `892970`, Stray `1332010`, Len's Island `1335830`,
  Terraria `105600`, Thronefall `1043810`, Enshrouded `1203620`, …). **Factorio (`427520`) is now
  installed as the Steam Windows depot** (Factorio **2.1.28**, build `27438880`,
  `bin/x64/factorio.exe`, 5.4 GB) and runs through `armada-proton` (compatdata prefix on the SD
  library: `/run/media/armada/sd512/steamapps/compatdata/427520/pfx`); the macOS `.app` depot it
  replaced is no longer installed (Stage 4 would re-download it). Switching a title's Steam depot
  re-downloads that title; never edit files inside `steamapps/common` by hand.
- **Measurement**: `tools/perf_capture.py` (start/snapshot/stop/report), gamescope `stats.pipe`,
  DRM flips, DPU `bw_ctl`, PMIC rails; `armada-power` CLI + `armada-powerd`; thermal
  `cooling_device2` (cpufreq-cpu6); no `perf` binary; `/proc/sys/kernel/perf_event_paranoid = 2`
  (self counters allowed via raw `perf_event_open`); 332 GB free on `/var/home`.
- **Devcontainer**: rustup 1.96 (now also 1.99.1 + clang/llvm for this work), network OK, has
  `gcc` (x86_64 host) and `aarch64-linux-gnu-gcc`; `python3` 3.12.

---

## Stage 1 — Add submodule and build for odin3

### 1.1 Submodule
- `git submodule add https://github.com/geeksville/armor.git armor` (pin to `origin/main`;
  `upstream` remote = `https://github.com/turnipos/armor.git`).
- Local work on submodule branch `odin3` (keep `main` clean for upstream pulls); update the
  superproject gitlink as we go. Record the pinned commit + `rust-toolchain.toml` in this doc and
  in the submodule commit message.
- **Status 2026-12-24:** added at `44e58b8` (`[DOCS] Relicense ARMOR under GPL-3.0-only…`),
  branch `odin3` created.

### 1.2 Build environment (two routes, both validated by the repo's own checks)
- **Cross-build in the devcontainer (x86_64 host)** — fast loop, artifacts only:
  - `rustup toolchain install 1.99.1 --profile minimal --component rustfmt --component clippy`;
    targets `aarch64-unknown-linux-musl`, `aarch64-pc-windows-msvc`, `arm64ec-pc-windows-msvc`.
  - `sudo apt-get install -y clang llvm` (clang for the ARM64EC LoadConfig object,
    `llvm-objdump` for the import/`__chkstk` checks in `tools/build-armor-dll.sh`).
  - `crates/armor-linux/build.sh artifacts/armor-build/<sha>/armor-linux`
  - `tools/build-armor-dll.sh --standalone artifacts/armor-build/<sha>/libarm64ecarmor.dll`
  - `crates/armor-wow64/build.sh --standalone artifacts/armor-build/<sha>/libwow64armor.dll`
  - New helper `tools/armor-build.sh` (mirrors `tools/build-machlator.sh` conventions): checks the
    submodule commit, runs the three scripts, copies into git-ignored `artifacts/armor-build/<sha>/`,
    prints sha256s and writes a small `build-info.json` (commit, toolchain, build tag).
- **Native build + `cargo test --workspace` on odin3** — for the device test suite (CI runs it on
  `ubuntu-24.04-arm`): per `.clinerules/skills/target-container-build/`, a persistent podman Fedora
  44 container with rustup 1.99.1 + clang/llvm, tree at `~/armor-build/armor`, logs under `$HOME`,
  build detached with `systemd-run --user` if long. `armor-linux` cross-built in the devcontainer
  is identical (byte-reproducible by design), so the device container is mainly for
  `cargo test --workspace`, `verify/fex-asm` (needs NASM + FEX unittests) and any ARM64-specific
  test runs.

### 1.3 Smoke tests on odin3
- Deploy `armor-linux` to `~/armor/bin/` (same pattern as `machlator-dev`) and run the repo's
  `crates/armor-linux/guest/` tests built static in the devcontainer with host `gcc -O2 -static`
  (`t2_static`, `t4_static`, `t5_smc`, `t6_bench`), then dynamic ones with a rootfs.
- **Rootfs**: extract FEX's `ArchLinux.sqsh` into `~/armor/rootfs-arch` with `unsquashfs` inside a
  podman container (copy sqsh to `$HOME`, extract there, `:Z` on mounts), or use a pinned small
  Debian/Ubuntu x86-64 rootfs. Record the rootfs provenance/hash; keep it out of `/tmp`.
- Verify `ARMOR_STATS=1` output, `ARMOR_LINUX_CACHE` warm-hit on `/bin/true`, `--rootfs` echo/ls,
  and `t6_bench` (Armor's own Linux benchmark) sanity numbers vs FEX's `FEX t6_bench`.
- Initial Wine-path check (optional in stage 1, required in stage 3): build a tiny x64+i686
  Windows test exe (devcontainer mingw-w64 or the repo's `verify/wine` programs) and run it in a
  scratch prefix using armada-proton's wine with `armor`'s DLLs in `system32` + the `Wow64`
  registry keys; verify the loaded module with `/proc/<pid>/maps` or `ARMOR_STATS=1`.
- Record results + commands in this doc (Stage 1 results) and keep artifacts under
  `artifacts/armor-build/`.

### 1.4 Stage 1 acceptance
- `armor-linux`, `libarm64ecarmor.dll`, `libwow64armor.dll` build clean, hashes recorded.
- `armor-linux` runs static and (with rootfs) dynamic x86-64 programs on odin3; `ARMOR_STATS=1`
  shows translation, no errors.
- `cargo test --workspace` passes in the device container (optional if it takes too long; record).

**Risks**: Rust 1.99.1 vs device kernel features (needs LSE/LSE2/LRCPC2/FlagM — Oryon has them;
AFP present on 8 Elite per Armor's own table); `clang` arm64ec target support on the Ubuntu 24.04
container; SELinux labels on podman mounts (`:Z`); no compiler on the device (only podman);
disk space for rootfs (332 GB free is fine).

### Stage 1 results (2026-12-24)
- Submodule `armor/` at `44e58b8` (`[DOCS] Relicense ARMOR under GPL-3.0-only…`) on branch `odin3`;
  `upstream` remote = `turnipos/armor`.
- Devcontainer toolchain: `1.99.1-x86_64-unknown-linux-gnu` (rustfmt, clippy) + targets
  `aarch64-unknown-linux-musl`, `aarch64-pc-windows-msvc`, `arm64ec-pc-windows-msvc`;
  `clang` + `llvm-objdump` (Ubuntu 24.04 apt).
- Builds (`tools/armor-build.sh` → `artifacts/armor-build/44e58b8/`):
  - `armor-linux`: static-pie ok (ET_DYN, aarch64, no PT_INTERP), 3,260,528 B,
    sha256 `e74eddc8…65aa50`.
  - `libarm64ecarmor.dll`: 2,213,376 B, sha256 `cab0a2e2…92692e4`, imports only `ntdll.dll`,
    pecheck OK, 0 `__chkstk` (clang emits `register X28 is disallowed on ARM64EC` warnings for
    inline asm in the runtime; build passes).
  - `libwow64armor.dll`: 2,231,808 B, sha256 `66c2c92a…b9e6f`, imports `ntdll.dll` + `wow64.dll`,
    pecheck OK, 0 `__chkstk`, 0 FEX names.
- odin3 smoke (`~/armor/bin/`, rootfs `~/armor/rootfs-arch` = unsquashfs of FEX's
  `ArchLinux.sqsh`, 4.4 GB): `t2_libc` PASS, `t4_pthread` PASS (4 threads, 2 M sum), `t5_smc` PASS
  (1000 rewrites), `t2_dyn` + `/bin/echo` + `/bin/sh` (x86_64 uname) PASS with `--rootfs`.
  `armor-linux` `/bin/ls` warm `ARMOR_LINUX_CACHE` → `hit 89.0%`, 3 files saved (10 disk_loaded);
  `/bin/true` is too small to save (0 files).
  `t6_bench`: armor `int 0.147s fp 0.107s vec 0.018s total 0.272s` vs FEX `0.159/0.107/0.018
  total 0.284s` (identical check `4c79d0e6ba74383`); Armor stats 735 compiles on a cold run.
  `cpu_capacity`: cpu6/cpu7 = 1024 (Prime), cpu0–5 = 836.
- Not yet done in Stage 1: device-side `cargo test --workspace` in a podman container (deferred;
  cross-built `armor-linux` is byte-identical to the device build by design), and the initial
  Wine DLL test in a scratch prefix (covered by Stage 3's first task).

---

## Stage 2 — Compute-heavy CLI benchmarks (FEX vs Armor)

**Deliverable lives in the armor repo** on a fork branch (`geeksville/armor`, branch
`odin3-benchmarks`), new subdir **`benchmarks/`**:

```
benchmarks/
├── README.md          # protocol, pinned inputs/hashes, license note (GPL-3.0-only), how to run
├── wrap/benchwrap.c   # static C wrapper: forks/execs, reports rusage + cycles + affinity
├── tools/fetch.sh     # downloads & builds pinned benchmark sources (x86-64 static + arm64 ref)
├── run.sh             # interleaved ABBA runner: FEX vs armor-linux (N reps, CPU pinning)
├── analyze.py         # JSONL → markdown tables + deltas
└── results/odin3-YYYYMMDD/{raw.jsonl, report.md, build-info.json, tool-sha256.txt}
```

### 2.1 Benchmark set (standard C/C++ CLI tools; pinned upstream sources + sha256, built static x86-64)
Keep third-party sources out of the repo (fetch at run time, license hygiene); our own scripts and
wrapper go in under GPL-3.0-only. Candidate set (choose the final list in stage 2; static builds
avoid the rootfs requirement):
- **CoreMark** (integer/control, EEMBC) — fixed iterations, report iterations/s.
- **Dhrystone 2.1** (integer ALU/pointer) — tiny.
- **nbench 3** (BYTEmark: sort, FP emulation, Fourier, LU, neural net, Huffman, …).
- **zstd -b** and/or **7-Zip `7z b`** — real compression/decompression workloads.
- **primesieve** (branchy integer, C++ static).
- **c-ray** (multithreaded FP raytrace) — single-thread and 8-thread.
- **STREAM** (memory bandwidth/copy — shows TSO/vector-relaxation effects; complements "memory
  needed").
- **sysbench cpu/memory/threads** (optional; dynamic libs + rootfs + LuaJIT).
- **OpenSSL speed** (optional; ARM crypto extensions vs emulated AES-NI — informative, not pure).
- Native **aarch64** builds as an upper-bound reference — *not* part of the FEX/Armor delta.

### 2.2 Metrics per run (from `benchwrap`)
- **Execution time**: monotonic wall ns (warmup excluded) + child user/sys time
  (`getrusage(RUSAGE_CHILDREN)`).
- **CPU cycles** (and optionally instructions): raw `perf_event_open(PERF_COUNT_HW_CPU_CYCLES /
  PERF_COUNT_HW_INSTRUCTIONS, pid=self, exclude_kernel=1)` on arm64 (syscall 241; works at
  `perf_event_paranoid=2` for own process; if no PMU, report `null` and use
  `CLOCK_PROCESS_CPUTIME_ID` ns). Report **cycles per benchmark unit** and **host instructions per
  guest unit** (or per second) to expose translator overhead.
- **Memory**: `ru_maxrss` (peak RSS) + `/proc/self/status` `VmHWM`/`VmPeak`; for Armor the code-cache
  size from `ARMOR_STATS=1`; for FEX the JIT mapping size summed from `/proc/self/maps`. Report
  translator overhead vs the native reference.
- **Correctness**: every benchmark's checksum/output must match the native arm64 reference; a
  mismatch excludes the run (matched-benchmark rule).

### 2.3 Method
- Engines on identical x86-64 static binaries: **FEX** `/usr/bin/FEX <bin>` (record
  `FEXGetConfig`/version) vs **Armor** `armor-linux <bin>`. Document the TSO knobs both run with:
  Armada's `fex-profiles.json` default/fast/compatible vs Armor `ARMOR_TSO=proven|game|strict` —
  measure at least `proven` (Armor default) and `game` (FEX-relaxed parity).
- Pin single-thread runs to a Prime core (highest `cpu_capacity`; earlier sessions used cpu6/7),
  all 8 for multithreaded; fix and record the power profile (`armada-power`), temperatures,
  cooling state (`cooling_device2/cur_state`), charger state; SM8750 underclock profiles change
  max CPU frequency.
- Interleaved ABBA blocks (≥5 pairs/case), balanced order, warmup run per engine (JIT/cache
  effects differ), keep raw logs; summarize medians, paired deltas, min/max. Verify the engine per
  process (maps/stats; no FEX fallback for Armor).
- Follow armor's `docs/MATCHED-BENCHMARKS.md` where applicable (pinned inputs, hashes, no outlier
  trimming, report failures).

### 2.4 Commits
- Scripts + results in `geeksville/armor` branch `odin3-benchmarks`; push. Upstream PR optional
  later; link results in this doc.

### Stage 2 results (2026-12-24)
Delivered in the armor repo: `benchmarks/` (`README.md`, `wrap/benchwrap.c`, `tools/fetch.sh`,
`tools/dhrystone-2.1-build.patch`, `tools/c-ray-scene{,-8t}.json`, `run.py`/`run.sh`,
`analyze.py`) with results in `benchmarks/results/odin3-20261224/` on branch `odin3-benchmarks`.
Full per-app findings: **`doc/plans/armor-benchmark.md`**.

7 apps built statically for x86-64 + aarch64 (`CoreMark 1.01`, `Dhrystone 2.1`, `zstd 1.5.6`,
`primesieve 13.0`, `STREAM`, `c-ray 0.6.2` 1t/8t), run on odin3 (Performance profile, Prime CPU
pin, 5 AB/BA pairs, cold translator, `ARMOR_TSO=proven` vs FEX defaults; 70 measured runs,
0 failures):

| benchmark | wall Δ | cycles Δ | instr Δ | peak RSS Δ | own metric Δ |
|---|---:|---:|---:|---:|---:|
| coremark | −16.0 % | −21.6 % | −9.5 % | −19.3 % | +42.3 % iter/s |
| dhrystone | −68.6 % | −70.4 % | −0.8 % | −19.3 % | derived +218 % Dhrystones/s |
| zstd | +4.1 %* | −2.1 % | +11.1 % | −10.9 % | +102.8 % compress MB/s |
| primesieve | +4.7 % | 0.0 % | −6.9 % | −15.9 % | own sieve −9.8 % |
| stream | +22.6 % | +15.3 % | −3.6 % | −1.0 % | Triad −0.2 % |
| c-ray 1t | +2.0 % | −18.2 % | +69.0 % | −16.6 % | – |
| c-ray 8t | +137.0 % | −5.8 % | +74.9 % | −9.7 % | – |

\* zstd `-i1` fixes wall to ≥1 s by design.

Key takeaways: Armor strongly wins scalar integer/control (CoreMark, Dhrystone) with 10–19 %
lower peak RSS; FEX's Armada default relaxes vector/`REP` TSO (which Armor `proven` does not),
costing Armor on STREAM — `ARMOR_TSO=game` is the like-for-like setting; Armor's cold-start
translation is heavier on short runs; and Armor's 8-thread scaling on c-ray is poor (+137 % wall
with flat CPU) — to investigate before trusting Armor on multithreaded games. Follow-ups
(TSO sweep, warm-cache rerun, c-ray 8t) are listed in `armor-benchmark.md`.

---

## Stage 3 — Factorio: FEX vs Armor (CLI benchmark)

**Goal**: compare FEX and Armor on a real, compute-bound game using Factorio's built-in
`--benchmark` CLI mode and the community-standard factoriobench save. No Machlator here (that is
Stage 4); no graphics path or Steam overlay is needed, so the two translators are measured on
identical x86-64 code under Wine's ARM64EC layer (armada-proton).

### 3.1 Why Factorio
- Factorio's simulation is CPU-bound (UPS = updates/s) and the CLI benchmark is deterministic:
  `factorio --benchmark <save> --benchmark-ticks 1000 --benchmark-runs 5 --benchmark-verbose all
  --benchmark-sanitize` prints one `Performed N updates in X ms` line per run; community site
  factoriobench.com (`scripts/benchmark.sh`, submission schema 4) defines the fixed map and
  metrics.
- odin3 already has **Factorio installed as the Steam Windows depot** (AppID `427520`, Factorio
  **2.1.28**, build `27438880`, `bin/x64/factorio.exe`, 5.4 GB, on the SD-card library; the macOS
  `.app` depot it replaced is no longer installed) and it runs through **armada-proton**
  (`experimental-11.0-20261203b-armada-11.0-20261203-7`), whose FEX DLLs
  (`libarm64ecfex.dll`/`libwow64fex.dll`) are exactly what Armor's standalone
  `libarm64ecarmor.dll`/`libwow64armor.dll` replace. So Stage 3 is also the first real-game test
  of Armor's Wine ARM64EC frontend — the same mechanism Stage 5 productizes.
- Factorio 2.x is x64 only → the ARM64EC DLL (`libarm64ecarmor.dll`) is the one that matters;
  WoW64 only if a 32-bit helper appears.

### 3.2 Fixed inputs
- **Save**: factoriobench map `flame_Sla 10k - 10x1000spm Belt Module`,
  `4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504` —
  `https://assets.factoriobench.com/maps/4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504.zip`
  (13,362,251 B; the file name is its SHA-256; factoriobench's script verifies it and passes the
  zip directly as `--benchmark`'s save). Download into `~/armor-game/factorio/` on odin3
  (git-ignored; do not commit game content/save data).
- **Factorio**: 2.1.28 (build 27438880) Windows x64 via armada-proton; record the `--version`
  line (`Version: 2.1.28 (build 27438880, win64, steam)`), `factorio.exe` sha256, Proton version.
- **Mod isolation**: `--mod-directory <empty temp dir>` (empty, like factoriobench's TEMP_MODS),
  so `~/.factorio` mods/saves never affect runs.
- **Workload**: `--benchmark <save.zip> --benchmark-ticks 1000 --benchmark-runs 5
  --benchmark-verbose all --benchmark-sanitize` (factoriobench defaults TICKS=1000, RUNS=5).
  No writes into `steamapps/common`.

### 3.3 The two arms (same prefix, different emulator DLL)
- Prefix: `/run/media/armada/sd512/steamapps/compatdata/427520/pfx` (Steam keeps compatdata next
  to the library that holds the game).
- **FEX**: stock armada-proton — Proton loads `libarm64ecfex.dll` (from the compat tool's
  `files/lib/wine/aarch64-windows/`); no registry overrides.
- **Armor**: copy `libarm64ecarmor.dll` + `libwow64armor.dll` from
  `artifacts/armor-build/44e58b8/` into the prefix's `drive_c/windows/system32`, set in the
  prefix's `system.reg`: `[Software\Microsoft\Wow64\amd64]` default value =
  `libarm64ecarmor.dll` and `[Software\Microsoft\Wow64\x86]` default = `libwow64armor.dll`
  (Armor README quick start). Back up `system.reg` (`system.reg.armor-bak`); revert = restore the
  two values / remove them. Verify the loaded module: `/proc/<pid>/maps` contains
  `libarm64ecarmor.dll` and no `*fex*`, and `ARMOR_STATS=1` prints `armor: stats ...`. If Wine does
  not pick the DLL from the registry, fall back to swapping the DLL files in the compat tool's
  `files/lib/wine/aarch64-windows/` (with a backup; restore after) — note which worked.
- **Knobs**: run Armor at `ARMOR_TSO=proven` (default) and `ARMOR_TSO=game` (FEX-like vector/REP
  relaxation) following Stage 2's finding; FEX at armada-proton defaults. Record both.
- **Launch without Steam**: run `bin/x64/factorio.exe` through the Proton compat tool (`proton
  run` / the prefix's wine) with `STEAM_COMPAT_DATA_PATH`/`WINEPREFIX` set to the 427520
  compatdata; benchmark mode should not need a window, but if SDL/graphics still initializes,
  export the Game Mode display env (`DISPLAY`, `XDG_RUNTIME_DIR`) — note which.
- Check `verify/wine`-style correctness first with a small test exe in a scratch prefix if the
  Armor DLL loading is at all doubtful (it should be a straightforward registry swap).


### 3.4 Harness and metrics (modeled on factoriobench's `benchmark.sh`)
- Reference script: `curl -fL 'https://factoriobench.com/scripts/benchmark.sh' -o benchmark.sh`
  (also with `?map=<hash>`). It runs the exact command above, parses
  `Performed N updates in X ms`, computes `UPS = ticks * 1000 / best_ms`, records `run_times_ms`
  (CSV of all runs), Factorio version/build/platform/distribution, CPU model, memory GiB, and an
  optional peak CPU clock sampled seconds 1–5 from `scaling_cur_freq`. Its submission fields
  (schema 4: `map_hash`, `ticks`, `runs`, `run_times_ms`, `factorio_version`, `factorio_build`,
  `platform`, `distribution`, `cpu`, `memory_gib`, `cpu_clock_mhz/samples/source`) define the
  metric set we mirror (submission itself is optional/not planned).
- New `tools/factorio_bench.py` (+ thin shell wrapper) in nativizer, reusing Stage 2's `benchwrap`
  (static aarch64, from `armor/benchmarks/wrap/benchwrap.c`) around each run to add **wall,
  user/sys CPU, hardware cycles, instructions, peak RSS, temperatures/cooling** to factoriobench's
  per-run ms/UPS:
  1. Fetch + sha256-verify the save (pinned URL above) into `~/armor-game/factorio/`.
  2. Per engine: set the DLL/registry state, then run batches of
     `--benchmark-runs 5 --benchmark-ticks 1000` under `benchwrap` and parse the 5
     `Performed N updates in X ms` lines (per-batch best/median UPS; cycles/RSS cover the batch).
  3. Interleave engines AB/BA per block (FEX→Armor, Armor→FEX) to cancel thermal drift; write
     `meta.json` (Factorio version/build, exe sha256, Proton/DLL sha256s, TSO, prefix path, CPU,
     memory, clock).
  4. Cross-check once by running the unmodified factoriobench `benchmark.sh --no-submit
     --factorio <wrapper>` per engine (the wrapper execs the Proton command), confirming our
     parsed UPS matches theirs.
- Metrics: **UPS (best & median) and `run_times_ms`** primary; wall/CPU/cycles/instructions/peak
  RSS; cold first batch vs warm batches (Wine + translator code cache warm-up — report both);
  startup time.
- Deliverables: `doc/reports/odin3-armor-factorio.md` (results + observations), raw JSONL/report
  under git-ignored `artifacts/armor-game/factorio/`; bugs found go to the armor fork/upstream
  issue drafts.

### 3.5 Acceptance
- Both engines complete `--benchmark` with `--benchmark-sanitize` passing (exit 0, 5 timing lines
  per batch), identical save/mod settings, engine identity proven (maps/stats).
- ≥3 AB/BA blocks per Armor setting (`proven`, `game`), report with UPS + cycles/RSS deltas.
- Device restored afterwards: power profile Balanced, prefix `system.reg`/`system32` back to stock
  FEX state (from the backup), no changes to `steamapps/common`.

### Stage 3 execution notes (2026-12-24)
- **`proton run` drops Factorio's stdout** (it launches the game through Wine's `steam.exe` stub);
  `proton runinprefix <factorio.exe> --version` / `--benchmark ...` runs wine directly and
  forwards stdout/stderr. All runs use `runinprefix`; `DISPLAY`/`WAYLAND_DISPLAY` are unset and
  Factorio goes headless (`Running in headless mode`, audio disabled).
- Factorio reports **`Version: 2.1.28 (build 88205, win64, steam)`** — build `88205` is the
  Factorio build (the Steam appmanifest `27438880` is the content build). `factorio.exe` sha256
  `ae13b15a…7fe70f`.
- The prefix already has `HKLM\Software\Microsoft\Wow64\{amd64,x86,arm}` (`libarm64ecfex.dll`,
  `libwow64fex.dll`, `wowarmhw.dll`), so the switch is `reg.exe add ... /ve /d
  libarm64ecarmor.dll` (+ `x86`) via `proton runinprefix`, plus copying the two Armor DLLs into
  `pfx/drive_c/windows/system32`; fex = restore those two values and remove the Armor DLLs.
  `system.reg` is backed up once as `system.reg.factorio-bench.orig`; state is restored to FEX on
  exit. 4 Wine `reg.exe` calls per switch ≈ 8–12 s.
- Engine identity verified from the guest's `/proc/<pid>/maps`: `libarm64ecfex.dll` for FEX,
  `libarm64ecarmor.dll` for Armor (never both); checksum matched across engines for a given tick
  count (100 ticks `4238788763`, 1000 ticks `3032546987`).
- 100-tick single-run probe: FEX 76.7 UPS vs Armor-proven 47.4 UPS (1 s measurement window is
  dominated by cold translation). 1000-tick single run: FEX 117.8 vs Armor-proven 98.2 UPS.
  A 5-run FEX batch takes ~94 s wall (≈14 s load + 5 × (8.5 s measured + map reset)).
- Harness: `tools/factorio_bench.py` (device copy `~/armor-game/factorio/`), save in
  `~/armor-game/factorio/4c5f…zip`, DLLs in `~/armor-game/factorio/armor-dlls/`, benchwrap from
  `~/armor/bench/bin/arm64/benchwrap`.

### Stage 3 results (2026-12-24)
Full writeup: **`doc/reports/odin3-armor-factorio.md`**. 3 AB/BA blocks × 3 engines (`fex`,
`armor:proven`, `armor:game`) × 5 runs × 1000 ticks on the factoriobench map, Windows depot under
armada-proton (Performance profile; prefix restored to FEX and Balanced profile restored
afterwards); 27 measured runs, all `--benchmark-sanitize` passed, identical checksum `3032546987`:

| engine | UPS best (median of blocks) | vs FEX | tick avg ms | cycles G | instr G | RSS MB |
|---|---:|---:|---:|---:|---:|---:|
| fex | 117.6 | — | 8.60 | 339.8 | 739.0 | 2123 |
| armor-proven | 98.3 | −16.6 % | 10.40 | 363.4 | 744.5 | 2178 |
| armor-game | 91.0 | −22.7 % | 11.18 | 370.6 | 777.4 | 2178 |

**Verdict:** on Factorio, FEX beats Armor by ~17 % UPS (per-block −16.6 / −24.4 / −16.4 %; block 1
had one 398 ms Armor tick hitch), and Armor's relaxed TSO (`game`) is worse. Armor executes almost
the same instructions (+0.8 %) at lower IPC (+6–9 % batch cycles, +21 % tick time), peak RSS
+2.5 %. Correctness identical. This is the opposite of Stage 2's scalar CLI wins. Factorio
`--benchmark` is headless (no graphics); factoriobench's own `benchmark.sh` cross-check (FEX, 1
run, Balanced profile) produced 86.9 UPS with matching format/metrics. Harness
`tools/factorio_bench.py`; raw data `artifacts/armor-game/factorio/`.

Next: Stage 4 (optional: Factorio vs Machlator — needs the macOS depot re-download) or Stage 5
(Armada per-title `translator: "armor"`); note the Stage 3 result is a negative one for Armor's
Wine ARM64EC path on this workload.

---

## Stage 4 (later) — Factorio vs Machlator (macOS arm64 build) + Native Linux ARM64

- Compare Stage 3's Wine+FEX/Armor results against both **Machlator** (`machlator-dev`, running
  Steam's macOS arm64 `factorio.app/Contents/MacOS/factorio`) and **native Linux ARM64** (Wube's
  official `factorio-headless_linux-arm64_2.1.28.tar.xz`), using the exact same factoriobench save,
  flags, and `benchwrap` metrics.
- Deliverable: Machlator and native rows added to `doc/reports/odin3-armor-factorio.md`.

### Stage 4 results (2026-12-24)
Complete (`tools/factorio_bench.py --engines native,machlator --blocks 3 --ticks 1000 --runs 5`,
Performance profile, restored to Balanced afterwards; 30 measured runs, all passed
`--benchmark-sanitize` with identical checksum `3032546987`; raw in
`artifacts/armor-game/factorio/stage4/`). Combined table in
**`doc/reports/odin3-armor-factorio.md`**:

| engine | UPS best (median of blocks) | vs FEX | UPS median | tick avg ms | wall s | cycles G | instr G | RSS MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **machlator** (`machlator-dev 0.5.93`, mac-arm64) | **210.6** | **+79.0 %** | **207.9** | **4.80** | **46.4** | 226.5 | 257.2 | 1809 |
| **native** (`linux-arm64` headless) | **195.1** | **+65.9 %** | 167.6 | 5.96 | 52.6 | **205.3** | **244.4** | **1723** |
| fex (`armada-proton`, win64) | 117.6 | — | 116.6 | 8.60 | 94.3 | 339.8 | 739.0 | 2123 |
| armor-proven (`armada-proton`, win64) | 98.3 | −16.5 % | 96.7 | 10.40 | 102.4 | 363.4 | 744.5 | 2178 |
| armor-game (`armada-proton`, win64) | 91.0 | −22.6 % | 89.3 | 11.18 | 105.5 | 370.6 | 777.4 | 2178 |

**Takeaway:** both native-ISA ARM64 builds are **~1.66–1.79× faster than FEX** (~3× fewer host
instructions, ~33–40 % fewer cycles, ~300–400 MB less RSS), and `machlator` beat `native` by
+7.8 % UPS best / +23.9 % UPS median (−11.5 % wall) across all 3 paired AB/BA blocks.

---

## Stage 5 — Armada: per-title Armor instead of FEX

**Design (per-title, default unchanged):** add a game-tweaks key under `games.<appid>`:
`"translator": "armor"` (absent or `"fex"` = today's behavior). Keep it per-title only; no global
switch initially.

### 5.1 Armada changes (in the `armada/` submodule, branch `armor-translator`, push to
`geeksville/armada`, PR to `armada-os/armada`)
- **`system_files/usr/lib/armada/armada_translator.py`** (new, Python 3 stdlib only, unit-testable):
  - `selected(settings) -> "fex" | "armor"`.
  - `armor_env(settings, profiles, env)`: translate the selected `fexProfile`/`fexConfig` into
    Armor env vars (e.g. `default` → Armor `Proven` defaults; `fast` → `ARMOR_TSO=game` or
    `ARMOR_PROFILE=game`; `compatible` → `ARMOR_TSO=strict`), since Armor does not read
    `FEX_APP_CONFIG`. Leave user `env` overrides last (as `apply_perf` already does).
  - `apply_prefix(prefix, armor_dir)`: copy `libarm64ecarmor.dll`/`libwow64armor.dll` into
    `pfx/drive_c/windows/system32` (from `/usr/share/armada/armor/`, fallback
    `~/.local/share/armada/armor/`), set the two `Wow64` registry values in `pfx/system.reg`
    (atomic rewrite with `system.reg.armada-bak`, like `repair_wedged_controller`), and
    `revert_prefix()` for `"fex"` (only touch the two keys; never touch the game dir).
- **`system_files/usr/libexec/armada/armada-game-launch`**: call the translator step after
  `load_fex_contract`/`apply_fex` (still write `FEX_APP_CONFIG` for the `fex` case), before
  `apply_perf`. Works for both `armada-game-launch` direct use and Steam launch options.
- **Linux-ELF games** (stretch only; Stage 3's Windows/Proton path does not need it): an
  `armor-compat-tool` equivalent to `common/FEX-Emu/fex-compat-tool`, or a wrapper that swaps the
  FEX binary inside it; requires the rootfs and runtime packaging. Defer unless wanted.
- **Packaging**: new Armada package `packages/armor/` (`armor.spec` + `build.sh` in the builder
  container with rustup 1.99.1 + clang/llvm, following `packages/fex/fex-emu.spec` layout) that
  installs the three artifacts under `/usr/share/armada/armor/`. For odin3 testing first:
  manual copy into `~/.local/share/armada/armor/` and a user copy of the modified
  `armada-game-launch` (e.g. via a launch plugin wrapper or a Steam launch option pointing at
  `~/armada-dev/armada-game-launch %command%`), then build/install the RPM if possible.
- **Decky UI (`armada-control`)**: add an "x86 translator: FEX | Armor" selector in
  `src/tabs/Compatibility.tsx` (next to the FEX profile knobs), types/`config.py` labels,
  `test/gameSettings.test.ts` coverage; keep `fexProfile` knobs visible for FEX and map them to
  Armor env where applicable.
- **Docs**: Armada game-tweaks docs and this repo's memory bank.

### 5.2 Testing & acceptance
- odin3: use a Windows title validated in Stage 3 (Factorio `427520` is the first candidate, but
  its interactive/GPU path still needs a real Steam launch check); set `translator: armor`; launch
  from Game Mode through the normal `armada-game-launch` path; verify `libarm64ecarmor.dll` is
  loaded (maps/stats), game plays, saves intact; switch back to `fex`, verify FEX DLLs are loaded
  again and the prefix registry keys are restored; verify Steam "verify integrity" is a no-op (we
  only add DLLs in the prefix, never touch `steamapps/common`).
- Python tests in `armada` (`tests/` pattern for `armada_game_tweaks.py` etc.) for the translator
  module; `tools/check-no-pii.sh`; submodule branch + PR.

---

## Cross-cutting conventions
- Plans in `doc/plans/` (this file), writeups in `doc/reports/`, artifacts git-ignored under
  `artifacts/` (`artifacts/armor-build/`, `artifacts/armor-game/`), throw-away scripts in
  `tools/scratch/` with an index entry.
- Submodule work: local branch (`odin3` in `armor/`; `armor-translator` in `armada/`), push to the
  fork (`geeksville/*`), PR upstream only when asked. Keep the superproject gitlinks updated.
- Device work follows `target-container-build`: logs in `$HOME`, `:Z` on podman mounts, big data
  out of `/tmp`, detached builds polled.
- Never install packages on the host; the devcontainer may `sudo apt-get install -y` throw-away
  tools (e.g. clang/llvm) for this work.
- PII guard before every commit; terse lowercase commit subjects.

## Decision points (confirm with user as we go)
1. After Stage 1: proceed to Stage 2 (benchmarks) — yes/no.
2. Stage 2: final benchmark set and whether to also run Wine-path (Proton) compute benchmarks, not
   just `armor-linux`.
3. Stage 3: Armor's per-title (Stage 5) PR vs local only; whether to also submit the Factorio result
   to factoriobench.com (not planned — odin3's CPU is not in their list; metrics mirrored only).
4. Stage 4 (later): whether the Machlator reference column is worth the macOS-depot re-download.
5. Stage 5: land as Armada PR or keep local; whether the Decky UI change is in scope.

## Risks
| Risk | Mitigation |
| --- | --- |
| Clang/LLVM needed for ARM64EC DLL build/checks; could fail on the container's clang | Worked on Ubuntu 24.04 clang (see Stage 1 results); Fedora 44 podman is the fallback |
| Wine does not load the Armor DLL via the prefix registry (default selection differs in Proton) | Verify loaded module via `/proc/<pid>/maps` + `ARMOR_STATS`; fallback: swap DLLs in the compat tool's `files/lib/wine/aarch64-windows/` with a backup and restore after |
| Factorio `--benchmark` under Proton still wants a display/GPU (SDL init) | Run with the Game Mode display env (`DISPLAY=:0`, `XDG_RUNTIME_DIR`), or set `SDL_VIDEODRIVER=dummy`/use the headless binary if needed; factoriobench script shows the CLI path |
| Switching Factorio back to the macOS depot (Stage 4) re-downloads 5+ GB | Only when Stage 4 is wanted; Steam UI handles it; keep the Windows depot for Stage 3/5 first |
| FEX/Steam runtime + `armor-linux` integration is not trivial (pressure-vessel under arm64) | Prefer the Windows/Proton path where Armor is a drop-in Wine CPU DLL; Linux ELF games are out of scope for Stage 3 |
| Emulator settings mismatch (FEX default relaxed vector/memcpy vs Armor Proven) | Measure both Armor `proven` and `game`/`strict`; use Armor's matched-benchmark parity rules; document |
| Thermal throttling / power profile skews benchmarks | Fixed power profile + temps/cooling recorded; interleaved ABBA; short runs; Prime-core pinning (cpu6/7 `cpu_capacity` 1024) |
| `perf_event_open` PMU unavailable in some kernel/container configs | Wrapper reports `null` cycles and falls back to `task-clock` ns; still record instructions if available |
| Armor x87 = f64 and other limits | Only games/tools that don't need f80 precision; document per game |
| Armada image is immutable (rpm-ostree) | Test with user-space overrides first; package/RPM change lands upstream via `armada/` PR |




