# Project Proposal: `nativizer`

**A Non-Destructive Runtime Swapper for Bytecode Steam Games on ARM64 Linux (Initial Target: *Necesse*, De-Risked via a Minimal Java/LWJGL/Steamworks Reproducer)**

Building a tiny **"Hello World" Java + LWJGL GUI + Steamworks reproducer (`necesse-sim`)** modeled directly on *Necesse*'s exact runtime stack is a smart structural change. Instead of debugging JNI symbol mismatches, Gamescope scanout, and Steamworks shims against a full game with long load times and opaque startup logs, you get a fast, low-risk test harness that doubles as an automated regression suite for `nativizer`.

> **Revision note — reconciled with Phase 0 reconnaissance (2026-12-12).**
> The verified contract lives in `doc/plans/target-spec-necesse.md`; raw
> hashes/symbols/ELF metadata are in `doc/plans/recon/`. The core idea survives,
> but the original proposal made several incorrect assumptions:
>
> * The actual stack is **Necesse 1.4.0, Steam build 27112537, Temurin
>   17.0.21.1+2, LWJGL 3.4.1+2, and a custom `steamworks4j` 1.10.2-FAIR build**
>   — not "Java 17 + LWJGL 3.3" with stock steamworks4j.
> * **There is no offline mode and no `--nosteam`.** A failed `SteamAPI.init()`
>   shows a Swing "steam failed" dialog, NPEs during dispose, and the process
>   hangs. The ARM64 Steamworks layer must make init succeed.
> * `--datadir` is not supported. The game accepts **`-datadir <path>` as a
>   game argument after `-jar Necesse.jar`** (single dash).
> * The game loads natives through its own `GameSteamLibraryLoader`, which
>   overwrites `org.lwjgl.librarypath`. A `-Dorg.lwjgl.librarypath=<natives>`
>   launch flag alone is **not** a sufficient swap mechanism; classpath
>   shadowing or a pre-populated extraction dir must be proven instead.
> * The depot's GLFW is **X11-only**, so "XWayland vs. Wayland GLFW" is not an
>   A/B test with the shipped jars; Wayland would require a custom GLFW build.
> * Fingerprinting must key on **Steam buildid + LWJGL 3.4.1 + steamworks4j
>   1.10.2-FAIR**, not just jar filenames.
>
> **Update (2026-12-12, later the same day): Steamworks ARM64 is now official.**
> Steamworks SDK 1.63 (2025-11-19) added `linuxarm64` and `androidarm64`
> libraries. SDK 1.64 (2026-03-11) has **exact interface-version parity** with
> Necesse's bundled x86 `libsteam_api.so`, and Armada OS already ships an
> **ARM64 Steam client** (`~/.steam/sdkarm64 -> .../Steam/linuxarm64`). Details
> and sources: `doc/plans/steamworks-arm64-recon.md`. The official SDK 1.64
> ARM64 `libsteam_api.so` replaces the stub as the primary v0.1 path; the
> stub/proxy is demoted to fallback and fault injection.
>
> **Feasibility verdict: more plausible than the original note.** The core
> swap is sound, and the “no ARM64 Steamworks” blocker is gone for ARM64 Steam
> clients. The remaining gates are the FAIR JNI rebuild (369 symbols),
> deterministic classpath shadowing, ARM graphics/scanout, and a measurable
> late-game performance win. Direction check: this replaces **x86_64 libraries
> with ARM64 libraries**, not ARM libraries with Intel; no machine code
> translation or bytecode patching is involved.
>
> The watchdog is still needed: Necesse has no offline mode, so an init or JNI
> failure still produces the steamfailed dialog/hang.

---

## 1. Problem Statement & Motivation

On ARM64 Linux handhelds such as the **AYN Odin 3** (Snapdragon 8 Elite / Adreno 830) and **Retroid Pocket 6** (Snapdragon 8 Gen 2 / Adreno 740) running **Armada OS**, x86/x86_64 Steam games execute through **FEX-Emu** (plus Proton/Wine for Windows depots). For bytecode-based games like *Necesse* (verified: Temurin 17.0.21.1+2 + LWJGL 3.4.1 + steamworks4j 1.10.2-FAIR), binary translation imposes an avoidable **double-JIT penalty**:

* **Nested JIT compilation:** The bundled x86_64 HotSpot JVM compiles Java bytecode to x86_64 machine code at runtime, and FEX-Emu immediately recompiles that x86_64 output into ARM64.
* **Software TSO memory-ordering overhead:** Java's memory model and concurrent garbage collection rely heavily on cross-thread synchronization. Without active hardware TSO on standard ARM Linux kernels, FEX emits software memory barriers (`DMB`/`LDAPR`/`STLR`) that cost 10%–35%+ of CPU-bound throughput and raise SoC power draw.


* **Redundant graphics and OS layers:** Even the Linux x86_64 depot forces x86_64 OpenGL/OpenAL calls through emulation instead of calling native ARM64 Mesa directly.

