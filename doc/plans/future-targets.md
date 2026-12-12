Awesome—getting *Necesse* working means your Java/LWJGL pipeline can unlock a huge chunk of Steam's indie/sim catalog with very little extra code, and the **FNA / MonoGame** ecosystem is the exact .NET/CLR mirror image of it.

Both groups share the same sweet spot: **the game logic is 100% platform-independent bytecode (JVM `.jar` or .NET `.dll`/`.exe`)**, and the only native binaries are a small, standardized set of open-source graphics/audio libraries (`LWJGL` for Java; `fnalibs`/`SDL2`/`FAudio` for .NET) plus `libsteam_api.so`.

---

### 1. Pure Java / JVM Games on Steam (Direct Reuse of Your *Necesse* Adapter)

Most Java games on Steam use either **LWJGL** directly or **LibGDX** (which wraps LWJGL under the hood on desktop). The main split you'll hit in your fingerprinter is **LWJGL 2** (older Java 8 titles) vs. **LWJGL 3** (modern Java 17+ titles like *Necesse*).

| Game | Framework / Stack | Notes for Your Nativizer |
| --- | --- | --- |
| ***Slay the Spire*** | LibGDX (LWJGL 2/3) + Java 8 | Massive test target; bundled JRE 8, clean `.jar` layout, `steamworks4j`. |
| ***Project Zomboid*** | LWJGL 3 + Java 17 | Huge CPU-bound payoff on ARM64, though it ships a few custom C++ native libs (e.g., FMOD, RakNet, Zombie/Lighting JNI) that make it a harder boss fight than *Necesse*. |
| ***Songs of Syx*** | LWJGL 3 + Java | Very heavy CPU city-sim—ideal showcase for eliminating double-JIT overhead. |
| ***Mindustry*** | Arc / LibGDX (LWJGL) + Java | Open-source game; trivial to inspect and great for testing LibGDX native overrides. |
| ***Wildermyth*** | LWJGL + Java | Clean Java tactical RPG; good mid-tier test case. |
| ***Space Haven*** | LibGDX (LWJGL) + Java | Colony sim with heavy simulation ticks; benefits strongly from native ARM64 HotSpot. |
| ***Airships: Conquer the Skies*** | LWJGL + Java | Pure Java physics/strategy sim. |
| ***Rusted Warfare*** | LWJGL + Java | Lightweight RTS; very clean native dependency footprint. |
| ***Rise to Ruins*** | LWJGL + Java | Colony/god-game sim; good CPU-bound benchmark. |
| ***Shattered Pixel Dungeon*** | LibGDX + Java | Open-source roguelike; super clean LibGDX test target. |
| ***Slice & Dice*** | LibGDX + Java | Lightweight, fast-booting LibGDX target. |
| ***TheoTown***, ***Equilinox***, ***Delver***, ***Urtuk: The Desolation***, ***Wurm Unlimited*** | LWJGL / LibGDX + Java | Additional pure-JVM Steam titles that follow the same `.jar` + bundled JRE pattern. |

---

### 2. Pure .NET / CLR Games on Steam (FNA & MonoGame)

Unlike Unity (where C# sits inside a massive closed-source C++ `UnityPlayer`), **FNA** and **MonoGame** games are pure C#/.NET executables that P/Invoke into a tiny, open-source set of C libraries (`libSDL2`, `libFNA3D`, `libFAudio`, `libtheorafile`). Swapping the x86_64 launcher/runtime for native ARM64 **Mono** or **CoreCLR (.NET 6/8+)** + ARM64 `fnalibs` is the exact .NET analogue to what you just built for *Necesse*.

#### A. FNA Games (Usually Mono / MonoKickstart or .NET)

These are the easiest .NET targets because FNA's native layer (`fnalibs`) is completely standardized across almost every game:

* ***Terraria*** & ***tModLoader*** (*Terraria* uses FNA + MonoKickstart on Linux; *tModLoader* runs on modern .NET)
* ***Celeste*** (FNA / MonoGame—one of the cleanest, most widely tested ARM64 swaps)
* ***Bastion***, ***FEZ***, ***Rogue Legacy***, ***TowerFall Ascension***
* ***Streets of Rage 4***, ***TMNT: Shredder's Revenge***
* ***Salt and Sanctuary***, ***Axiom Verge***, ***Owlboy***, ***Dust: An Elysian Tail***
* ***Hacknet***, ***SpeedRunners***, ***Crystal Project***, ***Full Metal Furies***, ***Timespinner***

#### B. MonoGame Games (Modern .NET 6/8+ or Mono)

* ***Stardew Valley*** (modern .NET 6 on mainline—runs natively on ARM64 `dotnet` with ARM64 `SDL2`/`OpenAL`)
* ***Barotrauma*** (heavy CPU-bound submarine sim—huge win on ARM64)
* ***CARRION***, ***Transistor***, ***Pyre***, ***The Swapper***
* ***Jump King***, ***Unrailed!***, ***ScourgeBringer***, ***Let's Build a Zoo***, ***Yuppie Psycho***, ***OneShot: World Machine Edition***

---

### 3. Practical Tips for Extending Your Rust Nativizer to .NET

When you add your `.NET` adapter, you'll only need to handle **two runtime flavors**:

1. **Legacy Mono / MonoKickstart (`.exe` + `FNA.dll` + `monoconfig`):** Launch the game's `.exe` directly with native ARM64 `mono` (or an ARM64 build of `MonoKickstart`) and point `LD_LIBRARY_PATH` at a cached ARM64 `fnalibs` directory (`libSDL2`, `libFNA3D`, `libFAudio`, `libtheorafile`).
2. **Modern CoreCLR / .NET 6–8+ (`.dll` + `*.runtimeconfig.json`):** Read the target framework from `*.runtimeconfig.json`, invoke native ARM64 `dotnet <Game>.dll`, and supply ARM64 `SDL2`/`FAudio` native libraries—setting `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1` if ICU isn't bundled.

*(Tip: SteamDB's automatically detected tech lists—`steamdb.info/tech/SDK/JVM/`, `/SDK/LWJGL/`, `/Engine/FNA/`, and `/Engine/MonoGame/`—are a great reference for pulling AppIDs when building your manifest.)*