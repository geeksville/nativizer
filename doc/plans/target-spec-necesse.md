# Target Spec: Necesse (Steam AppID 1169040)

**Phase 0 reconnaissance result** — captured 2026-12-12 on the developer workstation
(Bazzite 45 x86_64, flatpak Steam, AMD Ryzen AI MAX+ 395 / Radeon 8060S, Mesa 26.3.1).

This document pins the *actual* runtime contract of the installed game so that
`probes/necesse-sim` and the ARM64 runtime bundle can be built against it. It
supersedes the guesses in `doc/plans/idea.md` (notably: the game uses **LWJGL
3.4.1**, not 3.3.x, and a **custom `steamworks4j` 1.10.2-FAIR build**).

> Scope note: this host is x86_64 and runs the game through Steam's Linux
> Runtime, not FEX-Emu. Facts about the depot, JVM flags, jar layout, native
> loading and Steamworks failure behaviour transfer directly. Facts about the
> selected depot on Armada OS and about FEX/Gamescope must be re-confirmed
> on-device (Odin 3 / Retroid Pocket 6).

> **Update 2026-12-12 (after the Phase 0 capture): Steamworks now ships ARM64.**
> Steamworks SDK 1.63 (2025-11-19) added `linuxarm64` and `androidarm64`
> libraries. SDK 1.64 ARM64 `libsteam_api.so` has **exact interface-version
> parity** with the x86 library bundled in Necesse's FAIR jar, and all 14
> `libsteam_api` symbols imported by `libsteamworks4j.so` are exported. Armada
> OS ships an ARM64 Steam client. Use the official SDK 1.64 ARM64 library
> instead of a v0.1 stub for ARM64 Steam environments. The historical
> “no ARM64 libsteam_api” statements below are retained as Phase 0 context but
> are superseded. Full evidence: `doc/plans/steamworks-arm64-recon.md`.

## 0. Headline findings (read this first)

