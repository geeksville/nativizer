---
name: armor-translator
description: Build, deploy, swap and diagnose the Armor x86-64/i386->AArch64 translator (submodule armor/) on the AYN Odin 3 - armor-linux, the Wine ARM64EC/WoW64 CPU DLLs, per-prefix translator switching via HKLM\Software\Microsoft\Wow64, telemetry/PMU diagnostics and optimization rules. Use when building or testing Armor, comparing it with FEX, swapping it into a Proton prefix, or profiling Armor code-cache/frontend issues.
---

# Working on the Armor translator (`armor/`)

Armor is an x86-64/i386 -> AArch64 translator (Rust, GPL-3.0-only, fork `geeksville/armor` of
`turnipos/armor`) evaluated on `odin3` as an alternative to FEX-Emu. Three frontends:
`armor-linux` (static-PIE Linux ELF runner), `armor-arm64ec` (`libarm64ecarmor.dll`, drop-in for
Wine's `libarm64ecfex.dll`) and `armor-wow64` (`libwow64armor.dll`, drop-in for
`libwow64fex.dll`); `armor-core` is the decoder/SSA IR/AArch64 backend, `armor-runtime` the code
cache, SMC and `.armorcache`.

Not this skill: `benchmarking` (how to measure and record comparisons; Class B/C),
`debug-stacked-runtimes` (which layer owns a failure), `target-container-build` (device podman
builds), `mac-on-arm-linux` (Machlator), `perf-capture` (interactive game attribution). Plans and
raw results: `doc/plans/armor.md`, `doc/plans/armor-benchmark.md`, `doc/plans/armor-optim.md`,
`doc/reports/odin3-armor-factorio.md`; `armor/benchmarks/README.md`.

## 1. Repo, branches, artifacts

- `armor/` is a submodule: `origin` = `https://github.com/geeksville/armor.git` (fork),
  `upstream` = `https://github.com/turnipos/armor.git`. Local branches: `odin3` (translator work),
  `odin3-benchmarks` (benchmark suite + `armor/benchmarks/results/`), `main` clean for upstream
  pulls. Commit submodule changes on a branch, push WIP/PR branches to `origin`, PR upstream only
  when asked; keep the superproject gitlink updated.
- Git-ignored outputs: `artifacts/armor-build/<short-sha>/` (`armor-linux`,
  `libarm64ecarmor.dll`, `libwow64armor.dll`, `SHA256SUMS`, `build-info.json`) and
  `artifacts/armor-game/factorio/` (save, harness work, DLL copies, raw `raw.jsonl`/`meta.json`).
- Device files: `~/armor/bin/armor-linux`, `~/armor/rootfs-arch` (unsquashfs of FEX's
  `ArchLinux.sqsh`, 4.4 GB), `~/armor/bench/` (suite copy), `~/armor-game/factorio/`.
- GPL-3.0-only: check the license before moving Armor code into another project.

## 2. Build (devcontainer cross-build)

Prerequisites in the devcontainer (already installed; re-install with
`sudo apt-get install -y clang llvm`):

- rustup toolchain **1.99.1** (`rust-toolchain.toml`; `rustfmt`, `clippy`) and targets
  `aarch64-unknown-linux-musl`, `aarch64-pc-windows-msvc`, `arm64ec-pc-windows-msvc`.
- `clang` (ARM64EC LoadConfig object) and `llvm-objdump` (import/`__chkstk` checks in
  `tools/build-armor-dll.sh`).

| Goal | Command |
| --- | --- |
| full bundle (3 artifacts + hashes) | `tools/armor-build.sh` (from the superproject root) |
| fast `libarm64ecarmor.dll` iteration (~25 s) | `armor/tools/build-armor-dll.sh --standalone <OUT>` |
| `libwow64armor.dll` | `armor/crates/armor-wow64/build.sh --standalone <OUT>` |
| `armor-linux` | `armor/crates/armor-linux/build.sh <OUT>` |
| all workspace tests | `cargo test --workspace` in `armor/` |

- The DLL scripts check PE imports (`armor/tools/check-pe-imports.sh`): `libarm64ecarmor.dll`
  imports only `ntdll.dll`, `libwow64armor.dll` also `wow64.dll`; `llvm-objdump` confirms zero
  `__chkstk`. Clang's `register X28 is disallowed on ARM64EC` warnings come from runtime inline
  asm and are harmless.
- A codegen change must bump `CODEGEN_REV` (and `FORMAT_VERSION` when the cache format changes) in
  `armor/crates/armor-runtime/src/diskcache.rs` so stale `.armorcache` files are rejected; the
  build tag mixes crate version, format version and `CODEGEN_REV` (`tools/build-tag.sh`).
