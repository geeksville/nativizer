# Eden Crafters (`2570210`) — Windows-only Java, verified on Linux

> **Investigated 2026-12-13 in the devcontainer against the real, Steam-installed
> Windows depot** (appid `2570210`, buildid `26836948`, depot `2570211`,
> 4.95 GB). This replaces the earlier second-hand note: every claim below was
> checked against the depot's own files, and the substitution was **actually
> booted on Linux x86_64** — LWJGL3 window, every shader compiled, world
> generated, `Ready.` — with only a class shadow standing in for one custom
> native (see §2.4 and §8). The ARM64 build and true co-op are what is left.
>
> Nothing here relies on `EdenLoader` or SteamDB: the launcher, jar layout and
> versions came from `AlchemistPGjar`, `jre/release`, the `libs/*.dll` exports
> and `javap`/`objdump`. Steam identity printed by the client during the test is
> deliberately not reproduced (privacy rules).

## Verdict

*Eden Crafters* is the right **next milestone after the current queue** — not
another "same as Space Haven" target. It is the first **Windows-only Java
depot**, and booting it natively proved that the whole "Proton → native JVM"
step works. That unlocks the majority of Java indie games on Steam, which ship
Windows depots only.

| | |
| --- | --- |
| **What we reuse unchanged** | OpenJDK 17 ARM64 runtime, the profile/fingerprint/fallback machinery, measurement, `just`/`tools/target` harness |
| **What is new (and worth building once)** | A **payload-bundle registry** (each target pins its own library versions as data — LWJGL 3.3.3 vs 3.4.1, LibGDX 1.12.1 vs later, steamworks4j 1.9.0 vs 1.10.2); a **staged run root** (symlink farm + real `libs/`) so a Windows launcher's cwd-relative native lookup works without touching the depot; a **class-shadow** bundle; a **steamworks4j 1.9.0** ARM64 build (upstream API, not FAIR) with the game's 17 custom `SteamNetworkingSockets` natives; a locale fix |
| **Payoff** | First 3D, online-co-op, Windows-only game running natively on ARM64; a reusable "Windows depot → native Linux JVM" adapter |
| **Cost/risk** | The 17 networking natives are the gate for co-op and are the only large piece of new C++. Single-player only needs the stock 1.9.0 natives + a small Java shadow (already proven) |

## 1. What is actually installed

### Depot facts (`appmanifest_2570210.acf`, directory listing)

| Fact | Value |
| --- | --- |
| app id / build / depot | `2570210` / `26836948` / `2570211` |
| `installdir` | `Eden Crafters` |
| Size on disk | 4,949,816,035 B (≈4.95 GB; `data/` is 4.2 GB of loose assets) |
| Platforms | **Windows only** (`steam_api64.dll`, `EdenCrafters.exe`, `EdenCrafters32.exe`) |
| Game archive | `AlchemistPGjar` (17.1 MB, really a **JAR**: `META-INF/MANIFEST.MF`, classes, natives) |
| Second archive | `AlchemistPG.zip` (17.1 MB, also a JAR; same manifest, 2 classes differ — looks like the dedicated-server package; out of scope) |
| Launcher | `EdenCrafters.exe` (custom C++ `AlchemistLauncher` that JNI-creates a JVM), `EdenCrafters32.exe` + `jre32/` (Java 8 i586, irrelevant on ARM64) |
| Bundled JRE | Oracle **17.0.2** Windows x86_64 (`jre/release`: `OS_NAME="Windows"`, `OS_ARCH="x86_64"`, full JDK module set) |
| JVM args from the launcher | `-Djava.class.path=AlchemistPGjar` + **`-Xmx8G`** (only options found in the EXE) |
| Manifest | `Main-Class: com.badlogic.gdx.backends.lwjgl.DesktopLauncher`, `Class-Path: .` |
| Bytecode level | major **52** (Java 8) — runs on Temurin 17 |
| `steam_appid.txt` | `2570210` (7 bytes) — dev launches outside Steam are possible |

### Launch chain (decompiled, not assumed)

`EdenCrafters.exe` loads `jre\bin\server\jvm.dll`, creates the VM with
`AlchemistPGjar` on the classpath and `-Xmx8G`, then calls the manifest main
class. That class lives in the *LWJGL2-looking* package
`com.badlogic.gdx.backends.lwjgl`, but its bytecode constructs a
**`Lwjgl3ApplicationConfiguration`** — it is LibGDX's LWJGL3 backend with a
custom class dropped into the old package. It sets title, window icon
(`data/ic_launcher.png`), 75 % window, fullscreen from preferences,
`GLEmulation.GL30` with `4,3`, an 8/8/8/8/16 back buffer with 4× MSAA (0 if
`u.k`), vsync from preferences, and `External` preferences at
`(%APPDATA% ? "AppData/Roaming/" : "") + ".edencrafters/"`. It also queries AWT
for the screen mode before creating the window.

### Runtime stack inside the fat jar

