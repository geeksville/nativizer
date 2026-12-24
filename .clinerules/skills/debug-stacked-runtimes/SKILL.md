---
name: debug-stacked-runtimes
description: Attribute and debug a failure that crosses several stacked runtime layers - a Windows app under Wine/Proton, x86-64 code under an emulator (FEX) on ARM64, a JVM/JIT, a Mesa/graphics driver, a compositor, the kernel/GPU - on a device where strace/gdb are absent. Use when a crash/abort/hang has no obvious owner, when layer toggles change the symptom, when a "fix" makes the failure appear earlier, or before asking any upstream project to act.
---

# Debugging a failure that spans stacked runtimes

Use this when one symptom can plausibly belong to several layers, and the layers
are opaque to each other: `app (Windows/Java) -> emulator (Wine/Proton/FEX) ->
runtime (JVM/JIT) -> graphics driver (Mesa) -> compositor (gamescope) -> kernel ->
GPU`. It is the procedure that actually nailed such a bug in this repo: see
`doc/plans/eden-fex-crash.md` (wine + FEX + JVM + Mesa, ~4 sessions of evidence)
and `doc/bug-reports/` for the resulting reports.

Not this skill: single-process live debugging, `benchmarking` (performance
claims), `reverse-engineering` (reimplementing a vendor binary), `armor-translator`
(Armor build/prefix-swap details).

## The mental model

Three rules explain most of the confusion:

1. **Every layer can silently substitute something else.** A pbuffer/headless
   context may quietly run on llvmpipe instead of the GPU driver; a missing
   override may leave a *stub* library in place of the real one; an emulator may
   ignore the environment variables you set and read its own config file. A run
   that "passes" on the wrong implementation is worse than no run.
2. **Every layer has its own knob channel.** Environment, a config file, a
   registry, a launcher argument, or an in-process API. Find each layer's
   channel *first* (Wine/Proton's embedded emulator ignored `FEX_*` and only read
   a merged `FEX_APP_CONFIG`; another emulator honoured `FEX_*` directly; and on
   Wine/Proton ARM64EC the x86-64 translator itself is chosen by **prefix registry
   keys** - `HKLM\Software\Microsoft\Wow64\amd64` / `x86` -> DLL name, loaded from
   `drive_c/windows/system32` - not by env, so copying a DLL without changing the
   key is a no-op).
3. **A lower layer can mask an upper layer's bug.** Wine's signal handler
   crashing *inside* the handler hid a Mesa use-after-free for a whole session.
   A masking failure is a *tooling* problem: build the smallest thing that
   removes the mask, then re-measure.

Corollary: **the layer where you *saw* the crash is rarely the layer that owns
the bug.** Ask "who dereferenced what, and who was supposed to own that memory?"

## Phase 0 - Capture the identity of every layer

Record this block with every run; "which build was that?" is the most expensive
question in this kind of work, and it is free to answer up front.

| Layer | What to capture (example sources) |
| --- | --- |
| kernel/platform | `uname -rm`, page size, kernel string, `dmesg`-less device facts |
| emulator | `FEXGetConfig --version`, the emulator library's **SHA-256**, its config file, which patch set it carries; for Wine ARM64EC/WoW64 the `libarm64ec*.dll`/`libwow64*.dll` actually mapped in `/proc/<pid>/maps`, the prefix `Wow64` registry values, and `ARMOR_STATS=1` (`armor: stats ...`) or FEX config |
| JVM/runtime | `java -version` *of the runtime actually used*, `-Xlog`/agent state |
| graphics driver | the app-visible identity: `GL_VENDOR`/`GL_RENDERER`/`GL_VERSION`, `EGL_VERSION`/`EGL_VENDOR`, `vulkaninfo --summary` |
| libraries injected | SHA-256 + `BuildID` (`readelf -n`) of every override `.so`/`.dll` you stage |
| launch path | the full process chain (`/proc/<pid>/exe`, cmdline), the env **allowlist** you passed, the container/runtime image |

Practical notes:

* Print the *runtime-visible* identity, not what you configured: a harness that
  prints `GL_RENDERER` at startup turns "it ran" into "it ran on Adreno 830".
* Guest stdio often never reaches you (Windows processes under Wine/Proton),
  so make probes **write files** (a `Z:` path) instead of relying on stdout.
  For Proton, `proton run` goes through Wine's `steam.exe` stub and drops the
  guest's stdout; `proton runinprefix <exe>` runs wine directly and forwards it.
* Some titles truncate or recreate their log every session: sniff it at 1 Hz.

## Phase 1 - Bracket with toggles (one knob per run)

The cheapest way to attribute a failure is to turn one thing off at a time and
watch the symptom move. Keep a matrix, and expect the *difference between two
rows* to be the answer.

| Toggle class | Examples | What a change means |
| --- | --- | --- |
| worker/threading | `GALLIUM_THREAD=0`, `MESA_GLTHREAD=false` | the failure needs a driver worker thread => an ordering/ownership race, not a plain logic bug |
| driver identity | `LIBGL_ALWAYS_SOFTWARE=1`, `MESA_LOADER_DRIVER_OVERRIDE=…` | survives on software => the driver's own code owns it |
| emulator isolation | JIT off (`O0`), TSO off, multiblock off, thunk isolation | survives only with the JIT off => emulation is implicated (or *needs* the JIT, which is itself information) |
| translator selection (Wine ARM64EC/WoW64) | prefix `HKLM\Software\Microsoft\Wow64\{amd64,x86}` via `reg.exe /reg:64` (`libarm64ecfex.dll` vs `libarm64ecarmor.dll`), DLL copied to `system32`; verify the mapped DLL in `/proc/<pid>/maps` | swapping the translator changes the symptom => the emulator is the owner; restore the keys/DLLs and `system.reg` backup to go back |
| guest/runtime plumbing | no agent vs `-javaagent`, direct `java.exe` vs EXE that creates the JVM | locating where the runtime is created (and what it can load) |
| parallelism | 1 thread/1 context vs many | shared-state races in *your* harness vs the stack |

Rules learned the hard way:

* **A control that can silently degrade to another implementation is not a
  control.** Always also record what the control actually got (see Phase 0).
* When a toggle makes the symptom *disappear*, that is a **diagnosis, not a
  workaround** - never ship it, but do use it to name the owning layer.
* When a toggle makes the symptom *worse or earlier*, you have probably touched
  the mechanism, not the bug: re-read the ordering assumptions (Phase 4).
