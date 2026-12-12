# Product Context

## Why This Project Exists

ARM64 Linux handhelds (Odin 3, Retroid Pocket 6) run x86 Steam games through **FEX-Emu** and often Proton/Wine. For **bytecode-based** games (Java, LÖVE, .NET/Mono, Unity Mono) this is wasteful: the game's platform-independent code is being translated *twice*, plus a lot of OS/graphics plumbing is emulated for no reason.

Concrete costs for Java games like *Necesse* on FEX-Emu:

1. **Nested JIT** — the bundled x86_64 HotSpot compiles bytecode → x86_64, then FEX recompiles x86_64 → ARM64.
2. **Software TSO memory ordering** — Java's memory model and concurrent GC hammer cross-thread synchronization; without hardware TSO FEX emits software barriers, costing an estimated **10%–35%+ CPU-bound throughput** and raising SoC power draw.
3. **Redundant graphics/OS layers** — x86_64 OpenGL/OpenAL calls go through emulation instead of calling native ARM64 Mesa directly.

Replacing *only* the runtime removes FEX from the gameplay loop entirely, **without touching any Steam-managed file**.

## Users & Stakeholders

- **Primary user:** handheld gamer on Armada OS who wants *Necesse* (later Balatro, Stardew Valley, Core Keeper, …) to run at native speed, longer battery life, and less fan noise, with zero manual file surgery and no risk to their save data or Steam install.
- **Secondary user:** Armada OS maintainers who want vetted, version-pinned native-swap profiles shippable via `/etc/armada/game-tweaks.json`-style configuration.
- **Developer (project owner):** Kevin Hester — needs a fast, sub-second feedback loop and a deterministic regression harness; hence the reproducer-first approach.

## Problems It Solves

| Problem | Product Response |
| --- | --- |
| Double JIT penalty on bytecode games | Native ARM64 OpenJDK runs the unmodified jar's bytecode directly |
| Software TSO / memory-barrier overhead | Native runtime → no FEX translation, hardware memory model |
| Emulated GL/AL calls | Native ARM64 LWJGL natives + Mesa (Freedreno or Zink/Turnip) |
| Installed Steamworks jar ships only x86 natives | Rebuild the ARM64 `libsteamworks4j.so` and pair it with Valve's **official SDK 1.64 ARM64 `libsteam_api.so`**; Armada's ARM64 Steam client provides `steamclient.so`. The game has **no offline mode**, so init must succeed. Stub/proxy is fallback only for x86-only Steam clients. |
| Save data split between Proton and native Linux paths | Pre-launch save bridge reconciles `compatdata/1169040/pfx/...` with `~/.config/Necesse/` and backs up before switching |
| Risky experiments against a slow, opaque real game | `necesse-probe` reproducer: 1–2 s edit-compile-run cycle, fault-injection flags for fallback testing |

## How It Should Work (User Experience)

1. User adds the wrapper to Steam launch options once: `armada-native-swap %command%` (or an Armada OS integration does it implicitly).
2. Press Play. **Nothing visible changes** when the swap works — the game starts fast, saves keep working, controller and audio behave, Steam overlay/achievements remain functional (achievements via the v0.2 proxy).
3. When anything is off (unknown game version, missing runtime, `UnsatisfiedLinkError`, SIGSEGV in the first seconds), the wrapper silently re-`exec`s the original FEX command; the game still starts, just at emulated speed.
4. A diagnostic log at `~/.local/state/armada-native-swap/last-fallback.log` explains what happened, with no user interaction required.
5. Users never run the tool as root, never see files inside `steamapps/common/<game>` change, and can always revert by deleting the launch option.

## UX / Quality Goals

- **Invisible when working, graceful when not.** Fallback is the default failure mode — never a black screen or a Steam error dialog.
- **Sub-20 ms fingerprinting**, sub-15 ms static binary startup; the wrapper must not be perceptible in launch time.
- **Zero-copy Gamescope scanout preserved** — no nested `gamescope`, MangoHud hidden by default (`no_display`), GLFW backend pinned to whichever (Wayland vs. XWayland) keeps direct DRM scanout.
- **User data first**: save bridge takes a lightweight backup before any path reconciliation.
- **Configurability without friction**: layered JSON registry (`/etc/armada/native-swap.json`, then `~/.config/armada-native-swap/overrides.json`) mirrors Armada's own `game-tweaks.json` conventions.

## How "Success" Feels

*Necesse* late-game (25+ settlers) runs at a steady 60 FPS with visibly lower wattage than FEX, launch is faster, and the user cannot tell that a runtime swap happened — until they compare battery graphs. If anything breaks, the next update just works (fallback), and the log tells the developer exactly why.

## Terminology

- **Swap / native swap** — substituting the runtime stack (JRE, LWJGL natives, Steamworks JNI) for ARM64 equivalents; *not* editing game binaries or bytecode.
- **Probe / reproducer** — `necesse-probe`, a miniature app mirroring Necesse's runtime stack for isolated debugging and CI.
- **Mock depot** — `probes/necesse-probe/mock-depot/`, a fake x86_64 Steam install (with x86_64 JRE) used to test the fingerprinter and fallback logic without copyrighted game files.
- **Fallback** — automatically re-running the original `%command%` (FEX-Emu) on failure.
- **Adapter** — per-engine plug-in (Java/LWJGL now; LÖVE2D, .NET/FNA, Godot, Unity Mono later) implementing the common fingerprinter/resolver/launcher interfaces.