| Component | Version / notes |
| --- | --- |
| LibGDX | **1.12.1**, but **patched** (see §2.5); upstream already publishes the Linux ARM64 native in `gdx-platform:natives-desktop` |
| LWJGL | **3.3.3** (LibGDX 1.12.1's pin; a 3.3.3 native set works — the Linux run used it) |
| steamworks4j | **1.9.0**, **patched** with a custom `SteamNetworkingSockets` (see §2.4) |
| Controllers | LibGDX **Jamepad** backend; jar root carries `libjamepad64.so` **and** `libjamepadarm64.so`/`libjamepadarm.so`; the Windows `libs/` also has jinput DLLs (unused on Linux) |
| Compression | `lz4-java` with `linux/amd64` + `linux/i386` natives **only**; `LZ4Block*Stream` uses `fastestInstance()`, so aarch64 falls back to the pure-Java codec (works, slower); optionally ship `liblz4-java.so` from lz4-java 1.8.0 |
| Other | Kryo, VisUI, gdx-controllers, `steamworks4j-server` + `-encryptedappticket` classes/DLLs (server tooling) |

### Natives shipped (all Windows DLLs in `libs/`)

| DLL | Linux ARM64 equivalent nativizer must stage |
| --- | --- |
| `lwjgl.dll`, `lwjgl_opengl.dll`, `glfw.dll`, `OpenAL.dll`, `lwjgl_stb.dll` | LWJGL 3.3.3 `lwjgl`, `opengl`, `glfw`, `openal`, `stb` natives (`liblwjgl.so`, `liblwjgl_opengl.so`, `libglfw.so`, `libopenal.so`, `liblwjgl_stb.so`) |
| `lwjgl_meshoptimizer.dll` | `lwjgl-meshoptimizer` arm64 native |
| `assimp.dll` | `lwjgl-assimp` arm64 native (+ `libdraco.so`) |
| `jemalloc.dll` | `lwjgl-jemalloc` arm64 native |
| `gdx64.dll` | LibGDX 1.12.1 arm64 `libgdxarm64.so`, aliased to **`libgdx64.so`** (LibGDX's loader names it `libgdx64.so` on any 64-bit Linux, and extracts it from the classpath) |
| `steam_api64.dll` | Valve SDK `linuxarm64` `libsteam_api.so`, renamed **`libsteam_api64.so`** (see §2.2) |
| `steamworks4j*.dll` | rebuilt JNI `libsteamworks4j64.so` (games only load the core module; the server/ticket modules are for the dedicated server) |
| `jamepad64.dll`, `jinput*.dll` | none: Jamepad's arm64 `.so` is already inside the game jar |

## 2. Behaviour that constrains the swap (all observed)

### 2.1 Steam natives are looked up **relative to cwd**

`AlchemistGame.d()` calls `SteamAPI.loadLibraries("libs")` (bytecode; caught by
`catch (Exception)`), and the loader opens `<cwd>/libs/libsteam_api64.so` and
`<cwd>/libs/libsteamworks4j64.so`. The depot's `libs/` holds DLLs, and the
depot must not be modified — **so the JVM cannot run with cwd = install dir**.
It must run in a small **run root** that contains a real `libs/` and symlinks to
`data/`, `AlchemistPGjar`, `gamecontrollerdb.txt`, `steam_appid.txt`.

If `loadLibraries` throws, the game logs and continues (no Steam), but the
co-op code later dereferences null Steam objects, so Steam init is effectively
required — same rule as Necesse.

### 2.2 The Linux library names are 64-suffixed

Observed failure chain with a stock loader: `Can't load library:
…/libs/libsteam_api64.so`, then (after renaming) `…/libsteamworks4j64.so`.
This fork's `getPlatformLibName` appends `64` on Linux too. The ARM64 payload
must therefore be named `libsteam_api64.so` / `libsteamworks4j64.so`.

### 2.3 Steamworks SDK 1.64 no longer exports `SteamAPI_Init`

The prebuilt 1.9.0 `libsteamworks4j.so` (built against SDK 1.53) failed with
`undefined symbol: SteamAPI_Init` against the 1.64 shim: in 1.64 `SteamAPI_Init`
is an **inline** wrapper around `SteamInternal_SteamAPI_Init` /
`SteamAPI_InitFlat`, so the symbol no longer exists in `libsteam_api.so`.
Recompiling the 1.9.0 JNI against 1.64 headers makes the call inline and fixes
it — **no compat code is needed for init**. (SDK 1.53 also has no `linuxarm64`,
so the ARM build must use 1.64 anyway.) The Intel proof used the 1.53 shim as a
stop-gap and needed `LD_PRELOAD`; a rebuilt pair with
`SONAME=libsteamworks4j64.so`, `NEEDED=libsteam_api64.so` and
`-Wl,-rpath,'$ORIGIN'` removes both hacks.

### 2.4 `SteamNetworkingSockets` is an Osaris-only addition — needed even in single-player

steamworks4j 1.9.0 upstream (and 1.10.0, and `origin/master`) have no
`SteamNetworkingSockets`. Eden's jar adds `SteamNetworkingSockets`,
`SteamNetworkingSocketsCallback`, `SteamNetworkingMessage` and a
**`SteamNetworkingSocketsNative` with 17 natives** (all 17 are exported by the
depot's `libs/steamworks4j64.dll`):

`createCallback`, `initRelayNetworkAccess`, `getRelayNetworkStatus`,
`connectP2P`, `createListenSocketP2P`, `acceptConnection`, `closeConnection`,
`closeListenSocket`, `sendMessageToConnection`, `receiveMessagesOnConnection`,
`flushMessages`, `createPollGroup`, `destroyPollGroup`,
`setConnectionPollGroup`, `receiveMessagesOnPollGroup`, `initAuthentication`,
`getAuthenticationStatus`.

The constructor runs on the **first render frame** (`AlchemistGame.e()` →
`render()`), so a missing `createCallback` aborts the game. Verified: with the
LibGDX fix but without these natives, it died at `SteamNetworkingSocketsNative
.createCallback` right after the first shaders compiled.

What the game uses overall: `SteamFriends`, `SteamUGC`, `SteamUser`,
`SteamUserStats`, `SteamController`, `SteamApps`, `SteamNetworking`,
`SteamNetworkingSockets`, `SteamMatchmaking(+Servers)`, `SteamUtils`,
**`SteamRemoteStorage`** (world/cloud calls), `SteamAuthTicket` for co-op.
`SteamAPI.restartAppIfNecessary` is **not** called, so a direct native launch
works as long as Steam runs and `steam_appid.txt`/`SteamAppId` is present.

### 2.5 LibGDX is patched: six native `Matrix4` methods

`com.badlogic.gdx.math.Matrix4` in the jar declares
`native mul/mulVec/prj/rot(float[], float[])`, `native inv(float[])`,
`native det(float[])`; stock 1.12.1 implements the first four in Java and
`inv`/`det` also exist as Java methods. The API surface is otherwise identical
(`javap` diff: only those `native` flags and three extra cached `Quaternion`
fields).

A **class shadow** of the stock `Matrix4.class` ahead of `AlchemistPGjar` makes
the game run without any custom LibGDX native — proven (see §8). The natives
exist only for speed; the Java implementations are semantically the same. If
matrix throughput ever shows up in a profile, the alternative is adding six
functions to a from-source LibGDX arm64 build (the depot's `gdx64.dll` exports
their names, if a byte-exact reference is needed).

### 2.6 Saves, settings and logs (measured on the Linux run)

| What | Native path | Proton path |
| --- | --- | --- |
| Game data, worlds, settings, backups | **`$HOME/.edencrafters/`** (`config.properties`, `controls.json`, `saves/`, `saves/cloud/`, `backups/`, `items/`, `buildings/`) | `compatdata/2570210/pfx/drive_c/users/steamuser/AppData/Roaming/.edencrafters/` (plus the game's own `Application Data BACKUP/.edencrafters`) |
| LibGDX preferences | `<cwd>/.edencrafters/` (only when a setting changes) | inside the prefix (External = game cwd) |
| Logs / lock | `<cwd>/edencraftersLogs.txt`, `edencraftersErrorLogs.txt`, `fs.lock` | same, in the install dir |
| Depot itself | **untouched** (verified after the run) | — |

So the save bridge is a straight directory mapping (backup-first, per the
existing rule). `saves/cloud/` plus `SteamRemoteStorage` references mean Steam
Cloud should keep working natively once the JNI is real; verify against the
Proton prefix before switching.

### 2.7 Environment gotchas

* **Locale NPE.** `Tr.c()` builds `new Locale(System.getProperty("user.language"),
  System.getProperty("user.country"))`. This container's JVM has
  `user.language=en` but **no `user.country`**, so the NPE aborted menu init and
  the next resize crashed on `Controls.instance == null`. Setting
  `-Duser.language`/`-Duser.country` (or a normal `LANG`) fixed it. nativizer
  should backfill both properties when they are missing.
* **PipeWire** is absent in the container; OpenAL logs the failure and the game
  continues. On the device it should bind PipeWire/ALSA normally.
* **Controller mode**: `SteamControls` initialises via Jamepad (its arm64 `.so`
  is bundled) and `SteamController`, and `Controls.USING_GAMEPAD` is set from
  `SteamUtils.isSteamRunningOnSteamDeck()`. On a non-Deck handheld the game may
  default to keyboard/mouse hints even with a pad; check for a setting/override
  on-device before calling input done.
* **Memory**: the launcher asks for `-Xmx8G` on a 15 GB device. It is a ceiling,
  not a reservation, but measure RSS/PSS and consider a profile override.

## 3. What nativizer already has for this

| Piece | Status / reuse |
| --- | --- |
| `PROFILES` + inspection + required-Java | Reuse; add an Eden profile and Windows-depot fields |
| LWJGL/LibGDX ARM64 staging (`NATIVIZER_*_LIBS`, `-Dorg.lwjgl.librarypath`) | Reuse the mechanism; move it onto the payload-bundle registry (§5) and add LWJGL **3.3.3** + the extra modules |
| LibGDX ARM64 payload | Upstream ships `libgdxarm64.so` in `gdx-platform:natives-desktop`; fetch it as a `libgdx` bundle instead of borrowing Space Haven's copy |
| `steamworks4j-build/` (pinned upstream clone + jnigen + SDK 1.64 + export check) | Reuse the pipeline, add a **1.9.0 + Osaris networking** variant (the FAIR variant stays for Necesse) |
| Fallback/markers/watchdog, measurement, FEX capture, `just`, `tools/target`, `bin/run-steam-game.sh` | Reuse unchanged |

## 4. Launcher design delta (Rust)

### 4.1 New launcher kind

Add `LauncherKind::NativeJvm` (a native EXE that embeds a JVM; the Java command
must be reconstructed from the profile, not from `argv`). Extend `ProfileSpec`
with:

* `vm_args: &'static [&'static str]` (Eden: `["-Xmx8G"]`)
* `run_root: RunRoot` — `None` (today) or `ShadowDir` (symlink farm + `libs/`)
* `payloads: &'static [PayloadRef]` — the native/class bundles to stage, each
  with an optional version override (see §5). Replaces the separate
  `class_shadow`/`steam_lib_names` ideas: aliases, renames and shadow classes
  become payload data.
* the existing `lwjgl` / `libgdx` / `steamworks4j` fields stay, but only as
  **fingerprint match constraints** (`match=true`); they no longer dictate what
  gets staged.

The derived command (cwd = run root):

```text
<temurin-17>/bin/java -Xmx8G
  -Duser.language=… -Duser.country=…
  -cp <root>/patch:<root>/AlchemistPGjar:<root>/libs
  -Djava.library.path=<root>/libs -Dorg.lwjgl.librarypath=<root>/libs
  -Dcom.codedisaster.steamworks.SharedLibraryExtractDirectory=<state>/steamworks4j
  com.badlogic.gdx.backends.lwjgl.DesktopLauncher
```

### 4.2 Run root (`ShadowDir`)

`~/.local/share/nativizer/run/<appid>/` holds only links and the staged
payloads, so it is safe to delete/rebuild:

```text
run/2570210/
├── AlchemistPGjar      -> depot/AlchemistPGjar
├── data                -> depot/data
├── gamecontrollerdb.txt-> depot/gamecontrollerdb.txt
├── steam_appid.txt     -> depot/steam_appid.txt
├── libs/               real dir: ARM64 LWJGL/LibGDX/Steamworks payload
└── patch/              real dir: Matrix4 class shadow (later: dev net stub)
```

User data never lands here: the game writes `$HOME/.edencrafters` (§2.6), and
the LibGDX prefs only appear if a setting changes. `run.json` next to it records
the depot buildid and link targets for the save bridge and for cleanup.

### 4.3 Fingerprint / decision updates

* Report `depot=windows` (already exists) and treat a profile with
  `LauncherKind::NativeJvm` as swap-eligible on aarch64 and force-swappable on
  x86_64.
* Match Eden on `(appid, buildid, AlchemistPGjar present, manifest main class
  present, jre/release OS_NAME=Windows, LibGDX 1.12.1)`.
* New fallback reasons: `run-root-missing`, `libgdx-shadow-missing`,
  `steamworks-lib-missing`, `locale-missing` (if we choose to hard-fail).
* Keep `unverified-profile` for unknown Windows Java apps; this is the second
  reason the profile table exists.

### 4.4 Save bridge

Map `~/.edencrafters` ↔
`compatdata/2570210/pfx/drive_c/users/steamuser/AppData/Roaming/.edencrafters`
(plus the game's `Application Data BACKUP` copy), backup-first, mtime-compare,
same as the planned Necesse bridge. Do not move Proton saves until the native
build has completed a real world save.

## 5. Native payload model (generalized) and the Eden payload set

The current code has three ad-hoc resolvers (`find_libgdx_bundle`,
`find_lwjgl_bundle`, `find_steamworks4j_pair`), a hardcoded `native_alias`
table and a single `NativePlan { dir }` that is simultaneously
`java.library.path`, `org.lwjgl.librarypath` and a classpath entry. Eden shows
why that does not scale: targets differ in *which* libraries, *which versions*
and *which names* they need (LWJGL 3.3.3 here vs 3.4.1 for Necesse; LibGDX
1.12.1 here vs 1.14.x later; steamworks4j 1.9.0-Osaris here vs 1.10.2-FAIR for
Necesse; freetype/Jamepad/LZ4 for other titles). Payload selection should be
**data**, not new functions per library.

### 5.1 A payload-bundle registry

A **bundle** is one (name, version, arch) native or class payload plus a
manifest:

```text
~/.local/share/nativizer/payloads/<name>/<version>/<arch>/
├── manifest.json      # provenance, integrity and staging rules
└── files/             # .so/.dylib/.dll and/or shadow classes
```

`manifest.json` records: the source (Maven GAV + classifier/natives jar, repo
directory, or built artifact), `files[{name, sha256}]`, `elf_machine`, optional
`aliases{src: [dst]}`, optional `expected_exports` (e.g. steamworks4j's `Java_*`
list), optional `soname`/`needed`, and the staging action: `library` (a `libs`
dir plus `-Djava.library.path`/`-Dorg.lwjgl.librarypath`) or `class-shadow` (a
`patch` dir prepended to `-cp`). A bundle can contribute both.

A profile selects bundles instead of loader details:

```rust
struct PayloadRef {
    name: &'static str,   // "lwjgl", "libgdx", "libgdx-freetype",
                          // "steamworks4j", "jamepad", "lz4"
    version: PinSource,   // Pinned("3.3.3") | FromFingerprint(Lwjgl/LibGdx/...)
    optional: bool,       // missing payload → deterministic fallback
}
```

`ProfileSpec`'s existing `lwjgl`/`libgdx`/`steamworks4j` fields remain the
**fingerprint match constraints**; `payloads` decides staging. That separation
("is this the install we know?" vs "what goes into the run root?") is the main
structural change.

Resolution order is the familiar one, generalized:
`NATIVIZER_PAYLOAD_<NAME>` / `NATIVIZER_PAYLOAD_DIR` → the XDG payload cache →
an app-adjacent directory → the repo's development payloads. A per-app override
(`~/.config/nativizer/overrides.json` → `apps.<appid>.<buildid>.payloads`)
handles a game update that needs a newer library without rebuilding nativizer.

`NativePlan` becomes a list of `libs_dirs`, `classpath_dirs` and `jvm_props`,
assembled deterministically (game jars → shadows → payload dirs), so several
bundles can coexist and a game can combine a native dir with a class shadow.

Staging is deduplicated and read-only: each bundle exists once per
(name, version, arch) and the run root links it, so five LibGDX games share one
`libgdxarm64.so`. Every file is SHA-256 + ELF-machine checked before use; a
mismatch is `payload-corrupt:<name>` and falls back, never crashes. Fetching is
an install-time action (`nativizer payload fetch <name>@<version>`,
`bin/install-native-overrides.sh`, `tools/target` push), **never at launch**, so
offline launch guarantees hold.

Aliases and renames move out of `native_alias()` into manifests
(`libgdxarm64.so → libgdx64.so`, `libsteam_api.so → libsteam_api64.so`, …),
which also removes the LibGDX-only branch in `apply_native_plan`.

### 5.2 What upstream libGDX provides — and why Matrix4 still needs a patch

Worth stating explicitly, because it looks like it should be solved upstream:

* libGDX **does** build Linux ARM64 natives. Its `gdx/build.gradle` native
  matrix contains `add(Linux, x64, ARM)`, and
  `gdx-platform:<ver>-natives-desktop.jar` ships `libgdxarm64.so` (verified for
  **1.12.1** and **1.14.2**; 1.14.2 also adds `libgdxriscv64.so`).
  `gdx-freetype-platform:<ver>-natives-desktop.jar` likewise ships
  `libgdx-freetypearm64.so` (verified 1.12.1). So the Space Haven copy is not
  needed — use a fetched, checksummed `libgdx` bundle.
* The `natives-arm64-v8a` classifier is **Android** (one `libgdx.so`), not a
  glibc Linux library.
* Upstream `Matrix4` declares only three natives:
  `mulVec/prj/rot(float[] mat, float[] vecs, int offset, int numVecs, int
  stride)`. `mul(float[],float[])`, `inv(float[])`, `det(float[])` and the
  two-argument variants are **plain Java** upstream, so no upstream artifact
  (any version, any ABI) contains Eden's six extra symbols; they are Osaris's
  patch (their `gdx64.dll` exports them). The earlier "no Maven arm64 artifact"
  line was wrong because it looked at the Android classifier.

Consequences:

* Stock LibGDX targets: just select the Maven `libgdx` bundle — no committed
  binaries and no Space Haven dependency.
* Eden: either the **class shadow** (chosen; proven, no native code) or a
  `libgdx` bundle variant built **from source at the game's version with the
  six functions added**. The C++ is small (4x4 multiply, inverse, determinant
  and the two-argument transform loops) and upstream already has the strided
  helpers (`matrix4_mulVec/proj/rot`). If profiling ever shows the Java shadow
  costs frames, build `libgdx:1.12.1+osaris-matrix4` with our script and select
  it in the profile — a data change, not new Rust.

### 5.3 The Eden payload set

| Bundle | Version | Source | Staging |
| --- | --- | --- | --- |
| `lwjgl` | 3.3.3 | Maven `natives-linux-arm64` for core/opengl/glfw/openal/stb/meshoptimizer/assimp/jemalloc | `libs` |
| `libgdx` | 1.12.1 | Maven `gdx-platform:natives-desktop` (`libgdxarm64.so`) | `libs`, alias `libgdx64.so` |
| `libgdx-matrix4-shadow` | 1.12.1 | upstream `Matrix4.class` from `gdx-1.12.1.jar` (Apache-2.0 NOTICE) | `patch` |
| `steamworks4j` | `1.9.0-osaris` | built by `steamworks4j-build --variant osaris-1.9.0` (§5.4) | `libs`, `libsteamworks4j64.so` + `libsteam_api64.so`, SONAME/NEEDED/rpath |
| `lz4` (optional) | 1.8.0 | Maven `org.lz4:lz4-java` (`linux/aarch64/liblz4-java.so`) | `libs` (otherwise Java fallback) |

Implemented as `bin/fetch-payloads.sh` (curl/unzip) writing
`swapper/payloads/<name>/<version>/linux-<arch>/`; `bin/fetch-lwjgl-arm64.sh`
remains for the legacy 3.4.1-only layout, and `install-native-overrides.sh`
publishes both trees. Adding LWJGL 3.4.2 or LibGDX 1.14.2 is a version in the
fetch script plus a `PayloadRef` — no new Rust code.
The committed `swapper/native-overrides/libgdx/1.12.1/linux-arm64/` payload
remains a development fallback; the payload cache is the source of truth.

### 5.4 The steamworks4j 1.9.0-Osaris build

`steamworks4j-build --variant osaris-1.9.0` (implemented; also `--arch x86_64`
with `STEAMWORKS_SDK_DIR` pointing at an x86_64 SDK for Intel runs):

* source tag `1.9.0` cloned on demand into `artifacts/` (pinned commit
  `33ae54e`); the game's own Java classes supply the runtime contract, so no
  Java is shipped.
* the 17 natives live in `steamworks4j-build/osaris-compat.cpp`
  (`ISteamNetworkingSockets`/`ISteamNetworkingUtils` + the
  `SteamNetConnectionStatusChanged_t` callback bridged to
  `onConnectionStatusChanged(IJII)`), with Java `SteamNetworkingMessage`
  objects built through JNI for received messages.
* SDK 1.64 removed three APIs that 1.9.0 still calls; the build applies small
  source shims (the game never renames the Steam persona):
  `ISteamFriends::SetPersonaName` → no-op native,
  `ISteamUser::GetAuthSessionTicket` gains its `pSteamNetworkingIdentity`
  argument, `ISteamUserStats::RequestCurrentStats` → `true`.
* link `SONAME=libsteamworks4j64.so`, `-Wl,-rpath,'$ORIGIN'`, and pair it with
  SDK 1.64 `linuxarm64` `libsteam_api.so` renamed to `libsteam_api64.so`.
  The shim's own SONAME stays `libsteam_api.so`, so the payload ships **both**
  names and `$ORIGIN` resolves the `NEEDED` entry.
* verify exports against the game's expected `Java_*` list (the 17 above plus
  the vanilla 1.9.0 set) exactly like the FAIR 369/369 check; the current build
  exports 364 `Java_*` symbols including all 17.

### 5.5 Dev-only stub

Keep a no-op `SteamNetworkingSocketsNative` **class-shadow bundle** behind
`NATIVIZER_EDEN_NET_STUB=1` for single-player bring-up/CI (the class used in
§8). Never enable it for users: co-op silently breaks.

## 6. Phased plan and acceptance criteria

### E0 — Recon + Intel proof ✅ (2026-12-13)

* Depot facts, versions, launch chain, native inventory, save paths — §1/§2.
* Ran the unmodified game as a native Linux JVM:
  **window `Eden Crafters` 2560×1440, all shaders compiled, GL 4.6 (Radeon
  8060S/Mesa 25.2.8), world generated, `Ready.`**, no writes to the depot.
* Proven enablers: SDK 1.53 prebuilt + `LD_PRELOAD` pairing (Intel only),
  `Matrix4` class shadow, dev net stub, locale override.

### E1 — Launcher support + Intel run through `nativizer` ✅ (2026-12-13)

* Implemented: `LauncherKind::NativeJvm`, `RunRoot::ShadowDir`, the `payload`
  module (registry, staging, run root), `ProfileSpec.payloads` and
  `steamworks4j_payload`, `jre_os` depot detection, locale backfill,
  `NATIVIZER_PAYLOAD_DIR` (plus the legacy `NATIVIZER_LIBGDX_LIBS`/
  `NATIVIZER_LWJGL_LIBS` overrides), and payload-based Steamworks-pair lookup.
* Validated on Intel with the **real** `1.9.0-osaris` x86_64 pair (no stub):
  `profile=Eden Crafters`, `match=true`, `decision=swap`, payload staging into
  `~/.local/share/nativizer/run/2570210/{libs,patch}`, window + `Ready.`,
  27 measurement samples (2.31 cores, 1.07 GB RSS, GPU/temps), and the depot
  untouched.
* Acceptance met: `nativizer fingerprint --appid 2570210` →
  `match=true`, `decision=swap`, `launcher=native-jvm`,
  `depot=windows-or-unknown`; `just run-eden` needs no force flag (a verified
  Windows-only profile swaps on x86_64 as well, since there is no observable
  Linux command to fall back to).

### E2 — ARM64 payload ✅ (2026-12-13)

* Implemented `bin/fetch-payloads.sh` (arm64 + x64): LWJGL **3.3.3** and
  **3.4.1** (incl. meshoptimizer/assimp/jemalloc), LibGDX **1.12.1** from
  `gdx-platform:natives-desktop` (+ freetype), and the `Matrix4` class shadow.
  `just fetch-payloads`, and `install-native-overrides.sh` now publishes
  `swapper/payloads/` to `~/.local/share/nativizer/payloads/`.
* `steamworks4j-build --variant upstream-1.10.0` builds Space Haven's pair
  (351 exports); `--variant osaris-1.9.0` builds Eden's (364 exports, all 17
  networking natives), both with the SDK 1.64 shim and SONAME/NEEDED/rpath.
* Verified: all payload `.so` are AArch64 (fetch script asserts it), the ARM64
  cross-build runs under qemu and fingerprints Eden as
  `match=true`/`decision=swap`, and the x86_64 osaris build was exercised
  end-to-end by E1 above.
* **Space Haven fix:** its bundled steamworks4j has x86-only natives and no
  readable version in `lib/*.jar`, so the profile now pins
  `steamworks4j_payload = "1.10.0"` and stages the freshly built pair
  automatically; its LibGDX payload moved to the registry (`LIBGDX_DETECTED`).

### E3 — On-device single-player (Steam Frame), no co-op yet

* `just target-game`-style run with the real ARM64 pair; window on gamescope
  (zink/Turnip), audio, controller, a saved world across a restart, save bridge
  to/from the Proton prefix, measurement report (FPS/RSS/power), depot
  unchanged.
* Acceptance: 5-minute soak in a generated world, no `UnsatisfiedLinkError`, no
  crash on `SteamRemoteStorage`, `decision=swap`, `steam=ok`, report parsed by
  `just compare-reports`.

### E4 — Co-op (the real Steamworks work)

* Land the 17 networking natives for real; two-client host/join test over Steam
  P2P on two ARM64 devices (same test shape as the pending Necesse
  SteamNetworkingMessages test).
* Acceptance: host + join, part/event sync (`parts to send`/`events to send`
  non-zero), clean disconnect; record in `doc/benchmarks.md`.

### E5 — Generalize "Windows-only Java"

* `bin/run-steam-game.sh` recognises `EdenCrafters.exe` + `AlchemistPGjar`
  (generic: a Windows EXE with a sibling JAR/JRE and no ELF `java`); Just
  recipes (`run-eden`, `measure-eden`); docs/`doc/user-guide.md`; free
  demo (`2973900`) / prologue (`2811830`) as regression targets if their builds
  match the profile.

## 7. Risks and open questions

| Risk | Impact | Mitigation |
| --- | --- | --- |
| 17 custom networking natives | Co-op blocked until written | Single-player ships first; Java API + Intel DLL as reference; RE skill; the Java layer already contains the socket/poll-group bookkeeping |
| `Matrix4` Java shadow performance | Possible FPS loss in 3D scenes | Compare FPS vs Proton; if material, add the six functions to a from-source LibGDX arm64 build (names in `gdx64.dll`) |
| Steamworks 1.9.0 symbol drift | Missing symbol at first call | Export-check the built `.so` against the game's expected `Java_*` list; version is pinned (`Version.class = 1.9.0`) |
| Steam init on device | Game needs Steam | Same rule as Necesse: real ARM64 SDK 1.64 pair, verify `steam=ok`; fall back to Proton on failure |
| `user.country`/locale missing | NPE on menu init | nativizer backfills `user.language`/`user.country`; also test with `LANG=C` |
| Controller defaults to KB/M on non-Deck | Bad handheld UX | Check `Controls.USING_GAMEPAD` handling and any override; Steam Input is active via `SteamController` |
| `-Xmx8G` on 15 GB | Memory pressure | Measure; allow a profile `vm_args` override (e.g. `-Xmx4G`) |
| Steam Cloud split (`saves/cloud`) | Divergent worlds | Bridge `~/.edencrafters` ↔ prefix backup-first; verify `SteamRemoteStorage` sync after a save |
| Windows-only code paths elsewhere | Unknown | E3 soak; keep Proton as the fallback path |
| Payload/version drift (wrong `.so` for a game build) | Crash or silent fallback | Bundle manifests with SHA-256 + `elf_machine` + `expected_exports`; per-app/buildid pin overrides; deterministic `payload-missing`/`payload-corrupt` fallback reasons |

Open questions to answer on-device: Freedreno vs zink for the GL30/MSAA
pipeline; whether `isSteamRunningOnSteamDeck()`-driven input can be overridden;
whether the GL 4.3 request degrades cleanly on Freedreno; the demo's buildid and
whether it shares this exact profile.

## 8. Reproduce the Intel proof (appendix)

Run root and payloads are throw-away; nothing is committed. The only deviation
from the plan is the Intel-only SDK 1.53 shim + `LD_PRELOAD` (a rebuilt 1.9.0
against 1.64 removes both, §2.3).

```bash
GAME="$HOME/.steam/debian-installation/steamapps/common/Eden Crafters"
ROOT=/tmp/edenrun; mkdir -p "$ROOT/libs" "$ROOT/patch/com/badlogic/gdx/math"
ln -sfn "$GAME/data" "$ROOT/data"
for f in AlchemistPGjar gamecontrollerdb.txt steam_appid.txt; do
  ln -sf "$GAME/$f" "$ROOT/$f"
done

# LWJGL 3.3.3 x86_64 natives + LibGDX 1.12.1 x64 + stock Matrix4 shadow
for m in lwjgl lwjgl-glfw lwjgl-opengl lwjgl-openal lwjgl-stb \
         lwjgl-meshoptimizer lwjgl-assimp lwjgl-jemalloc; do
  curl -fsSL -o /tmp/$m.jar \
    "https://repo1.maven.org/maven2/org/lwjgl/$m/3.3.3/$m-3.3.3-natives-linux.jar"
  unzip -o -j /tmp/$m.jar 'linux/x64/*.so' -d "$ROOT/libs"
done
curl -fsSL -o /tmp/gdx.jar \
  https://repo1.maven.org/maven2/com/badlogicgames/gdx/gdx/1.12.1/gdx-1.12.1.jar
unzip -o -j /tmp/gdx.jar 'com/badlogic/gdx/math/Matrix4.class' \
  -d "$ROOT/patch/com/badlogic/gdx/math"
curl -fsSL -o /tmp/gdxplat.jar \
  https://repo1.maven.org/maven2/com/badlogicgames/gdx/gdx-platform/1.12.1/gdx-platform-1.12.1-natives-desktop.jar
unzip -o -j /tmp/gdxplat.jar 'libgdx64.so' -d "$ROOT/libs"

# Intel stop-gap pair: 1.9.0 prebuilt JNI + SDK 1.53 shim (see §2.3)
git clone --quiet --depth 1 --branch 1.9.0 \
  https://github.com/code-disaster/steamworks4j artifacts/steamworks4j-src/1.9.0
git -C artifacts/steamworks4j-src/1.9.0 show \
  1.9.0:java-wrapper/src/main/resources/libsteamworks4j.so \
  > "$ROOT/libs/libsteamworks4j64.so"
curl -fsSL -o /tmp/sdk53.zip \
  https://github.com/julianxhokaxhiu/SteamworksSDKCI/releases/download/1.53/SteamworksSDK-v1.53.0_x64.zip
unzip -p /tmp/sdk53.zip 'bin/steam/libsteam_api.so' > "$ROOT/libs/libsteam_api64.so"

# Dev-only no-op for the 17 Osaris networking natives (single-player only)
javac -cp "$ROOT/AlchemistPGjar" -d "$ROOT/patch" \
  /tmp/edenpatch/com/codedisaster/steamworks/SteamNetworkingSocketsNative.java

cd "$ROOT" && env -u LD_LIBRARY_PATH LD_PRELOAD="$ROOT/libs/libsteam_api64.so" \
  SteamAppId=2570210 SteamGameId=2570210 SteamClientLaunch=1 \
  SteamOverlayGameId=2570210 DISPLAY=:0 LANG=en_US.UTF-8 \
  timeout 90 /usr/bin/java -Duser.language=en -Duser.country=US -Xmx4G \
    -cp 'patch:AlchemistPGjar:libs' \
    -Djava.library.path="$ROOT/libs" -Dorg.lwjgl.librarypath="$ROOT/libs" \
    com.badlogic.gdx.backends.lwjgl.DesktopLauncher
```

Observed with this recipe: Steam init OK (`SteamAPI_Init` loads
`linux64/steamclient.so`), all shaders compile, OpenGL 4.6 core, the game
generates a world, starts its local server and prints `Ready.`; a
`SpriteBatch.end must be called before begin` message appears once after the
world is up (watch it, but the game keeps running). The game writes only to
`$HOME/.edencrafters/`; the depot is untouched.

## 9. Recommendation

Proceed, but treat it as **two deliverables**:

1. *Windows-depot → native Linux JVM* (staging root, class shadow, locale,
   profile, save bridge). This is small, proven on Intel, and immediately
   reusable for the many Windows-only Java games on Steam. Ship it for
   single-player once the ARM64 core JNI exists.
2. *Co-op* (the 17 `SteamNetworkingSockets` natives). Plan it like the Necesse
   networking work: a focused JNI task with a two-client acceptance test, not a
   blocker for the single-player milestone.

If a shorter payoff is wanted, the same staging/class-shadow work also unblocks
the free demo (`2973900`) and prologue (`2811830`) — check their buildids before
adding profiles.
