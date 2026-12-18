# patches/nms — our patches on top of the Machlator submodule

Three series live here, one per pull request:

| Directory | PR branch (fork `geeksville/Machlator`) | What it is |
| --- | --- | --- |
| `fixes/` | `pr-nms-boots` | The engine fixes No Man's Sky needs to boot, render, connect online and play: the ObjC runtime, AppKit's window lifetime, Foundation, the PlayFab stub, `supportsFeatureSet:`, the AIR->SPIR-V translator, Steam Input origin translation, Linux `host_net`, and Darwin DNS (`getaddrinfo`). Most of it is engine-level and useful well beyond No Man's Sky |
| `optimize/` | `pr-optimize` | General GPU/translator performance optimizations (benefiting all MetalFX / AIR->SPIR-V games on Adreno/Turnip): `MACHLATOR_MTLFX_UPSCALER=sgsr2\|fsr3\|fsr4`, rotating entry-block uniform constant-load chains ahead of leading structured-CFG `BlockBegin` wrappers on all stages, and promoting read-only constant-buffer allocas to eliminate inner-loop register spills |
| `debug/` | `pr-nms-debug` | The developer/diagnostic tooling the same work produced: the opt-in `MACHLATOR_*` switches, the crash-handler watchdog, the per-shader translator audit and the swapchain diagnostics |

`tools/build-machlator.sh` applies `fixes/`, then `optimize/`, then `debug/` onto a clean
`machlator/` checkout — the submodule stays pristine, so upstream can be re-pinned at any
time with `git -C machlator checkout <commit>`. Each series also applies and builds
standalone on the same base (`5de3795`, the current upstream `main`), so the three branches are
independent PRs to
upstream's `main`. (When `fixes/` and `optimize/` are combined in one local build,
`build-machlator.sh` automatically resolves the single `kShaderCacheVersion` bump in
`runtime/graphics/metal/metal_shaders.hpp`.)

Naming and rules:

- `NNNN-<area>-<what>.patch`, in application order **within** each directory, made with
  `git format-patch` (so they carry a message, an author and a `Signed-off-by`-able body).
  One patch = one commit on its branch.
- Each header names **the log line it answers** — e.g. the
  `Caught SIGSEGV: Segmentation Fault` + `MainThread` stack in
  `recon/01-baseline-triage-2026-12-17.md`. A patch without a log line is a guess and does
  not belong here.
- Each patch is meant to be sent upstream (`K1rAQu/Machlator`) with the reporter's log
  attached to the PR. Keep them independent of each other where possible; Armada's
  `packages/machlator/PATCHES.md` shows the shape they want (source upstream URL +
  upstream submission URL).

## Reviewer feedback (2026-12-17), applied

The maintainer merged the first series locally on top of current `main` together with
#59/#61 (no conflicts, the native core compiles and links) and asked for these changes; all
of them are in the patches below:

- **The crash-handler watchdog is opt-in.** It is armed only with
  `MACHLATOR_TRACE_SIGNALS=1` — a build without the trace never starts the thread and never
  arms a watch — only for the signals a handler is likely to wait on for ever
  (`SIGSEGV`/`SIGBUS`/`SIGABRT`; a probe handler recovers by `siglongjmp` and never returns
  through our frame, so it must not leave a watch armed), and there is **one watch slot per
  thread**, so a second thread entering a handler no longer overwrites or disarms the first
  (`debug/0002`).
- **`supportsFeatureSet:` caps at 10005.** Checked against Apple's `MTLDevice.h`: the macOS
  sets are `macOS_GPUFamily1_v1..v4` = 10000, 10001, 10003, 10004 with
  `macOS_ReadWriteTextureTier2` = 10002 between v2 and v3, and `macOS_GPUFamily2_v1` =
  **10005** is the highest that exists. There is no `GPUFamily2_v2..v4`, so 10006/10007 must
  answer NO — the previous 10007 limit let a scan settle on a set that does not exist
  (`fixes/0003`).
- **The shader cache version is a single increment** from upstream `main` (68 -> **69**),
  not one per translator patch: the later translator patches keep `v69` and add their change
  to the same comment block (`fixes/0007`, `fixes/0010`, `fixes/0012`).
- **The diagnostics are a separate PR** — the `debug/` series. They are inert on Android,
  but the maintainer would rather review them apart from the engine fixes.
- **`MACHLATOR_SWAP_CLEAR` is read once** (`env_flag`, beside `g_no_depth`/`g_no_blend`)
  instead of `getenv` for every colour attachment of every swapchain pass (`debug/0006`).
