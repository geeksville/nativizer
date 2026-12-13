# System Patterns

## Architecture Overview

```text
Steam / Armada Game Mode launch
        │  (launch option: `nativizer %command%`
        │   or chained from /usr/libexec/armada/armada-game-launch)
        ▼
┌──────────────────────────────────────────────────────────┐
│ nativizer (static ARM64 binary)                          │
│  1 Fingerprinter ──► install facts (jar, manifest, libs) │
│  2 Manifest lookup ─► /etc/armada/native-swap.json       │
│                       + ~/.config/.../overrides.json     │
│  3 Runtime resolver ► ~/.local/share/.../runtimes/       │
│  4 Env & save bridge ► LD_PRELOAD strip, Mesa vars,      │
│                         canonical save tree              │
│  5 Watchdog launch ──► spawn native ARM64 `java`         │
│         │ success (alive > 10 s)                         │
│         │ failure (non-zero exit < 10 s, ULE, SIGSEGV)   │
│         ▼                                                │
│ log → last-fallback.log → exec original %command% (FEX)  │
└──────────────────────────────────────────────────────────┘
        │ native path
        ▼
Temurin 17.0.21.1+2 aarch64 + LWJGL 3.4.1 linux-arm64 natives
+ ARM64 libsteamworks4j.so + Valve SDK 1.64 ARM64 libsteam_api.so
        └─► Armada ARM64 Steam client / steamclient.so (sdkarm64)
   fallback only (x86-only Steam):
        └─► local stub or Unix-socket bridge
                 │
          steam-api-proxy-x86_64 (under FEX)
                 │
          Valve libsteam_api.so (x86_64)
```

## Component Responsibilities

| Component | Responsibility |
| --- | --- |
| Fingerprinter | Inspect the app id (Steam env/`--appid`), `appmanifest`, JRE, jars and an optional Packr `config.json`; detect LWJGL/LibGDX and their ARM64 natives; match a verified `PROFILES` entry (Necesse, Songs of Syx Demo, Space Haven) or a generic Java fallback. Target budget: **<20 ms**. |
| Compatibility registry | Layered JSON: system `/etc/armada/native-swap.json`, user `~/.config/nativizer/overrides.json`; keys `(steam_appid, steam_buildid, lwjgl_version, steamworks4j_version, libsteam_api_version)` → profile + runtime pin. Mirrors Armada `game-tweaks.json` conventions. |
| Runtime resolver | Map profile → pinned ARM64 toolchain in `~/.local/share/nativizer/runtimes/`; enforce the profile's Java major (17 Necesse/Space Haven, 21 Syx) and architecture. |
| Native override | For LibGDX on aarch64, stage the matching ARM64 `libgdx`/`libgdx-freetype` payload (repo `swapper/native-overrides/libgdx/<version>/linux-arm64/` or `NATIVIZER_LIBGDX_LIBS`) with `gdx64` aliases and prepend it to `-cp`/`java.library.path`; optionally add ARM64 Steamworks `*64.so`. For LWJGL games whose depot jars only carry x64 natives, stage `native-overrides/lwjgl/<version>/linux-arm64` (`bin/fetch-lwjgl-arm64.sh`, `NATIVIZER_LWJGL_LIBS`) into `.../aarch64` and inject `-Dorg.lwjgl.librarypath`; a missing payload falls back with `lwjgl-natives-missing`. |
| Env & save bridge | Strip x86 `LD_PRELOAD` (Steam x86 overlay hooks), reconcile Proton vs. Linux save paths with backup-first, apply per-SoC Mesa/GLFW variables. |
| Watchdog launcher | Spawn the runtime with the game's original JVM flags (or a Packr `java <vmArgs> -cp <classPath> <mainClass>` command) and cwd; supervise markers/hang/exit; fall back to the original `%command%`. |
| Measurement & reporting | 1 Hz sampler over the supervised process tree (`/proc` stat/IO/smaps, `/proc/stat`, PSI, `/proc/meminfo`), hwmon/thermal/RAPL/PMIC-rail/battery/GPU `/sys`, and FPS from the **gamescope stats pipe** (`fps=`/`focus=`, gated on `SteamAppId`), a MangoHud CSV (flat `/usr/lib` on SteamOS) or in-band markers. Writes `last.csv` + text/JSON reports under `~/.local/state/nativizer/measure/`, checkpoints every 15 s, prints an exit summary, and exposes `nativizer report`. `--ignore-start`, `--json`, `--observe`, `--no-measure`, `--fps=auto|gamescope|mangohud|marker|off`; SIGTERM/INT/HUP still produce a final report on `timeout`/Steam quit. |
| FEX debug capture | `--fex-debug[=none\|jit\|tso\|thunks]` (env `NATIVIZER_FEX_DEBUG`/`NATIVIZER_FEX_TEST`, root `NATIVIZER_FEX_DIR`) forces observation, sets `FEX_SILENTLOG=0`/`FEX_OUTPUTLOG`/`PROTON_LOG=1` plus the isolation override on the child only, tees stdout/stderr and writes `fex/<appid>-<epoch>/{fex.log,game-output.log,env.txt,run.log,README.txt}` (`fex/last`). `env.txt` holds appid/kernel/page size/`FEXGetConfig --version`/RootFS/`vulkaninfo --summary`; MangoHud stays off unless requested. |
| `necesse-sim` | Reproducer app exercising JVM/native loading, GL+Gamescope scanout, gamepad+OpenAL, official ARM64 Steamworks init; `--crash-early` / `--bad-jni` / `--steam-init-fail` flags for deterministic fault injection; structured `result.json`; future `mock-depot/` for wrapper tests. |
| `tools/target` | Bash harness: streams `facts.sh`/`run-sim.sh` to the target over ssh, deploys the `installDist`, runs the sim under a timeout, and collects `console.log`/`result.json` into `artifacts/target/`. `TARGET_LOCAL=1` runs the same flow in the devcontainer (directly, no distrobox). |
| `bin/install-steam.sh` | Opt-in Steam client for the devcontainer: adds i386, installs Ubuntu's `steam-installer`, links `steam`; `bin/` is on `PATH`. Not baked into the image (interactive login, large self-update). |
| `steam-proxy/` (fallback) | Only for x86-only Steam clients: `steam-api-proxy-x86_64` (FEX side, loads real Valve lib) + ARM64 `libsteam_api.so` shim over a Unix domain socket. Not needed when the Steam client is ARM64. |

