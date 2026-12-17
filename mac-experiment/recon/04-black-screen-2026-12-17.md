# The black screen — measurements, and what is ruled out (2026-12-17)

Stage 3's remaining bug. The game *runs*: it presents 30 fps, draws, plays audio, quits
cleanly. What the player sees is a black window. This file is the measurement record.

> Patch numbers here are from the first flat series (`0001`..`0020`). It was later split into
> `patches/nms/fixes/` (`pr-nms-boots`) and `patches/nms/debug/` (`pr-nms-debug`);
> `patches/nms/README.md` has the old -> new map.

Runs referenced (logs pulled into `artifacts/`, git-ignored):

| Run | What it is |
| --- | --- |
| `artifacts/steam-2026-12-17_075849` | the player's own Game Mode launch through Steam (the one with the black screen) |
| `artifacts/runs/2026-12-17_080811` | 4 min, `MACHLATOR_PERF_DIAG=1`, plus a frame probe and a texture dump on demand |
| `artifacts/runs/2026-12-17_081427` | 90 s, after `0011` (the translator fixes) |
| `artifacts/runs/2026-12-17_081842` | 45 s, after `0012` with `MACHLATOR_BINDLESS_FALLBACK=magenta` |
| `artifacts/runs/thronefall-control.log` | **control**: a Unity macOS game (Thronefall) under the same `machlator-dev` |

## 1. From the player's run: the game is healthy, the picture is not

The Steam log of 07:56 (`TRACE_SIGNALS` off, the installed dev tool):

```
Present frame #2400 (idx=2, ok=1, fps=30.0, total_draws=176944, swap_draws=176944)
Drawables 10.0s: nextDrawable 300 (0 failed) | presentDrawable: 300 …
Quit asked by the player: the game's delegate answers 1 … main() returned 0
```

Nothing faults, presents pace at 30 fps, and the force-quit was a clean shutdown.

## 2. What the presented image holds: exactly zero (the new probe)

`0010` exposes the launcher's Debug-tab diagnostics from the environment
(`MACHLATOR_PERF_DIAG=1`), which turns on the **present brightness probe**: at the end of the
presenting command buffer an 8x8 grid of the swapchain image is copied back and its luma logged
every 10 s.

```
Flash probe 10.0s: 851 frames, brightness min 0 avg 0 max 0 | black 0, white 0 |
                  presented without being rendered 0 | not sampled 0
```

Every window of every run says the same: **min 0, avg 0, max 0** — not one of the 256 sampled
texels of any presented image is above zero, and no frame is "presented without being rendered".

## 3. Control: the display path works

Thronefall (Unity, macOS, same `machlator-dev`, same device, same session):

```
Flash probe 10.0s: 601 frames, brightness min 5 avg 5 max 5 | black 0, white 0 | …
Present frame #1320 (idx=2, ok=1, fps=60.0, total_draws=19000, swap_draws=1320)
```

Content reaches the swapchain, is composited and shown, and only 1 320 of its 19 000 draws are
"into the drawable" (the rest go to offscreen targets). So: window, swapchain, composite and
compositor are fine. **The black is No Man's Sky's own frame.**

## 4. How NMS builds its frame

From the same logs (all `MLR_MTL`):

- **one pass per frame, straight into the drawable**: `SWAP RenderPass #1: 1920x1080 fmt=44
  load=2 clear=(0.000,0.000,0.000,0.000)` — it clears the drawable to transparent black and
  draws into it; `GPU rt 1: … 1.0 passes/frame … 37 draws/frame … 0x10000001 1920x1080 fmt=44
  n=1 +ds` (so that pass carries a depth attachment too);
