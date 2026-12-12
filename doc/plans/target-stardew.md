Yes—several community projects already run the desktop PC version of *Stardew Valley* natively on ARM64 handhelds (including AYN Odin and Thor devices), though **none of them is an automatic, zero-copy Steam launch wrapper for Armada OS**.

---

### Existing Ways *Stardew Valley* Runs on ARM64 Handhelds

| Project / Method | Target OS | Runtime Used | Limitations vs. a Steam Nativizer |
| --- | --- | --- | --- |
| **PortMaster (Official Port)** | ARM64 Linux (ROCKNIX, ArkOS, etc.) | `mono-6.12.x-aarch64` squashfs runtime | Requires switching Steam to the legacy **`compatibility` beta branch** and manually copying files into `ports/stardewvalley/gamedata/` (no Steam Cloud or auto-updates). |
| **`portmaster-stardew-valley-mainline`** (`Producdevity`, MIT) | ARM64 Linux (PortMaster) | Side-by-side **`.NET 6.0.32` (`linux-arm64`)** + patched MonoGame | Runs the **regular Steam mainline build** with **SMAPI** mod support, but still requires manually copying Steam files into a separate `gamedata` folder rather than launching in-place from Steam. |
| **Cinderbox** (`Ekyso/Cinderbox`) | **Android** (Odin, AYN Thor, Retroid) | Native Android ARM64 launcher + custom SMAPI fork | Runs the official desktop PC version on Android with ~99% mod compatibility and Steam depot downloading (v0.8.0+), but it is Android-only and doesn't help on Armada OS. |
| **Native Android APK / ELF-Loader Wrappers** | Android (or Linux via ELF loader) | Official mobile ARM64 build | Runs out of the box on Odin's Android side (and hobbyist wrappers like `sdvnextos` run the APK libs on Linux handhelds), but lacks desktop Steam Cloud and full PC mod parity. |

---

### Why This Is a Goldmine for Your Rust Nativizer

Instead of starting from scratch on your `.NET` / MonoGame adapter, **`Producdevity/portmaster-stardew-valley-mainline`** already did the hard compatibility debugging for Steam's mainline Linux build—and published the exact recipe under MIT:

* **Pin `.NET 6`, not `.NET 8`:** Mainline *Stardew Valley* targets `net6.0`; forcing major-version roll-forward onto `.NET 8` breaks reflection and dynamic loading used by the game, SMAPI, and Harmony mods, so your runtime cache should serve `dotnet-runtime-6.0.x-linux-arm64` side-by-side.
* **Globalization workaround:** Setting `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1` avoids ICU library mismatches on stripped-down handheld Linux images.
* **MonoGame native layer:** Check their `MonoGame` fork (`portmaster-stardew-mainline` branch) to see which ARM64 `SDL2`/`OpenAL` or MonoGame patches were needed for handheld display/input.

What's still missing on **Armada OS** is the exact thing your Rust tool does: **launching Steam's untouched mainline *Stardew Valley* install directly from Big Picture / Game Mode** with zero file copying, automatic Steam Cloud save sync, and clean fallback to FEX if an update breaks the native swap.