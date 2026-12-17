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
| Upstream source | submodule `mac-experiment/machlator` (tracks `K1rAQu/Machlator@main`, currently `5c4cdaf` = `0.4.25` + merged PRs `#51/#54/#55`) |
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
| **3. Iterate to the menu** | What else does The Forge need? | `recon/03` iteration table + fixes | main menu on screen in Game Mode |
| **4. Playable & measured** | Input, audio, saves, performance? | measurements + `benchmarks.md` | 10-minute session with save/load, numbers recorded |
| **5. Upstream & package** | Can this ship without a fork? | PRs to Machlator, Armada package bump | device runs a released build with the fix |
| **6. Generalize** | How do we do the next game in a day? | skill doc + `tools/` generalization | second game triaged with the same loop |

### Stage 0 — loop and plumbing ✅ (done 2026-12-17)

Done:

- `machlator/` submodule added (upstream `main`, `5c4cdaf` = 0.4.25 + #51/#54/#55),
  `.gitmodules` committed; **never patched in place** — our changes go to
  `patches/`.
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

1. Write `tools/build-machlator.sh` and produce the first unstripped build
   (Stage 1, task 1) — nothing else can be named without it.
2. Write `patches/nms/0001-signals-trace-guest-fatal-signals.patch` and capture
   `recon/02`.
3. Meanwhile read `runtime/objc` and `frameworks_core.cpp`'s `NSWindow`/`NSApp`
   code with the `[mainWindow level]` hypothesis in hand, and draft the unit test
   the fix will need.
4. Reply to `K1rAQu/Machlator#57` with the symbolized stack we already have — it
   is useful to the author today, before any fix exists.
