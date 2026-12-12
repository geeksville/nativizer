Both ***Songs of Syx*** and ***Space Haven*** are **outstanding next targets** for your Rust nativizer—and they sit in the exact right order of difficulty right after *Necesse*.

> **Verified in this repo (2026-12-12, Songs of Syx *demo*, appid `1279600`).**
> The demo is installed and works through nativizer:
>
> * buildid `21240577`, install dir `Songs of Syx Demo`; bundled **Java 21.0.9**
>   (`jre/release` has `JAVA_VERSION` but no `OS_ARCH`; the launcher reads the
>   `jre/bin/java` ELF header instead).
> * one fat `SongsOfSyx.jar` (no `lib/` jars), with per-platform LWJGL natives
>   under `META-INF/{linux/arm64,linux/x64,...}`; Steamworks4j entries are
>   bundled too (158 entries) — verify whether the game initializes Steamworks
>   on ARM, and supply the ARM64 JNI if it does.
> * Packr `songsofsyx` launcher + `config.json`:
>   `classPath=["SongsOfSyx.jar"]`, `mainClass="init.MainLaunchLauncher"`,
>   `vmArgs=["-Xmx1G"]`. Nativizer reads this and substitutes
>   `<java> -Xmx1G -cp SongsOfSyx.jar init.MainLaunchLauncher`.
> * profile `Songs of Syx Demo` is verified with `required_java=21`; unknown
>   app ids stay inspect-only on ARM (`unverified-profile`) without
>   `NATIVIZER_FORCE_SWAP=1`.
> * measured on Intel: observation `fps=60.0`, RSS 283 MB (includes the Packr
>   launcher process), 1.07 cores; forced Packr swap with the demo's own Java 21
>   `fps=59.8`, `decision=swap`, `launcher=packr`.
> * try it with `just status-game 1279600`, `just run-syx 20`,
>   `just measure-syx 20 5`, or `bin/run-steam-game.sh`.
>
> **Verified in this repo (2026-12-12, Space Haven, appid `979110`).**
> * buildid `23680735`, install dir `SpaceHaven`; bundled **Zulu Java 8.0.472**
>   (`OS_ARCH=amd64`). It runs on Java 17; nativizer's profile requires 17.
> * one fat `spacehaven.jar` (193 MB) with LibGDX **1.12.1**, LWJGL
>   **3.3.6-snapshot**, and Linux ARM64 natives: `libgdxarm64.so`,
>   `libgdx-freetypearm64.so`, `linux/arm64/org/lwjgl/*`.
> * Packr `spacehaven` launcher + `config.json`:
>   `classPath=["spacehaven.jar"]`, `mainClass=fi.bugbyte.spacehaven.steam.SpacehavenSteam`,
>   `vmArgs=["-Xmx4G"]`.
> * `MainClass.loadNativesExtracted()` disables LibGDX's `SharedLibraryLoader`
>   and asks LWJGL for `gdx64`/`gdx-freetype64`. nativizer stages the ARM64
>   LibGDX payload (from `swapper/native-overrides/libgdx/1.12.1/linux-arm64/`)
>   under those aliases and prepends it to `-cp`/`java.library.path`.
> * measured on Intel: observation `fps≈120.6`, RSS 1012 MB; forced host-JVM
>   swap `decision=swap`, Java 17, `fps≈120.8`, RSS 718 MB.
> * bundled Steamworks4j is **1.10.0 x86-only**; supply an ARM64 pair with
>   `NATIVIZER_STEAMWORKS_LIB` for Steam features on ARM.
> * try it with `just status-game 979110`, `just run-spacehaven 20`,
>   `just measure-spacehaven 20 5`.


***Songs of Syx*** is almost a 1:1 drop-in for your existing *Necesse* LWJGL 3 pipeline, whereas ***Space Haven*** is the cleanest stepping stone to add **LibGDX** support (which then unlocks *Slay the Spire*, *Mindustry*, and *Slice & Dice*).

### Side-by-Side Comparison for Your Rust Nativizer