- Native `cargo test --workspace`/`verify/fex-asm` on odin3 (optional; the devcontainer cross-build
  is byte-reproducible by design) needs a persistent podman Fedora 44 container per
  `target-container-build` (rustup 1.99.1 + clang/llvm, tree at `~/armor-build/armor`, logs under
  `$HOME`, detached with `systemd-run --user`).
- `armor-linux` is self-checked by its build script: ET_DYN, EM_AARCH64, no `PT_INTERP`, lowest
  PT_LOAD at 0 (static-PIE).

## 3. Smoke tests on odin3

- Copy artifacts to `~/armor/bin/` (and the benchmark suite to `~/armor/bench/`).
- Static guests run **without** a rootfs; dynamic glibc guests need `--rootfs ~/armor/rootfs-arch`.
  `armor-linux [--rootfs DIR] [--strace] [--argv0 NAME] [--] <elf> [args...]`.
- Guest tests from `armor/crates/armor-linux/guest/` (build static in the devcontainer with
  `gcc -O2 -static`): `t2_libc`, `t4_pthread` (4 threads, 2 M sum), `t5_smc` (1000 rewrites) PASS;
  `t3_dyn` and `/bin/echo`/`/bin/sh` PASS with `--rootfs`. `t6_bench` compares `int/fp/vec`
  totals and a check hash against FEX (`armor 0.272 s` vs `FEX 0.284 s` in Stage 1).
- Warm cache: `ARMOR_LINUX_CACHE=<dir>` (a warm `/bin/ls` hit 89.0 %; `/bin/true` is too small to
  save a cache file).
- `ARMOR_STATS=1` prints compile/cache counters at exit; `ARMOR_MAPS_CHECK=1` validates the host
  map cache; `ARMOR_SAMPLE=SECS` samples interrupted host PCs (`armor-linux`).

## 4. Using Armor inside a Proton prefix (Wine ARM64EC / WoW64)

The translator is selected by **prefix registry keys and a DLL in the prefix**, not by env:

1. Back up `pfx/system.reg` once (e.g. `system.reg.factorio-bench.orig`).
2. Copy `libarm64ecarmor.dll` + `libwow64armor.dll` into `pfx/drive_c/windows/system32`.
3. Set both keys from inside the prefix (`proton runinprefix reg.exe /reg:64 ...`):
   `HKLM\Software\Microsoft\Wow64\amd64` default = `libarm64ecarmor.dll`,
   `HKLM\Software\Microsoft\Wow64\x86` default = `libwow64armor.dll`.
   Stock FEX is `libarm64ecfex.dll` / `libwow64fex.dll`.
4. Run the guest with `proton runinprefix <exe> <args>` - `proton run` goes through Wine's
   `steam.exe` stub and **drops stdout**.
5. Verify what actually loaded via the guest's `/proc/<pid>/maps` (`libarm64ecarmor.dll` and no
   `*fex*`; never both) and `ARMOR_STATS=1` (`armor: stats ...`). Restore the two keys and remove
   the Armor DLLs, or restore `system.reg`, to return to FEX.
