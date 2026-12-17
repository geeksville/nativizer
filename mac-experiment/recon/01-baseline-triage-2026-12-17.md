# Baseline triage — No Man's Sky shows a black screen (2026-12-17)

> **Follow-up:** the open question of §6/§8 (*which instruction faults?*) is answered
> in `02-fault-2026-12-17.md`: the SIGSEGV is inside the runtime's Objective-C
> dispatch (`mlr_objc_lookup_imp`, `cur->methods.find("level")` on a class pointer
> the runtime never created), reached from `-[WindowNotificationHelper initialize:]`.

**Status: reproducible; the crash site and mechanism are now known (see
`02-fault-2026-12-17.md`), the fix is Stage 2.** This file records what the first
evening of on-device triage established, so the plan (`../PLAN.md`) starts from
evidence instead of guesses. Everything below was gathered over ssh on the Odin 3;
raw logs are in `../artifacts/` (git-ignored).

## 1. What the user sees

Steam → Play with *Machlator (macOS arm64)* picked under *Properties →
Compatibility*. A 1920x1080 window appears (black), nothing is drawn, the
process stays alive until it is stopped. No dialog, no error.

## 2. Where the evidence lives

| Path (on the device) | What |
| --- | --- |
| `…/steamapps/compatdata/275850/machlator/logs/last-run.txt` | everything the run printed: machlator's log **and** the game's stdout. **Overwritten on every launch** |
| `…/compatdata/275850/machlator/logs/machlator_<date>_<time>.log` | the same machlator log, one file per run (kept) |
| `…/compatdata/275850/machlator/{home,shader_cache}` | the game's Mac home + the translated-shader cache |
| `…/steamapps/common/No Man's Sky/No Man's Sky.log`, `FullLog.txt` | the game's own logs (empty: it dies before writing) |
| `~/nms-probe/` | our own runs (see §4), separate data dir so nothing of the user's is touched |
| `mac-experiment/artifacts/nms-2026-12-16/`, `…-12-17-clean/` | copies of the above next to this document |

`machlator-tool` runs `exec machlator … > "$data/logs/last-run.txt" 2>&1`, so the
Steam-run log is truncated at the next launch — always copy it before starting
the game again (the tooling in `../tools/` does).

## 3. The stack we are dealing with

| | |
| --- | --- |
| Game | appid `275850`, buildid `27085133`, 33.07 GB on the SD card, macOS depot |
| Bundle | `No Man's Sky.app`, `CFBundleIdentifier uk.co.hellogames.nms`, `CFBundleShortVersionString 4.70` |
| Executable | fat Mach-O (x86_64 + arm64); arm64 slice at file offset `0x6bb0000`, `__TEXT` vmaddr `0x100000000`, **1,170,507 symbols** (it is *not* stripped — `The Forge` engine names are all there) |
| Machlator | **Armada's package**, `VERSION=0.4.25-1` = upstream `v0.4.25` (`61a1879`) + patches `0001–0002` (upstream PR #51) + `0003–0004` (Armada) — see `armada-os/armada:packages/machlator/{BASE.env,PATCHES.md,RELEASE.env}` |
| GPU / driver | Adreno 830, Mesa **26.3.1** Turnip (`driverVersion 0x06803001`), gamescope `--xwayland-count 2` |
| Vela (this device's AI experiment) | an *upscale* plugin kit is on for this app — `VELA_NPU=1`, `VELA_VK_SPOOF_GPU=nvidia`, `VELA_VK_FSR4=1`. **Excluded as a cause, see §4** |

## 4. Reproduction without Steam, without Vela

Clean env, Vela's implicit layers disabled, our own data dir, `--debug`:

```sh
DISPLAY=:1 SteamAppId=275850 SteamGameId=275850 STEAM_COMPAT_APP_ID=275850 \
STEAM_COMPAT_CLIENT_INSTALL_PATH=~/.local/share/Steam \
MACHLATOR_STEAM_LIBDIR=~/.local/share/Steam/linuxarm64 \
DISABLE_VELA_NPU=1 DISABLE_VELA_NPUSR=1 \
~/.local/share/Steam/compatibilitytools.d/machlator/machlator --debug \
  --data ~/nms-probe --log ~/nms-probe/run1.log \
  "/run/media/armada/sd512/steamapps/common/No Man's Sky/No Man's Sky.app"
```

Result: **the same failure, at the same addresses** as the Steam run. The log
then sees the real device (`Selected GPU: Adreno (TM) 830`, `turnip Mesa driver
… Mesa 26.3.1`) instead of Vela's `NVIDIA GeForce RTX 4090` spoof, and every
`machlator+0x…` / `No Man's Sky+0x…` offset in the stall samples is identical.

Excluded by this run:

- **Vela NPU layer / GPU spoof** — not the cause.
- **Steam's launch chain** (`steam-launch-wrapper`, reaper, the fossilize/overlay
  layers, `vela-launch`) — not the cause. (`pid 12014 != 12013, skipping
  destruction (fork without exec?)` in the Steam-run stderr is
  `gameoverlayrenderer.so`, i.e. Steam overlay noise.)
- **A GPU/driver hang** — no pipeline is ever created, so nothing reached the GPU.
- **Shader translation** — no shader or pipeline activity appears in the log.

## 5. What the log says, in order (both runs)