Because *Necesse*'s game logic resides in platform-independent bytecode (`Necesse.jar`), replacing *only* the platform-specific runtime (x86_64 JRE + LWJGL natives + Steamworks JNI bridge) with native ARM64 equivalents eliminates FEX-Emu from the gameplay loop—without modifying any Steam-managed files on disk. This is **x86_64 → ARM64 library substitution**, not ARM → Intel: no bytecode is patched and no x86 machine code is translated ahead of time.

Two verified caveats sharpen the claim:

* **Steamworks is mandatory.** The game calls `SteamAPI.loadLibraries(...)`, `SteamAPI.restartAppIfNecessary(1169040)` and `SteamAPI.init()` before it creates its window. Valve now ships ARM64 Steamworks libraries (SDK 1.63+), and Armada ships an ARM64 Steam client, so the remaining work is rebuilding the custom `steamworks4j` JNI for `aarch64` and loading Valve's ARM64 `libsteam_api.so` through the game's loader. The installed game still bundles only x86_64 natives, so the swap is real; it is no longer blocked by a missing Valve library.
* **The performance claim is still a hypothesis.** Removing the nested JIT and FEX's software TSO should help CPU-bound simulation, but the exact gain on Adreno 740/830 must be measured with the probe and a late-game world, not inferred from menu framerates.

---

## 2. Design Goals & Non-Goals

### Goals

* **Zero Mutation of Steam Files:** Never modify or overwrite files inside `steamapps/common/Necesse`. Steam verification, updates, and Workshop downloads remain untouched.
* **Verified target, not guesses:** the probe pins *Necesse* **1.4.0 / build 27112537**, **Temurin 17.0.21.1+2**, **LWJGL 3.4.1+2**, **steamworks4j 1.10.2-FAIR**, the exact JVM flags, and the game's custom native loader.
* **Measure the actual gain:** FEX-vs-native benchmarks on-device (cold launch, late-game CPU simulation, 60 FPS wattage soak) decide whether a profile ships.
* **Reproducer-First Validation:** Mirror *Necesse*'s exact dependency versions and native-loading behavior inside a tiny open-source test app (`necesse-sim`) so every runtime, graphics, input, and Steamworks hurdle is solved in isolation before testing the real game.
* **Deterministic Fingerprinting & Safe Fallback:** Inspect the install directory in under 20 ms before launch. On any version mismatch or early startup crash, automatically fall back to the original `%command%` (FEX-Emu).
* **First-Class Armada OS Integration:** Hook cleanly into Armada's launch pipeline (`/usr/libexec/armada/armada-game-launch` and `/etc/armada/game-tweaks.json`) while preserving Gamescope zero-copy direct DRM scanout.


* **Reusable Adapter Architecture:** Structure the core launcher (fingerprinter, runtime cache, save bridge, crash watchdog) so future adapters for LÖVE2D (*Balatro*), .NET/FNA (*Stardew Valley*, *Celeste*), Godot (*Brotato*), and Unity 6 Mono (*Core Keeper*) plug into the same binary.

### Non-Goals (v0.1)

* No bytecode patching or static binary recompilation.
* No support for kernel-level anti-cheat games.
* No root privileges required at game launch.
* v0.1 uses **real ARM64 Steamworks** on ARM64 Steam clients, but Steam feature coverage (achievements, Workshop, lobbies) still has to be validated per game; do not assume parity without testing. The stub/proxy exists only for fallback environments whose Steam client is still x86-only.
* No claim that every bytecode game can drop FEX: each adapter must prove native runtime/library coverage for that engine.

---

## 3. Proposed System Architecture

`nativizer` is a single static ARM64 binary (written in **Rust** or **Go** for sub-15 ms startup) invoked via Steam launch options (`nativizer %command%`) or chained inside `/usr/libexec/armada/armada-game-launch`.

### Launch Pipeline

1. **Fingerprinter:** Uses `SteamAppId` + `steamapps/appmanifest_<appid>.acf` to identify the app, **Steam buildid** (27112537 for the verified target) and installed depot (**1169045 Linux**, not the Windows depot), then reads `Necesse.jar`'s `META-INF/MANIFEST.MF` (`Main-Class: StartSteamClient`) and the bundled `lwjgl-3.4.1*.jar` / `steamworks4j-1.10.2-FAIR.jar` versions.
2. **Compatibility Manifest Lookup:** Matches `(steam_appid, steam_buildid, lwjgl_version, steamworks4j_version)` against a layered JSON registry (`/etc/armada/native-swap.json` + `~/.config/nativizer/overrides.json`), paralleling Armada's `game-tweaks.json`. A game update changes the buildid and forces a fallback rather than a silent mismatch.
3. **Runtime Resolver:** Resolves version-pinned ARM64 toolchains under `~/.local/share/nativizer/runtimes/`: **Temurin 17.0.21.1+2 aarch64**, **LWJGL 3.4.1 `linux-arm64`** native jars, and a **steamworks4j 1.10.2-FAIR aarch64 JNI** library linked against **Valve's official SDK 1.64 ARM64 `libsteam_api.so`**. The stub/proxy is only for environments whose Steam client is still x86-only.
4. **Environment & Save Bridge:** Strips x86 `LD_PRELOAD` entries (Steam overlay/runtime hooks) and `LD_LIBRARY_PATH`; points shader caches at wrapper-owned directories instead of `steamapps/shadercache`; uses the game's **`-datadir <path>`** argument to point both native and fallback launches at one canonical save tree (with backup-before-reconcile).
5. **Watchdog Launcher:** Spawns native ARM64 `java` with the game's original JVM flags, cwd = install dir, and a **classpath in which ARM64 jars shadow the depot's x86 natives**. A `-Dorg.lwjgl.librarypath=<arm64_natives>` flag alone is **not sufficient**: `GameSteamLibraryLoader` overwrites that property with its own extraction dir. The watchdog supervises for early failure markers (`UnsatisfiedLinkError`, `Could not load platform`, Steam-failed dialog/hang) as well as non-zero exit, logs to `~/.local/state/nativizer/last-fallback.log`, kills the native child, and `exec`s the original FEX `%command%`.