## Key Design Patterns

1. **Adapter / strategy per engine.** Java/LWJGL is the first adapter; LÖVE2D, .NET/FNA, Godot, Unity Mono slot into the same fingerprinter → resolver → launcher interfaces. Core (fingerprint, runtime cache, save bridge, watchdog) stays engine-agnostic.
2. **Fail-safe supervisor (watchdog + exec fallback).** Native child runs under a timeout/non-zero-exit rule; fallback replaces the process image via `exec` so Gamescope/Steam see the expected single game process.
3. **Layered configuration merge.** System registry overlaid by user overrides, like Armada's own tweak files; deterministic precedence, no network fetch at launch.
4. **Immutable inputs.** Game depot files are read-only inputs; all derived state lives in the wrapper's own XDG directories.
5. **Fault injection for testability.** Probe CLI flags let the wrapper's failure paths be exercised on demand instead of waiting for organic crashes.
6. **Mock fixtures over copyrighted assets.** `mock-depot/` mimics Necesse's layout using an x86_64 JRE, enabling CI tests of fingerprint/fallback without game files.
7. **Out-of-process bridge for vendor binaries (v0.2).** Emulated x86 vendor lib stays in its own process; only a thin, stable ABI crosses the socket, avoiding mixed-arch address-space hacks.
8. **Environment sanitization layer.** Central policy for `LD_PRELOAD`, Mesa/GLFW variables, so scanout-critical settings are applied consistently and no x86 artifact leaks into the native process.
9. **Per-payload licensing provenance.** Every library root in `swapper/native-overrides/` carries a licensing `README.md` (contents, committed vs. git-ignored, components/versions/licenses/copyright, redistribution notes, upstream sources). Add one for every new payload, and when the binaries are ignored keep it tracked via a `dir/*` + `!dir/README.md` ignore pair.

## Critical Implementation Paths

- **Native success path:** fingerprint match → profile found → runtime present → env sanitized → spawn ARM64 java → survives watchdog window → wrapper waits and mirrors exit code.
- **Fallback path (version/manifest miss):** fail fast *before* spawning; log reason; `exec` original command untouched.
- **Fallback path (early crash):** non-zero exit or signal within ~10 s → capture diagnostic (`UnsatisfiedLinkError`, `SIGSEGV`, stderr tail) to `last-fallback.log` → `exec` original command.
- **Steamworks degradation:** `SteamAPI.init()` false → decide per probe findings whether the game tolerates offline start (fallback to stub/`--nosteam`-style behavior) or must abort to FEX.
- **Save reconciliation:** compare mtimes of Proton (`compatdata/1169040/pfx/drive_c/users/steamuser/AppData/Roaming/Necesse/`) and native (`~/.config/Necesse/`) trees; backup the newer tree; bind/point both launch paths at one canonical save tree.

## Filesystem & Runtime Locations

- System config: `/etc/armada/native-swap.json`; Armada integration: `/etc/armada/game-tweaks.json`, `/usr/libexec/armada/armada-game-launch`.
- User config: `~/.config/nativizer/overrides.json`.
- Runtime cache: `~/.local/share/nativizer/runtimes/<pinned>/`.
- State/logs: `~/.local/state/nativizer/last-fallback.log`; sim logs/results in `~/.local/state/nativizer/necesse-sim/`.
- Target test artifacts: `<repo>/artifacts/target/<timestamp>-<command>/` (git-ignored); deploy dir on the device is `$TARGET_WORKDIR/necesse-sim`, last run in `.../last-run/`.

## Verification Hooks

- `drm_info` for direct-scanout verification; `mangoapp` CSV frametimes with HUD hidden; `perf` flamegraphs for FEX-vs-native comparisons.
- A/B toggles: `MESA_LOADER_DRIVER_OVERRIDE=zink` (vs. Freedreno), `TU_DEBUG=noubwc`, `MESA_GLTHREAD=true`, `MESA_SHADER_CACHE_MAX_SIZE=4G`, Wayland vs. XWayland GLFW backend.