```
NSWindow makeMainWindow / makeKeyAndOrderFront   window=0x…
sysctl([1,14])  NSWindow setFrame:display: … the frame stays the screen 1920x1080
Sysctl name is Apple M2 (LoPort-Android unknown SoC)     <- the game's own NSLog
cTkSystem mbIsCaptureEnabled: false
MTLCreateSystemDefaultDevice() -> 0x…
AvailableDeviceMemory: 3072 MegBytes
changeCurrentDirectoryPath: '…/No Man's Sky.app/Contents/Resources/GAMEDATA'
sysctlbyname hw.physicalcpu / hw.logicalcpu      CPU count told to the game: 8
fopen ok: '…/No Man's Sky/FullLog.txt' (w)
Caught SIGSEGV: Segmentation Fault                <- printed by the GAME, no MLR_ prefix
[W/MLR_RUN] No first frame yet, 20 s after the start … (sample 1 of 3)
[W/MLR_RUN] No first frame yet, 60 s … (sample 2 of 3)
```

`Caught SIGSEGV: Segmentation Fault` is a string inside the game binary itself
(the family `Caught SIGINT / SIGFPE / SIGILL / SIGABRT / SIGTERM` next to it is
its `signal()` handler). So the guest took a **real SIGSEGV**, printed, and then
went on to write a crash dump (`CrashDumps/`, `NMS_crash_<ts>_<…>.dmp`) — which
it never produced, because it never got that far.

Machlator's own `[CRASH SIGNAL …]` report is **absent by design**:
`runtime/darwin/darwin_signals.cpp` keeps fatal signals for itself *except* when
the guest installed a plain `handler(int)` without `SA_SIGINFO` (a "probe
handler", OpenSSL's armcap pattern), which is exactly what `signal()` gives. NMS
therefore gets the signal and machlator logs nothing.

## 6. The stall stack, symbolized

Machlator prints, per thread, `PC | LR < return addresses` every 20/60/180 s.
The MainThread line (identical in both runs):

```
libc+0x8aa30 | libc+0x8aa10
  < libc+0x91620            pthread_mutex_lock+0xf8      (__lll_lock_wait_private+0xd0 = futex)
  < machlator+0x87907c
  < machlator+0x3ac8dc
  < machlator+0x3a6724
  < No Man's Sky+0x3debf4   HandleSignal(int)+0x188
  < machlator+0x34c8fc
  < linux-vdso.so.1+0x800   (sigreturn trampoline: what follows is the interrupted code)
  < machlator+0x3bc124
  < machlator+0x3ac994
  < machlator+0x3a6724
  < No Man's Sky+0x3171108  -[WindowNotificationHelper initialize:]+0x1ec
  < No Man's Sky+0x3171b08  cTkSystem::ConstructHardware()+0x154
  < No Man's Sky+0x3de4f4   Construct()+0xac
  < No Man's Sky+0x3e9690   cGcAppWrapper::Init()+0xe0
  < No Man's Sky+0x2f27198  -[MetalKitApplication initWithMetalDevice:renderDestinationProvider:]+0x31c
  < No Man's Sky+0x2f26ce4  -[GameController init]+0x70
  < No Man's Sky+0x2f2627c  -[AppDelegate applicationDidFinishLaunching:]+0x70
  < No Man's Sky+0x2f26b60  macOSMain(int, char const**, IApp*)+0x190
  < No Man's Sky+0x3dfe78   main+0x48
```

Read from the bottom: the game is in `cGcAppWrapper::Init` →
`cTkSystem::ConstructHardware` → `-[WindowNotificationHelper initialize:]`.
`+0x1ec` is the instruction *after* a call, so the interrupted code is one of the
calls just before it:

```
0x31710f4  bl  _objc_msgSend$mainWindow
0x3171104  bl  _objc_msgSend$level          <- return address is 0x3171108
0x3171108  str x0, [x19, #0x10]             (self->_level = [mainWindow level])
```

`mainWindow` is the `ForgeNSWindow` the game created a moment earlier — a
**guest** ObjC class, so this is the first send in that function where a guest
instance is asked for a method machlator implements on a superclass. Then the
thread is inside `HandleSignal` — NMS's own SIGSEGV handler — **blocked forever
in `pthread_mutex_lock`**.

So the picture is:

1. **D1** the game takes a SIGSEGV inside the call it makes at
   `-[WindowNotificationHelper initialize:]+0x1e8` (the `[NSWindow level]`
   message send, or in the runtime code that implements it);
2. **D2** its crash handler deadlocks (`pthread_mutex_lock` that nobody will
   release) instead of writing a dump, so the process hangs with a black window
   instead of exiting — this is why the user sees "only a black screen" and not a
   crash.

The exact faulting PC and registers are still unknown: machlator did not print
them (see §5), the game's plain handler has no `siginfo`, and the device has no
gdb/strace. Naming them is the first job of the plan.

## 7. Second, smaller defect noticed while reading the code

`runtime/frameworks/frameworks_core.cpp` implements `-[NSWindow level]` /
`-setLevel:` as **one process-global atomic** (`s_level`) instead of a per-window
property. Nothing in this report depends on it, but NMS sets the level of several
windows and the value leaks between them; it belongs in the same upstream patch
as §6's fix if the fault turns out to live there.

## 8. Open questions

1. Which PC faults: the `objc_msgSend` path, machlator's `-[NSWindow level]`, or
   something reached from it (AppKit notification registration, `NSApp`
   internals, a guest IMP)?
2. Does machlator's `objc_msgSend` handle a **guest class** instance asking for a
   method implemented on a machlator **superclass** for every return-value width?
3. Why does the game's handler block — does it call a Mach/framework API
   (`task_threads`, `thread_get_state`, a Crashpad-style snapshot) that machlator
   answers in a way that never returns?
4. Is a `nms` `GameProfile` needed at all, or is this pure runtime work? (A
   verified patch that skips `WindowNotificationHelper::initialize` is the
   fallback if the AppKit path turns out to be deep — the BG3 pattern, PR #55.)