### Workspace Layout

Keeping the reproducer and the launcher in the same monorepo lets `necesse-sim` serve as both your dev sandbox and your integration test fixture:

```text
nativizer/
├── probes/
│   ├── inspect-necesse.sh          # Phase 0 recon script (validated)
│   ├── SteamInitProbe.java         # minimal SteamAPI.init() probe against the game's jars
│   └── necesse-sim/                # Phase 1 Java + LWJGL + Steamworks reproducer
│       ├── gradlew + gradle/wrapper/  # committed Gradle 9.7.1 wrapper
│       ├── build.gradle            # Pinned to exact JDK, LWJGL, steamworks4j versions from Phase 0
│       ├── src/main/java/nativizer/sim/  # NecesseSim + env/classpath/render/audio/gamepad/steam
│       └── mock-depot/             # (planned) mimics Necesse's x86_64 layout for wrapper tests
├── tools/target/                     # SSH deploy/run/collect harness for the ARM64 target
├── swapper/                        # the Rust `nativizer` binary (fingerprinter now; Phase 1.5 makes it the launcher)
├── steam-proxy/                    # fallback only: x86_64 FEX-side daemon + ARM64 shim
├── manifests/                      # Per-AppID / per-SoC compatibility profiles
├── doc/plans/target-spec-necesse.md  # verified Phase 0 contract (pins every version)
├── doc/plans/recon/                  # raw hashes, JNI symbols, ELF metadata
└── doc/user-guide.md                 # (Phase 1.5) install, launch from Steam, revert, diagnostics

```

---

## 4. The New Core Addition: `necesse-sim` (Minimal Reproducer)

Rather than guessing how *Necesse* initializes its window, audio, and Steamworks bindings, **Phase 0** inspected the real install (`doc/plans/target-spec-necesse.md`) and **Phase 1** freezes those findings into `necesse-sim`—a ~200-line Java program plus build files that mimic *Necesse*'s jars, `StartSteamClient` / `GameSteamLibraryLoader` path, JVM flags, classpath order and `-datadir` handling.

### What `necesse-sim` Exercises

| Subsystem | Minimal Test Behavior in `NecesseSim.java` | What It Proves Before Touching *Necesse* |
| --- | --- | --- |
| **JVM & Native Extraction** | Mimics *Necesse*'s entry path (`-cp <arm64 runtime jars>:Necesse.jar StartSteamClient`, cwd = install dir), runs `GameSteamLibraryLoader` / `SteamAPI.loadLibraries`, and checks whether `/tmp/lwjgl_<user>/3.4.1+2/arm64/` natives win over the depot's `lib/lwjgl-*-natives-linux.jar`. | Proves classpath shadowing or a pre-populated extraction dir works; verifies that a `-Dorg.lwjgl.librarypath=<natives>` flag alone is overwritten by the game loader. |
| **OpenGL + Gamescope Scanout** | Opens a fullscreen GLFW window using the **shipped X11 GLFW** (XWayland in Game Mode), renders a 60/120 FPS moving color-bar/frame-counter quad, and logs `GL_RENDERER` / `GL_VERSION` | A/B Freedreno vs. Zink/Turnip (`MESA_LOADER_DRIVER_OVERRIDE=zink`), `TU_DEBUG=noubwc`, `MESA_GLTHREAD`, and verify direct DRM scanout via `drm_info`. Wayland-native GLFW is **not** available with the depot jars; it would need a custom GLFW build. |
| **Gamepad & Audio** | Polls GLFW gamepad axes/buttons (displaying live state on-screen, including Steam Input virtual pads; `SDL_GAMECONTROLLER_*` filters as set by Steam) and plays a short OpenAL test tone | Verifies ARM64 OpenAL and Steam Input / InputPlumber virtual controllers work after stripping x86 `LD_PRELOAD`. |
| **Steamworks4j JNI + DLL/SO** | Calls `SteamAPI.loadLibraries(new GameSteamLibraryLoader())`, `restartAppIfNecessary(1169040)`, `initEx()` / `init()`, then reads instance `SteamUser.getSteamID()`, `SteamApps.getAppBuildId()`, `SteamUserStats`, and enumerates SteamUGC items | Isolates the hardest part: building the ARM64 `libsteamworks4j.so` (369 JNI symbols) and linking it to Valve's **official SDK 1.64 ARM64 `libsteam_api.so`**. Asserts `init=true`; on failure expects `Could not load platform`, the steamfailed dialog, and a hang. |
| **Watchdog Fault Injection** | Supports CLI flags `--crash-early`, `--bad-jni`, `--steam-init-fail` (dialog + hang), `--slow-start` | Exercises fallback for both non-zero exit and the real Steam-init hang, within the watchdog window. |

