# Active Context

## Current Focus (as of 2026-12-12)

**Phase 0 recon is complete and captured.** `probes/inspect-necesse.sh` exists and was validated against the local Steam install; `doc/plans/target-spec-necesse.md` pins the real runtime contract (AppID 1169040, Linux depot 1169045, build 27112537, Temurin 17.0.21.1+2, LWJGL 3.4.1+2, `steamworks4j-1.10.2-FAIR`, 369 JNI symbols). Raw recon artifacts live in `doc/plans/recon/`.

The next real work is **Phase 1: scaffold `probes/necesse-probe`** against those pins. The Steamworks blocker is now resolved for ARM64 Steam clients: **Valve ships `linuxarm64` libs since SDK 1.63**, SDK 1.64 has exact interface parity with the game's x86 lib, and **Armada ships an ARM64 Steam client** (`sdkarm64 -> linuxarm64`). Build the ARM64 `libsteamworks4j.so` against Valve's official SDK 1.64 ARM64 `libsteam_api.so`; keep the stub/proxy only as fallback for x86-only Steam. The game still has **no offline start** (Steam init failure hangs on a dialog). Details: `doc/plans/steamworks-arm64-recon.md`; `doc/plans/idea.md` carries the updated verdict.

## Recent Changes

- 2026-12-12: `ede9bcd initial plan` committed `doc/plans/idea.md` (178 lines) by Kevin Hester.
- 2026-12-12: `04d80f1 add bank` committed the initial memory bank.
- 2026-12-12: Added `.clinerules/environment-rules.md` — **host package installs are forbidden**; all deb/apt toolchain work (JDK, clang, aarch64 cross-gcc) goes through the `ubuntu-dev2` distrobox until a devcontainer exists. Cross-referenced from `techContext.md`, `activeContext.md`, `progress.md`.
- 2026-12-12: **Phase 0 complete.** Wrote/validated `probes/inspect-necesse.sh`; captured the live Steam launch command, env, dependency matrix, native loading and Steam-init failure behaviour; wrote `doc/plans/target-spec-necesse.md`; checked in raw hashes/symbols/ELF metadata under `doc/plans/recon/`. Changes uncommitted.
- 2026-12-12: Installed OpenJDK 17 JDK (17.0.21.1) **inside `ubuntu-dev2`** for `javac`/`javap`; host untouched. Note: distrobox `/tmp` is private, compile into a home-shared dir.
- 2026-12-12: Reconciled `doc/plans/idea.md` with Phase 0: corrected versions (Temurin 17.0.21.1+2, LWJGL 3.4.1, steamworks4j 1.10.2-FAIR), removed the offline-start assumption, fixed `-datadir`/native-loader/watchdog details, and added a post-recon feasibility assessment with kill/continue criteria.
- 2026-12-12: **Steamworks ARM64 recon.** Valve's SDK 1.63 (2025-11-19) added `linuxarm64`/`androidarm64`; SDK 1.64 (2026-03-11) has exact interface parity with Necesse's x86 lib; SDK 1.65 (2026-07-24) adds Steam Frame/Machine/Deck APIs. Armada ships ARM64 Steam + `sdkarm64` symlink. Recorded in `doc/plans/steamworks-arm64-recon.md` (+ raw metadata in `doc/plans/recon/steamworks-sdk-linuxarm64.txt`); updated idea/target spec. This demotes the stub/proxy to fallback; the official SDK 1.64 ARM64 library is the primary v0.1 path.
- 2026-12-12: **Renamed the project to `nativizer`** (the `armada-native-swap` working name is retired across docs, memory bank and `probes/inspect-necesse.sh`). Added `README.md` and a GPL-3.0 `LICENSE` at the repo root. Armada's own integration path `/etc/armada/native-swap.json` keeps its name.

## Next Steps (ordered)

1. Review and commit the Phase 0 artifacts (`probes/`, `doc/plans/target-spec-necesse.md`, `doc/plans/recon/`) plus these memory-bank updates.
2. Scaffold `probes/necesse-probe/` (Gradle wrapper, `Probe.java`, `mock-depot/`) pinned to Temurin 17.0.21.1+2, LWJGL 3.4.1, steamworks4j 1.10.2-FAIR.
3. Build the first aarch64 `libsteamworks4j.so` from steamworks4j 1.10.2 source and link it against **Valve's official SDK 1.64 ARM64 `libsteam_api.so`**; diff exported `Java_*` symbols against `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt`.
4. Validate classpath shadowing / native-extraction hypotheses (`-cp <arm64 libs>:Necesse.jar StartSteamClient`, pre-populated `/tmp/lwjgl_<user>/...`) and run an ARM64 `SteamInitProbe` on Armada to confirm official Steamworks init against the ARM64 Steam client.
5. Run the probe under FEX first (baseline), then natively on-device; then draft the `swapper/` crate skeleton.

