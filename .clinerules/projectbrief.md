# Project Brief: `nativizer`

## Identity & Sources of Truth

- **Repo / working dir:** `/var/home/kevinh/development/games/nativizer` (git branch `main`)
- **Deliverable name:** `nativizer` (canonical). The older working name `armada-native-swap` is retired, including in XDG paths (`~/.config/nativizer/`, `~/.local/share/nativizer/`, `~/.local/state/nativizer/`).
- **Scope source of truth:** `doc/plans/idea.md` — "Revised Project Proposal: `nativizer`", committed as `ede9bcd initial plan` by Kevin Hester (2026-12-12).
- **State:** Phases 0–1 (incl. 1.5–1.8) in place: recon tooling, the pinned Target Spec, `probes/necesse-sim`, the generic `tools/target` harness, the Rust `swapper/` launcher (fingerprinter + `%command%` runtime swap/watchdog/fallback + measurement/reporting + profile/LWJGL/LibGDX staging), `doc/user-guide.md`, `doc/plans/measure.md`, `doc/plans/steamframe.md`, and a validated `.devcontainer/`. First real ARM64 device (Steam Frame) validated end-to-end up to the ARM64 Steamworks JNI. CI not yet set up.

## One-liner

A **non-destructive runtime swapper** that runs bytecode-based x86 Steam games natively on ARM64 Linux handhelds by replacing only the *runtime* (JRE + native libraries + Steamworks bridge) while leaving every Steam-managed file untouched.

## Target Platform

- **Steam Frame** (current real device): SteamOS/holo on **Snapdragon SM8650**
  (8 CPUs, 15.3 GB RAM, Adreno 750 via zink/Turnip, Mesa 27.0.0-devel),
  gamescope in Game Mode, ARM64 Steam with `sdkarm64`, **no system JVM**.
  Reached over `ssh steamos@frame` (see `doc/plans/steamframe.md`).
- **Armada OS** (SteamOS-like, Gamescope-based Game Mode) on ARM64 handhelds:
  - AYN Odin 3 — Snapdragon 8 Elite / Adreno 830
  - Retroid Pocket 6 — Snapdragon 8 Gen 2 / Adreno 740
- Armada ships an **ARM64 Steam client** with **FEX** for x86 games and **Proton** for Windows titles; native ARM64 binaries use the ARM64 runtime.
- Wrapper must fit Armada's launch pipeline: `/usr/libexec/armada/armada-game-launch`, `/etc/armada/game-tweaks.json`, `gamescope-session-plus@steam.service`.

## Target Games

- **Necesse** (Steam AppID `1169040`): verified **Temurin 17.0.21.1+2 + LWJGL 3.4.1+2 + custom `steamworks4j` 1.10.2-FAIR**, game 1.4.0 / build 27112537.
- **Songs of Syx demo** (appid `1279600`, build 21240577): bundled Java 21.0.9, fat `SongsOfSyx.jar` with per-platform (including arm64) LWJGL natives, Packr `songsofsyx` + `config.json` (`init.MainLaunchLauncher`, `-Xmx1G`), bundled Steamworks entries.
- **Space Haven** (appid `979110`, build 23680735): bundled Zulu Java 8, fat `spacehaven.jar` with LibGDX 1.12.1 + LWJGL 3.3.6 and Linux ARM64 natives, Packr `spacehaven` (`fi.bugbyte.spacehaven.steam.SpacehavenSteam`, `-Xmx4G`); the profile requires Java 17 and stages the ARM64 LibGDX aliases.
- Game logic lives in platform-independent bytecode (`Necesse.jar`), so only the runtime needs swapping.
- Steamworks ARM64 is officially available (SDK 1.63+); use **SDK 1.64 ARM64 `libsteam_api.so`** with the rebuilt ARM64 JNI.

## Goals (v0.1)

1. **Zero mutation of Steam files** — `steamapps/common/Necesse` is never modified/overwritten; Steam verification, updates and Workshop downloads stay intact.
2. **Reproducer-first validation** — mirror Necesse's exact dependency versions and native-loading behavior in a tiny open-source app, `probes/necesse-sim` (Java + LWJGL GUI + Steamworks), which doubles as the regression suite.
3. **Deterministic fingerprinting (<20 ms) + safe fallback** — inspect the install, and on any version mismatch or early crash automatically fall back to the original `%command%` (FEX-Emu).
4. **First-class Armada OS integration** — hook into the launch pipeline while preserving **Gamescope zero-copy direct DRM scanout** (`msm` DPU).
5. **Reusable adapter architecture** — fingerprinter, runtime cache, save bridge and crash watchdog structured so later adapters (LÖVE2D, .NET/FNA, Godot, Unity Mono) plug into the same binary.

