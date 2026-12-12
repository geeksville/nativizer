***Terraria* is one of the best possible targets for your Rust nativizer—and arguably cleaner than *Stardew Valley*—provided you target its Linux Steam depot (FNA) rather than its Windows depot (XNA).**

Unlike *Transistor*, *Terraria*'s Linux build has **zero proprietary audio or video middleware** (no FMOD, no Bink). Every native dependency besides Steamworks is open-source (`fnalibs`: `SDL2`, `FNA3D`, `FAudio`, `libtheorafile`).

---

### Existing ARM64 *Terraria* Efforts on Handhelds

| Approach / Project | Runtime / Stack | What It Runs | Limitation vs. Your Steam Nativizer |
| --- | --- | --- | --- |
| **tModLoader (Official Steam App)** | Modern **.NET** + FNA | Modded PC *Terraria* (1.4.4+); **already supports Linux ARM64 (`aarch64`) natively** | Separate Steam AppID from vanilla *Terraria*; still requires Steam's x86 client on Armada to launch it cleanly. |
| **Manual ARM64 MonoKickstart + FNA swaps** (e.g., `TerrariaArmMac`, Linux ARM64 guides) | ARM64 `MonoKickstart` / `mono` + compiled ARM64 `fnalibs` | Vanilla PC *Terraria* (Linux/macOS FNA depot) | Manual file replacement inside the game folder; breaks on Steam verify/updates. |
| **Android APK Compatibility Loaders** (e.g., R36S / Linux handheld ports) | Native ARM64 ELF loader running the Android Unity IL2CPP `.so` libs | Mobile Android *Terraria* (1.4.5.x) on ARM64 Linux handhelds | Not the PC version—no Steam Cloud, no PC mods, mobile UI/controls. |
| **Community `.NET` Ports** (e.g., *Terraria Unified*) | Modern `.NET 10` + updated FNA/SDL3 (`dotnet Terraria.dll`) | Standalone patched vanilla 1.4.5.x client/server | Requires manual install/symlinking rather than zero-touch Steam launching. |

---

### Two Key Gotchas for Your Rust Nativizer

1. **Linux Depot (FNA) Only — Reject the Windows Depot (XNA):**
* Steam's **Windows** build of vanilla *Terraria* still uses Microsoft's legacy **XNA / DirectX 9** stack, which cannot be swapped to Linux ARM64 FNA.
* Steam's **Linux** build ships `FNA.dll`, `Terraria.exe`, and `Terraria.bin.x86_64` (MonoKickstart).
* **Fingerprinter rule:** Check for `FNA.dll` + `Terraria.exe`. If the user accidentally has the Windows Proton depot installed (no `FNA.dll`), fall back cleanly to FEX—or log a hint to switch *Terraria* to the native Linux depot in Steam Compatibility settings.


2. **Legacy MonoKickstart (Vanilla) vs. Modern `.NET` (tModLoader):**
* **Vanilla *Terraria*:** Uses **MonoKickstart** (`Terraria.bin.x86_64` + bundled Mono 6.x). Your swapper can bypass `Terraria.bin.x86_64` completely and invoke a cached ARM64 `mono` (or an ARM64 build of `MonoKickstart`) on `Terraria.exe`, with `LD_LIBRARY_PATH` pointing at cached ARM64 `fnalibs` (`libSDL2-2.0.so.0`, `libFNA3D.so.0`, `libFAudio.so.0`, `libtheorafile.so`).
* **tModLoader:** Uses modern `.NET`, so it shares the exact same `dotnet` launch path as mainline *Stardew Valley*.


3. **Steamworks (`CSteamworks` / `Steamworks.NET`):**
* *Terraria* loads `libCSteamworks.so` → `libsteam_api.so` via P/Invoke. Just like `steamworks4j` in *Necesse*, you'll need an `aarch64` build of `libCSteamworks.so` paired with either a local offline stub (for v0.1 single-player/LAN) or your FEX-side `libsteam_api.so` IPC proxy (for Steam lobbies, achievements, and Workshop).



---

### Why *Terraria* Is a Great Second Adapter Target

If you build the **FNA + MonoKickstart** adapter on *Terraria* right after *Necesse*, you don't just unlock *Terraria*—the exact same `mono` + `fnalibs` + `libCSteamworks.so` runtime bundle automatically unlocks ***Celeste*, *FEZ*, *Bastion*, *Rogue Legacy*, *TowerFall Ascension*, *Owlboy*, *Salt and Sanctuary*, and *Axiom Verge*** with almost zero per-game code.