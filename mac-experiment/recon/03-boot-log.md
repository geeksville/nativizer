# Boot log — every blocker on the way to the menu (Stage 3)

One row per iteration: what the run said, what was fixed, what came next. The runs are
`tools/nms.sh run 40` against `machlator-dev` (the submodule + `patches/nms/`, unstripped).

> Patch numbers in this log are from the first flat series (`0001`..`0020`). It was later split
> into `patches/nms/fixes/` (`pr-nms-boots`) and `patches/nms/debug/` (`pr-nms-debug`);
> `patches/nms/README.md` has the old -> new map.

| # | Date | Blocking line | Fix | Next |
| --- | --- | --- | --- | --- |
| 1 | 2026-12-17 | `Caught SIGSEGV` at `[mainWindow level]`, then `HandleSignal` deadlocks (`recon/01`) | the trace (`patches/nms/0001`) | a way to see the fault |
| 2 | 2026-12-17 | `[CRASH SIGNAL 11]` in `mlr_objc_lookup_imp` → `cur->methods.find("level")` with `cur` unmapped (`recon/02`) | refuse a pointer the runtime did not create (+ heal a written-over isa) — `0002` | the window had no class at all |
| 3 | 2026-12-17 | `freed the last reference of a ForgeNSWindow … caller openWindow()+0x4a4` | a window on screen holds a reference — `0003` | the game survives its first second |
| 4 | 2026-12-17 | `rc=132` after 0.3 s: concurrent `SIGILL` probes (HttpClient, PlayFab) replayed unhandled | report once per signal; watch only SEGV/BUS/ABRT — `0005` | no crash at all; the game stalls before a frame |
| 5 | 2026-12-17 | **`No first frame yet, 20 s`**: MainThread at 100 % CPU in `mtl_initRenderer+0x50c` → `-[MTLDevice supportsFeatureSet:]` | **`0006`**: `supportsFeatureSet:` answers like a Mac (`set <= 10007`) | ✅ **frames are presented** (`Present frame #840`, 2273 draws) |
| 6 | 2026-12-17 | `[CRASH SIGNAL 11] addr=(nil)`: `std::string(nullptr)` in PlayFab Party's event tracer (below) | **`0009`**: `+[NSDictionary dictionaryWithContentsOfFile:]` + the `SystemVersion.plist` every Mac has | ✅ **the game runs: `Present frame #3120`, 30.1 fps, 1.47 M draws over 90 s** |
| 7 | 2026-12-17 | **open**: steady 30.1 fps, `-[<no class> init]` refused (below) | — | play it from Game Mode; then look at the frame rate |
| 8 | 2026-12-17 | **the player sees a black window while the game runs** (audio, 30 fps, clean quit) — measured: every presented image is exactly black; four `stageMain` shaders fell back to the translator (fixed, `0011`); the draws do not read bindless fallbacks (magenta test, `0012`); draws write nothing even with blending off (`0013`) | `0010` (perf diagnostics + brightness probe), `0011` (`air.fmin3`/`air.fmax3`, 16-bit local store, cache v69), `0012` (magenta fallback), `0013` (swapchain draw state/depth histogram + clear/depth/blend switches) | narrowed to empty/unbound shader argument buffers (`recon/04` §9) |
| 9 | 2026-12-17 | `MTLArgumentEncoder: 256 encoders made, 0 members written`; `VS[1]`/`FS[1..3]` unbound or zeroed because `newArgumentEncoderWithBufferIndex:reflection:` set `*refl = nil`, leaving NMS's `createFunction` (`0x3025868`) DJB2 name→`argumentIndex` map empty | **`0014`**: return cached `MlrMTLArgument` / `MlrMTLStructType` / `MlrMTLStructMember` reflection tree from `argenc::Layout` (`air.struct_type_info`) | ✅ **first real pixels on screen** (`Flash probe` max 6 during splash, 360+ encoder writes, 12.2 ms/frame GPU); next: verify menu visuals / check pipeline reflection (`recon/04` §10) |
| 10 | 2026-12-17 | **playable: the menu, the intro warp and the first planet are all visible and walkable.** What looked like "the game will not let me land" is first-use main-thread loading, symbolized: `cTkTexture::CommitMemoryDownToMip` under `LoadDDS` (3.3 s / 11.4 s), `cEgMaterialResource::AllocateUniformBuffers` under `ProcessInFlightMaterials` (7.3 s), and a render pipeline compiled at its first draw during the descent (4.7 s). Planet: **29.9–30.0 fps, 2308 draws/frame, GPU 40–50 %**. Remaining engine-facing gaps: `+[NSHost currentHost]` did not exist (nil host/address in its device identity), `[[front_facing]]` read as 0 in 666 `stageMain` variants, and 2331 variants left a `[1 x struct]` constant table uninitialized | **`0015`** (NSHost), **`0016`** (one-member-aggregate initializers, static-init whole-global copies, int/float `[[front_facing]]`; shader cache v70) | ✅ validated off-Steam: `UNRESOLVED … NSHost` and the unimplemented selector gone, `front_facing … reads as 0` **0**, static initializer runs (1141 variants). **Open: no host network at all** (only the Android launcher installs `set_host_net`, so every request is `-1009`) and **no save ever written** (281 save-slot `stat`s, only `SETTINGS/*.mxml` written) — `recon/04` §11 |