## Non-Goals (v0.1)

- No bytecode patching or static binary recompilation.
- No support for kernel-level anti-cheat games.
- No root privileges required at game launch.

## Planned Workspace Layout (from the design doc, updated to the actual tree)

```text
nativizer/                        # repo root
├── Justfile                      # just test / run-n-intel / run-n-swapped / run-n-arm
├── .devcontainer/                # dev image: JDK 17, Rust, aarch64 cross toolchain, qemu, just
├── bin/                          # helper scripts (install-steam.sh, run-necesse.sh,
│                                 #  run-steam-game.sh: generic app-id harness,
│                                 #  fetch-lwjgl-arm64.sh, install-native-overrides.sh)
├── probes/
│   ├── inspect-necesse.sh        # Phase 0 recon script vs. real Steam install
│   ├── SteamInitProbe.java       # minimal SteamAPI.init() probe against the game's jars
│   └── necesse-sim/              # Phase 1 reproducer (Java + LWJGL + Steamworks)
│       ├── gradlew + gradle/wrapper/     # committed Gradle 9.7.1 wrapper
│       ├── build.gradle          # pinned LWJGL 3.4.1 / FAIR jar auto-detection
│       ├── src/main/java/nativizer/sim/  # NecesseSim + subsystems
│       └── libs/                 # local FAIR jar drop dir (git-ignored)
├── tools/target/                   # generic deploy/run/collect harness (any ssh target)
│   ├── target.sh
│   └── remote/{facts.sh,run-sim.sh,run-launcher.sh,run-game.sh,provision-java.sh}
├── swapper/                      # Rust launcher: fingerprinter + runtime swap/watchdog + measurement
│   ├── Cargo.toml
│   ├── .cargo/config.toml        # aarch64 linker
│   └── src/{main.rs,launch.rs,measure.rs}
├── steam-stub/                   # fake Steamworks JNI for dev runs (--steam-stub)
│   ├── build.sh                  # generates + cross-compiles aarch64/x86_64 stubs
│   └── symbols.txt               # the 369 FAIR Java_* JNI exports
├── steamworks4j-build/           # real ARM64 libsteamworks4j.so + SDK pair
│   ├── build.sh                  # pinned upstream clone + jnigen + FAIR compat
│   ├── fetch-sdk.sh              # Steamworks SDK 1.64 linuxarm64 (build input)
│   └── fair-compat.cpp           # the 18 FAIR-only JNI functions
├── swapper/native-overrides/     # staged ARM64 payloads; each lib root has a
│                                 #  licensing README (libgdx, lwjgl, steamworks4j,
│                                 #  steam-stub)
├── artifacts/                    # git-ignored build inputs (steamworks4j clone, SDK,
│                                 #  payload cache, target logs); never committed
├── steam-proxy/                  # fallback only: x86_64 FEX-side daemon + ARM64 shim
├── manifests/                    # per-AppID / per-SoC compatibility profiles
├── doc/plans/                    # design, Target Spec, Steamworks ARM64 recon, build & test
├── doc/benchmarks.md             # native-vs-FEX results (game → device → dated entry)
└── .clinerules/                  # memory bank + Cline rules
    └── skills/                   # reverse-engineering (RE playbook) + benchmarking (A/B procedure)
```

## Success Criteria

- `necesse-sim` passes all four subsystems natively on ARM64 (OpenGL rendering + direct scanout, GLFW gamepad + OpenAL audio, official ARM64 Steamworks init + SteamID/stats/UGC) and is measurably faster than the same probe under FEX-Emu.
- `tools/remote/nativizer-target.sh deploy-run` proves those runs on the device from the Intel workstation, with logs/results collected automatically under `artifacts/target/`.
- Real, unmodified `Necesse.jar` launches natively, loads worlds, accepts controller input, plays audio, and shares save data with the FEX fallback path.
- Deliberate failures (`--crash-early`, `--bad-jni`, `--steam-init-fail`) result in an automatic, logged fallback to FEX-Emu within the watchdog window (~10 s).
- Steam file tree byte-identical after native launches (verifiable via Steam "verify integrity").
