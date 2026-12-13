***Eden Crafters*** (`AppID 2570210`) is a **surprise jackpot** for your Rust nativizer. Even though it looks like a 3D Unity or Unreal survival-factory game, Osaris Games actually built it on **Java 17 + LWJGL 3 (OpenGL)**—the exact same runtime stack you just solved for *Necesse*.

---

### Why *Eden Crafters* Is an Even Bigger Win Than *Necesse*

| Aspect | *Eden Crafters* Details | Why It Matters for Your Swapper |
| --- | --- | --- |
| **Runtime Stack** | **Java 17** + **LWJGL 3** (GLFW + OpenGL) | Directly reuses your *Necesse* OpenJDK 17 + ARM64 LWJGL 3 pipeline. |
| **Steam Depot Type** | **Windows-only** (`EdenCrafters.exe` wrapping its bundled JRE + `AlchemistPGjar`) | Swapping to native ARM64 Linux OpenJDK eliminates **three layers at once**: FEX-Emu, Proton/Wine, and x86 HotSpot double-JIT. |
| **CPU Workload** | 3D open-world factory automation (conveyors, machines, voxel terrain morphing) | Heavy simulation ticks make it a dramatic showcase for removing FEX's software TSO memory barriers on ARM64.

 |
| **Zero-Cost Test Target** | Free **Demo (`2973900`)** and **Prologue (`2811830`)** on the same JVM + LWJGL 3 stack | You can inspect the depot layout and validate your fingerprinter without needing to buy the full game first. |

---

### Four Wrinkles to Watch for (Windows-Only Java → Native Linux ARM64)

Because *Eden Crafters* only ships a **Windows** depot (unlike *Necesse*'s native Linux depot), your Rust nativizer will hit a few new edge cases that are great to solve once for all Windows-only Java games:

1. **Non-Standard Launcher & Archive Name:** Instead of a plain `Game.jar`, *Eden Crafters* launches through `EdenCrafters.exe` (which invokes its bundled Java 17 JRE against `AlchemistPGjar`, as confirmed by community mod loaders like *EdenLoader*). Your fingerprinter should inspect the `.exe`'s embedded launch config or scan for the main game archive and bundled `jre/` rather than assuming `<GameName>.jar`.
2. **Windows Path & Save-Location Bridging:** Because the game expects Windows environment conventions (`%APPDATA%` / `USERPROFILE` and backslashes), verify where `edencraftersLogs.txt` and world saves land when run natively under Linux OpenJDK—and bridge them to the Proton prefix save folder so Steam Cloud stays in sync if you ever fall back to Proton/FEX.
3. **3D OpenGL Shaders on Adreno 740 / 830:** Unlike 2D *Necesse*, *Eden Crafters* compiles a full 3D OpenGL shader pipeline for terrain and lighting. On Armada OS, A/B test native Freedreno OpenGL against **Zink over Mesa Turnip** (`MESA_LOADER_DRIVER_OVERRIDE=zink`) with `MESA_GLTHREAD=true` and `MESA_SHADER_CACHE_MAX_SIZE=4G`.


4. **LWJGL 3 Focus Loss & Steamworks Co-op:** Linux Proton users have reported LWJGL 3 window-focus quirks (pausing rendering to a black screen on launch), and SteamDB notes external-controller quirks on SteamOS. Pinning GLFW to X11/XWayland inside Gamescope—and checking whether co-op/cloud relies on `steamworks4j` (just like *Necesse*)—will be your main Phase 1 checks.