- The ObjC work (class registry, isa repair, window hold, `MTLArgument` reflection,
  `fmin3`/`fmax3`, the 16-bit local store, `-cString`, `+dictionaryWithContentsOfFile:`) was
  accepted as-is.

## `fixes/` — the engine fixes (`pr-nms-boots`)

| Patch | Purpose | State |
| --- | --- | --- |
| `0001-objc-refuse-a-class-pointer-the-runtime-did-not-crea.patch` | A registry of the runtime's own classes, `is_host_class()` before every chain walk (a foreign pointer answers "not implemented" with one log line instead of crashing), and an isa the game wrote over is healed from the object's header or from the isa the runtime wrote into the game's memory. Regression test `tests/test_objc/objc_class_chain_test.cpp` | **validated** (test + on-device) |
| `0002-frameworks-a-window-on-screen-holds-a-reference-as-A.patch` | AppKit's rule: a window that is on screen holds a reference (`makeKeyAndOrderFront:`/`orderFront:`/`orderFrontRegardless`, dropped by `close`/`orderOut:`/`setIsVisible:NO`) | **validated** (the window survives; `[mainWindow level]` resolves) |
| `0003-metal-supportsFeatureSet-answers-like-a-Mac-so-a-gam.patch` | `supportsFeatureSet:` answers like a Mac: `set <= 10005` (`macOS_GPUFamily2_v1`, the highest macOS set `MTLDevice.h` defines), NO above. The Forge's `mtl_initRenderer` walks the sets upwards until NO, so YES-for-everything spun one core for ever and no frame was presented | **validated**: the game renders (`Present frame #840`) |
| `0004-playfab-the-offline-Party-stub-covers-the-framework-.patch` | The offline Party stub's `dlsym` answers cover `PlayFabPartyMac` (the Apple-silicon framework NMS loads) as well as `PlayFabPartyMacOS` | correct, but **not sufficient** for a game that *links* the framework (`recon/03` row 6) |
| `0005-foundation-NSString-cString-answers-the-UTF-8-text.patch` | `-[NSString cString]` (deprecated, but The Forge's crash handler asks for it on every string it reports) answers the UTF-8 text instead of nil in the middle of the guest's own report | validated (the handler gets further; `callStackSymbols` is still nil, which it tolerates) |
| `0006-foundation-a-dictionary-from-a-plist-file-and-the-ma.patch` | `+[NSDictionary dictionaryWithContentsOfFile:]` answers a plist's top-level `<key>/<string>` pairs (XML or binary), and `/System/Library/CoreServices/SystemVersion.plist` answers the standard contents. PlayFab Party builds `{"OSVersion", [[dict objectForKey:@"ProductVersion"] UTF8String]}` with no nil check, so the unimplemented selector was a `std::string(nullptr)` | **validated**: the game runs (`Present frame #3120`, 30.1 fps, clean quit), `recon/03` row 6 |
| `0007-metal-air.fmin3-air.fmax3-and-split-wider-stores-int.patch` | `air.fmin3` / `air.fmax3` (the three-operand forms: two chained GLSL `NMin`/`NMax` with `air.fmin`'s NaN rule) and a 32/64-bit value stored into a 16-bit local alloca (`<4 x half>` into `alloca <3 x half>` for Metal's 8-byte-aligned `half3`), split into all fitting 16-bit lanes. Shader cache **v69** | **validated**: `fb=4 -> 0` (every `stageMain` variant translates), and the lane split fixed uninitialized `.yz` terrain normals (the IBL env map `0x10001f64` dropped from `R=100..3136` to normal; planet brightness `avg 45..90`, `white 0`) |
| `0008-metal-return-MTLArgument-reflection-from-newArgument.patch` | `-[MlrMTLFunction newArgumentEncoderWithBufferIndex:reflection:]` returns a cached `MlrMTLArgument` / `MlrMTLStructType` / `MlrMTLStructMember` tree built from `argenc::Layout` (`air.struct_type_info`) instead of `*refl = nil`. NMS's `createFunction` hashes every member's name into a lookup map to find which `argumentIndex` to encode | **validated**: encoder writes `0 -> 360+` (0 dropped), real projection/transform matrices and bindless IDs populate `VS`/`FS[1..3]`, GPU time `3.7 -> 12.2 ms/frame` |
| `0009-frameworks-implement-NSHost-currentHost-name-localiz.patch` | `NSHost` (`+currentHost`, `-name`, `-localizedName`, `-addresses`, `-address`, `+hostWithName:`, `+hostWithAddress:`, `-isEqualToHost:`, `-description`). The class did not exist at all; `-addresses` returns an owning `NSArray` (`make_owning_array` + `cf_array_obj_dtor`) | **validated**: `UNRESOLVED ... NSHost` gone, and the planet-load autorelease over-release in `rt_objc_release` is fixed |
| `0010-metal-constant-tables-in-one-member-aggregates-stati.patch` | A constant table whose initializer is wrapped in one-member aggregates (`7(1) > 9(3)`) is unwrapped; `air.static_init` records whole-global copies (`global_init_alias`) and skips stores/loads through pointers it does not resolve; only a global the body names warns; `[[front_facing]]` of any declared scalar or vector type (`scalar_const_of`) | **validated**: `front_facing ... reads as 0` **0** (was 1531 variants), `air.static_init` 2536/2536 on `air_corpus` |
| `0011-metal-return-real-air.arg_name-and-MTLDataType-from-.patch` | `-[MTLFunction vertexAttributes]` returns real `air.arg_name` / `air.arg_type_name` (via `air::air_vertex_attributes`) and the `MTLDataType`. NMS's `createFunction` matches each attribute's `-name` against its semantic table, so synthetic `"attribute<n>"` names left every semantic unmapped and every 3D PSO bound zeros | **validated**: `Vertex input: ... b31.0.0` warnings **0**; planet terrain, flora and character geometry render |
| `0012-metal-use-full-0.30-varying-Location-pool-when-a-sta.patch` | Unknown varying names take the full `0..30` Location pool with linear probing when a stage declares no known varying names (NMS's `generated(...)` varyings), while stages that mix known names keep `20..30` | **validated**: **0** duplicate Locations and **0** VS/FS mismatches over all 285 NMS pairs |
| `0013-darwin-zero-fill-darwin_aligned_alloc-allocations.patch` | `darwin_aligned_alloc` zero-fills, as macOS `libmalloc`'s fresh blocks are: glibc hands back recycled tcache chunks with a safe-linked mangled pointer at `+0`, which ARC's `objc_release` then followed | **validated**: no `addTemporalUpscalingEffect` SIGSEGV during startup or planet transitions |
| `0014-frameworks-GCController-productCategory-answers-the-.patch` | `-[GCController productCategory]` (and the mouse / keyboard ones) answer the **framework's own constant object**. `_GCProductCategory*` were bound to one string while `-productCategory` returned another, so a game comparing the category by pointer — which a Mac allows — matched nothing and fell back to a missing-glyph placeholder. Also binds `_GCProductCategoryMouse` / `_GCProductCategoryKeyboard` (they were missing, so a game importing them read an unresolved stub address) | correct behaviour, **kept** (not what NMS's glyphs needed; see `0015`) |
| `0015-steam-translate-Steam-Deck-input-type-and-action-ori.patch` | Wraps every `ISteamClient*` returned by `CreateInterface("SteamClient*")` (not just the first — e.g. `SteamClient017` and `SteamClient020` are distinct objects) to intercept `ISteamInput006` (slots 12/34) and translate Steam Deck / Neptune controller type (slot 37) and digital/analog action origins (slots 18/22, origins `333..405`, via `TranslateActionOrigin` slot 43) to XboxOne (`3`). On macOS NMS has no DDS glyph atlas for Steam Deck origins and its `cTkTextureBase::Load` is a stub `ret`, so Steam's PNG fallback fails and renders `!` | **validated in Steam bridge run**: `SteamClient017`, `SteamClient020`, `SteamInput006` wrapped; origins translate (`337 -> 118`); PNG fallback opens drop **20 → 1** (only Steam Deck trackpad click); visual check in Game Mode pending |
| `0016-foundation-register-_NSFileSystemSize-and-handle-rea.patch` | Registers `_NSFileSystemSize` alongside `_NSFileSystemFreeSize` in Foundation, and in `-[NSFileManager attributesOfFileSystemForPath:error:]` falls back to `statvfs($HOME)` when querying `"/"` yields `f_bavail == 0` (read-only composefs/ostree/bootc root on Armada/SteamOS/Bazzite) | **validated on `odin3`**: `_NSFileSystemSize` resolves cleanly; `attributesOfFileSystemForPath:'/'` reports `total=480187 MiB, free=307303 MiB` instead of `0 MiB` (fixes R5 "0 mb available" dialog) |
| `0017-linux-implement-host_net-provider-HTTP-via-libcurl-S.patch` | Adds the Linux `host_net` provider (`linux/host/host_net.{hpp,cpp}`, wired in `host_main.cpp`): HTTP(S) via `dlopen("libcurl.so.4")` (all methods, headers/body, gzip auto-decode with `Content-Encoding`/`Content-Length` normalization, redirects, timeouts, 256 MiB cap, `HostHttpProgress`, `CURLcode → NSURLError`) and `SecTrust` X.509 chain/hostname verification via `dlopen("libcrypto.so.3")` (fallback `1.1`). Also extends `system_roots()` in `frameworks_net.inl` to read Linux CA bundle files (`/etc/ssl/certs/ca-certificates.crt`, `ca-bundle.crt`, etc.) | **validated on `odin3`**: `host network: yes`; Hello Games auth/season/CloudSave/discovery + PlayFab endpoints return `200 OK` |
| `0018-foundation-support-HTTPBodyStream-NSData-enumerateBy.patch` | Implements `NSMutableURLRequest -setHTTPBodyStream:` / `-HTTPBodyStream` (draining the `NSInputStream` via `open`/`read:maxLength:`/`close` in `snapshot_request()`), `-[NSData enumerateByteRangesUsingBlock:]`, and `-[NSURLSession uploadTaskWithRequest:fromData:completionHandler:]`. Microsoft `libHttpClient` (PlayFab Core & PlayFab Multiplayer) sends POST bodies via `HTTPBodyStream` and reads response chunks via `enumerateByteRangesUsingBlock:` | **validated on `odin3`**: PlayFab `LoginWithSteam` now sends full JSON body (`200`, 1046 B vs. 138 B error); zero `body stream is not sent` / `enumerateByteRangesUsingBlock:` / `nlohmann::json::parse_error` |
| `0019-objc-isolate-duplicate-guest-ObjC-classes-defined-in.patch` | When a second guest Mach-O image defines an ObjC class with the same name as an already-registered guest class (`existing->from_game`), allocates an isolated `ObjcClass*` pair for that image's `RawObjcClass*` instead of overwriting the first image's method table. NMS ships both `HttpClient.framework` (`SessionDelegate` `inst=24`, `HC_CALL+0x130`) and `PlayFabMultiplayerFramework_macOS` (`SessionDelegate` `inst=40`, `HC_CALL+0x138`); overwriting `SessionDelegate`'s methods caused `HttpClient` to read `HC_CALL+0x138` (a heap pointer) as a function pointer and SIGSEGV on `mlr-urlsession` | **validated on `odin3`**: all 4 duplicate classes isolated cleanly; PlayFab `LoginWithSteam`, `GetUserData`, `GetPlayFabIDsFromSteamIDs`, `GetFriendsList`, `UpdateUserData`, `UpdateUserTitleDisplayName`, `GetTitlePlayersFromMasterPlayerAccountIds`, `Lobby/FindLobbies`, and `Event/WriteTelemetryEvents` all succeed with `200 OK` and zero crashes |
| `0020-darwin-translate-getaddrinfo-AI_V4MAPPED-AI_ALL-AI_A.patch` | Fixes `getaddrinfo_impl()` in `darwin_libsystem_ext.cpp`: explicitly translates Darwin `AI_V4MAPPED` (`0x0800`), `AI_ALL` (`0x0100`), `AI_ADDRCONFIG` (`0x0400` → glibc `0x0020`, avoiding collision with glibc `AI_NUMERICSERV`), and `AI_NUMERICSERV` (`0x1000`), synthesizes `::ffff:` IPv4-mapped IPv6 results on Android Bionic, and maps negative glibc `EAI_*` codes back to positive Darwin BSD `EAI_*` numbers. Also implements `-[NSURL resourceSpecifier]`. PlayFab Party (XRNM) calls `getaddrinfo(host, NULL, {AF_INET6, AI_V4MAPPED | AI_ALL})` on IPv4-only Azure relay/QoS hostnames — dropping `AI_V4MAPPED` made every QoS probe and Space Anomaly relay DNS lookup fail with `EAI_NODATA` (`-5`) | **validated on `odin3`**: cross-save and Space Anomaly multiplayer work (other players visible) |
| `0021-metal-evaluate-constant-GEP-aggregate-element-stores.patch` | Evaluates constant-GEP element stores (`CE_GEP`/`CE_INBOUNDS_GEP`) into aggregate globals in `air.static_init` (`air_decode.cpp`/`air_module.hpp`, allowing `get()` to read `locals[]` scalar constants) and materializes `global_init_patches` into SPIR-V `OpConstantComposite` initializers (`air_lower.cpp`). Apple's compiler emits `static const float3x3 sRGB_TO_AP1` (`_ZL11sRGB_TO_AP1`) as a zero-initialized global populated by 3 `<3 x float>` GEP stores in `air.static_init`; skipping them left `sRGB_TO_AP1` as `OpConstantNull` in 304 NMS shaders (912 skipped stores), multiplying every forward transparent shader (`rp98` Nexus glass cube) and deferred point/spot light (`rp88`, 75 draws/frame) by zero | **validated (`air_corpus` 1,183 shaders: 912 → 0 skipped stores) + on `odin3`**: transparent Nexus glass cube and Space Anomaly deferred point lights render cleanly |

## `optimize/` — general GPU & translator optimizations (`pr-optimize`)

| Patch | Purpose | Measured impact (AYN Odin 3, Adreno 830, Turnip 27.0.0-devel) |
| --- | --- | --- |
| `0001-linux-expose-MACHLATOR_MTLFX_UPSCALER-to-select-SGSR.patch` | Exposes `MACHLATOR_MTLFX_UPSCALER=sgsr2\|fsr3\|fsr4` (or `1\|2\|3`) in `linux/host/host_main.cpp` calling `set_mtlfx_upscaler()`. Recommends making Qualcomm SGSR 2 the default on Adreno/Turnip after user testing | **2.61 ms → 0.64–0.67 ms/frame (4.0× faster, −1.95 ms/frame)** at `960×540 → 1920×1080`; visually crisp and also eliminated FSR 3.1's `1920×1088` bottom-scanline offset artifact (R2) |
| `0002-metal-rotate-uniform-constant-load-chains-ahead-of-l.patch` | In `air_lower_cfg.cpp`, rotates `[lead BlockBegin][chain]` → `[chain][lead BlockBegin]` whenever `struct_cfg && mod.entry_uniform_prefix > 0` on **all** shader stages (previously gated on `grid_clip_cond != 0`, compute shaders only), keeping hoisted uniform loads in the SPIR-V entry block for Turnip's `nir_opt_preamble`. Bumps shader cache **68 → 69** (single increment for `pr-optimize`) | Every structured-CFG fragment shader moved 100% of hoisted uniform loads into block 0 (`fs:c220db4ded74` `0/51 → 51/51`, `fs:3776cb77228f` / `fs:e491a569a18a` `0/65 → 65/65`); G-buffer `4.86 → 4.71 ms`, lit HDR `2.06 → 1.93 ms` |
| `0003-metal-promote-read-only-constant-buffer-allocas-to-e.patch` | Adds `promote_const_buffer_allocas()` in `air_const_hoist.cpp` (called in `air_lower.cpp` before `hoist_uniform_constant_loads()`): replaces read-only struct/array local allocas copied field-for-field from a `constant` (`addrspace 2`) buffer parameter (e.g. by-value uniform structs in inlined helpers) with direct accesses on that parameter and DCEs the dead copy | Triggered on **10 shaders** in NMS. SSR (`fs:dd3710a910dd`): SPIR-V `29,350 → 12,455` words, IR3 `ru 48 → 12`, `mwpc 4 → 16`, spills `144/720 → 0/0`, GPU time **`3.57–4.46 ms → 0.44 ms` (8×–10× faster!)**. Starfield (`fs:3c3198b900a4`): `ru 48 → 12`, `mwpc 4 → 16`, spills `30/60 → 0/0`. Combined series: **50.1 fps → 62.9–66.5 fps (+26–33%), GPU 19.9 ms → 14.7–15.1 ms (−25%)** |

## `debug/` — the developer/diagnostic switches (`pr-nms-debug`)

| Patch | Purpose | State |
| --- | --- | --- |
| `0001-signals-report-a-guest-handled-fatal-signal-before-t.patch` | Opt-in `MACHLATOR_TRACE_SIGNALS=1`: the runtime's crash report (registers, guest call chain, memory at the registers, file IO, pipelines in flight) is written *before* a fatal signal a guest `signal()` handler takes; the handler still runs unchanged, and a fault in JIT code the guest turns into an exception (Mono's `NullReferenceException`) is still dispatched, not reported | **validated on NMS** (`recon/02`) |
| `0002-signals-end-the-process-when-a-guest-crash-handler-n.patch` | The watchdog: two seconds after a guest fatal-signal handler was entered without returning, write the report and exit `128+sig`. Opt-in with the trace, only `SIGSEGV`/`SIGBUS`/`SIGABRT`, one watch slot per thread. The report's closing sentence is now the caller's (`report_fault(..., follow_up)`) | **validated on the real hang** (`rc=139` + report, trace off) |
| `0003-signals-one-report-per-signal.patch` | One report per signal number: a game's own probes repeat (NMS's HttpClient and PlayFab take a SIGILL each), and each report costs a few hundred lines and a stack walk — the SIGILL storm ended the run 0.3 s in before | **validated** |
| `0004-linux-MACHLATOR_PERF_DIAG-reaches-the-launcher-s-per.patch` | `MACHLATOR_PERF_DIAG=1` reaches the launcher's perf diagnostics (GPU profiling, driver shader statistics, and the **present brightness probe**: an 8x8 grid of every presented swapchain image, luma logged every 10 s with black/white counts and "presented without being rendered") — the Debug tab is the Android app's otherwise | **validated**: it measured the black screen (`min 0 avg 0 max 0`) and the control game (5), `recon/04` |
| `0005-metal-MACHLATOR_BINDLESS_FALLBACK-magenta-paints-unr.patch` | `MACHLATOR_BINDLESS_FALLBACK=magenta` paints the bindless fallback images magenta, so "the game samples slots the runtime never registered" can be told from "the game draws black" | **validated** as a diagnostic: no magenta in NMS's frame, so the fallback is not what it reads |
| `0006-metal-depth-state-and-the-swapchain-pass-s-clears-in.patch` | The swapchain pass line gains its depth attachment's format/load/clear, the first five draws gain depth compare/write, cull, winding, viewport, scissor and the vertex-stage buffer addresses, every 10 s the depth state of *all* swapchain draws is summarised, and `MACHLATOR_SWAP_CLEAR` (magenta drawable clear, read once), `MACHLATOR_NO_DEPTH` and `MACHLATOR_NO_BLEND` answer "does anything reach the image". All switches need a value: `env_flag()` | **validated**: narrowed NMS's fault to "the draws write nothing" — the clear reaches the screen, survives blending off, and the vertex stage has real buffers bound (`recon/04` §9) |
| `0007-metal-MACHLATOR_SHADER_AUDIT-and-per-shader-AIR2SPV-.patch` | The translator's `AIR2SPV` warnings are collected per thread around each lowering and logged as one line per shader with its tag, and a shader that translated with warnings is dumped to `airwarn_<stage>_<hash>.{air.bc,spv,warnings.txt}`. `MACHLATOR_SHADER_AUDIT=1` bypasses the function index and the disk cache so every shader used in a run is freshly audited | **validated**: used to audit every NMS shader and isolate `fs:6e4f7a70f535` |