6. Use the per-app prefix (`steamapps/compatdata/<appid>/pfx`) - never touch `steamapps/common`;
   `tools/factorio_bench.py` automates this whole switch for Factorio
   (`--engines fex,armor:*`). Armor does **not** read `FEX_APP_CONFIG` (Armada's per-game JSON),
   though `Knobs::from_env` falls back to several `FEX_*` env variables; prefer explicit `ARMOR_*`
   variables. If Wine does not honour the registry keys in some prefix, the last-resort fallback is
   swapping the DLL files in the compat tool's `files/lib/wine/aarch64-windows/` with a backup
   (restore afterwards).

## 5. Knobs and telemetry

`armor/crates/armor-runtime/src/knobs.rs` documents every switch. Most useful:

| Switch | Meaning |
| --- | --- |
| `ARMOR_TSO=proven` (default) / `game` / `strict` | memory-ordering policy; `game` relaxes vector/REP TSO like Armada's FEX defaults, `strict` disables all relaxations |
| `ARMOR_PROFILE=game`, `ARMOR_VECTOR_TSO`, `ARMOR_MEMCPY_TSO`, `ARMOR_STACK_TSO`, `ARMOR_HW_TSO`, `ARMOR_ST_TSO` | fine-grained TSO buttons (see the table in `knobs.rs`) |
| `ARMOR_PDATA=0` / `whole`, `ARMOR_INLINE_RAS=0/1`, `ARMOR_WOW64_RAS=0/1`, `ARMOR_LOOPS=0`, `ARMOR_IC=0`, `ARMOR_L1_INDIRECT=0` | codegen ablations (diagnostics only) |
| `ARMOR_STATS=1`, `ARMOR_SAMPLE_RIP=1`, `ARMOR_SHIM_QUIET=0` | compile/cache counters, top guest RIPs, startup feature banner (`lse/lse2/lrcpc2/flagm/... barrier=...`) |
| `ARMOR_CACHE=0` (`ARMOR_LINUX_CACHE=<dir>` for `armor-linux`), `ARMOR_THP=0` | cold JIT / disable 2 MiB THP |
| `ARMOR_MAPS_CHECK=1`, `ARMOR_SAMPLE=SECS` (`armor-linux`) | map-cache verification, SIGPROF sampler |

- There is no `perf` on odin3: use `armor/benchmarks/wrap/benchwrap` or a small static
  `perf_event_open` wrapper (PMU event IDs and interpretation rules are in `benchmarking`).
- `/proc/<pid>/smaps` gives the RWX code arena, `AnonHugePages`, and the glue page.

## 6. Optimization playbook (what the measurements taught us)

1. **Measure first; falsify cheaply.** Run a short probe (`--probe`, 5-50 ticks, `ARMOR_CACHE=0`,
   one build) before a full 3-block benchmark. Keep a control build in the same session under one
   power profile.
2. **Correctness gates before believing a number:** `cargo test --workspace`, `armor-linux` guest
   tests, and the Factorio `--benchmark-sanitize` checksum (`3032546987` on the factoriobench map);
   reject any run with a different checksum.
3. **Read the PMU right:** Armor's backend was tied or superior to FEX (`stall_be` 78.3 G vs
   78.6 G, lower L1D/L2D misses, fewer mispredictions) and the whole Factorio deficit was
   `stall_frontend` (+23.7 G cycles) plus +27 % retired **taken** branches. Do not chase
   `itlb_walk`/`l1i_refill` alone (not reliable stall proxies) and do not chase TSO relaxation
   (refuted: 0-2.6 % cycles), `max_insts`/`MAX_CFG_BLOCKS` (2-3 %, grows the footprint), unaligned
   faults or SMC (zero storms, 99.99 % cache hits).
4. **Code layout matters more than raw region count:** `cache.rs`'s `WINDOW = 1 MiB` interleaves hot
   code with cold stubs across ~2.57x FEX's JIT size; a 64 MiB hot/cold split was tried and
   **refuted** because side-exits and indirect-branch L1 probes live in the "cold" slab and were
   hot in practice. Warm `.armorcache` (all regions loaded) is 24 % worse in iTLB walks than cold
   JIT; lazy/demand publishing is a candidate.
5. **Separate startup from steady state:** `armor-linux` spends 74-137 ms in `sys_ns`/compile on a
   cold start vs FEX's 8-36 ms, which dominates short benchmarks (c-ray 8t 5 spp, STREAM); on a
   40-sample c-ray scene Armor beats FEX 1.71-2.02x at 8 threads.
6. **Do not trust "not-taken branch" savings for `stall_fe`:** removing 4.0 B not-taken `cbz`
   branches cut instructions/branches and `l1i_refill` (-6.8 %) but moved `stall_fe`/cycles 0 %.
   Taken branches (`cont: b next_region` after every `CALL`, prologue `poll_entry`/`fp_entry`,
   indirect `blr` RAS pushes) and total code footprint are the levers.

## 7. Verification checklist

- [ ] Submodule branch/commit recorded; `tools/armor-build.sh` (or `--standalone` fast build) built
      cleanly; SHA-256s and `build-info.json` in `artifacts/armor-build/<sha>/`.
- [ ] `CODEGEN_REV`/`FORMAT_VERSION` bumped when codegen/cache semantics changed.
- [ ] Guest tests (`t2_libc`, `t4_pthread`, `t5_smc`, `t3_dyn`) and/or `cargo test --workspace` pass.
- [ ] Proton prefix: `system.reg` backed up, both `Wow64` keys set with `reg.exe /reg:64`, DLLs in
      `system32`, `/proc/<pid>/maps` shows the expected DLL and `ARMOR_STATS=1` prints stats.
- [ ] Factorio checksum `3032546987` (or the workload's checksum) identical across engines/runs.
- [ ] Device restored: stock FEX prefix (`system.reg`/`system32`), Armor DLLs removed, power profile
      balanced, no stray processes; raw results in `artifacts/`, headline in `doc/benchmarks.md`.
