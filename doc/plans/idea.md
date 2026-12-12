the following is an idea i was discussing with a different ai.

# Revised Project Proposal: `nativizer`

**A Non-Destructive Runtime Swapper for Bytecode Steam Games on ARM64 Linux (Initial Target: *Necesse*, De-Risked via a Minimal Java/LWJGL/Steamworks Reproducer)**

Building a tiny **"Hello World" Java + LWJGL GUI + Steamworks reproducer (`necesse-probe`)** modeled directly on *Necesse*'s exact runtime stack is a smart structural change. Instead of debugging JNI symbol mismatches, Gamescope scanout, and Steamworks shims against a full game with long load times and opaque startup logs, you get a sub-second test harness that doubles as an automated regression suite for `armada-native-swap`.

---

## 1. Problem Statement & Motivation

On ARM64 Linux handhelds such as the **AYN Odin 3** (Snapdragon 8 Elite / Adreno 830) and **Retroid Pocket 6** (Snapdragon 8 Gen 2 / Adreno 740) running **Armada OS**, x86/x86_64 Steam games execute through **FEX-Emu** (plus Proton/Wine for Windows depots). For bytecode-based games like *Necesse* (Java 17 + LWJGL 3.3), binary translation imposes an avoidable **double-JIT penalty**:

* **Nested JIT compilation:** The bundled x86_64 HotSpot JVM compiles Java bytecode to x86_64 machine code at runtime, and FEX-Emu immediately recompiles that x86_64 output into ARM64.
* **Software TSO memory-ordering overhead:** Java's memory model and concurrent garbage collection rely heavily on cross-thread synchronization. Without active hardware TSO on standard ARM Linux kernels, FEX emits software memory barriers (`DMB`/`LDAPR`/`STLR`) that cost 10%–35%+ of CPU-bound throughput and raise SoC power draw.


* **Redundant graphics and OS layers:** Even the Linux x86_64 depot forces x86_64 OpenGL/OpenAL calls through emulation instead of calling native ARM64 Mesa directly.

Because *Necesse*'s game logic resides in platform-independent bytecode (`Necesse.jar`), swapping *only* the runtime (x86_64 JRE + LWJGL natives + Steamworks JNI bridge) for a native ARM64 Linux stack eliminates FEX-Emu from the gameplay loop—without modifying any Steam-managed files on disk.

---

## 2. Design Goals & Non-Goals

### Goals

* **Zero Mutation of Steam Files:** Never modify or overwrite files inside `steamapps/common/Necesse`. Steam verification, updates, and Workshop downloads remain untouched.
* **Reproducer-First Validation:** Mirror *Necesse*'s exact dependency versions and native-loading behavior inside a tiny open-source test app (`necesse-probe`) so every runtime, graphics, input, and Steamworks hurdle is solved in isolation before testing the real game.
* **Deterministic Fingerprinting & Safe Fallback:** Inspect the install directory in under 20 ms before launch. On any version mismatch or early startup crash, automatically fall back to the original `%command%` (FEX-Emu).
* **First-Class Armada OS Integration:** Hook cleanly into Armada's launch pipeline (`/usr/libexec/armada/armada-game-launch` and `/etc/armada/game-tweaks.json`) while preserving Gamescope zero-copy direct DRM scanout.


* **Reusable Adapter Architecture:** Structure the core launcher (fingerprinter, runtime cache, save bridge, crash watchdog) so future adapters for LÖVE2D (*Balatro*), .NET/FNA (*Stardew Valley*, *Celeste*), Godot (*Brotato*), and Unity 6 Mono (*Core Keeper*) plug into the same binary.

### Non-Goals (v0.1)

* No bytecode patching or static binary recompilation.
* No support for kernel-level anti-cheat games.
* No root privileges required at game launch.

---

## 3. Proposed System Architecture

`armada-native-swap` is a single static ARM64 binary (written in **Rust** or **Go** for sub-15 ms startup) invoked via Steam launch options (`armada-native-swap %command%`) or chained inside `/usr/libexec/armada/armada-game-launch`.

### Launch Pipeline