## Active Decisions & Open Questions

| Topic | Status / notes |
| --- | --- |
| Implementation language: Rust vs. Go | **Leaning Rust** — proposal allows either; host already has Rust 1.96 with `cargo`/`clippy`/`rustfmt`, Go is not installed. Not formally decided. |
| Product/binary naming | **Resolved: `nativizer`.** The `armada-native-swap` working name is retired; XDG paths are `~/.config/nativizer/`, `~/.local/share/nativizer/runtimes/`, `~/.local/state/nativizer/`. Armada's own system registry stays `/etc/armada/native-swap.json`. |
| Probe build tooling | JDK 17 (17.0.21.1) is now installed **inside `ubuntu-dev2`** (`javac`/`javap`). Gradle still missing — must use a committed Gradle **wrapper** (apt Gradle 4.4.1 is too old). Compile outputs go to a home-shared dir because distrobox `/tmp` is private. |
| Pinned target versions | **Temurin 17.0.21.1+2 aarch64**, **LWJGL 3.4.1** (`lwjgl`, `glfw`, `opengl`, `openal`, `stb`), **steamworks4j 1.10.2-FAIR**, **Steamworks SDK 1.64 ARM64 `libsteam_api.so`**. Captured in `doc/plans/target-spec-necesse.md`; do not substitute "latest". |
| Steamworks ARM64 availability | **Solved for ARM64 Steam clients.** SDK 1.63+ ships `linuxarm64`; SDK 1.64 (SHA `179bfb24…`, BuildID `08cecd5b…`) has exact interface parity with the game's x86 lib and exports all 14 JNI imports. Armada ships ARM64 Steam (`sdkarm64 -> linuxarm64`). |
| Steamworks failure mode | **No offline start / no `--nosteam`.** `SteamAPI.init()` false → `NoticeJFrame`, `Could not load platform`, NPE on dispose, process hangs. On ARM64 Steam use the official SDK 1.64 lib and verify init; keep the stub/proxy only for x86-only Steam fallback. |
| GLFW/window backend | Depot `libglfw.so` is X11-only (live maps show libX11/libGLX, no libwayland). Plan XWayland for v0.1; Wayland-native build only if Game Mode scanout requires it. |
| ARM64 cross-compilation strategy | Host is x86_64; only `x86_64-unknown-linux-gnu` rust target installed, no `aarch64-linux-gnu-gcc`, no zig. Options: rustup target + cross linker (container/distrobox), or `cross`, or build on-device. Needs a decision before `swapper/` code. |
| Rust linking model (glibc vs. musl static) | Proposal wants a "single static ARM64 binary"; musl avoids glibc version coupling on Armada OS. Unvalidated. |
| Steamworks scope for v0.1 | **Official ARM64 SDK first** on Armada/Steam Frame-style clients; rebuild the FAIR JNI and ship it with SDK 1.64 `libsteam_api.so`. Stub/proxy is fallback for x86-only Steam and fault injection, not the primary v0.1 goal. Startup still must not NPE (no offline mode). |
| Manifest schema | Must align with `/etc/armada/game-tweaks.json`; schema not yet drafted. |
| Where the probe test matrix runs | On-device Game Mode is required for scanout/Steamworks truth; CI can only cover fingerprinter/fallback with `mock-depot/`. |

## Important Patterns & Preferences

- **Plans live in `doc/plans/`**; memory bank lives in `.clinerules/`. Keep design docs and agent memory separate but cross-referenced.
- **Reproducer-first**: every risky subsystem (JNI, scanout, input, audio, saves, watchdog) must be proven in `necesse-probe` before touching real Necesse.
- **Non-destructive by construction**: no writes into `steamapps/common/*`; runtime artifacts go to `~/.local/share/nativizer/runtimes/`, state/logs to `~/.local/state/nativizer/`, user config to `~/.config/nativizer/`.
- **Fallback is a feature**, not an error path — it must be deterministic, fast, and logged.
- **Never install packages on the host** (Bazzite 45/rpm-ostree; no rpm/deb installs). Any deb/apt need (JDK, clang, aarch64 cross toolchain) goes through `distrobox enter ubuntu-dev2 -- ...`; full rule in `environment-rules.md`. A devcontainer will take over later.
- **Version pinning everywhere** (JDK, LWJGL, steamworks4j) — no "latest" resolution.
- Single `main` branch; commit messages are short lowercase summaries (e.g. `initial plan`).

## Learnings / Insights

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
- Distrobox gotcha: `ubuntu-dev2` has a **private `/tmp`**; share build outputs via `$HOME` (e.g. `~/.cache/...`), not `/tmp`.