## Row 5 — the feature-set scan (fixed, `0006`)

The old stall: `MainThread` pinned one core inside `mlr_objc_msgSend`, called from
`mtl_initRenderer+0x50c`. Disassembling that call site in the game binary showed a
16-byte loop:

```
0x2ee3914: ldr  x0, [x20]                 ; the MTLDevice
0x2ee3918: add  x2, x19, #2               ; MTLFeatureSet id
0x2ee391c: bl   _objc_msgSend$supportsFeatureSet:
0x2ee3920: add  x19, x19, #1
0x2ee3924: tbnz w0, #0, 0x2ee3914         ; while the answer is YES
```

i.e. **"walk the feature sets upwards until the answer turns NO"** — Apple's
`-supportsFeatureSet:` is a comparison against the highest set the device has. machlator
answered YES to *every* id, so the loop never ended: 100 % of one core, no frame, nothing
in any log (measured: `utime` +100 ticks/s while every other thread slept 0.00 cores).

`0006` answers like a Mac (macOS GPU family 1 v1..v4 = 10000..10003, family 2 v1..v4 =
10004..10007; NO above). The game then went on: Metal libraries, pipelines, **first
frames** (`Present frame #840 (idx=2, ok=1, fps=0.6, total_draws=2273)`), shader-cache
hits — it renders.

## Row 6 — PlayFab Party's null string (fixed, `0009`)

The crash, from the run before the fix:

```
[CRASH SIGNAL 11 code 1] thread 'MainThread' addr=(nil) x0=0 x1=0
  PC  libc.so.6+0xac350                       std::char_traits<char>::length(char const*)
  #00 PlayFabPartyMac+0x27c398                std::string::string(char const*)
  #01 PlayFabPartyMac+0x27cc78                std::pair<std::string,std::string>::pair<char[10], char*>
  #02 PlayFabPartyMac+0x282ffc                EventTracerImpl::SetPlayFabEventCommonFields(PlayFabEvent&)+0x84
  #03 PlayFabPartyMac+0x282848                EventTracerImpl::BuildPlayFabEvent(...)+0xdc
```

### What it is (not a guess: the framework's own symbols and strings)

`PlayFabPartyMac` keeps 301 489 symbols and its `__cstring`. Three lookups settled it:

1. **The nearest symbols** (the framework copied to the workstation, symtab read by offset):
   `EventTracerImpl::SetPlayFabEventCommonFields`, `EventTracerImpl::BuildPlayFabEvent`, and
   the function that *fills* the map — `EventCommonFieldHelper::GetPlayFabEventCommonFields(std::map<std::string,std::string>&)`
   at `0x27b894`.
2. **Its disassembly** (`capstone`, `0x27b894..0x27bb58`): the top-level key/value pairs come
   from two places — `[[NSBundle mainBundle] objectForInfoDictionaryKey:]` (each guarded with
   `cbz`), and **`+[NSDictionary dictionaryWithContentsOfFile:<path>]` → `objectForKey:<key>` →
   `-UTF8String`**, whose result is stored and then passed to
   `map::emplace<char const(&)[10], char*>` — a ten-character key. **No nil check on that one.**