### Why This Speeds Up Development

* **Fast feedback loop:** Rebuilding `necesse-sim.jar` or the ARM64 `libsteamworks4j.so` and re-launching inside Armada Game Mode takes ~1–2 seconds instead of waiting for *Necesse*'s full asset loader.
* **Zero ambiguity on failures:** If `necesse-sim` renders at 120 FPS on direct scanout with working gamepad input and Steamworks init, any remaining issue on real *Necesse* is immediately narrowed down to game-specific CLI flags, save paths, or extra native libraries.
* **Failure-mode fidelity:** the probe can reproduce the real Steam-init failure (dialog + hang), not just a non-zero exit, so the watchdog is tested against the behaviour the game actually exhibits.
* **Built-in CI / regression harness:** Packaging `necesse-sim` with an x86_64 JRE inside `mock-depot/` lets you test the entire `nativizer` fingerprinter and fallback path without needing copyrighted game files.

---

## 5. Deep Dive: The Four Engineering Challenges

### 5.1 Steamworks4j & ARM64 Steamworks

*Necesse* talks to Steam via a **custom `steamworks4j-1.10.2-FAIR.jar`**, which bundles an x86_64 `libsteamworks4j.so` (369 JNI `Java_*` symbols) and an x86_64 `libsteam_api.so`. The installed jar is x86-only, but the blocker behind it is gone: **Steamworks SDK 1.63+ ships `linuxarm64` libraries**, and **SDK 1.64's ARM64 `libsteam_api.so` has exact interface-version parity** with the game's bundled x86 library. Armada OS also ships an ARM64 Steam client. There is still **no offline/init-failure path** in the game.

* **v0.1 (official ARM64 Steamworks — validate in `necesse-sim`):** Rebuild `libsteamworks4j.so` for `aarch64` from the 1.10.2 source (Fair patches reproduced; diff exports against `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt`). Link it against Valve's **SDK 1.64 ARM64 `libsteam_api.so`** and ship the pair as a shadow jar (or pre-populated LWJGL extraction dir) ahead of the depot jar. All 14 `libsteam_api` symbols the JNI needs are exported by the official library. Expected result: real Steamworks init, SteamID, stats, Workshop and input on Armada's ARM64 Steam client.
* **Fallback (stub / out-of-process proxy):** Keep the stub and `steam-api-proxy-x86_64` for environments whose Steam client is still x86-only, and for fault injection (`--steam-init-fail`). They are no longer the v0.2 goal for Armada/Steam Frame. A returning-false stub is still **not** acceptable in normal operation—it produces the steamfailed dialog and a hung process.

### 5.2 Save-Data & Mod Directory Continuity

The verified native path is `~/.config/Necesse/` (`saves/worlds/`, `saves/characters/`, `saves/maps/`, `saves/steam_autocloud.vdf`, `cfg/` with stats/achievements, `mods/`, `cache/`). The Proton path (`<steamapps>/compatdata/1169040/pfx/drive_c/users/steamuser/AppData/Roaming/Necesse/`) is **absent on the verified Linux depot**, but must still be handled if Armada selects a Windows depot or the user switches to Proton. Helpfully, the game accepts **`-datadir <path>`** (single dash, after `-jar Necesse.jar`), so both native and fallback launches can be pointed at one canonical tree. `nativizer` must inspect modification times on both candidate trees, take a lightweight backup, then reconcile. Because `saves/steam_autocloud.vdf` participates in Steam Cloud, never run two divergent trees concurrently.

### 5.3 OpenGL on Adreno 740 / 830 (Freedreno vs. Zink + Turnip)

`necesse-sim` will benchmark both Mesa OpenGL paths on **Adreno 830** (Odin 3) and **Adreno 740** (Retroid Pocket 6): native Freedreno Gallium OpenGL vs. Zink over Mesa Turnip (`MESA_LOADER_DRIVER_OVERRIDE=zink`), with `MESA_GLTHREAD=true`, a wrapper-owned `MESA_SHADER_CACHE_MAX_SIZE`, and `TU_DEBUG=noubwc` if A8xx UBWC modifier mismatches break Gamescope direct scanout. On the recon host the game reports `4.6 (Compatibility Profile) Mesa 26.3.1`; the ARM driver stack will differ. The depot also contains `hs_err_pid6777.log` — a SIGSEGV in `libgallium-25.2.4.so` after ~14 minutes — so graphics soak testing is a requirement, not a courtesy.

