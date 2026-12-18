# Plan: `steamos` Ingress Module for Machlator (JVM SteamOS Games on ARM64, and Future Mono/FNA)

> **Status:** Implementation plan (supersedes the standalone `nativizer` wrapper).  
> **Audience:** Engineers and coding agents working on `K1rAQu/Machlator` (`mac-experiment/machlator/`).  
> **Goal:** Let a player on an ARM64 Linux handheld (Armada OS / SteamOS on AYN Odin 3, Steam Frame, etc.) pick a Machlator compatibility tool in Steam and run **Linux/SteamOS JVM games** (starting with **Necesse** and **Space Haven**, later **Songs of Syx**, **Slay the Spire**, and eventually **Mono/FNA** titles) **natively on ARM64 with zero FEX emulation** — while cleanly failing early with a clear message if a selected game contains unswappable Intel/x86 native binaries that belong on FEX instead.

---

## 0. Why This Exists & What We Learned from `nativizer`

The standalone `nativizer` Rust experiment proved the mechanics and produced working ARM64 native runs of **Necesse** (`1169040`) and **Space Haven** (`979110`) (plus **Songs of Syx Demo** `1279600` and Windows-only **Eden Crafters** `2570210`). However, maintaining a separate Rust launch-option wrapper (`nativizer %command%`) is strictly worse UX and engineering than integrating a **`steamos` ingress module** into Machlator:

1. **UX:** Users already select **Machlator** in Steam's *Properties → Compatibility*. Requiring per-game Launch Options (`nativizer %command%`) and separate payload installers does not scale; a Steam compatibility tool "just works" from the Compatibility dropdown.
2. **Infrastructure Machlator already has:**
   - Steam compatibility tool packaging (`linux/steam/compatibilitytool.vdf`, `toolmanifest.vdf`, `machlator-tool`, `linux/build_linux.py --package`, CI workflow `.github/workflows/linux-steam-tool.yml`).
   - Host-side `libxcb`, SDL2 gamepad handling, `host_net` (`dlopen("libcurl.so.4")` + `dlopen("libcrypto.so.3")`), and Steam Cloud / Auto-Cloud plumbing (`linux/host/host_cloud.cpp`, `host_autocloud.cpp`).
   - OpenGL-over-host-EGL (PR `#77`, `runtime/graphics/gl/`) and the ARM64 JVM bring-up done for **Project Zomboid** (`patches/common/` + `patches/jvm/`).
   - Clean separation between the macOS Mach-O runtime (`runtime/`) and the Linux Steam host (`linux/host/`), with host-runnable tests (`linux/tests/cloud_test.sh`, `tests/test_loader/`).

### 0.1 Crucial Architectural Clarification: Native Linux ARM64 JVM vs. macOS Mach-O JVM

**Read this carefully before writing any code.** There are **two** distinct execution paths for Java games inside Machlator:

| Path | Depot downloaded by Steam | JVM binary | Graphics / Audio / Input | Steamworks | When to use |
| --- | --- | --- | --- | --- | --- |
| **A. Existing Machlator (`from_oslist: macos`)** | macOS `.app` bundle (arm64/universal) | Bundled macOS arm64 Mach-O JVM (`Contents/PlugIns/jre-aarch64`) loaded by Machlator's Mach-O loader | Machlator Darwin/ObjC/AppKit/OpenGL→EGL/IOKit shims | `steam_bridge.cpp` (`libsteam_api.dylib` → host `linuxarm64/steamclient.so`) | macOS arm64 games like Project Zomboid (`108600`), No Man's Sky (`275850`). Only works when the game ships an **arm64 macOS depot**. |
| **B. New `steamos` ingress (`from_oslist: linux`)** | **Linux / SteamOS depot** (x86_64 bundled JRE + platform-independent `.jar`s) | **Native Linux `aarch64` glibc OpenJDK** (e.g. Temurin 17 / 21), launched directly as a normal Linux process | **Direct native Linux ARM64** LWJGL / LibGDX / OpenGL (Mesa Zink/Turnip) / OpenAL / GLFW / X11-XWayland — **zero Darwin/ObjC/Mach-O translation overhead** | **Native Linux `aarch64` `libsteam_api.so` (Valve SDK 1.64) + `aarch64` `libsteamworks4j.so`** talking directly to host `~/.steam/sdkarm64/steamclient.so` | SteamOS/Linux JVM games (**Necesse**, **Space Haven**, **Songs of Syx**, **Slay the Spire**, etc.) — many lack an arm64 macOS depot, and running their Linux depot natively on Linux ARM64 avoids both FEX and Darwin translation. |

**Why Path B is the right design for SteamOS JVM games:**

1. **Steam's `compatibilitytool.vdf` contract:** Machlator's existing entry declares `"from_oslist" "macos"`, which causes Steam to download macOS depots. To receive **Linux/SteamOS** depots (such as Necesse Linux depot `1169045` or Space Haven Linux depot) when the user picks the compatibility tool, Steam needs an entry with `"from_oslist" "linux"` and `"to_oslist" "linux"`.
   - Ship a second entry (`machlator-steamos`: `"Machlator (SteamOS native ARM64)"`) in the **same** `machlator-linux-arm64.tar.gz` package pointing at the **same** `machlator` binary, AND let `machlator` auto-detect macOS vs. SteamOS from the target path/files (`.app`/Mach-O vs. ELF/Java/`config.json`).
   - Do **not** merge them into a single `"from_oslist" "macos,linux"` entry: when a game has *both* macOS and Linux depots, Steam's depot choice becomes ambiguous and would break players who explicitly want the macOS arm64 Metal build.
2. **Zero translation tax:** For a Linux JVM depot, the bytecode (`.jar`) is already cross-platform and native Linux ARM64 OpenJDK, LWJGL, LibGDX, OpenAL, and Valve `libsteam_api.so` / `steamclient.so` all exist. Running directly on a native Linux `aarch64` JVM removes both FEX **and** Mach-O/Darwin/CGL overhead.
3. **Why not load Linux depots with Machlator's Mach-O loader?** Linux depots ship **ELF x86_64** binaries (`jre/bin/java`, `spacehaven`), not Mach-O arm64 binaries. Machlator's Mach-O loader cannot load ELF or x86_64 code.
4. **Shared Intel Binary Preflight:** Both ingress paths share the **Intel Binary Preflight** (§4), failing fast (<200 ms) with a clear message recommending FEX / Proton whenever the game relies on unswappable x86/x86_64 native binaries.


---

## 1. Hard-Won Facts from Prior `nativizer` Experiments (Do Not Re-Discover These)

Every fact below was empirically verified against real Steam depots in this repository (`swapper/src/`, `doc/plans/target-spec-necesse.md`, `doc/plans/target-next-java.md`, `doc/plans/steamworks4j.md`, `doc/plans/steamframe.md`, `doc/plans/steamworks-arm64-recon.md`).

### 1.1 Validated Target Games (v1 Scope)

#### Target 1: Necesse (`SteamAppId = 1169040`)
- **Depot:** Linux x86_64 depot `1169045`, build `27112537` (game `1.4.0`), installdir `Necesse`.
- **Steam launch command:**
  ```text
  <install>/./jre/bin/java \
    -XX:+UnlockExperimentalVMOptions -XX:+UseG1GC -XX:+ExplicitGCInvokesConcurrent \
    -XX:G1NewSizePercent=20 -XX:G1ReservePercent=20 -XX:MaxGCPauseMillis=50 \
    -XX:G1HeapRegionSize=32M -Xms512m -Xmx4G -jar Necesse.jar
  ```
  Working directory **must** be `<install>`. Game args (`-datadir <path>`, `-disablemods`) go **after** `Necesse.jar` (single dash, never `--datadir`).