1. **Fingerprinter:** Inspects `SteamAppId`, locates the main `.jar`, reads `META-INF/MANIFEST.MF` and bundled `lwjgl-*.jar` / `steamworks4j-*.jar` version strings, and detects whether the install is a Windows (Proton) or Linux x86_64 depot.
2. **Compatibility Manifest Lookup:** Matches `(steam_appid, lwjgl_version, steamworks4j_version)` against a layered JSON registry (`/etc/armada/native-swap.json` + `~/.config/armada-native-swap/overrides.json`), paralleling Armada's `game-tweaks.json`.


3. **Runtime Resolver:** Resolves version-pinned ARM64 toolchains under `~/.local/share/armada-native-swap/runtimes/` (OpenJDK 17 `aarch64`, matching LWJGL 3.3.x `linux-arm64` `.so` libraries, and matching `aarch64` `libsteamworks4j.so`).
4. **Environment & Save Bridge:** Strips x86 `LD_PRELOAD` entries (such as Steam's x86 overlay hooks), reconciles Proton vs. Linux save paths, and sets per-SoC Mesa/GLFW variables.


5. **Watchdog Launcher:** Spawns native ARM64 `java` with the game's original JVM flags and `-Dorg.lwjgl.librarypath=<arm64_natives>`. If the process exits non-zero within 10 seconds, it logs the diagnostic (`UnsatisfiedLinkError`, `SIGSEGV`, etc.) to `~/.local/state/armada-native-swap/last-fallback.log` and immediately `exec`s the original FEX `%command%`.

### Workspace Layout

Keeping the reproducer and the launcher in the same monorepo lets `necesse-probe` serve as both your dev sandbox and your integration test fixture:

```text
armada-native-swap/
├── probes/
│   ├── inspect-necesse.sh          # Phase 0 recon script run against real Steam install
│   └── necesse-probe/              # Phase 1 tiny Java + LWJGL + Steamworks test app
│       ├── build.gradle            # Pinned to exact JDK, LWJGL, steamworks4j versions from Phase 0
│       ├── src/main/java/Probe.java
│       └── mock-depot/             # Mimics Necesse's x86_64 directory layout for wrapper tests
├── swapper/                        # Phase 3 Rust/Go `armada-native-swap` CLI & watchdog
├── steam-proxy/                    # Phase 4 x86_64 FEX-side IPC daemon + ARM64 libsteam_api.so shim
└── manifests/                      # Per-AppID / per-SoC compatibility profiles

```

---

## 4. The New Core Addition: `necesse-probe` (Minimal Reproducer)

Rather than guessing how *Necesse* initializes its window, audio, and Steamworks bindings, **Phase 0** inspects a real *Necesse* install and **Phase 1** freezes those findings into `necesse-probe`—a ~200-line Java program packaged in the exact same directory structure as *Necesse*.

### What `necesse-probe` Exercises

| Subsystem | Minimal Test Behavior in `Probe.java` | What It Proves Before Touching *Necesse* |
| --- | --- | --- |
| **JVM & Native Extraction** | Loads LWJGL using the exact same mechanism *Necesse* uses (fat-JAR extraction vs. external `lib/` folder) | Confirms `-Dorg.lwjgl.librarypath` and `-Dorg.lwjgl.system.SharedLibraryExtractPath` cleanly override bundled x86_64 natives without `UnsatisfiedLinkError`. |
| **OpenGL + Gamescope Scanout** | Opens a fullscreen GLFW window, renders a 60/120 FPS moving color-bar/frame-counter quad via OpenGL, and logs `GL_RENDERER` / `GL_VERSION` | Lets you A/B test Freedreno vs. Zink (`MESA_LOADER_DRIVER_OVERRIDE=zink`), `TU_DEBUG=noubwc`, and XWayland vs. Wayland GLFW backends, verifying direct DRM scanout via `drm_info`.

 |
| **Gamepad & Audio** | Polls GLFW gamepad axes/buttons (displaying live state on-screen) and plays a short OpenAL test tone on button press | Verifies Steam Input / InputPlumber virtual controllers and ARM64 OpenAL work cleanly after stripping x86 `LD_PRELOAD`.

 |
| **Steamworks4j JNI + DLL/SO** | Calls `SteamAPI.loadLibraries()` and `SteamAPI.init()`, queries `SteamUser.getSteamID()` / `SteamApps.getAppBuildId()`, and displays PASS/FALLBACK status on-screen | Isolates the hardest part of the project—compiling ARM64 `libsteamworks4j.so`, testing the v0.1 local stub, and later stress-testing the v0.2 FEX IPC proxy—with a 1-second edit-compile-run loop. |
| **Watchdog Fault Injection** | Supports CLI flags like `--crash-early` or `--bad-jni` | Lets you test `armada-native-swap`'s 10-second crash watchdog and automatic fallback to FEX deterministically. |

### Why This Speeds Up Development

* **Sub-second feedback loop:** Rebuilding `necesse-probe.jar` or a C/C++ `libsteam_api.so` shim and re-launching inside Armada Game Mode takes ~1–2 seconds instead of waiting for *Necesse*'s full asset loader.
* **Zero ambiguity on failures:** If `necesse-probe` renders at 120 FPS on direct scanout with working gamepad input and Steamworks init, any remaining issue on real *Necesse* is immediately narrowed down to game-specific CLI flags, save paths, or extra native libraries.
* **Built-in CI / regression harness:** Packaging `necesse-probe` with an x86_64 JRE inside `mock-depot/` lets you test the entire `armada-native-swap` fingerprinter and fallback path without needing copyrighted game files.

---

## 5. Deep Dive: The Four Engineering Challenges

### 5.1 Steamworks4j & Missing ARM64 `libsteam_api.so`

*Necesse* talks to Steam via `steamworks4j` (Java JNI) backed by Valve's C++ `libsteam_api.so`.

* **v0.1 (Stub / Local Mode — validated first in `necesse-probe`):** Compile `libsteamworks4j.so` for `aarch64` against the exact `steamworks4j` version discovered in Phase 0, linked to a lightweight open-source local stub (or graceful init failure if *Necesse* supports offline startup). Unlocks full native ARM64 single-player and LAN play immediately.
* **v0.2 (Out-of-Process IPC Proxy — validated first in `necesse-probe`):** Run a tiny x86_64 helper daemon (`steam-api-proxy-x86_64`) under FEX that loads Valve's real x86_64 `libsteam_api.so`, bridged over a Unix domain socket to our native ARM64 `libsteam_api.so` shim. Gameplay stays 100% native ARM64 while Steam lobbies, achievements, and Workshop stay functional.

### 5.2 Save-Data & Mod Directory Continuity

Switching between Proton (Windows depot at `<steamapps>/compatdata/1169040/pfx/drive_c/users/steamuser/AppData/Roaming/Necesse/`) and native Linux (`~/.config/Necesse/`) must never split or lose worlds. Before launch, `armada-native-swap` inspects modification timestamps on both paths, takes a lightweight backup if needed, and maps *Necesse*'s data directory so both native ARM64 and FEX fallback launches share one canonical save tree.

### 5.3 OpenGL on Adreno 740 / 830 (Freedreno vs. Zink + Turnip)

`necesse-probe` will be used to benchmark both Mesa OpenGL paths on **Adreno 830** (Odin 3) and **Adreno 740** (Retroid Pocket 6): native Freedreno Gallium OpenGL vs. Zink over Mesa Turnip (`MESA_LOADER_DRIVER_OVERRIDE=zink`), along with `MESA_GLTHREAD=true`, `MESA_SHADER_CACHE_MAX_SIZE=4G`, and `TU_DEBUG=noubwc` if A8xx UBWC modifier mismatches break Gamescope direct scanout.

### 5.4 Gamescope Windowing, Direct Scanout & Controller Input

Inside Armada's Game Mode (`gamescope-session-plus@steam.service`), the wrapper avoids spawning a nested `gamescope` instance, keeps MangoHud hidden by default (`no_display`), strips x86 `LD_PRELOAD` entries before `exec`ing ARM64 `java`, and pins GLFW's display backend (`x11` via XWayland if native Wayland breaks fullscreen promotion) so the OpenGL swapchain stays on zero-copy `msm` DPU direct scanout.

---

## 6. Revised Phased Implementation Roadmap

### Phase 0: Target Reconnaissance on Real *Necesse* (Days 1–2)

*(Promoted from the old Section 7 so it drives everything downstream)*
Run an inspection script against your Steam *Necesse* installation to record a concrete **Target Spec**:

1. **Depot & Launch Contract:** Confirm whether Armada downloads the Linux x86_64 or Windows depot by default, and capture the exact launcher script / JVM flags (`-Xmx`, GC flags, main class, `--datadir` / `--nosteam` support).
2. **Exact Dependency Matrix:** Extract the bundled JRE version, exact LWJGL 3.3.x patch version and module list (`glfw`, `opengl`, `openal`, `stb`, etc.), and exact `steamworks4j` version + JNI symbol table (`nm -D` / `objdump -T`).
3. **Native Loading Pattern:** Verify whether *Necesse* extracts natives from JARs to `/tmp` at startup or loads them from an unpacked directory, and test how it behaves when `SteamAPI.init()` returns false.

### Phase 1: Build & Validate `necesse-probe` (Days 3–7)

* Create `probes/necesse-probe/` pinned to the exact JDK, LWJGL, and `steamworks4j` versions captured in Phase 0.
* Package `mock-depot/` with an x86_64 JRE so `necesse-probe` runs first under FEX-Emu (establishing a baseline) and then natively under ARM64 OpenJDK 17 + ARM64 LWJGL + your ARM64 `libsteamworks4j.so` stub.
* Validate all four subsystems on Armada OS (Odin 3 / Retroid Pocket 6): OpenGL rendering, `drm_info` direct scanout verification, GLFW gamepad + OpenAL audio, and `steamworks4j` JNI init.



### Phase 2: Manual Native Launch of Real *Necesse* (Week 2)

* Apply the exact ARM64 runtime bundle and environment variables proven on `necesse-probe` to the untouched Steam `Necesse.jar` via a minimal shell harness.
* Verify menus, world loading, controller input, audio, and save continuity.
* Run initial FEX vs. Native ARM64 benchmarks (cold launch time, late-game 25+ settler CPU stress test, 60 FPS wattage soak test, `perf` flamegraphs, and `mangoapp` CSV frametimes with HUD hidden).



### Phase 3: Production `armada-native-swap` Binary & Watchdog (Weeks 3–4)

* Implement `armada-native-swap` in Rust or Go: fingerprinter, runtime cache resolver, canonical save bridge, `LD_PRELOAD` sanitizer, and 10-second crash watchdog with automatic FEX fallback.
* Use `necesse-probe` (including `--crash-early` and `--bad-jni` fault flags) as the automated test suite for the wrapper before wiring it into Steam launch options / `/usr/libexec/armada/armada-game-launch`.



### Phase 4: Steamworks IPC Bridge & Armada Integration (Weeks 5–6)

* Prototype `steam-api-proxy-x86_64` + the ARM64 `libsteam_api.so` shim against `necesse-probe` first—verifying real SteamID retrieval, achievement calls, and lobby creation—then switch real *Necesse* onto the proxy.
* Align the manifest format with `/etc/armada/game-tweaks.json` so verified native-swap profiles can ship cleanly for Armada OS.



### Phase 5: Generalize to Additional Bytecode Engines (Week 7+)

Reuse the same `probe → manual swap → adapter` pattern for:

* **Other Java / LWJGL games:** *Slay the Spire*, *Project Zomboid*, *Songs of Syx*, *Starsector*.
* **LÖVE2D:** *Balatro* (native ARM64 `love` running `Balatro.exe`).
* **.NET / FNA / MonoGame:** *Stardew Valley*, *Celeste*, *Terraria*.
* **Unity 6 (`6000.0.x`) Mono:** *Core Keeper*, *Hollow Knight: Silksong* (OverlayFS swap of Windows ARM64 `UnityPlayer.dll` + `mono-2.0-bdwgc.dll`).