### 5.4 Gamescope Windowing, Direct Scanout & Controller Input

Inside Armada's Game Mode (`gamescope-session-plus@steam.service`), the wrapper avoids spawning a nested `gamescope` instance, keeps MangoHud hidden by default (`no_display`), strips x86 `LD_PRELOAD` entries before `exec`ing ARM64 `java`, and uses **X11/XWayland** because the depot's `libglfw.so` is X11-only. There is no Wayland-vs-XWayland A/B with the shipped jars; a Wayland-native GLFW build is a later experiment if XWayland breaks fullscreen promotion. Verify zero-copy `msm` DPU direct scanout with `drm_info`. Also note the game uses AWT/Swing for its Steam-failed notice; `java.desktop` must be present in the ARM64 runtime, and a failed init leaves a dialog on screen unless the watchdog kills the child.

---

## 6. Revised Phased Implementation Roadmap

### Phase 0: Target Reconnaissance — ✅ COMPLETE (2026-12-12)

`probes/inspect-necesse.sh` and `probes/SteamInitProbe.java` (both now in armada-tools `tools/probes/` as `inspect-steam-game.sh` and `SteamInitProbe.java`) were run against a real installation; results are pinned in `doc/plans/target-spec-necesse.md`, raw artifacts in `doc/plans/recon/`.

* **Depot & launch contract:** AppID **1169040**, Linux depot **1169045**, build **27112537**, game **1.4.0**; `<install>/jre/bin/java <9 flags> -jar Necesse.jar`, cwd = install dir, main class `StartSteamClient`; exact G1/heap flags captured; **`-datadir`** works (single dash, after the jar), **no `--nosteam`**.
* **Dependency matrix:** **Temurin 17.0.21.1+2**; **LWJGL 3.4.1+2** (`lwjgl`, `glfw`, `opengl`, `openal`, `stb`); **steamworks4j 1.10.2-FAIR** (custom build, 369 JNI symbols, `libsteam_api.so` interface list captured).
* **Native loading:** `Natives path: INTERNAL` means LWJGL extracts from jars to `/tmp/lwjgl_<user>/3.4.1+2/x64/`; failure fallback is `<install>/natives`; `GameSteamLibraryLoader` overwrites `org.lwjgl.librarypath`.
* **Steamworks failure:** `init=false` → `Could not load platform`, steamfailed dialog, dispose NPE, process hangs. **No offline mode.**
* **Steamworks ARM64 (same-day follow-up):** SDK **1.63** added `linuxarm64`; SDK **1.64** ARM64 has exact interface parity with Necesse's x86 lib; Armada ships an ARM64 Steam client (`sdkarm64 -> linuxarm64`). Use the official ARM64 library, not a stub. Details: `doc/plans/steamworks-arm64-recon.md`.
* **Still to verify on-device:** official ARM64 `SteamAPI.init()` against Armada's ARM64 Steam client, depot selection under Armada/FEX, Gamescope direct scanout, Freedreno vs. Zink, Steam Input virtual-pad naming.

### Phase 1: Build & Validate `necesse-sim` (Days 3–7)

> **Status 2026-12-12:** the app and build system landed as
> `probes/necesse-sim` (Gradle wrapper 9.7.1, pinned LWJGL 3.4.1 +
> steamworks4j 1.10.2-FAIR) and was validated on the Intel dev box, including a
> real Steamworks init against the installed Steam client (the devcontainer now
> installs Steam on demand with `bin/install-steam.sh`). `tools/target` adds
> the SSH deploy/run/collect harness for the ARM64 target, and `swapper/` has a
> working Rust fingerprinter (`match=true`, `decision=swap` on the installed
> depot) with a validated `aarch64-unknown-linux-gnu` cross-build. Remaining:
> the aarch64 `libsteamworks4j.so`, `mock-depot/`, and everything on-device.
> Build/run instructions: `doc/plans/build-and-test.md`.

* JDK 17 is provided by the devcontainer (Temurin 17, the 17.0.21.1 line); the committed Gradle wrapper (**9.7.1**) and `probes/necesse-sim/` are pinned to **Temurin 17.0.21.1+2**, **LWJGL 3.4.1**, **steamworks4j 1.10.2-FAIR**.
* Build the first aarch64 `libsteamworks4j.so` from 1.10.2 source and link it against **Valve's SDK 1.64 ARM64 `libsteam_api.so`** (all 14 required imports are present); diff the JNI exports against the checked-in 369-symbol list.
* Make the probe mimic *Necesse*'s real entry path (`StartSteamClient`, `GameSteamLibraryLoader`, classpath order, JVM flags, cwd) and prove classpath shadowing or pre-populated `/tmp/lwjgl_<user>/3.4.1+2/arm64/` extraction before touching the real jar.
* Package `mock-depot/` with an x86_64 JRE so the probe runs first under FEX-Emu (baseline) and then natively under ARM64 Temurin + LWJGL + the official ARM64 Steamworks library.
* Validate on Armada OS (Odin 3 / Retroid Pocket 6): official ARM64 `SteamAPI.init()` + SteamID/stats/UGC, X11/XWayland OpenGL rendering, `drm_info` direct scanout, GLFW gamepad + OpenAL audio, and fault-injection flags (`--crash-early`, `--bad-jni`, `--steam-init-fail`).