- **Bundled JRE:** Eclipse Temurin `17.0.21.1+2` (`linux-amd64`, glibc, HotSpot, JRE with `java.desktop`, `jdk.unsupported`, `java.management`, `jdk.zipfs`, `jdk.localedata`, `jdk.charsets`, `java.prefs`, `jdk.crypto.ec`).
- **Required ARM64 JRE:** Temurin **17** `aarch64` glibc (`17.0.21.1+2` pinned; SHA-256 `ed968eb2cde06ba38c3d957956cab7faced9181aaeebed4904f89e2e6efa8d11`).
- **LWJGL:** `3.4.1` (runtime string `3.4.1+2`), modules `lwjgl`, `glfw`, `opengl`, `openal`, `stb`. Depot ships `linux/x64` natives ONLY (`lib/lwjgl-*-3.4.1-natives-linux.jar`), **no** `linux-arm64` jars. Must stage ARM64 `liblwjgl.so`, `libglfw.so`, `liblwjgl_opengl.so`, `libopenal.so`, `liblwjgl_stb.so` on `-Dorg.lwjgl.librarypath=<staged>` and `-Djava.library.path=<staged>`.
- **Steamworks:** Custom **`steamworks4j-1.10.2-FAIR.jar`** in `lib/` (369 `Java_*` JNI exports vs. upstream 1.10.0's 351: **18 FAIR-only functions** + 2 changed `SteamUGC` signatures without `includeLocallyDisabled`).
  - **No offline mode:** If `SteamAPI.init()` returns `false`, Necesse prints `Could not load platform`, opens a Swing `NoticeJFrame("steamfailed")`, throws an NPE in `SteamStatsProvider.dispose`, and **hangs forever** (never exits).
  - **Working ARM64 solution (proven on Steam Frame):** `steamworks4j-build/build.sh --variant fair-1.10.2` builds `libsteamworks4j.so` (all 369 exports, linked `-Wl,-rpath,'$ORIGIN'`) paired with Valve's official **Steamworks SDK 1.64 `linuxarm64` `libsteam_api.so`** (SHA-256 `179bfb241de94c0320755b558d91edb0004f72d98bf7ad6f1147f9ada835dcbc`).
  - **Dual staging requirement:** Put both `libsteamworks4j.so` and `libsteam_api.so` in **both** `<staged>/libs` (`-Dorg.lwjgl.librarypath` / `-Djava.library.path`) **and** LWJGL's shared extraction dir `${TMPDIR:-/tmp}/lwjgl_${USER}/3.4.1+2/arm64/` so `GameSteamLibraryLoader` finds them before jar extraction.
- **Saves:** `~/.config/Necesse/` (Steam Linux client already handles Linux Steam Cloud for Linux depots).
- **Known quirks:**
  - Necesse refuses to start (shows a modal dialog) if it finds a recent `hs_err_pid*.log` in `<install>`.
  - OpenAL Soft teardown sometimes SIGSEGVs on exit after a healthy run (harmless to gameplay, worth logging).
  - `LD_PRELOAD` (x86 Steam overlay hooks) and `LD_LIBRARY_PATH` (x86 Steam runtime) **must be stripped** before execing ARM64 `java`.

#### Target 2: Space Haven (`SteamAppId = 979110`)
- **Depot:** Linux x86_64, build `23680735`, installdir `SpaceHaven`.
- **Launcher kind:** **Packr** native binary (`spacehaven`, x86_64 ELF) + `config.json`:
  ```json
  {
    "classPath": ["spacehaven.jar"],
    "mainClass": "fi.bugbyte.spacehaven.steam.SpacehavenSteam",
    "vmArgs": ["-Xmx4G"]
  }
  ```
- **Bundled JRE:** Zulu Java `8.0.472` (`amd64`). **Runs cleanly on ARM64 Java 17** (with a newer GC).
- **Framework:** **LibGDX 1.12.1** + LWJGL `3.3.6-snapshot`, all packed into one fat `spacehaven.jar` (193 MB).
- **Critical LibGDX quirk:** `spacehaven.jar` already contains `linux/arm64/org/lwjgl/*` AND `libgdxarm64.so` + `libgdx-freetypearm64.so`! **However**, `MainClass.loadNativesExtracted()` disables LibGDX's arch-aware `SharedLibraryLoader` and explicitly asks LWJGL for **`gdx64`** and **`gdx-freetype64`** (expecting `libgdx64.so` and `libgdx-freetype64.so`).
  - **Fix (proven in `nativizer`):** Extract `libgdxarm64.so` and `libgdx-freetypearm64.so` directly from `spacehaven.jar` (or payload cache), **alias/copy** them as **`libgdx64.so`** and **`libgdx-freetype64.so`** into `<staged>/libs`, and pass `-Djava.library.path=<staged>/libs -Dorg.lwjgl.librarypath=<staged>/libs -cp <staged>/libs:spacehaven.jar fi.bugbyte.spacehaven.steam.SpacehavenSteam`.
- **Steamworks:** Bundled inside `spacehaven.jar` as upstream **steamworks4j `1.10.0`** (x86-only `.so`s, 351 exports). Needs ARM64 `libsteamworks4j.so` (`upstream-1.10.0` variant) + `libsteam_api.so` staged in `<staged>/libs` (plus `libsteamworks4j64.so` / `libsteam_api64.so` aliases if needed).

#### Target 3 (Stretch / Generality Proof): Songs of Syx Demo (`1279600`) & Full (`1162750`)
- **Depot:** Build `21240577`, Packr binary `songsofsyx` + `config.json` (`mainClass: init.MainLaunchLauncher`, `classPath: ["SongsOfSyx.jar"]`, `vmArgs: ["-Xmx1G"]`).
- **JRE:** Bundled **Java 21.0.9** (`jre/release` omits `OS_ARCH`, so arch must fall back to ELF `e_machine` of `jre/bin/java`). Requires ARM64 Java 21.
- **LWJGL:** Fat `SongsOfSyx.jar` already bundles `META-INF/linux/arm64/*.so` — zero LWJGL payload download needed.



### 1.2 Key `nativizer` Lessons That Must Carry Over

1. **Official Valve `linuxarm64` `libsteam_api.so` exists since SDK 1.63 (pin 1.64):** 4 KB page size, exact interface parity with Necesse's x86 lib, exports all 14 `SteamAPI_*`/`SteamInternal_*` symbols that `libsteamworks4j.so` imports. Never commit Valve's proprietary binary to git.
2. **Keep real Linux `HOME` for SteamOS games:** Armada OS and Steam Frame ship an ARM64 Steam client with `~/.steam/sdkarm64 -> ~/.local/share/Steam/linuxarm64` (`steamclient.so`). Unlike Machlator's macOS mode (which redirects `HOME` to `<data>/home`), **SteamOS ingress must keep real `HOME`** so native `libsteam_api.so` finds `~/.steam/sdkarm64/steamclient.so`, games find `~/.config/<Game>`, and Steam Linux Cloud works natively.
3. **Strip x86 `LD_PRELOAD` and `LD_LIBRARY_PATH`:** Steam injects x86 `gameoverlayrenderer.so` and x86 runtime library paths. Filter `LD_PRELOAD` to keep only verified `EM_AARCH64` ELFs and unset `LD_LIBRARY_PATH`.
4. **Backfill locale properties (`-Duser.language` / `-Duser.country`):** Several Java games NPE in `new Locale(user.language, user.country)` when `LANG` is unset or `C`.
5. **Non-destructive staging:** Never write into `steamapps/common/<Game>`. Stage overrides under `$DATA_DIR/steamos/staged/`.
6. **Handhelds ship no system `java`:** Provision pinned ARM64 Temurin JREs (17, 21) into `~/.local/share/machlator/runtimes/` on first use (with SHA-256 verification).
7. **Watchdog for hung failed launches:** Games like Necesse hang on a hidden Swing dialog if Steamworks fails; monitor child output for fatal markers during the first 15 s and fail cleanly.
8. **Licensing hygiene:** Machlator is MIT; `nativizer` is GPL-3.0. Do **not** copy GPL-3.0 files into Machlator verbatim — re-author/dual-license any ported compat code (e.g. `fair-compat.cpp`, owned by Kevin Hester) cleanly under MIT, and never commit third-party binary `.so`s or Valve SDK binaries to git.

---

## 2. High-Level Architecture: How `steamos` Ingress Fits Into Machlator

Machlator currently has **one** ingress flow in `linux/host/host_main.cpp`:

```text
Steam -> machlator-tool %verb% <target> [args...]
      -> machlator --data <data> <target> [args...]
      -> host_main.cpp: find_bundle(target)  [MUST be a .app bundle]
      -> HostWindow + Mach-O loader + Darwin/ObjC/Metal/GL runtime
```

We add an **Ingress Dispatcher** at the top of `linux/host/host_main.cpp`, **before** `tls_slot_app_ok()`, **before** creating an X11 window, and **before** initializing Darwin/ObjC/Vulkan or macOS cloud sync:

```text
Steam -> machlator-tool %verb% <command> [args...]
      -> machlator [--mode auto|macos|steamos] --data <data> --tool-dir <dir> <command> [args...]
              │
              ▼
    ┌──────────────────────────────────────────────────────────┐
    │ Ingress Dispatcher (linux/host/host_main.cpp)            │
    │                                                          │
    │  1. macOS ingress (--mode macos, or .app / arm64 Mach-O) │
    │     ├─ If x86_64-only Mach-O -> Preflight fail early     │
    │     │   ("Intel-only macOS game; use FEX/Proton")        │
    │     └─ Hand off to existing macOS path (unchanged!)      │
    │                                                          │
    │  2. SteamOS ingress (--mode steamos, or Linux ELF /      │
    │     script / java command / non-.app SteamOS depot)      │
    │     └─ steamos::run_steamos_ingress()                    │
    │         ├─ Step A: Inspect / Fingerprint depot (<20 ms)  │
    │         ├─ Step B: Intel Binary Preflight (§4)           │
    │         │   (detect unswappable x86/x86_64 ELF/PE ->     │
    │         │    fail early & show user message: "use FEX")  │
    │         ├─ Step C: Select Runtime Adapter                │
    │         │   - JvmAdapter (v1: JavaJar, Packr, ShellWrap) │
    │         │   - MonoAdapter (v2 future extension)          │
    │         ├─ Step D: Resolve / Provision ARM64 Runtime &   │
    │         │   Native Payloads (JRE, LWJGL, LibGDX,         │
    │         │   steamworks4j + libsteam_api.so)              │
    │         ├─ Step E: Stage overrides in $data_dir/steamos/ │
    │         │   (depot stays 100% read-only)                 │
    │         ├─ Step F: Sanitize env (strip x86 LD_PRELOAD &  │
    │         │   LD_LIBRARY_PATH; keep real HOME & Steam env) │
    │         └─ Step G: Supervise native aarch64 child        │
    │             (tee logs, watch early failure markers,      │
    │              forward SIGINT/SIGTERM, return exit code)   │
    └──────────────────────────────────────────────────────────┘
```

### Architectural Invariants (Non-Negotiable)

1. **Zero regressions on macOS games:** When the target is a `.app` bundle or arm64 Mach-O, execution flows through the existing `host_main.cpp` code path unchanged.
2. **Android APK build stays untouched:** All SteamOS ingress code lives under `linux/steamos/` (compiled only by `linux/build_linux.py`, **never** added to `android-app/CMakeLists.txt`).
3. **Pure C++20, zero new link-time dependencies in `linux/docker/Dockerfile`:**
   - Reuse Machlator's existing runtime `dlopen("libcurl.so.4")` + `dlopen("libcrypto.so.3")` pattern (`linux/host/host_net.cpp`) for on-demand runtime/payload fetching and SHA-256 checks.
   - Reuse Machlator's existing `runtime/frameworks/zip_extract.cpp` inflate logic (or `dlopen("libz.so.1")`) for ZIP central-directory scanning and extracting `libgdxarm64.so` from fat jars.
   - Use a small self-contained JSON helper (100 lines, like `swapper/src/main.rs`) for Packr `config.json`.
4. **Host-runnable unit tests in CI:** Every pure logic module compiles and passes tests natively on `x86_64` Linux via `sh linux/tests/steamos_test.sh` (identical in style to `linux/tests/cloud_test.sh`), wired into `.github/workflows/linux-steam-tool.yml`.


---

## 3. Steam Compatibility Tool Integration (`linux/steam/`)

### 3.1 `compatibilitytool.vdf` Layout

When Steam launches a Linux game with a compatibility tool declaring `"from_oslist" "linux"` and `"to_oslist" "linux"`, Steam runs:

```text
<tool>/machlator-tool waitforexitandrun <game_exe_or_script> [game args...]
```

Target `linux/steam/compatibilitytool.vdf`:

```vdf
"compatibilitytools"
{
	"compat_tools"
	{
		"machlator"
		{
			"install_path" "."
			"display_name" "Machlator (macOS arm64)"
			"from_oslist" "macos"
			"to_oslist" "linux"
		}
		"machlator-steamos"
		{
			"install_path" "."
			"display_name" "Machlator (SteamOS native ARM64)"
			"from_oslist" "linux"
			"to_oslist" "linux"
		}
	}
}
```

- **One tarball** (`machlator-linux-arm64.tar.gz`), **one binary** (`machlator`), **one `machlator-tool` script**.
- Picking **Machlator (macOS arm64)** tells Steam to download the macOS depot; picking **Machlator (SteamOS native ARM64)** tells Steam to download the Linux/SteamOS depot.
- **Fallback (verify in M0):** If Steam's Linux client ignores a second key sharing `"install_path" "."` or requires a separate `toolmanifest.vdf`, place `steamos/toolmanifest.vdf` + `steamos/machlator-tool` (passing `--mode steamos` to `../machlator`) and set `"install_path" "steamos"`.

### 3.2 `linux/steam/machlator-tool` Updates

1. Keep existing `getcompatpath` / `getnativepath` / `run` / `waitforexitandrun` handling.
2. Keep `HOME` untouched (real Linux home) and keep `MACHLATOR_STEAM_LIBDIR` detection (`linuxarm64/steamclient.so`).
3. Pass `--tool-dir "$here"` so the `steamos` ingress can find bundled payload dirs relative to the compat tool directory.
4. Keep `exec "$here/machlator" --data "$data" --tool-dir "$here" "$@" > "$data/logs/last-run.txt" 2>&1`.

### 3.3 Exact Command Shapes Steam Passes for Linux Depots

| Game / Layout | Typical `$@` passed to `machlator-tool` | Handling |
| --- | --- | --- |
| **Necesse** (`1169040`) | `<install>/./jre/bin/java -XX:+UnlockExperimentalVMOptions ... -Xmx4G -jar Necesse.jar` | `LauncherKind::kJavaJar`: replace `java` token, inject `-Djava.library.path`/`-Dorg.lwjgl.librarypath`/locale, preserve all JVM & game flags. |
| **Space Haven** (`979110`) | `<install>/spacehaven` | `LauncherKind::kPackr`: parse `<install>/config.json` (`classPath`, `mainClass`, `vmArgs`), launch ARM64 `java`. |
| **Songs of Syx** (`1279600` / `1162750`) | `<install>/songsofsyx` | `LauncherKind::kPackr`: parse `config.json`, require Java 21, launch ARM64 `java`. |
| **Shell-wrapped Java game** (Slay the Spire, Mindustry, etc.) | `<install>/start.sh` | `LauncherKind::kShellWrapper`: `#!` script containing `java ... -jar`/`-cp`. |
| **SLR / wrapper prefix** (if Steam chains one) | `.../_v2-entry-point --verb=waitforexitandrun -- <cmd...>` | Strip leading `waitforexitandrun` / `--` / SLR wrapper tokens before inspecting. |
| **Native x86_64 C/C++ Linux game** | `<install>/Game.x86_64` | No adapter matches + `EM_X86_64` ELF → **Intel Preflight fails early (§4)**. |


---

## 4. Intel Binary Preflight (Fail Early with Clear User Message)

### 4.1 Fast Header Classifier (`linux/steamos/binary_probe.{hpp,cpp}`)

Reads only the first 64 bytes (or fat Mach-O arch records) — <1 ms per file:

```cpp
enum class BinaryArch {
    kNotBinary,     // text, jar, data, script
    kElfAarch64,    // 0x7f ELF, e_machine == 183 (EM_AARCH64)
    kElfX86_64,     // 0x7f ELF, e_machine == 62  (EM_X86_64)
    kElfX86,        // 0x7f ELF, e_machine == 3   (EM_386)
    kMachOArm64,    // Mach-O thin arm64 or fat containing arm64
    kMachOX86Only,  // Mach-O thin x86_64/i386 or fat with NO arm64 slice
    kPeX86,         // MZ/PE i386 (0x014c) or AMD64 (0x8664)
    kPeArm64,       // MZ/PE ARM64 (0xAA64)
    kOtherBinary,
};
```

> **Trap to avoid:** Java `.class` files start with `0xCAFEBABE` — identical to Mach-O Fat magic! Check `be32(head + 4) <= 30` (Java class major versions are `>= 45`), just like `runtime/game/program_image.cpp:88`.

### 4.2 Replaceable vs. Unswappable Intel Binaries

**Crucial:** Valid SteamOS JVM games **always** contain Intel binaries (e.g. Necesse's `jre/bin/java` x86_64 ELF, Space Haven's `spacehaven` Packr x86_64 ELF). A naive "reject any x86 ELF" check would break every target game.

The preflight therefore runs **after** fingerprinting and adapter matching, walking the game directory (bounded: depth ≤ 3, max 500 entries, skipping `data/`, `res/`, `assets/`, `saves/`, `locale/`, `mods/`):

| Category | Examples | Preflight Verdict |
| --- | --- | --- |
| **1. Bundled runtime binaries replaced by our adapter** | `jre/**`, `jdk/**`, `runtime/**` (under `JvmAdapter`); Packr launcher binary paired with `config.json`; future `MonoKickstart` / `libmono*` (under `MonoAdapter`) | **Allowed (replaceable)** |
| **2. Standard middleware with ARM64 overrides** | `liblwjgl*.so`, `libglfw.so`, `libopenal.so`, `libgdx*.so`, `libsteam_api*.so`, `libsteamworks4j*.so` | **Allowed (replaceable)** |
| **3. Game-specific / proprietary Intel native binaries** | Main `EM_X86_64`/`EM_386` executable with no matching bytecode adapter; custom JNI `.so` (`libfmod*.so`, `libRakNet*.so`, `libPZ*.so`, `libUnityPlayer.so`, etc.) with no `aarch64` sibling and no override | **FAIL EARLY → Recommend FEX** |
| **4. Intel-only macOS `.app` (macOS ingress)** | `CFBundleExecutable` is `kMachOX86Only` | **FAIL EARLY → Recommend FEX / Proton** |
| **5. Windows PE binary without a supported profile** | Target is `kPeX86` `.exe` | **FAIL EARLY → Recommend Proton + FEX** |

### 4.3 User-Facing Error Message & Exit Code

Structured result:
```cpp
struct PreflightResult {
    bool ok = false;
    std::string reason_code;       // "intel-native-game", "intel-custom-native-lib", "intel-only-macos", "unsupported-windows-exe"
    std::string title;
    std::string user_message;
    std::vector<std::string> offending_binaries;  // relative paths + arch, max 5
};
```

Standard `user_message` template:
```text
This game contains Intel (x86_64) native binaries that Machlator cannot run natively on ARM64:
  - MyGame.x86_64 (Linux x86_64 executable)
  - lib/libfmodstudio.so (Linux x86_64 shared library)

You are better off using the FEX emulator (default Steam / Proton compatibility tool) for this game.
In Steam: Properties -> Compatibility -> uncheck "Force the use of a specific Steam Play compatibility tool" (or pick Proton / FEX).
```

Delivery so the user actually sees it in Gamescope Game Mode:
1. Log full report to `stderr` (`$data/logs/last-run.txt`) and `$data/logs/steamos-last-run.log`.
2. When `DISPLAY` is set and `MACHLATOR_NO_UI != 1`: run `zenity --error` / `kdialog --error` if present, otherwise open a minimal built-in `libxcb` message window (Machlator already links `-lxcb`; ~60 lines of X11 text drawing, dismissible by any key/click or 12 s timeout).
3. Exit with code **`78` (`EX_CONFIG`)** so tests and Steam distinguish a clean preflight refusal from a crash.


---

## 5. Module Layout & Detailed Component Design

Everything new lives in `linux/steamos/` (compiled only for Linux via `linux/build_linux.py`) plus minimal hooks in `linux/host/host_main.cpp`, `linux/steam/`, and `linux/tests/`:

```text
machlator/
├── linux/
│   ├── build_linux.py                 # Include linux/steamos/*.cpp, package updated VDF
│   ├── host/
│   │   └── host_main.cpp              # Dispatch to steamos::run_steamos_ingress() before macOS path
│   ├── steam/
│   │   ├── compatibilitytool.vdf      # Add machlator-steamos ("from_oslist" "linux")
│   │   └── machlator-tool             # Pass --tool-dir "$here"
│   ├── steamos/                       # NEW: SteamOS native ARM64 ingress module
│   │   ├── steamos_ingress.hpp/.cpp   # Entry point, SteamosAdapter, JvmAdapter, supervisor
│   │   ├── binary_probe.hpp/.cpp      # Fast ELF / Mach-O / PE header classifier
│   │   ├── preflight.hpp/.cpp         # Intel binary scanner + error report builder
│   │   ├── zip_scan.hpp/.cpp          # ZIP central-dir reader + single-entry extractor
│   │   ├── packr_config.hpp/.cpp      # Packr config.json parser (mainClass, classPath, vmArgs)
│   │   ├── fingerprint.hpp/.cpp       # Inspect depot: JRE, jars, LWJGL, LibGDX, steamworks4j
│   │   ├── profiles.hpp/.cpp          # Verified game profiles (Necesse, Space Haven, Songs of Syx)
│   │   ├── runtime_resolver.hpp/.cpp  # Find or provision ARM64 JREs (Temurin 17, 21)
│   │   ├── payload_stage.hpp/.cpp     # Stage ARM64 LWJGL / LibGDX (+ gdx64 alias) / Steamworks4j
│   │   ├── env_sanitize.hpp/.cpp      # Filter LD_PRELOAD, unset LD_LIBRARY_PATH, locale, argv build
│   │   └── error_dialog.hpp/.cpp      # zenity/kdialog + built-in XCB fallback message window
│   └── tests/
│       ├── steamos_test.sh            # Host-runnable unit + mock-depot tests (wired into CI)
│       └── steamos_test.cpp
└── tools/
    └── steamos/
        ├── fetch_jvm_payloads.sh      # Fetch LWJGL / LibGDX payloads (adapted from bin/fetch-payloads.sh)
        └── build_steamworks4j.sh      # MIT-clean ARM64 libsteamworks4j.so builder (fair-1.10.2, upstream-1.10.0)
```

> **Note on `zip_scan.cpp`:** Inspect Machlator's existing `runtime/frameworks/zip_extract.cpp` first — it already provides dependency-free ZIP/inflate support that can be reused (or use `dlopen("libz.so.1")`) so `linux/docker/Dockerfile` needs zero new packages.

### 5.1 Detailed Design of Each Component

#### A. Ingress Detection (`linux/host/host_main.cpp`)
Add CLI flags:
- `--tool-dir DIR` (set by `machlator-tool`)
- `--mode auto|macos|steamos` (default `auto`; env override `MACHLATOR_MODE`)

In `main()`, right after `parse_args()` and **before** `tls_slot_app_ok()` / `find_bundle()` / `HostWindow`:
1. If `--mode steamos` or `MACHLATOR_MODE=steamos` → call `steamos::run_steamos_ingress(...)`.
2. If `--mode macos` or `MACHLATOR_MODE=macos` → run macOS path (with Intel-only Mach-O check).
3. If `auto`:
   - If `!find_bundle(opt.target).empty()` → **macOS path** (check `CFBundleExecutable` via `probe_binary`: if `kMachOX86Only`, fail early via `show_error_dialog()` with exit `78`).
   - Else probe `opt.target` via `steamos::probe_binary(opt.target)`:
     - `kMachOArm64` → **macOS path**.
     - `kMachOX86Only` → fail early via preflight (`"Intel-only macOS binary; use FEX/Proton"`), exit `78`.
     - Anything else (Linux ELF, `#!` script, `java` command, directory without `.app`) → **`steamos` ingress**.

#### B. Fingerprinter (`linux/steamos/fingerprint.{hpp,cpp}`)
Port the proven inspection logic from `swapper/src/main.rs` (`fingerprint_game_dir`):
- Resolve `game_dir` in order: `STEAM_COMPAT_INSTALL_PATH` → parent of `-jar <file>` → parent of `argv[0]` (walking up from `jre/bin/java` or `jdk/bin/java` to `<install>`) → `getcwd()`.
- Resolve `appid` from `SteamAppId` / `SteamGameId` / `STEAM_COMPAT_APP_ID`.
- Detect `LauncherKind`: `kJavaJar` (`java` in argv), `kPackr` (valid `<game_dir>/config.json`), `kShellWrapper` (`#!` script invoking `java`), or `kUnknown`.
- Read `<game_dir>/jre/release` (fallback `jdk/release`); if `OS_ARCH` is absent, read ELF `e_machine` of `jre/bin/java`.
- Scan `<game_dir>/lib/*.jar`: extract `lwjgl_version`, `lwjgl_arm64_bundled` (`*-natives-linux-arm64.jar`), `libgdx` + `libgdx_version`, `steamworks4j` (preserving suffixes like `1.10.2-FAIR`).
- Scan `main_jar` central directory (via `zip_scan.cpp`, <5 ms): detect `org/lwjgl/`, `com/badlogic/gdx/`, `com/codedisaster/steamworks/`, `linux/arm64/*.so` / `META-INF/linux/arm64/*.so`, `libgdxarm64.so` + `libgdx-freetypearm64.so`.

#### C. Verified Profiles & Generic JVM Policy (`linux/steamos/profiles.{hpp,cpp}`)

| AppID | Name | Launcher | Required Java | Framework | Native Overrides | Steamworks4j Variant |
| --- | --- | --- | --- | --- | --- | --- |
| `1169040` | Necesse | `JavaJar` | `17` | `Lwjgl` | `lwjgl` (detected version, e.g. `3.4.1`) | `fair-1.10.2` (auto-detected from jar) |
| `979110` | Space Haven | `Packr` | `17` (runs Java 8 bytecode) | `LibGdx` | `libgdx` (`1.12.1`, extract from `spacehaven.jar` or cache + `gdx64` aliases) | `upstream-1.10.0` (bundled in fat jar) |
| `1279600` / `1162750` | Songs of Syx (Demo / Full) | `Packr` | `21` | `Lwjgl` | None needed (jar bundles `META-INF/linux/arm64/*.so`) | `upstream-1.10.0` (if used) |

- **Pin on ABI, not Steam `buildid`:** Unlike `nativizer` (which aborted on any `buildid` bump), log `buildid` for diagnostics and gate on actual ABI readiness (main jar present, LWJGL/LibGDX/Steamworks ARM64 natives resolvable, Intel Preflight clean). Minor game patches keep working without breaking users.
- **Generic unknown JVM games:** Allowed automatically if they pass Intel Preflight (pure Java + bundled/cached ARM64 natives + no unswappable `.so`s).


#### D. ARM64 Runtime Resolver & Provisioner (`linux/steamos/runtime_resolver.{hpp,cpp}`)
Search order for an `EM_AARCH64` JRE with `java_major >= required_java`:
1. `MACHLATOR_JAVA` env override (validated as `kElfAarch64`).
2. `$TOOL_DIR/runtimes/*/bin/java`.
3. `$XDG_DATA_HOME/machlator/runtimes/*/bin/java` (default `~/.local/share/machlator/runtimes/`).
4. `$XDG_DATA_HOME/nativizer/runtimes/*/bin/java` (reuses already-provisioned dev JREs).
5. System `$JAVA_HOME/bin/java` or `PATH` `java` (only if `kElfAarch64` and `major >= required_java`).

**On-demand provisioning (makes "just work" real on handhelds with no system JVM):**
- If missing and `MACHLATOR_OFFLINE != 1`, download pinned Adoptium Temurin ARM64 Linux JRE via `dlopen("libcurl.so.4")` (reusing `linux/host/host_net.cpp` pattern), verify exact SHA-256 via `dlopen("libcrypto.so.3")`, extract via `tar -xzf` into a `.tmp` dir and atomically `rename()` to `~/.local/share/machlator/runtimes/temurin-<ver>-aarch64/`.
- **Pinned Java 17** (verified in `tools/target/remote/provision-java.sh`):
  - Release: `17.0.21.1+2`
  - URL: `https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.21.1%2B2/OpenJDK17U-jre_aarch64_linux_hotspot_17.0.21.1_2.tar.gz`
  - SHA-256: `ed968eb2cde06ba38c3d957956cab7faced9181aaeebed4904f89e2e6efa8d11`
- **Pinned Java 21:** Pin latest Adoptium Temurin 21 GA `aarch64_linux_hotspot` JRE + SHA-256 during M2/M3.

#### E. Native Payload Staging (`linux/steamos/payload_stage.{hpp,cpp}`)
Stage all ARM64 overrides into `$DATA_DIR/steamos/staged/libs/` (never touching `<game_dir>`), checking `probe_binary(p) == kElfAarch64` on every staged `.so`:

1. **LWJGL ARM64 natives:**
   - Skip if `fingerprint.lwjgl_arm64_bundled == true`.
   - Search: `MACHLATOR_LWJGL_LIBS` → `$XDG_DATA_HOME/machlator/payloads/lwjgl/<ver>/linux-arm64/` → `$TOOL_DIR/payloads/lwjgl/<ver>/linux-arm64/` → `$XDG_DATA_HOME/nativizer/{payloads,native-overrides}/lwjgl/<ver>/linux-arm64/`.
   - **On-demand Maven Central fetch:** If missing and online, download `org.lwjgl:lwjgl-{,glfw,opengl,openal,stb}:<ver>:natives-linux-arm64.jar` from `https://repo1.maven.org/maven2`, extract `*/arm64/*.so` into `~/.local/share/machlator/payloads/lwjgl/<ver>/linux-arm64/`, verify `EM_AARCH64`.
2. **LibGDX ARM64 natives + `gdx64` aliases:**
   - If `fingerprint.libgdx`:
     - If `main_jar` already contains `libgdxarm64.so` (Space Haven does!), **extract `libgdxarm64.so` and `libgdx-freetypearm64.so` directly from `main_jar`** into `$DATA_DIR/steamos/staged/libs/` (zero download needed!).
     - Else resolve from `payloads/libgdx/<ver>/linux-arm64/` (or fetch `gdx-platform-<ver>-natives-desktop.jar` + `gdx-freetype-platform-<ver>-natives-desktop.jar` from Maven Central).
     - Copy/alias `libgdxarm64.so` → **`libgdx64.so`** and `libgdx-freetypearm64.so` → **`libgdx-freetype64.so`** when `profile.libgdx_aliases` is true (or for all LibGDX games).
3. **Steamworks4j + Valve `libsteam_api.so` (`linuxarm64`):**
   - `libsteamworks4j.so` (MIT + MIT-relicensed `fair-compat.cpp`) can be built by `tools/steamos/build_steamworks4j.sh` and shipped in `$TOOL_DIR/payloads/steamworks4j/<variant>/linux-arm64/` or cached in `$XDG_DATA_HOME/machlator/payloads/steamworks4j/`.
   - `libsteam_api.so` (Valve proprietary SDK 1.64 `linuxarm64`, SHA-256 `179bfb241de94c0320755b558d91edb0004f72d98bf7ad6f1147f9ada835dcbc`) **must NEVER be committed to git or shipped in the release tarball**.
     - **v1 path (proven, zero risk):** Resolve from `MACHLATOR_STEAMWORKS_LIB`, `$XDG_DATA_HOME/machlator/payloads/steamworks4j/sdk-1.64/linux-arm64/libsteam_api.so`, or `$XDG_DATA_HOME/nativizer/...` (fetched per-user on demand with exact SHA-256 check, mirroring how Machlator Android fetches Steam libs per user).
     - **v1.5 follow-up (even cleaner):** `libsteamworks4j.so` only imports **14** C functions from `libsteam_api.so` (`doc/plans/steamworks-arm64-recon.md` §5). A tiny MIT `libsteam_api.so` shim calling `dlopen("$MACHLATOR_STEAM_LIBDIR/steamclient.so")` directly (like `runtime/frameworks/steam_bridge.cpp`) would remove the Valve SDK download completely.
   - **Dual-location staging for Necesse / LWJGL:** Copy `libsteamworks4j.so` + `libsteam_api.so` into **both** `$DATA_DIR/steamos/staged/libs/` **and** `${TMPDIR:-/tmp}/lwjgl_${USER}/${lwjgl_runtime_ver}/arm64/` (e.g. `3.4.1+2/arm64/`).


#### F. Command Reconstruction, Environment Sanitization & Supervision
- **`LauncherKind::kJavaJar` (Necesse):** Replace the `java` argv element with `<arm64_java>`; insert `-Djava.library.path=<staged_libs>`, `-Dorg.lwjgl.librarypath=<staged_libs>`, `-Duser.language=<lang>`, `-Duser.country=<country>` immediately after `java`; prepend `<staged_libs>:` to `-cp`/`-classpath` if present; keep every original JVM flag and trailing game arg; `chdir(game_dir)`.
- **`LauncherKind::kPackr` (Space Haven, Songs of Syx):** Launch `<arm64_java>` with `config.vmArgs`, `-Djava.library.path=<staged_libs>`, `-Dorg.lwjgl.librarypath=<staged_libs>`, locale properties, `-cp <staged_libs>:<config.classPath>`, `<config.mainClass>`, plus any extra args passed to the Packr binary; `chdir(game_dir)`.
- **Environment sanitization (`env_sanitize.cpp`):**
  - Filter `LD_PRELOAD` (colon-separated): keep **only** entries where `probe_binary(entry).arch == BinaryArch::kElfAarch64`; unset if empty.
  - Unset `LD_LIBRARY_PATH`.
  - **Keep real `HOME`** (mandatory for `~/.steam/sdkarm64/steamclient.so`, `~/.config/<Game>`, and Steam Linux Cloud).
  - Keep `SteamAppId`, `SteamGameId`, `SteamClientLaunch`, `SteamEnv`, `SteamOverlayGameId`, `DISPLAY`, `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, `PULSE_SERVER`, `SDL_GAMECONTROLLER_*`, `MESA_*`.
  - Set `MACHLATOR_STEAMOS_ACTIVE=1`, `MACHLATOR_STEAMOS_JAVA=<arm64_java>`.
- **Supervision (`steamos_ingress.cpp`):**
  - `fork()` + `execv()`; set `prctl(PR_SET_PDEATHSIG, SIGTERM)` in the child so Steam stopping Machlator never orphans `java`.
  - Tee child `stdout` + `stderr` to `$data_dir/logs/steamos-last-run.log` and `stderr`.
  - Forward `SIGINT` / `SIGTERM` to the child process group (wait up to 5 s, then `SIGKILL`).
  - **15 s early-failure watchdog:** watch child output for `Could not load platform`, `steamfailed`, `UnsatisfiedLinkError`, `ClassNotFoundException`, `NoClassDefFoundError`, `Error occurred during initialization of VM`. On match, kill hung child (prevents Necesse's `NoticeJFrame` hang), log clear reason, display `show_error_dialog()`, and exit non-zero.
  - Warn (without deleting anything) if `hs_err_pid*.log` exists in `game_dir`.

---

## 6. Future Extension Point: Mono / FNA / .NET Games (v2 — Design Now, Build Later)

Keep `linux/steamos/` structured around a small `SteamosAdapter` interface so future runtime families drop in cleanly without modifying ingress dispatch, preflight, or Steam plumbing:

```cpp
class SteamosAdapter {
public:
    virtual ~SteamosAdapter() = default;
    virtual const char* id() const = 0;                          // "jvm", later "mono", "dotnet"
    virtual bool matches(const DepotFingerprint& fp) const = 0;
    virtual bool is_replaceable_binary(const std::string& rel_path,
                                       BinaryArch arch,
                                       const DepotFingerprint& fp) const = 0;
    virtual int prepare_and_launch(const IngressContext& ctx,
                                   const DepotFingerprint& fp) = 0;
};
```

How future **Mono / FNA** (Terraria, Celeste, Bastion, FEZ, Rogue Legacy, Axiom Verge, Salt and Sanctuary) plugs in later (per `doc/plans/target-terrateria.md` and `doc/plans/target-stardew.md`):
- `MonoAdapter::matches()`: detects `FNA.dll` + `*.exe` + MonoKickstart (`*.bin.x86_64` / `monoconfig`) and explicitly rejects Windows XNA depots.
- `is_replaceable_binary()`: allows `*.bin.x86_64`, `lib64/libmono*`, `lib64/libSDL2*`, `lib64/libFNA3D*`, `lib64/libFAudio*`, `lib64/libtheorafile*`, `libCSteamworks.so`, `libsteam_api.so`, while flagging proprietary x86 middleware (`libfmod*`, `libBink*`) for Intel Preflight rejection.
- `prepare_and_launch()`: resolves pinned ARM64 `mono` (or ARM64 `MonoKickstart`), stages ARM64 `fnalibs` + ARM64 `libCSteamworks.so` + SDK 1.64 `libsteam_api.so`, sets `LD_LIBRARY_PATH=<staged_libs>`, and runs `mono <Game>.exe`.
- `DotNetAdapter` (Stardew Valley mainline, tModLoader): detects `*.runtimeconfig.json` + `MonoGame.Framework.dll`/`FNA.dll`, provisions pinned `.NET 6/8` ARM64 (`DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1`), and runs `dotnet <Game>.dll`.

**Scope guard:** Do **not** implement `MonoAdapter` or `DotNetAdapter` in v1 — only define `SteamosAdapter` and implement `JvmAdapter`.


---

## 7. Step-by-Step Implementation Plan (Milestones for Agents)

Complete and verify each milestone **in order** before starting the next.

> **Repo workflow rule:** Never commit directly on Machlator's `main`. Work on a dedicated feature branch `steamos-ingress` in the Machlator fork (or export numbered patches under `mac-experiment/patches/steamos/`). Keep every commit small, self-contained, and MIT-licensed.

### Milestone M0 — Steam Compat Tool & Environment Verification (On-Device Pre-Check)
**Goal:** Confirm how Armada OS / SteamOS Steam handles `"from_oslist" "linux"` `"to_oslist" "linux"` in `compatibilitytool.vdf` before writing C++.

**Steps:**
1. On `odin3` (or `frame`), create a temporary tool `~/.local/share/Steam/compatibilitytools.d/machlator-steamos-probe/` with:
   - `compatibilitytool.vdf`: `"from_oslist" "linux"`, `"to_oslist" "linux"`, `"display_name" "Machlator SteamOS Probe"`
   - `toolmanifest.vdf`: `"version" "2"`, `"commandline" "/probe-tool %verb%"`
   - `probe-tool`: logs `verb`, `$@`, `pwd`, and filtered `env` (**no PII / SteamIDs**) to `/tmp/steamos-probe.log`, then exits 1.
2. Restart Steam, select `Machlator SteamOS Probe` on **Necesse (`1169040`)** and **Space Haven (`979110`)**, press Play, and inspect `/tmp/steamos-probe.log`.
3. Also test whether **two** entries inside one `compatibilitytool.vdf` (`machlator` + `machlator-steamos` sharing `"install_path" "."`) both appear in Steam's Compatibility dropdown.
4. Record the exact observed `argv` and env vars (especially whether Steam chains `SteamLinuxRuntime` / `pressure-vessel` before our tool) in the PR description, then delete `machlator-steamos-probe/`.

**Exit criteria:** Known-good `compatibilitytool.vdf` layout and exact Steam `argv` for Necesse and Space Haven.

---

### Milestone M1 — Pure-C++ Core Libraries + Host Unit Tests
**Goal:** Build and unit-test all non-launching logic natively on `x86_64` Linux (zero device needed).

**Files to create:**
1. `linux/steamos/binary_probe.{hpp,cpp}` — `probe_binary(path)` classifying ELF (`x86_64`, `i386`, `aarch64`, `ET_EXEC` vs `ET_DYN`), Mach-O (thin + fat, distinguishing Java `.class` `0xCAFEBABE` where `be32(head+4) >= 45`), PE (`i386`, `AMD64`, `ARM64`), and `#!` scripts.
2. `linux/steamos/zip_scan.{hpp,cpp}` — `list_zip_entries(jar, out)` (EOCD + central directory, <5 ms on 193 MB jars) and `extract_zip_entry(jar, entry, dest)` (Store + Deflate reusing `runtime/frameworks/zip_extract.cpp` or `dlopen("libz.so.1")`).
3. `linux/steamos/packr_config.{hpp,cpp}` — parse `<game_dir>/config.json` (`mainClass`, `classPath`, `vmArgs`).
4. `linux/steamos/fingerprint.{hpp,cpp}` — `fingerprint_depot(appid, game_dir, argv)` detecting `LauncherKind`, `jre/release` (+ ELF arch fallback), `lib/*.jar` versions (`lwjgl`, `gdx`, `steamworks4j`), main jar contents (`org/lwjgl/`, `com/badlogic/gdx/`, `com/codedisaster/steamworks/`, `linux/arm64/*.so`, `libgdxarm64.so`), and extra `.so` files.
5. `linux/steamos/profiles.{hpp,cpp}` — static profile table (Necesse `1169040`, Space Haven `979110`, Songs of Syx Demo `1279600`, Songs of Syx `1162750`).
6. `linux/steamos/preflight.{hpp,cpp}` — bounded directory walk (depth ≤ 3, max 500 files, skips asset dirs), calls `SteamosAdapter::is_replaceable_binary()`, fails with `intel-native-game` or `intel-custom-native-lib` and the FEX recommendation message (§4.3).
7. `linux/steamos/env_sanitize.{hpp,cpp}` — `filter_ld_preload_arm64()`, `parse_locale()`, `build_jvm_argv()` for `kJavaJar` and `kPackr`.
8. `linux/tests/steamos_test.sh` + `linux/tests/steamos_test.cpp` — native host test runner covering:
   - Synthetic ELF (`x86_64`, `i386`, `aarch64`), Mach-O (`arm64`, `x86_64`-only, fat), Java `.class` (`0xCAFEBABE`), PE (`x64`), `#!` script.
   - Mock **Necesse** depot → `JvmAdapter` match, preflight PASS, argv keeps all 9 G1GC flags + `-jar Necesse.jar` + trailing args.
   - Mock **Space Haven** depot (`config.json` + zip containing `libgdxarm64.so`) → `JvmAdapter` match, preflight PASS, `extract_zip_entry` works, argv invokes `SpacehavenSteam` with `-cp <staged>:spacehaven.jar`.
   - Mock **native x86_64 C++ game** (`MyGame.x86_64`) → preflight FAIL (`intel-native-game`, message mentions `FEX`).
   - Mock **JVM game with proprietary x86_64 JNI** (`lib/libfmod.so`) → preflight FAIL (`intel-custom-native-lib`, names `lib/libfmod.so`, mentions `FEX`).
   - `LD_PRELOAD` filtering and locale backfill edge cases (`""`, `"C"`, `"POSIX"`, `"en_US.UTF-8"`).

**Verification:** `sh linux/tests/steamos_test.sh` exits `0` with all checks `ok`.


---

### Milestone M2 — Runtime Resolver, Payload Staging, Supervisor & `host_main.cpp` Wiring
**Goal:** Complete end-to-end execution in `linux/steamos/`, wire into `host_main.cpp` and `linux/build_linux.py`, cross-compile cleanly for `aarch64`, and wire tests into CI.

**Files to create / modify:**
1. `linux/steamos/runtime_resolver.{hpp,cpp}` — search order (§5.1.D), ELF + Java major checks, on-demand Temurin 17 / 21 download (`dlopen("libcurl.so.4")` + `dlopen("libcrypto.so.3")` SHA-256 + atomic `tar -xzf` + `rename()`).
2. `linux/steamos/payload_stage.{hpp,cpp}` — stage LWJGL (cache or Maven Central fetch), LibGDX (direct extract from `main_jar` when present, else cache/Maven + `libgdx64.so`/`libgdx-freetype64.so` aliases), and `steamworks4j` + `libsteam_api.so` (into both `<staged>/libs` and `${TMPDIR:-/tmp}/lwjgl_${USER}/${ver}/arm64/`); verify every staged `.so` is `kElfAarch64`.
3. `linux/steamos/error_dialog.{hpp,cpp}` — log to `stderr` + `$data_dir/logs/steamos-last-run.log`; when `DISPLAY` is set and `MACHLATOR_NO_UI != 1`, show `zenity --error` / `kdialog --error` if installed, else built-in `libxcb` message window (dismiss on key/click or 12 s timeout).
4. `linux/steamos/steamos_ingress.{hpp,cpp}` — `SteamosAdapter` + `JvmAdapter` + `run_steamos_ingress()`:
   - Strip leading Steam wrapper tokens (`waitforexitandrun`, `--`).
   - Fingerprint → match adapter → run preflight (on fail: `show_error_dialog()`, return `78`).
   - Resolve/provision ARM64 JRE → stage payloads (on fail: `show_error_dialog()`, return `78`).
   - Sanitize env, `chdir(game_dir)`, `fork()`/`execv()`, `PR_SET_PDEATHSIG(SIGTERM)`, tee logs, 15 s failure-marker watchdog, forward `SIGINT`/`SIGTERM`, return exit code.
5. `linux/host/host_main.cpp` — add `--mode auto|macos|steamos` and `--tool-dir DIR`; dispatch to `steamos::run_steamos_ingress()` before `tls_slot_app_ok()` / `find_bundle()` when appropriate; also fail early with `show_error_dialog()` + exit `78` on `kMachOX86Only` macOS targets.
6. `linux/build_linux.py` — include `sorted((ROOT / "linux" / "steamos").glob("*.cpp"))` in Linux sources (leave `android-app/CMakeLists.txt` completely untouched!); package updated VDF/script.
7. `linux/steam/compatibilitytool.vdf` & `linux/steam/machlator-tool` — add `machlator-steamos` entry per M0 and pass `--tool-dir "$here"`.
8. `.github/workflows/linux-steam-tool.yml` — add `sh linux/tests/steamos_test.sh` next to `sh linux/tests/cloud_test.sh`.

**Verification:**
- `sh linux/tests/steamos_test.sh` and `sh linux/tests/cloud_test.sh` both exit `0`.
- `linux/build.sh --package` builds cleanly; `tar -tzvf linux/out/machlator-linux-arm64.tar.gz` shows updated files.
- `git diff android-app/CMakeLists.txt` is empty.

---

### Milestone M3 — MIT-Clean Steamworks4j ARM64 Payload Build Tooling
**Goal:** Provide reproducible tooling in `tools/steamos/` to build ARM64 `libsteamworks4j.so` variants (`fair-1.10.2` for Necesse, `upstream-1.10.0` for Space Haven / Songs of Syx).

**Steps:**
1. Port `steamworks4j-build/build.sh` and `fair-compat.cpp` into `tools/steamos/build_steamworks4j.sh` + `tools/steamos/fair_compat.cpp` under **MIT license** (authored by Kevin Hester).
2. Verify exports:
   - `fair-1.10.2`: all 369 `Java_com_codedisaster_steamworks_*` exports present, `EM_AARCH64`, `-Wl,-rpath,'$ORIGIN'`.
   - `upstream-1.10.0`: ≥351 `Java_*` exports present, `EM_AARCH64`, `-Wl,-rpath,'$ORIGIN'`.
3. Keep Valve's `libsteam_api.so` strictly out of git and release tarballs:
   - Document/script per-user staging of SDK 1.64 `linuxarm64/libsteam_api.so` (SHA-256 `179bfb241de94c0320755b558d91edb0004f72d98bf7ad6f1147f9ada835dcbc`) into `~/.local/share/machlator/payloads/steamworks4j/sdk-1.64/linux-arm64/`.
   - **Optional M3b spike (v1.5):** Write a tiny MIT `libsteam_api.so` shim exporting only the 14 C functions `libsteamworks4j.so` imports (`doc/plans/steamworks-arm64-recon.md` §5), backed directly by `dlopen("$MACHLATOR_STEAM_LIBDIR/steamclient.so")` — eliminating the Valve SDK download entirely if validated.

---

### Milestone M4 — On-Device End-to-End Validation (Odin 3 / Steam Frame)

| # | Game / Case | Expected Outcome | Pass Check |
| --- | --- | --- | --- |
| 1 | **Necesse (`1169040`)** via Steam Compatibility (`Machlator (SteamOS native ARM64)`) | Boots to menu + loads world on ARM64 Temurin 17, real Steamworks (`linuxarm64/steamclient.so`), Workshop mods load, gamepad + OpenAL work, saves intact in `~/.config/Necesse` | `ps -eo pid,comm,args` shows `temurin-17.../bin/java`, **zero** `FEX` processes; depot untouched |
| 2 | **Space Haven (`979110`)** via Steam Compatibility | Packr `config.json` parsed, `libgdxarm64.so` extracted from `spacehaven.jar` + aliased to `libgdx64.so`, boots on ARM64 Temurin 17, Steamworks `1.10.0` initializes, playable | Zero `FEX` processes; clean Adreno/Turnip rendering; saves intact |
| 3 | **Songs of Syx Demo (`1279600`)** (if installed) | Packr parsed, provisions/uses ARM64 Temurin 21, uses jar-bundled `META-INF/linux/arm64` LWJGL natives | Zero `FEX` processes; renders cleanly |
| 4 | **Native x86_64 C/C++ Linux game** with `Machlator (SteamOS native ARM64)` | Preflight fails in <200 ms, displays error dialog + log advising user to use FEX instead | Exit code `78`; message visible in Game Mode & log |
| 5 | **Existing macOS arm64 game** (No Man's Sky `275850` or Project Zomboid `108600`) with `Machlator (macOS arm64)` | Zero regression | Boots and renders identically |
| 6 | **Steam Exit Game / Stop** on Necesse & Space Haven | Child JVM exits cleanly within 5 s; no orphan `java` process | `pgrep -a java` empty |
| 7 | **Benchmark A/B** (optional, `.clinerules/skills/benchmarking/`) | Native ARM64 via `Machlator (SteamOS native ARM64)` vs. FEX-Emu | Recorded in `doc/benchmarks.md` |


---

## 8. Risks, Edge Cases & Guardrails for Implementers

| Risk / Trap | Why It Bites | Required Mitigation |
| --- | --- | --- |
| **Redirecting `HOME` like macOS mode does** | Breaks `~/.steam/sdkarm64/steamclient.so`, `~/.config/Necesse/`, and Linux Steam Cloud. | **Never** override `HOME` in `steamos` ingress. Keep real Linux `HOME`. |
| **Steam Linux Runtime (`pressure-vessel` / `soldier`) wrapping** | Steam may run `machlator-tool` inside or outside SLR depending on `toolmanifest.vdf`. | Verify exact launch chain in **M0**; ensure `~/.local/share/machlator` and `linuxarm64/steamclient.so` are reachable. |
| **x86 `LD_PRELOAD` / `LD_LIBRARY_PATH` leakage** | Causes ARM64 `java` / `ld.so` errors or crashes in x86 Steam overlay preload. | Always filter `LD_PRELOAD` by ELF `EM_AARCH64` and unset `LD_LIBRARY_PATH` before `execv`. |
| **Necesse hangs forever on failed `SteamAPI.init()`** | Shows Swing `NoticeJFrame("steamfailed")` and never exits. | 15 s watchdog watches stdout/stderr for `Could not load platform` / `steamfailed` / `UnsatisfiedLinkError`, kills child, shows error dialog. |
| **Space Haven `gdx64` alias** | `MainClass.loadNativesExtracted()` asks LWJGL for `gdx64` / `gdx-freetype64` even on ARM64. | Alias `libgdxarm64.so -> libgdx64.so` and `libgdx-freetypearm64.so -> libgdx-freetype64.so` in `<staged>/libs` AND prepend `<staged>/libs` to `-cp`, `-Djava.library.path`, and `-Dorg.lwjgl.librarypath`. |
| **Java `.class` magic == Mach-O Fat magic (`0xCAFEBABE`)** | Naive Mach-O probe misclassifies `.class` files as Mach-O universal binaries. | Check `be32(head + 4) <= 30` (Java class major version is `>= 45`), matching `program_image.cpp:88`. |
| **Mutating `steamapps/common/<Game>`** | Breaks Steam Verify Integrity and game updates. | All staged libs, extracted `.so`s, and logs live exclusively in `$DATA_DIR/steamos/` and `$XDG_DATA_HOME/machlator/`. |
| **Committing Valve's `libsteam_api.so` or GPL code into MIT Machlator** | License violation (Machlator is MIT; Valve SDK is proprietary; `nativizer` is GPL-3.0). | Never commit `libsteam_api.so` or binary `.so` payloads. Dual-license/re-author compat code cleanly under MIT. |
| **Necesse `hs_err_pid*.log` modal blocker** | Necesse refuses to start if a recent crash log sits next to `Necesse.jar`. | Log a warning when detected; never silently delete files in the depot. |
| **Missing `user.country` locale property** | Java/LibGDX games NPE in `new Locale(user.language, user.country)` when `LANG=C` or unset. | Always backfill `-Duser.language` and `-Duser.country` from `LC_ALL`/`LANG` (fallback `en`/`US`) unless already in JVM args. |

---

## 9. Definition of Done

The `steamos` ingress feature is complete when:
1. Selecting **Machlator (SteamOS native ARM64)** in Steam *Properties → Compatibility* launches **Necesse** (`1169040`) and **Space Haven** (`979110`) natively on ARM64 Linux with zero FEX processes, working OpenGL rendering, audio, controller input, saves, and Steamworks.
2. Selecting it on an Intel-only native Linux game (or a JVM game with proprietary Intel-only JNI libs) fails in <200 ms with exit code `78` and a clear user-visible message advising the user to use **FEX / Proton** instead.
3. Existing macOS arm64 games on Machlator (`No Man's Sky`, `Project Zomboid`, etc.) are completely unaffected.
4. `sh linux/tests/steamos_test.sh`, `sh linux/tests/cloud_test.sh`, and `linux/build.sh --package` all pass in CI (`.github/workflows/linux-steam-tool.yml`), and `android-app/CMakeLists.txt` is unchanged.
5. The `SteamosAdapter` interface is cleanly factored so a follow-up PR can add `MonoAdapter` (FNA / MonoKickstart) without modifying the ingress core.