## Renumbering map (previous flat series -> here)

The first submission was one flat `0001`..`0020`; the reviewer asked for the split above, so
the numbers changed. Old (flat) -> new:

| Old | New | | Old | New |
| --- | --- | --- | --- | --- |
| 0001 | `debug/0001` | | 0011 | `fixes/0007` |
| 0002 | `fixes/0001` | | 0012 | `debug/0005` |
| 0003 | `fixes/0002` | | 0013 | `debug/0006` |
| 0004 | `debug/0002` | | 0014 | `fixes/0008` |
| 0005 | `debug/0003` | | 0015 | `fixes/0009` |
| 0006 | `fixes/0003` | | 0016 | `fixes/0010` |
| 0007 | `fixes/0004` | | 0017 | `debug/0007` |
| 0008 | `fixes/0005` | | 0018 | `fixes/0011` |
| 0009 | `fixes/0006` | | 0019 | `fixes/0012` |
| 0010 | `debug/0004` | | 0020 | `fixes/0013` |

(`fixes/0014`, the GameController category fix for R1, is new — it has no number in the flat series.)

Notes that apply to both series:

The report body of `crash_handler` moved into `write_fault_report()` with a public
`report_fault()` wrapper (`runtime/game/game_runner.{hpp,cpp}`), so the runtime's own
handlers, the trace thunk and the watchdog write the same report; the runtime's handler keeps
its two non-crash fast paths (unresolved-import data slot calls, JIT faults the guest turns
into exceptions) and its chaining to debuggerd. `report_fault`'s last argument is the
sentence the report ends with, so each caller says what happens next.

The `fixes/` series does not depend on `debug/` at all, and in `debug/` `0003` is independent
of `0001`/`0002` (it only gates how often the trace reports). Before either series goes
upstream, re-check the messages against the final code.