3. **Its strings**: `/System/Library/CoreServices/SystemVersion.plist`, `ProductVersion`,
   `OSVersion`.

So Party builds `{"OSVersion", [[… objectForKey:@"ProductVersion"] UTF8String]}`. On a Mac the
file is always there. In machlator the selector `+[NSDictionary dictionaryWithContentsOfFile:]`
**did not exist at all**, so the dictionary is nil, `objectForKey:` on nil is nil,
`UTF8String` on nil is `0`, and `std::string(nullptr)` is `strlen(NULL)`.

(PlayFab's public source does not help here: `github.com/PlayFab/PlayFabParty` at `dcf63eb` ships
the Android/iOS/win32 *samples* and the SDK headers, not the Party runtime — `EventTracerImpl` and
`EventCommonFieldHelper` are closed source. The framework's own symbols and strings are the
documentation, which is why the copy in `artifacts/nms-framework/` is kept.)

(The `dlsym`-stub patch `0007` could never have helped here: NMS *links* `PlayFabPartyMac.framework`,
so the real Party ran. It stays correct for games that `dlopen` Party, i.e. the Unity bundle.)

### The fix (`0009`)

`+[NSDictionary dictionaryWithContentsOfFile:]` answers the file's top-level `<key>/<string>`
pairs — XML or binary, through `plist_top_strings()` (the reader `Info.plist` already uses) and the
platform path map — which is what Foundation does for the plist kinds that matter here. And
because a Mac always has `/System/Library/CoreServices/SystemVersion.plist` while this runtime
has no `/System` at all, that one path answers the standard contents when the disk has no copy
(the version the rest of the runtime reports everywhere else: `kern.osversion "24F74"`,
`kern.osproductversion "15.5"`, `-[NSProcessInfo operatingSystemVersion]` → 15.5.0):

```
[I/MLR_FW] +[NSDictionary dictionaryWithContentsOfFile:'/System/Library/CoreServices/SystemVersion.plist']:
           5 string key(s) (the standard macOS SystemVersion.plist; the runtime has no /System)
```

### Result (run `2026-12-17_074444`, 90 s, `TRACE_SIGNALS=1`, dev build with `0001`–`0009`)

- **no SIGSEGV, no report, no watchdog, no stall** — `frame-stall samples: 0`;
- `Present frame #3120 (idx=2, ok=1, fps=30.1, total_draws=1 471 299)`, 61 M vertices,
  RSS 2.5 GiB, the shader cache warm after the first passes;
- stopped by `timeout -s TERM`: *"Quit asked by the player: the game's delegate answers 1"*,
  `-run` returned, **`main() returned 0`** — a clean shutdown, which no earlier stage had;
- the only unimplemented selectors left in 90 s: `-[MlrMTLRenderCommandEncoder useHeaps:count:]`,
  `+[NSHost currentHost]`, `-[ForgeNSWindow invalidateRestorableState]`, `-[<no class> init]`.
- a second, 40 s run **without** the trace (`2026-12-17_074811`): `Present frame #1680`, 30.0 fps,
  and the summary's *guest faults and stalls* section is **empty** — the fix does not depend on
  `MACHLATOR_TRACE_SIGNALS`.

## Row 7 — play it (open)

The game renders and shuts down cleanly, so the next step is not a crash but a *session*:
launch it from Game Mode (Steam, the `Machlator DEV` tool) so the window is the player's, press
through the menu, and watch the frame time. Two things to keep an eye on:

- **30.1 fps steady.** Either the game's own cap in the menu/loading state or a ceiling from the
  translator — compare with the same window on a Mac, and with `--debug`'s Metal counters
  (`shader sources dropped`, per-frame `TLV slow path`, `zero-filled large malloc`).
- **`-[<no class> init]`**: the refusal path answered an object whose **isa is nil**
  (`receiver 0xaaab22b0cff0 holds (nil) as its isa … no header of the runtime's either`),
  messaged `init` from `mtl_initRenderer+0x63c` — the same Forge function as the feature-set
  scan, so something there `alloc`s from a class that came back nil. Harmless so far (the game
  renders), worth naming while it is cheap.

Party itself no longer needs to initialize: the game renders without crossplay, and the `0009`
fix means a Party that does start now finds its device information instead of faulting.
