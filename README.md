# nativizer

A lot of games on ARM64 gaming handhelds run through FEX-Emu, which translates
x86 code to ARM while you play. That works, but for games written in Java (or
Lua, or C#) we can possibly avoid that overheat. The game itself is just bytecode. 
The only pieces that actually need translating are the VM and the native libraries 
hanging off it, and those can be swapped for ARM64 builds.

So that's what this does. nativizer runs the game on a native runtime with
native graphics, audio and Steamworks libraries, and leaves everything else
alone. Nothing inside your Steam library changes: no patched jars, no extra
files in the game folder, and "verify integrity of game files" stays a no-op.

If the swap doesn't look right (unknown game version, a library that won't
load, a crash in the first few seconds), the launcher quietly runs the game the
old way instead. Ideally you never notice either path. The difference shows up
in frame times and battery drain, not in dialogs.

## Status

Early days. Right now there's a read-only recon script that documents a real
Necesse install, a design doc, and a pinned target spec. The next step is
`probes/necesse-probe`: a small Java + LWJGL + Steamworks app that mirrors
Necesse's runtime stack so the risky parts can be tested in a couple of seconds
instead of a couple of minutes.

## First target

Necesse (Steam app 1169040) on Armada OS, on an AYN Odin 3 or Retroid Pocket 6.
Other engines (LÖVE, .NET/FNA, Unity Mono) come later, if the pattern holds up
on something real.

## Layout

```text
probes/       recon script, and soon the necesse-probe reproducer
swapper/      the launcher itself (not written yet)
steam-proxy/  fallback bridge for x86-only Steam clients (maybe never needed)
manifests/    per-game compatibility profiles
doc/plans/    design doc, target spec, recon notes
```

## Notes

Everything targets Armada OS, which ships an ARM64 Steam client. Games still
fall back to FEX/Proton for anything nativizer doesn't cover. Build notes,
environment quirks and on-device test plans live in `doc/plans/`.

## License

GPL-3.0. See [LICENSE](LICENSE).