| Question | Answer |
| --- | --- |
| AppID / depot | **1169040**; installed depot **1169045** (Linux x86_64). `compatdata/1169040` exists but is empty (no Proton prefix). |
| Game version | **1.4.0**, Steam build **27112537** (`appmanifest_1169040.acf`) |
| Main class | `StartSteamClient` (manifest of `Necesse.jar`) |
| Launch command | `<install>/jre/bin/java <9 JVM flags> -jar Necesse.jar`, cwd = install dir |
| JRE | **Eclipse Temurin JRE 17.0.21.1+2** (`linux-amd64`, glibc, HotSpot, `IMAGE_TYPE=JRE`) |
| LWJGL | **3.4.1+2**, modules `lwjgl`, `glfw`, `opengl`, `openal`, `stb` (natives x64) |
| Steamworks | **`steamworks4j-1.10.2-FAIR.jar`** (custom Fair build), bundles x86_64 `libsteamworks4j.so` + `libsteam_api.so`; **369 JNI `Java_*` symbols** |
| Native loading | `Natives path: INTERNAL` → LWJGL extracts from jars to `/tmp/lwjgl_<user>/3.4.1+2/x64/`; fallback path is `<install>/natives` (absent today) |
| Steam-less start? | **No.** No `--nosteam` option. If `SteamAPI.init()` returns false the game logs `Could not load platform`, shows a "steamfailed" dialog, throws an NPE in `SteamStatsProvider.dispose`, and hangs until killed. The ARM64 Steamworks layer **must** make init succeed. |
| ARM64 Steamworks | **Official SDK 1.63+ `linuxarm64` libs exist**; pin **SDK 1.64** ARM64 `libsteam_api.so` (exact interface parity with the game's x86 lib, 4 KB page size). **No stub needed** on ARM64 Steam clients; stub/proxy only for x86-only Steam. See `doc/plans/steamworks-arm64-recon.md`. |
| `-datadir` | Supported as a game argument: `... -jar Necesse.jar -datadir <path>` (single dash, after the jar). |
| Save/config path | Linux default `~/.config/Necesse/` (AppData path); Proton path not present on this install. |

## 1. Depot & launch contract

### 1.1 Installed depot

```
appid            1169040
name             Necesse
installdir       Necesse
buildid          27112537
SizeOnDisk       540,696,815 bytes
InstalledDepots  1169045 (manifest 3082056123139017673)
LastOwner        <redacted>
```

`LastOwner` is the owning Steam account's SteamID64; it is redacted because an
account identifier is personal data and the swap logic never needs it. App/depot
/build IDs are content identifiers and stay verbatim.

`steamapps/compatdata/1169040/` is empty ⇒ this is the **native Linux depot**,
not a Windows depot under Proton. On Armada OS the same Steam/FEX stack will
normally report a Linux platform and fetch 1169045, but this must be verified
on-device because Armada may force a Windows depot for some titles.

### 1.2 Exact process command line

Captured from `/proc/<java-pid>/cmdline` during a real Steam launch:

```text
<install>/./jre/bin/java
  -XX:+UnlockExperimentalVMOptions
  -XX:+UseG1GC
  -XX:+ExplicitGCInvokesConcurrent
  -XX:G1NewSizePercent=20
  -XX:G1ReservePercent=20
  -XX:MaxGCPauseMillis=50
  -XX:G1HeapRegionSize=32M
  -Xms512m
  -Xmx4G
  -jar
  Necesse.jar
```

* cwd = `<install>` (the game resolves several relative paths against it).
* On this host Steam wraps the command in the Steam Linux Runtime
  (`pressure-vessel-wrap` → `scout-on-soldier-entry-point-v2` → java). The
  wrapper's *tail* is the contract above; the runtime prefix is environment
  plumbing that will differ on Armada/FEX.
* `StartServer.sh` proves the same JVM flags (minus `-Xms/-Xmx`) are the
  project's canonical tuning:

```bash
./jre/bin/java -XX:+UnlockExperimentalVMOptions -XX:+UseG1GC \
  -XX:+ExplicitGCInvokesConcurrent -XX:G1NewSizePercent=20 \
  -XX:G1ReservePercent=20 -XX:MaxGCPauseMillis=50 \
  -XX:G1HeapRegionSize=32M -jar Server.jar $@
```

### 1.3 Environment set by Steam (relevant subset)

```text
SteamAppId=1169040
SteamGameId=1169040
SteamClientLaunch=1
SteamEnv=1
SteamOverlayGameId=1169040
LD_PRELOAD=<runtime>/libextest.so:<steamrt64>/gameoverlayrenderer.so:<steamrt32>/gameoverlayrenderer.so
LD_LIBRARY_PATH=<steam runtime dirs>:<install>
SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD=1
SDL_GAMECONTROLLER_IGNORE_DEVICES=0x28de/0x...        # Steam virtual pads filtered
MESA_SHADER_CACHE_DIR=<steamapps>/shadercache/1169040
MESA_GLSL_CACHE_MAX_SIZE=5G
__GL_SHADER_DISK_CACHE_PATH=<steamapps>/shadercache/1169040/nvidiav1
```

Implications for the swapper:

* `LD_PRELOAD` contains **x86_64/x86 overlay hooks**; they must be stripped
  before `exec`ing an ARM64 JVM (already a design requirement).
* `LD_LIBRARY_PATH` mixes Steam runtime paths with the x86 game dir; do not
  pass it through to the ARM64 JVM. A native Temurin JVM finds its own libs
  without it.
* Steam Input is active via SDL virtual-gamepad filters; the game also ships
  `controller_config/*.vdf` (generic, neptune, ps4, ps5, switch_pro, xbox360,
  xboxone, steam controller) plus `game_actions_1169040.vdf`.

### 1.4 Game arguments

The game parses arguments itself in `necesse.engine.GameLaunch.parseLaunchOptions`.
Rules from bytecode:

* Options are `-key value` or `+key value` (the sign is **not** part of the
  key). A following token that starts with `-`/`+` is treated as a new flag.
* `--datadir` therefore does **not** work; the key would become `-datadir`.
  Use `-datadir <path>`.
* Application arguments must come **after** the jar
  (`java <flags> -jar Necesse.jar -datadir ...`); putting them before `-jar`
  produces `Unrecognized option: -datadir` from the JVM.

Recognised keys (from `GameLaunch` / `GlobalData` bytecode):

```text
-datadir <path>        override AppData path (save/config root)
-dev [<steamid>]       dev mode; optional numeric temp auth id
-debugstartup          verbose startup milestones
-debug_lwjgl           LWJGL Configuration.DEBUG_* output
-debug_steam_network   SteamNetworkingUtils debug level Everything
-lowmemory             low-memory mode
-memorydebug           texture memory debug
-mod <path> | -mod <id> dev mod
-disablemods           disable all mods
-continue              instant continue
-load <world>          instant load
-host <world>          instant host
-character <name>      character to use
-connect <addr>        instant connect
-connect_lobby <id>    instant Steam lobby connect
-monitor <n>           launch on monitor N
-windowpos <x,y>       window position
-windowsize <w,h>      window size
-chatcommand <cmd>     run chat command
-chatcommanddelay <s>  delay before chat command
-runperiodicgc         periodic GC rounds
```

There is **no** `-nosteam`, `-offline`, or equivalent. Steamworks is mandatory
(see §4).

## 2. Exact dependency matrix

### 2.1 Bundled JRE (`jre/release`)

```text
IMPLEMENTOR          Eclipse Adoptium
IMPLEMENTOR_VERSION  Temurin-17.0.21.1+2
JAVA_RUNTIME_VERSION 17.0.21.1+2
JAVA_VERSION         17.0.21.1
JAVA_VERSION_DATE    2026-11-17
LIBC                 gnu
OS_ARCH              x86_64
OS_NAME              Linux
JVM_VARIANT          Hotspot
IMAGE_TYPE           JRE
BUILD_INFO           OS: Linux Version: 6.8.0-1070-azure
```

`java -version` → `openjdk version "17.0.21.1" 2026-11-17`.

`jre/lib/modules` is a jlink image (84,747,841 bytes) plus `lib/server/classes.jsa`
(AppCDS). Modules that matter to the game: `java.desktop` (AWT/Swing used for
`NoticeJFrame` and possibly tools), `java.prefs`, `java.management`,
`jdk.unsupported` (JNA/oshi), `jdk.zipfs`, `jdk.localedata`,
`java.security.jgss`, `jdk.crypto.ec`, `jdk.charsets`, `jdk.jfr`.

Note: the image is *JRE-shaped* — it has no `javap`/`jdk.jdeps` tool even though
the `release` MODULES field lists many modules. Bytecode inspection during recon
was done with a separate JDK 17 (`javap`); the devcontainer now provides Temurin
17 for this.

JVM flags actually used by the game are listed in §1.2 (G1GC, 512 MB initial /
4 GB max heap, 32 MB G1 regions, 50 ms pause target).

### 2.2 LWJGL 3.4.1+2

The runtime version printed by the game is `3.4.1+2`; jar filenames carry
`3.4.1`. Modules present in `lib/`:

| Module | Java jar (bytes) | Linux x64 native jar (bytes) | Extracted `.so` (bytes) |
| --- | ---: | ---: | ---: |
| core | lwjgl-3.4.1.jar (1,157,957) | lwjgl-3.4.1-natives-linux.jar (127,853) | liblwjgl.so (514,832) |
| glfw | lwjgl-glfw-3.4.1.jar (151,893) | lwjgl-glfw-3.4.1-natives-linux.jar (139,793) | libglfw.so (503,440) |
| opengl | lwjgl-opengl-3.4.1.jar (937,660) | lwjgl-opengl-3.4.1-natives-linux.jar (81,196) | liblwjgl_opengl.so (362,464) |
| openal | lwjgl-openal-3.4.1.jar (153,919) | lwjgl-openal-3.4.1-natives-linux.jar (976,446) | libopenal.so (2,084,648) |
| stb | lwjgl-stb-3.4.1.jar (142,927) | lwjgl-stb-3.4.1-natives-linux.jar (285,924) | liblwjgl_stb.so (627,456) |

Native jar layout is `linux/x64/org/lwjgl/...` (ARM64 builds use
`linux/arm64/org/lwjgl/...`). The depot also ships macos, macos-arm64 and
windows native jars, all listed in `Necesse.jar`'s `Class-Path`.

GLFW backend evidence from the live process maps: `libX11.so.6`,
`libX11-xcb.so.1`, `libGLX.so.0`, `libGLX_mesa.so.0` are loaded and **no
`libwayland-*`** — the bundled `libglfw.so` is the standard X11-only LWJGL
build. On the ARM64 target, expect XWayland initially; Wayland-native GLFW
would require a custom LWJGL/GLFW build (scanout experiment for Phase 1).

### 2.3 steamworks4j (`steamworks4j-1.10.2-FAIR.jar`)

```text
groupId     com.code-disaster.steamworks4j
artifactId  steamworks4j
version     1.10.2-FAIR          # custom build, not the upstream release
Build-Jdk   17
sha256      c2e1fc99aa8c1bf9047894c4551d44c4ba4f9387544ba467af0b455b15f3ed3e
```

Natives are embedded **at the jar root** (not in `linux/x64/...`):

```text
383,432  libsteam_api.so        # Valve Steamworks redistributable, x86_64
339,336  libsteamworks4j.so     # JNI bridge, x86_64, stripped
  ...    steam_api.dll / steamworks4j.dll / steam_api64.dll / steamworks4j64.dll
  ...    libsteam_api.dylib / libsteamworks4j.dylib
```

`libsteamworks4j.so` (BuildID `80afd15192ddc804de333c09fc5a18057e98de9a`):

```text
NEEDED  libsteam_api.so, libstdc++.so.6, libgcc_s.so.1, libc.so.6
SONAME  libsteamworks4j.so
```

It exports **369 `Java_com_codedisaster_steamworks_*` JNI functions**
(1,173 defined dynamic symbols in total). Native entry points include
`SteamAPI_nativeInit`, `SteamAPI_nativeShutdown`,
`SteamAPI_nativeRestartAppIfNecessary`, `SteamAPI_isSteamRunningNative`,
`SteamAPI_runCallbacks`, `SteamAPI_releaseCurrentThreadMemory`, plus
`SteamAppsNative_*`, `SteamUserNative_*`, `SteamUserStatsNative_*`,
`SteamUGC_Native*`, `SteamFriendsNative_*`, `SteamInputNative_*`,
`SteamNetworking*Native_*`, `SteamControllerNative_*`, etc.

The full list is checked in at
`doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt`; all exports are
in `...x86_64.exports.txt`. The ARM64 `libsteamworks4j.so` must export the same
set (or the subset actually reachable from this jar's Java classes).

The bundled `libsteam_api.so` (BuildID `5743903877f908af0e70396bf3e75f03852454e0`)
advertises these Steamworks interfaces (full list in
`doc/plans/recon/libsteam_api.so.interfaces.txt`):

```text
SteamClient023 (also SteamClient017)   SteamUser023        SteamApps009
SteamUserStats013                      SteamUGC021         SteamFriends018
SteamInput006                          SteamController008  SteamMatchMaking009
SteamNetworkingSockets012              SteamNetworkingMessages002
SteamNetworkingUtils004                SteamRemoteStorage016
SteamUtils010                          SteamHTTP003        SteamInventory003
SteamParties002                        SteamMusic001       SteamScreenshots003
SteamRemotePlay004                     SteamVideo007       SteamTimeline004
SteamParentalSettings001               SteamGameServer015  ...
```

**Official ARM64 replacement:** Steamworks SDK 1.63+ ships
`redistributable_bin/linuxarm64/libsteam_api.so`. The **1.64** build
(SHA-256 `179bfb24…`, BuildID `08cecd5b…`, 381,904 bytes) advertises the same
interface versions as the game's bundled x86 library (table above), and all 14
`libsteam_api` symbols imported by `libsteamworks4j.so` are exported. Use that
library for the ARM64 bundle; the x86 `libsteam_api.so` inside the FAIR jar is
not used. Details: `doc/plans/steamworks-arm64-recon.md`.

**FAIR-build API differences observed (verified with `javap`):**

* `SteamAPI.loadLibraries(SteamLibraryLoader)` exists; there is **no**
  no-argument overload. The game passes its custom `GameSteamLibraryLoader`.
* `SteamUser`, `SteamApps`, etc. constructors require a callback object
  (`new SteamUser(null)` / `new SteamApps(null)` work for tests).
* `SteamAPI.initEx()` exists and returns a `SteamAPI.InitResult`
  (`OK`, `FailedGeneric`, …); `SteamAPI.init()` is a boolean wrapper.

Do **not** assume the upstream Maven `steamworks4j` artifact is
binary-compatible with this jar. The ARM64 JNI library must be built from a
steamworks4j source tree matching 1.10.2 and then diffed against the 369-symbol
list to catch Fair's patches.

### 2.4 Other runtime jars

| Jar | Version | Notes |
| --- | --- | --- |
| jna / jna-platform | 5.10.0 | JNA native access; ARM64 support exists upstream, must be bundled/checked |
| byte-buddy / byte-buddy-agent | 1.12.8 | used by mods to transform game classes at runtime |
| oshi-core | 5.8.5 | system info; pulls JNA |
| slf4j-api / slf4j-nop | 1.7.32 / 1.7.30 | logging facade, no-op binding |

All jar SHA-256 sums and sizes are in
`doc/plans/recon/necesse-1.4.0-build27112537.sha256.txt`.

## 3. Native loading pattern

### 3.1 What `Natives path: INTERNAL` means

`GameSystemInfo.printSystemInfo` prints `System.getProperty("org.lwjgl.librarypath")`
and substitutes the literal `INTERNAL` when the property is null. It is **not**
a special extraction mode; it means LWJGL is using its built-in jar extraction.
Confirmed by the live process:

* During a Steam launch the JVM has **no** `org.lwjgl.librarypath` set.
* LWJGL extracts natives to:

```text
${java.io.tmpdir}/lwjgl_<username>/<lwjgl version>/<arch>/
/tmp/lwjgl_kevinh/3.4.1+2/x64/
    liblwjgl.so
    libglfw.so
    liblwjgl_opengl.so
    libopenal.so
    liblwjgl_stb.so
    libsteamworks4j.so
    libsteam_api.so
```

* `/proc/<pid>/maps` confirmed all seven libraries are mapped from that
  directory — including the two steamworks4j natives, so steamworks4j shares
  LWJGL's extraction directory.
* No `<install>/natives/` directory exists on the installed depot.

### 3.2 Loader mechanics (from bytecode)

`SteamPlatform.initialize()`:

1. `SteamAPI.loadLibraries(new GameSteamLibraryLoader())`
2. `SteamAPI.restartAppIfNecessary(1169040)` → return false (abort) if true
3. `SteamAPI.init()` → on false, show `NoticeJFrame("misc", "steamfailed", ...)`
   and return false
4. On success: create `SteamNetworkingUtils`, stats/DLC/mod providers, then
   window/sound/input managers.

`GameSteamLibraryLoader`:

* `setLibraryPath(path)` sets `org.lwjgl.librarypath = path` (this is why the
  extraction dir is discoverable to `Library.loadSystem`).
* `loadLibrary(name)` calls
  `org.lwjgl.system.Library.loadSystem("com.codedisaster.steamworks", name)`.
* On `UnsatisfiedLinkError` it prints
  `Failed to load natives library "<name>". Attempting fallback method...`,
  then sets **both**
  `org.lwjgl.system.Configuration.SHARED_LIBRARY_EXTRACT_PATH` and
  `com.codedisaster.steamworks.SharedLibraryExtractPath` to
  `<GlobalData.rootPath>/natives`, and retries.

`SteamPlatform` only sets `com.codedisaster.steamworks.SharedLibraryExtractPath`
itself on **Windows** (`<root>\.\natives`). On Linux the property is unset until
a load failure occurs.

`GlobalData.rootPath()` is the game install directory (jar location). Therefore
the fallback natives directory is `<steamapps>/common/Necesse/natives`, which
does not exist and must not be created by us (Steam file immutability).

### 3.3 Consequences for the ARM64 runtime swap

These are design hypotheses to prove in `necesse-sim`, not yet validated:

* **Shadow the x86 natives via classpath order.** Run
  `java -cp <arm64-runtime-libs>:Necesse.jar StartSteamClient` instead of
  `-jar Necesse.jar`. `Necesse.jar`'s manifest `Class-Path` is still honoured,
  so the game's own jars remain available, while an ARM64 steamworks4j jar
  (same 1.10.2-FAIR classes, ARM64 natives at the jar root) and ARM64
  LWJGL `*-natives-linux-arm64.jar`s can win resource lookup.
  * Must verify Java's classpath/resource precedence: earlier classpath
    entries should win for duplicate `libsteamworks4j.so` /
    `linux/arm64/...` resources.
  * The game's `-jar` invocation must become `-cp ... StartSteamClient`;
    arguments after `Necesse.jar` still go to `main`.
* **Pre-populated extraction directory.** LWJGL's shared extractor normally
  skips already-extracted files. If the wrapper pre-populates
  `${TMPDIR}/lwjgl_<user>/3.4.1+2/arm64/` with the ARM64 natives before
  launch, the x86 jar contents may never be written. Needs a test (checksums /
  marker files may be involved).
* **Do not rely on `<install>/natives`.** It would be a write into the Steam
  depot. If the fallback triggers, the watchdog should treat it as a failure
  and fall back to FEX rather than trying to satisfy it in place.
* **`rootPath` redirection.** If we ever need the fallback dir to point
  somewhere writable, run the jar through a runtime directory of read-only
  symlinks (jar + `res.data` + `locale/` + `lib/`) so `GlobalData.rootPath`
  resolves outside `steamapps/common`. Whether `CodeSource` resolves symlinks
  must be tested before relying on it.

## 4. Steamworks: init success and failure behaviour

### 4.1 Controlled micro-probe

A 40-line Java program compiled against the game's own
`steamworks4j-1.10.2-FAIR.jar` + `lwjgl-3.4.1.jar` reproduced both outcomes
without launching the game. It implements a `SteamLibraryLoader` exactly like
`GameSteamLibraryLoader` (`setLibraryPath` → `org.lwjgl.librarypath`,
`loadLibrary` → `Library.loadSystem`) and calls:

```java
SteamAPI.loadLibraries(loader);
SteamAPI.restartAppIfNecessary(1169040);
SteamAPI.initEx();
SteamAPI.init();
```

| Environment | `loadLibraries` | `restartAppIfNecessary` | `initEx` | `init` | Extras |
| --- | --- | --- | --- | --- | --- |
| Normal `HOME`, Steam running, `SteamAppId=1169040` | `true` | `false` | `OK` | `true` | valid SteamID64 returned (redacted), `AppBuildId=27112537`, language `english` |
| `HOME=/tmp/...` (Steam undiscoverable), `SteamAppId/GameId=1169040`, restart skipped | `true` | — | `FailedGeneric` | `false` | `SteamAPI_Init()` cannot find `<HOME>/.steam/sdk64/steamclient.so` |

Notes:

* `SteamAPI.isSteamRunning(true)` returned `false` even in the successful run;
  do not use it as an init precondition.
* When Steam launches the game it sets `SteamAppId`/`SteamGameId`, so
  `restartAppIfNecessary(1169040)` reliably returns `false`. It reads
  `Steam/linux64/steamclient.so` (`[S_API] SteamAPI_Init(): Loaded ... OK`).
* `loadLibraries` succeeding only means the JNI `.so`s loaded — it says nothing
  about Steam connectivity.

### 4.2 Real game behaviour when `SteamAPI.init()` returns false

Reproduced by running the game with an isolated `HOME` and
`-datadir /tmp/necesse-initfail`:

```text
(DEBUG) Initializing SteamPlatform
[S_API] SteamAPI_Init(): ... Failed to load module '.../steamclient.so'
(ERR) Could not load platform
(ERR) Exception in thread "main" java.lang.NullPointerException:
      Cannot invoke "SteamUserStats.storeStats()" because
      "SteamStatsProvider.stats" is null
    at SteamStatsProvider.dispose(SteamStatsProvider.java:68)
    at SteamPlatform.dispose(SteamPlatform.java:251)
    ...
```

* A `NoticeJFrame` titled/translated from `misc/steamfailed` is made visible;
  the process **does not exit** (killed only by the 20 s `timeout`, exit 143).
* There is **no offline mode** and **no `--nosteam`**. The game cannot start
  without a successful Steamworks init.

Implications:

1. The ARM64 Steamworks layer **must make `SteamAPI.init()` return true** and
   must keep `SteamStatsProvider.stats` non-null. On ARM64 Steam clients, use
   Valve's official SDK 1.64 ARM64 `libsteam_api.so`; a stub/proxy is only for
   x86-only Steam environments. A fallback to "run offline" is not available
   inside the game.
2. Any Steamworks object returned by `SteamApps`, `SteamUser`,
   `SteamUserStats`, `SteamUGC`, etc. must be callable from the very first
   frame (or, in a stub fallback, must safely fake those calls): the startup
   path touches stats/achievements, Workshop item enumeration (log shows
   `Found 2 subscribed items from Steam Workshop`) and Steam Input.
3. The failure is detected in < 1 s, well inside the 10 s watchdog window, so
   the wrapper can fall back to FEX quickly. The watchdog must not wait for the
   game to exit, because on this failure path it hangs with the dialog.

## 5. Save / config paths

Default AppData path on Linux (`GlobalData.setup`):

```text
${user.home}/.config/Necesse/
```

Observed layout on this install:

```text
saves/
  steam_autocloud.vdf     # Steam Cloud state
  worlds/                 # world zips (e.g. g3.zip)
  characters/             # character .dat files
  maps/                   # map data
cfg/
  settings.cfg
  stats
  achievements
  banned.cfg
  mods/
mods/
  modlist.data
cache/
  version.cache
  continueLast.cache
latest-log.txt
```

`-datadir <path>` overrides the AppData root (it is a *game* argument, see
§1.4). The code appends a path separator when missing. This is the hook the
save bridge can use to point both native and fallback launches at one
canonical tree.

Proton path (`.../compatdata/1169040/pfx/drive_c/users/steamuser/AppData/Roaming/Necesse/`)
does **not** exist on this install because the Linux depot is installed.
The save bridge is therefore only needed when a Windows/Proton depot is used
(e.g. if Armada OS picks one), but it must still be implemented defensively.

`~/.config/Necesse` is a *host* path; under flatpak Steam the game's `HOME` is
the host home, so the path above is authoritative. Under Armada's native Steam
it will likewise be the user's real home.

## 6. Pinned targets for `necesse-sim` / runtime bundle

| Component | Pin | Notes |
| --- | --- | --- |
| JVM | **Temurin 17.0.21.1+2 aarch64, glibc** | Same major/minor/build as the depot. Include `java.desktop`, `jdk.unsupported`, `java.management`, `jdk.zipfs`, `jdk.localedata`, `jdk.charsets`, `java.prefs`, `jdk.crypto.ec`. The depot is a JRE image; a full JDK is fine for the probe but the shipped runtime should be trimmed to what the game needs. |
| LWJGL | **3.4.1**, modules `lwjgl`, `glfw`, `opengl`, `openal`, `stb` | Need `*-natives-linux-arm64.jar` for each. Must be exactly 3.4.1: the game's Java classes were compiled against it and the `3.4.1+2` build metadata indicates the same release stream. |
| steamworks4j | **1.10.2-FAIR class API** | Obtain the source for 1.10.2, reproduce the Fair changes, build `libsteamworks4j.so` for aarch64, verify against the 369-symbol list. ABI: link against the official SDK 1.64 ARM64 `libsteam_api.so`; all 14 required imports are present. |
| `libsteam_api.so` | **Official Steamworks SDK 1.64 `linuxarm64`** | SHA-256 `179bfb24…`, BuildID `08cecd5b…`. Exact interface parity with the game's x86 lib (SteamClient023, SteamUser023, Apps009, UGC021, Input006, NetworkingSockets012, Utils010). No stub needed on ARM64 Steam clients; stub/proxy is fallback only. |
| GLFW backend | **X11 / XWayland** for v0.1 | Matches the shipped `libglfw.so` (no Wayland deps). Investigate Wayland-native build only if scanout demands it. |
| OpenGL | Mesa **Freedreno** or **Zink/Turnip**, GL 4.6 compatibility | Game requests a compatibility-profile context (host log: `4.6 (Compatibility Profile) Mesa 26.3.1`). A/B on Adreno 740/830. |
| JVM flags | exact list from §1.2 | Do not drop `-Xms512m -Xmx4G` or the G1 flags; server scripts confirm they are intentional. |
| Game args | after `Necesse.jar` | `-datadir`, debug flags, instant-join flags per §1.4. |
| Entry point | `StartSteamClient` (or `-jar Necesse.jar`) | For classpath shadowing, switch to `-cp ... StartSteamClient`. |
| Env policy | strip `LD_PRELOAD` / `LD_LIBRARY_PATH` | Also strip `SDL_GAMECONTROLLER_IGNORE_DEVICES`? Keep it: it filters Steam virtual pads deliberately. Re-evaluate on device. |
| Shader caches | wrapper-owned dirs (not `steamapps/shadercache`) | `MESA_SHADER_CACHE_DIR`, `MESA_GLSL_CACHE_DIR`, `__GL_SHADER_DISK_CACHE_PATH` should point under `~/.local/share/nativizer/` to avoid writing into Steam-managed trees. |
| Watchdog | ~10 s, but abort on dialog/hang | A failed Steam init is visible in < 1 s and hangs, so poll for process liveness **and** an early error marker; do not wait for exit. |

## 7. Risks and open questions raised by reconnaissance

1. **Depot choice on Armada is still unverified.** This machine installs Linux
   depot 1169045. Armada currently ships ARM64 Steam plus FEX/Proton; confirm
   which depot it selects for Necesse. If it selects the Windows depot, the jar
   layout/launch script differ and the save bridge becomes mandatory.
2. **FAIR patches are not public.** `1.10.2-FAIR` is a custom build. Build the
   ARM64 JNI from 1.10.2 source, then diff its exported Java_* symbols against
   `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt`. Missing
   symbols mean a Fair patch was not reproduced.
3. **No offline start.** The official ARM64 SDK 1.64 library should make
   `init()` true on Armada's ARM64 Steam client; verify this on-device. If the
   client is x86-only, the stub/proxy fallback must keep stats/UGC/input objects
   alive; a returning-false stub is not acceptable.
4. **GLFW is X11-only in the depot build.** Gamescope direct scanout through
   XWayland must be measured. If promotion fails, a Wayland-enabled
   LWJGL/GLFW build (or a different window backend) is the fallback plan.
5. **AWT dialog on failure.** A failed Steam init shows a Swing `NoticeJFrame`
   and hangs. The watchdog must detect and fall back without waiting for exit;
   it should also avoid leaving an orphan dialog on screen.
6. **Graphics-driver instability is real.** The depot contains
   `hs_err_pid6777.log` from 2025-10-18: SIGSEGV in `libgallium-25.2.4.so` on a
   native thread after 14 minutes (JRE 17.0.14, Mesa 25.2.4). Treat long soak
   tests and Freedreno/Zink A/B as required, not optional.
7. **Heap size vs handheld RAM.** Flags request a 4 GB max heap. On 8–12 GB
   handhelds this is workable but leaves little headroom; test `-lowmemory`
   and consider a per-device override in the manifest.
8. **Workshop/mods at startup.** The log shows two subscribed Workshop mods
   and byte-buddy class transformations during startup. For the first native
   bring-up, use `-disablemods` to reduce variables; the official ARM64
   Steamworks path must still survive UGC queries without mods.
9. **Steam Cloud.** `saves/steam_autocloud.vdf` participates in cloud sync.
   A save-bridge that switches trees can fight Cloud; back up before any
   reconciliation and never run two divergent trees concurrently.
10. **`SteamAPI.isSteamRunning` is unreliable here.** It returned false in a
    working session; use `init()` as the only truth.

## 8. Reproduction commands

All commands are read-only against the Steam depot.

```bash
# Full recon report (the script that produced this document; armada-tools repo)
tools/probes/inspect-steam-game.sh --hashes --symbols

# Capture Steam's live launch contract (launches the game; kill it afterwards)
steam -applaunch 1169040
for p in $(pgrep -f 'Necesse\.jar'); do
  first=$(tr '\0' '\n' < /proc/$p/cmdline 2>/dev/null | head -n1)
  case "$first" in */jre/bin/java) tr '\0' '\n' < /proc/$p/cmdline;; esac
done
```

Micro-probe for `SteamAPI.init()` (compile in the devcontainer; the class files
go to a home-shared dir so the game's JVM can read them):

```bash
G=~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Necesse
mkdir -p ~/.cache/nj-steamprobe
javac \
  -cp "$G/lib/steamworks4j-1.10.2-FAIR.jar:$G/lib/lwjgl-3.4.1.jar" \
  -d ~/.cache/nj-steamprobe tools/probes/SteamInitProbe.java   # armada-tools repo

# success (Steam running, SteamAppId set)
(cd "$G" && SteamAppId=1169040 SteamGameId=1169040 \
  ./jre/bin/java -cp "/var/home/$USER/.cache/nj-steamprobe:$G/lib/*" SteamInitProbe)

# failure (Steam undiscoverable)
(cd "$G" && HOME=/tmp/nosteam-home SteamAppId=1169040 SteamGameId=1169040 \
  ./jre/bin/java -cp "/var/home/$USER/.cache/nj-steamprobe:$G/lib/*" SteamInitProbe norestart)
```

Real-game failure path (opens the "steam failed" dialog; kill with timeout):

```bash
G=~/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Necesse
mkdir -p /tmp/necesse-initfail /tmp/nosteam-home2
(cd "$G" && HOME=/tmp/nosteam-home2 SteamAppId=1169040 SteamGameId=1169040 \
  timeout 20 ./jre/bin/java -XX:+UnlockExperimentalVMOptions -XX:+UseG1GC \
  -XX:+ExplicitGCInvokesConcurrent -XX:G1NewSizePercent=20 -XX:G1ReservePercent=20 \
  -XX:MaxGCPauseMillis=50 -XX:G1HeapRegionSize=32M -Xms512m -Xmx4G \
  -jar Necesse.jar -datadir /tmp/necesse-initfail)
```

## 9. Raw artifacts checked in

| File | Contents |
| --- | --- |
| `doc/plans/recon/necesse-1.4.0-build27112537.sha256.txt` | SHA-256 + sizes of `Necesse.jar`, `Server.jar`, `jre/release`, all `lib/*.jar` |
| `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.jni-symbols.txt` | all 369 `Java_com_codedisaster_steamworks_*` exports |
| `doc/plans/recon/steamworks4j-1.10.2-FAIR.x86_64.exports.txt` | all 1,173 defined dynamic symbols |
| `doc/plans/recon/libsteamworks4j.so.dynamic.txt` | ELF dynamic section (NEEDED/SONAME) |
| `doc/plans/recon/libsteam_api.so.dynamic.txt` | ELF dynamic section of the bundled Valve API |
| `doc/plans/recon/libsteam_api.so.interfaces.txt` | Steamworks interface versions advertised by the bundled `libsteam_api.so` |
| `doc/plans/recon/steamworks-sdk-linuxarm64.txt` | Official ARM64 SDK 1.63/1.64/1.65 hashes, BuildIDs, interfaces, 14-symbol JNI coverage, Armada evidence |
| `doc/plans/steamworks-arm64-recon.md` | Full ARM64 Steamworks / Steam Frame / Armada write-up and plan changes |

Captured with: `tools/probes/inspect-steam-game.sh` (armada-tools repo) plus a live Steam launch on
2026-12-12. Re-run the script after every game/Steam update; the fingerprint
should key off `buildid` + LWJGL + steamworks4j versions.
