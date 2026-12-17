# Boot log — every blocker on the way to the menu (Stage 3)

One row per iteration: what the run said, what was fixed, what came next. The runs are
`tools/nms.sh run 40` against `machlator-dev` (the submodule + `patches/nms/`, unstripped).

| # | Date | Blocking line | Fix | Next |
| --- | --- | --- | --- | --- |
| 1 | 2026-12-17 | `Caught SIGSEGV` at `[mainWindow level]`, then `HandleSignal` deadlocks (`recon/01`) | the trace (`patches/nms/0001`) | a way to see the fault |
| 2 | 2026-12-17 | `[CRASH SIGNAL 11]` in `mlr_objc_lookup_imp` → `cur->methods.find("level")` with `cur` unmapped (`recon/02`) | refuse a pointer the runtime did not create (+ heal a written-over isa) — `0002` | the window had no class at all |
| 3 | 2026-12-17 | `freed the last reference of a ForgeNSWindow … caller openWindow()+0x4a4` | a window on screen holds a reference — `0003` | the game survives its first second |
| 4 | 2026-12-17 | `rc=132` after 0.3 s: concurrent `SIGILL` probes (HttpClient, PlayFab) replayed unhandled | report once per signal; watch only SEGV/BUS/ABRT — `0005` | no crash at all; the game stalls before a frame |
| 5 | 2026-12-17 | **`No first frame yet, 20 s`**: MainThread at 100 % CPU in `mtl_initRenderer+0x50c` → `-[MTLDevice supportsFeatureSet:]` | **`0006`**: `supportsFeatureSet:` answers like a Mac (`set <= 10007`) | ✅ **frames are presented** (`Present frame #840`, 2273 draws) |
| 6 | 2026-12-17 | **open**: `[CRASH SIGNAL 11] addr=(nil)` in PlayFab Party init (below) | `0007` (stub name — correct, not enough), `0008` (`-cString`, so the guest's own handler gets further) | find what the null is, or keep Party offline |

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

## Row 6 — PlayFab Party (open)

Now the game dies ~16 s in, during PlayFab Party initialisation:

```
[CRASH SIGNAL 11 code 1] thread 'MainThread' addr=(nil) x0=0 x1=0
  PC  libc.so.6+0xac350                       (a string routine)
  LR  PlayFabPartyMac+0x1a828                 std::char_traits<char>::length(char const*)
  #00 PlayFabPartyMac+0x27c398                std::string::string(char const*)   <- constructed from nullptr
  #01 PlayFabPartyMac+0x27cc78                std::pair<std::string,std::string>::pair<char[10], char*>
  #02 PlayFabPartyMac+0x282ffc                EventTracerImpl::SetPlayFabEventCommonFields(PlayFabEvent&)+0x84
  #03 PlayFabPartyMac+0x282848                EventTracerImpl::BuildPlayFabEvent(...)+0xdc
```

The framework keeps 301 489 symbols, so this is exact: Party's **event tracer builds
`{"OSVersion", <char*>}` with a null value**, and `std::string(nullptr)` calls
`strlen(NULL)`. The key literal is "OSVersion" (the `char[10]`); the value comes from a
Party object field (`bl 0x2832e8` → `ldr x0,[x0]`) that is null because Party itself never
came up.

What was tried and learned:

- `0007`: the offline Party stub (`install_offline_playfab_party`) registered its `dlsym`
  answers for `PlayFabPartyMacOS` (the Unity bundle) only; it now covers `PlayFabPartyMac`
  too. **Not sufficient here**: NMS *links* the framework (the log maps it and registers
  its 10 888 trie exports), so `dlsym` is never consulted. A game that links Party needs
  the whole image replaced (the Discord stub's `resolver.register_host_library_symbol` +
  `dyld.add_host_provided_dylib`) with a Party export table, or the game must be kept away
  from Party.
- `0008`: `-[NSString cString]` (the guest's own crash handler calls it) now answers the
  UTF-8 text; the handler then got as far as `-[NSFileHandle
  readDataToEndOfFileAndReturnError:]` (still unimplemented). `+[NSThread
  callStackSymbols]` answers nil, which the handler tolerates (fast enumeration of nil).
  So the guest's crash report is *closer* to working, and Party is still the real fault.

Next for this row: (a) find the null — disassemble `0x2832e8`/`0x27b894` further or
instrument the Party field; (b) or keep Party offline properly: replace the framework image
with host symbols for the exports the game binds (list them from the loader's unresolved
log / the framework's export trie) and let `PartyInitialize` fail cleanly; (c) or a `nms`
GameProfile that intercepts the few Party exports NMS uses.

Also seen on the way (gaps worth closing when a game asks again): `-[MlrMTLRenderCommandEncoder
useHeaps:count:]`, `+[NSHost currentHost]`, `+[NSDictionary dictionaryWithContentsOfFile:]`,
`-[NSFileHandle readDataToEndOfFileAndReturnError:]`.