- **one uber-shader for everything**: skipping the fragment function `fs:0865f1d3cd65` drops
  **95 550 draws per 5 s** = 637 a frame — every draw in the frame goes through the same
  `stageMain` vertex + fragment function (NMS's unified "stage" shader);
- `Frame pacing: 300 frames (29.99 fps) draws/frame=638 | GPU busy 11% (3.7 ms/frame)` and
  `CPU threads: process 0.20 cores over 91 threads` — the game is *idle* at 30 fps, not loading
  (shader counts plateau: 254 vs / 548 fs / 177 cs);
- the frame probe of one frame (`machlator_probe`): `PROBE f=2201 #0 … pass#1 att1 AFTER
  draws=638 … {d=638 v=28654}` — 638 draws, 28 654 vertices, i.e. ~45 vertices a draw
  (quads/small meshes: UI-shaped, not a 3D scene).

## 5. Translator bug found and fixed: four `stageMain` variants fell back

```
AIR->SPIR-V fallback fs#1 (stageMain hash=97a7080b416c7476, cached): Unsupported call air.fmin3.f16 (argc=3)
AIR->SPIR-V fallback fs#3 (stageMain hash=0da4223e16d6653c, cached): Mismatched local alloca OpStore type
                                                                     (dst 16 bits, value 64 bits)
```
(+ `cs#1…cs#4` twins. `vs ok/fb=254/0 fs ok/fb=548/4 cs ok/fb=177/4`.)

A fallback shader draws nothing. `0011` implements both:

- **`air.fmin3` / `air.fmax3`** (Metal's three-operand forms, here `.f16` and `.v4f16`):
  GLSL.std.450 has only the two-operand `NMin` / `NMax`, so the third operand goes through a
  second one — the NaN rule of `air.fmin`/`air.fmax` is kept;
- **a wider value stored into a 16-bit local** (Air types a store by its value; a half/short slot
  holds the low half — the counterpart of the byte split that already existed for 8-bit slots);

and bumps the shader-cache version to **v69**, because *fallbacks are cached too* — without the
bump a machine that had already run the game would keep the failing translations for ever.

After it (`artifacts/runs/2026-12-17_081427`): **`vs ok/fb=256/0 fs ok/fb=555/0 cs ok/fb=181/0`**
— every shader translates. **The picture is still black** (`min 0 avg 0 max 0`), so the fallbacks
were a real bug but not this one.

## 6. Ruled out, and how

| Hypothesis | Test | Result |
| --- | --- | --- |
| The display path / gamescope / the window | same tool, Thronefall | **works** (content on screen) |
| The window is never rendered | brightness probe's `presented without being rendered` | 0 for every window |
| The composite copies from the wrong texture, or copies before the draws | the commit log's `sync=` and `swap_draws == total_draws` | the game draws straight into the acquired swapchain image (the drawable *is* the presented image); no copy involved |
| The probe is blind (e.g. reads a stub) | the control game measured 5, and its white/black flash detection works | probe is sound |
| Missing shader translation | `0011` | fixed (0 fallbacks), black stays |
| The game samples bindless slots the runtime never registered (the fallback 1x1 black) | `0012`: `MACHLATOR_BINDLESS_FALLBACK=magenta` paints fallbacks magenta | **stays black**, no magenta anywhere — the draws do not read fallbacks |
| A startup movie with no decoder | the `.app` has no video assets (`find … -iname '*.mp4'` and friends: none) | the intro is real-time |
| The game is still loading | 4-minute run: CPU 0.2 cores, GPU 11 %, draws/frame flat at 638, shader counts flat | it is idle, not loading |

## 7. Where it points next

The draws execute (638 a frame, GPU 11 %) through a correctly translated shader, into the very
image that is presented, and the result is *exactly* 0 — and not because a sample landed on the
bindless fallback. What is left, in the order it is cheapest to test:

1. **Do the fragments run at all?** The pass has a depth attachment (`+ds`, `fmt=130`
   D32_SFLOAT_S8) and the probe read that attachment as all-zero after 638 draws. Under a
   reverse-Z renderer zero is expected; under normal Z (clear 1.0) a zero means the clear never
   reached the image and *every* fragment is rejected by `less` — which produces exactly this
   signature (black image, 638 draws recorded, GPU barely busy). A switch that forces
   `depthTestEnable = false` (or `VK_COMPARE_OP_ALWAYS`) for the swapchain pass answers it.
2. **Is the content of the game's own textures black?** The magenta test rules out the *fallback*,
   but a *live* texture whose upload produced zeros looks identical. `machlator_texdump` reaches
   only direct bindings and top-level argument-buffer tables, and this uber-shader has neither
   (`TEXDUMP #1 … 0 bound slots, 0 live | 0 textures, 0 texture buffers`), so the dump has to come
   from the bindless side: `SlotDiag` records each slot's state/size, and the `PROBETEX` /
   `53F4SLOT` machinery reads the argument buffer the shader actually indexes.
3. **Whether fragments write colour at all**: forcing the pass's *colour* clear to magenta
   separates "the clear shows and the draws do not" from "nothing reaches this image".
4. Only if those leave anything open: an A/B of a known-good macOS title against NMS on the same
   kind of pass (both draw straight into the drawable).

## 9. Round two (the player confirmed the game reaches its main menu, 2026-12-17 later)

The player reports: boot screens pass, the **main menu arrives**, a gamepad button gives the menu
confirmation sound — the game is *fully alive*; only the picture is missing. So this is purely a
rendering fault, and the next measurements were made against that.

### A diagnostic of mine lied: "grey 73" was my own magenta

`MACHLATOR_SWAP_CLEAR`/`MACHLATOR_NO_DEPTH`/… are read with `std::getenv`, which answers `""`
(not null) for a variable that a wrapper passes empty — and the harness passed every switch as
`NAME=''`. So a run without `MACHLATOR_SWAP_CLEAR` set still cleared the drawable magenta. The
probe's 73 is exactly ***Rec.709 luma of pure magenta*** (`0.2126 + 0.0722 = 0.285 × 255 ≈ 73`),
which is why it read as a plausible "dark grey". Fixed: `env_flag()` (a value, and not `0`, is
required — `metal_runtime_core_state.inl`) and `run-nms.sh` now *unsets* empty switches.
Lesson for any future switch: never test `getenv` for null alone.

### What the mirrored "grey" proved, and what the follow-up proved

- `MACHLATOR_SWAP_CLEAR=magenta` → the player saw a **purple screen**: the swapchain pass's clear,
  the framebuffer, the present and the display are all correct. Everything from the clear onward
  works.
- `MACHLATOR_SWAP_CLEAR=magenta MACHLATOR_NO_BLEND=1` → **purple again**, with blending off. So
  the frame's draws write *nothing at all* — not a blend that keeps the destination, not an
  alpha-0 composite. The draws do not reach the image.

### Why it cannot be depth, culling, scissor or blending

The new per-draw log (first five draws of the run) and the depth-state histogram (all swapchain
draws, every 10 s):

```
SWAP Draw state: depth cmp=7 write=0 cull=0 winding=1 viewport=1920x-1080+0+1080 scissor=1920x1080+0+0
SWAP Draw vertex buffers: 2 bound, args_bda=0x106c50000 [2]=0x13a677000
Swapchain draws' depth state 10.0s: always/write=0: 191400        (= 638 a frame, later 63 a frame)
```

- compare function **7 = Always** and **write 0**: the depth test is off in *every* steady-state
  swapchain draw (the pass does carry D32S8, cleared to 0.000 — a reverse-Z renderer, so that
  clear value is correct);
- **cull 0** (none), **winding 1**, viewport 1920×(-1080)+0+1080 (the Metal flip) and scissor
  1920×1080+0+0 — full-screen, nothing rejects a fragment;
- the vertex stage **has** bindings: two buffers, a real device address at index 2, plus
  machlator's stage-args ring.

So the geometry is submitted with sane state and real data, and still leaves nothing.

### `MTLArgumentEncoder: … 0 members written` — not the gap, but it explains the blind spot

```
MTLArgumentEncoder: 64 encoders made, 64 layouts, 0 members written, 0 dropped
```

The game creates argument encoders but fills none through Machlator's encoder API — NMS is a
*Tier-2* writer: it stores `gpuResourceID`s / `gpuAddress`es into its own memory and the shader
indexes them. Machlator's translator supports exactly that, which is why every probe sees *no*
bindings ("no top-level argument buffer", `TEXDUMP … 0 textures`): the textures are reached
through the game's own table, not through an API Machlator can enumerate.

### Ruled out (complete list now)

| Hypothesis | Result |
| --- | --- |
| display / gamescope / window | works (Thronefall; magenta clear reaches the screen) |
| never-rendered presents | counter 0 |
| composite copies the wrong/early image | the drawable *is* the swapchain image; no copy |
| brightness probe blind | reads the control game, and the magenta |
| shader translation | `0011`, 0 fallbacks |
| bindless *fallback* slots | `0012` magenta → not sampled |
| depth test / clear value / reverse-Z | every steady-state draw is `always/write=0`; magenta survives with depth off too |
| culling / winding / viewport / scissor | none/full-screen per the new log |
| the blend keeping the destination | magenta survives with `MACHLATOR_NO_BLEND=1` |
| a startup movie | the bundle has no video assets |
| still loading | 4-minute run: idle, draws/frame flat |
| lost draw submissions ("postponed"/deferred) | none recorded in the log |

### Where this leaves it (next)

The draws are submitted with correct state and real vertex buffers, reach the presented image's
pass, and write nothing — with blending off. What is left is *what they write*: the shader's own
data. Two measurements, in this order:

1. **Read the geometry**: log the first 64 bytes of the vertex buffer the first swap draw binds
   (and the vertex descriptor's stride/offsets/formats). Positions that are all zero or NaN mean
   the attributes are laid out wrongly — a `MTLVertexDescriptor` translation bug, which no other
   log would show.
2. **Read the stage args**: log the words of the vs stage-args table (the argument-buffer pointer
   and the offsets the shader will read) for the first swap draw, and, if the pointer is valid,
   the first 64 bytes of that buffer. NMS's uber-shader takes its per-draw constants *and* its
   resource table from there; a zeroed table gives every fragment a black colour and every table
   lookup nil.

Both are one small patch in `metal_runtime_rec_draw_dispatch.inl` (where the state is already
logged), and both answer "is it the geometry or the arguments?" without guessing.

## 10. Round three — root cause found & fixed (`0014`): `newArgumentEncoderWithBufferIndex:reflection:` returned `nil`

Runs referenced (pulled into `artifacts/runs/`, git-ignored):

| Run | What it is |
| --- | --- |
| `artifacts/runs/2026-12-17_085833` | 25 s with temporary `SWAPDETAIL` dump (vertex/fragment buffers, vertex input, blend, IB) **before** `0014` |
| `artifacts/runs/2026-12-17_090355` | 30 s with the same dump **after** `0014` |

### What the IR3 assembly + buffer dump proved

1. **The shader assembly** (already in `2026-12-17_081427/run.log`): `vs:c718df134cc5` (the main
   637-draw/frame swapchain vertex shader) loads two floats from `c3.xy` = `pc.bufs_a[1]`
   (`[[buffer(1)]]`), computes `rcp(w), rcp(h)`, and maps pixel coordinates into clip space
   (`2*x/w - 1`, `-2*y/h + 1`). `fs:0865f1d3cd65` loads constants from `pc.bufs_b[2]` and texture /
   sampler `gpuResourceID`s from `pc.bufs_b[3]`.
2. **The buffer dump before `0014`** (`2026-12-17_085833`):
   - **Vertex data was real all along**: `VS[30]` (`b30`, stride 40, `L0=b30+0/vk109`,
     `L1=b30+16/vk103`, `L4=b30+24/vk109`) held valid screen-space quads — `(448, 412) -> (448, 668)`
     on `early#1` (splash logo) and `(0, 0) -> (0, 1080)` on `f900+#1` (full-screen menu quad).
   - **Argument buffers were missing or all-zero**:
     - `early#1`: `VS bufs: [2]=0x13a673000 [30]=0x10a6d9000` (no `[1]`, and `VS[2]`/`FS[2]` all `0`);
     - `f900+#1`: `VS bufs: [30]=0x10a6d9000`, `FS bufs: (none)` — **zero** uniform or texture
       buffers bound! So `rcp(0.0)` produced `Inf`/`NaN` clip positions and every triangle was culled
       before rasterization, leaving the purple clear completely untouched.
3. **Why `MTLArgumentEncoder` had `0 members written`** (disassembly of NMS `createFunction` at
   `0x3025850..0x3025a20`):
   ```objc
   enc = [fn newArgumentEncoderWithBufferIndex:bufIdx reflection:&refl];
   for (MTLStructMember *m in refl.bufferStructType.members)
       paramTable[djb2(m.name.UTF8String)] = m.argumentIndex;
   ```
   NMS's Metal backend builds a DJB2 hash map from every argument-buffer member's name to its
   `argumentIndex` using `*refl`. In Machlator (`runtime/graphics/metal/metal_runtime_arg_encoder.inl`),
   `-[MlrMTLFunction newArgumentEncoderWithBufferIndex:reflection:]` unconditionally set
   **`*refl = nullptr`**. With a nil reflection, `paramTable` stayed empty, so the engine never
   wrote a single uniform, texture or sampler into any argument buffer (`256 encoders made, 0
   members written`).

(Earlier §9 assumed NMS was a Tier-2 self-writer because of `0 members written`; that was wrong —
NMS *does* use `MTLArgumentEncoder` to populate its argument buffers, and only wrote 0 members
because the reflection table that tells it which `argumentIndex` to write was nil.)

### The fix (`0014`)

`argenc::Layout` already parses every member's `name`, `offset`, `size`, `kind` and `[[id(n)]]`
`argumentIndex` from AIR's `air.struct_type_info`. `0014` adds three lightweight reflection classes
(`MlrMTLArgument`, `MlrMTLStructType`, `MlrMTLStructMember`), caches one reflection tree per
`argenc::Layout` (owned by the layout for the run, matching `-vertexAttributes`), and returns it
through `*refl` from `newArgumentEncoderWithBufferIndex:reflection:`. It also logs member names and
sizes in the first six `MTLArgumentEncoder layout of` lines.

### Result (`2026-12-17_090355`, 30 s, `MACHLATOR_PERF_DIAG=1`)

- **Real layouts & writes**:
  ```
  MTLArgumentEncoder layout of 'stageMain' buffer 1: 96 bytes, 4 members:
    [00]indirect_constant:gImmediateRenderParams@0(16)
    [10]indirect_constant:gWorldViewProjectionMat4@16(64)
    [20]texture:gColourMap@80(8) [30]sampler:...@88(8)
  MTLArgumentEncoder: 256 encoders made, 256 layouts, 360 members written, 0 dropped
  ```
- **Real GPU data bound on every draw**:
  - `early#1`: `VS[1]`/`FS[1]` hold real ortho projection matrix (`2/1920 = 0.00104`,
    `-2/1080 = -0.00185`, `1.0`);
  - `f900+#2`: `VS[1..3]` and `FS[1..3]` all bound, with real transform matrix (`-960, -540, 1`) in
    `[2]` and live bindless texture/sampler IDs (`0x10000017`, `0x20000003`) in `[3]`.
- **Pixels on screen during boot/splash**:
  ```
  Flash probe 10.0s: 865 frames, brightness min 0 avg 2 max 6 | black 0, white 0 | ...
  ```
  (Up from `min 0 avg 0 max 0` in every prior run — the Hello Games splash screen rendered!)
- **GPU work jumped**: steady-state swapchain pass rose from 3.7 ms to **12.2 ms/frame** (GPU busy
  38 %), confirming real fragments are now rasterizing and shading.

### What remains open after `0014`

In the **second** 10 s window (frames 865–1165, menu/mode-select phase), the 8x8 `Flash probe`
returned `brightness min 0 avg 0 max 0` even though `VS/FS[1..3]` were bound and GPU time was
12.2 ms/frame. Three immediate things to check next:

1. **Check the screen visually / dump the render target (`machlator_rtdump`)** at frame ~1000: on a
   dark starfield menu, an 8x8 grid can miss small UI text or average to `< 0.5` (which prints as
   `0`), OR a second gap is keeping the menu dark.
2. **Check `mtl_createShaderReflection` (`newRenderPipelineStateWithDescriptor:options:reflection:error:`)**:
   the game binary also contains `reflectShader` / `reflectShaderStruct` calling
   `-[MTLRenderPipelineReflection vertexArguments]` / `fragmentArguments` and
   `-[MTLComputePipelineReflection arguments]` (Machlator currently returns `*reflection = nil` from
   both pipeline-creation methods too). Logging whether those are called with non-null `reflection`
   in NMS will tell immediately whether pipeline reflection is needed for 3D scene / menu passes.
3. **Check `MTLArgumentEncoder` array stride** (`[4+6]indirect_constant`): verify whether
   `air.struct_type_info`'s `size` field on array members is element size or total array size, and
   whether `g_writes` continues growing past 360 in the menu or needs nested reflection methods
   (`arrayType` / `structType` / `textureReferenceType` / `pointerType`).

## 11. Round four — the picture is real, and "cannot land" was long loads, not a gate

Player session `2026-12-17_095008` (Steam/Game Mode, build from `0001`–`0014`): **the mode-select menu
is visible, the intro warp plays, the first planet arrives and the player walks on it.** The 8x8 `Flash
probe` reading 0 in item 1 above was the dark starfield the whole time (the probe's Rec.709 luma of a
near-black sky), not a second binding gap: the frame's own draws are accounted for and the planet holds
**29.9–30.0 fps, 2308 draws/frame, GPU 40–50 %** (`Frame pacing`, run `2026-12-17_100403`).

What looked like "the game will not let the user land" is the **first-use loading stalls on the main
thread**, every one of them inside the engine's synchronous resource path (symbolized against the
1.17 M-symbol Mach-O):

| Stall | Stack (bottom → top) | What it is |
| --- | --- | --- |
| 3.28 s, 11.40 s (`09:06`) | `cGcApplicationGameModeSelectorState::Update` → `cGcGameState::Prepare` → `cGcPlayerFleetManager::Construct` → `EngineUtils::LoadResourcesFromDisk` → `cEgTextureResource::Load` → `LoadFromDds` → `cTkTextureBase::LoadDDS` → **`cTkTexture::CommitMemoryDownToMip`** | DDS textures uploaded synchronously (mip chain committed on the game thread) |
| 7.30 s (`09:45`) | same `LoadResourcesFromDisk` → `cEgRenderer::ProcessInFlightMaterials` → **`cEgMaterialResource::AllocateUniformBuffers`** (reached from `cGcPlayer::Construct` → `cGcPlayerWeapon::Construct` → `cGcNGuiLayer::LoadMetadata` → `cTkNGui::LoadImageFile`) | the player's weapon/NGui materials allocated at construction |
| 4.67 s (`10:04`) | *"Frame stall: … (a pipeline compile is in progress)"*, frame 4402, during the descent | a render pipeline compiled at its first draw |

All three are one-time and complete; the run then reaches 30 fps. So the follow-ups are performance, not
correctness: (a) let the pipeline compile off the draw (Machlator already has a background compile
governor: this one was requested inline), (b) the DDS/material upload path is the largest single stall
and is worth profiling next.

### Two more engine-facing gaps fixed in this round (`0015`, `0016`)

- `+[NSHost currentHost]` did not exist at all (`UNRESOLVED ObjC class … NSHost: placeholder NSObject
  subclass`, every message nil). No Man's Sky asks for it while it builds its device identity, so the
  host/address strings it sends with its account and telemetry requests were empty. `0015` implements
  the class (name `machlator` / `Machlator`, loopback addresses).
- `[[front_facing]]` was read as `bool`/`uint` only and NMS declares it `float`: **666** `stageMain`
  variants a run shaded every back face as a front one (`reads as 0`). `0016` accepts int and float.
- The static initializer handled scalar globals only, so NMS's `constant` tables were left at their
  declared initializers, and those were not materialized either when wrapped in a one-member aggregate
  (`global 0 initializer (aggregate of 1, type kind 7)`, **2331** variants a run; the nest is
  `7(1) > 9(3)`, an array of one struct of three). `0016` unwraps such nests down to the global's type,
  records whole-global copies (`store @table, @table2` → `AirModule::global_init_alias`) so the static
  initializer now runs for 1141 variants a run instead of refusing, and only warns for globals the body
  actually names (the `global 0` table above is dead in every variant). Shader cache **v70**.

### Still open after this round

- **The game has no network** — so "can't reach the Hello Games servers" is real, and it is not
  `NSHost`: `frameworks_net.inl` sends every `NSURLConnection`/libcurl request to a host provider that
  only `android-app/…/jni_bridge.cpp` installs (`set_host_net(&host_http, &host_trust)`); the Linux
  launcher never does, so every request fails `-1009 "the launcher gave this runtime no network"` and
  every `SecTrust` check fails. A Linux provider needs an HTTP client with TLS, and the cross image
  (`machlator-linux-cross:3`) has neither libcurl nor OpenSSL headers: that is its own project (add
  libcurl to the image, implement `host_http`/`host_trust` in `linux/host/`, then `set_host_net`).
- **No save has ever been written**: in a four-minute session that reached the planet and walked, the
  game wrote only `SETTINGS/*.mxml` (5–7 writes each) and *probed* the save slots 281 times
  (`stat failed` on `save1…save9`), never opening `st_<id>/save*.hg` for writing. NMS autosaves on
  specific triggers (entering/leaving the ship, beacons, milestones), so this may be "no save point was
  reached" — but it must be watched: if a save point does not write, progress is lost.
- `-[MlrMTLRenderCommandEncoder useHeaps:count:]` (residency hint), `-[<no class> init]`
  (`MTLResidencySetDescriptor`, weak import), `-[ForgeNSWindow invalidateRestorableState]` and
  `+[NSHost currentHost]` were the only unimplemented selectors in the run; the first three answer
  correctly by doing nothing.

## 12. Round five — the shader audit: why objects on the planet looked wrong

The player's report ("it plays, but some objects on the planet have wrong colours") needed shader *attribution*: an
`AIR2SPV` warning named its symptom but not the shader, and a run translates thousands. Two instruments were added
(both in the tree, not yet a numbered patch):

- **Per-shader attribution.** `core/logger.cpp` collects every `AIR2SPV` warning on the translating thread
  (`air_warnings_begin`/`air_warnings_take`); `metal_shaders.cpp` logs them as **one line under the shader's tag**
  (`fs:1595846d479e (stageMain, 3696 AIR bytes): 2 warning(s): …`) and writes `<dump>/airwarn_<tag>.{air.bc,spv,warnings.txt}`.
- **`MACHLATOR_SHADER_AUDIT=1`**: the function index and the disk cache are not consulted, so *every* shader translates
  (and is audited) on that run, even when its SPIR-V is already cached.

Player session `2026-12-17_102955` (audit on, to the planet and a while walking): **9410 shaders audited**, 11 091
warning lines, 28 230 dumped files. Aggregated:

| Warning | Count | Verdict |
| --- | --- | --- |
| `front_facing parameter of unexpected type: reads as 0` | **5552** | real: the parameter's declared type was not bool/uint |
| `fragment input user(…): its Location is taken, using N` | **5571** | real: varyings moved by a per-stage probe |
| `vertex output user(…): its Location is taken` | **3875** | same, vertex side |
| `the static initializer … has a store of a value it cannot compute` | 2621 | open (the globals keep their declared initializers) |
| `air.threads_per_simdgroup` / `air.thread_index_in_simdgroup` "not materialized" | 6983 each | benign (compute-only builtins in the VS/FS of the same uber-shader) |

### The two bugs

1. **`[[front_facing]]` was built only for bool/uint** (`air_lower_interface.cpp`): the parameter's declared type
   (No Man's Sky: `float`, and `map_type` gives `i16` for a 16-bit int) fell through to a constant 0, so **every back
   face was shaded as a front one** in 5552 fragment shaders — two-sided lighting and normal flipping inverted.
2. **Varyings were placed by a per-stage probe.** The names are all `generated(…)` (unknown to `varying_location`), so
   they hash into `kVaryingHashBase..30` — **11 slots for 30 distinct names**. Two or three inputs of *every* fragment
   shader were moved off their hash slot, and the probe depends on which *other* names the stage lists: a vertex and a
   fragment stage that list slightly different subsets (a fragment shader reads fewer) move the same name to different
   Locations — the object then reads its colour, normal or UV from another varying. That is the wrong-colours bug.

Fix (`shader cache v74`): a **`generated(…)` varying name takes its Location from its own hash, in 0..30** — the same
in every stage, whatever else that stage lists (`varying_location_generated`, `air_lower.cpp`) — so a vertex/fragment
pair always agrees, and nothing is dropped. Every other name keeps the per-stage probe the other games were tuned
with, so their pictures are untouched.

Two earlier attempts are recorded because they show the trap: a *run-wide* name→Location table (v72) made every name
consistent but the pool ran out (30 names + a UI family's `texcoordN`), dropping normals and tangent frames
(`no Location left, reads 0`); splitting it into two pools (v73, all-unknown shaders 0..30, mixed shaders 20..30)
brought the drops to zero but let **one name take two different Locations in shaders of the two kinds**, and the main
menu's geometry went off-screen. The pool must not depend on what *else* a shader lists — only on the name.

`[[front_facing]]` is now built for the parameter's declared type: bool, an integer of any width (bitcast when
`map_type`'s signedness differs), half, float, and vectors of those (`scalar_const_of`).

Verified on v74: `front_facing parameter …` **0**, `its Location is taken` **0**, `no Location left` **0**.

### Still open after the audit

- `the static initializer … store of a value it cannot compute` (2621 variants): the interpreter handles scalar stores
  and whole-global copies only; a store of a computed aggregate or through a GEP still leaves the globals as declared.
- No texture-format instrumentation yet: a wrong colour can also come from a format/`sRGB` mapping or a sampler state,
  which the audit does not cover.
- The run ended `rc=139`: the player asked the game to quit, `pthread_join` was the last line, and the game's own
  handler printed `Caught SIGSEGV` — a teardown crash to name (the picture and the session were fine up to then).

## 13. Round six — the static initializer, and a corpus loop that runs on the device

The last warning class in the audit was `the static initializer (air.static_init) has …` (2621 variants a run). It is
now fixed, and the diagnosis came from a **corpus loop that runs on the Odin 3** (the user's suggestion — qemu is not
needed and not trusted for this):

- `tests/test_shaders/air_corpus_main.cpp` + the translator sources build for `aarch64` in the cross image
  (`/tmp/build-corpus.sh`-style command, `-nostdlib++` + the NDK libc++), and the binary runs on the device against
  the AIR the audit dumped (`<run>/run_shaders/airwarn_<tag>.air.bc`). One run over 2536 files takes seconds.
- The dump-name test (`_fs_`/`_vs_`/`_cs_`) matches the audit's `airwarn_fs_<hash>` names, so no renaming is needed.
- `MACHLATOR_AIR_STATIC_INIT_TRACE=1` prints the instruction stream of the first eight initializers that cannot be
  evaluated (`rec`, `op`, argument ids with what they are), which is what named the shape below.

What the trace showed (every one of the 2536 shaders looks like this):

```
rec 20 (LOAD)  %8 = load float, float* @global3     ; a table entry
rec 44 (STORE) store i32 %8, i32* @global2          ; → the table the shader reads
rec 44 (STORE) store %5, %2                          ; through the initializer's OWN PARAMETERS (…3 more)
```

`air.static_init` receives pointers to the module's internal tables as **parameters**; the interpreter resolved only
globals, so the first such store aborted the whole initializer and the table the shader reads kept its declared value
(zeros).

Fix (`shader cache v75`): a store through a pointer the evaluator does not resolve (a local, an alloca, one of those
parameters) is **skipped** and counted; a load it cannot follow leaves its value unknown instead of aborting; only a
*global* it cannot fill still fails the initializer. The run line became
`static initializer run: 1 global(s) set, 0 copied, 3 store(s) through pointers skipped`.

Validated with the corpus tool on the device: **2536 of 2536 affected shaders** now run their initializer, **0**
failures, every file translates `ok`.

## 14. Reproducing

```bash
# the game, with the diagnostics (workstation):
MACHLATOR_BIN=dev MACHLATOR_PERF_DIAG=1 tools/nms.sh run 90
# what the swapchain draws' state is, and where their vertex data lives (in the same run's log):
#   SWAP Draw state: … / SWAP Draw vertex buffers: … / Swapchain draws' depth state …
# the two switches that separate "nothing reaches the image" from "black reaches it":
MACHLATOR_SWAP_CLEAR=magenta MACHLATOR_NO_BLEND=1 MACHLATOR_BIN=dev MACHLATOR_PERF_DIAG=1 tools/nms.sh run 30
# what a shader stage reads, on demand (device, while the game runs):
printf 'fs:0865f1d3cd65 max=6\n' > ~/nms-probe/runs/<stamp>/machlator_texdump
# one frame's attachments (device):
printf 'label\n' > ~/nms-probe/runs/<stamp>/machlator_probe
# a shader's work skipped, to see what is left (device):
printf 'fs:0865f1d3cd65\n' > ~/nms-probe/runs/<stamp>/machlator_skip_passes
# the control game (device):
~/ctrl-thronefall/run.sh     # Thronefall, same machlator-dev, same probe
```

The probe / texdump / skip files are read by the runtime's poll thread, which runs only with
`MACHLATOR_PERF_DIAG=1`; a diagnostic file left behind is simply not consumed.
