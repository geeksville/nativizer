# Active Context

## 2026-12-25 — armada-tools split (implemented)

The general ARM64/Armada tooling, skills, research docs and project checkouts moved out
of this repo into a new GPL-3.0 project, **`armada-tools`**, bootstrapped in the nested,
git-ignored `nativizer/armada-tools/` directory (its own git repo, ready to be moved out
and pushed to `github.com/geeksville/armada-tools`; plan/record:
`doc/plans/armada-tools.md`).

- **Moved to armada-tools:** `tools/` (device/build/capture/bench/investigations/scratch),
  all `.clinerules/skills/*`, `doc/{reports,bug-reports}` and the general `doc/plans/*`,
  `mac-experiment/` → `workstreams/machlator/`, `turnip-ai/` → `workstreams/turnip-ai/`,
  `factorio-fix.md`, and the former submodules/embedded repo → `projects/{armada,armor,
  machlator,vela}` (plain clones; `install.py` + `projects.json` replaces submodules).
- **Kept here:** `swapper/`, `probes/`, `steam-stub/`, `steamworks4j-build/`, `bin/`,
  `tools/remote/` (nativizer-specific device flows + `run-{sim,launcher,game}.sh`, wrapped
  by `tools/remote/nativizer-target.sh` over armada-tools' generic `target.sh`),
  `doc/{user-guide,benchmarks}.md`, nativizer plans/recon, a copy of the benchmarking
  `compare.py`, `.clinerules/skills/README.md` pointer.
- **Removed:** `.gitmodules` and submodule config; `armada/`, `armor/`, `assets/vela`,
  `mac-experiment/`, `turnip-ai/`, most of `tools/`. Git history is unchanged (the moved
  files were copied to the new repo with fresh history).
- **Device harness:** the generic `tools/device/target/target.sh` now lives in
  armada-tools (`check`, `provision-java`, `push`, `pull`, `script`, `exec`, `shell`,
  `logs`; default `TARGET_HOST=odin3`); `just target-*` here call
  `tools/remote/nativizer-target.sh`, which finds the harness via `ARMADA_TOOLS_DIR`,
  `./armada-tools` or `../armada-tools`.
- **Probes moved (2026-12-25 later):** `probes/fex-cpu-probe/`, `probes/NetworkingProbe.java`,
  `probes/SteamInitProbe.java` and `probes/inspect-necesse.sh` (renamed
  `inspect-steam-game.sh`) moved to armada-tools `tools/probes/`; nativizer keeps only
  `probes/necesse-sim/` (the reproducer/test app). The `just test` shellcheck entry
  and the probe paths in docs were updated; fex-cpu-probe ignore entries removed.
- **Published (2026-12-25):** `https://github.com/geeksville/armada-tools` (`main`, via
  `gh repo create --source . --push`); the checkout still lives in the git-ignored
  `nativizer/armada-tools/` (owner may move it out; then remove `/armada-tools/` from
  `.gitignore`). Still open: push local-only branches from the old checkouts if they
  should exist on the forks (`projects/armor` `odin3`, etc.).

## Current Focus (as of 2026-12-12)

**Armor (x86-64/i386→AArch64 translator, fork `geeksville/armor`) — Stage 1 + Stage 2 complete (2026-12-24).** Added `armor/` submodule (GPL-3.0-only fork of `turnipos/armor`, Rust 1.99.1, pin `44e58b8`, local branches `odin3`/`odin3-benchmarks`, `upstream` remote) and `tools/armor-build.sh` (devcontainer cross-build: rustup 1.99.1 + targets `aarch64-unknown-linux-musl`/`aarch64-pc-windows-msvc`/`arm64ec-pc-windows-msvc`, clang/llvm) → `artifacts/armor-build/44e58b8/`: `armor-linux` static-PIE (3,260,528 B, sha256 `e74eddc8…`), `libarm64ecarmor.dll` (2,213,376 B, `cab0a2e2…`), `libwow64armor.dll` (2,231,808 B, `66c2c92a…`). odin3 smoke (`~/armor/bin/`, rootfs `~/armor/rootfs-arch` = unsquashfs of FEX's `ArchLinux.sqsh`, 4.4 GB): `crates/armor-linux/guest` `t2_libc`/`t4_pthread`/`t5_smc`/`t2_dyn` PASS; warm `ARMOR_LINUX_CACHE` hit 89.0% on `/bin/ls`; `t6_bench` armor 0.272 s vs FEX 0.284 s (same check). **Stage 2 benchmark suite** (`armor/benchmarks/` on `odin3-benchmarks`: `benchwrap.c` rusage+perf cycles/instructions/RSS wrapper, `tools/fetch.sh` pinned static x86-64 + aarch64 builds, `run.py`/`analyze.py`, results `results/odin3-20261224/`): 7 apps (CoreMark, Dhrystone, zstd, primesieve, STREAM, c-ray 1t/8t), 70 measured runs, 0 failures, Performance profile + Prime pin, cold translator, `ARMOR_TSO=proven` vs FEX defaults: **CoreMark −16.0% wall / −21.6% cycles (+42% iter/s)**, **Dhrystone −68.6% wall / −70.4% cycles**, zstd compress **+102.8%** MB/s (RSS −10.9%), primesieve sieve −9.8% but wall +4.7% (cold-start overhead), STREAM wall **+22.6%** / cycles +15.3% (FEX default relaxes vector/REP TSO, Armor proven does not → test `ARMOR_TSO=game`), c-ray 1t cycles −18.2%/+69% instr, **c-ray 8t wall +137% (poor MT scaling — investigate)**, peak RSS −10–19% everywhere. Findings doc: `doc/plans/armor-benchmark.md`; plan: `doc/plans/armor.md`. **Stages revised 2026-12-24:** Stage 3 = **Factorio** (`427520`, now the Steam Windows depot 2.1.28 build 27438880 via armada-proton, prefix `/run/media/armada/sd512/steamapps/compatdata/427520/pfx`) **FEX vs Armor** — armada-proton's `libarm64ecfex.dll` vs Armor's `libarm64ecarmor.dll` swapped via prefix `system32` + `HKLM\Software\Microsoft\Wow64\amd64|x86` registry, Factorio CLI `--benchmark <save> --benchmark-ticks 1000 --benchmark-runs 5 --benchmark-verbose all --benchmark-sanitize` with factoriobench map `4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504` (assets URL, 13,362,251 B, sha256 = name), metrics modeled on `https://factoriobench.com/scripts/benchmark.sh` (UPS = ticks*1000/best_ms, run_times_ms, version/build/cpu/mem, schema 4) + `benchwrap` cycles/RSS; new `tools/factorio_bench.py`. Stage 4 (later, optional) = Factorio vs **Machlator** (macOS arm64 depot, needs re-download). Stage 5 = Armada per-title `translator: armor` (`armada_translator.py` + prefix `Wow64` registry keys). **Stage 3 complete (2026-12-24):** harness `tools/factorio_bench.py` (proton `runinprefix` — `proton run` drops stdout; `reg.exe` prefix `Wow64` switch `libarm64ecfex.dll`↔`libarm64ecarmor.dll` + system32 DLL copy with `system.reg.factorio-bench.orig` backup; `benchwrap`; `/proc/<pid>/maps` identity; 3 AB/BA blocks × fex/armor:proven/armor:game × 5 runs × 1000 ticks, headless) on the factoriobench map (checksum 3032546987 all runs): **FEX beats Armor — 117.6 vs 98.3 UPS (armor-proven, median paired −16.6 %), armor-game 91.0 (−22.7 %)**; instructions +0.8 %, batch cycles +6–9 %, tick 8.60→10.40 ms, RSS +2.5 %, no thermal throttling; factoriobench `benchmark.sh` cross-check (FEX, Balanced) 86.9 UPS format OK. **Stage 4 complete (2026-12-24):** extended `tools/factorio_bench.py` with `machlator` (`machlator-dev 0.5.93-dev+g8db20c3+fixes`, Steam macOS arm64 `factorio.app`, `--log /dev/null`) and `native` (official `factorio-headless_linux-arm64_2.1.28`), 3 AB/BA blocks × 5×1000 ticks, Performance profile (checksum 3032546987 all runs): **machlator 210.6 UPS best / 207.9 median (+79.0 % vs FEX, 4.80 ms/tick, 46.4 s wall, 226.5 G cycles, 257.2 G instr, 1809 MB RSS)** and **native 195.1 UPS best / 167.6 median (+65.9 % vs FEX, 5.96 ms/tick, 52.6 s wall, 205.3 G cycles, 244.4 G instr, 1723 MB RSS)** — both native-ISA ARM64 builds execute ~3× fewer instructions and run ~1.66–1.79× faster than FEX (and machlator beat native +7.8 % best / +23.9 % median paired). **Native result submitted to factoriobench.com** via unmodified `benchmark.sh --factorio <native> --map <save> --ticks 1000 --runs 5 --yes` (Performance profile): **180.281 UPS** (run times 5546.899/6410.005/6403.730/6548.907/6517.808 ms; CPU shown as "Unknown CPU" because `/proc/cpuinfo` has no `model name`; ~4090 MHz sampled; 14.61 GiB), result <https://factoriobench.com/result/72f09df0-97ed-4c8a-a82f-36ded8485a75>. Report `doc/reports/odin3-armor-factorio.md`; raw in `artifacts/armor-game/factorio/` (+ `stage4/`, incl. `native-submit.log`); device restored to Balanced. **Armor Factorio & CLI optimization diagnostics complete (2026-12-24):** PMUv3 (`perf_event_open`), `/proc/<pid>/smaps`, `ARMOR_STATS=1`/`ARMOR_SAMPLE_RIP=1`, and experimental `libarm64ecarmor.dll` ablations (`UnsoundPlain`, `max_insts` 64/256/500, `MAX_CFG_BLOCKS=24`, `ARMOR_THP`, `ARMOR_CACHE`, `c-ray 8t` 40-sample, `STREAM`) refuted TSO/runtime-bug hypotheses (Oryon LRCPC2 TSO costs 0–2.6% cycles; `barrier=membarrier`, 0 flushes/SMC, 99.99% cache hit, `stall_be` tied 78.3 G vs FEX 78.6 G, L1D/L2D misses 25–29% *lower*) and pinpointed the real Factorio bottleneck: **100% frontend-bound (`stall_fe` 63.3 G vs FEX 39.5 G = +60% / +23.7 G cycles, `itlb_walk` 711.9 M vs 25.8 M = 27.6×, `l1i_refill` 186.2 M vs 96.3 M = 1.93×, `br_retired` 71.2 G vs 56.0 G = +27.2%)** caused by `cache.rs`'s `WINDOW = 1 MiB` interleaving `24.1 MiB` hot code + `39.1 MiB` cold stubs across `67.6 MiB` (33 × 2 MiB THP pages vs FEX's `26.3 MiB` / 13 pages), inline 40–56 B header+prologue, indirect `blr` RAS push, and bulk `.armorcache` layout; `c-ray 8t` steady-state beats FEX 1.71×–2.02× (376/318 vs 643 ms) and `STREAM` Triad ties (46.1 GB/s), with Stage 2 short-run regressions explained by `armor-linux` startup `sys_ns` (74–137 ms vs 8–36 ms). Prioritized plan: `doc/plans/armor-optim.md`.

**Vela Enshrouded Vulkan FSR4 fix PR drafted (2026-12-20 later 11).** Root-caused why Vela never upscaled Enshrouded: `observed_api()` counted OptiScaler's own pre-`Detected GPUs:` `hkD3D12CreateDevice` probe as DX12, so Vela kept the D3D route and omitted `VELA_VK_SPOOF_GPU=nvidia`/`VELA_VK_FSR4=1`; Enshrouded also initializes NGX before `dxgi.dll` loads and directly loads `nvngx_dlss.dll`. Fixed in `assets/vela` (fork `geeksville/vela`, branch `pr-enshrouded`, commit `0ac8b48`, narrowed to drop the unrelated DX11/Vulkan precedence change): `observed_api()` looks for DX12 only after `Detected GPUs:`, Enshrouded profile (`1203620`) selects `proxy_dll=dbghelp.dll`, `PROTON_FORCE_NVAPI=1`, `Libraries/NvngxDlssPath=dbghelp.dll`; tests pass. Validated on `odin3` (DLSS appears/selected, Enshrouded log `NGX DLSS ... Available`/`FeatureInitResult is succeeded`, OptiScaler NGX Vulkan init; in-world session `Successfully created DLSS context/features`, Vela NPU 1800 jobs/0 errors). PR writeup: `doc/bug-reports/pr-vela-enshrouded.md`. Plan/analysis: `doc/plans/enshrouded-optim.md`.

**Vela FG stale-manifest standby crash fixed in separate PR branch (2026-12-20 later 12).** Enshrouded launches after FG was turned off still crashed at `Initialize 'SwapChain'` because `npu_extra.sync_manifests()` kept `VkLayer_VELA_npu_30_fg.json` while `fg_ready()`, and `vela-launch.inject_npufg_standby()` attached `VK_LAYER_VELA_npufg` in `fg=0` standby to every active Vela game when that manifest existed. Fixed in `assets/vela` branch `pr-vela-fgeable` (`3cdea74`, pushed to `geeksville/vela`): FG manifest only while a game's `npu_extra` state has `fg: true`; `inject_npufg_standby()` requires the launched app's own `npu_extra/<appid>.json` to have `fg: true`. Tests (`test_npu_extra`, `test_npu`, `test_crashrep`, `test_nofg`, `test_v08_uninstall`, …) pass. On `odin3` the stale manifest was moved to `kits/1203620/backup/VkLayer_VELA_npu_30_fg.json.stale-20261220-183059` + stale `/tmp/vela-live/npufg-1203620.ini` removed; a normal Vela launch then reached `PlaySelection`. Writeup: `doc/bug-reports/pr-vela-fgeable.md`.

**MangoHud overlay overhead & Stage 3/4 pipeline audit on Odin 3 (2026-12-19).** Stage 0 (`tools/scratch/overlay_bench.py`), Stage 1 Valheim capped + uncapped ABBA (`doc/reports/odin3-valheim-mangohud.md`), **Stage 3 16-case full-pipeline audit (`tools/scratch/overlay_stage3_collect.py`, `doc/reports/odin3-stage3-pipeline-audit.md`, raw data `artifacts/mangohud-overhead/stage3-valheim/`)**, and **Machlator Stage 4 presentation fixes (`doc/plans/machlator-presentation-fixes.md` → `patches/common/fixes/0014`–`0016`; local submodule branch `pr-presentation` `39fdad3`/`6c4875f`/`5ae59a9` on top of `pr-speedups`; `machlator-dev 0.4.74-dev+gd5088dd` installed on `odin3`)** are complete. **Stage 3 findings (`H1`–`H9`):** zero GPU composition (`gamescope` GPU `0.00 ms/s`) and zero DRAM/LLC shader slowdown (`ms/began` ±0.05%); residual `preset=4` cost comes from `mangoapp` redrawing every frame (+90 ms/s CPU) and firing **+11–16 extra standalone DRM commits/s** under `GAMESCOPE_DISABLE_ASYNC_FLIPS=1` (stealing 120 Hz vblanks, raising Unity dropped frames `10.5% → 13.6%`); permanent blank Steam-overlay placeholder wastes 50% of hidden-overlay DPU `bw_ctl` (`4373` vs `2186 MB/s`); `mangoapp` leaks 79 socket FDs. **Stage 4 implementation & validation (`0014` `GAMESCOPE_FPS_LIMIT`/`MLR_FPS_LIMIT` → `set_fps_limit`, `0015` `skip_in_flight_wait` on `mlr-drw-present`, `0016` 4th swapchain image; conditional `0017` skipped — dropped frames already 1.6–2.9%):** Valheim demanding scene at 100% GPU / 120 Hz uncapped (`artifacts/mangohud-overhead/stage4-valheim/`) **86.86–87.18 FPS overlay-hidden (ABBA mean 87.02 vs 75.60 in Stage 3, +15.1%)** and **85.87–86.00 FPS preset 4 (mean 85.94 vs 74.10, +16.0%)**; dropped rendered frames `7.3–14.0% → 1.6–2.9%`; `CVDisplayLink` callback `2.7–3.1 → 0.44–0.56 ms`, skipped ticks `123–180 → 2–6 / 10 s`, `in_flight::wait` `4.2–6.0 → 0.0 ms`; remaining `preset=4` vs off cost `−1.08 FPS (−1.25%)` (Armada-side, items 2–6). Live `GAMESCOPE_FPS_LIMIT` 60/40/0/60 verified on Valheim (60 → 600 began/600 presents, 40 → 400/401, vGPU 659 vs 999 ms/s) and NMS 275850 (non-Unity regression: 40 → 40.0 FPS, 20 → 20.0 FPS, 0/60 → natural ~49–51 FPS, no crash). **Note:** `GAMESCOPE_FPS_LIMIT=60` is the Steam QAM baseline atom on `odin3` and is now actually honored (before `0014` Machlator ignored it); uncapped play needs QAM Frame Limit Unlimited / atom 0 or `MLR_FPS_LIMIT=0`. **Gamescope external-overlay coalescing (`0048`) is SHELVED (2026-12-19):** implemented and validated (extra DRM flips `+7–14/s → 0/s`, fixes `stats.pipe` over-reporting) but not submitted upstream — post-Stage-4 FPS gain is ≤0.3 FPS and the remaining ~1 FPS overlay cost is `mangoapp`'s per-frame redraw (item 3); branches parked on `geeksville/{gamescope,armada}:coalesce-external-overlay`; `odin3` revert to stock `/usr/bin/gamescope` was run on 2026-12-20 (`tools/scratch/gamescope-revert-odin3.sh`). **H2 overlay bandwidth fixes implemented and validated (2026-12-20; PR #1150 updated/force-pushed 2026-12-20 later):** `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` in `system_files/usr/share/gamescope-session-plus/sessions.d/steam` (WS1, dominant saving — no blank placeholder scanout) + MangoHud patch `0012` (preset 4 `352×512` on msm, renumbered from `0013`; WS2 preset 2 HUD-width patch discarded from PR as too invasive for ~0.69 GB/s preset-2-only extra) cut DPU `bw_ctl` 33–50% across presets (hidden overlay `4,373 → 2,186 MB/s` −50%, preset 1 −49%, preset 2 `6,559 → 4,373 MB/s` −33% full width, preset 3 −46%, preset 4 `5,174 → 2,587 MB/s` −50% and DPU clock `417 → 269 MHz`); rebuilt RPM `mangohud-0.8.4-1.fc44.armada.aarch64.rpm` (1,935,928 bytes, sha256 `961dfbed…`) built/tested on `odin3` (Valheim, all presets; Steam/QAM buttons tested interactively by human — caveat removed); artifacts `artifacts/mangohud-overhead/h2-validation/` (experimental two-patch), `artifacts/mangohud-overhead/h2-pr1150-validation/validation.json` (final), and `artifacts/h2-armada-changes/` (Armada branch `h2-overlay-bandwidth` `858324c`+`8a7aeb5`, force-pushed to `geeksville/armada`, PR #1150).

**Phase 1.6 (measurement & reporting) is implemented and validated on Intel.**
**Phase 1.6 (measurement & reporting) is implemented and validated on Intel.**
`swapper/src/measure.rs` samples the game process tree at 1 Hz (CPU cores,
RSS/PSS and % of physical RAM, IO, system CPU/PSI, temperatures, RAPL/battery,
GPU busy/clock/power, FPS via MangoHud CSV or `SIM_FPS` markers), writes
`~/.local/state/nativizer/measure/last.csv`, prints a short summary on exit and
emits the same as JSON with `--json`; `nativizer report` re-prints it. Observation
mode now supervises+measures by default (`--no-measure` restores `exec`,
`--observe` forces the FEX baseline on aarch64), and SIGTERM/INT/HUP produce a
report before exiting. Validated: 41 unit tests, `just test`, sim marker and
MangoHud FPS, the real depot (`fps=120.9`, RSS 2.10 GB/PSS 2.05 GB, 1.22 cores,
temps/GPU watts, `steam=ok`, complete report on `--timeout`), and the ARM64
cross-build under qemu. Plan/validation record: `doc/plans/measure.md`.

**FEX-Emu debug capture (2026-12-13).** `swapper/src/fex.rs` +
`--fex-debug[=none|jit|tso|thunks]` (env `NATIVIZER_FEX_DEBUG`/`NATIVIZER_FEX_TEST`,
capture root override `NATIVIZER_FEX_DIR`). It forces observation (a FEX bug only
exists on the FEX path), sets `FEX_SILENTLOG=0`/`FEX_OUTPUTLOG`/`PROTON_LOG=1`
on the child only, applies the triage override (`FEX_MULTIBLOCK=0 FEX_O0=1`, the
three TSO flags, or `FEX_THUNKCONFIG=""`), tees stdout/stderr, and writes
`~/.local/state/nativizer/fex/<appid>-<epoch>/{fex.log,game-output.log,env.txt,run.log,README.txt}`
with `fex/last` symlinked. `env.txt` carries `uname -rm`, page size, kernel,
`FEXGetConfig --version`, `~/.fex-emu/RootFS` and `vulkaninfo --summary` (3 s
cap). MangoHud is not injected unless `--fps=mangohud`; `--measure` stays
optional (the capture supervises either way). `just target-fex-debug` drives it
on the device; validated by 52 Rust tests + a live local `/usr/bin/env` run
(child env and files checked), plus the aarch64 cross-build.

**Second target generalization (2026-12-12, later): profile system + Songs of
Syx demo.** The launcher is no longer Necesse-specific. It resolves the app id
from `SteamAppId`/`SteamGameId` (or `--appid`), reads the appmanifest/JRE/jars,
and matches `PROFILES` (`Necesse`, `Songs of Syx Demo`); unknown Java games get a
generic fingerprint (inspect-only on aarch64, `unverified-profile`). Packr
launchers are supported by reading the game's `config.json`
(`mainClass`/`classPath`/`vmArgs`) and substituting
`<runtime>/bin/java <vmArgs> -cp <classPath> <mainClass>`; a profile's required
Java major is enforced (`runtime-too-old`). The demo (appid 1279600, build
21240577) ships a fat jar with per-platform LWJGL natives (including arm64),
Java 21, and a Packr `songsofsyx` launcher. Validated on Intel: observation
60 FPS/283 MB RSS/1.07 cores, forced Packr swap with the demo JRE 21 at 59.8 FPS,
`decision=swap`, `launcher=packr`. `bin/run-steam-game.sh` + Just recipes
(`games`, `status-game`, `install-game`, `run-game`, `measure-game`, `run-syx`,
`measure-syx`) are the generic harness. Recon script (`probes/inspect-necesse.sh`)
now accepts any `APPID` and inspects Packr/fat-jar layouts.

**Third target: Space Haven + LibGDX (2026-12-12, later).** Added appid `979110`
(profile `Space Haven`, build `23680735`) and `Framework::LibGdx`. Inspection now
reports `framework`, `libgdx`, `libgdx_version` (1.12.1), `libgdx_arm64_bundled`
and `lwjgl_arm64_bundled`. Space Haven's `MainClass` disables LibGDX's loader and
asks LWJGL for `gdx64`/`gdx-freetype64`, so the launcher stages
`swapper/native-overrides/libgdx/1.12.1/linux-arm64/` with aliases
(`libgdx64.so`, `libgdx-freetype64.so`, optional Steamworks `*64.so`) and
prepends it to `-cp` / `java.library.path` on aarch64. `NATIVIZER_LIBGDX_LIBS`
overrides the payload; `bin/run-steam-game.sh` now detects any Packr launcher
(`spacehaven`, `songsofsyx`, or config.json candidate). Validated on Intel:
observation `fps=120.6`, RSS 1012 MB; forced host-JVM swap `fps=120.8`,
RSS 718 MB, `decision=swap`, `launcher=packr`, `framework=libgdx`. The bundled
Steamworks4j is 1.10.0 x86-only (ARM pair still pending).

**Phase 1 scaffolding is done and validated on Intel.** `probes/necesse-sim`
(the renamed `necesse-probe`) is a real reproducer: Gradle wrapper 9.7.1,
pinned LWJGL 3.4.1 (both x64 and arm64 natives), the game's
`steamworks4j-1.10.2-FAIR` jar, and subsystems for env/classpath precedence,
GLFW+OpenGL, gamepads, OpenAL, Steamworks and native-extraction (`/proc/self/maps`).
It passes end-to-end in the devcontainer, including a **real Steamworks init**
with Steam installed on demand and logged in (`AppBuildId=27112537`, 51
achievements, 2 UGC items; a full-stack `--steam` run passes).

`tools/target` adds the SSH deploy/run/collect harness for the ARM64 target
(`check`, `build`, `deploy`, `run`, `deploy-run`, `collect`, `logs`), with
`TARGET_LOCAL=1` running the whole flow inside the devcontainer so it can be
validated without the device. `swapper/` now holds the Rust launcher skeleton: a
dependency-free fingerprinter that reports `match=true`, `decision=swap` against
the installed depot, with a validated `aarch64-unknown-linux-gnu` cross-build
(325 KB stripped) and a qemu smoke test.

The next real work is still the **aarch64 `libsteamworks4j.so`** (build from
1.10.2 source, link against Valve's SDK 1.64 ARM64 `libsteam_api.so`, diff the
369 exports), then running `--steam` on the device. Day-to-day builds run in
the repo **devcontainer** (`.devcontainer/`), which mirrors the validated
toolchain. Build/run instructions: `doc/plans/build-and-test.md`.


## Recent Changes

- 2026-12-25: **SD-card btrfs mount options documented + hardened (`tools/armada-btrfs.sh`, `/etc/armada/sd-btrfs-mount.sh` on odin3).** `MOUNT_OPTS` is now `noatime,compress=zstd:3,discard=async,nodev,nosuid` (was `noatime,compress=zstd:3,discard=async`): `noatime` (implies `nodiratime`) already stops all access-time writes, `nodev,nosuid` is removable-media hardening (`noexec` deliberately omitted — Steam runs games from the mount). Verified on odin3's btrfs card: the kernel auto-adds `ssd` (rotational=0) and `space_cache=v2`, and the card exposes discard (`DISC-MAX` 104 MiB, 4 MiB granularity) so `discard=async` fits. Kept btrfs defaults on purpose: checksums (`datacow`/`datasum`, catches SD bit rot), no `autodefrag` (extra writes), barriers on + `commit=30` (raising `commit=` writes less often but loses more on power loss). Rationale lives in the mounter header and `doc/reports/btrfs.md`; the manual mount examples in `tools/odin3-backup/{README.md,odin3_backup.py}` were synced. Device `/etc/armada/sd-btrfs-mount.sh` updated in place (no remount/format; at that moment odin3 had the ext4 `sd512` card inserted, btrfs card absent). `bash -n` + shellcheck (script and embedded mounter) pass.

- 2026-12-24 (later 3): **`tools/armada-btrfs.sh` legacy cleanup removed; btrfs SD mounter hardened for physical card removal.** Dropped the `LEGACY_UNIT`/`LEGACY_TMPFILES` (`run-media-armada-sd1tb.mount`, `armada-sd1tb.conf`) refs and `remove_legacy()` (odin3 already migrated; kept a `cleanup_stale_links()` for broken `/run/media` symlinks). While validating, the odin3 card was physically pulled (20:02:32) and left a stale `btrfs <missing disk>` mount at `/run/media/armada/sd1tb`: on a real removal the `/dev` node and `/sys/block/<disk>/device/type` are already gone (old mounter exited early) and btrfs reports the mount source as `<missing disk>` so `findmnt --source /dev/mmcblk0p1` matches nothing. Mounter `sd-btrfs-mount.sh` now: allows the `remove` path without the sysfs type check (only `add` requires `SD`), unmounts any stale btrfs mount under `/run/media/armada/*` whose source is empty/`<missing disk>`/not a block device (plus its `/run/media/<label>` symlink), and on `add` lazily unmounts a stale mount at the target path before mounting the fresh card. Verified the new remove handler live on the real stale odin3 mount (`unmounted stale /run/media/armada/sd1tb`, symlink removed, no mounts left) and deployed the updated mounter to `/etc/armada/` (device copy diff-matches the repo). Card is currently **not inserted** in odin3 (`ls /sys/block` has no `mmcblk`), so the re-insert path could not be re-tested; Steam logged `Drive removed` and keeps `/run/media/armada/sd1tb` in `libraryfolders.vdf`.

- 2026-12-24 (later 2): **Added `tools/armada-btrfs.sh` and replaced odin3's UUID-hardwired SD mount unit with a generic btrfs SD-card mounter.** The tool (run on the device, self-elevates with sudo; `--yes`, `--label`, `--device`, `--dry-run`, `--help`) finds the SD card (mmcblk disk with `device/type == SD`, never system storage), warns + asks for confirmation before formatting only if the card is not already btrfs (GPT + `mkfs.btrfs -L <label>`, default `sdcard`), writes the Steam volume metadata (`steamapps/{common,downloading,temp,shadercache,compatdata,workshop,sourcemods}` + root owned `1000:1000`, `compression=zstd:3` property), then installs/enables `/etc/armada/sd-btrfs-mount.sh` + `/etc/udev/rules.d/99-zz-armada-sd-btrfs.rules` (no UUID: matches any `mmcblk[0-9]*p[0-9]*` with `ID_FS_TYPE=btrfs`; add/remove handlers run under `systemd-run`, mount at `/run/media/armada/<label>` with `noatime,compress=zstd:3,discard=async`, create `steamapps/` + `/run/media/<label>` symlink, unmount on remove) and removes the legacy `run-media-armada-sd1tb.mount` + `armada-sd1tb.conf` if present, reloads udev and triggers the mount. odin3 migrated (`card already btrfs (label sd1tb); skipping format`, legacy unit/tmpfiles gone, `/etc/armada/sd-btrfs-mount.sh` 0755, generic rule installed, hotplug remove/add cycle verified, Steam re-detects `/run/media/armada/sd1tb`). Lesson: metadata must be written **on the final `/run/media/armada/<label>` mount**, never a temporary mount — Steam adds any mounted drive containing `steamapps/` to `libraryfolders.vdf` (a `/tmp/tmp.*` temp mount in the first run created a stray library entry, removed again via sddm stop + `fix_libraryfolders.py 2`). `tools/odin3-backup` `etc` group now only needs `/etc/armada` + the `99-zz` rule (restore reloads udev and triggers `mmcblk*p*`); Justfile `test` shellchecks the tool and its embedded mounter; READMEs/skill updated.

- 2026-12-24 (later): **odin3 SD card reformatted to btrfs (`label sd1tb`, 927 GiB SPCC, GPT) with `compress=zstd:3` and auto-mounted as a Steam library.** Armada's stock SD automount (`/usr/lib/hwsupport/steamos-automount.sh`, udev `99-steamos-automount.rules`) only accepts ext4, so the user's earlier btrfs format was never mounted (`wrong fstype: btrfs`) and Steam only knew the old ext4 `sd512` card. Fix: `parted` GPT + `mkfs.btrfs -L sd1tb` (UUID `397caed1-16c2-4aff-a64d-d4c150c4ce43`), root subvolume + `steamapps/` owned `armada:armada`, `compression=zstd:3` property set on the root subvolume (inherited) plus `compress=zstd:3` in the mount options (verified: 16 MiB compressible test → ~512 KiB, dmesg `use zstd compression, level 3`), and an `/etc`-only automount: `/etc/systemd/system/run-media-armada-sd1tb.mount` (`DefaultDependencies=no`, `After/Wants=systemd-tmpfiles-setup.service`, `What=/dev/disk/by-uuid/…`, `Where=/run/media/armada/sd1tb`, `noatime,compress=zstd:3,discard=async`), `/etc/udev/rules.d/99-zz-armada-sd-btrfs.rules` (`SYSTEMD_WANTS` on add, UUID-matched) and `/etc/tmpfiles.d/armada-sd1tb.conf` (`/run/media/armada`, mount point, `/run/media/sd1tb` symlink). First unit version had an ordering cycle at boot (`After=systemd-tmpfiles-setup` + mount default `Before=local-fs.target`) → `DefaultDependencies=no` fixed it. Steam in Game Mode auto-adds the library live (`NotifyAddDrive ... /run/media/armada/sd1tb/steamapps`; contentid `3682145890422340803` in the card's `libraryfolder.vdf`); the stale `sd512` entry was removed from both `libraryfolders.vdf` copies with sddm stopped (`systemctl stop sddm` → edit → `start`; stopping the user unit just respawns via sddm autologin). Validated hotplug remove/add trigger cycle, a full reboot (mounted at boot, no cycle) and Steam logs; journal still shows the stock script's harmless `wrong fstype: btrfs` line each insert. Backups: `~/sd-card-fix-backup-20261224/` on device and `artifacts/sd-btrfs-fix/` (old `libraryfolders.vdf`, config files, helper scripts). `tools/odin3-backup` now backs up the three `/etc` files in its `etc` group, restores/re-triggers the mount, and its README/runbook uses `sd1tb` (plus the manual btrfs first-mount step on a virgin install).

- 2026-12-24: **Skills refresh after the Armor/Factorio work.** Added `.clinerules/skills/armor-translator/SKILL.md` (Armor submodule/branches, devcontainer cross-builds incl. `tools/armor-build.sh` vs the fast `armor/tools/build-armor-dll.sh --standalone` (~25 s), `armor-linux` rootfs/guest tests, Proton prefix translator swap via `HKLM\Software\Microsoft\Wow64\{amd64,x86}` + `system32` DLL + `proton runinprefix` + `/proc/<pid>/maps`, `ARMOR_*` knobs/telemetry, measured optimization lessons, checklist). Updated `.clinerules/skills/target-container-build/SKILL.md` (long device runs must use `systemd-run --user --collect`, not `setsid`/`nohup` — logind kills the ssh session scope; new "Armada packages and PRs" and "Device state, backup and restore" sections pointing at `armada/AGENTS.md`, `packages/build-local.sh`, `tools/odin3-backup`), `debug-stacked-runtimes` (WoW64 translator selection is a prefix-registry knob channel, identity row, `proton runinprefix` stdout note, removed dangling `debug-live` reference), `mac-on-arm-linux` (current `8db20c3` patch list/PR #155, patch-hygiene rule, build without a docker socket, Stage E OOM/giant allocations, missing Darwin math/Unwind symbols and image-decode/ownership/MSL-bench lessons), `perf-capture` (scripted input can be ignored, focus 769 overlay, translator identity in maps), `benchmarking` (Armor-skill cross-ref, fast DLL build, factoriobench submission caveat) and `reverse-engineering` (Mach-O/capstone cross-ref). `doc/plans/armor.md` links the new skill.

- 2026-12-24: **Benchmarking skill expanded with Class B/C tooling and PMU lessons.** `.clinerules/skills/benchmarking/SKILL.md` now documents three classes — A interactive Steam game (`nativizer --measure` + `compare.py`), B headless CLI compute (`armor/benchmarks/`: `tools/fetch.sh`, `run.py`, `analyze.py`, `benchwrap`; CoreMark/Dhrystone/zstd/primesieve/STREAM/c-ray), C deterministic Factorio simulation (`tools/factorio_bench.py`: `fex` / `armor:proven|game|strict` / `machlator` / `native`, factoriobench map, checksum gate, registry DLL switching) — plus cross-engine comparison rules (same binary/checksum, TSO parity, warm vs cold translator, Performance profile + thermal drift) and PMU interpretation lessons (`itlb_walk`/`l1i_refill` aren't proxies for cycles; split `br_immed_retired`/`br_return_retired`/indirect; not-taken branches cost 0 fetch bubbles; taken branches/BTB footprint drive `stall_frontend`). `doc/benchmarks.md` gained Class B/C summary tables (Armor vs FEX compute suite; Factorio machlator/native/fex/armor) and record-format rules; `perf-capture` skill cross-references updated.

- 2026-12-24 (later): **Factorio (`427520`, macOS arm64 2.1.28 `space-age`) now launches, decodes all 8,808 sprites, and runs at 60 FPS under Machlator on `odin3`; upstream PR opened: [K1rAQu/Machlator#155](https://github.com/K1rAQu/Machlator/pull/155).**
  - Six game-agnostic patches exported to `mac-experiment/patches/common/fixes/0001`–`0006` and pushed to `geeksville/Machlator:pr-factorio` (`e383cf9`, based on upstream `8db20c3`, standalone build 143/143 with 0 warnings in touched files):
    - `0001` (`1b4481c`): Vulkan/Metal GPU allocation guard (`alloc_guard.hpp`, `vk_context.{hpp,cpp}`, `metal_runtime_mem_resources.inl`, `alloc_guard_test.cpp`) — refuses allocations past device limits or RAM headroom (trimming once before refusing), preventing handheld OOM kills.
    - `0002` (`2965902`): `-[NSData initWithBytesNoCopy:length:freeWhenDone:]` & `initWithBytesNoCopy:length:` (`frameworks_core.cpp`) — root cause of Factorio's 7.7 GiB `MTLBuffer` (nil `NSData` → uninitialized width/height).
    - `0003` (`9c7178f`): Real PNG (`libpng16.so.16`) & JPEG (`libjpeg.so.62`/`.8`, ABI 62 & 80 in `jpeg_abi.hpp`; Android `AImageDecoder`) decoding in `NSBitmapImageRep -bitmapData` + `-colorSpace`/retag/convert (`image_decode_test.cpp` 24/24 PASS on x86-64 & aarch64).
    - `0004` (`348bae7`): MSL `size_t`/`ptrdiff_t`/`long`/`ulong`/`int64_t`/`uint64_t` non-type template parameters (`spvUnsafeArray`) and matrix helper return types (`float3x3 saturationMatrix()`) — Factorio MSL corpus 309→**330/330 ok**.
    - `0005` (`75ee27d`): Mark `NSBitmapImageRep` pool-managed so `+[NSBitmapImageRep imageRepWithData:]` releases decoded RGBA buffers when the caller drains its `NSAutoreleasePool` (fixed ~18 GiB sprite-loader OOM leak).
    - `0006` (`e383cf9`): Register `___fpclassify{d,f,l}` (mapped to Darwin `FP_*` 1..5 — missing `___fpclassifyd` caused `0.0` to format as `0e-2147483648` → missing `parameter-0e-2147483648.png`), `___isfinite{f,l}`, `___is{nan,inf,normal}{d,f}`, `_mblen`, and missing `__Unwind_*` personality/backtrace symbols (`GetIPInfo`, `GetLanguageSpecificData`, `GetRegionStart`, `GetGR`, `GetDataRelBase`, `GetTextRelBase`).
  - Installed on `odin3` as `machlator-dev 0.5.93-dev+g8db20c3+fixes` (sha256 `8c84815e…`): all 106 MSL functions compile (0 errors), 8,808 sprites load into 3.86 GiB atlases (process RSS ~1.5 GiB, 0 swapped), GPU compression self-test passes (`YCoCgDXT PSNR: 35.83, BC3 PSNR: 33.82`), `Factorio initialised`, **60.0 FPS**.

- 2026-12-24: **Machlator dev base refreshed to upstream `8db20c3` (0.5.93) — Factorio (appid `427520`, macOS depot) still crashes on launch, now OOM-killed after a 7.7 GiB `MTLBuffer`.**
  - `mac-experiment/machlator` fetched: `upstream-main` == `upstream/main` `8db20c3` (`Version 0.5.93 (494)`, 68 commits after `2439b49`, incl. `972dc40` "Metal source: more of the language" which adds `precise::`/`fast::` qualifiers). Superproject gitlink was already `8db20c3` (`b715ad9`); the device's `machlator-dev` was stale at `0.5.49-dev+g2439b49`.
  - Rebased our patch series onto `8db20c3` in a scratch worktree: `patches/common/optimize/0001` (keep both upstream's `emit_exact_ubo_load`/`row_number`/`emit_row_load` and our `emit_stage_args_word`; `kShaderCacheVersion` 73→74), `0002` (upstream comment rewritten; `turnip_cache` logic unchanged), `0003` (clean); **deleted obsolete `patches/jvm/fixes/0001` (UseZGC)** — 0.5.93 `runtime/engines/java/java_vm.cpp` adds `-XX:-UseZGC` itself when the 4 TiB heap address can't be mapped; the CoreFoundation locale patch renumbered `jvm/fixes/0001` and trimmed (upstream now registers `_kCFCoreFoundationVersionNumber`, `_CFTimeZoneCreateWithName`, `_SCDynamicStoreCopyProxies`; `_CFTimeZoneCopyLocalizedName` falls back to UTC). Series re-exported, verified clean `git am -3` on a fresh `8db20c3` worktree.
  - **Build without docker/podman** (this devcontainer is a podman sandbox with no socket): replicated `linux/docker/Dockerfile` locally — arm64 apt packages (`lld-18`, `ninja-build`, `libc6-dev:arm64`, `libgcc-13-dev:arm64`, `linux-libc-dev:arm64`, `libx11*`/`libxcb*`/`libpulse`/`libvulkan` arm64, `libxcb-xinput`), LLVM 18.1.8 runtimes (`libc++`/`libc++abi`/`libunwind`, `LIBCXX_ABI_NAMESPACE=__ndk1`) → `/opt/ndkcxx`, FFmpeg 8.0.1 headers → `/opt/ffmpeg8/include` (configure + copy `*.h`; no libs needed for the unstripped binary); `python3 linux/build_linux.py -j $(nproc) --version 0.5.93` → 143/143, 45,423,168 B unstripped (`artifacts/build/machlator-8db20c3-patched`, sha256 `643fedf9…`), installed to `odin3` `~/.local/share/Steam/compatibilitytools.d/machlator-dev` as `0.5.93-dev+g8db20c3`.
  - **Offline MSL bench** (host clang++ build of `tests/test_msl/msl_bench_main.cpp` + `msl_*.cpp` + `air_*.cpp`; `/tmp/factorio-metal-flat`, 110 `.metal` from `factorio.app/Contents/data`, 3 variants each): **309 ok / 11 fail**. `splash-screen-background-frag` (`fast::clamp`) now compiles (was the 0.5.49 crash: `33:20: call of an expression that is not a function name`; first 4 shaders compiled then `ShaderCompilationError` at 0.147 s, 18:03 run). Still failing: **`compress-bc4-frag`, `compress-rygDXT-frag`, `compress-ycocg-dxt-frag`, `ghost-shimmer-frag`, `territory-overlay-frag`** (`template<typename T, size_t Num> struct spvUnsafeArray` — `msl_parser.cpp` only accepts `int`/`uint`/`short`/`ushort`/`uchar`/`char` template params) and **`final-postprocessing-frag` + `final-postprocessing-custom-frag`** (`31:1: helper functions returning float3x3 are not supported` — `msl_to_air.cpp` `ret_t_` check allows void/`is_num`(scalar+vector)/struct/handle only, `MType::Array`+`mat` rejected). These would crash the game after the memory issue is fixed.
  - **Run on `odin3` (18:12, Machlator 0.5.93, via `steam -applaunch 427520`, compat mapping `machlator-dev`):** passes 4 shader libraries, Steam init (`SteamClient023` wrapped), Metal init (`Initialised Metal:[1] Apple M3 (Machlator Adreno 830)`, 1920×1080@120 Hz), audio (`AAudio 44100 Hz`), fonts, splash image, `wube-logo.png`; then `Large buffer: 7719.8 MiB, storage mode 0, MTLBuffer(len=8094768512) from 0x100c9fbf8<…` and ~8 s later **kernel OOM kill** (`dmesg -T` 18:12:27 `GpuWatchdog invoked oom-killer … task=machlator, pid=84278`; `Out of memory: Killed process 84278 (machlator) total-vm:9295544kB, anon-rss:16kB, … oom_score_adj:900`). At 18:12:21 `shmem:11918232kB`, `unevictable:11624536kB`, `all_unreclaimable? yes`. Cause: Factorio defaults `[Graphics quality: high] [Video memory usage: all] [DXT: high-quality]`; shared (storage 0) buffers are host-visible Vulkan memory (shmem/dma-buf, unevictable on Turnip) and `new_mtl_buffer()` `memset`s them → 7.7 GiB + existing GPU allocs exceeds the 15 GB device. Early `Signal 11 … guest crash handler 0x101c415d0` at startup is present in both the 0.5.49 and 0.5.93 logs and is benign (game continues). Steam session restarted after the OOM (user). Write-up: `mac-experiment/recon/06-factorio-launch-2026-12-24.md`; docs updated (`patches/common/README.md`, `patches/jvm/README.md`, `mac-experiment/README.md`, `build-machlator.sh` comment edit, `SKILL.md` base note).

- 2026-12-22 (later 7): **Star Wars: Zero Company (`2075800`) on odin3 — Bit Reactor background-system CVars (`br.BackgroundRayCaster.*`, `br.Camera.*`, `br.ObjectHiding.EventDrivenClean`, `br.npc.Optimizations`, `br.portraits.renderDelta`) tried and reverted as not useful (`b74adf3` in `zero-company/`).**
  - Added `br.BackgroundRayCaster.NumThreads=2`, `MSSleepPerChunk=1`, `br.Camera.SuspendIdleCoordinators=1`, `br.camera.enableslowtick=1`, `br.Camera.BackgroundRefreshHz=15`, `br.ObjectHiding.EventDrivenClean=1`, `br.npc.Optimizations=1`, `br.portraits.renderDelta=0.5` to `main.lua`, `DeviceProfiles.ini` (both profiles), `Engine.ini` `[SystemSettings]`, and repacked `ZZZ_SteamDeck60_P.pak`. Skipped `br.audio.ToggleEarlyReflections`/`ToggleWwiseSpatialAudio` (console toggle commands, not value CVars).
  - Retest (`odin3`, Performance profile, tuner active, fresh launch + 8× A via harness; session `20261222-222548-star-wars-zero-company`, snapshot `20261222-222939-busy-br-cvars2`): 28.3 FPS / GPU 609.1 ms/s / CPU 5.06 cores, but the fresh-launch + A-press scene was not pixel-identical to the user-positioned busy scene and no reliable gain over the thread tuner could be attributed. User judged not useful → reverted (`b74adf3`), device files re-deployed to the reverted state. Retained observation: the game deletes `Saved/Config/Windows/Engine.ini` after launch (startup CVars belong in the pak's `Default*.ini`/`DeviceProfiles.ini`, runtime CVars in `main.lua`).

- 2026-12-22 (later 6): **Star Wars: Zero Company (`2075800`) on odin3 — added unprivileged UE5 background-worker thread tuner (`80d5294` in `zero-company/`), validated ABBA (+11.5% unprivileged) and live launch auto-tuning.**
  - Confirmed `Background Work` threads are real UE5 `ParallelFor`/frame tasks (pinning them to 1–2 cores drops FPS `29.6 → 23.6 → 20.7`), NOT idle spin loops, and Wine/Proton's `RLIMIT_NICE=0` prevents UE5 from separating `GameThread` (`nice 0`) from `Background Work` (`nice 3`) strongly enough. Pure unprivileged ABBA (pinning `Background Work`/`PSOPrecompilePo`/`BackgroundThrea` to non-Prime `cpu0-5` at `nice 15`, leaving `GameThread`/`RenderThread 0`/`RHIThread`/`Foreground Work` on `0-7` `nice 0`): **A1 `28.57` → B1/B2 `30.77 / 32.98` (+11.5% mean, Prime `c6` `2649 → 2841 MHz`, cooling state `8 → 7`) → A2 `28.59 FPS`**.
  - Added `zero-company/odin3/thread_tuner.py` + `swzc-thread-tuner.service` (auto-detects Prime vs non-Prime via sysfs `cpu_capacity`, no-op on homogeneous CPUs like Steam Deck, excludes `CrashReportClient`), wired into `install_odin3.sh` and `uninstall_odin3.sh`, deployed to `odin3`, and verified automatically tuning all 14 background threads (`6x Background Work`, `6x PSOPrecompilePo`, `2x BackgroundThrea`) on fresh launch `PID 69017`.

- 2026-12-22 (later 5): **Star Wars: Zero Company (`2075800`) on odin3 — re-enabled FSR / Vela upscaling (`1c00b6c` in `zero-company/`), verified Vela NPU running in busy scene, and diagnosed Performance-mode CPU throttling + worker-thread contention (+21% A/B win).**
  - Removed forced `r.FidelityFX.FSR.Enabled=0` / `r.NGX.Enable=0` / `r.XeSS.Enabled=0` / `r.ScreenPercentage=100` / `r.AntiAliasingMethod=2` / `UpscaleType=TAAU` overrides across `main.lua`, `Engine.ini`, `DeviceProfiles.ini`, `Scalability.ini`, `install.sh`, and repacked `ZZZ_SteamDeck60_P.pak` (V11 via `repak`). Deployed to `odin3` and verified (session `20261222-214956-star-wars-zero-company`, snapshot `20261222-215332-busy-fsr-up`): Vela NPU (`fsr4npud_nf4_k1h_360`, 640×360 → 1920×1080) now runs continuously in the busy scene (**6,000+ jobs, HTP 2.3–2.4 ms, 0 errors/fallbacks**), dropping GPU load to **56–66%** (~24 ms/f).
  - Found why Performance mode + FSR UltraPerformance still sat at ~25–27 FPS: (1) thermal throttling at **92–93 °C** (`cooling_device2 cpufreq-cpu6` state 9/15 clamps Prime cores to **2.44 GHz**, barely above Balanced's 2.25 GHz); (2) UE5's 8 `Background Work` threads (`nice 3`, 2.1–2.5 cores) + 4 `Foreground Work` threads (1.1 cores) contend with `GameThread` for Prime cores (`50–194 ms/s` runqueue wait, CPU PSI 29%). Live A/B (`GameThread`/`RenderThread`/`RHIThread` `nice -5`, `Background Work` pinned to `cpu0-5` `nice 10`) immediately jumped flips **`27.0 → 32.6 FPS` (+20.7%)** and reverted cleanly to **`28.0 FPS`**.

- 2026-12-22 (later 4): **Star Wars: Zero Company (`2075800`) on odin3 — diagnosed ~18–22 FPS & fixed upstream `SWZC_DeckOptimizer` 2 s `FindAllOf` hitch in `zero-company/` (`odin3` branch).**
  - High-frequency (250–500 Hz) live trace of `PID 22950` (`vkd3d-swapchain`, `drm-engine-gpu`, `GameThread` `schedstat`) found three causes for low FPS with "neither CPU nor GPU maxed": (1) upstream `SWZC_DeckOptimizer/Scripts/main.lua`'s `LoopAsync(2000)` watcher called `UEHelpers.GetWorld()` → `FindAllOf("PlayerController")`, scanning all of `GUObjectArray` on `GameThread` every 2.00 s (**5 × 140–175 ms freezes per 10 s**, GPU idle ~1 ms); (2) single-thread `GameThread` bottleneck (~35–43 ms/frame running + 5–11 ms runqueue wait at Balanced 2.23 GHz under FEX `compatible`, showing ~60% aggregate CPU); (3) native 1080p GPU cost (~35–40 ms/frame because Lua kills FSR/Vela upscaling) + 60 Hz vblank quantization (`50.0`/`66.7 ms` = 3/4 × 16.67 ms under `GAMESCOPE_FPS_LIMIT=60`).
  - Fixed `get_world()` in `zero-company/Layer2_Runtime_Optimizer/.../SWZC_DeckOptimizer/Scripts/main.lua` to use `UEHelpers.GetGameViewportClient().World` (cached `Engine`, true O(1)) with `GameInstance:GetWorld()` fallback. Deployed and verified on `odin3` (session `20261222-212141-star-wars-zero-company`, snapshot `20261222-212737-busy-o1-watcher`): `UE4SS.log` confirmed `world watcher using O(1) Engine.GameViewport.World` + `MapLoadPass1/2/3`, **0 freezes >120 ms** (down from 5 per 10 s), and mean busy-scene FPS rose **22.4 → 24.9 FPS (+11.2%)** (DRM flips 22.4 → 25.5/s). Game left running in busy scene; logger stopped.

- 2026-12-22 (later 3): **Star Wars: Zero Company (`2075800`) on odin3 — Task 4 busy-scene capture; user handling 1080p/Vela tuning separately.**
  - Busy-scene capture (`tools/perf_capture.py`, user-positioned scene, session `20261222-205905-star-wars-zero-company`, snapshot `20261222-205941-busy`, 30 s): **22.4 FPS**, DRM flips 22.4/s, game GPU 757.5 ms/s (75.8%), game CPU 4.68 cores, GPU 1100 MHz (94% residency), CPU 86.7 °C / GPU 84.6 °C.
  - Causes/observations recorded in `doc/plans/zero-company-optim.md` Task 4: (a) power profile was **Balanced** → `[underclock.SM8750.medium]` caps CPU at 2.227/2.246 GHz (`scaling_max_freq`, governor conservative, cooling state 0); quick Performance A/B gave ~24.55 vs 23.78 FPS (GPU busy 866 vs 794 ms/s, CPU 93 vs 85 °C), profile restored to Balanced. (b) Vela/OptiScaler created `640x360 -> 1920x1080` FSR4 context at boot (NPU HTP 1.8–2.2 ms/job, 1200 jobs) but NPU/OptiScaler logs stop before the mod's `MapLoadPass1` — the mod Lua sets `r.FidelityFX.FSR.Enabled 0`, `r.ScreenPercentage 100`, `r.AntiAliasingMethod 2`, `r.TemporalAA.Upsampling 0` at map load, so FSR/Vela upscaling is inactive in the scene; the game's own `SWZeroCompany.user_settings` still has FSR 33.33% / UltraPerformance / TargetFrameRate 45 and rewrites GUS. (c) three DPU planes (MangoHud 1920×64 + blank overlay), HDR on, 120 Hz display, gamescope fps_limit=60.
  - User will handle the 1080p/Vela/tuning subtasks separately; those 3 bullets were removed from Task 4 in the plan. No FEX tuning attempted. Game left running on odin3 (user positioned), power profile Balanced, logger stopped.

- 2026-12-22 (later 2): **Star Wars: Zero Company (`2075800`) on odin3 — Option B mod submodule added, odin3 deploy scripts, initial launch validated; plan `doc/plans/zero-company-optim.md`.**
  - New submodule `zero-company/` = `github.com/geeksville/zero-company-steam-deck` (fork of `leviritchie/zero-company-steam-deck`, base `f4f5201` v1.8); local branch `odin3`. Plan doc `doc/plans/zero-company-optim.md` has the subtask list (incl. Task 1: convert upstream Layer 1 config pak to patch-on-top-of-the-game — the pak currently carries full copies of the game's `SWZeroCompany/Config/Default{Engine,DeviceProfiles,Scalability,VTPools}.ini`, incl. 82 KB per-map `DefaultVTPools.ini`).
  - Submodule `odin3/`: `armada_tweaks.py` (edits `/etc/armada/game-tweaks.json` `games["2075800"].env.WINEDLLOVERRIDES`, `;`-separated entry parsing like Armada's `game_fixes.py`, once-only backup; tested round-trip offline), `install_odin3.sh` (calls upstream `install.sh --no-framegen`, sets Armada env, warns if Steam LaunchOptions lack `armada-game-launch`), `uninstall_odin3.sh`, `deploy.sh` (workstation: caches upstream release zip in `.cache/`, merges release + checkout, rsyncs to `armada@odin3:~/zero-company-deploy/bundle`, runs over ssh; `--uninstall/--dry-run/--host/--game-dir`), `README.md`. No lsfg-vk (Vela via Decky plugin for frame gen).
  - Deployed on odin3 and launched via `tools/perf_capture.py start --app "Zero Company"` (session `20261222-204016-star-wars-zero-company`): UE4SS v3.0.1 loaded, four Lua signature scans ~11–13 s each under FEX, `[SWZC_DeckOptimizer] v1.8 loaded`, `MapLoadPass1/2/3 [MISSION]: lightDist=26 shTrim=11 skel=49 edOff=3 comp=36 act=5`, rendering at `flips/s=30.8`, `fps=22.4`, `game_gpu=896.9 ms/s`, no crash. `~/.local/share/Steam/steamapps/compatdata/2075800/.../GameUserSettings.ini` backed up `.orig.bak` and patched by upstream installer; `/etc/armada/game-tweaks.json` backed up `.zero-company.bak`.
  - Finding: Vela `vela-launch` sets `WINEDLLOVERRIDES=dxgi=n;dxgi=n,b`, but `armada-game-launch` replaces it with our game-tweaks `dwmapi=n,b`; Vela's OptiScaler still loads (kit overlay `dxgi.dll` + Proton `dxgi=n`; `kits/2075800/OptiScaler.log` shows Turnip Adreno 830 D3D12 device, FSR4 hook, XeSS/NGX init) and the NPU layer creates devices. Task 4 still to tune 1080p/Vela upscaling (mod forces TAAU 100% / FSR off).
  - Next: Task 1 provenance/patch conversion, Task 4 perf/busy-scene (needs user scripting), uninstall round-trip, upstream PR.

- 2026-12-22 (later): **`tools/odin3-backup/` — pre-flash backup / post-reinstall "fixup" tool for odin3, validated and already run (912 MiB on the SD card).**
  - `odin3_backup.py` (stdlib Python 3, runs on the device, self-elevates with sudo; GNU tar archives + `manifest.json` with sha256) with `backup | restore | status | uninstall | groups`; `odin3-backup.sh` wrapper scp+ssh for the pre-wipe path; `README.md` has the full restore runbook. Backup root is `<SD>/odin3-backup/` on `/run/media/armada/sd512`, self-contained (`odin3_backup.py` + `README.txt` + `manifest.json` + `groups/*.tar`).
  - Groups (default): `etc` (armada/game-tweaks, hostname, locale, `plugin_loader.service`, `vela-npu-boot.service` + wants links, `sudoers.d/vela-npu-update`; `%wheel NOPASSWD` recorded and re-applied as `/etc/sudoers.d/10-wheel-nopasswd`), `accounts` (`/etc/sudoers` + `sudoers.d/*`, `passwd`/`group`/`gshadow`/`shadow`: restore installs the sudoers files after `visudo -c`, restores **armada's password hash** with `usermod -p` — the only `/etc/shadow` line that differs from the image default; `--keep-password` skips it — and only reports on passwd/group/gshadow, which are byte-identical to `/usr/etc`), `ssh` (host keys, sshd config, `~/.ssh`; logins are Tailscale SSH), `tailscale` (`/var/lib/tailscale` node state → same node identity/name), `wifi` (NM profiles incl. PSK), `vela-npu` (`/var/lib/extensions/armada-vela-npu.raw` + qnn + `/var/lib/vela-npu`), `homebrew` (`~/homebrew` minus `logs`, `services`, image-owned `plugins/armada-*`, `sgsr3-logs` → 4 user plugins incl. `upscale` + kits), `machlator-dev`, `home-config` (`~/.config` minus mod cache, `~/.local/share/armada/turnip`, `~/.local/share/vela`), `nativizer` (`payloads`+`runtimes`, minus `run/`); opt-in: `apps`, `games`, `machlator`, `eden-debug`. Steam/games not included. Backup dir is `0700` root, group tars `0600` (they hold shadow/tailscale-state/wifi-PSK secrets).
  - Restore hooks: hostname + daemon-reload + sudoers drop-in, sshd enable, `tailscale stop`→state→`start`→`tailscale set --ssh=true --operator=armada`, NM `chmod 600` + reload, `systemd-sysext refresh` + `vela-npu-boot.service`, `plugin_loader.service` enable/restart. **Tailscale is in the base Armada image** (`rpm --dbpath /usr/share/rpm -q tailscale`; user corrected 2026-12-22), but a fresh install leaves `tailscaled` disabled and has no auth/node state: the `tailscale` group backs up `/var/lib/tailscale` + the `multi-user.target.wants/tailscaled.service` enable link, and the hook enables/starts `tailscaled` with the restored state, so `ssh armada@odin3` (Tailscale SSH, same node name) works again in the same restore pass (no rpm-ostree install, no reboot).
  - Validated on odin3: temp-dir backup/status `--verify`/real restore of `etc,ssh`/uninstall, then the real backup (`9 groups, 912.4 MiB`, 23 s) and `status --verify` all `ok` + full `restore --dry-run`. The test restore left `/etc/sudoers.d/10-wheel-nopasswd` on odin3 (harmless duplicate of the NOPASSWD grant).

- 2026-12-22: **odin3 `/home` cleanup (59 G → 50 G used, 187 G free): deleted the Dec 15–21 experiment output and Steam caches; device-side scripts archived in `tools/scratch/odin3-home-20261222/`.**
  - Written to git: `tools/scratch/odin3-home-20261222/` holds the scripts that existed **only** on the device (`eden-diag/` 76 files, 57 of them not in the repo; `steam-repro.sh`; `nms-probe/{run-nms.sh,symbolize.py}`; the FEX-upstream variant of Armada's Proton `build.sh`), its `README.md` (provenance, the md5-verified mapping of the rest of `~/` to tracked copies, container inventory, deletion table) and `regen-containers.sh` (`podman pull fedora:44` + `run dnf -y install gdb` + `commit localhost/gdb:44`). `tools/scratch/README.md` got a section for it.
  - Deleted (safe/regenerable): `~/nms-probe` (4.1 G, 68 runs of shader dumps), `~/backups/armada-proton-11.0-20261203-6.bak` (2.1 G), `~/eden-trace` (512 M apitrace), `~/turnip-ai` (440 M Mesa snapshot), `~/apitrace-build` (342 M), `~/.cache/mesa_shader_cache` (223 M), `~/eden-diag` (168 M), `~/armada-build` (103 M), all `~/mesa-{fix,fix-main,fix-test,fix-instr,teardown,fence,sym-run,asan}` (~175 M, including `~/mesa-fix` — rebuild with `tools/mesa-fix-build.sh`), `~/pz-probe`, `~/nms-fresh`, `~/tmp`, `~/vela-0.27.3.zip`, `~/l1-turnip-artifact`, `~/ctrl-thronefall`, `~/apitrace`; **all three podman images** (`localhost/gdb:44`, `fedora:44`, dangling `fedora:<none>`) — the device now has no images/containers (865 MB back); Steam `steamapps/shadercache` (4.6 G), `appcache` (321 M), `package` (349 M), `logs` (61 M), `config/htmlcache` (363 M).
  - Steam was running in Game Mode, so the last two live dirs were deleted between `systemctl --user stop` and `start gamescope-session-plus@steam.service` (`logs`/`htmlcache` are the running `steamwebhelper`'s `--logdir`/`--user-data-dir`); Steam came back up (new empty `logs`, 2 webhelpers) — **note the session restart also killed a hung launch of AppId 1631270** that had been stuck in `ProcessingInstallScript` since 09:14 (wineserver + 2 winedevice × ~4–5 % CPU, same signature as the Grounded `.bak` hang, 57 min old, no game process).
  - Kept on purpose: rest of Steam (20 G: `common` Proton/runtimes, `compatdata`, `userdata` saves/cloud incl. 2.1 G Valheim + 861 M ONI), `~/.factorio`, `~/homebrew` (in use by Machlator), `~/Applications` (AmethystModManager), `~/.local/share/nativizer` (runtimes/payloads), `~/.config`, and `~/backups/vela-*` (124 M). **Still pending (user's call, group C):** unmapped compat tools `ge-proton` (2.1 G) and `machlator` (16 M), and `~/backups/vela-*`.
  - **Dev host is back on the devcontainer (user, 2026-12-22):** `REMOTE_CONTAINERS=true`, Ubuntu 24.04, `vscode` with passwordless `sudo`; `gdb`/`objdump`/`python3` present, no `distrobox` binary. The 2026-12-21 `ubuntu-dev2` distrobox exception is superseded — do analysis here, and `sudo apt-get install -y …` any local Ubuntu dev tool needed for an investigation. `environment-rules.md`, `techContext.md`, `doc/plans/build-and-test.md` and this file updated.

- 2026-12-21 (later 5): **AETHUS (2541530, UE 5.4.4, `StrikeTheEarth-Win64-Shipping.exe -dx12`) crashes on launch with the Vela kit on (`odin3`, armada-proton 11.0-20261203-7, kit `vela-0.27.1 base B`, dxgi.dll md5 `8500393b…`) — Vela FSR 4 VK provider leaves a 0-parameter dummy root signature bound, vkd3d-proton asserts.**
  - `Saved/Crashes/UECC-Windows-…_0000/CrashContext.runtime-xml`: `CrashType=Assert`, `ErrorMessage="Abort signal received"`, crashing thread `RHIThread` (breadcrumbs `FRDGBuilder_Execute / Scene / PostProcessing`, `Translucency`); PCallStack `ucrtbase` abort ← `d3d12core +0x6bb298` ← `d3d12core +0x387ea0` ← `d3d12core +0x6f7518`. Minidump module `C:\windows\system32\d3d12core.dll` base `0x6ffff5ed0000` size `0x8ee000` = armada-proton's `vkd3d-proton/aarch64-windows/d3d12core.dll`. Disassembly at `0x387dc0/0x387ea0` = `d3d12_command_list_set_root_descriptor` → inlined `root_signature_get_root_descriptor` → `assert(index < root_signature->parameter_count)` (`libs/vkd3d/command.c:830`, type assert `:854` for CBV/SRV/UAV).
  - Vela `OptiScaler.log` ends `19:34:11.524540 HandHeapsBack Vela FSR 4 VK: descriptor heaps + root signature handed back to vkd3d-proton after the provider` / `19:34:11.524607 Done Vela FSR 4 VK: first frame dispatched (colour fmt 122, depth fmt 130, mv fmt 83, out fmt 97) [colorPrep+infClamp]` (provider model `fsr4fast`, FSR 4.1.1 VK INT8). NPU layer healthy (`NPU UP: gen 1, 2 tensors, connect+alloc+import 23.533 ms`). UE crash files written 19:34:18.0; Steam `Game process removed` 19:34:23; no dmesg GPU fault/IOMMU.
  - Cause: base-B `Fsr4VkBridge::HandHeapsBack` (patch 0072) sets dummy heaps then `SetComputeRootSignature(_dummyRs); SetGraphicsRootSignature(_dummyRs)` with `CreateDummyRootSignature()` (`NumParameters = 0`) and relies on the game to re-set its own state (NGX contract). AETHUS's RHI thread next calls a root-descriptor setter (`SetGraphicsRootConstantBufferView`/SRV/UAV) without re-issuing `SetGraphicsRootSignature` → index out of range for the 0-param dummy → abort. Newer `assets/vela/interceptor` 0.32.1 `RebindGameHeaps()` already fixes this via `RestoreGameState(cl)` (replays game heaps, root signature, PSO, root args). Write-up: `doc/bug-reports/vela-aethus-crash.md`.
  - **Fix implemented (branch `pr-vela-vk-handback` in `assets/vela`, off `origin/main` `e724952`):** `1c41734` interceptor `RebindGameHeaps` binds the dummy on the compute binding only (leaves the game's graphics root signature alone); `2e13642` adds base-b `0078-VK-hand-back-drop-the-0-parameter-dummy-root-signature.patch` + `patches.md5` line — all four VK bridges (`Fsr4VkBridge`, `SGSR3Fast_Vk`, `SGSR3Student_Vk`, `AnfVkBridge`) no longer bind `_dummyRs` (member/creation/release and `VelaDx12::CreateDummyRootSignature` removed); dummy heaps stay. `md5sum -c patches.md5` OK; new patch applies after 0077 and after the local `0078-DXGI-spoof` patch. PR draft `doc/bug-reports/pr-vela-aethus-rootsig.md`. Mainline 0.32.1 has the bug (base-b series unchanged since 0.27.1; interceptor also left graphics dummy un-restored).
  - **Built + validated on `odin3`:** `arm64ec/build.sh` in the pinned `ubuntu:22.04` docker container (`-v …:Z`) → `OptiScaler.dll` 25,765,376 B, ARM64EC, sha256 `dabe5df0…`, 0 compile failures (`artifacts/vela-vk-handback/`). Installed as BOTH `plugins/upscale/assets/sgsr3/OptiScaler.dll` (the plugin's kit-repair source — replacing only the kit file gets overwritten by `kit repaired` on the next launch) and `kits/2541530/files/dxgi.dll`; backups in `~/backups/vela-aethus-dxgi-before-rootsig-20261221-195957/` and `~/backups/vela-plugin-sgsr3-OptiScaler-before-rootsig-20261221/`. `-dx12` launch 20:04:22: `HandHeapsBack Vela FSR 4 VK: descriptor heaps handed back to vkd3d-proton after the provider` + first FSR 4 frame 20:04:31; game stayed alive > 1 min (GPU 98 % busy) with no new UE crash (previously 3–7 s). Also note: `steam -applaunch 2541530` without `-dx12` uses the game's DX11 default (D3D11 device, Dx11WithDx12 path, no `HandHeapsBack`); the user's 19:33 launch picked launch option 1 = `-dx12`. Branch pushed to fork: `geeksville/vela:pr-vela-vk-handback` (`1c41734`, `2e13642`); PR URL https://github.com/zrprod9-cmyk/vela/compare/main...geeksville:pr-vela-vk-handback?expand=1.

- 2026-12-21 (later 4): **Grounded (`962130`) stuck on "starting launch" on `odin3` — root cause was the stale `armada-proton-11.0-20261203-6.bak` left inside `compatibilitytools.d`.**
  - Steam was resolving the `armada-proton` compat-tool name to the `.bak` directory (its `compatibilitytool.vdf` declares the same `compat_tools` key `armada-proton` as the real `armada-proton` dir; both were scanned, the `.bak` won). That backup was also a mixed state from the Dec 20 Eden/FEX work (its `aarch64-windows`/`i386-windows` PEs, e.g. `wineboot.exe` sha `c190bc41…`, were overwritten 10:07 with a different Wine build than `armada-proton`'s `-7` `c4012be1…`).
  - Symptom: four launches (14:28/14:32/14:33/14:41) hung in Steam's `ProcessingInstallScript` step; `wineboot.exe --init` spun at ~80–90 % CPU on one thread, prefix never updated (`console_log`: `d3ddriverquery64.exe` timeouts too). The game itself never started.
  - Fix: killed the stuck evaluator tree, moved `.bak` to `~/backups/armada-proton-11.0-20261203-6.bak`, and restarted `systemctl --user restart gamescope-session-plus@steam.service` (Steam caches the resolved tool dir in memory for the client session, so moving the dir alone gave `pv-adverb: E: Failed to execute child process ".../.bak/./proton" (No such file or directory)` — the "crash" after the move). Relaunch then used `/compatibilitytools.d/armada-proton/proton` (`-7`), install script completed in ~18 s, `Maine-Win64-Shipping.exe` running; **human-confirmed Grounded works**.
  - `SpeechSynthWrapper.dll.old` → `SpeechSynthWrapper.dll` restored in `Grounded/Maine/Binaries/Win64/` (old workaround for the speech DLL; game runs fine with it restored under armada-proton `-7`, so the workaround is no longer needed). `doc/plans/eden-fex-crash.md` §install note updated: never leave a Proton `.bak` inside `compatibilitytools.d`.

- 2026-12-21 (later 3): **Upstream merged PR #128 (sRGB `CAMetalLayer` direct-swapchain fix); dev base refreshed to `2439b49` (0.5.49-dev), `fixes/0001` dropped, 5 local patches rebased, `machlator-dev 0.5.49-dev+g2439b49` installed on `odin3`.**
  - `mac-experiment/machlator` `upstream-main` fast-forwarded `325bd98` → `2439b49`: PR #128 merged (`857a75d`, "sRGB CAMetalLayer pixel formats honoured when the game draws straight into the screen's image") plus the maintainer's follow-up `2439b49` ("no sRGB swapchain on Android or with generated frames"), PR #129 (`636ca87`, Linux tool asks Steam for the Steam Cloud rules) and `0.5.49` (`8e59bcd`). Upstream's `a1430f7` (PR #117 follow-up) had already bumped `kShaderCacheVersion 72 → 73`.
  - Deleted `patches/common/fixes/0001-metal-honor-sRGB-CAMetalLayer-pixelFormat-on-direct-.patch` (the whole `patches/common/fixes/` dir is gone); rebased the remaining 5 patches onto `2439b49` in a scratch worktree (`git am -3`, one conflict: `optimize/0001`'s `kShaderCacheVersion` comment block vs upstream's 73 — resolved by bumping `73 → 74` and relabeling the comment `v74`; its commit body now says `Bump kShaderCacheVersion 73 -> 74.`). Re-exported `optimize/0001`–`0003` and `jvm/fixes/0001`–`0002` to the same filenames; scratch worktree/branch removed.
  - Clean build `machlator-2439b49-patched` (133/133, 40 M, `.symtab`, sha256 `78028645…`) installed on `odin3` as `machlator-dev 0.5.49-dev+g2439b49` (device sha256 matches). Docs updated: `mac-experiment/patches/common/README.md` (PR #128 in merged table, remaining 3 shared + 2 jvm patches, base `2439b49`), `mac-experiment/README.md`, `doc/bug-reports/valheim-bug.md`, `doc/bug-reports/README.md`, `doc/reports/pr-valheim.md`.

- 2026-12-21 (later 2): **Valheim dark-ground root cause found & fixed (`patches/common/fixes/0001`), base refreshed to `325bd98` (upstream merged PR #118 `optimize/0004`–`0005`), `machlator-dev 0.5.48-dev+g325bd98` installed on `odin3`.**
  - **Real root cause:** the earlier triage misattributed the dark screen to shadows/AO because `rtdump_view.py`'s PNGs showed the offscreen sRGB backbuffer (`051_rp144`, mean luma **57/255**), which was completely bright. On 1920×1080 direct-swapchain displays (`lw == sc_ext.width`, no pre-rotation/HDR/FG), Machlator created an SDR swapchain as `VK_FORMAT_B8G8R8A8_UNORM (44)` even though the surface offers `BGRA8_SRGB (50)` first, and handed it directly to Unity's `MTLPixelFormatBGRA8Unorm_sRGB (81)` layer (`PSO variant for pass formats: pso c0=50 -> pass c0=44 (fs=fshader)`). Unity's blit decoded sRGB→linear on sample and wrote raw linear values into the UNORM swapchain without re-encoding, so the display applied gamma twice (`Flash probe` on presented swapchain logged mean luma **16/255**, matching linearised backbuffer **14.5–16.0** vs intended **55.8–57.2**). Same mismatch present in Len's Island and Thronefall logs.
  - **Fix (`patches/common/fixes/0001-metal-honor-sRGB-CAMetalLayer-pixelFormat-on-direct-.patch`):** `VkContext` tracks `srgb_surface_`/`want_srgb_`/`srgb_active_` and prefers `BGRA8_SRGB`/`RGBA8_SRGB` when requested; `layer_set_fmt` calls `update_layer_srgb()` to request an sRGB SDR swapchain and rebuild it via `g_srgb_dirty` in `apply_surface_changes()` (zero extra pass/VRAM, native `c0=50` PSO match); `next_drawable()` also checks `srgb_mismatch` as a fallback to composite through `present_copy.frag` (`pc.srgb=1`) on UNORM-only surfaces; `record_composite_into()` allows `vkCmdCopyImage` for UNORM→sRGB twin copies so LSFG UNORM targets aren't double-encoded.
  - Upstream `mac-experiment/machlator` advanced to `325bd98` (merging PR #118 = our `optimize/0004`–`0005` + follow-up `43ba868`), so `optimize/0004`–`0005` were deleted and `optimize/0001` rebased onto `kShaderCacheVersion = 73`. Clean build `machlator-325bd98-patched` (132/132, 40 M, `.symtab`, sha256 `3c6e51fa…`) installed on `odin3` as `machlator-dev 0.5.48-dev+g325bd98`. **Human-verified fixed on `odin3`; upstream PR opened: [K1rAQu/Machlator#128](https://github.com/K1rAQu/Machlator/pull/128)** (fork branch `geeksville/Machlator:pr-valheim` `e1ae448`, based on `325bd98`; PR writeup `doc/reports/pr-valheim.md`). Updated `doc/bug-reports/valheim-bug.md`, `doc/bug-reports/README.md`, `mac-experiment/patches/common/README.md`, `mac-experiment/README.md`.

- 2026-12-21 (later): **Valheim (892970, macOS depot / Unity 6000.0.85f2) dark-ground investigation under `machlator-dev 0.5.47-dev+g898ebef` — first report `doc/bug-reports/valheim-bug.md`.**
  - Captured with `perf_capture.py start --app Valheim --gpu-profile --env MACHLATOR_SHADER_AUDIT=1` (session `20261221-191939-valheim`, snapshot `20261221-192105-ground`), rtdumps `machlator_rtdump_f3433_ground` (problem frame) and `machlator_rtdump_f29553_ground2` (later control frame with depth + shadow map), `machlator_probe_f3433_ground.txt`, 30 dumped shaders, full log in git-ignored `artifacts/valheim-bug/`; `tools/scratch/valheim-ground-probe.py` reproduces the tables.
  - **Primary lead:** the main-light shadow/visibility mask (`0x10000c9a`, `fs:45088b2ede7b`, pass #87; shadow map pass #86 D16 1024×512) is at its 0.2 floor for **74 %** of the frame; the sun pass (`fs:f05a2544a384`, pass #88) adds light proportional to it (visible `grass_front2` vis=1.0 gets +0.19/+0.16 linear; vis=0.2 pixels unchanged). Secondary: `pass#108` (`fs:7dd49bb213f9`) pulls the HDR scene down up to 3.7× on sunlit pixels (`pass#101`–`103` RG16F mean G 1506; R8 targets all zero). Shader translation clean (419 MSL libs / 429 fns, 0 errors, 0 AIR→SPIR-V warnings/fallbacks); only `[W/MSL]` undefined function constants (`rp_output_remap_mask` #1, `has_base_vertex_instance` #4, `mask` #120).
  - Harness finding: `perf_capture.py input --button a` presses reach Machlator (`Virtual gamepad -> game: buttons=0x1`) but Valheim's GameController polling reads them 0 times — no UI movement; the player hand-drove to the scene.

- 2026-12-21: **Dev base refreshed by the user to upstream `898ebef` (0.5.47); patch series rebased and `machlator-dev 0.5.47-dev+g898ebef` installed on `odin3`.**
  - `mac-experiment/machlator` fast-forwarded to `898ebef` (`v0.5.47`). Upstream already contains our `common/fixes/0017` (`43674df`, PR #106 merge `bb396e7`), so that patch file was deleted (`common/fixes/` is now empty).
  - Rebased the remaining 7 patches onto `898ebef` in a scratch worktree (`git am -3` all clean, 0 conflicts): `optimize/0001`–`0005` (kShaderCacheVersion `70 → 71 → 72`; `0002` now merges with upstream's `turnip_options` refactor in `configure_driver` — `turnip_cache` bool alongside `compiler_cache_tag(cfg, tu.ir3)`; `0005`'s vk_context hunk coexists with `cdb877a` extended dynamic state) and `jvm/fixes/0001`–`0002`; re-exported with `git format-patch` to the same filenames (now a sequential series).
  - Clean build `machlator-898ebef-patched` (132/132, 40 M, `.symtab` present, sha256 `6af09e08…`) installed to `odin3:~/.local/share/Steam/compatibilitytools.d/machlator-dev` (`version` `0.5.47-dev+g898ebef`, device sha256 matches). Docs updated (`patches/common/README.md`, `mac-experiment/README.md`, `tools/build-machlator.sh` comment).

- 2026-12-20 (later 10): **Len's Island Track L2 upstream PR branch pushed + writeup (`doc/reports/pr-lens-l2.md`); dev base refreshed to `b3499a1` (0.5.44).**
  - Rebased `optimize/0004` + `0005` onto upstream `main` `b3499a1`: commits `19431dd` (`air: prove non-negative scalar allocas and fold (x * C) / C integer divides`, `kShaderCacheVersion 70 → 71`) and `6de3ff1` (`metal: selective push-descriptor uvec4 UBOs on Turnip for loop-indexed constant arrays`, variant bit `16384`) on `geeksville/Machlator:pr-lens-l2`; standalone `--no-patch` build 131/131 (`machlator-6de3ff1`, 40 M). PR to open at https://github.com/geeksville/Machlator/pull/new/pr-lens-l2 against `K1rAQu/Machlator:main`. PR body (summary, problem, solution, validation table, games that benefit, measurement records, checklist) is in `doc/reports/pr-lens-l2.md`.
  - Local dev series rebased cleanly onto `b3499a1` (`git am -3`, 8 patches, `kShaderCacheVersion 72`), built 131/131 (`machlator-b3499a1-patched`) and installed on `odin3` as `machlator-dev 0.5.44-dev+gb3499a1`; superproject gitlink updated `42dcb28` → `b3499a1`. Track L2 validation numbers (`23.27 → 24.86 FPS` Len's Island, `35.03 FPS` Stray) are unchanged (same changes).

- 2026-12-20 (later 9): **Len's Island Track L2 (`optimize/0004`–`0005`: nonneg scalar allocas + `(x*C)/C` fold + selective `uvec4` loop UBOs on Turnip) implemented and validated on `odin3`.**
  - `patches/common/optimize/0004-air-prove-nonneg-scalar-allocas-and-fold-mul-div.patch` (`kShaderCacheVersion 71 → 72`): tracks non-escaping `<=32`-bit integer allocas in `AirLowering::is_nonneg()` (proving MSL loop counters like `u_xlati9` non-negative so dynamic constant-buffer GEPs take the 32-bit unsigned `ldg.a.u32` path with 0 64-bit carry ops; loop body `59 → 55` IR3 instr, `RP#20 −0.43 ms`, `RP#3 −0.52 ms`), and folds `(x * C) / C -> x` for non-zero integer constants `C != -1` (`fs:71b6d408b30f` `ic 106 → 64`, `nc 68 → 41`, `ru 6 → 5`).
  - `patches/common/optimize/0005-metal-selective-uvec4-loop-UBO-on-Turnip.patch` (cache variant bit `16384`): enables `kUboSet` push-descriptor UBOs on Turnip **selectively** (`ubo_cbuffers_dyn_only()`) only for `constant [[buffer(0..7)]]` slots with 16-byte-strided dynamically indexed vec4 loads inside a loop, using `uvec4[kUboWords/4]` (`ArrayStride 16`) so each dynamic float4 load lowers to one 128-bit `ldc.u.offset0.4.imm.base2` into shared regs (`r48..r55`, `ecsos_SY 113 → 34`). Initial scalar `uint[]` UBO prototype regressed to 13.58 FPS (4× `ldc.u.4` + 12× `sel.b32` per vec4, 132 instr/iter) and was discarded.
  - Clean 131/131 build (`8` patches on `42dcb28`), installed as `machlator-dev 0.5.38-dev+g42dcb28`. Validation (`artifacts/perf-capture/track-l2-validation.json`): **Len's Island** (`20261221-003150-len-s-island`, 1080p `sysmem`) **`23.27 → 24.86 FPS` (+6.8% ground-truth FPS; `stats.pipe` `24.3 → 25.8`, `u_trace` `42.80 → 40.09 ms/f` −2.71 ms, `RP#20 14.12 → 12.75 ms` −9.7%, `RP#3 10.00 → 9.02 ms` −9.8%; combined L1+L2 `16.25 → 24.86 FPS` +53.0%)**; **Stray** (`20261221-003436-stray`, 100% GPU) **35.03 FPS** (`28.6 ms/f`, zero regression vs 34.06–34.31 FPS, only 7.8 UBO pushes/frame, 0 unknown, 0 GPL failures, 0 fallbacks).

- 2026-12-20 (later 8): **Len's Island Phase 2 (identify & profile the real `RP#20` shaders) complete; Machlator profiling patch `optimize/0003` + base refresh to `42dcb28`.**
  - `mac-experiment/machlator` refreshed `624cc42` → `42dcb28` (0.5.38); upstream already contains `patches/common/fixes/0012`–`0016` (PR #105/#106) so their `.patch` files were deleted; `optimize/0002` rebased onto `compiler_cache_tag()`; new `patches/common/optimize/0003-metal-sort-pass-PSOs-by-use-in-the-GPU-profile.patch` (per-PSO draw/vert counts in `g_pass_trace`, sorted pass description, one-time `GPU pass PSOs` log; `GPU top` + `dump_heavy_shaders` now name the workhorse PSOs). Clean 131/131 build, installed `machlator-dev 0.5.38-dev+g42dcb28` on `odin3`; docs updated (`doc/plans/lens-optim.md` Phase 2 Results, `mac-experiment/patches/common/README.md`, `mac-experiment/README.md`).
  - Validation on `odin3` (Len's Island `1335830` boot screen, 1080p, `armada-turnip`, `TU_DEBUG=perf,sysmem`): session `20261220-234348-len-s-island` snapshot `p2-sysmem` 24.3 FPS / GPU `999.2 ms/s`; `GPU top 1` 14.06ms/957d/294k now names `vs:33e86e1b0c84+fs:5c005c3d3d00 vs:450ae43c341d+fs:87e1658cd076`. `GPU pass PSOs` RP#20 961d/294,774v: 3 workhorses `vs:33e8`/`450a`/`d796` (537/204/188 draws; top 3 = 96.7% draws / 90.3% verts); `vs:1759`/`vs:4484` are only 3/5-draw minor PSOs (earlier bind-order guess corrected). Session `20261220-234723-len-s-island`: `machlator_texdump` + `hot_pipelines.txt` dumped the third pair (`0017`/`0018`) + full VS/Binning VS/FS IR3 for all 3 (`logs/machlator_full.log`; MSL+IR3 under session `msl/`/`ir3/`). All 3 VS share the 200-iter `_BendData[200]`/`_BendDataSquare[200]` loop; IR3 loop body 59 instr identical (2× `ldg.u32`, `(rpt5)nop`+`(sy)`, `rcp`/`sqrt`/`rsq`, 8-instr 64-bit signed BDA chain); all `hru=0`/`0 half`/`ep=0`; no `(x*C)/C` in RP#20 (RP#3-only `fs:71b6`); no FP16 candidate.
  - `machlator_skip_passes` A/B (session `20261220-234951-len-s-island`): base 23.22 FPS / 43.1ms GPU → skip `fs:5c00` 28.27 FPS / 35.4ms (RP#20 14.07→6.72ms, −7.7ms), skip `fs:87e1` 24.98 FPS / 40.0ms (−3.1ms), skip `fs:d2d3` ≈ −2.7ms (all-three − singles), all three 33.74 FPS / 29.6ms (−13.5ms, +45.3%). Phase 2 gate **PASS**; Track L2 **GO** on the 3 workhorse VS + RP#3 `vs:5334`. Structured summary `artifacts/perf-capture/phase2-lens-island-shaders.json`.

- 2026-12-20 (later 7): **Armada working tree moved into the `armada/` submodule; `a8xx-hybrid-autotune` committed and pushed to `geeksville/armada`.**
  - Added the `armada/` submodule (`origin` = `https://github.com/geeksville/armada.git` fork, `upstream` = `https://github.com/armada-os/armada.git`), checked out on branch `a8xx-hybrid-autotune` at `09e6fa15` (rebased onto `armada-os/armada` main `89b95eb`): commit `feat(armada-turnip): add A8xx HYBRID autotune heuristic` adds `packages/armada-turnip/patches/0034-tu-autotune-a8xx-hybrid-heuristic.patch` and the `PATCHES.md` entry; pushed to `geeksville/armada:a8xx-hybrid-autotune`. PR draft: `doc/reports/pr-hybrid.md`.
  - Replaced the `/tmp/pr-work/armada` working tree (removed); updated references in `doc/plans/lens-optim.md`, `doc/reports/pr-hybrid.md` and this file. `/tmp/pr-work/gamescope` and `/tmp/pr-work/MangoHud` are untouched.

- 2026-12-20 (later 6): **`perf_capture.py` gains player-triggered `--wait-to-capture` (right-stick R3) and Enshrouded A/B validated.**
  - `tools/perf_capture.py snapshot --wait-to-capture [--wait-button r3] [--wait-timeout N]` makes the device-side snapshot wait in `state=waiting` until the controller's right-stick button (`BTN_THUMBR` = 318; evdev on all readable gamepad nodes) is pressed, then captures. `tools/perf_capture_remote.py` adds `wait_for_button()` + `r3`/`right-stick`/`l3`/`left-stick` input names; `stop` cancels a waiting snapshot (`state=cancelled`). Documented in `.clinerules/skills/perf-capture/SKILL.md`; locally tested with FIFO events and validated live on `odin3` (waiting → injected R3 → running → done).
  - **Enshrouded (`1203620`, 1920×1080, `droiddeck-proton 11.0-100` + FEX/wine, GPU 100% @1100 MHz)** A/B with user-triggered snapshots: stock `armada-turnip` (`20261220-224621-enshrouded`, attached) **22.10 FPS** `stats.pipe` / DRM flips **21.67/s** / `game_gpu` 987.0 ms/s / CPU 3.90c / RSS 2258 MB vs patched `armada-turnip-hybrid` (`20261220-224905-enshrouded`, fresh relaunch) **24.35 FPS** / flips **22.14/s** / `game_gpu` 1002.2 ms/s / CPU 3.99c / RSS 3022 MB → **+10.2% `stats.pipe` FPS, +2.2% DRM flips** (conservative read; RSS/scene difference caveat, no `u_trace`). Results added to the Track L1 cross-game table in `doc/plans/lens-optim.md` and `artifacts/turnip-l1-hybrid/validation.json`.

- 2026-12-20 (later 5): **Track L1 (`armada-turnip` A8xx `HYBRID` autotune) implemented & validated across 3 games on `odin3` (`doc/plans/lens-optim.md`, `artifacts/turnip-l1-hybrid/`).**
  - Ported Gungnir's `HYBRID` autotune heuristic onto `armada-turnip` (`3cab3758`, patch `0034-tu-autotune-a8xx-hybrid-heuristic.patch` + `PATCHES.md`), defaulting to `HYBRID` only on `info->chip >= 8` (A6xx/A7xx stay on `BANDWIDTH`), sizing CCU-fit from `info->num_ccu * info->props.sysmem_per_ccu_depth_cache_size`, and preserving `TU_AUTOTUNE_ALGO` / `drirc` overrides. Built in Armada's pinned Fedora 44 podman container on `odin3` (`check_flatpak_portable` PASS, `sha256 81c96004…`).
  - Cross-game validation (`artifacts/turnip-l1-hybrid/validation.json`): **Len's Island** ABBA `16.25/16.31 → 23.26/22.76 FPS` (**+41.3% mean**, `RP#20` `31.97 → 14.14 ms`), `TU_AUTOTUNE_ALGO=bandwidth` control `16.10 FPS` (`RP#20` `31.97 ms`); **Stray** `34.06 → 34.31 FPS` (`29.4 → 29.1 ms/f`, +0.7%); **Valheim** G-buffer `2.91 → 2.43 ms` (−16.5%), GPU `11.7 → 11.2 ms/f`.
  - Armada branch `a8xx-hybrid-autotune` committed (`09e6fa15`) and pushed to `geeksville/armada` (rebased on `armada-os/armada` `89b95eb`); the working tree is now the `armada/` submodule in this repo. `odin3` cleaned up (`l1-build` + `~/l1-turnip-build` + temp user driver removed; built `.so` kept in `~/l1-turnip-artifact/`).

- 2026-12-20 (later 4): **Machlator submodule refreshed from upstream to `624cc42` (`v0.5.20-37-g624cc42`); standing rule: always update Machlator from upstream before future tests.**
  - Superproject gitlink updated from `3588441` → `624cc42` (`mac-experiment/machlator` on branch `upstream-main`, clean, up to date with `upstream/main`). `mac-experiment/README.md` dev-base note updated to `624cc42` + `patches/common/` (`0012`–`0017`, `optimize/0001`–`0002`) + `patches/jvm/` (2).
  - Standing rule recorded in `.clinerules/skills/mac-on-arm-linux/SKILL.md` §1 and `.clinerules/activeContext.md`: always `git -C mac-experiment/machlator fetch upstream && git -C mac-experiment/machlator checkout upstream-main && git -C mac-experiment/machlator merge --ff-only upstream/main`, rebuild/reinstall `machlator-dev`, and commit the updated gitlink before any Machlator build/test/patch work.

- 2026-12-20 (later 3): **Len's Island Phase 1 driver/autotune sweep executed on `odin3` (`doc/plans/lens-optim.md` → Phase 1 Results; `artifacts/perf-capture/phase1-lens-island-ab.json`).**
  - Runs on untouched boot screen, zero input, `--gpu-profile --turnip-trace`: **A0** baseline `20261220-210343-len-s-island` (armada-turnip default: FP `16.25` fps / `stats.pipe` `16.7`; RP#20 33.34 ms/f = 31.96 main, GMEM 3×1920×384; total 60.85 ms/f); **A1** `20261220-213940-len-s-island` (`TU_DEBUG=perf,sysmem`: **FP 22.86 / 23.9 fps (+41–43%)**, RP#20 15.49 = 14.13 main sysmem, RP#2 4.97, RP#18 5.97, total 43.10 ms/f); **A2** `20261220-214151-len-s-island` (`--turnip-driver user:gungnir`, HYBRID: **FP 23.24 / 24.1 fps**, RP#20 14.11 via `multi-tile split sysmem`, RP#2 4.95 + RP#18 5.21 via `multi-tile vertex-heavy sysmem`, 128²/256² `ccu-fit sysmem`, total 42.38 ms/f); **A3** `20261220-214349-len-s-island` (`TU_DEBUG=perf,sysmem,nolrz`: identical to A1 → LRZ ≈ 0 ms); **A4** `20261220-214546-len-s-island` (720p default autotune still picked GMEM for RP#20 2×768×736 26.63 ms → FP 19.86 / 20.9 fps, worse than 1080p sysmem); extra **A4b** `20261220-214758-len-s-island` (720p + `TU_DEBUG=perf,sysmem`: FP 27.26 / 28.5 fps; RP#20 14.21, RP#3 9.95, RP#2 3.14, RP#19 1.24, total 36.08 ms/f).
  - Vertex-vs-fragment split: `RP#3` (10.2 ms) ~100% vertex-bound and `RP#20` (~15 ms sysmem) ~90% vertex/draw-bound (2.25× fewer pixels saves only −0.30 / −1.28 ms); `RP#2` 37% fragment, `RP#19` NGSS 47% fragment; total fragment ~7 ms of the 43.1 ms sysmem frame. **Gates: L1 PASS** (+41–43% FPS at 1080p; `user:gungnir` HYBRID default matches/beats forced sysmem — port HYBRID/multi-tile policy to `armada-turnip`), **L2 PASS** (vertex-bound confirmed; proceed Phase 2 `RP#20` shader dump + `air_lower_memory` non-negative offset / selective loop UBO / `(x*C)/C` fold), **L3 FAIL** (`nolrz` identical to A1 → don't build `tu_lrz.cc:1504` fix), **L4 FAIL as primary** (defer FP16). `driver_cache` active on `odin3` (`VK_DRIVER_FILES` set; `shader_cache/driver_cache/mesa_shader_cache_sf/*` updated 13:41–13:46) — `optimize/0002` works. Device restored (no game process, game-tweaks `user:armada-turnip`, `machlator-tool` restored).
  - Harness fix: `tools/perf_capture.py` `cmd_start` now applies user `--env` after built-in `--turnip-trace` vars and comma-merges `TU_DEBUG` (`--turnip-trace --env TU_DEBUG=sysmem` → `perf,sysmem`); previously `TU_DEBUG=perf` silently overwrote the user flag.

- 2026-12-20 (later 2): **Len's Island (`1335830`, build `27405001`) boot-screen perf capture on `odin3` — hand-off dataset for senior analysis (`doc/plans/lens-island-perf.md`).**
  - Session `20261220-210343-len-s-island` under `--gpu-profile --turnip-trace` (`machlator-dev`, Unity 2021.3.45f2 Mono, Adreno 830 / armada-turnip Mesa 27.0.0-devel); snapshot `20261220-210448-boot` (30 s, 30 samples) taken on the untouched boot/loading screen, no controller input. Earlier scripted-A-press sessions (`20261220-210028-*`, `20261220-210317-*`, no snapshots) were discarded because A presses opened the Steam overlay (`GAMESCOPE_FOCUSED_APP=769`). Artifacts: `artifacts/perf-capture/20261220-210343-len-s-island/` (12 MB, `report.md`, `summary.json`, `samples.ndjson` 104 samples, snapshot context/dumps/samples/logs).
  - Snapshot headline: **16.7 FPS** (DRM flips 16.7), **game GPU 1000.8 ms/s (100.1% of wall)** at **1100 MHz 100% residency**, game CPU 0.67/8 cores, RSS 2127 MB, gamescope GPU 0.00 ms/s, mangoapp 0.23 ms/s, DPU core clk 269 MHz / `bw_ctl` 6.56 GB/s (3 UBWC planes: game XR24 1920×1080, MangoHud 1920×64, blank overlay 1920×1080), CPU 61.1 °C / GPU 66.1 °C. Machlator 10 s: 16.23 fps / 62 ms/frame, 3406 draws/frame, 45 render passes/frame, 59 attachments, 652 cmdbufs, `max submit->done 234.6 ms`, `waitUntilCompleted` 0 ms.
  - Hot spots (Machlator `GPU top`): `0x100004b3` 1920×1080 fmt=97 `vs:88a5f3fcb0e2+fs:64f61234b801` / `vs:76e7be65a92a+fs:9c7c512fad7c` **31.37 ms/frame (52.0%)**, 943 draws; `0x100004b5` fmt=50 9.78 ms (16.2%) + 5.68 ms (9.4%, 1000 draws / 2.5 M verts); **`0x100004bb` 8192×8192 fmt=124 depth (shadow map) 4.93 ms (8.2%)**, 211 draws; `0x100004bc` 1920×1080 fmt=37 fullscreen 2.30 ms (3.8%). Turnip `u_trace`: 2841 passes / 3833.7 ms (2771.9 GMEM + 1061.8 sysmem): 2013.7 ms (63× avg 31.96 ms) 1920×1080 att=2 GMEM `LRZ w_off=Stencil may kill fragments`; 628.7 ms (63× avg 9.98 ms) 1920×1080 att=2 **sysmem** `w_off=Depth write + blending`; 364.7 ms 1920×1080 att=5 GMEM; 316.7 ms **8192×8192** att=1 GMEM; 147.1 ms present sysmem. LRZ warnings 489× `stencil write based on depth test`, 163× each `Stencil may kill fragments`, `Depth write + blending`, `Depth attachment isn't loaded or cleared`, `Depth write + ALWAYS/NOT_EQUAL`; `dispatch_semaphore blocked 120377 x 532.5 ms/frame`; barriers 17/frame + 90 pass dependencies. No new dmesg errors (only 2 taint-WARN lines; journal only MangoHud `nis_steam_sharpness` option errors).
  - Pitfall confirmed: under Machlator the game process renames its main thread so `comm` is `tid_*`; `pgrep -x machlator` returns nothing — find it by `args` (`compatibilitytools.d/machlator-dev/machlator --data ...`).

- 2026-12-20 (later): **Generic Steam-game performance capture tool + `perf-capture` skill.**
  - Added `tools/perf_capture.py` (host CLI: `resolve`, `start`, `status`, `snapshot`, `stop`) and `tools/perf_capture_remote.py` (device-side stdlib helper; auto-copied to `~/nativizer/perf/<session>/`).
  - `start --app "<Game>"` resolves the app from the target's Steam libraries (`libraryfolders.vdf` + `appmanifest_*.acf`), launches it via `steam -applaunch <appid>` with gamescope's display env, and starts a detached 1 Hz logger (`systemd-run --user`, fallback `nohup setsid`) covering the whole session; `--attach` logs an already-running game. The logger records gamescope `stats.pipe` fps/focus (sole FIFO reader; publishes `stats.json` for snapshots), DRM `total_framecount` → flips/s (when `crtc-*/status` exposes it), DPU `core_clk_rate`/irq/interconnect, GPU freq, cpufreq, thermal/power, per-process `/proc/<pid>/fdinfo` GPU ms/s + Mcyc/s + CPU/RSS for the detected game tree and gamescope/mangoapp/Xwayland/steamwebhelper/steam, top game/gamescope/mangoapp threads (cpu/wchan/policy/nice), IO/context switches, X11 windows and selected Gamescope atoms. Game detection uses the `reaper SteamLaunch AppId=<appid>` subtree, `compatdata/<appid>`/install-dir cmdlines and `SteamAppId/SteamGameId` env; stack classification (`machlator` / `proton`+`wine` / `fex` / `java` / `native`) uses exe/cmdline/maps, not Steam's shared `STEAM_COMPAT_*`/`WINEDLLOVERRIDES` env (Steam sets those for Machlator too; verified on Stray `1332010`, stack `machlator`).
  - `snapshot --label busy --seconds N` starts a detached capture: full `context.json` (device/OS/Steam info, Vulkan/GL summary, Mesa/gamescope/MangoHud/FEX/Proton/Wine package versions, FEX `FEXGetConfig --all-emu-info`/config/`FEX_APP_CONFIG`, deep game+infra process entries with maps/threads/fds/smaps/env, DRM debugfs snapshot), `dump_start.json`/`dump_end.json` (planes/colorops/framebuffers/clients, active-crtc status/state with `core_clk_rate`/`bw_ctl`/`max_per_pipe_ib`, interconnect, `debug/*`, threads, `trans_stat`, atoms/xprop/windows), 1 Hz `samples.ndjson`, and `logs/` (`dmesg`, journal user/kernel, Steam console/perf/controller logs, Proton log if present, FEX info/output, Machlator `last-run`/run/unity logs from `--data`, process table). `stop` touches the stop file, waits for snapshots, captures final logs, tars the session to git-ignored `artifacts/perf-capture/<session>/`, and writes `report.md` + `summary.json` with automatic bottleneck hints (GPU fraction/ms per frame, CPU cores, FEX/Machlator/Proton classification, gamescope/mangoapp attribution, DRM planes/crtc/DPU, GPU freq residency, filtered dmesg/journal warnings). The game is left running.
  - Validated on `odin3`: `resolve --app Stray` → appid `1332010`; synthetic idle session through start/snapshot/status/stop; then a real Stray session (`20261220-175311-stray`, Machlator/dev build, Adreno 830, Mesa 26.3.1, 8 s busy snapshot at 42.8 FPS, game GPU `999.8 ms/s` = 100% of wall ≈ 23.4 ms/frame, game CPU 1.88/8 cores, gamescope GPU 0.00 ms/s, mangoapp 0.45 ms/s, GPU pinned 1100 MHz, 3 UBWC planes (game `1920×1080` XR24, MangoHud `1920×64`, blank overlay placeholder `1920×1080`), `bw_ctl` 6.56 GB/s; `report.md`/`summary.json` generated). Remote test session dirs/temp helper copies were removed after testing; the last validated Stray session is kept locally (git-ignored) at `artifacts/perf-capture/20261220-175311-stray/` as a reference report.
  - Added skill `.clinerules/skills/perf-capture/SKILL.md` (triggered by “collect performance data on <game>”, “profile <game>”, “capture logs at a busy scene”): start → tell user to reach busy scene → snapshot(s) → stop → read report; documents artifacts, stack/FEX/Proton/Machlator detection, bottleneck attribution guide (app vs FEX vs Mesa/Turnip vs compositor/DPU), pitfalls (`stats.pipe` FIFO single-consumer, `sudo -n` debugfs, benign `dpu_crtc_get_intf_mode` WARN, stale `GAMESCOPE_FOCUSED_APP`, `pkill -f` self-match, battery power, privacy, not a benchmark A/B) and checklist. `tools/scratch/README.md` points to the generic tool for non-Valheim games; `just test` ast-parses both new Python files.

- 2026-12-20: **H2 overlay bandwidth fixes implemented, validated on `odin3`, and PR #1150 updated/force-pushed (`doc/plans/h2-overlay-bandwidth-fixes.md` → `doc/reports/odin3-stage3-pipeline-audit.md` §5.4).**
  - **Armada changes (branch `h2-overlay-bandwidth` off `origin/main` `f5af3ab`, commits `858324c` + `8a7aeb5`; force-pushed to `geeksville/armada`; PR #1150 description updated; copies + rebuilt RPM in `artifacts/h2-armada-changes/`):** `system_files/usr/share/gamescope-session-plus/sessions.d/steam` exports `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1` (WS1, existing gamescope patch `0033`; **this is the dominant saving** — no blank placeholder scanout) and `packages/mangohud/patches/0012-mangoapp-keep-preset-4-out-of-the-msm-DPU-scale-step.patch` (WS3, renumbered from `0013`: `case 4` on `msm_dpu`/`msm_drm` adds `core_bars=1`, `frame_timing_detailed=0`, `debug=0`, HUD `352×512`), `mangohud.spec` `Patch12`, `PATCHES.md`. **WS2 (preset 2 HUD-width fit, old `0012-mangoapp-fit-the-horizontal-HUD-to-its-content.patch`) was removed from the branch/PR** as too invasive/scary for ~0.69 GB/s preset-2-only extra. All 12 patches (`0001`..`0012`) apply cleanly (`git am`/`patch --fuzz=0`) to MangoHud v0.8.4; `packages/build-local.sh mangohud` on `odin3` built `mangohud-0.8.4-1.fc44.armada.aarch64.rpm` (1,935,928 bytes, sha256 `961dfbed…`, rc 0).
  - **Validation on `odin3` (stock `/usr/bin/gamescope` + `GAMESCOPE_NO_BLANK_OVERLAY_LAYER=1`, patched `mangoapp` from rebuilt RPM, Valheim `892970`):** final branch data `artifacts/mangohud-overhead/h2-pr1150-validation/validation.json`; earlier two-patch experimental run `artifacts/mangohud-overhead/h2-validation/`. Final branch `bw_ctl`: hidden overlay `A0-off` `4,372,808 → 2,186,404` (−50.0%, 1 plane); Preset 1 `4,445,688 → 2,259,284` (−49.2%); Preset 2 `6,559,212 → 4,372,808` (−33.3%, still `1920×64` full width; discarded prototype gave 3,680,447 / −43.9%); Preset 3 `4,773,649 → 2,587,245` (−45.8%); Preset 4 `5,174,490 → 2,587,245` (−50.0%, `352×512`) and DPU clock `417 → 269 MHz`; `gamescope` GPU `0.00 ms/s`, `mangoapp` alive across all configs, no DRM/dmesg errors beyond benign `dpu_crtc_get_intf_mode` debugfs warning. Live runtime test extracted the RPM's `mangoapp` (`~/mh-test/bin/mangoapp`) via session PATH override and verified all five configs. **Physical Steam/QAM buttons were tested interactively on `odin3` by the human (caveat removed).** Device restored to stock (`sessions.d/steam` override removed, `/usr/bin/gamescope` + `/usr/bin/mangoapp`, `~/h2-build`/`~/mh-test` removed); item 3 (`mangoapp` per-frame redraw) untouched.
  - **DPU formula correction:** verified from `dpu_plane.c` (`bw = src_width × vtotal × fps × 4 × scale_factor × 1.2`, `scale_factor = integer mult_frac(H,1,W)`; `clk = H × vtotal × fps × H/W × 1.05`, `mode_clk = 269,030,160 Hz`): for `W=352` bw doubles at `H ≥ 704`, clock bumps above mode at `H² > 1080×352` (≈617 px); `352×640 → 290 MHz`, `352×576/512 → 269 MHz`. The Stage 3 `x=540` LM-split hypothesis was wrong (coincidence of measured sizes).
- 2026-12-19 (later 5): **`gamescope` external-overlay coalescing (`0048`) validated on `odin3` and PR branches pushed.**
  - Built and deployed `gamescope-patched` (`3.17.0-ogc1-2-gd04c5c3`) on `odin3` via `~/.config/gamescope-session-plus/sessions.d/steam` (`GAMESCOPE_BIN`), adding `src/Utils/OverlayCoalesce.h`, `external_overlay_coalesce_min_fps` (default 30, 0 disables), `hasRepaintExternalOverlay`, and `tests/test_overlay_coalesce.cpp` (`1/1 OK`).
  - **Stage 4b validation (`artifacts/mangohud-overhead/stage4-gamescope-coalesce/`, `doc/reports/odin3-stage3-pipeline-audit.md` §5.3):** extra standalone `mangoapp` flips/s dropped **`+7.2–14.1/s → 0.0/s`** across `A4-p4` (−0.04/s), `A4-p4-hdr0` (+0.01/s), `A6b-forcecomp-p4` (+0.02/s), and `B4-p4` 60-cap (−0.01/s); live A/B/A toggle via `gamescopectl external_overlay_coalesce_min_fps` confirmed `30 → −0.12/s`, `0 → +14.13/s` (with `stats.pipe` over-reporting `83.5` vs `68.9` actual FPS), `30 → +0.08/s`; live FPS limit sweep confirmed coalescing at 60/40/30 FPS (half-refresh grace avoids 30.0 FPS jitter) and prompt standalone flush at 20 FPS (`+2.35/s`). Remaining ~1 FPS `p4` delta is `mangoapp`'s per-frame redraw cost (item 3).
  - **PR branches & patches:** forked `armada-os/armada` → `geeksville/armada` (branch `coalesce-external-overlay`, commit `3d69dad`: `packages/gamescope/patches/0048-…patch`, `PATCHES.md`, `build.sh` `%meson_test auto_hdr overlay_coalesce`, RPM build verified `2/2 OK`) and `OpenGamingCollective/gamescope` → `geeksville/gamescope` (branch `coalesce-external-overlay`, commit `28c60c7`, tightened per `AGENTS.md`); local patch copies in `artifacts/gamescope-coalesce-patches/` and local measurement notes in `doc/reports/gamescope-pr-writeup.md`.
  - **Important finding on `GAMESCOPE_FPS_LIMIT=60` (fixed in `pr-8fps` `43674df`):** Steam logs `Set FPS limit enabled: 0` yet `YldUpdateFPSLimitIfNecessary restoring fps limit to: 60` (`config.vdf` `App/769 = 0x103c`, `fps_limit = 60` with `is_fps_limit_enabled` false), because with `STEAM_GAMESCOPE_DYNAMIC_FPSLIMITER=1` Steam drives Gamescope via `gamescope_control.set_app_target_refresh_cycle` (Wayland), leaving the legacy X11 `GAMESCOPE_FPS_LIMIT=60` atom stale while `GAMESCOPE_LIMITER_FEEDBACK` reflects the real active/inactive limiter state. Added commit `43674df` (`linux: gate GAMESCOPE_FPS_LIMIT on GAMESCOPE_LIMITER_FEEDBACK`, exported as `mac-experiment/patches/common/fixes/0017-…patch`) to `geeksville/Machlator:pr-8fps`, cross-built cleanly (`machlator-43674df`), and pushed.
  - **Shelved (2026-12-19):** the Gamescope and Armada PRs are **not being submitted** — post-Stage-4 the coalescing gain is ≤0.3 FPS (the residual ~1 FPS overlay cost is `mangoapp`'s per-frame redraw). Branches remain parked on the forks (`geeksville/gamescope:coalesce-external-overlay` `28c60c7`, `geeksville/armada:coalesce-external-overlay` `3d69dad`); `artifacts/gamescope-coalesce-patches/` and `doc/plans/gamescope-coalesce-mangoapp.md` / `doc/reports/gamescope-pr-writeup.md` are kept as a historical record. `odin3` revert to stock `/usr/bin/gamescope` was run on 2026-12-20 via `tools/scratch/gamescope-revert-odin3.sh` (removed the `sessions.d/steam` `GAMESCOPE_BIN` override, dropped `gs-dev`, removed `~/gs-build` and `~/gs-test`; Game Mode restarted on stock `/usr/bin/gamescope`).
- 2026-12-19 (later 4): **`mac-experiment` — `pr-8fps` pushed to `geeksville/Machlator`.** Upstream `main` moved to `3588441` (0.5.20) and already contains `0012` (`4dd9759`) + `0013` (`6f5ad27`) via PR #105 (`c17d97b`); rebased `0014`–`0016` onto `3588441` as `pr-8fps` (`53019de`, `06547e6`, `9555967`), built cleanly (`131/131`, `artifacts/build/machlator-9555967`), pushed to `origin` (`geeksville/Machlator:pr-8fps`). Submodule `upstream-main` stays at `d5088dd` (dev build pin).
- 2026-12-19 (later 3): **`mac-experiment` — Machlator presentation fixes `0014`–`0016` implemented and validated on `odin3` (`machlator-dev 0.4.74-dev+gd5088dd`, 7 patches, 126/126).**
  - **`0014`** (`linux/host/host_input.{hpp,cpp}`, `host_main.cpp`): read gamescope's `GAMESCOPE_FPS_LIMIT` root property (on `:0` when the game runs on `:1` under `--xwayland-count 2`), follow `XCB_PROPERTY_CHANGE` live, call `gfx::metal::set_fps_limit()`; `MLR_FPS_LIMIT` overrides and locks. Verified live on Valheim (`60 → 600 began/600 presents`, `40 → 400/401`, `0 → off`, `vGPU 659 → 999 ms/s`) and NMS (`40 → 40.0 FPS`, `20 → 20.0 FPS`, `0/60 → natural 49–51 FPS`, no crash). Note: the QAM 60 FPS cap that now caps Valheim at 60 fps is `GAMESCOPE_FPS_LIMIT=60` (Steam QAM baseline, previously ignored), not an env var.
  - **`0015`** (`metal_runtime_core_objects.inl`, `metal_runtime_setup_register.inl`, `metal_runtime_submit_commit.inl`): `skip_in_flight_wait` on the `mlr-drw-present` command buffer (skip `in_flight::wait()` and low-latency delay; `in_flight::push` and `fg_pacer` wait-for-GPU unchanged) + `apply_runtime_thread_policy("present")`.
  - **`0016`** (`vk_context.cpp`): request 4 swapchain images (instead of surface min 3, `maxImageCount` 0 or ≥4) when `extra_swapchain_images_ == 0`; log surface range (`3..0`; Gamescope WSI `minImageCount: 4`).
  - **Stage 4 results (`artifacts/mangohud-overhead/stage4-valheim/`, Valheim demanding scene, 100% GPU at 1.1 GHz):** overlay-hidden ABBA mean **87.02 FPS** (86.86 / 87.18) vs **75.60** Stage 3 (+15.1%); preset 4 mean **85.94** (85.87 / 86.00) vs 74.10 (+16.0%); dropped frames `(began − shown)/began` **1.6–2.9%** (was 7.3–14.0%); `CVDisplayLink` callback `0.44–0.56 ms` (was 2.7–3.1), skipped ticks `2–6 / 10 s` (was 123–180), `in_flight` wait `0.0 ms` (was 4.2–6.0); residual preset-4 vs off delta `−1.08 FPS (−1.25%)` (Armada-side). Conditional **`0017` not implemented** (decision gate: max 2.9% < 4% threshold). Docs updated: `doc/reports/odin3-stage3-pipeline-audit.md` §5, `doc/plans/mangohud-overhead.md`, `mac-experiment/patches/common/README.md`, `mac-experiment/README.md`, `build-machlator.sh`; local submodule branch `pr-presentation` holds `39fdad3`/`6c4875f`/`5ae59a9` (not pushed; `upstream-main` `d5088dd` stays checked out clean).
- 2026-12-19 (later 2): **`mac-experiment` — `patches/common/fixes` 0001–0011 are merged upstream (PR #83), so their patch files were deleted.** Fetched upstream `K1rAQu/Machlator:main` → `d5088dd` (79 commits ahead): the maintainer merged [PR #83](https://github.com/K1rAQu/Machlator/pull/83) ("games in Java (Project Zomboid)", merge `a09a507`, 11 commits `e872da4`..`82be4ee`) after PR #77 (`1f35646` OpenGL-over-host-EGL). All eleven `patches/common/fixes/0001`–`0011` commits are ancestors of `upstream/main`, so those `.patch` files were deleted; `0012` (Linux XRandR refresh rate) and `0013` (`addScheduledHandler:` dispatch on submit) are NOT upstream yet and remain. The submodule branch `upstream-main` was fast-forwarded from `8c5a585` to `d5088dd` and checked out so `tools/build-machlator.sh` uses the merged base (4 patches apply: common `0012`–`0013`, jvm `0001`–`0002`; `git am` verified clean on `d5088dd`, build validated). Updated `patches/common/README.md` (merged commits table + remaining patches), `patches/nms/README.md`, `patches/jvm/README.md`, `mac-experiment/README.md`, `PLAN.md` and the build-script comment. The two `patches/jvm/fixes/` patches (ZGC drop, CoreFoundation locale surface) are still unmerged/after-0011.
- 2026-12-18 (later 2): **`mac-experiment` — the `patches/common/fixes/` series is the fork branch `pr-zomboid`, based on upstream `main`.** Pushed `geeksville/Machlator:pr-zomboid` (`82be4ee`) = upstream `main` `6fd0014` + the eleven `fixes/0001`–`0011` as one commit each (the two Project Zomboid controller fixes included); the upstream PR asks the maintainer to merge **PR #77** (`virtudude:opengl-main`, `98fd307`) **first** — a functional dependency (PZ draws through the OpenGL framework #77 adds), not a git one. It was first pushed based on #77's head (`7d9b8dd`) and then **rebased onto `6fd0014`**, because being based on #77 made the branch carry #77 and conflict with main's Steam-Cloud work (`runtime/game/game_runner.cpp`: `steam_cloud.hpp` vs `gl_api.hpp` includes — which is also the only conflict when #77 merges into today's main). Verified: every patch `git am`s cleanly onto both `98fd307` and `6fd0014`; the rebased series merges **without conflicts** into today's `main` **and** into `main` with #77 merged in; it builds (`120/120`, `122/122` with #77). Two drifts noted: upstream #78 already added `_CFBundleCopyResourcesDirectoryURL`, so `0009`'s copy is a harmless duplicate registration once both are in `main`, and the old "absent upstream" claim for the series is therefore stale. `pr-zomboid`'s controller fixes: `kVersion = 0` so GLFW's macOS GUID is the canonical `030000005e0400008e02000000000000` GameControllerDB entry, plus a HID Hat Switch (`0x01/0x39`) mirroring the D-pad so `glfwGetJoystickHats()` (PZ's `Controller.getPovX/Y`) sees it. Documented in `patches/common/README.md`.
- 2026-12-18 (later): **`mac-experiment` — our whole Machlator patch series is upstream; the local series is down to `patches/common/`.** The maintainer merged all of it: `pr-nms-boots` → **PR `#65`** (`f348e24`, branch `acb2ebf`), `pr-nms-debug` → **`#67`** (`66968d4`, `9a18447`), `pr-optimize` → **`#73`** (`7cf1ca8`, `8719bbc`) — and **`#71`** (the Vela FSR 4 MetalFX scaler, `e03e58e`), which had been our dev base. The Len's Island patch is upstream too (`steam_bridge.cpp` copies all 64 `ISteamClient` slots). Deleted `patches/nms/{fixes,optimize,debug}/*` and `patches/lensisland/` (keeping `patches/nms/README.md` as the merge record), deleted the local branches `pr-nms-boots`/`pr-nms-debug`/`pr-optimize` (+ `upstream-pr71`, `pr-71`) and the three fork branches on `geeksville/Machlator`, and fast-forwarded the local `main`. The dev base is now the submodule branch **`upstream-main` = upstream `main` `8c5a585`** (0.4.74, including the maintainer's follow-ups `f0b4ccf` shader-audit opt-in and `8c5a585` alloca index clamp). The seven `patches/common/fixes/` still apply in series and are still absent upstream (`___clear_cache` registration, `CFString` encoding handling, …), so a dev build is upstream + those. Validated: `119/119`, `0.4.74-dev+g8c5a585` installed to `odin3` (md5 `875c6d5d…`), the binary carrying both the common fixes and the merged upstream switches. The fork's `main` is 51 commits behind (not pushed).
- 2026-12-17 (later 17): **`mac-experiment` — fixed invisible Nexus glass cube and Space Anomaly deferred point lights (`fixes/0021`, pushed to `geeksville/Machlator:pr-nms-boots` `ec5bc1c`).**
  - Pixel diffs in `rtdump_cube_v71` showed `rp98` (forward transparents, ~164k non-discarded fragments) changing only 21 pixels and `rp88` (75 deferred point lights, 486k samples each) changing 0 pixels.
  - Inspecting `airwarn_fs_e491a569a18a.air.bc` (`UBERSHADER_FRAG_LIT_FORWARD_65`) and `airwarn_fs_73b2b655f765.air.bc` (`LIGHT_FRAG_SPOT_OUTER_0`) revealed that Apple's compiler emits `static const float3x3 sRGB_TO_AP1` (`_ZL11sRGB_TO_AP1`, `{ [3 x <3 x float>] }`) as `OpConstantNull` populated by three constant-GEP `<3 x float>` stores inside `air.static_init`. `run_static_init()` skipped constant-GEP stores and could not read `locals[]` integer constants, leaving `sRGB_TO_AP1` as the all-zeros 3×3 matrix in **304 of 1,183** NMS shaders (912 skipped stores), multiplying every sRGB→ACEScg color by zero.
  - **`fixes/0021`:** Extended `run_static_init()` (`air_decode.cpp`/`air_module.hpp`) to resolve constant-GEP stores into aggregate globals and record `AirModule::global_init_patches`, and materialized them recursively as `OpConstantComposite` in `air_lower.cpp` (no extra `kShaderCacheVersion` bump in the patch since `pr-nms-boots` already bumped it once vs upstream `main`). Validated offline (`air_corpus` 1,183 NMS shaders: 912 → 0 skipped stores), clean 31-patch build (`116/116`), and confirmed visually on `odin3` (both the transparent Nexus glass cube and deferred point lights look great).
- 2026-12-17 (later 16): **`mac-experiment` — all three Machlator PR branches rebased onto the current upstream `main` (`5de3795`, was `5c4cdaf`).** Upstream merged `#59`, `#61`, `#63`, `#64` (FFmpeg 8 movies, Vulkan app-info name, Windows-save Steam Cloud sync, `thread_abort`, the Discord stub, AIR decoder for pre-LLVM-5 modules, Steam OOM fix, `0.4.58`), so GitHub showed conflicts. Rebased `pr-nms-boots` (20 commits), `pr-optimize` (3), `pr-nms-debug` (7) onto `upstream/main`; only one conflict (our `fixes/0017` `init_host_net()` call vs upstream's `cloud_pull(data_dir)` signature drop in `host_main.cpp`) — resolved by keeping `init_host_net(); cloud_pull(data_dir);`. All three rebased branches build standalone (`pr-nms-boots` 116/116, `pr-optimize` 115/115, `pr-nms-debug` 115/115); re-exported every `patches/nms/{fixes,optimize,debug}/*.patch` from the rebased branches (identical filenames), bumped the submodule pin + `build-machlator.sh` base to `5de3795`, and validated the full 30-patch combined build (`./tools/build-machlator.sh --install` → `116/116`, installed `0.4.58-dev+g5de3795` to `odin3`). Pushed the fork `main` (`5c4cdaf → 5de3795`) and force-pushed all three PR branches to `geeksville/Machlator`. Backups kept as `backup/pr-*` branches in the submodule.
- 2026-12-17 (later 15): **`mac-experiment` — GPU/translator optimizations (`optimize/0001`–`0003`, pushed to `geeksville/Machlator:pr-optimize`) and `pr-nms-boots` synced with `fixes/0001`–`0020`.**
  - **`optimize/0001` (`MACHLATOR_MTLFX_UPSCALER=sgsr2|fsr3|fsr4`):** Wired `set_mtlfx_upscaler()` in `linux/host/host_main.cpp`. On `odin3` (Adreno 830 / Turnip 27.0.0-devel), switching from 8-pass FSR 3.1 to 2-pass Qualcomm SGSR 2 cut MetalFX upscaling **`2.61 → 0.64–0.67 ms/frame` (4.0× faster, −1.95 ms/frame)** with crisp visuals, and also eliminated the bottom-scanline offset artifact (R2, caused by FSR 3.1's 16-pixel-aligned `1920×1088` targets). Patch recommends making SGSR 2 the default on Adreno/Turnip after broader testing.
  - **`optimize/0002` (all-stage uniform chain rotation):** `air_lower_cfg.cpp:build_emit_sequence()` previously only rotated `[lead BlockBegin][chain]` → `[chain][lead BlockBegin]` when `grid_clip_cond != 0` (compute shaders), trapping hoisted uniform loads inside `OpLoopMerge` on structured-CFG fragment/vertex shaders (`fs:c220db4ded74` `0/51 → 51/51` in block 0, G-buffer `4.86 → 4.71 ms`, lit HDR `2.06 → 1.93 ms`).
  - **`optimize/0003` (`promote_const_buffer_allocas`):** Added a general AIR pass in `air_const_hoist.cpp` (called in `air_lower.cpp` before `hoist_uniform_constant_loads()`) that replaces read-only struct/array local allocas copied field-for-field from a `constant` (`addrspace 2`) buffer parameter with direct parameter accesses and DCEs the dead copy. Triggered on 10 NMS shaders; cut SSR (`fs:dd3710a910dd`) from `29,350 → 12,455` SPIR-V words, IR3 `ru 48 → 12`, `mwpc 4 → 16`, spills `144/720 → 0/0`, and GPU time **`3.57–4.46 ms → 0.44 ms` (8×–10× faster!)**, and starfield (`fs:3c3198b900a4`) spills `30/60 → 0/0`.
  - **Combined measured win at the Space Anomaly Nexus cube:** **50.1 fps → 62.9–66.5 fps (+26–33%)**, total GPU frame time **`19.9 ms → 14.7–15.1 ms` (−25%)**.
  - **PRs & clean build:** Pushed `pr-nms-boots` (20 commits = `fixes/0001`–`0020`) and new `pr-optimize` (3 commits = `optimize/0001`–`0003`, standalone-build verified `114/114`) to `geeksville/Machlator`; updated `tools/build-machlator.sh` to apply `fixes/` + `optimize/` + `debug/` (resolving the single `kShaderCacheVersion` bump cleanly) and validated a full 30-patch clean build + install (`115/115`) to `odin3` `machlator-dev`.

- 2026-12-17 (later 14): **`mac-experiment` — Space Anomaly / PlayFab Party relay DNS fix (`fixes/0020`).**
  - PlayFab Party's own verbose log (`PlayFabPartyLogger.json`) showed every QoS beacon and Azure relay hostname (`dns-ir0-…cloudapp.azure.com`) failing in `CXrnmEndpoint::BeginResolvingNameString` with `error -5` (glibc `EAI_NODATA`), causing NMS to leave every Anomaly lobby within 0.6 s.
  - Disassembling `BeginResolvingNameString` (`0x2f650c`) confirmed it calls `getaddrinfo(host, NULL, {AF_INET6, AI_V4MAPPED | AI_ALL})` (`0x0900`) for its dual-stack `IPV6_V6ONLY=0` UDP socket. Machlator's `getaddrinfo_impl()` (`darwin_libsystem_ext.cpp`) was dropping `AI_V4MAPPED` (`0x0800`) and `AI_ALL` (`0x0100`), mis-masking `AI_ADDRCONFIG` (`0x0400` vs glibc `0x0020`), and returning raw negative glibc `EAI_*` codes instead of Darwin's positive BSD codes.
  - **`fixes/0020`:** Explicitly translates all Darwin `AI_*` flags (passing `AI_V4MAPPED`/`AI_ALL` on Linux glibc and synthesizing `::ffff:` fallback on Android Bionic) and `EAI_*` return codes, and implements `-[NSURL resourceSpecifier]`. Installed to `odin3` `machlator-dev` and removed the temporary verbose PlayFab logger JSONs.

- 2026-12-17 (later 13): **`mac-experiment` — PlayFab Multiplayer / Lobby bring-up (`fixes/0018`, `fixes/0019`).**
  - With `fixes/0017`, Hello Games auth/discovery/cross-save worked, but the Space Anomaly was empty because PlayFab's `libHttpClient` failed:
    1. **`fixes/0018`:** Implemented `NSMutableURLRequest -setHTTPBodyStream:` / `-HTTPBodyStream` (draining `NSInputStream` via `open`/`read:maxLength:`/`close` in `snapshot_request()`), `-[NSData enumerateByteRangesUsingBlock:]`, and `-[NSURLSession uploadTaskWithRequest:fromData:completionHandler:]`. Previously `LoginWithSteam` sent an empty POST body and `libHttpClient` read 0 bytes of response, throwing `nlohmann::json::parse_error`.
    2. **`fixes/0019`:** Isolated duplicate guest ObjC classes per Mach-O image in `objc_runtime.cpp`. NMS ships both `HttpClient.framework` (`SessionDelegate` `inst=24`, `HC_CALL+0x130`) and `PlayFabMultiplayerFramework_macOS` (`SessionDelegate` `inst=40`, `HC_CALL+0x138`); clobbering the first image's methods caused `HttpClient` to jump to a heap pointer (`HC_CALL+0x138`) on `mlr-urlsession` with SIGSEGV.
  - Validated on `odin3`: all 4 duplicate classes isolated cleanly; `LoginWithSteam` (`200`, 1046 B), `GetUserData`, `GetPlayFabIDsFromSteamIDs`, `GetFriendsList`, `UpdateUserData`, `UpdateUserTitleDisplayName`, `GetTitlePlayersFromMasterPlayerAccountIds`, `Lobby/FindLobbies`, and `WriteTelemetryEvents` all return `200 OK` with zero crashes. Clean 26-patch build (`19 fixes + 7 debug`) installed to `odin3` `machlator-dev`.

- 2026-12-17 (later 12): **`mac-experiment` — R4 (Linux `host_net` provider) implemented and validated (`fixes/0017`).**
  - Added `linux/host/host_net.{hpp,cpp}` wired in `linux/host/host_main.cpp`: `dlopen("libcurl.so.4")` provides `HostHttpFn` (all HTTP methods, headers/body, gzip/deflate/br auto-decompression with `Content-Encoding` stripped and `Content-Length` updated to decoded length, redirects, timeouts, 256 MiB cap, `HostHttpProgress`, `CURLcode → NSURLError`), and `dlopen("libcrypto.so.3")` (fallback `1.1`) provides `HostTrustFn` (X.509 chain/anchor/hostname/IP verification). Also updated `system_roots()` in `runtime/frameworks/frameworks_net.inl` to read Linux CA bundle files (`/etc/ssl/certs/ca-certificates.crt`, `ca-bundle.crt`, etc.) when Android's `cacerts` directories are absent. Zero new build-time deps in `machlator-linux-cross:3`.
  - Clean 24-patch build (`17 fixes + 7 debug`, `115/115`) installed to `odin3` `machlator-dev`. Validated live against NMS: `host network: yes`, Hello Games Steam auth (`200`), season data (`200`, 142 KB), Hello Games CloudSave (`GET`/`PUT` `200`), PlayFab `ListPartyQosServers` (`200`), and PlayFab `LoginWithSteam` (`200`).

- 2026-12-17 (later 11): **`mac-experiment` — R1 (controller `!` glyphs) and R5 ("0 mb available") root-caused and fixed (`fixes/0015`, `fixes/0016`); R6 (exit hang) root-caused.**
  - **R1 (`fixes/0015`):** Disassembling `cTkInputManagerSteam::GetMappedIcon` / `FindSteamOriginIcon` / `GetSteamControllerOrigin` / `LoadSteamInputIcon` / `cEgTextureResource::Load` proved two things: (1) our prior `ISteamClient` wrapper used `std::once_flag` and only wrapped `SteamClient017`, missing `SteamClient020` (distinct pointer/vtable) where NMS actually obtained `ISteamInput006`; (2) Steam Input returns Steam Deck action origins (`333..405`) even when `GetInputTypeForHandle` says `3` (XboxOne), and NMS's origin table (`0x103748680`) maps Steam Deck origins to `type=8` → `LoadSteamInputIcon` → `fopen` of Steam's 20 `controller_base/images/api/knockout/*.png` → `cTkTextureBase::Load` (`0x103003f78`), which is a bare **`ret`** on macOS! So PNG glyph loading always failed and fell back to the missing-texture yellow-triangle `!`. Fixed in `steam_bridge.cpp` (`fixes/0015`): wrap every `ISteamClient*` instance (`SteamClient017+`), intercept `ISteamInput006` (slots 12/34), and translate Steam Deck type (slot 37) and digital/analog action origins (`333..405`, slots 18/22) to `XboxOne` (`114..141`) via `TranslateActionOrigin` (slot 43). Validated on `odin3`: `SteamClient017`, `SteamClient020`, `SteamInput006` wrapped; `origins translated (handle type 3, target 3: e.g. origin 337 -> 118)`; PNG opens dropped **20 → 1** (only Steam Deck trackpad click).
  - **R5 (`fixes/0016`):** Disassembling `GetStorageStatsForge` (`0x10316de84`) showed NMS calls `-[NSFileManager attributesOfFileSystemForPath:@"/" error:]` and reads both `NSFileSystemFreeSize` and `NSFileSystemSize` (not `_statvfs`). `_NSFileSystemSize` was missing from `darwin_compat_shims.cpp` (bound to a zeroed slot) AND on Armada OS's immutable composefs root `statvfs("/")` reports `0` blocks available while `$HOME` has 300+ GB free. Registered `_NSFileSystemSize` and added a `$HOME` fallback when `"/"` reports `f_bavail == 0`. Validated on `odin3`: `attributesOfFileSystemForPath:'/'` now reports `total=480187 MiB, free=307303 MiB` and the user confirmed the 0-bytes-free dialog is fixed.
  - **R6 (diagnosed):** Symbolizing `run3`'s hang stack shows `MainThread` blocked in `cGcMatchmakingPlayfab::Release` → `PartyCleanup` → `BumblelionWaitForExitAndCloseThread` → `std::thread::join()`, while the PlayFab worker thread (`tid 182365`) hit glibc `abort()` during heap teardown, entered NMS's `HandleSignal(int)+0xd5c`, and slept forever in `nanosleep()`.
  - **`tools/build-machlator.sh`:** Added `:Z` SELinux label on the docker bind mount (`-v "$src:/src:Z"`), rebuilt cleanly with all 23 patches (`16 fixes + 7 debug`), and installed to `odin3` `machlator-dev`.

- 2026-12-17 (later 10): **`mac-experiment` — the series is split into two PRs and the Machlator author's review feedback is applied.**
  - **Two branches on the fork `geeksville/Machlator`:** `pr-nms-boots` (force-pushed: 13 commits = `patches/nms/fixes/`) is the engine fixes NMS needs to boot, render and play; the new `pr-nms-debug` (7 commits = `patches/nms/debug/`) is the developer/diagnostic tooling. One commit per patch file. Each series applies and builds **standalone** on `5c4cdaf` (both verified: `114/114`, 0 errors), and together (`tools/build-machlator.sh --install`, 20/20 patches, 35 M unstripped) and installs to `odin3` `machlator-dev`. `patches/nms/README.md` rewritten for the two series with an old→new numbering map; `mac-experiment/README.md`, `PLAN.md`, `recon/02`–`04` and the `mac-on-arm-linux` skill updated.
  - **Watchdog is now opt-in and per-thread (`debug/0002`)** — the reviewer's main ask. It is armed only with `MACHLATOR_TRACE_SIGNALS=1` (a build without the trace never starts the thread nor arms a watch), only for `SIGSEGV`/`SIGBUS`/`SIGABRT` (a `siglongjmp` probe recovers without returning through our frame, so it must not leave a watch armed), and every thread has its own watch slot (a second thread neither overwrites nor disarms the first). `debug/0003` reduced to "one report per signal".
  - **`supportsFeatureSet:` caps at 10005 (`fixes/0003`)** — verified against Apple's `MTLDevice.h` (10.15 SDK): macOS sets are 10000/10001/10003/10004 with `macOS_ReadWriteTextureTier2` 10002, and `macOS_GPUFamily2_v1` = **10005** is the highest; there is no 10006/10007. The old 10007 limit let The Forge's upward scan settle on a set that does not exist.
  - **Shader cache is a single increment, 68 → 69 (`fixes/0007`);** `fixes/0010`/`0012` keep `v69` and extend the same comment block instead of bumping again. **`MACHLATOR_SWAP_CLEAR` is read once** (`env_flag`, `debug/0006`), not per colour attachment of every swapchain pass. The reviewer accepted the ObjC work as-is.
  - **R3 revised and R1 fixed (same day, after the player's measurements):** R3 is **not** the game's cap — with the in-game cap at **60** the scene runs at **~42 fps with CPU and GPU both ≈ 50 %**, so the frame time is *serialised*, not throughput-limited; the plan now points at the runtime's own frame-pacing counters (`metal_runtime_diag_perf_log.inl`: cmdbufs/frame, max submit→done, `waitUntilCompleted` stalls, Mach `semaphore_wait` blocked/frame) plus per-thread CPU. **R1's fix is written as `fixes/0014`** (`pr-nms-boots` force-pushed): `-[GCController productCategory]` — and the mouse/keyboard ones — now hand back the *same object* the `_GCProductCategory*` symbol resolves to, because NMS compares the category by pointer and drew its missing-glyph `!` for every button label; needs a visual check on the device (the first answer is logged with whether it matched the constant).
  - **R1's root cause found (2026-12-17, after the player reported the glyphs were still `!`):** NMS draws button prompts from a **per-controller spec** (`GAMEDATA/…/Metadata/Input/Devices/TkControllerSpec{Xbox,PS5,DS4,Switch,SwitchPro,Default}.mXml`) and `!` is the **`TkControllerSpecDefault`** (unidentified pad) case. Its pad identification leans on **Steam Input** — the game ships `GAMEDATA/INPUT/controller_{xboxone,xbox360,ps4,ps5,switch_pro,steamcontroller,neptune}.vdf`, imports `SteamInput006`, runs `cTkInputManagerSteam` + Steam Input connect callbacks, and carries its own "SteamInput failed to initialize…" warning — while our run log shows no `SteamInput006` request and the bridge logs "Steam host at `<not set>`" (both corrected below). **Correction (same day):** the bridge's own probe shows that client is *healthy* — `Steam check (15 s after start): the game's client is signed in (BLoggedOn yes)` — and Steam Input is obtained by a **vtable** call (`ISteamClient::GetISteamInput`, slot 34), which our logging cannot see, so the missing `SteamInput006` line proves nothing. The open question is **what type Steam Input reports for this pad** (NMS has glyph sets for Xbox/PS4/PS5/Switch only); next evidence: Steam's own `logs/controller.txt`, and a test with a physical Xbox/PS pad. It is *not* the GameController category: we read the game's own Mach-O (1.17 M symbols, `__objc_methname` + undefined imports) and it calls `-productCategory` but **never imports `_GCProductCategory*`** (so `fixes/0014` is correct behaviour but cannot pick the spec), gainput's `InputDevicePadImplGCKit` is imported alongside **`GCDualSenseGamepad`/`GCDualShockGamepad` (which Machlator does not register)**, and the HID pad we already present is a known Xbox (VID `0x045E`, PID `0x028E`, "Xbox 360 Wired Controller"). Next steps are in `PLAN.md` R1 (register the two missing GC subclasses; then make Steam Input answer, or run against the real client).

- 2026-12-17 (later 9): **`mac-experiment` — No Man's Sky renders cleanly on the planet (30 fps, accurate colors/lighting, zero whiteout) and all fixes are cleanly exported as a flat `patches/nms/0001`–`0020` (later split into two series, see the entry above).**
  - **Root cause of the planet red/white overexposure (`0011` fixed in place):** pass-by-pass `machlator_rtdump` (`artifacts/rtdump_f8251/`) + live `machlator_skip_passes` isolated `fs:6e4f7a70f535` (terrain dual-paraboloid IBL shader in `pass#5`, `0x10001f64`), which emitted `R=100..3136` while main G-buffer albedo (`pass#46`) was normal. Auditing all 660 locals in `fs:6e4f7a70f535.spv` found one partially-uninitialized local (`var 48`, `half3` terrain normal): Metal stores `half3` as 64-bit `<4 x half>` into `alloca <3 x half>`, and our original `0011` wrote only lane 0, leaving `.yz` uninitialized. Fixed `air_lower_memory.cpp` (`db == 16 && (vb == 32 || vb == 64)`) to split and write all fitting 16-bit lanes; `Flash probe` on planet dropped from `min 228 avg 249 max 255 (white 272)` to `min 35 avg 45..90 max 101 (white 0)` and the user confirmed the planet looks perfect.
  - **Updated existing patches in place:** `0011` (16-bit multi-lane split), `0015` (`NSHost -addresses` owning `NSArray` via `make_owning_array` + `cf_array_obj_dtor`, fixing planet-load autorelease over-release SIGSEGV), `0016` (`air.static_init` skipping unresolved pointer stores/loads + `MACHLATOR_AIR_STATIC_INIT_TRACE=1`, validated 2536/2536 on `air_corpus`, plus `[[front_facing]]` generalized to any scalar/vector type via `scalar_const_of`).
  - **Added 4 new patches:** `0017` (`MACHLATOR_SHADER_AUDIT=1` + per-shader `AIR2SPV` warning collector/dump + `air_warn_stub.cpp`), `0018` (`-[MTLFunction vertexAttributes]` returning real `air.arg_name` + `MTLDataType`, fixing 100% of 3D G-buffer/shadow PSOs binding `b31.0.0`), `0019` (`assign_varying_locations()` using the full `0..30` pool when a stage has no known varying names — 0 duplicate Locations, 0 VS/FS mismatches across 285 NMS pairs — shader cache `v71`), `0020` (`darwin_aligned_alloc()` unconditional zero-fill, fixing sporadic SIGSEGV in `addTemporalUpscalingEffect` from glibc tcache safe-linked pointers).
  - **Clean rebuild & install validated:** `./tools/build-machlator.sh --install` applied all 20 patches cleanly on upstream `5c4cdaf`, built `machlator-5c4cdaf-patched` (35 M, `.symtab` present, zero `IBLDBG` left), and installed it to `odin3` `machlator-dev`; `./tools/check-no-pii.sh` passed.

- 2026-12-17 (later 8): **`mac-experiment` — No Man's Sky is *playable*: menu, intro warp and the first planet,
  walkable.** The "the game won't let me land" report was **first-use main-thread loading**, not a gate — every
  stall symbolized against the game's 1.17 M symbols: `cTkTexture::CommitMemoryDownToMip` under `LoadDDS` (3.3 s
  and 11.4 s), `cEgMaterialResource::AllocateUniformBuffers` under `ProcessInFlightMaterials` (7.3 s, reached
  from `cGcPlayer::Construct` → `cGcPlayerWeapon::Construct` → `cGcNGuiLayer::LoadFromMetadata` →
  `cTkNGui::LoadImageFile`), and a render pipeline compiled at its first draw during the descent (4.7 s). The
  planet then holds **29.9–30.0 fps, 2308 draws/frame, GPU 40–50 %**. The earlier 8×8 `Flash probe` "still 0" was
  the dark starfield (the probe's blind spot), not a second gap. Two new patches, both validated off-Steam:
  **`0015`** implements `NSHost` (`+currentHost`, `-name`, `-addresses`, …) — the class did not exist
  (`UNRESOLVED ObjC class … NSHost: placeholder`, every message nil) and NMS asks for it while building its
  device identity; **`0016`** (a) unwraps a constant table's one-member aggregate initializer down to the global's
  type (NMS's nest `7(1) > 9(3)`; 2331 variants a run were left uninitialized), (b) lets the static initializer
  record whole-global copies (`store @table, @table2` → `AirModule::global_init_alias`) so it now *runs* for 1141
  variants instead of refusing, (c) warns only for globals the body actually names (NMS's `global 0` is dead),
  (d) reads `[[front_facing]]` as int/float too (666 variants shaded back faces as front). Shader cache **v70**.
  Two findings that outlive this round: **the runtime has no host network on Linux** — only the Android app
  installs `set_host_net`, so every NMS/PlayFab request is `-1009 "the launcher gave this runtime no network"`
  (a Linux `host_http`/`host_trust` needs libcurl+TLS, and `machlator-linux-cross:3` has neither header), and
  **no save has ever been written** (281 save-slot `stat`s, only `SETTINGS/*.mxml` written — NMS autosaves on
  specific triggers, so watch a save point before calling it a bug). Harness lessons (now in the skill): a run started
  over ssh dies with the session (logind kills the scope) — `setsid` was not enough, `systemd-run --user --unit=…`
  survives; `pgrep -f '<pattern>'` matches its own ssh command line; and `pgrep -x machlator` never matches because the
  game renames its main thread (`comm` = `MainThread`) — list instances with `ps -eo pid,args | grep machlator-dev/machlator`.

- 2026-12-15 (later 3): **Eden Crafters fixed on device — the cure is a *pair* of changes to
  Mesa freedreno.** The crash is a use-after-free of `fd_submit` and its two BO hash tables,
  raced by the threaded-context worker (`gdrv0`). Both halves were built and tested
  separately, and *each alone fails*: (a) draining via the frontend flush at teardown is
  re-entrant with batch maintenance (instant GLFW/GL "failed to clear current context" +
  early crash); (b) deferring only the batch's `cleanup_submit()` to the next driver flush
  (new `ctx->deferred_batches`, drained at the top of `fd_context_flush()`) still crashes
  exactly like the stock driver, because `fd_submit_sp_destroy()` runs on *any* last-unref
  and frees both hash tables *and* the ring slab pool. The fix that works is **(1) the
  deferred batch teardown *plus* (2) every ringbuffer pinning its submit**
  (`fd_submit_ref()` in `fd_submit_sp_new_ringbuffer()`, dropped in
  `fd_ringbuffer_sp_destroy()`, with `primary`/`suballoc_ring` unpinned just before the
  submit releases them to break the reference cycle). Verified: 127 measurement samples
  (~2 min) of co-op gameplay, **no crash and no new core dump**. Artifacts:
  `tools/mesa-fix-teardown-defer.py`, `tools/mesa-fix-submit-pin.py`,
  `doc/plans/eden-fex-crash.md` §17.4 (attempts) / §17.5 (resolution),
  `doc/bug-reports/mesa-freedreno-submit-bo-table-uaf.md` (now marked RESOLVED). Device:
  `~/mesa-build/mesa-26.3.1` + `~/mesa-fix/libgallium-26.3.1.so` (14:52 build), with
  `FD_KEEP_BO_TABLE=1 FD_KEEP_SUBMIT=1` still available as the leaky A/B control. Next:
  fold both scripts into one upstream patch (drop the env-gated `FD_KEEP_*` diagnostics)
  and open the Mesa MR.
- 2026-12-17: **New subproject `mac-experiment/` — Machlator (macOS arm64 games) and
  No Man's Sky.** `K1rAQu/Machlator` is now a git submodule (`mac-experiment/machlator`,
  upstream `main` `5c4cdaf` = 0.4.25 + merged #51/#54/#55); the subproject has a staged
  plan (`PLAN.md`), evidence (`recon/01-baseline-triage-2026-12-17.md`), a workstation
  wrapper (`tools/nms.sh run|collect|symbolize|steam`) and an on-device runner
  (`tools/run-nms.sh`). **The NMS black screen is now diagnosed, not guessed:** it
  reproduces off-Steam with the device's Vela NPU layer/GPU spoof disabled (so Vela and
  Steam's chain are exonerated); the log shows `Caught SIGSEGV: Segmentation Fault`
  (the game's own `signal()` handler) and never a first frame. Machlator's stall sample
  symbolizes (the game keeps 1.17 M Mach-O symbols) to
  `main → macOSMain → applicationDidFinishLaunching: → -[GameController init] →
  -[MetalKitApplication initWithMetalDevice:renderDestinationProvider:] →
  cGcAppWrapper::Init → cTkSystem::ConstructHardware →
  -[WindowNotificationHelper initialize:]+0x1ec` (the `[mainWindow level]` send at
  `+0x1e8`), and MainThread is then *inside* `HandleSignal(int)` blocked in
  `pthread_mutex_lock` — i.e. the game's crash handler deadlocks, which is why the user
  sees a black window instead of a crash. Two defects to fix upstream: the SIGSEGV
  (AppKit/objc path on a guest `ForgeNSWindow`) and the handler deadlock (a guest fatal
  handler that never returns must not hang silently). Next: build an unstripped
  `linux/out/machlator` (`linux/build.sh`, podman on the workstation) plus an opt-in
  `MACHLATOR_TRACE_SIGNALS` patch to name the faulting PC/registers, then fix D1/D2.
  macOS depot build `27085133`; the installed tool is Armada's `0.4.25-1` package
  (upstream `61a1879` + patches 0001–0004).
- 2026-12-17 (later 5): **`mac-experiment` — the black screen is now measured, not guessed
  (`recon/04-black-screen-2026-12-17.md`).** The player's Game Mode run is healthy in the log
  (`Present frame #2400`, 30.0 fps, 176 944 draws, clean quit) and visually black. `patches/nms/0010`
  exposes the launcher's perf diagnostics from the environment (`MACHLATOR_PERF_DIAG=1`) → the
  **present brightness probe** reads an 8x8 grid of every presented swapchain image: **`min 0 avg 0
  max 0` for 851/300/300… frames**, `presented without being rendered 0`. Control: **Thronefall**
  (Unity macOS, same `machlator-dev`) measures brightness 5 → window/swapchain/composite/compositor
  are fine, so the black is NMS's own frame. NMS's frame: **one pass per frame straight into the
  drawable** (1920x1080 fmt=44, cleared to (0,0,0,0), `+ds`), **638 draws a frame through a single
  `stageMain` uber-shader** (skipping `fs:0865f1d3cd65` drops 95 550 draws / 5 s), ~45 vertices a
  draw (UI-shaped), CPU 0.20 cores, GPU 11 %, and a 4-minute run shows shader counts plateaued
  (254 vs/548 fs/177 cs → idle, not loading). **Found and fixed a real translator bug
  (`0011`)**: four `stageMain` variants fell back — `Unsupported call air.fmin3.f16` (and
  `.v4f16`) and `Mismatched local alloca OpStore type (dst 16 bits, value 64 bits)` — now
  `air.fmin3`/`air.fmax3` are two chained GLSL `NMin`/`NMax` with `air.fmin`'s NaN rule, a wider
  value stored into a 16-bit local takes its low half, and the shader cache is **v69** (fallbacks
  are cached too). Result: `fb=4 → 0`, every shader translates — **the picture is still black**.
  `0012` (`MACHLATOR_BINDLESS_FALLBACK=magenta`) then ruled out the bindless fallback (no magenta
  anywhere), so the draws do not read unregistered slots. Next, in this order: a depth-test-off
  switch for the swapchain pass (is every fragment rejected? the depth attachment read all-zero
  after 638 draws), then the game's own texture content via the bindless side of `SlotDiag` /
  `PROBETEX`. Tools: `recon/04` §8 (how to run each diagnostic).

- 2026-12-17 (later 7): **`mac-experiment` — first real pixels on screen! Root cause of the NMS
  black screen found and fixed (`patches/nms/0014`, `recon/04` §10).** Reading the IR3 assembly of
  `vs:c718df134cc5` (`c3.xy` = `pc.bufs_a[1]` viewport size → `rcp(0)` = `Inf`/`NaN` clip coords)
  plus a live buffer dump (`2026-12-17_085833`) showed valid screen-space vertices in `VS[30]`
  (`448x412` logo quad, `1920x1080` menu quad) but `VS[1]` unbound and `FS bufs: (none)` at frame
  900. Disassembling NMS `createFunction` (`0x3025850..0x3025a20`) revealed why `MTLArgumentEncoder`
  had `0 members written`: NMS calls `[fn newArgumentEncoderWithBufferIndex:idx reflection:&refl]`
  and iterates `refl.bufferStructType.members` to build a `djb2(member.name) -> member.argumentIndex`
  lookup map, and Machlator always set `*refl = nullptr` — leaving the map empty so NMS never
  encoded any uniforms, textures or samplers. **`0014`** implements `MlrMTLArgument`,
  `MlrMTLStructType`, `MlrMTLStructMember` cached per `argenc::Layout` (already decoded from AIR's
  `air.struct_type_info`) and returns it via `*refl`. Result (`2026-12-17_090355`, full 14-patch
  clean build installed on Odin 3): encoder writes jump `0 → 360+` (0 dropped), real projection and
  transform matrices + live bindless texture/sampler IDs (`0x10000017`, `0x20000003`) populate
  `VS`/`FS[1..3]`, GPU time rises `3.7 → 12.2 ms/frame`, and `Flash probe` rises above zero during
  boot/splash (`brightness min 0 avg 2 max 6`). Next: check menu visuals on-device (`machlator_rtdump`
  / eyes on screen; 2nd 10 s 8x8 probe still read 0 — dark starfield vs. missing
  `MTLRenderPipelineReflection` `vertexArguments`/`fragmentArguments` used by `mtl_createShaderReflection`).

- 2026-12-17 (later 6): **`mac-experiment` — the black screen is a *rendering* fault, now narrowed
  to the shader's own data.** The player confirmed the game reaches the main menu (gamepad gives the
  menu sound), so nothing above the picture is wrong. New measurements (`patches/nms/0013`): with
  `MACHLATOR_SWAP_CLEAR=magenta` the *player saw a purple screen* ⇒ the swapchain pass, its clear,
  the present and the display are all correct; with `MACHLATOR_NO_BLEND=1` as well it is **purple
  again** ⇒ the frame's draws write *nothing*, not "black with alpha 0". The new logs show why the
  usual suspects are out: every steady-state swapchain draw is depth `cmp=7 (always)/write=0`,
  `cull=0`, `winding=1`, `viewport=1920x-1080+0+1080`, `scissor=1920x1080+0+0` (confirmed by a
  10 s histogram of all swapchain draws, `always/write=0: 191400` = 638/frame), and the vertex
  stage *has* real bindings (`2 bound, args_bda=0x106c50000 [2]=0x13a677000`). `MTLArgumentEncoder …
  0 members written` is normal for NMS (a Tier-2 writer that fills its own tables), which is also
  why every probe shows "no top-level argument buffer". **Lesson (mine to keep):** a `getenv` test
  must require a *value* — an empty `MACHLATOR_SWAP_CLEAR` painted the drawable magenta and the
  probe's Rec.709 luma of magenta (**73**) read as a plausible "grey"; now `env_flag()` (non-empty,
  not `0`) and `run-nms.sh` unsets empty switches. Next, in this order: log the first 64 bytes of
  the vertex buffer the first swap draw binds (and the vertex descriptor's stride/offsets/formats),
  then the vs stage-args words (the AB pointer and its first 64 bytes) — geometry or arguments.

- 2026-12-17 (later 4): **`mac-experiment` Stage 3: the PlayFab Party crash is fixed — No Man's
  Sky now *runs*.** The null was named from the framework's own symbols and strings (the framework
  copied to the workstation, its 301 489-symbol symtab read by offset, `capstone` disassembly of
  `EventCommonFieldHelper::GetPlayFabEventCommonFields` at `0x27b894`): `[[NSBundle mainBundle]
  objectForInfoDictionaryKey:]` answers are nil-checked, but
  `+[NSDictionary dictionaryWithContentsOfFile:@"/System/Library/CoreServices/SystemVersion.plist"]`
  → `objectForKey:@"ProductVersion"` → `UTF8String` feeds `map::emplace<char const(&)[10], char*>`
  (`{"OSVersion", …}`) with **no** nil check — and machlator had no
  `+[NSDictionary dictionaryWithContentsOfFile:]` at all, so the dict was nil, the string nil and
  `std::string(nullptr)` = `strlen(NULL)`. `patches/nms/0009` implements the class method (top-level
  `<key>/<string>` pairs, XML or binary, via `plist_top_strings()` and the path map) and answers the
  standard `SystemVersion.plist` contents for that one path (no `/System` on the device; it reports
  the same 15.5 / 24F74 the rest of the runtime does). Result on the Odin 3 (`tools/nms.sh run 90`,
  dev build with `0001`–`0009`): **3120 frames at 30.1 fps** (1.47 M draws, 61 M vertices, RSS
  2.5 GiB), zero stalls, zero SIGSEGV, only 4 unimplemented selectors in 90 s, and a clean SIGTERM
  quit ("Quit asked by the player", `main() returned 0`). `0007` was correct but could never apply
  here (NMS *links* `PlayFabPartyMac.framework`; the dlsym stub is for the `dlopen`ed Unity bundle).
  Next row (7): play it from Game Mode, and look at the steady 30.1 fps and the `-[<no class> init]`
  refusal. Evidence: `mac-experiment/recon/03-boot-log.md` rows 5–7.

- 2026-12-17 (later 3): **`mac-experiment` Stage 3 started — the game renders now
  (first frames!), and the next blocker is PlayFab Party.** `patches/nms/0006`:
  `-[MTLDevice supportsFeatureSet:]` answered YES to *every* id, and The Forge's
  `mtl_initRenderer` walks the sets upwards until NO (`tbnz w0,#0` back to the call at
  `mtl_initRenderer+0x50c`) — so MainThread spun at 100 % of a core for ever (measured:
  utime +100 ticks/s while every other thread was 0.00 cores) and no frame was ever
  presented. Answering like a Mac (`set <= 10007`, macOS_GPUFamily1_v1..2_v4) ends the scan
  and the run goes on to Metal libraries, pipelines and `Present frame #840`
  (2273 draws). `0007` extends the offline PlayFab Party stub to `PlayFabPartyMac` — correct
  but not sufficient (NMS *links* the framework, so `dlsym` is never consulted); `0008`
  implements `-[NSString cString]` (The Forge's crash handler asks for it). **Open blocker**
  (recon/03 row 6): `[CRASH SIGNAL 11] addr=(nil)` ~16 s in, `std::string(nullptr)` under
  `EventTracerImpl::SetPlayFabEventCommonFields` (symbolized against the framework's 301 k
  symbols: `libc strlen` ← `string(char const*)` ← `pair<string,string>::pair<char[10],char*>`),
  i.e. Party builds `{"OSVersion", null}` because Party never came up. Next: find the null,
  or keep Party offline by replacing the linked image with host symbols (the Discord
  stub's `register_host_library_symbol` + `add_host_provided_dylib`), or a `nms` profile.
  `tools/nms.sh` now symbolizes `machlator+0x…` frames too (it passes the device's
  `machlator-dev` to `symbolize.py`). Evidence: `mac-experiment/recon/03-boot-log.md`.

- 2026-12-17 (later 2): **`mac-experiment` Stage 2 done — NMS no longer crashes or hangs;
  it now stalls before the first frame.** Five patches in `mac-experiment/patches/nms/`
  (authored as Kevin Hester), built by `tools/build-machlator.sh --install` into the
  `machlator-dev` compat tool: `0001` trace (`MACHLATOR_TRACE_SIGNALS=1`, report before
  the guest handler), `0002` objc (a registry of the runtime's own classes +
  `is_host_class()` before every `cur->methods` in all chain walks + an isa the game wrote
  over is healed from the object's header or from the isa the runtime wrote into the
  game's memory; PC regression test `tests/test_objc/objc_class_chain_test.cpp`),
  `0003` frameworks (AppKit's rule: a window on screen holds a reference —
  `makeKeyAndOrderFront:`/`orderFront:`/`orderFrontRegardless`, dropped by
  `close`/`orderOut:`/`setIsVisible:NO`), `0004` signals (2 s watchdog for a guest crash
  handler that never returns: report + `_exit(128+sig)`), `0005` (one report per signal
  number; watchdog only for SEGV/BUS/ABRT — HttpClient/PlayFab SIGILL probes otherwise
  stormed and killed the run at 0.3 s; folds into `0001`/`0004` before upstream).
  Root cause of D1, found with the new logs: The Forge's `openWindow()+0x4a4` releases the
  window right after showing it → machlator freed it (AppKit keeps visible windows alive) →
  glibc reused the memory for an allocation starting with `1.0f` → the next message read
  `0xaaaa3f800000` as the isa. D2 validated on the real hang (window fix out, trace off):
  `rc=139` + full report ending "the guest's crash handler did not return within 2 s".
  Final state: `tools/nms.sh run 45` → `rc=124`, zero SIGSEGV/deadlock/refused-class, game
  alive and waiting; **next blocker is the startup stall** — `recon/03-boot-log.md` row 5,
  Stage 3. Doc: `mac-experiment/recon/02-fault-2026-12-17.md` §"Stage 2".

- 2026-12-17 (later): **`mac-experiment` Stage 1 done — the NMS SIGSEGV is in
  Machlator's objc dispatch, not in the game.** `tools/build-machlator.sh` builds an
  *unstripped* `linux/out/machlator` from a copy of the submodule + `patches/nms/`
  (upstream's cross image; `docker build --load` matters with buildx) and installs it
  as a second compat tool **`machlator-dev`** (`0.4.53-dev+g5c4cdaf`) next to Armada's
  package. `patches/nms/0001-signals-report-a-guest-handled-fatal-signal-before-t.patch`
  (author Kevin Hester) adds opt-in `MACHLATOR_TRACE_SIGNALS=1`: a fatal signal a guest
  installed with a plain `handler(int)` gets the runtime's own crash report first
  (`crash_handler`'s body moved to `write_fault_report`/`report_fault`), then the guest
  handler runs unchanged; a finished report releases the per-thread gate (NMS's
  `HttpClient` takes an early SIGILL probe, which otherwise consumed the report).
  Result: `[CRASH SIGNAL 11] … PC machlator+0x3c6a3c = ldr x23,[x20,#8]` inside
  `std::__ndk1::__hash_table<…SelNameHash…>::find<string_view>`, inlined in
  **`mlr_objc_lookup_imp` (runtime/objc/objc_runtime.cpp:1708)**, with
  `x20 = &cur->methods = 0xaaab3f800030` → `cur = 0xaaab3f800000`, unmapped
  (SEGV_MAPERR at +8); reached from `-[WindowNotificationHelper initialize:]+0x1ec`
  (the `[mainWindow level]` send). So the class-chain walk dereferenced a class pointer
  the runtime never created: `normalize_class()` passes unknown pointers through and
  `is_valid_heap_objc_ptr()` is only a shape check. Evidence:
  `mac-experiment/recon/02-fault-2026-12-17.md`. Next (Stage 2): a registry check so the
  walk logs the foreign class and answers `unimplemented_imp()` instead of crashing,
  then fix what it names; D2 stays its own patch (guest handler deadlock watchdog).





- 2026-12-15 (later 2): **Eden Crafters traced to Mesa `hash_table_search()` - the
  wine crash is only the *secondary* failure.** With the guard installed the core
  lands on the true fault: `libgallium+0x53ae6c` = **`hash_table_search`**
  (`src/util/hash_table.c:385`), named by matching the unique 16-byte instruction
  pattern against Fedora's debuginfo for the same Mesa version (Armada's build has
  no published symbols; BuildID `4ccb520c…`). The faulting thread is Mesa's
  **threaded-context worker**: `gdrv0` comes from
  `u_threaded_context.c:6099` (`util_queue_init(&tc->queue, "gdrv", …)`) +
  `u_queue.c` `"%s%i"`. The access is `entry->present` at
  `ht->table + hash_address*entry_size + 4` with a near-NULL table - hence the
  small, varying fault address (0x13c / 0xdc / 0x25c / 0x31c). Experiments (one
  co-op action each): clearing all caches (505 MB) → same; 
  `MESA_SHADER_CACHE_DISABLE=true` with threading on → same; `GALLIUM_THREAD=0
  mesa_glthread=false` → **no crash for >9 min but a GPU stall** (0.08 cores, GPU
  at min clock) ⇒ diagnostic, not a workaround. Candidate fix: guard
  `if (unlikely(!ht->table)) return NULL;` at the top of `hash_table_search` (Mesa
  *main* has the same unguarded code) **plus** finding the caller that passes an
  uninitialised/stale table from the threaded path (needs a symbolised build:
  Armada recipe `~/armada-src/packages/mesa/` + `packages/build-local.sh`, builder
  `registry.fedoraproject.org/fedora@sha256:0c607236…`,
  `ARMADA_MARCH="-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78"`; test an
  override via `LD_LIBRARY_PATH` with a matching SONAME). Also learned: Armada OS
  is a Fedora **bootc** image built from `packages/*`. Tools added:
  `tools/wine-segv-teb-guard.py` (+ `wine-patch-build.sh`, `wine-rebuild.sh`),
  `tools/core-dump-map.py`, `probes/fex-cpu-probe/*`; write-up
  `doc/plans/eden-fex-crash.md` §15/§16.

- 2026-12-15 (later): **Eden Crafters root cause found - it is wine, not FEX.**
  `coredumpctl` (no strace/gdb on the device, but systemd-coredump is on) held a
  SIGSEGV core for every failure; all five share one crash offset,
  `files/lib/wine/aarch64-unix/ntdll.so+0x41c4c` = `segv_handler+0x12c`
  (`segv_handler` = 0x41b20..0x41f44), with `x24 = 0xc0000005` (the guest AV
  being dispatched) and `pc == lr`. The instruction before the fault is
  `bl virtual_handle_emulated_code_write` (0x66020, a *static* function upstream
  wine lacks = Armada's FEX/SMC wine patch); after it returns "not handled",
  `bl NtCurrentTeb` + `ldr x8,[x0,#936]` faults with **`x0 = 0` (NtCurrentTeb
  returned NULL) and `x18 = 0x711` (a *guest* value)** - i.e. wine's handler ran
  in an emulated arm64ec/FEX context where the platform register holds no TEB.
  Sources in the patched tree: `dlls/ntdll/unix/virtual.c:5258`
  (`virtual_handle_emulated_code_write`, takes `virtual_mutex` inside the
  handler) and `dlls/ntdll/unix/signal_arm64.c:1182` (the call site in
  `segv_handler`). That single crash explains every symptom: no `checkExit` / uncaught
  handler / shutdown hook (no Java exit API at all), 0-byte JFR `dumponexit`, no
  `hs_err`, the wrapper's "clean rc=0", the game's self-restart, and why the
  same depot + Proton on x86-64 is unaffected. New tooling:
  `probes/fex-cpu-probe/` (`CpuProbe` differential probe, `SteamProbe`
  JNI/native-boundary probe, `ExitDumpAgent` `-javaagent`, `ExitProbe`, run
  scripts) and `tools/core-dump-map.py`. Harness lessons: the guest's
  stdout/stderr never reach the caller (write files on `Z:`); `-javaagent`
  cannot load when `EdenCrafters.exe` creates the JVM (wine cannot resolve
  `instrument.dll`'s `java.dll`/`jli.dll`) but works with `jre/bin/java.exe`;
  the game tees stderr to `edencraftersErrorLogs.txt` only when that file
  pre-exists; it truncates `edencraftersLogs.txt` every session (a 1 Hz sniffer
  preserves the failure region); `JAVA_TOOL_OPTIONS` is honoured but
  `-Xlog:...:file=Z:/...` is not. Write-up: `doc/plans/eden-fex-crash.md`
  §14 (FEX exonerated for JIT semantics), §15 (+ §15.4 issue draft).

- 2026-12-15: **First Odin 3 session + Eden Crafters FEX crash capture, and
  `--fex-debug` grew teeth for Proton/arm64ec.** AYN Odin 3 (`armada@odin3`,
  Armada `20261214.f3f57ca`, kernel 7.2.6, 8 CPUs/14.9 GB, Adreno 830, Game
  Mode) now has a `nativizer` build; Eden Crafters (`2570210`, SD-card library,
  Proton `armada-proton` 11.0-20261203-6, `STEAM_COMPAT_DATA_PATH=…/compatdata/2570210`)
  reproduces its crash under the stock FEX+Proton path:
  `com.codedisaster.steamworks.SteamException: Couldn't retrieve callback method`
  at `SteamAPI.runCallbacks` (game's `libs/steamworks4j64.dll`) after the user
  clicks a few co-op-related buttons. nativizer drove the *exact* Steam launch
  chain (`armada-game-launch → steam-launch-wrapper → reaper SteamLaunch → SLR4
  `_v2-entry-point` → proton waitforexitandrun → EdenCrafters.exe`) in observation
  mode: `gamescope_focus=2570210` for 100% of samples, 30.3 fps avg, 2.11 cores,
  2.18 GB RSS, 181 samples, `child_exit=0`.
  **Platform finding that changes the tool:** Proton's ARM64 x86 emulator is
  `libarm64ecfex`/`libwow64fex` *inside* Wine and it ignores `FEX_*` env vars and
  the on-disk `share/fex-emu/Config.json`; Armada documents `FEX_APP_CONFIG` as
  the only channel it reads, and even that is not used to open `OutputLog` (no
  process held the file; `fex.log` stayed 0 bytes). So `--fex-debug` now merges
  `SilentLog`/`OutputLog` + the isolation keys into `FEX_APP_CONFIG` when present
  (restoring the launcher's copy at exit), records `fex_app_config_patched`,
  `fex_log_bytes`/`fex_log_note`, and only logs `fex.log` when the build honours
  it. `env.txt` gained `FEXGetConfig --all-emu-info`, cwd, an allowlisted
  FEX/Proton/Steam environment (never `SteamUser`/`SteamAppUser`), and the compat
  tool version + `lib*arm64ecfex.dll` SHA-256 (the FEX build a report must name).
  `finish()` now also collects `PROTON_LOG`'s `~/steam-<appid>.log`, a fresh
  `FEX_APP_CONFIG`, and `hs_err_pid*.log` from the game cwd.
  **New tool:** `tools/redact-fex-capture.py` (SteamID shapes, persona
  `name (7656…)`, `SteamUser=`/`SteamAppUser=`, e-mails, home paths; reports what
  it changed) because a raw capture contains personal data.
  Also found: Eden already runs Armada's **`compatible` FEX profile**
  (`fexProfile: compatible` in `/etc/armada/game-tweaks.json`: `Multiblock=0`,
  full vector/memcpy TSO, precise x87) and still crashes — so the failure is
  probably *not* a JIT/TSO emulation bug. 70 Rust tests, clippy clean, aarch64
  cross-built via the devcontainer image in podman (the host has no cross gcc).
  Raw captures: `artifacts/eden-fex-debug/run1/` (git-ignored).
  **Second run (same day, after the config merge):** the FEX log is real —
  `SilentLog` via `FEX_APP_CONFIG` produced **139,330** `D <tid> …` FEX lines
  in `proton.log` (8 MB extracted as `fex-from-proton.log`): 63,411 "Handled
  self-modifying code" (normal for HotSpot), **6,032 "Call-ret stack
  inbalance"**, 21 dispatched guest AVs, and a final `Passing through
  exception` for a guest AV at `rip=0x112B4ADD` reading `0x092E0000` in a
  region Wine calls "unknown module" (anonymous → JVM code cache) with bogus
  unwind metadata; the process then shut down cleanly with **no**
  `hs_err_pid*`, no new `edencraftersErrorLogs.txt` entry and no `.mdmp`.
  `tools/redact-fex-capture.py` on the publish bundle reported persona ×3,
  SteamID64 ×1 and home paths ×29 with clean residual checks. Write-up:
  `doc/plans/eden-fex-crash.md`.
  **O0 isolation fails on this build:** with `--fex-debug=jit`
  (`Multiblock=0,O0=1` merged into `FEX_APP_CONFIG`) the launcher exits after
  5.6 s and FEX logs `C000001D` (STATUS_ILLEGAL_INSTRUCTION) at guest
  `0x1400024D0` (`steam.exe+0x24D0`), then a `C0000005` in `ntdll.dll`
  (`artifacts/eden-fex-debug/run3-o0/`) — so the JIT cannot be disabled to
  bisect. (First attempt showed the same but with a duplicate `Multiblock` key;
  the merge now *replaces* existing keys — fixed + unit-tested — and the
  result was unchanged.)
  **SMC isolation matrix (new `--fex-debug=mtrack|nosmc|mprotect|nol2|nodisk|
  validate` modes):** plain = silent exit after ~178 s with the final guest AV
  `0x112B4ADD` inside an FEX SMC interval; `mtrack` = same regime (142 s);
  `nosmc` = **dies in 16.7 s** (AV at `0x9304CCF`, JVM stub region) — so SMC
  invalidation is required *and* is where the corruption happens.
  **The linked Armada commit is already installed:** `armada-os/armada@67826dd`
  adds FEX 0011 + wine 0027, and `armada-proton 11.0-20261203-6` already exports
  `BTCpu64NotifyMemoryWrite` (libarm64ecfex.dll, ntdll.dll) and
  `BTCpuNotifyMemoryWrite` (libwow64fex.dll, wow64.dll). So it is a *remaining*
  hole; patches 0012–0024 (JIT-context locking around the self-write
  notification, abandoned compile maps, breakpoints) are NOT in `-6`
  (`RELEASE.env` says `-7`). Armada's own build path is running natively on the
  Odin 3 (`git clone armada-os/armada` + `packages/build-local.sh
  armada-proton` in Valve's `steamrt4/sdk/arm64-llvm` image, 5.5 GB, ~2.6 GB of
  Proton submodules fetched, then one `make all`); output
  `packages/armada-proton/out/armada-proton/`, install by moving `-6` to
  `armada-proton-11.0-20261203-6.bak`. Write-up:
  `doc/plans/eden-fex-crash.md` (§6a/§6b/§7.1).
  **`-7` built and installed on the device; still fails.** Built
  `experimental-11.0-20261203b-armada-11.0-20261203-7` from `main` (FEX patches
  0001–0024) with Armada's own `build-local.sh` in Valve's SDK image (native
  arm64 podman; ~40 min once the tree existed), installed over `-6` (backup:
  `compatibilitytool.d/armada-proton-11.0-20261203-6.bak`); `libarm64ecfex.dll`
  9c69adce… → f700623a…. Eden fails the same way (108 s, 15 pass-throughs, last
  rip `0x111B9AC2` inside SMC interval `0x111B0000–0x111C0000`) ⇒ the 0011/0027
  fix *and* the 0012–0024 series are insufficient. Sharpest signal: **13/15
  (33/35 with `DisableL2Cache=1`) faults read the same unmapped `0x092E0000`**
  (0x20000 below the first SMC interval base `0x09300000`) from different JVM
  code sites. `nol2` dies in 78 s (no help). Added
  `tools/armada-proton-build.sh` (persistent tree at `~/armada-build/tmp`,
  `KEEP_SRC` guard) because upstream builds in the ephemeral `--rm` container.
  Issue draft for armada-os/armada is §9 of `doc/plans/eden-fex-crash.md`.
  **Upstream-FEX test (same day):** built the same Proton with FEX at FEX-Emu
  `main` `5c82a4d3` and Armada's `patches/FEX/*` skipped
  (`FEX_UPSTREAM=1`, `tools/armada-proton-build.sh`): upstream FEX does not
  export `BTCpu64NotifyMemoryWrite`, and the game **dies in 24.2 s** with an
  unhandled `c0000409` (fastfail) at `0x6ffff4f72b05` during asset load ⇒
  Armada's Java/SMC patches are load-bearing and the remaining bug sits on top
  of the full series. FEX DLLs reverted to `-7` afterwards (backup
  `~/armada-build/fex-7-backup/`). The build wrapper also had to grow
  resume-safety (idempotent remotes, patched-tree reset incl. patch-created
  files, conditional "Armada patches" commit) to work at all.
  **FEX instrumentation loop (11:15-11:20):** FEX restored to Armada's pin
  `efe2bb7c` + patches 0001–0024 in the persistent tree; `tools/fex-trace-instrument.py`
  adds `FEX_TRACE_SMC`-gated `SMC-WRITE`/`SMC-FLUSH`/`SMC-DIRTY` logs plus
  `Passing through exception fault: <> host_pc: <>`; `tools/fex-rebuild.sh`
  rebuilds only FEX (`make fex fex_unixlib`, ~1-3 min with ccache) and installs
  it into armada-proton (previous libs in `~/armada-build/fex-prev`). Pitfalls
  fixed: `bash -lc` breaks the SDK PATH, and `make` needs
  `CONTAINER=1 BASE_SOURCE_DATE_EPOCH=$(date +%s)`. First smoke run: the
  `fault 92E0000` pass-throughs already occur during startup from several JIT
  pcs, **`SMC-WRITE` is never called** (the JVM uses plain stores → mprotect
  path, so 0011/0027 is not in this path), and `SMC-FLUSH` arrives in
  mapping-sized ranges (25 MB). Instrumented DLL `04eb2f0c…` installed
  (previous `f700623a…`). Doc: `doc/plans/eden-fex-crash.md` §10.
  **FALSE LEAD RESOLVED (guest dump):** the recurring `0x92E0000` faults decode
  as `41 85 02` = `test dword ptr [r10], eax` with `r10 = 0x92E0000` — that is
  **HotSpot's safepoint polling page**, a deliberately unmapped page placed just
  below the code cache (hence `<base> - 0x20000`), and the faults are expected
  and handled by the JVM. `SMC-WRITE` never fires (plain stores → mprotect
  path), FEX's only flushes are two mapping-wide wine ones. So the FEX-side
  signals are *not* evidence of corruption; what remains is the silent clean
  exit coinciding with the game's own `Couldn't retrieve callback method`
  SteamException ⇒ FEX may well be innocent, and the decisive test is the same
  depot on x86-64 (native JVM via nativizer / Proton) with the same clicks.
  Doc §11.
  **Exit hook + native A/B attempts (11:30-11:45):** `SMC-TERM` on `ProcessTerm`
  shows the "crash" is a **deliberate `NtTerminateProcess(…, 0)` from the main
  thread** right after ordinary code patching ⇒ the game quits itself (handling
  its own `SteamException`), no emulator crash. The native ARM64 A/B could not
  be driven: the native build runs (audio, window `Eden Crafters 1920x1080
  viewable` on `:0`/`:1`) but Game Mode does not present/focus a window Steam
  did not launch, and the `:1` attempt produced no further game-log output;
  `tools/xfocus.py` (ctypes/libX11, new) can raise/activate/fullscreen it but
  the screen stayed blank ⇒ native rendering needs its own investigation first.
  Next candidates: run the game on x86-64 (any desktop) and click; or a headless
  JNI probe using the game's jar classes on x86-64 vs ARM64. Doc §12.

- 2026-12-13: **Licensing READMEs for the native-override bundles.** Added
  `README.md` to each library root under `swapper/native-overrides/`
  (`libgdx`, `lwjgl`, `steamworks4j`, `steam-stub`), summarizing the licenses
  found upstream: LibGDX/FreeType (Apache-2.0 + FTL/GPLv2), LWJGL (BSD-3) with
  GLFW (zlib), OpenAL Soft (LGPL-2.0-or-later), stb (public domain/MIT) and
  libffi (MIT), steamworks4j (MIT) with GPL-3.0-or-later nativizer additions
  and Valve's proprietary SDK `libsteam_api.so`, and the GPL-3.0-or-later
  steam-stub sources (no third-party binaries). `.gitignore` now ignores the
  binaries with `dir/*` patterns and re-includes the READMEs.

- 2026-12-13: **`vendor/steamworks4j` submodule removed — build clones on
  demand.** `steamworks4j-build/build.sh` now shallow-clones the pinned upstream
  tag into git-ignored `artifacts/steamworks4j-src/<tag>/` and verifies the
  commit (`1.10.0` → `84790ac`, `1.9.0` → `33ae54e`); the clone is reused on
  later builds and replaced if it is at the wrong commit. All three variants
  extract with `git archive`, so the FAIR/upstream/Osaris outputs are unchanged
  (validated by rebuilding FAIR 1.10.2 aarch64 → 369 exports and Osaris 1.9.0
  aarch64 → 364 exports, both rc=0); `STEAMWORKS4J_URL` /
  `STEAMWORKS4J_SRC_DIR` / `STEAMWORKS4J_COMMIT` provide overrides. The
  submodule, `.gitmodules` and `.git/modules` entry are gone.

- 2026-12-13: **Eden Crafters (`2570210`) investigated — first Windows-only Java
  target; native Linux boot proven.** The Steam-installed Windows depot (build
  `26836948`, depot `2570211`, 4.95 GB, Oracle JDK 17.0.2 Windows, custom
  `AlchemistLauncher` EXE with `-Xmx8G`, game jar `AlchemistPGjar`) turned out to
  be LibGDX **1.12.1 + LWJGL 3.3.3 + steamworks4j 1.9.0**, all patched:
  `Matrix4` gains six natives, and a custom `SteamNetworkingSockets` adds 17
  natives that are constructed on the first render frame (so even single-player
  needs them). Ran the unmodified jar as a native Linux JVM in the devcontainer:
  LWJGL3 window 2560×1440, all shaders compiled, GL 4.6 (Radeon 8060S), world
  generated, `Ready.` — with a stock `Matrix4` class shadow, a dev-only no-op
  `SteamNetworkingSocketsNative` shadow, an SDK 1.53 shim (1.64 made
  `SteamAPI_Init` inline; rebuilding 1.9.0 against 1.64 is the production fix),
  and `-Duser.country` (the game NPEs in `new Locale(user.language,
  user.country)` when it is missing). Constraints found: `SteamAPI.loadLibraries
  ("libs")` is cwd-relative → a run root (symlink farm + real `libs/`) is
  mandatory; Linux names are `libsteam_api64.so`/`libsteamworks4j64.so`; saves
  live in `~/.edencrafters` (Proton: `pfx/.../AppData/Roaming/.edencrafters`),
  logs/lock in cwd, depot untouched. Plan: `doc/plans/target-eden-crafters.md`
  (replaces the second-hand note): new `LauncherKind::NativeJvm` + run-root
  staging + class-shadow mechanism, LWJGL 3.3.3 arm64 payload, steamworks4j
  1.9.0+Osaris networking build, then on-device single-player, then co-op.
  Plan refined after review: per-target **payload bundles** (name/version/arch
  + SHA-256 manifest, staged from Maven/built artifacts) replace the ad-hoc
  per-library resolvers, so future games pin their own versions as data;
  upstream libGDX *does* publish `libgdxarm64.so` in
  `gdx-platform:natives-desktop` (verified 1.12.1/1.14.2), but its `Matrix4`
  declares only the three strided natives — the `mul/inv/det` natives are
  Osaris's patch, so the class shadow (or a source-built `libgdx` variant)
  is still required.
  **E1/E2 implemented (2026-12-13):** `swapper/src/payload.rs` (registry,
  staging, run root), `LauncherKind::NativeJvm`, `RunRoot::ShadowDir`,
  `ProfileSpec.payloads`/`steamworks4j_payload`, Windows-JRE (`jre_os`) depot
  detection, locale backfill, `NATIVIZER_PAYLOAD_DIR`; `bin/fetch-payloads.sh`
  (LWJGL 3.3.3/3.4.1, LibGDX 1.12.1, Matrix4 shadow, arm64+x64);
  `steamworks4j-build --variant upstream-1.10.0` and `--variant osaris-1.9.0`
  (364 exports incl. the 17 networking natives; SDK 1.64 shims for removed
  `SetPersonaName`/`GetAuthSessionTicket`/`RequestCurrentStats`; both
  `libsteam_api*.so` names shipped for `$ORIGIN`). Validated: Eden through
  nativizer on Intel with the real `1.9.0-osaris` x86_64 pair (window,
  `Ready.`, 27 samples, 1.07 GB RSS, depot untouched) and the ARM64 build
  under qemu (`match=true`, `decision=swap`). **Space Haven fixed:** profile
  pins `steamworks4j_payload = "1.10.0"` so the new upstream pair is staged
  automatically, and its LibGDX payload uses the registry.

- 2026-12-13: **`--fex-debug` (FEX-Emu bug capture).** New `swapper/src/fex.rs`
  plus CLI/env plumbing: forces observation (no swap), sets `FEX_SILENTLOG=0` /
  `FEX_OUTPUTLOG` / `PROTON_LOG=1` on the child only, applies the
  `jit`/`tso`/`thunks` isolation
  overrides, tees stdout/stderr, and writes
  `~/.local/state/nativizer/fex/<appid>-<epoch>/{fex.log,game-output.log,env.txt,run.log,README.txt}` (`fex/last`).
  `env.txt` records kernel/page size/`FEXGetConfig --version`/RootFS/Vulkan;
  MangoHud is suppressed unless `--fps=mangohud`; `NATIVIZER_FEX_DIR` moves the
  root. Added `--fex-test MODE`, env equivalents, `just target-fex-debug`, docs
  and tests (52 Rust tests; live local capture validated).

- 2026-12-12: **Benchmarking skill + `doc/benchmarks.md`.** New
  `.clinerules/skills/benchmarking/`: `SKILL.md` (5 min default per run, 30 s
  warm-up, native-first then legacy/FEX, same launch route for both, report
  validation, significance thresholds), `scripts/compare.py` (Markdown table of
  the significant deltas from two report JSONs; `--all` for everything) and
  `scripts/fetch-report.sh` (pull the last report from a device after a
  Steam-launched run). `just compare-reports legacy.json native.json [--all]`.
  Seeded `doc/benchmarks.md` (method + thresholds + game→device→dated-entry
  format; no A/B pair recorded yet) and linked it from the README.

- 2026-12-12: **ARM64 Steamworks is real: `steamworks4j-build/` + validated
  native Steam.** Vendored upstream as a pinned clone (tag 1.10.0, commit
  `84790ac`, shallow-cloned on demand into git-ignored `artifacts/`); `steamworks4j-build/build.sh` fetches SDK 1.64
  `linuxarm64` (CI mirror, `libsteam_api.so` SHA-256 `179bfb24…` as in recon),
  patches the two FAIR SteamUGC signatures, runs libgdx jnigen
  (gdx-jnigen 2.3.1 + javaparser) to generate the natives, links
  `fair-compat.cpp` for the 18 FAIR-only functions (all reconstructed from the
  Intel FAIR JNI's disassembly: achievement unlock time, gamepad text input,
  Steam Input action-set layers, SteamApps callback, networking debug hook, and
  the full SteamNetworkingMessages surface), and verifies **369/369**
  `Java_*` exports. Output `swapper/native-overrides/steamworks4j/1.10.2/aarch64/`.
  nativizer now auto-discovers that installed pair for a `steamworks4j=1.10.2-FAIR`
  fingerprint (`NATIVIZER_STEAMWORKS_LIB` still wins). On the Frame the
  unmodified game loads `Steam/linuxarm64/steamclient.so`, authenticates, loads
  2 Workshop items + both mods and runs natively: 1.18 cores, 2.49 GB RSS over
  50 s. Caveat: the game refuses to start if it sees a recent
  `hs_err_pid*.log` (dialog); delete those game-written logs between timeout
  runs. `probes/NetworkingProbe.java` exercises the new natives against real
  Steam: init/SteamID/build/language, debug hook enable+disable,
  `sendMessageToUser`→`OK`, `receiveMessagesOnChannel`→1 (4-byte payload),
  `closeSession`, and the message `free()` path. A two-client play test is
  still pending. Docs: `doc/plans/steamworks4j.md`,
  `steamworks4j-build/README.md`.

- 2026-12-12: **`python3` added to the devcontainer.** Installed `python3` 3.12 +
  `python3-pip` + `python3-venv` in the running container and added them to the
  `.devcontainer/Dockerfile` core-tooling `apt-get` block, so throw-away
  parsing/glue/analysis scripts can be written and run directly (no need to ask,
  no host installs). Mirrored in `environment-rules.md`, `techContext.md` and
  `doc/plans/build-and-test.md` §2.

- 2026-12-12: **First native render of the real game + a reusable `steam-stub`.**
  With the ARM64 JNI still missing, a fake Steamworks JNI now lives in
  `steam-stub/` (`build.sh`, `symbols.txt` = the 369 FAIR `Java_*` exports,
  `README.md`): every symbol is a no-op, with overrides that make startup pass
  (`nativeInit`→OK, `isSteamRunning`/`isSubscribed`→true, app/build id,
  synthetic SteamID, language/persona strings) plus an empty `libsteam_api.so`.
  nativizer gained **`--steam-stub`** (`NATIVIZER_STEAM_STUB=1`,
  `NATIVIZER_STEAM_STUB_DIR`) which stages that pair exactly like
  `NATIVIZER_STEAMWORKS_LIB` (LWJGL extraction dir + override dirs; missing
  payload → `steam-stub-missing` fallback). On the Frame the real depot then
  reaches its menu natively: `steam_stub=true`, `decision=swap`, OpenGL 4.6
  zink/Turnip, 76-thread aarch64 JVM, no FEX. Measured 182 s: 1.14 cores,
  2.10 GB RSS/PSS, CPU 64/93 °C, GPU 768 MHz, **11.5 W**. `just
  build-steam-stub` is part of `just test`. Docs: `steam-stub/README.md`,
  `doc/plans/steamframe.md` §8, `doc/user-guide.md`.

- 2026-12-12: **Verified Valve's own path is FEX, not a native JVM.** Launched the
  unmodified depot via `steam -applaunch 1169040` from ssh: Steam's
  `console_log.txt` shows `FEX-Emu/fex-compat-tool … Necesse/./jre/bin/java …
  -jar Necesse.jar`; the live guest process is `/proc/<pid>/exe =
  FEX-Emu/usr/bin/FEX` with the depot's `jre/lib/server/libjvm.so` (x86-64),
  `/tmp/lwjgl_steamos/3.4.1+2/x64/{libsteamworks4j,liblwjgl}.so` and
  `C1/C2 CompilerThre` threads; the env carries
  `STEAM_COMPAT_MACHINE_ARCHITECTURE=aarch64-linux-gnu`; the game's log says
  `CPU: Cortex-A520` + `OS arch: amd64`; old hs_err logs say
  `linux-amd64` + `uname … #FEX-2612.1 … x86_64` + an emulated `family 6` CPU
  with AVX2. So the JIT targets AMD64 and FEX translates it — nothing upstream
  already does our swap. Also wrote `doc/plans/steamworks4j.md` (the ARM64 JNI
  build plan: upstream arm64 script + 18 FAIR functions + export diff). Caveat
  found: `steam -applaunch` from ssh can leave gamescope `focus=0`, so the
  focus-gated FPS source needs a Game Mode / focused launch.

- 2026-12-12: **First real ARM64 target: Steam Frame (SteamOS, SM8650/Adreno 750).**
  `tools/odin` became **`tools/target`** (`target.sh`, `TARGET_*`, legacy `ODIN_*`
  aliases, artifacts under `artifacts/target/`) with new `provision-java`
  (pinned Temurin 17.0.21.1+2 aarch64, SHA-256 checked) and `game-run` commands,
  plus ssh `ControlMaster` (the Frame's first connection costs ~14 s) and
  explicit `SIM_*`/`GAME_*` forwarding. On-device: `nativizer 0.1.0` runs
  natively, fingerprints the real depot (`match=true`, `decision=swap`),
  `necesse-sim` passes headless and windowed (**zink/Turnip Adreno 750, Mesa
  27.0.0-devel, OpenAL 48 kHz**), and measurement reports real ARM sensors.
  Measurement gained a **gamescope stats-pipe FPS source** (`fps=`/`focus=`,
  gated on `focus == SteamAppId`, `--fps=gamescope`, auto-preferred), flat
  `/usr/lib` MangoHud discovery, hottest-of-N cpu/cpuss thermal zones, devfreq
  GPU clock, and SoC power from summed `max34417` PMIC rails. The real depot now
  gets through LWJGL with a new **LWJGL ARM64 native override**
  (`NATIVIZER_LWJGL_LIBS`, `bin/fetch-lwjgl-arm64.sh`) and fails only on the
  x86 `libsteam_api.so`/`libsteamworks4j.so`. 48 Rust tests. Plan + findings:
  `doc/plans/steamframe.md`.

- 2026-12-12: **Space Haven + LibGDX support.** Added appid `979110` (build
  `23680735`) as a verified profile with `Framework::LibGdx`; inspection detects
  LibGDX 1.12.1, Linux ARM64 LibGDX/LWJGL natives and prints
  `framework/libgdx/libgdx_version/libgdx_arm64_bundled/lwjgl_arm64_bundled`.
  Added an ARM64 native-override stage (`NATIVIZER_LIBGDX_LIBS`, bundled
  `swapper/native-overrides/libgdx/1.12.1/linux-arm64/`) that aliases
  `gdx64`/`gdx-freetype64` and optional Steamworks `*64.so`, then prepends them
  to `-cp`/`java.library.path`. `bin/run-steam-game.sh` discovers any Packr
  launcher; `run-spacehaven`/`measure-spacehaven` recipes added. Validated:
  observation 120.6 FPS/1012 MB RSS, forced host-JVM swap 120.8 FPS/718 MB,
  `decision=swap`, `framework=libgdx`; 44 Rust tests, `just test`, aarch64
  cross-build/qemu. Bundled Steamworks4j 1.10.0 is x86-only.

- 2026-12-12: **Generalized profiles + Songs of Syx demo.** Replaced the
  Necesse constants in `swapper/src/main.rs` with a `PROFILES` table
  (`Necesse`, `Songs of Syx Demo`), app-id resolution from Steam env/`--appid`,
  fat-jar/LWJGL detection, Packr `config.json` parsing, and ELF-header JRE arch
  fallback. `launch.rs` reconstructs Java argv for Packr launchers, enforces the
  profile's Java major in the runtime resolver, and refuses unverified profiles
  on aarch64 (`unverified-profile`). Added `bin/run-steam-game.sh` (generic
  install/status/run/measure for any app id) and Just recipes
  (`games`, `install-game`, `status-game`, `run-game`, `measure-game`,
  `run-syx`, `measure-syx`); `probes/inspect-necesse.sh` is generic via
  `APPID` and understands Packr/fat-jar layouts. Installed the Songs of Syx demo
  (1279600, build 21240577) and validated observation (60 FPS, 283 MB RSS,
  1.07 cores) and forced Packr swap with its Java 21 (59.8 FPS). 41 Rust tests.
  Also moved four tracked SteamDB capture HTMLs with a SteamID from
  `doc/owned/` to git-ignored `artifacts/owned/` and staged the removal
  (`doc/owned/` now ignored); the adding commit remains in history.

- 2026-12-12: **Phase 1.6 implemented — measurement & reporting.** Added
  `swapper/src/measure.rs` (std-only sampler: process-tree CPU, RSS/PSS and
  approximate `%` of physical RAM via `/proc/meminfo`, IO, `/proc/stat`, PSI,
  cpufreq, hwmon/thermal temps, RAPL/battery watts, amdgpu/msm/i915 sensors,
  MangoHud CSV and `SIM_FPS` marker feeds, text/JSON/CSV reports,
  `nativizer report`). `launch.rs` now shares one spawn/supervise path for
  observation and swap, handles SIGTERM/INT/HUP (a `timeout` still writes the
  final report), injects host-arch MangoHud (0.6.x needs
  `libMangoHud_dlsym.so:libMangoHud.so`), and reports failed swap attempts
  before the `exec` fallback. `main.rs` accepts leading measurement flags and
  `report`. `necesse-sim` prints `SIM_FPS`; the devcontainer image installs
  `mangohud`; `just test` has a headless JSON/RAM smoke assertion and new
  `measure-sim`/`measure-intel`/`measure-swapped`/`report` recipes. Validated on
  the real depot (`fps=120.9` via MangoHud, RSS 2.10 GB / PSS 2.05 GB, 1.22
  cores, 76.8 °C CPU, 38.8 W GPU, `steam=ok`) and the aarch64 qemu path. Docs:
  `doc/plans/measure.md`, `doc/user-guide.md`, `README.md`,
  `doc/plans/build-and-test.md`, `swapper/README.md`.


- 2026-12-12: **`just` + a repo `Justfile`.** `.devcontainer/Dockerfile` pins `just` **1.59.0** (`ARG JUST_VERSION`; upstream musl tarball verified against the release `SHA256SUMS`, because noble's apt `just` is 1.21) and the running container was given the same binary. The new root `Justfile` wraps the everyday loop: `just test` (PII guard, `cargo fmt --check`/`clippy`/`test`, sim `installDist` + headless `NecesseSim --no-steam --no-audio`, `shellcheck --severity=warning`), `just build-{sim,launcher,launcher-arm}`, `just run-n-intel [SECS] [game args]` (real depot, observation mode), `just run-n-swapped [SECS] [JAVA] [game args]` (forced host-JVM swap), `just run-n-arm [args]` (cross-build, then run on the device; qemu with `TARGET_LOCAL=1`). To back the last one, `tools/remote/nativizer-target.sh` gained `launcher-run [-- args]` + `remote/run-launcher.sh`, which pushes the aarch64 binary to `$TARGET_WORKDIR/nativizer/` and runs it under a timeout, collecting artifacts. Validated in the devcontainer: `just test` rc=0 (24 Rust tests), real depot observation `decision=inspect-only`/`verdict=PASS`, forced swap `verdict=PASS` on `/usr/lib/jvm/temurin-17-jdk-amd64/bin/java`, and `TARGET_LOCAL=1 just run-n-arm [env]` under qemu. Docs updated: `README.md`, `.devcontainer/README.md`, `doc/plans/build-and-test.md` (§2.1 recipes, §6.3 launcher), `tools/target/README.md`.

- 2026-12-12: **Phase 1.5 implemented.** `swapper/` gained `src/launch.rs`: `nativizer %command%` wrapper mode (`nativizer run -- <cmd>` too), the host-arch decision matrix (x86_64 = `inspect-only` by default; `NATIVIZER_FORCE_SWAP=1` swaps in a host JVM; aarch64 = ARM64 swap with pin gating), runtime resolution (`NATIVIZER_JAVA` → `~/.local/share/nativizer/runtimes/*/bin/java` (arch-checked via `release`) → system JVM), `LD_PRELOAD`/`LD_LIBRARY_PATH` sanitising, `NATIVIZER_STEAMWORKS_LIB` `.so` shadowing into the LWJGL extraction dir (with `NATIVIZER_EXTRACT_DIR`/`NATIVIZER_LWJGL_VERSION` overrides), failure-marker + early-exit supervision, `exec` fallback, and `PR_SET_PDEATHSIG` so a terminated wrapper takes the game with it. Logs: `~/.local/state/nativizer/last-run.log`, `last-fallback.log`. 24 unit tests, fmt/clippy clean, aarch64 cross-build + qemu verified. `bin/run-necesse.sh` has `--nativizer BIN`/`NATIVIZER_BIN`; `doc/user-guide.md` written. **Validated on Intel with the real depot**: observation mode `decision=inspect-only`, forced swap used `/usr/lib/jvm/temurin-17-jdk-amd64/bin/java` instead of the depot JRE and the game still reached `verdict=PASS` (`steam=ok`); sim forced-swap passed; `--crash-early` → `fallback-early-exit:139`; `--steam-init-fail` → `fallback-failure-marker:Could not load platform`; hang killed in 0.15 s; no orphaned game process after `--timeout`.

- 2026-12-12: **`doc/plans/idea.md` gained Phase 1.5 — "First Real `nativizer` — Runtime Swap Proven on an Intel Host".** It sits between the sim milestone (Phase 1) and the on-device manual launch (Phase 2) and specifies: the `nativizer %command%` wrapper contract; a behaviour matrix (x86_64 default = fingerprint + observation + `exec` original, no swap; `NATIVIZER_FORCE_SWAP=1` = same-arch host JVM swap and optional Steamworks `.so` shadowing as a mechanism proof; aarch64 = ARM64 bundle swap); the swap mechanics that must become real (child command from fingerprint, runtime jars ahead of depot jars, pre-populated extraction or non-overwritten loader, env sanitisation, supervised fallback); developer-only env flags (`NATIVIZER_FORCE_SWAP`, optional `NATIVIZER_JAVA`/`NATIVIZER_STEAMWORKS_LIB`, `NATIVIZER_NO_FALLBACK`); test order (sim first, real depot as acceptance); `doc/user-guide.md` as a phase deliverable; and exit criteria (no-swap pass-through, forced swap on host JVM, fast logged fallback, depot byte-identical, portable `aarch64` cross-build). Phase 2/3 wording and the workspace layout were adjusted to hand off from it. Nothing implemented yet — the doc names the intended behaviour and flags only.

- 2026-12-12: **`bin/run-necesse.sh`** — the Intel ground truth. Installs the real depot through the running Steam client (`steam steam://install/1169040`, polling `StateFlags` and byte counts) and launches the depot's own JVM with the Target Spec environment (`SteamAppId`/`SteamGameId`/`SteamClientLaunch`/`SteamOverlayGameId`, `MESA_SHADER_CACHE_DIR`) and its 9 JVM flags. The verdict keys off the game's `Started client ... with authentication` line, not the exit code: a quit, a `--timeout` stop and Steam's `pipes.cpp` teardown assert on an abrupt window close all count as pass. Also `--status`, `--dry-run`, `--install-only`, `--no-install`, `--datadir`, `--via-steam`, `-- <game args>`. Validated in the devcontainer: build 27112537, Radeon 8060S / Mesa 25.2.8 / GL 4.6, LWJGL 3.4.1+2, `Natives path: INTERNAL`, 2 Workshop mods loaded, music playing, 90 s soak → `verdict=PASS`. Note: with an unhealthy Steam client a directly spawned game dies ~2 s after `Started client` with `pipes.cpp Fatal assert` (client dropped the IPC pipe); after the human fixed the container's Steam client it stays up.
- 2026-12-12: **PII purge.** A Steam account ID (and its SteamID64, plus the Steam login name) had been written into session notes and recon captures and pushed. All 7 spots now use `<redacted>`/prose without identity; added `.clinerules/privacy-rules.md` and the `tools/check-no-pii.sh` guard (regex-based — the literal IDs are deliberately not in the repo, they would be re-published). Local history was rewritten with `git filter-branch --tree-filter` over `refs/heads/main` + the Cline checkpoint refs, so every commit from `phase 0 recon` onward has a **new SHA** (`089141c` → `d2a453c`, `86f0217` → `1194827`, `061ef5b` → `108d49e`, purge commit `d95c83b` → `85d6fd6`); `ede9bcd`/`04d80f1`/`d8e4ff3` predate the leak and are unchanged. Pre-purge backup bundle: `artifacts/pre-pii-purge-20261212.bundle` (git-ignored, contains the IDs — delete once verified). Force-pushed to `origin/main` the same day (`86f0217` → `39bc8ce`); the old objects were then pruned locally.
- 2026-12-12: `ede9bcd initial plan` committed `doc/plans/idea.md` (178 lines) by Kevin Hester.
- 2026-12-12: `04d80f1 add bank` committed the initial memory bank.
- 2026-12-12: Added `.clinerules/environment-rules.md` — **host package installs are forbidden**; all deb/apt toolchain work (JDK, clang, aarch64 cross-gcc) goes through a container. *(Historical: initially the `ubuntu-dev2` distrobox; since the devcontainer landed, that is `.devcontainer/` — see the 2026-12-12 deprecation entry below.)*
- 2026-12-12: **Phase 0 complete.** Wrote/validated `probes/inspect-necesse.sh`; captured the live Steam launch command, env, dependency matrix, native loading and Steam-init failure behaviour; wrote `doc/plans/target-spec-necesse.md`; checked in raw hashes/symbols/ELF metadata under `doc/plans/recon/`. Changes uncommitted.
- 2026-12-12: Installed OpenJDK 17 JDK (17.0.21.1) for `javac`/`javap` *(historical: done inside the now-retired `ubuntu-dev2` distrobox; the devcontainer image now ships Temurin 17)*.
- 2026-12-12: Reconciled `doc/plans/idea.md` with Phase 0: corrected versions (Temurin 17.0.21.1+2, LWJGL 3.4.1, steamworks4j 1.10.2-FAIR), removed the offline-start assumption, fixed `-datadir`/native-loader/watchdog details, and added a post-recon feasibility assessment with kill/continue criteria.
- 2026-12-12: **Steamworks ARM64 recon.** Valve's SDK 1.63 (2025-11-19) added `linuxarm64`/`androidarm64`; SDK 1.64 (2026-03-11) has exact interface parity with Necesse's x86 lib; SDK 1.65 (2026-07-24) adds Steam Frame/Machine/Deck APIs. Armada ships ARM64 Steam + `sdkarm64` symlink. Recorded in `doc/plans/steamworks-arm64-recon.md` (+ raw metadata in `doc/plans/recon/steamworks-sdk-linuxarm64.txt`); updated idea/target spec. This demotes the stub/proxy to fallback; the official SDK 1.64 ARM64 library is the primary v0.1 path.
- 2026-12-12: **Renamed the project to `nativizer`** (the `armada-native-swap` working name is retired across docs, memory bank and `probes/inspect-necesse.sh`). Added `README.md` and a GPL-3.0 `LICENSE` at the repo root. Armada's own integration path `/etc/armada/native-swap.json` keeps its name.
- 2026-12-12: **`probes/necesse-sim` landed** (renamed from `necesse-probe`): committed Gradle wrapper 8.14.3, `build.gradle` pinned to LWJGL 3.4.1 (x64 + arm64 natives) and the FAIR jar (auto-detected from the game, `libs/`, `-PnecesseDir` or `NECESSE_DIR`), Java sources under `nativizer.sim` (`NecesseSim`, `Options`, `SimLog`, `Result`, `EnvReport`, `NativeReport`, `RenderTest`, `GamepadTest`, `AudioTest`, `SteamTest`), README + `libs/README.md`, `.gitignore`.
- 2026-12-12: **Sim validated on Intel**: full run passes (GL 4.6 compat, OpenAL 48 kHz, 10 joysticks visible), classpath resource precedence is reported per jar, and `extraction` confirms all natives come from `/tmp/lwjgl_<user>/3.4.1+2/x64/`. Real Steamworks init verified (`--steam-optional`, SteamID/AppBuildId/51 achievements/2 UGC).
- 2026-12-12: **`tools/target` harness added**: `target.sh` + `remote/facts.sh` + `remote/run-sim.sh`; artifacts under `artifacts/target/`; `TARGET_LOCAL=1` swaps ssh for a local run *(originally `ubuntu-dev2`; now the devcontainer — `ODIN_BOX` removed)*. Verified locally: `check`, `deploy-run`, `run` and a `--steam-init-fail` hang correctly collected as exit 124.
- 2026-12-12: **`swapper/` Rust skeleton**: std-only CLI (`version`, `env`, `fingerprint`) with `.acf`/`vdf`/`jre/release`/zip-central-directory parsers and 7 unit tests; `cargo fmt`/`clippy` clean; `fingerprint` returns `match=true`, `decision=swap` on the installed depot.
- 2026-12-12: **ARM64 cross-build validated**: `aarch64-unknown-linux-gnu` target + `gcc-aarch64-linux-gnu` + `qemu-user-static` *(originally installed in `ubuntu-dev2`; now part of the devcontainer image)*; `cargo build --release --target aarch64-unknown-linux-gnu` → 325 KB stripped binary; runs under `qemu-aarch64-static -L /usr/aarch64-linux-gnu` and fingerprints the depot correctly.
- 2026-12-12: **`doc/plans/build-and-test.md`** written: toolchain, sim build/run, Rust cross-build + qemu, SSH setup, target.sh commands, on-device checklist, troubleshooting, off-device limits.
- 2026-12-12: **Devcontainer rewritten** from the cloned template (`.devcontainer/`): Temurin 17.0.21.1+2, Rust 1.96 (clippy/rustfmt/rust-analyzer + `aarch64-unknown-linux-gnu`), `gcc/g++/binutils-aarch64-linux-gnu`, `qemu-user-static`, `rsync`/`ssh`/`jq`/`shellcheck`, and X11/GL/ALSA/Pulse/Wayland client libs; removed astropy/Siril/Chrome/Homebrew/flatpak/Jekyll/Python and the `just` feature. Image built with podman and validated in-container: `cargo test` (7/7), cross-build + qemu run, `./gradlew installDist` against the real FAIR jar, and `necesse-sim` headless + window/GL/OpenAL (llvmpipe, 48 kHz) runs. Found that the documented "upstream steamworks4j 1.10.0" fallback in `build.gradle` does **not** compile (`SteamApps(null)`, no-arg `getNumSubscribedItems()` are FAIR-only).
- 2026-12-12: `devcontainer up` validated the config/features/mounts; `devcontainer-lock.json` trimmed to git + github-cli.
- 2026-12-12: Gradle wrapper bumped to **9.7.1** (`d2a453c`, along with the Cline extension in the devcontainer). The wrapper is self-contained; the 8.14.3 mentions elsewhere are historical.
- 2026-12-12: **The devcontainer is now the dev environment; distrobox is deprecated.** `environment-rules.md` was rewritten around `.devcontainer/` (Temurin 17, Gradle 9.7.1 wrapper, Rust 1.96 + aarch64 target, cross binutils, qemu, ssh/rsync/jq, GL/X11/audio libs; `REMOTE_CONTAINERS=true` marks a container shell), with an explicit "Distrobox is deprecated" section and a note to *ask the human* if Intel-side Steam should be added to the image *(superseded later the same day: Steam is installed on demand, see below)*. `tools/remote/nativizer-target.sh` no longer shells out to `distrobox`: `build` and `TARGET_LOCAL=1` run directly in the current container (`ODIN_BOX`-era helper removed), and `remote/{facts,run-sim}.sh`, the READMEs, `doc/plans/build-and-test.md`, `swapper/.cargo/config.toml`, `probes/SteamInitProbe.java` and the memory bank were updated to match.
- 2026-12-12: **Steamworks validated in the devcontainer.** With Steam installed on demand (`bin/install-steam.sh`) and logged in, `necesse-sim --steam-optional` and a full-stack `--steam` run both pass: `restartAppIfNecessary=false`, `initEx=OK`, `init=true`, `AppBuildId=27112537`, 51 achievements, 2 UGC items (account identifiers deliberately not recorded). The JNI loaded `/home/vscode/.steam/debian-installation/linux64/steamclient.so`; window/GL (Radeon 8060S, Mesa 25.2.8, GL 4.6, 60 fps), OpenAL 48 kHz and 10 gamepads also pass in the same run.

## Next Steps (ordered)

1. **Eden Crafters (Windows-only Java):** E1 (launcher/payload registry/run
   root) and E2 (ARM64 LWJGL/LibGDX/Matrix4/steamworks4j payloads) are done. On
   the Odin 3 the stock FEX+Proton path reproduces the reported crash
   (`SteamException: Couldn't retrieve callback method` from the depot's
   `libs/steamworks4j64.dll` in `SteamAPI_runCallbacks`), and `--fex-debug` now
   captures that path properly (see the 2026-12-15 entry). Root cause is now known (latest 2026-12-15 entry): **wine's host
   `ntdll.so` `segv_handler` segfaults while dispatching a guest exception**, in
   Armada's FEX/SMC wine patch path. A candidate fix is now crafted, built and **tested** (§16):
   `tools/wine-segv-teb-guard.py` + `tools/wine-patch-build.sh` install a wine
   ntdll that, when `NtCurrentTeb()` is NULL, writes one raw line and re-raises
   instead of double-faulting. It fires on the real event (message in the run
   log, core now at the *true* fault - `pc` in FEX's 39 MB JIT mapping on a
   thread wine has no TEB for) but is **diagnostic, not a cure** (the process
   still dies; wine cannot deliver a Windows exception to a TEB-less thread).
   Next: file §15.4; run once with `FEX_TRACE_SMC=1` to name the guest fault
   (`Passing through exception fault: ... guest_rip: ...`) and choose between
   the two cures (chain to the emulator vs. lazily create a TEB); then E3
   (native single-player, save bridge, measurement) and E4's two-client test. See
   `doc/plans/target-eden-crafters.md`.
2. Keep the Intel baseline green: run `bin/run-necesse.sh --timeout 90` (or
   `just measure-intel 90`) after any launch/jar/Steamworks change,
   `just measure-syx 20 5` for the second LWJGL target, and
   `just measure-spacehaven 20 5` for LibGDX (`doc/plans/build-and-test.md` §4).
3. **Run the first native-vs-FEX A/B** with the `benchmarking` skill: launch
   both modes through Steam (`nativizer --measure [--observe] %command%`) from
   Game Mode so gamescope attributes FPS, then record the pair in
   `doc/benchmarks.md`. Repeat for the Syx demo once a Java 21 ARM runtime
   exists.
4. Two-client Steam P2P play test on ARM64 (host/join with two devices) — the
   last validation gap for the reconstructed `SteamNetworkingMessages`.
5. Add a Java 21 ARM runtime for the Syx profile and check whether the demo's
   bundled Steamworks JNI initializes on ARM (shadow the ARM64 pair if so).
6. Add CI for the off-device parts (Rust tests, sim build, fingerprint against
   a `mock-depot/`); the devcontainer is in place for it.
7. Add the Eden high-level facts to the `.clinerules` tables when E1 lands:
   new launcher kind, run-root paths (`~/.local/share/nativizer/run/<appid>/`),
   `steam_lib_names`, and the `~/.edencrafters` save bridge source.
8. **Len's Island Track L1 + Phase 2 + Track L2 are complete** (`doc/plans/lens-optim.md`): combined 1080p boot screen **16.25 → 24.86 FPS (+53.0%)** (`60.85 → 40.09 ms/f`), zero regression on Stray (`35.03 FPS`) / Valheim / Enshrouded. Local Machlator patches on upstream `898ebef` (0.5.47) are now 7: `patches/common/optimize/0001`–`0005`, `patches/jvm/fixes/0001`–`0002` (`common/fixes/0017` is upstream via PR #106; clean 132/132 build installed on `odin3` as `machlator-dev 0.5.47-dev+g898ebef`). **`optimize/0004`–`0005` are pushed for upstream as `geeksville/Machlator:pr-lens-l2` (`19431dd`/`6de3ff1`; open PR at https://github.com/geeksville/Machlator/pull/new/pr-lens-l2; writeup `doc/reports/pr-lens-l2.md`).** Next for Len's Island: Track L5 (game shadow/res settings), `optimize/0003` upstreaming, or Armada `a8xx-hybrid-autotune` PR.

## Active Decisions & Open Questions

| Topic | Status / notes |
| --- | --- |
| Implementation language: Rust vs. Go | **Leaning Rust** — proposal allows either; the devcontainer already has Rust 1.96 with `cargo`/`clippy`/`rustfmt`, Go is not installed. Not formally decided. |
| Product/binary naming | **Resolved: `nativizer`.** The `armada-native-swap` working name is retired; XDG paths are `~/.config/nativizer/`, `~/.local/share/nativizer/runtimes/`, `~/.local/state/nativizer/`. Armada's own system registry stays `/etc/armada/native-swap.json`. |
| Dev environment | **Resolved: the repo devcontainer.** `.devcontainer/` is the only dev environment; the `ubuntu-dev2` distrobox is retired (see `environment-rules.md`). `REMOTE_CONTAINERS=true` + `/workspaces/nativizer` identify a container shell. |
| Steam on Intel | **Resolved: on demand, not baked in.** `bin/install-steam.sh` installs `steam-installer` (i386 arch + 32-bit libs) and links `steam`; `bin/` is on `PATH`. Login is interactive (Steam Guard) and the client self-updates into the container home, so `.devcontainer/Dockerfile` stays Steam-free. |
| Probe build tooling | **Resolved.** Committed Gradle wrapper **9.7.1** (`probes/necesse-sim/gradlew`); Temurin 17 in the devcontainer; output to `build/install/necesse-sim/`. `./gradlew printSteamworksJar` reports which FAIR jar was resolved. |
| Pinned target versions | **Temurin 17.0.21.1+2 aarch64**, **LWJGL 3.4.1** (`lwjgl`, `glfw`, `opengl`, `openal`, `stb`), **steamworks4j 1.10.2-FAIR**, **Steamworks SDK 1.64 ARM64 `libsteam_api.so`**. Captured in `doc/plans/target-spec-necesse.md`; do not substitute "latest". |
| Steamworks ARM64 availability | **Solved for ARM64 Steam clients.** SDK 1.63+ ships `linuxarm64`; SDK 1.64 (SHA `179bfb24…`, BuildID `08cecd5b…`) has exact interface parity with the game's x86 lib and exports all 14 JNI imports. Armada ships ARM64 Steam (`sdkarm64 -> linuxarm64`). |
| Steamworks ARM64 pair (built) | **`steamworks4j-build/`**: pinned upstream clone (tag 1.10.0, `84790ac`, fetched into `artifacts/`) + SDK 1.64 pair, `fair-compat.cpp` for the 18 FAIR natives (all implemented, behavior reconstructed from the Intel FAIR JNI), 369/369 export check. Installed under `native-overrides/steamworks4j/1.10.2/<arch>` and auto-discovered by fingerprint. Single-player/stats/achievements/Workshop validated on the Frame; networking passes a loopback probe, two-client play test pending. |
| Steamworks failure mode | **No offline start / no `--nosteam`.** `SteamAPI.init()` false → `NoticeJFrame`, `Could not load platform`, NPE on dispose, process hangs. On ARM64 Steam use the official SDK 1.64 lib and verify init; keep the stub/proxy only for x86-only Steam fallback. |
| GLFW/window backend | Depot `libglfw.so` is X11-only (live maps show libX11/libGLX, no libwayland). Plan XWayland for v0.1; Wayland-native build only if Game Mode scanout requires it. |
| ARM64 cross-compilation strategy | **Resolved.** `aarch64-unknown-linux-gnu` target + `aarch64-linux-gnu-gcc` from the devcontainer image; linker pinned in `swapper/.cargo/config.toml`; smoke test via `qemu-aarch64-static -L /usr/aarch64-linux-gnu`; real validation on-device. `cross`/zig not needed. |
| Measurement scope | **Implemented (Phase 1.6).** Default-on for supervised launches; observation supervises+measures unless `--no-measure`; `--ignore-start` default 10 s; `--json` keeps stdout machine-readable (child stdout → stderr). |
| FPS source | **gamescope stats pipe first** (`$XDG_RUNTIME_DIR/gamescope-stats/stats.pipe`, `fps=`/`focus=`, gated on `focus == SteamAppId`), then MangoHud CSV (flat `/usr/lib` discovery for SteamOS/Arch), then markers, then `null`. `mangoapp`'s queue is not readable; the pipe is passive. |
| Game RAM | **RSS summed over the process tree + PSS of the largest member**, and `game_ram_pct = RSS / MemTotal` (`/proc/meminfo`); no root. |
| Power basis | Battery while discharging → summed PMIC rails (`max34417`/INA2xx `power1_input`, µW) or RAPL package + GPU → GPU-only, recorded in the report; RAPL `energy_uj` is root-only on the dev host and absent on ARM. |
| ARM64 runtime provisioning | **`target.sh provision-java`** downloads the pinned Temurin JRE (release + SHA-256 in the script) into `~/.local/share/nativizer/runtimes/temurin-17.0.21.1+2-aarch64/`, which `resolve_runtime` already prefers. Handhelds ship no JVM. |
| LWJGL natives on ARM | **Staged like LibGDX:** when `lwjgl_arm64_bundled=false`, nativizer copies `native-overrides/lwjgl/<ver>/linux-arm64` (or `NATIVIZER_LWJGL_LIBS`) into `native-overrides/lwjgl/<ver>/aarch64` and injects `-Dorg.lwjgl.librarypath`/`java.library.path`; missing payload → `lwjgl-natives-missing` fallback. `bin/fetch-lwjgl-arm64.sh` fetches from Maven (git-ignored). |
| Fake Steamworks for dev runs | **`steam-stub/` + `--steam-stub`**: a no-op `libsteamworks4j.so` exporting all 369 FAIR symbols (startup overrides only) plus an empty `libsteam_api.so`, staged like `NATIVIZER_STEAMWORKS_LIB`. Built per arch into `swapper/native-overrides/steam-stub/<arch>` (git-ignored), installed under the XDG data dir. No achievements/Workshop/multiplayer; `NATIVIZER_STEAMWORKS_LIB` wins when both are set. |
| SSH to the Frame | **ControlMaster by default** (`~/.ssh/control-%r@%h:%p`, `ControlPersist=120`): the first connection costs ~14 s, later ones milliseconds. Remote scripts receive `SIM_*`/`GAME_*` explicitly. |
| Observation mode now spawns | Needed for measurement/signals; exit code mirrored, `--no-measure` restores pure `exec`. |
| Game profiles | **Inspection-driven `PROFILES` table** (Necesse, Songs of Syx Demo, Space Haven); match on buildid/jar/main class/LWJGL/steamworks4j/framework + required Java major. Unknown Java apps are fingerprinted/measured but `verified=false`. |
| LibGDX natives | **Space Haven bundles matching LibGDX 1.12.1 Linux ARM64 libs; the profile aliases them to `gdx64`/`gdx-freetype64` via a staged classpath dir.** Other LibGDX games use `NATIVIZER_LIBGDX_LIBS`/the data cache. |
| Launcher kinds | `java -jar/cp` (Necesse) and native **Packr** (`config.json` → `mainClass`/`classPath`/`vmArgs`, e.g. Songs of Syx). Observation runs the original launcher; swap reconstructs the Java command. |
| Unknown apps on ARM | Refused by default (`unverified-profile`); `NATIVIZER_FORCE_SWAP=1` is the developer escape hatch. A game update for a verified profile falls back on pin mismatch. |
| Songs of Syx demo | appid 1279600, build 21240577, Java 21, fat jar with arm64 LWJGL natives, Packr launcher; bundled Steamworks entries need on-ARM verification. |
| Rust linking model (glibc vs. musl static) | Proposal wants a "single static ARM64 binary"; musl avoids glibc version coupling on Armada OS. Unvalidated. |
| Steamworks scope for v0.1 | **Official ARM64 SDK first** on Armada/Steam Frame-style clients; rebuild the FAIR JNI and ship it with SDK 1.64 `libsteam_api.so`. Stub/proxy is fallback for x86-only Steam and fault injection, not the primary v0.1 goal. Startup still must not NPE (no offline mode). |
| Manifest schema | Must align with `/etc/armada/game-tweaks.json`; schema not yet drafted. |
| Where the probe test matrix runs | On-device Game Mode is required for scanout/Steamworks truth; CI can only cover fingerprinter/fallback with `mock-depot/`. |

## Important Patterns & Preferences

- **Plans live in `doc/plans/`**; memory bank lives in `.clinerules/`. Keep design docs and agent memory separate but cross-referenced.
- **Ad-hoc disassembly happens in the devcontainer (updated 2026-12-22).** The user confirmed we are again developing from the devcontainer (`REMOTE_CONTAINERS=true`, Ubuntu 24.04, passwordless `sudo`); the 2026-12-21 `ubuntu-dev2` distrobox exception is superseded. Do analysis/RE here (`gdb`, `objdump`, `python3` are installed) and install extra Ubuntu dev tools with `sudo apt-get install -y …` in this running container — no distrobox, no host installs. See `.clinerules/environment-rules.md`.
- **Throwaway tools are committed, not left in `/tmp`.** A script written for one investigation goes to
  `tools/scratch/` (with a header comment naming the evidence it answered) and is committed with the work
  that used it; `tools/scratch/README.md` indexes them by area. Binaries, cores, logs and run output stay in
  the git-ignored `artifacts/`; real tooling stays in `tools/` or `mac-experiment/tools/`.
- **Reverse-engineering playbook**: `.clinerules/skills/reverse-engineering/SKILL.md`
  (workflow, verified JNIEnv call-table offsets, pitfalls, checklist,
  `scripts/disas.sh`). Use it whenever a private/vendor native has to be
  reimplemented or a stub made faithful; `probes/NetworkingProbe.java` is the
  reference "targeted probe" pattern.
- **Benchmarks are recorded, not remembered**: `.clinerules/skills/benchmarking/`
  defines the three comparison classes — A: interactive Steam game
  (`nativizer` swap vs FEX, `compare.py`), B: headless CLI compute
  (`armor/benchmarks/`: CoreMark/Dhrystone/zstd/primesieve/STREAM/c-ray, FEX vs
  Armor vs native), C: Factorio headless simulation (`tools/factorio_bench.py`:
  FEX / Armor `proven|game` / Machlator / native ARM64, factoriobench map +
  checksum) — plus PMU interpretation rules (do not rank by `itlb_walk`/
  `l1i_refill`; use `stall_frontend`, `br_*`, cycles/instr) and
  `doc/benchmarks.md` is the single record (benchmark → device → dated entry).
  Use `just compare-reports` for Class A tables; only deltas above the skill's
  thresholds count.
- **Armor translator work is a skill**: `.clinerules/skills/armor-translator/`
  covers the `armor/` submodule branches, devcontainer builds (`tools/armor-build.sh`
  vs `armor/tools/build-armor-dll.sh --standalone`), `armor-linux` rootfs/guest
  tests, the Proton prefix registry/DLL swap (`HKLM\Software\Microsoft\Wow64\` keys
  `amd64`/`x86`, `proton runinprefix`, `/proc/<pid>/maps`), the `ARMOR_*`
  knobs/telemetry and the measured optimization lessons (`armor-optim.md`).
  Plans/results: `doc/plans/armor*.md`, `doc/reports/odin3-armor-factorio.md`.
- **System-library work on the target is a skill**: `.clinerules/skills/target-container-build/`
  covers building/patching/sanitising a driver or runtime library in a **Fedora
  podman container on the device** (the target has no compiler and no gdb, `/usr` is
  immutable) against a persistent `$HOME` tree, loading it with
  `LD_LIBRARY_PATH`/`LIBGL_DRIVERS_PATH` instead of installing it, keeping logs off
  `/tmp` (RAM-backed tmpfs), the `pkill -f` self-match trap, and reclaiming the big
  trees/cores/images afterwards. It also documents the `systemd-run --user` pattern
  for long device runs, the Armada package/PR workflow (`armada/AGENTS.md`,
  `packages/build-local.sh`, `PATCHES.md`) and device backup/restore via
  `tools/odin3-backup/`. Reference tools: `tools/mesa-sym-build.sh`,
  `tools/mesa-instrument-*.py`, `tools/armada-proton-build.sh`; worked example
  `doc/plans/eden-fex-crash.md`.
- **macOS arm64 games on ARM64 Linux (Machlator) is a skill**: `.clinerules/skills/mac-on-arm-linux/`
  captures the full workflow for bringing up and debugging macOS arm64 titles under
  Machlator (`mac-experiment/`): pristine submodule + numbered patch series, fast
  incremental cross-builds vs. full `build-machlator.sh --install`, side-by-side
  `machlator-dev` compat tool, off-Steam triage (`VELA=off`), signal tracing /
  symbolizing / Mach-O `capstone` disassembly, staged black-screen bisection
  (`Flash probe`, control game, `machlator_probe`/`rtdump`/`texdump`/`skip_passes`,
  `AIR->SPIR-V` cache bumps, magenta clear + no-blend, IR3 push-constant map +
  `read_indirect_draw_args`, Metal reflection traps), and pitfalls (`getenv("")`,
  ObjC array ownership, `pkill -f`).
- **Always refresh the Machlator submodule from upstream before any test/build/patch work**
  (`git -C mac-experiment/machlator fetch upstream && git -C mac-experiment/machlator checkout
  upstream-main && git -C mac-experiment/machlator merge --ff-only upstream/main`), then rebuild/
  reinstall `machlator-dev` (`mac-experiment/tools/build-machlator.sh --install`) and commit the
  updated gitlink in the superproject — the 'base' for our changes must stay reasonably current
  wrt upstream. Current base (2026-12-24, refreshed to `8db20c3` / 0.5.93): `8db20c3` (patches
  `common/fixes/0001`–`0006` = PR #155, `common/optimize/0001`–`0003`, `jvm/fixes/0001`;
  `kShaderCacheVersion` `73 → 74`; `machlator-dev 0.5.93-dev+g8db20c3+fixes`). Recorded in
  `.clinerules/skills/mac-on-arm-linux/SKILL.md` §1 and `mac-experiment/README.md` ground rules.
- **Armada OS PR work lives in the `armada/` submodule** (`origin` =
  `https://github.com/geeksville/armada.git` fork, `upstream` =
  `https://github.com/armada-os/armada.git`). Push work-in-progress/PR branches to
  `origin` (`geeksville/armada`) and open PRs against `armada-os/armada:main`; the
  old `/tmp/pr-work/armada` scratch tree is retired. Armada's `AGENTS.md` still
  applies (human commits/pushes unless explicitly requested; patch files are
  `git format-patch` output with `From: Kevin Hester <kevinh@geeksville.com>`;
  ASCII-only comments/docs; update `PATCHES.md` per patch).
- **`just` is the task runner** (`Justfile` at the repo root; `just --list`). `just test` is the pre-commit gate; `just run-n-intel`/`run-n-swapped` drive the real depot on Intel; the target recipes are `target-check`, `target-java`, `target-sim`, `target-launcher`, `target-game` (plus `run-n-arm` as the old name), all backed by `tools/remote/nativizer-target.sh` against `TARGET_HOST` (default `frame`), with `TARGET_LOCAL=1` for qemu in this container. Keep the recipes thin and the real logic in `bin/`, `tools/target/` and `swapper/`.
- **Every new library root under `swapper/native-overrides/` gets a licensing
  `README.md`** (`libgdx`, `lwjgl`, `steamworks4j`, `steam-stub` are the
  reference examples). It must cover: what the directory contains and whether
  the binaries are committed or git-ignored; a component/version/license/
  copyright table (including statically linked third-party code such as
  FreeType, libffi, stb); redistribution obligations (notice retention, LGPL
  source offer, proprietary SDK limits); and the upstream license sources. If
  the binaries are git-ignored, keep the README tracked with a `dir/*` +
  `!dir/README.md` ignore pair. Do not add a payload directory without one.
- **Reproducer-first**: every risky subsystem (JNI, scanout, input, audio, saves, watchdog) must be proven in `necesse-sim` before touching real Necesse.
- **Non-destructive by construction**: no writes into `steamapps/common/*`; runtime artifacts go to `~/.local/share/nativizer/runtimes/`, state/logs to `~/.local/state/nativizer/`, user config to `~/.config/nativizer/`.
- **Fallback is a feature**, not an error path — it must be deterministic, fast, and logged.
- **Never install packages on the host** (Bazzite 45/rpm-ostree; no rpm/deb installs). Work in the devcontainer: add durable tooling to `.devcontainer/Dockerfile` and rebuild, or (user-approved 2026-12-22) `sudo apt-get install -y …` a local Ubuntu dev tool directly in the running container when you just need it for an investigation. `distrobox` (`ubuntu-dev2`) is retired; full rule in `environment-rules.md`. Steam is the exception to "bake it in": install it with `bin/install-steam.sh` when needed (interactive login), not in the Dockerfile.
- **Never commit PII.** Steam account IDs, SteamID64/SteamID3 forms, login names, host paths and emails stay out of commits; redact at capture time and keep the evidence (appid, depot, buildid, achievements, `init=true`). Game *content* IDs are not PII. `tools/check-no-pii.sh` guards staged/worktree/history; full rule in `privacy-rules.md`.
- **Version pinning everywhere** (JDK, LWJGL, steamworks4j) — no "latest" resolution.
- Single `main` branch; commit messages are short lowercase summaries (e.g. `initial plan`).

## Learnings / Insights

- **Steam Frame is an SM8650 SteamOS device** (`7.2.0-g72c2485b7cd2`), 8 CPUs,
  15.3 GB RAM, Adreno 750 via **zink/Turnip (Mesa 27.0.0-devel)**, gamescope
  `--backend openvr --mangoapp`, Xwayland `:0`/`:1`, ARM64 Steam with
  `sdkarm64`, no system JVM, no `binfmt_misc` handler (the depot's x86 `jre`
  cannot be exec'd from ssh).
- **gamescope publishes its own stats**: `$XDG_RUNTIME_DIR/gamescope-stats/`
  is a symlink to `gamescope.<rand>/`; `stats.pipe` yields `fps=` and
  `focus=<appid>` about once a second. It is a FIFO, so open with `O_NONBLOCK`.
  For non-Steam windows `focus=0` and `fps` is the compositor rate — gate on
  `focus == SteamAppId` when you can. A game started with `steam -applaunch`
  from ssh also showed `focus=0` (window never took focus), so measure the A/B
  from a Game Mode launch.
- **Valve's unmodified Necesse path is FEX, confirmed live:** the guest process
  is `/proc/<pid>/exe = FEX-Emu/usr/bin/FEX` with the depot's x86
  `libjvm.so` + `liblwjgl.so`/`libsteamworks4j.so` from the `x64` extraction
  dir, `C1/C2 CompilerThre` running, `STEAM_COMPAT_MACHINE_ARCHITECTURE=
  aarch64-linux-gnu`, and the game log reporting `CPU: Cortex-A520` with
  `OS arch: amd64`. The JIT emits AMD64; FEX translates it. (Depot `hs_err`
  logs corroborate with `linux-amd64`, `#FEX-2612.1`, emulated `family 6`+AVX2.)
  The launch chain is `reaper → fex-compat-tool → srt-bwrap/pressure-vessel
  (soldier) → FEXServer → FEX`.
- **SteamOS/Arch MangoHud lives flat in `/usr/lib`** (`libMangoHud_shim.so`),
  not `.../mangohud/`; discovery now includes both.
- **ARM sensors need aggregation**: 19 `cpu*_thermal`/`cpuss*` hwmon entries
  (report the hottest), `gpuss-0..4` zones for the GPU, **no**
  `kgsl`/`gpu_busy_percent` (devfreq `3d00000.gpu` gives 310–903 MHz), battery
  `max1720x` (`current_now`+`voltage_now`, often `Full`/charging), and
  `max34417` PMIC rails in µW (sum ≈ 6–7 W idle SoC).
- **Steamworks is two libraries, and only one is Valve's:** `libsteam_api.so`
  (SDK shim, `linuxarm64` since 1.63) vs `libsteamworks4j.so` (third-party JNI
  from `code-disaster/steamworks4j`). Upstream ships no ARM64 binary, so we
  build it: pinned upstream tag 1.10.0 (shallow-cloned on demand into
  `artifacts/`), libgdx **jnigen** (gdx-jnigen +
  javaparser) generates the interface natives from the Java `/*JNI*/` blocks,
  and `steamworks4j-build/fair-compat.cpp` supplies the 18 FAIR-only functions.
  Two FAIR ABI deltas had to be patched in the copied sources:
  `SteamUGC.getNumSubscribedItems()` and `getSubscribedItems(long[], int)` have
  no `includeLocallyDisabled` argument (upstream 1.10.0 added one). The FAIR
  jar's `*Native` classes are the contract, so the generated C signatures must
  follow them, not upstream's Java. `jnigen` needs `target/classes` to exist,
  hence the Java wrapper (including its unchanged SteamUGC API) must compile —
  patch its call sites too.
- **Reverse-engineering the Intel FAIR JNI worked well**: the stripped x86-64
  `libsteamworks4j.so` keeps dynamic RTTI (`SteamNetworkingMessagesCallback`,
  `CCallback<…>` members) and its exported `Java_*` entry points; `r2 -A`
  (installed in the devcontainer) plus `objdump` exposed the exact
  `SteamAPI_RegisterCallback` calls, Steam interface vtable slots
  (`ISteamNetworkingMessages002`, `ISteamNetworkingUtils004`), the Java
  `FindClass`/`GetMethodID` strings (e.g. the
  `(JLjava/nio/ByteBuffer;IIJ)V` message constructor), and the
  `(I)V`/`(J)V`/`(ILjava/lang/String;)V` callback signatures. `javap` on the
  FAIR jar supplies the Java contract; together they make faithful C++
  reimplementations possible, and `probes/NetworkingProbe.java` verifies them
  against real Steam without the game.
- **The game refuses to start when it sees a recent `hs_err_pid*.log`** next to
  `Necesse.jar`: it shows a modal and blocks. Timeout-killed runs can leave one
  (OpenAL teardown), so delete those game-written logs between test runs. A
  SIGTERM stop also logs a harmless NPE from the menu tick thread.
- **LWJGL natives are the first real-depot blocker, not Steamworks**:
  `Failed to locate library: liblwjgl.so` until the arm64 natives are staged on
  `org.lwjgl.librarypath`; then the game reaches `SteamPlatform.initialize` and
  fails only on `libsteam_api.so`.
- **OpenAL Soft teardown SIGSEGVs on this stack** after a successful
  window/GL/audio run (exit 134/1). Results are written first; treat "quit
  cleanliness" as an open risk.
- **SSH to the Frame:** first connect ~14 s, then sub-10 ms with
  ControlMaster; `rsync` reuses the same options.

- **Songs of Syx demo layout:** appid 1279600, build 21240577, one fat
  `SongsOfSyx.jar` (29 MB) with LWJGL classes and `META-INF/linux/arm64` +
  `linux/x64` natives, bundled Java 21.0.9, a Packr `songsofsyx` binary and
  `config.json` (`mainClass=init.MainLaunchLauncher`, `vmArgs=["-Xmx1G"]`). No
  `lib/*.jar`; Steamworks entries are bundled in the fat jar (x86 JNI), so its
  ARM startup still needs verification.
- A JRE `release` file may have `JAVA_VERSION` without `OS_ARCH` (the Syx demo);
  fall back to the ELF `e_machine` of `jre/bin/java`. `JAVA_RUNTIME_VERSION` and
  `JAVA_VERSION` both appear in the wild.
- Packr substitutes cleanly: `java <vmArgs> -cp <classPath> <mainClass>` from the
  install dir. Observation must run the original `./songsofsyx`, not the
  reconstructed command; only the swap path substitutes.
- The Packr launcher process itself can dominate RSS (283 MB observation vs
  ~55 MB for the JVM-only swap); the JVM's own memory report was identical.
  This is why the report records the process tree and the launcher kind.
- `--appid`/Steam env scoping matters: unknown Java apps are inspect-only on
  ARM unless forced, and a profile's Java major is enforced (`runtime-too-old`).
- Captured SteamDB HTML can contain a `steamdb.info/calculator/<SteamID64>` link;
  keep such captures out of git (the `doc/owned/` capture was moved to
  `artifacts/owned/` and ignored after the guard caught it).

- MangoHud 0.6.9 (Ubuntu noble) silently fails to hook GL with only
  `libMangoHud.so`; preloading `libMangoHud_dlsym.so` **before** it makes the
  logger work. Newer builds expose `libMangoHud_shim.so` instead. Discovery
  now returns the whole chain and checks the ELF machine first.
- `mangoapp`'s FPS feed is a single-consumer SysV queue from gamescope, not
  readable by a third party; MangoHud's in-process CSV (or a marker) is the
  cheap source. This is why the report can legitimately have `fps: null`.
- RAPL `energy_uj` is `0400 root` on this host, so package watts are usually
  unavailable without root; battery (discharging) and amdgpu power are the
  practical bases. Never escalate privileges for telemetry.
- A terminated wrapper needs a SIGTERM handler or `timeout`/Steam quit loses
  the final report; the sampler also checkpoints `last-report.json` every 15 s
  for hard kills. Verify with `pgrep -x` that the game child is gone.
- `/proc/<pid>/stat` RSS summed over the tree + `/proc/meminfo` gives a good
  approximate game RAM share with no extra files; PSS (`smaps_rollup`) is only
  read every 10th tick because it is the expensive one.

- The old “ARM64 `libsteam_api.so` gap” is **resolved for ARM64 Steam clients**; the remaining Steamworks risk is rebuilding the FAIR `libsteamworks4j.so` and confirming init/interfaces on-device. Isolate that first in the probe.
- FEX's software TSO is the main *performance* motivator (10%–35%+ CPU-bound), which argues for benchmarking CPU-heavy late-game saves, not just menus.
- Gamescope direct scanout is fragile to environment pollution — stripping x86 `LD_PRELOAD` entries and avoiding nested gamescope are hard requirements, not optimizations.
- Save-path continuity between Proton and native Linux is a data-loss risk that deserves the backup-before-reconcile rule.
- Real target is **newer than the proposal assumed**: LWJGL **3.4.1+2**, Temurin **17.0.21.1+2**, custom **steamworks4j 1.10.2-FAIR** with a non-upstream `SteamAPI.loadLibraries(SteamLibraryLoader)` API and 369 JNI symbols.
- Steamworks SDK **1.63 (2025-11-19)** added `linuxarm64` + `androidarm64`; **1.64 (2026-03-11)** fixed `linuxarm64` page size and exactly matches the game's interface versions; **1.65 (2026-07-24)** adds Steam Frame/Machine/Deck hardware APIs. Pin **1.64 ARM64** for Necesse.
- The game's `libsteamworks4j.so` imports only **14** `libsteam_api` symbols; all are exported by the ARM64 1.63/1.64/1.65 libs. `SteamInput006`/`NetworkingSockets012`/`Utils010` are the interface versions to watch; 1.64 matches them.
- **Armada OS already ships ARM64 Steam** (README: “ARM64 Steam with FEX translation and Proton compatibility”), including `bins_sdk_linuxarm64` and `~/.steam/sdkarm64 -> .../Steam/linuxarm64`. FEX is only for x86 games; native ARM64 games use the ARM64 runtime.
- `Natives path: INTERNAL` simply means `org.lwjgl.librarypath` is unset; LWJGL extracts everything (including `libsteamworks4j.so` + `libsteam_api.so`) to `/tmp/lwjgl_<user>/3.4.1+2/x64/`. The failure fallback would write to `<install>/natives`, which must be avoided (Steam depot immutability).
- **There is no Steam-less/offline mode.** A failed `SteamAPI.init()` shows a dialog, NPEs during dispose, and the process hangs — so the wrapper's watchdog must detect failure without waiting for exit.
- `-datadir <path>` is a *game* argument: single dash, after `-jar Necesse.jar`. `--datadir` is silently mis-parsed and a pre-`-jar` `-datadir` breaks the JVM launch.
- The depot's GLFW is X11-only; Wayland scanning is a later experiment. The depot also carries an old `hs_err_pid6777.log` (Mesa/gallium SIGSEGV after 14 min), a reminder to soak-test graphics.
- Devcontainer gotchas: `/tmp` is a tmpfs, so LWJGL's `/tmp/lwjgl_<user>/` extraction is fresh every launch; the FAIR jar is not in the image (git-ignored), so a build without `libs/steamworks4j-1.10.2-FAIR.jar` or `-PnecesseDir=` falls back to upstream 1.10.0 and fails to compile; `REMOTE_CONTAINERS=true` tells scripts they are inside the container.
- `org.lwjgl.system.Platform.mapLibraryNameBundled("lwjgl")` returns a bare `lwjgl` on this LWJGL; use `System.mapLibraryName("lwjgl")` → `liblwjgl.so` when reconstructing natives-jar resource paths.
- LWJGL's shared extraction dir is `${java.io.tmpdir}/lwjgl_<user>/<org.lwjgl.Version.getVersion()>/<arch>` (`3.4.1+2`, `x64`/`arm64`); steamworks4j's own natives land in the same directory. `/proc/self/maps` is the reliable way to prove where each `.so` actually came from — the sim reports it as the `extraction` subsystem.
- The sim confirms on Intel that resource precedence is plain classpath order: `getResources(path)` returns the shadowing jar first, so ARM64 jars ahead of the depot jars will win.
- LWJGL API details that differ from the C API: `glfwWindowShouldClose` returns `boolean`; `GL_SHADING_LANGUAGE_VERSION` lives in `GL20`; `GL.createCapabilities()` can throw.
- The only thing standing between the sim and a fully native ARM64 Steam startup is the FAIR jar's x86 natives: everything else (LWJGL arm64 natives, OpenAL, GLFW, Java code) is already arch-neutral.
- `tools/target` streams its remote scripts over `ssh ... 'bash -s -- args' < script`, so nothing has to be installed on the device and the scripts cannot go stale.
- `zsh` (the host shell) does not word-split unquoted expansions; use arrays or `xargs -0` in repo scripts/one-liners.