| Aspect | ***Songs of Syx*** (`1162750`) | ***Space Haven*** (`979110`) |
| --- | --- | --- |
| **Engine / Framework** | Custom `Snake2D` engine directly on **LWJGL 3.x** (OpenGL 3.3+) | **LibGDX** (wraps LWJGL + OpenGL 3 + OpenAL) |
| **Bundled JRE vs. Modern ARM64** | Ships bundled `jre/` (written for Java 8), **runs cleanly on Java 17 / Java 21** | Ships bundled **Zulu JRE 8**, **runs cleanly on Java 17 / Java 21** (with better GC) |
| **Main JAR / Entrypoint** | `SongsOfSyx.jar` | `spacehaven.jar` (`fi.bugbyte.spacehaven.steam.SpacehavenSteam`) |
| **Reuse of *Necesse* Adapter** | **~90% direct reuse** (same OpenJDK + LWJGL 3 native swap) | **~70% reuse** (needs LibGDX native-extraction override) |
| **CPU Payoff on ARM64** | **Massive** — late-game cities simulate thousands of individual citizens on CPU | **High** — ship-wide oxygen, temperature, power, and crew AI ticks |

---

### 1. *Songs of Syx* — The Fastest Win After *Necesse*

IMPORTANT NOTE: i don't currently own this game.  so for testing/development target their demo app id: 1279600.

Because *Songs of Syx* is built directly on **LWJGL 3** with its own `jre/` folder and `SongsOfSyx.jar`, you barely have to change your *Necesse* adapter:

* **Single-player = low Steamworks friction:** There is no multiplayer lobby stack to worry about, and the game is also distributed DRM-free on GOG/itch. Your v0.1 Steamworks stub (or graceful offline fallback) won't cut off core gameplay.
* **Watch out for OpenGL 3.3 context creation on Linux:** Linux players (including ARM Box64 testers) occasionally hit `GLFW_VERSION_UNAVAILABLE` / GLX `BadValue` errors when `Snake2D` requests its OpenGL 3.3 context. Testing native Freedreno vs. `MESA_LOADER_DRIVER_OVERRIDE=zink` (and XWayland GLFW) in your per-SoC manifest will catch this early.
* **Save/mod path bridging:** Linux native stores data in `~/.local/share/songsofsyx/` while Windows/Proton uses `%APPDATA%\songsofsyx\`.

---

### 2. *Space Haven* — The Best Way to Add LibGDX Support

*Space Haven* is pure Java and launches cleanly on modern ARM64 OpenJDK 17 or 21 (`java -Xms4G -Xmx4G -cp spacehaven.jar fi.bugbyte.spacehaven.steam.SpacehavenSteam`), which even gives you a bonus GC upgrade over its bundled Java 8 runtime.

The one new problem it forces your Rust nativizer to solve is **LibGDX's `SharedLibraryLoader**`:

* **How LibGDX differs from raw LWJGL:** LibGDX packs its own native C/C++ libraries (`libgdx64.so`, `libgdx-freetype64.so`, plus LWJGL/OpenAL binaries) *inside* `spacehaven.jar` and unpacks them at startup. Space Haven build `23680735` also ships matching `libgdxarm64.so` / `libgdx-freetypearm64.so` and `linux/arm64` LWJGL natives; its loader still asks for the `64` names, which nativizer aliases on ARM.
* **How to swap them cleanly without touching Steam's JAR:**
1. Supply matching `aarch64` builds of `libgdx` (`libgdxarm64.so` / `libgdx64.so`) and `libgdx-freetype` in your runtime cache—LibGDX itself supports Linux ARM64 natively (it's maintained for Raspberry Pi / ARM Linux).
2. Put your ARM64 native-override JAR (or directory) **ahead of `spacehaven.jar` on the `-cp` classpath**, or point `java.library.path` / `-Dorg.lwjgl.librarypath` at your cached ARM64 natives so `SharedLibraryLoader` loads the ARM64 `.so` binaries instead of the bundled x86_64 ones.


* **Steamworks:** `SpacehavenSteam` initializes Steamworks on startup, so your `steamworks4j` ARM64 JNI shim carries straight over from *Necesse*.

---

If you want to validate your *Necesse* adapter's generalization quickly, **do *Songs of Syx* first** (to prove your LWJGL 3 pipeline handles a second game cleanly), then **tackle *Space Haven*** to add a reusable LibGDX native-override module. Want to check how to structure that classpath-first LibGDX native override in Rust?