### Phase 1.5: First Real `nativizer` — Runtime Swap Proven on an Intel Host (Days 5–10)

> **Status 2026-12-12:** implemented in `swapper/` (`src/launch.rs`): wrapper
> mode for `nativizer %command%`, the host-architecture decision matrix,
> host/ARM64 runtime resolution, the developer env flags
> (`NATIVIZER_FORCE_SWAP`, `NATIVIZER_JAVA`, `NATIVIZER_STEAMWORKS_LIB`,
> `NATIVIZER_NO_FALLBACK`), `LD_PRELOAD`/`LD_LIBRARY_PATH` sanitising, Steamworks
> `.so` shadowing into the LWJGL extraction dir, failure-marker/early-exit
> supervision with `exec` fallback, and `PR_SET_PDEATHSIG` so a killed wrapper
> does not orphan the game. Validated on Intel: observation pass-through and a
> forced host-JVM swap both reached a real-depot `PASS` (`steam=ok`), the sim
> swapped and passed, `--crash-early` and `--steam-init-fail` fell back, the
> simulated steamfailed hang was killed in ~0.15 s, and the aarch64 cross-build
> falls back cleanly under qemu. `doc/user-guide.md` is written; ARM64
> performance and the rebuilt Steamworks pair remain Phase 2.

Phase 1 proves each subsystem in isolation inside the sim; this phase turns the `swapper/` fingerprinter into a **real, if provisional, `nativizer` launcher** and proves the complete swap mechanism end-to-end on the Intel workstation, before ARM64 hardware exists. The ARM64 payload is wired in wherever it can be built; the question this phase answers is "does runtime swapping work at all?", not "how much faster is ARM64?".

**Invocation contract.** `nativizer` is a *wrapper*: the user changes the game's Steam launch options to `nativizer %command%` (Armada may chain it from `armada-game-launch` later). Everything after `nativizer` is exactly the command Steam would otherwise have run — the depot's JRE, its nine JVM flags, `-jar Necesse.jar`, the user's game arguments. `nativizer` either substitutes the runtime component that is swapped, keeping cwd, flags, entry point and arguments identical, or `exec`s the original command verbatim.

**Behaviour by host architecture (launcher v0.1):**

| Host CPU | Default | `NATIVIZER_FORCE_SWAP=1` (developer flag) |
| --- | --- | --- |
| **x86_64** | Fingerprint the install, record the app facts (appid, buildid, depot, JRE, LWJGL, steamworks4j) and why no swap applies (the host architecture already matches the depot), then `exec` the original command untouched. Observation only — no runtime substitution. | Attempt a swap using **host-native equivalents** of the same architecture: the depot's bundled JRE (17.0.21.1+2, x86_64) is replaced by a matching host JVM (JDK 17, `java.desktop` present — the devcontainer ships Temurin 17), and, where it loads, the depot's Steamworks pair (`libsteamworks4j.so` + `libsteam_api.so`) is shadowed by a locally built/debug alternative. This is same-arch substitution, so it validates the **mechanism** — fingerprint → resolve → shadow → sanitise env → spawn → supervise → fall back — not the ARM64 performance claim. |
| **aarch64** | Swap in the ARM64 runtime bundle (Temurin 17 aarch64, LWJGL 3.4.1 `linux-arm64`, rebuilt ARM64 JNI + SDK 1.64 ARM64 `libsteam_api.so`); fall back to the original command on any version mismatch or early failure. | Same swap, with extra diagnostics and no automatic fallback on the first failure, so crashes are visible. |

The Intel force path is what makes "prove it before the Odin 3 arrives" work: on x86_64 you can watch `nativizer` take over a Steam launch, discard the Steam-provided JVM in favour of another one, and still see the game come up — or see the fallback fire with a reason in the log. Shadowing in a different `libsteamworks4j.so`/`libsteam_api.so` exercises the same loading path the ARM64 pair will rely on.

**Scope of the swap.** One substitution is being proven here: the **JVM**. The host/ARM64 JRE replaces the depot's bundled JRE, and the LWJGL and steamworks4j jars ride along because the resolver already selects them per architecture — a Java runtime without matching natives is not a working swap. Replacing the Steamworks native pair is exercised opportunistically (a different `libsteamworks4j.so`/`libsteam_api.so` proves the shadowing path); making ARM64 Steamworks itself work stays in Phase 2.

**Swap mechanics this phase must make real (not merely plan):**

