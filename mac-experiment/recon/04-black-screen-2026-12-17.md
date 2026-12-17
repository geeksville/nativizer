# The black screen — measurements, and what is ruled out (2026-12-17)

Stage 3's remaining bug. The game *runs*: it presents 30 fps, draws, plays audio, quits
cleanly. What the player sees is a black window. This file is the measurement record.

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

## 10. Reproducing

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
