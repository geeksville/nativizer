# Project Brief: `nativizer`

## Identity & Sources of Truth

- **Repo / working dir:** `/var/home/kevinh/development/games/nativizer` (git branch `main`)
- **Deliverable name in the design doc:** `armada-native-swap` (working name). The repo directory is `nativizer`; final binary/product naming is **not yet decided** (see `activeContext.md`).
- **Scope source of truth:** `doc/plans/idea.md` — "Revised Project Proposal: `nativizer`", committed as `ede9bcd initial plan` by Kevin Hester (2026-12-12).
- **State:** Greenfield. No source code, build files, or CI exist yet.

## One-liner

A **non-destructive runtime swapper** that runs bytecode-based x86 Steam games natively on ARM64 Linux handhelds by replacing only the *runtime* (JRE + native libraries + Steamworks bridge) while leaving every Steam-managed file untouched.

## Target Platform

- **Armada OS** (SteamOS-like, Gamescope-based Game Mode) on ARM64 handhelds:
  - AYN Odin 3 — Snapdragon 8 Elite / Adreno 830
  - Retroid Pocket 6 — Snapdragon 8 Gen 2 / Adreno 740
- x86/x86_64 Steam depots currently run through **FEX-Emu** (+ Proton/Wine for Windows depots).
- Wrapper must fit Armada's launch pipeline: `/usr/libexec/armada/armada-game-launch`, `/etc/armada/game-tweaks.json`, `gamescope-session-plus@steam.service`.

## First Target Game

- **Necesse** (Steam AppID `1169040` per the design doc's compatdata path): Java 17 + LWJGL 3.3.x + `steamworks4j`.
- Game logic lives in platform-independent bytecode (`Necesse.jar`), so only the runtime needs swapping.

## Goals (v0.1)

1. **Zero mutation of Steam files** — `steamapps/common/Necesse` is never modified/overwritten; Steam verification, updates and Workshop downloads stay intact.
2. **Reproducer-first validation** — mirror Necesse's exact dependency versions and native-loading behavior in a tiny open-source app, `probes/necesse-probe` (Java + LWJGL GUI + Steamworks), which doubles as the regression suite.
3. **Deterministic fingerprinting (<20 ms) + safe fallback** — inspect the install, and on any version mismatch or early crash automatically fall back to the original `%command%` (FEX-Emu).
4. **First-class Armada OS integration** — hook into the launch pipeline while preserving **Gamescope zero-copy direct DRM scanout** (`msm` DPU).
5. **Reusable adapter architecture** — fingerprinter, runtime cache, save bridge and crash watchdog structured so later adapters (LÖVE2D, .NET/FNA, Godot, Unity Mono) plug into the same binary.

## Non-Goals (v0.1)

- No bytecode patching or static binary recompilation.
- No support for kernel-level anti-cheat games.
- No root privileges required at game launch.

## Planned Workspace Layout (from the design doc)

```text
nativizer/                        # design doc calls the tree armada-native-swap/
├── probes/
│   ├── inspect-necesse.sh        # Phase 0 recon script vs. real Steam install
│   └── necesse-probe/            # Phase 1 Java + LWJGL + Steamworks test app
│       ├── build.gradle          # pinned to Phase 0 JDK / LWJGL / steamworks4j versions
│       ├── src/main/java/Probe.java
│       └── mock-depot/           # mimics Necesse's x86_64 layout for wrapper tests
├── swapper/                      # production launcher CLI + watchdog (Rust/Go)
├── steam-proxy/                  # x86_64 FEX-side IPC daemon + ARM64 libsteam_api.so shim
├── manifests/                    # per-AppID / per-SoC compatibility profiles
├── doc/plans/                    # design and planning documents
└── .clinerules/                  # memory bank + Cline rules
```

## Success Criteria

- `necesse-probe` passes all four subsystems natively on ARM64 (OpenGL rendering + direct scanout, GLFW gamepad + OpenAL audio, `steamworks4j` JNI init) and is measurably faster than the same probe under FEX-Emu.
- Real, unmodified `Necesse.jar` launches natively, loads worlds, accepts controller input, plays audio, and shares save data with the FEX fallback path.
- A deliberate early crash (`--crash-early`, `--bad-jni`) results in an automatic, logged fallback to FEX-Emu within the watchdog window (~10 s).
- Steam file tree byte-identical after native launches (verifiable via Steam "verify integrity").