* Build the child command from the fingerprint: `java` = the resolved runtime's `bin/java`, the game's own nine G1/heap flags, `-jar Necesse.jar` (or the sim's equivalent), cwd = install dir, and the user's game arguments passed through unchanged (`-datadir <path>` included).
* Put the replacement runtime jars **ahead of the depot jars** on the classpath so the swapped LWJGL/steamworks4j wins; the depot jars themselves are never modified.
* Natives: prove one of the §3 mechanisms deterministically — a pre-populated `${java.io.tmpdir}/lwjgl_<user>/3.4.1+2/<arch>/` or a shadowing loader that does not get overwritten. `-Dorg.lwjgl.librarypath` alone is known to lose to `GameSteamLibraryLoader`.
* Sanitise the environment: drop x86 `LD_PRELOAD`/`LD_LIBRARY_PATH` overlay entries, keep `SteamAppId`/`SteamGameId`/`SteamClientLaunch`/`SteamOverlayGameId`, and point shader caches at wrapper-owned directories.
* Supervise rather than relinquish: log under `~/.local/state/nativizer/`, and on an early non-zero exit or a known failure marker (`UnsatisfiedLinkError`, `Could not load platform`, steamfailed dialog/hang), `exec` the original `%command%`.

**Developer-only environment flags** (documented, never set in normal use): `NATIVIZER_FORCE_SWAP=1` forces a swap attempt whenever a host-native equivalent exists; optional pins such as `NATIVIZER_JAVA=<path>` and `NATIVIZER_STEAMWORKS_LIB=<dir>` select a specific JVM or Steamworks `.so` pair; `NATIVIZER_NO_FALLBACK=1` keeps a failed child in the foreground so its failure is visible instead of silently re-`exec`ing the original command.

**Test targets, in order:**

1. **`necesse-sim`** — the tight loop. A few hundred lines, 1–2 s launches, but the same JVM flags, `GameSteamLibraryLoader` path and Steamworks call sequence, so a broken swap reproduces in seconds.
2. **The real, unmodified `Necesse` depot** — acceptance. Insert `nativizer` into the existing `bin/run-necesse.sh` Intel baseline. The depot stays byte-identical (Steam "verify integrity" is a no-op), and with no swap applied the game must behave exactly as before.

**User documentation is a deliverable of this phase, not an afterthought:** a short `doc/user-guide.md` plus a README quick start covering how to add `nativizer %command%` to a game's launch options, what happens on first run, where logs live (`~/.local/state/nativizer/`), how to read a fallback reason, how to force or forbid a swap for one game, and how to revert (delete the launch option — nothing else on disk changed).

**Exit criteria:**

* On x86_64, `nativizer %command%` around the sim and around the real depot either (a) without the force flag fingerprints, logs why no swap applies, and runs the game exactly as Steam launched it, or (b) with `NATIVIZER_FORCE_SWAP=1` runs the game on the host JVM (and, where available, the alternative Steamworks library) using the game's own flags, cwd and arguments.
* An induced failure (bad JVM path, `--crash-early`, `--steam-init-fail`) produces a logged, fast fallback to the original command.
* `steamapps/common/Necesse` is unchanged after every run.
* The same launcher cross-builds for `aarch64` and, once the device arrives, attempts the ARM64 swap with no code changes beyond the runtime profile. **ARM64 measures the performance win; this phase proves the mechanism.**

**Not in this phase:** ARM64 performance numbers, Armada manifest integration, the Steam proxy, and a generalized save bridge (pass `-datadir` through; leave reconciliation to Phase 3).

### Phase 2: Manual Native Launch of Real *Necesse* (Week 2)

* Confirm on the device that the Phase 1.5 launcher applies the ARM64 runtime bundle and environment variables to the untouched Steam `Necesse.jar` as designed (no new shell harness — the launcher *is* the harness now). Preserve the verified contract: cwd = install dir, the nine G1/heap flags, and the jar as the entry point.
* Verify menus, world loading, controller input, audio, and save continuity. Use `-datadir <path>` (after the jar) for a test tree; start with `-disablemods` to remove Workshop/byte-buddy variables, then re-enable mods.
* Run initial FEX vs. native ARM64 benchmarks: cold launch, late-game 25+ settler CPU stress, 60 FPS wattage soak, `perf` flamegraphs, and `mangoapp` CSV frametimes with the HUD hidden. Also measure the fallback path (Steam-init failure) to confirm it is fast and leaves no dialog behind.



### Phase 3: Production `nativizer` Binary & Watchdog (Weeks 3–4)

* Harden the Phase 1.5 launcher into the shipped binary: keep the fingerprinter keyed on **buildid + LWJGL + steamworks4j**, and add the runtime cache resolver with the pinned ARM64 bundle, the canonical save bridge using `-datadir`, the `LD_PRELOAD`/`LD_LIBRARY_PATH` sanitizer, and a watchdog that detects **early failure markers and the Steam-init dialog/hang**, not only a non-zero exit. On failure it kills the native child and `exec`s the original FEX `%command%`.
* Use `necesse-sim` (including `--crash-early`, `--bad-jni`, `--steam-init-fail`, `--slow-start`) as the automated test suite before wiring it into Steam launch options / `/usr/libexec/armada/armada-game-launch`. Assert that `steamapps/common/Necesse` remains byte-identical (Steam "verify integrity" is a no-op).



### Phase 4: Steamworks Fallback & Armada Integration (Weeks 5–6)

* **Primary path:** use Valve's official SDK 1.64 ARM64 `libsteam_api.so` with the rebuilt ARM64 JNI on Armada's ARM64 Steam client. No proxy is required for ARM64 Steam environments.
* **Fallback path:** keep `steam-api-proxy-x86_64` + an ARM64 `libsteam_api.so` shim for environments whose Steam client is still x86-only. If that path is needed, it must satisfy the interfaces the game touches (`SteamClient023`, `SteamUser023`, `SteamApps009`, `SteamUserStats013`, `SteamUGC021`, `SteamInput006`, `SteamNetworkingSockets012`, …), return true from init, and survive startup stats/UGC/input calls.
* Align the manifest format with `/etc/armada/game-tweaks.json` so verified native-swap profiles can ship cleanly for Armada OS.



### Phase 5: Generalize to Additional Bytecode Engines (Week 7+)

Reuse the same `probe → manual swap → adapter` pattern for:

* **Other Java / LWJGL games:** *Slay the Spire*, *Project Zomboid*, *Songs of Syx*, *Starsector*.
* **LÖVE2D:** *Balatro* (native ARM64 `love` running `Balatro.exe`).
* **.NET / FNA / MonoGame:** *Stardew Valley*, *Celeste*, *Terraria*.
* **Unity 6 (`6000.0.x`) Mono:** *Core Keeper*, *Hollow Knight: Silksong* (OverlayFS swap of Windows ARM64 `UnityPlayer.dll` + `mono-2.0-bdwgc.dll`).

---

## 7. Post-Recon Feasibility Assessment

**Does the idea still make sense? Yes — as a runtime/library swap, with a narrower v0.1 and a much clearer risk ranking.**

Why it is still plausible:

* *Necesse*'s gameplay logic really is platform-independent bytecode; the jar is not recompiled, patched, or unpacked.
* The platform-specific pieces are conventional, swappable components: a Temurin JRE, five LWJGL native modules, and a steamworks4j JNI library. ARM64 builds exist or can be built for the first two, and the third has public source to rebuild.
* **Valve now ships ARM64 Steamworks (SDK 1.63+)**, and **Armada ships an ARM64 Steam client**, so the native stack has a first-party Steamworks path instead of a hand-written stub.
* There is no kernel anti-cheat or custom launcher obfuscation, and the game is a Linux depot here, so there is no Wine/Proton layer to fight.
* The save path is overridable with `-datadir`, which makes save continuity tractable.
* Removing FEX from the gameplay loop attacks exactly the costs identified in §1 (nested JIT, software TSO, emulated GL/AL), and the probe can measure each one.

Why the original plan needs the adjustments above:

* **Steamworks is no longer the missing-library gate** for ARM64 Steam clients: use SDK 1.64's ARM64 `libsteam_api.so`. The remaining Steamworks work is rebuilding the custom FAIR JNI (369 symbols), loading the official library through `GameSteamLibraryLoader`, and confirming Armada's Steam client serves the interface versions. x86-only Steam clients still need the stub/proxy fallback.
* **The launcher cannot assume `-Dorg.lwjgl.librarypath` wins.** The game's own loader overwrites it; classpath shadowing (or pre-populated extraction) must be proven first.
* **The ARM graphics stack is unproven for this game.** X11-only GLFW, Freedreno vs. Zink, and a documented gallium crash in the depot make the graphics path a real work item, not a footnote.
* **Performance is unproven.** The TSO/double-JIT argument is sound in principle, but *Necesse* may be GPU- or memory-bound in the scenes that matter. Benchmark late-game CPU simulation, not just menus.

**Kill/continue criteria for the probe phase:**

1. If the official SDK 1.64 ARM64 `libsteam_api.so` + rebuilt `libsteamworks4j.so` cannot get through `SteamAPI.init()` and the startup stats/UGC path on Armada, diagnose the client path/interface support before adding any fallback; only use the proxy if the Steam client is actually x86-only.
2. If classpath shadowing / extraction override cannot be made deterministic, the whole "leave `Necesse.jar` untouched" premise is at risk; solve it in the probe or reconsider the design.
3. If native ARM64 rendering cannot hold 60 FPS with direct scanout on Odin 3 / Retroid Pocket 6, the product case collapses regardless of CPU gains.
4. If late-game FEX-vs-native benchmarks show no meaningful CPU/wattage win, do not ship a profile just because it is technically possible.

Until those four are answered on-device, the correct status is **promising and substantially de-risked, but still unproven**. The probe-first structure remains the right way to find out cheaply.