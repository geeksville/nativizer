# patches/nms — our patch series on top of the Machlator submodule

Nothing here is applied automatically: `tools/build-machlator.sh` (Stage 1) is
the only place that applies them, and it does so on a clean
`machlator/` checkout. The submodule must stay pristine, so that upstream can be
re-pinned at any time (`git -C machlator checkout <commit>`).

Naming and rules:

- `NNNN-<area>-<what>.patch`, in application order, made with
  `git -C machlator format-patch` (so they carry a message, an author and a
  `Signed-off-by`-able body).
- Each header names **the log line it answers** — e.g. the
  `Caught SIGSEGV: Segmentation Fault` + `MainThread` stack in
  `recon/01-baseline-triage-2026-12-17.md`. A patch without a log line is a
  guess and does not belong here.
- Each patch is meant to be sent upstream (`K1rAQu/Machlator`) on its own, with
  the reporter's log attached to the PR. Keep them independent of each other
  where possible; Armada's `packages/machlator/PATCHES.md` shows the shape they
  want (source upstream URL + upstream submission URL).

Planned first two (see `../PLAN.md`, Stage 1 and Stage 2):

| Patch | Purpose | State |
| --- | --- | --- |
| `0001-signals-report-a-guest-handled-fatal-signal-before-t.patch` | Opt-in `MACHLATOR_TRACE_SIGNALS=1`: the runtime's crash report (registers, guest call chain, memory at the registers, file IO, pipelines in flight) is written *before* a fatal signal a guest `signal()` handler takes; the handler still runs unchanged. A finished report lets its thread report again | **validated on NMS** (`recon/02`) |
| `0002-objc-refuse-a-class-pointer-the-runtime-did-not-create.patch` | Every class the runtime creates is registered, every chain walk asks `is_host_class()` first (refusing foreign pointers with one log line and "not implemented"), and an isa the game wrote over is healed from the object's header or from the isa the runtime wrote into the game's own memory. Regression test `tests/test_objc/objc_class_chain_test.cpp` | **validated** (test + on-device) |
| `0003-frameworks-a-window-on-screen-holds-a-reference-as-A.patch` | AppKit's rule: a window that is on screen holds a reference (`makeKeyAndOrderFront:`/`orderFront:`/`orderFrontRegardless`, dropped by `close`/`orderOut:`/`setIsVisible:NO`) | **validated** (the window survives and `level` resolves) |
| `0004-signals-end-the-process-when-a-guest-crash-handler-n.patch` | Two seconds after a guest fatal-signal handler is entered without returning, write the report and exit `128+sig` (report's closing sentence is the caller's) | **validated on the real hang** (rc=139 + report, trace off) |
| `0005-signals-one-report-per-signal-and-watch-only-the-sig.patch` | One report per signal number (a game's own SIGILL probes repeat) and the watchdog only for SIGSEGV/SIGBUS/SIGABRT (a probe handler leaves by `siglongjmp`) | validated; **folds into 0001/0004 before the series goes upstream** |
| `0006-metal-supportsFeatureSet-answers-like-a-Mac-so-a-gam.patch` | `-[MTLDevice supportsFeatureSet:]` answers like a Mac (a comparison up to macOS_GPUFamily2_v4 = 10007, NO above) instead of YES to everything — The Forge walks the sets upwards until NO, so YES-for-everything spun one core for ever and no frame was ever presented | **validated**: the game renders (`Present frame #840`) |
| `0007-playfab-the-offline-Party-stub-covers-the-framework-.patch` | The offline Party stub's `dlsym` answers cover `PlayFabPartyMac` (the Apple-silicon framework NMS loads) as well as `PlayFabPartyMacOS` | correct, **not sufficient** for a game that *links* the framework (see recon/03 row 6) |
| `0008-foundation-NSString-cString-answers-the-UTF-8-text.patch` | `-[NSString cString]` (deprecated, but The Forge's crash handler asks for it on every string it reports) answers the UTF-8 text instead of nil in the middle of the guest's own report | validated (the handler gets further; `callStackSymbols` still nil, which it tolerates) |
| `0009-foundation-a-dictionary-from-a-plist-file-and-the-ma.patch` | `+[NSDictionary dictionaryWithContentsOfFile:]` answers a plist's top-level `<key>/<string>` pairs (XML or binary, the reader `Info.plist` uses), and `/System/Library/CoreServices/SystemVersion.plist` — which every Mac has and this runtime cannot — answers the standard contents (`ProductVersion` 15.5 / `ProductBuildVersion` 24F74, what the rest of the runtime reports). PlayFab Party builds `{"OSVersion", [[dict objectForKey:@"ProductVersion"] UTF8String]}` with no nil check, so the unimplemented selector was a `std::string(nullptr)` | **validated**: the game runs (`Present frame #3120`, 30.1 fps, clean quit), `recon/03` row 6 |
| `0010-linux-MACHLATOR_PERF_DIAG-reaches-the-launcher-s-per.patch` | `MACHLATOR_PERF_DIAG=1` reaches the launcher's perf diagnostics (GPU profiling, driver shader statistics, and the **present brightness probe**: an 8x8 grid of every presented swapchain image, luma logged every 10 s with black/white counts and "presented without being rendered") — the Debug tab is the Android app's otherwise | **validated**: it measured the black screen (`min 0 avg 0 max 0`) and the control game (5), `recon/04` |
| `0011-metal-air.fmin3-air.fmax3-and-a-wider-value-stored-i.patch` | `air.fmin3` / `air.fmax3` (the three-operand forms, `.f16` and `.v4f16` among them: two chained GLSL `NMin`/`NMax`, the NaN rule of `air.fmin`) and a wider value stored into a 16-bit local (low half, as the byte split does for 8-bit slots); shader cache v69, since fallbacks are cached too | **validated**: `fb=4 → 0` — every `stageMain` variant translates (the picture is still black, `recon/04`) |
| `0012-metal-MACHLATOR_BINDLESS_FALLBACK-magenta-paints-unr.patch` | `MACHLATOR_BINDLESS_FALLBACK=magenta` paints the bindless fallback images magenta, so "the game samples slots the runtime never registered" can be told from "the game draws black" | **validated** as a diagnostic: no magenta in NMS's frame, so the fallback is not what it reads |
| `0013-metal-depth-state-and-the-swapchain-pass-s-clears-in.patch` | Diagnostics for a frame whose draws are all recorded and visible nowhere: the swapchain pass line gains its depth attachment's format/load/clear (and stencil load), each of the first five draws gains its depth compare/write, cull mode, winding, viewport, scissor and the vertex-stage buffer addresses, every 10 s the depth state of *all* swapchain draws is summarised, and `MACHLATOR_SWAP_CLEAR` (magenta drawable clear), `MACHLATOR_NO_DEPTH` and `MACHLATOR_NO_BLEND` answer "does anything reach the image". All switches need a value: `env_flag()` — an **empty** value counts as unset (an empty `MACHLATOR_SWAP_CLEAR` painted NMS's drawable magenta and its Rec.709 luma (73) read as a plausible "grey") | **validated**: with them NMS's fault was narrowed to "the draws write nothing" — the clear reaches the screen (purple), it survives blending off, all draws are depth-`always`/no-write with no cull and a full viewport, and the vertex stage has real buffers bound (`recon/04` §9) |
| `0014-metal-return-MTLArgument-reflection-from-newArgument.patch` | `-[MlrMTLFunction newArgumentEncoderWithBufferIndex:reflection:]` returns a cached `MlrMTLArgument` / `MlrMTLStructType` / `MlrMTLStructMember` tree built from `argenc::Layout` (`air.struct_type_info`: member `name`, `offset`, `argumentIndex`, `dataType`) instead of `*refl = nil`. NMS's `createFunction` (`0x3025868`) hashes every member's name into a lookup map to find which `argumentIndex` to encode; with `*refl == nil` the map stayed empty and 0 members were ever written to any argument buffer | **validated**: encoder writes jump `0 → 360+` (0 dropped), real projection/transform matrices and bindless IDs populate `VS`/`FS[1..3]`, GPU time rises `3.7 → 12.2 ms/frame`, and the brightness probe rises above 0 (`avg 2 max 6`) during boot/splash (`recon/04` §10) |

| `0015-frameworks-implement-nshost.patch` | `+[NSHost currentHost]`, `-name`, `-localizedName`, `-addresses`, `-address`, `+hostWithName:`, `+hostWithAddress:`, `-isEqualToHost:`, `-description`: the class did not exist at all (`UNRESOLVED ObjC class … NSHost: placeholder NSObject subclass`, every message nil) and No Man's Sky asks for it while it builds its device identity, so its host and address strings were empty. The names are the ones the rest of the runtime answers (`machlator` / `Machlator`), the addresses loopback | **validated**: `UNRESOLVED … NSHost` and the unimplemented `+[NSHost currentHost]` are gone from the run (`recon/03` row 10) |
| `0016-metal-constant-tables-static-init-global-copies-front-facing.patch` | (a) a global whose initializer wraps the global's own type in one-member aggregates (SPIRV-Cross's constant arrays: NMS's nest is `7(1) > 9(3)`, an array of one struct of three) is unwrapped instead of left uninitialized; (b) the static initializer accepts a whole global copied over another (`store @table, @table2` → `AirModule::global_init_alias`: the destination takes the source's initializer) and its remaining refusal names the store's shape; (c) only a global the body names warns when its initializer cannot be materialized; (d) `[[front_facing]]` as int and float as well as bool/uint. Shader cache v70 | **validated**: `front_facing … reads as 0` **0** (was 666 variants a run), the static initializer runs (1141 variants a run, was 314 refusals), `not materialized` only for used globals (NMS's `global 0` table is dead in every variant) |

The report body of `crash_handler` moved into `write_fault_report()` with a public
`report_fault()` wrapper (`runtime/game/game_runner.{hpp,cpp}`), so the runtime's own
handlers, the trace thunk and the watchdog write the same report; the runtime's handler
keeps its two non-crash fast paths (unresolved-import data slot calls, JIT faults the guest
turns into exceptions) and its chaining to debuggerd. `report_fault`'s last argument is the
sentence the report ends with, so each caller says what happens next.

Before the series goes upstream: squash `0005` into `0001` (one report per signal) and
`0004` (watch only SIGSEGV/SIGBUS/SIGABRT), and re-check the messages against the final
code. `0002` and `0003` are independent of each other and of the signals work.
