# Plan: make *No Man's Sky* (macOS arm64) run under Machlator on Armada ARM64

Status: **plan + baseline triage done (2026-12-17).** The black screen is
reproduced off-Steam, the failing code is localized (see
`recon/01-baseline-triage-2026-12-17.md`), the cause is not yet named. This
document turns the one-paragraph request in the old version of this file into an
executable, staged track.

Origin (the brief that started this, kept verbatim in
`recon/00-original-brief.md`):

> `mac-experiment/` is the repo's playground for "AI-assisted ports to ARM".
> Track `K1rAQu/Machlator` as a submodule, read it, and make *No Man's Sky* work:
> it is installed on the Odin 3, configured through Machlator, and shows only a
> black screen. Machlator prints useful logs — start there. `Machlator#51`
> (Baldur's Gate 3) is the reference for how a game gets patched.

## TL;DR — what we now know

- Machlator runs the **game's own arm64 Mach-O** on the phone with no CPU
  emulation; it supplies the Darwin/ObjC/AppKit layer and translates **Metal →
  Vulkan (Turnip)** with its own AIR → SPIR-V translator
  (`runtime/graphics/metal/air_*.cpp`).
- NMS (The Forge engine, build `27085133`, macOS build 4.70) gets as far as:
  window created → `MTLCreateSystemDefaultDevice` → cwd to `GAMEDATA` → opens
  `FullLog.txt` → **SIGSEGV**.
- The SIGSEGV happens inside
  `cTkSystem::ConstructHardware()` → `-[WindowNotificationHelper initialize:]`,
  at the `[mainWindow level]` message send (`+0x1e8`, return address `+0x1ec`).
- The game's **own** `signal()` handler (`HandleSignal`, string `Caught SIGSEGV:
  Segmentation Fault`) then **deadlocks in `pthread_mutex_lock`**, so instead of
  exiting it hangs → the user sees a black window that never goes away.
- Machlator stays silent because it deliberately lets a guest's plain
  `handler(int)` (no `SA_SIGINFO`) handle fatal signals
  (`runtime/darwin/darwin_signals.cpp`) — the guest's own crash handler is the
  one that deadlocks.
- **Excluded:** the device's Vela NPU layer/GPU spoof, Steam's launch chain and
  overlay, the GPU driver, and shader translation (no pipeline is ever created).

So the work is: (1) get the fault PC/registers out of Machlator, (2) fix what it
names, (3) keep going until a first frame, (4) upstream it, (5) keep the loop for
the next game.

## Goals

1. **NMS boots to its own menu on the Odin 3 inside Game Mode**, through the
   Machlator compat tool, with the depot untouched and no Vela dependency.
2. The fixes are **upstream-shaped**: small patches on top of
   `K1rAQu/Machlator@main`, each with the log evidence that justifies it, so they
   can go to PRs like `#51` rather than living in a fork.
3. The device build stays reproducible: a documented way to build an
   **unstripped** `linux/out/machlator` and install it as the compat tool
   (`0.4.25-1` Armada package today), so every claim can be re-checked.
4. A **repeatable loop** for the next game: `tools/nms.sh run` (one command,
   artefacts collected, stacks symbolized) instead of hand-driven Steam launches.

## Non-goals (this track)

- No work on the Windows depot / Proton path for NMS; no FEX/Proton debugging.
- No changes to `nativizer`'s Java runtime swap (sibling track).
- No game-file edits: no patched `.app`, no injected dylib in the depot. Fixes
  live in the runtime (or in a `GameProfile` with *verified* patches, the
  `runtime/game/verified_patch.hpp` mechanism the other profiles use).
- No performance work until a frame is on screen; the tuning knobs (FSR/LSFG,
  memory budget) come later.

## Environment

| Item | Value |
| --- | --- |
| Device | AYN Odin 3, `armada@odin3`, Armada `20261214.f3f57ca`, kernel 7.2.6, Adreno 830, 8 CPUs, 14.9 GB, Game Mode (`gamescope --xwayland-count 2`) |
| Game | appid `275850`, buildid `27085133`, macOS depot (`No Man's Sky.app`, `uk.co.hellogames.nms`, 4.70), 33 GB on the SD card |
| Machlator | Armada package `0.4.25-1` = upstream `v0.4.25` (`61a1879`) + Armada patches `0001–0004`; compat tool at `~/.local/share/Steam/compatibilitytools.d/machlator/` |
| Upstream source | submodule `mac-experiment/machlator` (tracks `K1rAQu/Machlator@main`; the dev base is its local branch `upstream-main` = upstream `main` `d5088dd`, 0.4.74 + PR #77 OpenGL + PR #83 Project Zomboid; it contains our NMS series — PRs `#65`/`#67`/`#73` — the Vela FSR 4 PR `#71`, and the eleven common fixes merged in PR `#83`) |
| Driver | Mesa **26.3.1** Turnip, system loader, gamescope WSI |
| Builder | `linux/build.sh` (image `linux/docker`, amd64 base, cross-compiles to aarch64) — runs in **podman/docker on the workstation**; the device's own podman is the fallback |
| Vela plugin | ON for this app (`VELA_NPU=1`, `VELA_VK_SPOOF_GPU=nvidia`) — the loop disables it by default |

## Layout

```text
mac-experiment/
├── PLAN.md                     # this file
├── README.md                   # index + quick start
├── machlator/                  # git submodule, upstream K1rAQu/Machlator (never patched in place)
├── patches/                    # our patch series on top of the submodule (Stage 2)
│   └── nms/                    # 0001-*.patch …, each headed by the log line it answers
├── recon/                      # findings, dated, evidence-first
│   ├── 00-original-brief.md
│   └── 01-baseline-triage-2026-12-17.md
├── tools/
│   ├── nms.sh                  # workstation wrapper: run / collect / symbolize / steam
│   ├── run-nms.sh              # on-device runner (clean env, Vela off, timeout, artefacts)
│   ├── symbolize.py            # No Man's Sky+0x… → symbol (game symtab); machlator+0x… → symbol (unstripped build)
│   └── build-machlator.sh      # build linux/out/machlator from submodule + patches/ (Stage 1)
└── artifacts/                  # git-ignored: run logs, symbolized stacks, builds
```


## Stages

| Stage | Question it answers | Output | Gate |
| --- | --- | --- | --- |
| **0. Loop & plumbing** ✅ | Can we reproduce and capture the failure in ~40 s without Steam? | submodule, `tools/`, `recon/01` | one command reproduces the black screen + symbolized guest stack |
| **1. Name the fault** ✅ | Which instruction faults, with what address and registers? | diagnostic patch, unstripped build, `recon/02` | faulting `module+offset`, fault address, bad value identified |
| **2. Fix D1/D2** ✅ | What is wrong, and how do we stop the silent hang? | `patches/nms/fixes/0001`, `patches/nms/debug/0002`–`0003`, tests | run no longer hangs or crashes; log names the next blocker |
| **3. Iterate to the menu** ✅ | What else does The Forge need? | `recon/03` iteration table + fixes | main menu on screen in Game Mode ✅ — menu, warp and the first planet render (`recon/03` rows 5–10) |
| **4. Playable & measured** 🟡 | Input, audio, saves, performance? | measurements + `benchmarks.md`; **the remaining issues below** | playable on the planet, but R1–R5 are open; the 10-minute measured session comes after R3 |
| **5. Upstream & package** | Can this ship without a fork? | PRs to Machlator, Armada package bump | device runs a released build with the fix |
| **6. Generalize** | How do we do the next game in a day? | skill doc + `tools/` generalization | second game triaged with the same loop |

### Stage 0 — loop and plumbing ✅ (done 2026-12-17)

Done:

- `machlator/` submodule added (upstream `main`; rebased onto `5de3795` = 0.4.58 +
  #51/#54/#55/#59/#61/#63/#64 for the PRs on 2026-12-17), `.gitmodules` committed;
  **never patched in place** — our changes go to `patches/`.
- `tools/run-nms.sh` (on-device) + `tools/nms.sh` (workstation): clean env,
  `--debug`, Vela layers off by default, `timeout -s TERM`, and one folder per
  run (`run.log`, `stdout.txt`, `stderr.txt`, `cmd.txt`, `env.txt`,
  `summary.txt`) pulled into `artifacts/runs/<stamp>/` with a symbolized stack.
- `tools/symbolize.py`: `No Man's Sky+0x…` → symbol via the game's 1.17 M-entry
  symbol table; `machlator+0x…` once an unstripped build exists.
- `recon/01-baseline-triage-2026-12-17.md`: the evidence, the symbolized stack,
  and what is excluded (Vela, Steam chain, driver, shaders).

Gate: `tools/nms.sh run 25` returns `rc=124`, `Caught SIGSEGV` in the log, the
same `MainThread` stack, and `artifacts/runs/<stamp>/symbolized.txt` naming
`-[WindowNotificationHelper initialize:]+0x1ec` and `HandleSignal(int)+0x188`. ✅

### Stage 1 — name the fault ✅ (done 2026-12-17)

**Where we started.** Machlator could not say where the fault was: NMS installs a
plain `handler(int)` (no `SA_SIGINFO`), `runtime/darwin/darwin_signals.cpp`
deliberately hands fatal signals to such a "probe handler", and that handler
(NMS's `HandleSignal`) deadlocks in `pthread_mutex_lock`, so the game's own dump
never appears either.

Done:

1. ✅ **`tools/build-machlator.sh`** — builds an unstripped runtime from a *copy* of
   the submodule (`git archive` + `git am patches/nms/*.patch`) in upstream's own
   cross image (`linux/docker`, amd64 → aarch64, `python3 linux/build_linux.py`
   without `--package`, so `linux/out/machlator` keeps `.symtab`). Result
   `artifacts/build/machlator-<base7>-patched`; `--install` puts it on the device
   as the **second** compat tool `machlator-dev` ("Machlator DEV (macOS arm64)",
   its own `compatibilitytool.vdf` id) so the Armada `0.4.25-1` package stays.
2. ✅ **`patches/nms/debug/0001-signals-report-a-guest-handled-fatal-signal-before-t.patch`**
   (author `Kevin Hester <kevinh@geeksville.com>`) — `MACHLATOR_TRACE_SIGNALS=1`
   (off by default): for a fatal signal a guest installed with a plain
   `handler(int)`, `darwin_signals.cpp` installs `guest_fault_trace_thunk`, which
   writes the runtime's crash report (`report_fault`, the body of `crash_handler`
   moved into a reusable function) and then runs the guest handler unchanged. JIT
   faults the guest turns into exceptions are still dispatched, not reported; the
   report says the guest handler still runs after it.
3. ✅ Re-run with `TRACE_SIGNALS=1 MACHLATOR_BIN=dev` (`tools/nms.sh run 60`), then
   symbolized the runtime side with `addr2line`/`llvm-objdump` from the unstripped
   build and the guest side with the game's symbol table.
4. Not needed: the report was conclusive (no gdb, no `/proc` sampler).

**What it found** (`recon/02-fault-2026-12-17.md`): the SIGSEGV is **in the runtime's
Objective-C dispatch**, not in the game:

```
PC  machlator+0x3c6a3c:  ldr x23, [x20, #8]        ; load __bucket_list_ of a hash table
    x20 = 0xaaab3f800030 = &cur->methods,  cur = 0xaaab3f800000 (unmapped, page-aligned)
    addr 0xaaab3f800038  code 1 (SEGV_MAPERR)
symbol: std::__ndk1::__hash_table<…, machlator::objc::SelNameHash, …>::find<string_view>
        inlined into mlr_objc_lookup_imp (runtime/objc/objc_runtime.cpp:1708)
caller: guest -[WindowNotificationHelper initialize:]+0x1ec, i.e. the [mainWindow level] send
```

So `mlr_objc_lookup_imp` walked a class chain and dereferenced a **class pointer the
runtime never created**: `normalize_class()` passes unknown pointers through
(`return host ? host : static_cast<ObjcClass*>(ptr)`) and `is_valid_heap_objc_ptr()` is
a shape check (`>= 0x10000`, 8-byte aligned) that any such pointer passes. The
selector being resolved was `level`.

Gate met: faulting instruction, symbol+offset, fault address, the register
(`x20`/`x24` → `cur`), and the guest call site are all named. ✅

### Stage 2 — fix the crash and the silent hang ✅ (done 2026-12-17)

Both defects are fixed and the fixes are validated on the device; the record is
`recon/02` §"Stage 2 — what was done". What it took:

| Fix | Patch | What it changed |
| --- | --- | --- |
| The class walk never reads foreign memory | `0002` | a registry of the runtime's classes; `is_host_class()` before every `cur->methods`; a written-over isa is healed from the object's header or from the isa the runtime wrote into the game's memory; regression test `tests/test_objc/objc_class_chain_test.cpp` |
| The window was freed | `0003` | a window on screen holds a reference (AppKit's rule): `makeKeyAndOrderFront:`/`orderFront:`/`orderFrontRegardless`, dropped by `close`/`orderOut:`/`setIsVisible:NO` |
| A stuck guest crash handler | `0004` | 2 s watchdog: report + exit `128+sig` instead of a black window for ever (validated on the real hang with the trace off) |
| Probes are not crashes | `0005` | one report per signal number; the watchdog only for SIGSEGV/SIGBUS/SIGABRT (fold into `0001`/`0004` before upstream) |

The diagnosis that made `0003` possible came from the new logs: `freed the last reference
of a ForgeNSWindow … caller openWindow()+0x4a4` and then `receiver … holds 0xaaaa3f800000
as its isa`. The Forge releases its window right after showing it, which a Mac tolerates
because AppKit keeps a visible window alive.

Gate met: `tools/nms.sh run 45` ends `rc=124` (the timeout) with **no** SIGSEGV, no
deadlock, no refused class — the game is alive and has moved on to a plain startup stall
(since fixed; the rows below are the record).

Once the run no longer dies silently, every iteration is: run → read the log →
symbolize → smallest fix → repeat. One row per iteration lives in
`recon/03-boot-log.md` (`#`, date, blocking log line, fix, next blocker).

**First row (open): play it.** The PlayFab Party crash is fixed too (`0009`:
`+[NSDictionary dictionaryWithContentsOfFile:]` implemented, plus the standard
`/System/Library/CoreServices/SystemVersion.plist` a Mac always has — Party built
`{"OSVersion", [[dict objectForKey:@"ProductVersion"] UTF8String]}` with no nil check,
so the unimplemented selector was `std::string(nullptr)`). With `0001`–`0009` the game
**runs**: a 90 s run presented 3120 frames at 30.1 fps (1.47 M draws, 61 M vertices,
2.5 GiB RSS), no SIGSEGV, no stall, and `timeout -s TERM` made it quit properly
("*Quit asked by the player*", `main() returned 0`). Details:
`recon/03-boot-log.md` row 6.

What is left at that row (row 7 in the log):

**Then rows 8–9 — the black screen** (`recon/04-black-screen-2026-12-17.md` §1–§10): the player saw a
black window although the game ran to the main menu. Measured and narrowed (`0010`–`0013`), then
**root-caused and fixed (`0014`)**: `-[MTLFunction newArgumentEncoderWithBufferIndex:reflection:]`
always returned `*refl = nil`, so NMS's `createFunction` (`0x3025868`) built an empty
`djb2(name) -> argumentIndex` map and wrote **0** members to every argument encoder (`VS[1]`/`FS[1..3]`
unbound or zeroed → `rcp(0)` NaN clip positions). Returning the reflection tree from `argenc::Layout`
(`0014`) restores `360+` encoder writes, real projection/transform matrices and bindless IDs, and
produces the **first non-black pixels on screen** (`Flash probe` `avg 2 max 6` during splash; GPU
time `3.7 → 12.2 ms/frame`). Next: check the menu visuals on-device (the 2nd 10 s 8x8 probe still
averaged 0 — dark starfield vs. missing `MTLRenderPipelineReflection` / `vertexArguments`).

| Area | What the log will show | Where |
| --- | --- | --- |
| AppKit/ObjC | `Unimplemented ObjC selector: -[…]`, `UNRESOLVED ObjC class …` (already seen: `MTLIndirectCommandBufferDescriptor`, `GKDialogController`, `GKAchievementDescription`, `NSHost`, `CIImage`/`CIContext`) | `runtime/frameworks/frameworks_core.cpp` + its `.inl` files |
| coreutils | `FSEventStream*`, `CGWindowList*`, `NSFileSystemSize`, libc++ `std::filesystem` symbols | `runtime/frameworks/frameworks_ext.cpp`, `runtime/darwin/libcxx_bridge.cpp` |
| Metal feature queries | an unresolved import or a placeholder answering nil where the engine branches on it | `runtime/graphics/metal/metal_runtime_device_extra.inl` |
| Shader translation | `AIR …` lines, translation failures, the shader dump dir | `runtime/graphics/metal/air_*`; `#51`'s second commit is the worked example |
| Pipeline / first frame | `Frame stall: no present …` with new stacks | back to the Stage 1 tooling |
| Frame rate | a steady **30.1 fps** in the menu/loading state (vsync? the game's own cap? the translator?) — compare with a Mac, and read `--debug`'s Metal counters | `runtime/graphics/metal/`, MangoHud on the device |
| A session | what only a player finds: the menu, a world, input, saves | Game Mode launch, `recon/03` row 7 |

Notes:

- The game is 31 GB with a 222 MB executable and a lot of shaders: the first real
  start may build thousands of pipelines. `<data>/shader_cache/v68` keeps them,
  so never wipe it between iterations.
- `MACHLATOR_GAME_MEMORY_MB` is how the launcher tells the game what it has (the
  APK's "Memory for the game"); the log currently reports 3072 MB. Leave it at
  the default until the menu renders, then tune.
- Everything must work in **Game Mode** (gamescope `focus=275850`), not just in
  an ssh-launched window: a working off-Steam run is necessary, not sufficient.

Gate: the main menu is on screen, through the compat tool in Game Mode, with no
frame stall and a frame counter that advances.

### Stage 4 — playable and measured

- Input: gamepad through `runtime/frameworks/gamecontroller` + Steam Input naming;
  mouse/keyboard.
- Audio: the CoreAudio/`AVAudioEngine` path (`runtime/audio/`) — NMS is a Wwise
  title (`AkAudioEngineEventListener`), so watch for `AkSoundEngine` calls.
- Saves: the game writes under the Machlator Mac home
  (`<compatdata>/275850/machlator/home`); back it up before experiments and
  decide on Steam Cloud (`host_cloud.cpp` pulls/pushes around the run). The
  Windows depot has its own Proton prefix — never silently mix the two trees
  (same rule as the nativizer save bridge).
- Measurement: reuse the repo's benchmarking discipline
  (`.clinerules/skills/benchmarking/`) — FPS from the gamescope stats pipe gated
  on `focus == 275850`, plus CPU/RAM/watt from the nativizer `measure` ideas.
  Record in `mac-experiment/benchmarks.md` and cross-link `doc/benchmarks.md`.
- Fair A/B: the same depot's **Windows** build through Proton+FEX on the same
  device is the reference; both are translation layers, so the comparison is
  meaningful. Never benchmark with a Vela kit on unless that is the question.

Gate: a 10-minute session — menu, load a save, fly, quit — clean exit, no core
dump, numbers written down.



### Stage 5 — upstream and packaging

1. **PR: signal diagnostics** (`MACHLATOR_TRACE_SIGNALS` + the deadlock watchdog).
   General, small, justified by issue `#57`.
2. **PR: the D1 fix** (per-window `level` and/or the objc dispatch fix), with the
   symbolized stack as evidence.
3. **PR (only if needed): the `nms` profile** — verified patches in the style of
   `runtime/profiles/bg3/` and Armada's `0004-profiles-start-Baldur-s-Gate-3-…`.
4. **Armada package**: bump `packages/machlator` (`BASE.env` tag/commit,
   `RELEASE.env` `VERSION=<upstream>-N`, drop merged patches from `PATCHES.md`,
   keep the rest). Their flow already builds and releases from `main`.
5. Keep `K1rAQu/Machlator#57` updated with logs and PR links; no game files and
   no PII (NMS's own logs contain SteamID paths — redact before attaching).

Gate: the device plays NMS through a *released* Machlator (or the Armada
package) with our patches merged upstream.

### Stage 6 — generalize

- Turn this loop into a written procedure (`mac-experiment/README.md` or a
  `.clinerules/skills/` entry): the triage order used here (`Caught SIG` →
  `[CRASH SIGNAL]` → frame stalls → unimplemented selectors → unresolved
  imports), the symbolized-stack trick for guest binaries that keep `LC_SYMTAB`,
  how to build an unstripped runtime, and how to keep the device's Vela kit out
  of an A/B.
- Generalize `tools/` for any app id/bundle (today it knows NMS's paths).
- Pick the next target from the gap between upstream's supported list and what
  this device actually runs — and from the games the user plays.

## Remaining issues — after the first playable session (2026-12-17)

The planet renders and the game is playable (30 fps, accurate lighting, clean exit). What is left, in
the order a player notices it. Each entry keeps the house rule: the symptom, the suspicion, **where**
it lives, and the next step that would confirm or refute it.

### R1 — Controller button labels show `!`

The UI draws an exclamation point wherever a controller button glyph (A, B, X, Y, …) belongs, so the
game could not resolve a glyph set for the pad it sees — most likely because the macOS
controller-identity API is stubbed or answers a value it does not recognise.

- **Where:** `runtime/frameworks/frameworks_core.cpp:3224` — `-[MlrGCController productCategory]`
  returns a fresh `@"Xbox One"` and `-vendorName` `@"Machlator Virtual Controller"`. On a Mac those
  are the **GameController framework's constant objects** (`GCProductCategoryXboxOne`,
  `GCProductCategoryDualSense`, `GCProductCategoryDualShock4`). A game that compares by pointer
  (`cat == GCProductCategoryXboxOne`) gets NO from every string we synthesise; the log already names
  the consumer at `frameworks_core.cpp:2346` ("`-productCategory` is compared against
  `_GCProductCategoryDualSense/DualShock4/XboxOne` for glyphs").
- **Also check:** the Steam Input path (`linux/host/host_input.cpp`) — in Game Mode the pad is a Steam
  Input virtual controller, and if the game reads *Steam's* controller type (`ISteamInput` /
  `GetControllerTypeForHandle`) instead, an unset handle gives the same fallback.
- **Fix written (`fixes/0014`, 2026-12-17):** `register_framework_shims` now records the object each
  `_GCProductCategory*` symbol resolves to, and `-[GCController productCategory]` (the mouse and keyboard
  ones too) hands that same object back — so a pointer comparison matches, as it does on a Mac. The first
  answer is logged with whether it matched the constant, and `_GCProductCategoryMouse` /
  `_GCProductCategoryKeyboard` are bound (they were missing). **To confirm on the device:** the button
  labels should appear, and the run log should say
  `GCController -productCategory: "Xbox One" (is the framework constant 0x…)`.
- **If the glyphs are still wrong:** turn the selector logging on and see whether the game asks for
  something else (`-vendorName`, `+[GCController controllers]`, the connect notifications) or reads
  Steam's controller type (`ISteamInput` / `GetControllerTypeForHandle`, `linux/host/host_input.cpp`) —
  in Game Mode a DualSense may reach the game as a Steam Input virtual pad whose *type* picks the glyphs.

**Root cause analysis (2026-12-17, after the `fixes/0014` fix left the glyphs unchanged):** it is not the
GameController API. NMS draws a button prompt from a **per-controller spec file**, and the `!` is its
"unidentified pad" case:

```
Metadata/Input/Devices/TkControllerSpec{Xbox,PS5,DS4,Switch,SwitchPro,Default,KeyboardMac,Mouse}.mXml
```

`TkControllerSpecDefault` is the one with no button glyphs. The pad is identified three ways:

| Path | What the game uses | What we give it |
| --- | --- | --- |
| **Steam Input** — the game ships `GAMEDATA/INPUT/controller_{xboxone,xbox360,ps4,ps5,switch_pro,steamcontroller,…}.vdf`, imports `SteamInput006`, runs `cTkInputManagerSteam` + `SteamInputDeviceConnected_t` callbacks, and carries its own warning "SteamInput failed to initialize. Check that you are running the latest version of the Steam client." | the pad's **type** from the Steam client | only the Steam bridge (`libsteam_api.dylib` → the arm64 `steamclient.so`); **no `SteamInput006` request appears in our run log**, and the bridge logs "Steam host at `<not set>`" |
| **GameController** — gainput `InputDevicePadImplGCKit`, `-extendedGamepad`, and `isKindOfClass:` against **`GCDualSenseGamepad` / `GCDualShockGamepad` (both imported by the game)**. It *calls* `-productCategory` but **never imports `_GCProductCategory*`**, so the constant-object fix in `fixes/0014` cannot be what selects the glyphs | the pad's class / category | a `GCXboxGamepad` (`productCategory` "Xbox One"); **`GCDualSenseGamepad` / `GCDualShockGamepad` are not registered** |
| **IOKit HID** — gainput `InputDevicePadImplHID` + `HIDParser{PS4,PS5,Switch}Controller`, `IOHIDManager*` / `IOHIDDevice*` | the HID pad's VID/PID/product | a virtual pad that is already a *known Xbox*: VID `0x045E`, PID `0x028E`, "Xbox 360 Wired Controller" (`iokit_hid.cpp`) |

So the HID identity is already right; the **Steam Input** path is the one that answers nothing, and it is
the path a Steam build of NMS leans on (`runtime/core/controller_use.hpp` says as much: "Steam Input does
not count: nothing of it reaches a game here").

**What a real Game-Mode run (2026-12-17 14:41, `machlator-dev`, Steam-launched) shows** — collected from
`…/compatdata/275850/machlator/logs/last-run.txt` (also proves the collection path for future runs):

- **Steam mode is on in Game Mode**: `Steam mode: the game's own libsteam_api.dylib is used … (SteamAppId
  275850, Steam host at 127.0.0.1:57343)` and `Steam: Valve's Android client loaded from
  …/linuxarm64/steamclient.so`. So Steamworks/Steam Input *is* reachable there (the earlier suspicion that
  Game Mode falls back to the offline shim was wrong).
- **`-productCategory` is never called** by the game in that run (no log line), and no `SteamInput006`
  interface request is logged → neither of the two paths I suspected was exercised in 20 s. The run
  reached `Present frame #960` and exited cleanly (`game returned 0`); at 85.6 fps / GPU 22 % in the menu
  (so R3 is scene-specific, not a cap).
- **Machlator's remaining unresolved imports** (printed as a summary) are the notable holes:
  `CoreImage 10 (10 data)`, `AppKit 6 (6 data)`, `CFNetwork 13 (10 data)`, `CoreGraphics 10 (4 data)`,
  `CoreServices 7`, `IOKit 8`, `GameKit 2`, `CoreHaptics 1`, `Metal 1`, `libc++ 14`; `CIImage` and
  `CIContext` are **placeholders that answer nil**, and the `kCIContext*`/`kCIImageColorSpace` option keys
  are zeroed slots. NMS's button prompts are *images*, so an image path (Core Image / Core Graphics /
  `NSImage`/`NSBitmapImageRep`) that answers nil is a prime suspect.
- The 20 `…/controller_base/images/api/knockout/{sd_*,shared_*}_sm.png` opens are **Steam's own client
  code** (the bridged `steamclient.so` running in-process, Steam Input's HUD skin), not the game's — do
  not read them as NMS's glyph source.
- Only 3 unimplemented selectors, none image-related: `-[ForgeNSWindow invalidateRestorableState]`,
  `-[<no class> init]`, `-[MlrMTLRenderCommandEncoder useHeaps:count:]`.

**Narrowed further from the 4-minute run (`machlator_2026-12-17_14-51-19.log`, `artifacts/logs/run2/`):**

- The `!` is **an image**, not a font glyph — the player describes "an img icon inside a yellow triangle",
  i.e. NMS's own *"unknown controller"* icon. So the game never decided what kind of pad it has.
- NMS's icons live in its banks and **all open fine** (`NMSARC.TexAtlas.pak`, `NMSARC.fonts.pak`, …); the
  only failed opens are absent settings/PlayFab loggers and `openssl.cnf`. Nothing is missing from disk.
- The 20 `controller_base/images/api/knockout/{sd_*,shared_*}_sm.png` opens are **Valve's own client code**
  (the bridged `steamclient.so`), proven from the game's string tables: its `__cstring`/`__objc_methname`
  contain **no** `knockout`, `controller_base`, `shared_button`, `sd_l1` or `images/api` — a game that built
  those paths would keep the names. That is Steam Input's HUD skin, not NMS's glyphs.
- The bridge logs **every** `CreateInterface()`; the game's Steamworks asks only for `SteamClient017` and
  `SteamClient020` and **never `SteamInput006`** → **NMS's Steam Input never comes up.** That matters
  because Steam Input is the only path that could identify an Xbox pad here: NMS has no Xbox gainput HID
  parser (only PS4/PS5/Switch) and imports no Xbox GameController class (only `GCDualSenseGamepad` /
  `GCDualShockGamepad`), while its Steam side ships `controller_xboxone.vdf` / `controller_xbox360.vdf`.
- `-productCategory` is still never called, and the three unimplemented selectors are unrelated.

- **The diagnostic answered it (run `15-02-41`): `-isKindOfClass:` on GameController classes is never
  checked** (0 hits in a full run), so NMS does **not** decide the pad's type through GameController at all.
  Together with "`-productCategory` is never called", the only remaining path that can identify an Xbox pad
  for this build is **Steam Input** — and that never comes up (above). R1 is therefore a *Steam service*
  item, not a GameController patch: the work is to make the game's `SteamAPI_Init` / `ISteamInput` succeed
  through the bridge (the same missing service shows up as PlayFab blocking — see R6/R4).

- **Correction (same day) — the "Steam Input never comes up" inference was wrong.** Steam Input is obtained
  through `ISteamClient::GetISteamInput` (a **vtable** call, `ISteamClient`+34; `GetISteamGenericInterface` is
  +12), so the absence of a `CreateInterface(SteamInput006)` line proves nothing. And the bridge's own probe
  says the client is *healthy*: `Steam check (15 s after start): the game's client is signed in
  (BLoggedOn yes)` — pipe, user and sign-in all fine. Steam Input is also what moves the player, so it is most
  likely **live**. The open question is then **what type it reports for this pad**: NMS has glyph sets for
  Xbox / PS4 / PS5 / Switch only, and a handheld's built-in controls may reach Steam Input as
  `Generic`/`Unknown` → no glyph set → the triangle icon.
- **Next evidence (cheap, no code):** Steam keeps its own view of every controller at
  `~/.local/share/Steam/logs/controller.txt` — type and VID/PID per device. Read that first (it also covers the
  run that hung). Then test with a **physical Xbox/PS pad**: if the prompts turn into A/B/X, the type is the
  whole story, and it matches the Mac behaviour.

**ROOT CAUSE FOUND (2026-12-17, evening) — the pad is a Steam Deck to Steam:** Steam's own log
(`~/.local/share/Steam/logs/controller.txt`) shows the handheld's built-in controls as

```
!! Controller 15 attributes:
  Type: 100            (Steam's internal "neptune" = Steam Deck)
  ProductID: 4848       (0x12F0)
  Serial: 28de-12f0-2f89db7   (Valve VID 0x28DE)
```
and every config Steam applies to it is `…/controller_base/*_neptune.vdf`. Steam Input *is* enabled for the game
(`Opted-in Controller Mask for AppId 275850: ffff`), so NMS asks Steam Input for the pad's type and gets
`k_ESteamInputType_SteamDeckController` (14 in Valve's SDK 1.64 `isteaminput.h`). NMS has glyph sets for **Xbox /
PS4 / PS5 / Switch / SwitchPro only** → no Deck set → its "unknown controller" icon (the yellow triangle) for
every prompt. On a Mac a real Xbox/PS pad reports as Xbox/PS, which is why it works there.

**Fix implemented (in the runtime, `runtime/frameworks/steam_bridge.cpp`):** the client the game receives has its
vtable copied with `GetISteamInput` (slot 34) and `GetISteamGenericInterface` (slot 12) patched, so the ISteamInput
the game asks for is wrapped in turn and its `GetInputTypeForHandle` (slot 37) reports **XboxOne** whenever Steam
says Steam Deck — the physical buttons on such a handheld are ABXY, so Xbox glyphs are the right set. The real
Steam answer is logged once (`Steam: GetInputTypeForHandle: Steam says 14 (Steam Deck / Neptune), the game is told
3`), and `MACHLATOR_CONTROLLER_TYPE=none|xbox360|xboxone|ps4|ps5` overrides the choice. Indices come from the
verified SDK headers (ISteamClient 38 virtuals, ISteamInput006 48). **Needs one more run to confirm the glyphs
become A/B/X.**

- **TRUE ROOT CAUSE FOUND AND FIXED (`fixes/0015`, 2026-12-17) — two bugs hid the real cause, and the 20 PNG opens WERE NMS!**
  1. **Why the first wrapper never saw `ISteamInput`:** `CreateInterface("SteamClient017")` returns `0x…6400` and `CreateInterface("SteamClient020")` returns `0x…6418` — **two distinct objects with distinct vtables**. The previous `wrap_client_vtable()` used `static std::once_flag once`, so it only wrapped `SteamClient017` (which only our own `probe_client_state` called), while NMS's `libsteam_api.dylib` used `SteamClient020` completely unwrapped!
  2. **Why the glyphs were `!` even when `GetInputTypeForHandle` says XboxOne (`3`):** Disassembling `cTkInputManagerSteam::GetMappedIcon` (`0x10314fb50`), `FindSteamOriginIcon` (`0x10314ff14`), `GetSteamControllerOrigin` (`0x10314fa64`), `LoadSteamInputIcon` (`0x10314fffc`), `Engine::CreateTextureFromMemory` (`0x1013952f4`), and `cEgTextureResource::Load` (`0x101419cac`) revealed the exact pipeline:
     - `GetMappedIcon` calls `ISteamInput::GetDigitalActionOrigins` (slot 18) / `GetAnalogActionOrigins` (slot 22) and passes the returned `EInputActionOrigin` to `FindSteamOriginIcon`.
     - `GetSteamControllerOrigin` looks up the origin in NMS's static table at `0x103748680`: XboxOne (`114..152`) has `type=3` (uses NMS's built-in DDS atlas `TkControllerSpecXbox`), whereas **Steam Deck (`333..405`) has `type=8`**.
     - For `type=8`, `FindSteamOriginIcon` tail-calls `LoadSteamInputIcon`, which calls `ISteamInput::GetGlyphPNGForActionOrigin` (slot 23), `fopen`s the 20 `controller_base/images/api/knockout/{sd_*,shared_*}_sm.png` files (those opens *were* NMS, not Valve!), reads the PNG bytes, and calls `Engine::CreateTextureFromMemory` → `cEgTextureResource::Load`.
     - `cEgTextureResource::Load` checks for `"DDS "` magic; for non-DDS (PNG) it calls **`cTkTextureBase::Load` (`0x103003f78`), which is literally a single `ret` instruction (`0xd65f03c0`) in NMS's macOS binary!** So PNG loading *always* fails with `"Failed to upload texture map"` → `cTkSmartResHandle::Null` → NMS draws its missing-texture yellow-triangle `!` icon!
  3. **Fix (`fixes/0015`):** Wrap **every** `ISteamClient*` instance (`SteamClient017`, `SteamClient020`, …) to intercept `ISteamInput006` (slots 12 & 34), and wrap `ISteamInput006` slots **18 (`GetDigitalActionOrigins`)**, **22 (`GetAnalogActionOrigins`)**, and **37 (`GetInputTypeForHandle`)**: translate Steam Deck type (`14`) and any Steam Deck origins (`333..405`) into `XboxOne` (`3`, origins `114..141`) via `ISteamInput::TranslateActionOrigin` (slot 43). `MACHLATOR_CONTROLLER_TYPE=none|auto|xbox360|xboxone|ps4|ps5` overrides.
  4. **Validated on `odin3` (clean 23-patch build installed to `machlator-dev`):** `SteamClient017`, `SteamClient020`, and `SteamInput006` all wrapped; `ISteamInput origins translated (handle type 3, target 3: e.g. origin 337 -> 118)`; PNG fallback opens dropped from **20 → 1** (only `sd_rtrackpad_click_sm.png`, which has no Xbox equivalent). **Needs one visual check in Game Mode to confirm A/B/X/Y icons appear.**

### R2 — The bottom rows of the picture are offset

The last couple of scanlines are slightly displaced from the lines above them (the player cannot tell
whether it is a time offset or an x-position offset).

- **Suspicion:** the final present/upscale stage leaves the bottom rows stale or shifted — a
  render-target/drawable height mismatch (e.g. 1078 vs 1080 rows), FSR/MetalFX writing a rounded-down
  extent, or the game's banded render leaving its last band's rows from the previous frame.
- **Where:** `runtime/graphics/metal/metal_runtime_present.inl`, the FSR/MetalFX passes
  (`runtime/graphics/metal/` upscale + `runtime/third_party/fsr3/`), the swapchain pass's
  viewport/scissor and the drawable extent, and the game's temporal upscaler (`addTemporalUpscalingEffect`
  — the same struct the `darwin_aligned_alloc` zero-fill fix touched, `fixes/0013`).
- **Next:** `machlator_rtdump` the final pass *and* the last presented image, and compare the last 4
  rows against `machlator_probe`. If the offset moves with the camera it is geometry (the game); if it
  is static it is a stale-row copy in the present stage. `machlator_probe` (or the swapchain-pass
  viewport line) then says whether the pass covers the full height.

### R3 — ~42 fps in a scene while neither the CPU nor the GPU is saturated

The player set the game's in-game cap to **60**, and in this scene it ran at about **42 fps** with
**GPU ≈ 50 % and CPU ≈ 50 %** — so this is *not* the game's cap and not raw throughput. Something
serialises: neither processor is the limit, yet the frame time is ~23.8 ms.

- **Suspects, in order:**
  1. **CPU/GPU serialisation** — if the runtime waits for a frame's GPU work before recording the next
     (or the game's frame-in-flight semaphore blocks), CPU and GPU never overlap and both sit near
     50 %. The runtime already counts exactly this (`metal_runtime_diag_perf_log.inl` prints
     "N cmdbufs, max submit->done … ms | CPU stalls: waitUntilCompleted N x … ms", and the Darwin
     thread line counts Mach `semaphore_signal`/`semaphore_wait` **per frame** and how many blocked).
  2. **One thread is the bottleneck** — a single game/render thread at 100 % reads as ~12 % of an
     8-core SoC and ~50 % of a 2-core budget; the headline CPU number will not show it. Needs
     per-thread CPU (main/render thread vs total).
  3. **Frame pacing / present cadence** — the vsync pacer's sleep or the present path's semaphores
     adding a fixed delay per frame (the same area as R2), or gamescope's refresh.
  4. **A per-frame CPU cost in the translator** — the recording work (draw/dispatch translation,
     argument encoding) on the game's thread, which the perf diagnostics' "Vulkan calls"/"Record
     paths" counters and the CPU profiler would name.
- **Where:** `runtime/graphics/metal/metal_runtime_diag_perf_log.inl` (the frame-pacing line, already
  printed), `runtime/graphics/metal/metal_runtime_submit_completion.inl` + `metal_runtime.cpp`
  (semaphore / `waitUntilCompleted` counts), `runtime/frameworks/vsync_pacer.hpp`,
  `runtime/graphics/metal/*present*`, and the game's own thread layout.
- **Next:** one run with `MACHLATOR_PERF_DIAG=1` on the same scene, and read the frame-pacing line
  (cmdbufs/frame, max submit→done, `waitUntilCompleted` stalls, blocked `semaphore_wait`/frame) plus
  per-thread CPU (main thread vs total). If the GPU is idle *while* the CPU records, or the GPU time
  is large but overlapped by nothing, the fix is frame pipelining (more frames in flight, no
  per-frame wait) rather than a faster translator. Only then does the "how much faster?" benchmark
  matter, and it is measured on this scene at the 60 cap.

### R4 — Networking is not implemented on Linux builds — ✅ FIXED (`fixes/0017`, 2026-12-17)

Every online path was dead because only the Android launcher called `set_host_net()`, so every
`NSURLConnection` / `NSURLSession` / `libcurl` shim request failed with `-1009 "the launcher gave this
runtime no network"` and every `SecTrust` evaluation failed.

- **Fix (`fixes/0017`):** Added `linux/host/host_net.{hpp,cpp}` and called `init_host_net()` from
  `linux/host/host_main.cpp`:
  - **HTTP(S) via `dlopen("libcurl.so.4")`:** zero extra build-time deps in `machlator-linux-cross:3`,
    supports `GET`/`HEAD`/`POST`/`PUT`/`PATCH`/custom methods, headers (filtering client-managed headers
    and suppressing `Expect: 100-continue`), request bodies, gzip/deflate/br auto-decompression (stripping
    `Content-Encoding` and adjusting `Content-Length` to the decoded body length, matching Foundation /
    `HostNet.kt`), redirects, timeouts, 256 MiB cap, `HostHttpProgress` via `CURLOPT_XFERINFOFUNCTION`,
    and `CURLcode → NSURLError` mapping.
  - **`SecTrust` X.509 verification via `dlopen("libcrypto.so.3")` (fallback `1.1`):** verifies DER chains
    against the system CA store and/or caller anchors (`anchors_only` respected) with hostname/IP checks
    (`X509_VERIFY_PARAM_set1_host` / `set1_ip_asc`).
  - **System roots (`runtime/frameworks/frameworks_net.inl`):** `system_roots()` now falls back to Linux
    CA bundle files (`/etc/ssl/certs/ca-certificates.crt`, `/etc/ssl/certs/ca-bundle.crt`,
    `/etc/pki/tls/certs/ca-bundle.crt`, `/etc/ssl/cert.pem`) when Android's `cacerts` dirs do not exist.
- **Validated live on `odin3` against NMS:**
  - `NSURLConnection, SecTrust and the keychain registered (host network: yes)`
  - `POST https://api.gameanalytics.com/v2/…/init -> 200 (50 bytes)`
  - `POST https://merged-nms-auth.nomanssky.com/Steam -> 200 (5429 bytes)`
  - `POST https://merged-nms-static.nomanssky.com/season -> 200 (142967 bytes)`
  - `GET / PUT https://merged-nms-cloudsave2.nomanssky.com/api/CloudSave/v1/accountdata -> 200 (60738 / 0 bytes)`
  - `POST https://A247C.playfabapi.com/MultiplayerServer/ListPartyQosServers -> 200 (1431 bytes)`
- **Follow-up fix for PlayFab Multiplayer / Space Anomaly (`fixes/0018`, `fixes/0019`, 2026-12-17):** With `0017` alone, NMS connected to Hello Games (discovery, cross-save), but the Space Anomaly was empty because **PlayFab Multiplayer's HTTP client (`libHttpClient`) failed every request**:
  1. `NSMutableURLRequest -setHTTPBodyStream:` dropped the request body (`POST /Client/LoginWithSteam` went out empty → 138-byte error) and `-[NSData enumerateByteRangesUsingBlock:]` was unimplemented (response body read as 0 bytes → `nlohmann::json::parse_error`). Fixed in **`fixes/0018`** (plus `NSURLSession -uploadTaskWithRequest:fromData:completionHandler:`).
  2. Even worse, NMS ships **both** `HttpClient.framework` (`SessionDelegate` `inst=24`, `HC_CALL+0x130` = writeFn) and `PlayFabMultiplayerFramework_macOS` (`SessionDelegate` `inst=40`, `HC_CALL+0x138` = writeFn). `register_macho_objc_metadata()` previously clobbered `HttpClient`'s `SessionDelegate` methods with `PlayFabMultiplayer`'s, causing `HttpClient` to read `HC_CALL+0x138` (a heap pointer!) as a function pointer and SIGSEGV on `mlr-urlsession`. Fixed in **`fixes/0019`**: isolate duplicate guest ObjC classes per Mach-O image via `g_raw_class_map`.
  3. **Validated live on `odin3`:** zero crashes, zero JSON errors; `LoginWithSteam` (`200`, 1046 B), `GetUserData`, `GetPlayFabIDsFromSteamIDs`, `GetFriendsList`, `UpdateUserData`, `UpdateUserTitleDisplayName`, `GetTitlePlayersFromMasterPlayerAccountIds`, **`Lobby/FindLobbies` (`200`)**, and `Event/WriteTelemetryEvents` all succeed!
- **Final root cause of empty Space Anomaly (`fixes/0020`, 2026-12-17):** Enabling `PlayFabPartyLogger.json` revealed why NMS immediately called `LeaveLobby` after `JoinLobby`: every single PlayFab Party QoS beacon and Azure relay hostname lookup failed in `CXrnmEndpoint::BeginResolvingNameString` with **`error -5` (glibc `EAI_NODATA`)**! Disassembling `BeginResolvingNameString` (`0x2f650c`) showed PlayFab Party uses a dual-stack `AF_INET6` (`IPV6_V6ONLY=0`) UDP socket and calls `getaddrinfo(host, NULL, {AF_INET6, AI_V4MAPPED | AI_ALL})` (`0x0900`). Machlator's `getaddrinfo_impl()` previously dropped `AI_V4MAPPED`/`AI_ALL` (for Android Bionic), masked `AI_ADDRCONFIG` with the host macro (colliding with glibc `AI_NUMERICSERV = 0x0400`), and returned raw negative glibc `EAI_*` values. Fixed in **`fixes/0020`**: properly translate all Darwin `AI_*` flags (passing `AI_V4MAPPED | AI_ALL` to glibc on Linux, synthesizing `::ffff:` on Android) and `EAI_*` return codes, plus implement `-[NSURL resourceSpecifier]`. Installed to `odin3` `machlator-dev` — ready for Space Anomaly test!

### R5 — "save game free space low … 0 mb available" at startup — ✅ FIXED (`fixes/0016`, 2026-12-17)

The game raised a warning dialog at startup quoting a path on the SD card with **0 MB** free even though
`df` shows 301 GB available.

- **Root cause (confirmed by disassembling `GetStorageStatsForge` at `0x10316de84`):** NMS does **not** import
  `_statvfs` or `_statfs`. `GetStorageStatsForge` calls `[[NSFileManager defaultManager]
  attributesOfFileSystemForPath:@"/" error:&err]` (literally hardcoded `@"/"`!) and reads both
  `NSFileSystemFreeSize` and `NSFileSystemSize`. Two bugs combined:
  1. On Armada OS (immutable ostree/bootc/composefs root), `statvfs("/")` returns **`total=0.0 GB, avail=0.0 GB`**
     (while `/var/home/armada` has 103.7 GB free and `/run/media/armada/sd512` has 300.2 GB free).
  2. `_NSFileSystemSize` was missing from `darwin_compat_shims.cpp` (only `_NSFileSystemFreeSize` was
     registered), so it was bound to a zeroed slot and `objectForKey:` returned `nil` → `0`.
- **Fix (`fixes/0016`):** Register `_NSFileSystemSize` in `darwin_compat_shims.cpp`, and in
  `-[NSFileManager attributesOfFileSystemForPath:error:]` (`frameworks_core_extra.inl`) fall back to
  `statvfs($HOME)` when querying `"/"` yields `f_bavail == 0` and `$HOME` has free blocks.
- **Validated on `odin3`:** `_NSFileSystemSize` resolves cleanly (no `UNRESOLVED` warning), and the log
  prints `-[NSFileManager attributesOfFileSystemForPath:'/' -> '/run/media/armada/sd512/steamapps/compatdata/275850/machlator/home']: total=480187 MiB, free=307303 MiB`.

### R6 — The game hangs on exit (first seen 2026-12-17 15:02) — ROOT CAUSE IDENTIFIED

The player quit and the process stayed alive: minutes later the runtime (`MainThread`,
`machlator --data /run/media/…/compatdata/275850/machlator`) was still running, together with the launch
chain around it (`bwrap`, `vela-launch`, `pw-audio-namespace`, `reaper`). Note this launch went through the
**Vela kit** (its `bwrap` overlay binds `OptiScaler` / `amd_fidelityfx_*.dll` / `dxgi.dll` into the game's
`Binaries`), unlike our off-Steam probes, which set `VELA=off`.

- **Root cause (symbolized from `run3`'s stall sample `machlator_2026-12-17_15-02-41.log`):**
  - `MainThread` (`tid 182212`) is blocked inside `cGcApplicationShutdownState::Update` →
    `cGcMatchmakingPlayfab::Release` → `PartyCleanup` → `BumblelionImpl::Destroy` → `ChatManager::Shutdown` →
    `BumblelionThread::WakeAndWaitForCleanup` → `BumblelionWaitForExitAndCloseThread` → **`std::thread::join()`**.
  - Meanwhile, **`tid 182365`** (the PlayFab Party worker thread that `MainThread` is joining!) crashed
    inside glibc `malloc`/`free` (`libc abort()` → `raise(SIGABRT)`) during shutdown, entered NMS's own
    `HandleSignal(int)+0xd5c`, and is **sleeping forever in `nanosleep()`** inside `HandleSignal` instead of
    exiting — so `MainThread`'s `std::thread::join()` never returns!
  - Note: Machlator's existing `playfab_party_stub.cpp` only intercepts `dlsym` (`dlopen`ed Unity bundles),
    not a statically linked `PlayFabPartyMac.framework` (`LC_LOAD_DYLIB`).
- **Next:** Either (a) find why `tid 182365` triggered `abort()` in glibc heap teardown during `PartyCleanup`
  (run with `MACHLATOR_TRACE_SIGNALS=1` on exit — our `debug/0002` per-thread watchdog will catch `SIGABRT` in
  `HandleSignal` and dump the faulting frame + exit cleanly), or (b) stub the linked `PlayFabPartyMac`
  framework offline via `add_host_provided_dylib` (only if we don't want PlayFab Party active once R4 lands).

## Risks and how they are handled

| Risk | Handling |
| --- | --- |
| D1 is deep AppKit/objc work (weeks, not days) | Time-box the hypotheses; fall back to an `nms` profile patch that skips `WindowNotificationHelper` (documented workaround) and file the deep bug with the Stage 1 evidence |
| The guest crash-handler deadlock hides every future crash | Fix it early (D2) — it is small and pays for itself on the next game |
| Upstream moves fast (`main` already merged `#51/#54/#55`; 0.4.26 may land mid-work) | Rebase `patches/nms/` on `main`; send the diagnostic PR as soon as it works |
| The device build differs from the Armada package build | Two compat-tool dirs: `machlator` (Armada 0.4.25-1, reference) and `machlator-dev` (our build); every claim names which |
| First start builds thousands of pipelines and looks hung | Generous timeouts, keep `shader_cache`, and read the log for pipeline activity instead of assuming a hang |
| Save data loss when switching between the Mac and Windows builds | Back up `<compatdata>/275850/machlator/home` and the Proton prefix before Stage 4; never let `host_cloud` delete a newer tree |
| Vela kits are enabled for many apps on this device | The loop sets `VELA=off` by default and records the setting in every measurement |
| PII in the game's own logs (`st_<SteamID>` paths in `FullLog.txt`) | Redact before putting logs in `recon/` or a PR; raw copies stay in git-ignored `artifacts/` |

## How to work (commands)

```sh
# one run, artefacts + symbolized stack (needs ssh access to odin3)
mac-experiment/tools/nms.sh run 90
VELA=on DEBUG=0 mac-experiment/tools/nms.sh run 300              # variants
MACHLATOR_BIN=~/mlr/machlator mac-experiment/tools/nms.sh run 90 # a dev build

# pull the log of the last Steam launch (after a Game Mode test)
mac-experiment/tools/nms.sh collect

# name offsets by hand
mac-experiment/tools/nms.sh symbolize 0x3171108 0x3debf4
mac-experiment/tools/nms.sh symbolize --machlator ~/mlr/machlator --log /path/run.log

# facts about the compat tool and launch options on the device
mac-experiment/tools/nms.sh steam
```

## Decisions

- **Submodule stays pristine.** Our changes are files in
  `mac-experiment/patches/nms/`, applied by `tools/build-machlator.sh`; the
  submodule is only ever `git -C mac-experiment/machlator checkout <base>`.
- **Base = upstream `main`, reference = Armada `0.4.25-1`.** Fixes go upstream
  against `main`; the Armada package is what the user actually plays with, and
  its patch list shows what a shipping fix looks like.
- **Off-Steam first, Game Mode last.** Triage runs off-Steam (fast, no Steam
  restart); each stage's gate is re-checked in Game Mode through the compat tool.
- **No game-file changes, ever.** If a game needs a behavioural patch it becomes
  a `GameProfile` with a `VerifiedPatch` (word-for-word verified), like BG3.
- **Evidence before fixes.** Every patch header names the log line (`recon/…`)
  it answers; a fix without a log line is a guess.

## Immediate next actions

The build now carries both patch series (`pr-nms-boots` = `patches/nms/fixes/`,
`pr-nms-debug` = `patches/nms/debug/`) and the game is playable on the planet. In order:

1. **R6 and R1 look like one service problem.** The game's Steam layer never comes up (`SteamClient017/020`
   then nothing — no `SteamInput006`), so Steam Input (whose reported type picks the pad's glyph set, R1),
   PlayFab's teardown (R6) and any online service (R4) are all missing. Add bridge logging around
   `SteamAPI_Init` / pipe creation / `GetISteamInput` and fix what it names. **Or, first, the R6 control:**
   quit with `VELA=off` (and once with Armada's `machlator` package) to see whether the hang is Vela's.
2. **R5** — read the game's arm64 Mach-O undefined symbols for `_statvfs`/`_statfs` (decisive) and widen
   `DarwinStatvfs` if it calls it.
2. **R3** — settle the 30 fps question (the game's own cap vs the display refresh we report) before
   any performance work or benchmark means anything.
3. **R2** — `machlator_rtdump` the final pass and one presented frame; the last 4 rows say whether the
   present stage or the game owns the offset.
4. **R4** — the Linux `host_net` provider (libcurl + TLS + the system CA store). The largest item,
   and the one upstream would take as its own PR (`host_http` / `host_trust`).
5. **Upstream (Stage 5)** — the two PRs are pushed with the reviewer's feedback folded in; keep
   `K1rAQu/Machlator#57` updated with logs, then the Armada package bump.
6. Keep the loop honest: every fix above starts as a log line in `recon/` and ends as a numbered
   patch in `patches/nms/fixes/` or `patches/nms/debug/`.
