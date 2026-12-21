# PR: `metal`: honor sRGB `CAMetalLayer.pixelFormat` on direct-swapchain presents

- **Branch:** `geeksville/Machlator:pr-valheim` at `e1ae448`, based on upstream `main` `325bd98` (0.5.48-dev).
- **Commits:** `e1ae448` `metal: honor sRGB CAMetalLayer pixelFormat on direct-swapchain presents`
- **Status:** **MERGED upstream — [K1rAQu/Machlator#128](https://github.com/K1rAQu/Machlator/pull/128)**, merged 2026-12-21 as `857a75d` ("Merge pull request 128: sRGB CAMetalLayer pixel formats honoured when the game draws straight into the screen's image") with follow-up `2439b49` ("no sRGB swapchain on Android or with generated frames"); the local `patches/common/fixes/0001` file was deleted and the dev base moved to `2439b49` (0.5.49).
- **Local build (at PR time):** applied as `patches/common/fixes/0001` on top of `325bd98` (+ local `optimize/0001`–`0003`, `jvm/0001`–`0002`), 132/132, `machlator-dev 0.5.48-dev+g325bd98` installed on `odin3`.
- **Evidence:** `doc/bug-reports/valheim-bug.md` (root cause, `Flash probe` numbers, rtdumps); `artifacts/valheim-bug/` (git-ignored).

---

## PR body

### Summary

Fix severely darkened pictures in games that set `CAMetalLayer.pixelFormat` to an sRGB format
(`MTLPixelFormatBGRA8Unorm_sRGB` = 81, e.g. Unity: Valheim, Len's Island, Thronefall) when
the layer's size matches the swapchain and the direct-swapchain path is taken (no
pre-rotation, HDR or frame generation — e.g. 1920×1080 handhelds like AYN Odin 3).

Two-part fix:

1. **Honor the layer's sRGB pixel format in the SDR swapchain.** `VkContext` tracks
   `srgb_surface_` / `want_srgb_` / `srgb_active_`; when `CAMetalLayer setPixelFormat:`
   selects an sRGB format and the surface offers `VK_FORMAT_B8G8R8A8_SRGB` /
   `VK_FORMAT_R8G8B8A8_SRGB` (`SRGB_NONLINEAR`), the SDR swapchain is rebuilt in that format
   (`apply_surface_changes`, one-time at startup). Direct draws into swapchain images then
   get hardware linear→sRGB encoding at no extra copy/VRAM cost, and the game's own
   `c0 = BGRA8_SRGB` PSO matches the pass natively (no `PSO variant for pass formats`).
2. **Fallback: composite through `present_copy.frag` (`pc.srgb = 1`)** whenever the layer's
   sRGB-ness and the swapchain format disagree (`srgb_mismatch` in `next_drawable()`), e.g.
   surfaces that only offer UNORM. Also allows `vkCmdCopyImage` for same-size UNORM → sRGB
   twin copies in `record_composite_into()` so UNORM intermediate targets (LSFG) are not
   double-encoded by `vkCmdBlitImage`.

Also logs the first 8 `CAMetalLayer setPixelFormat:` calls and the sRGB swapchain choice.

### Problem

On a 1920×1080 display (Odin 3 / Armada OS, Gamescope Xwayland), Machlator created the SDR
swapchain unconditionally as `VK_FORMAT_B8G8R8A8_UNORM` (44) even though the surface lists
`50/0` (`VK_FORMAT_B8G8R8A8_SRGB`) first. Because `lw == sc_ext.width`, `next_drawable()`
skipped `composite_backing_texture()` and handed Unity the `VkFormat 44` swapchain image
directly.

Unity's final blit PSO (`fshader`) targets `c0 = 50` (`BGRA8Unorm_sRGB`) and samples the
sRGB backbuffer `0x10000018` (`VK_FORMAT_B8G8R8A8_SRGB`): sampling hardware-decodes
sRGB → linear, and writing the linear result into the UNORM swapchain does **no** linear →
sRGB encode. The log shows the silently compiled mismatched PSO variant:

```
PSO variant for pass formats: pso c0=50 c1=0 c2=0 c3=0 ds=0 -> pass c0=44 c1=0 c2=0 c3=0 ds=0 (fs=fshader)
```

Gamescope/display then applies sRGB gamma a second time, crushing midtones and shadows
(dark meadow grass at 0.25 becomes 0.25^2.2 ≈ 0.05).

**Quantitative confirmation** (Valheim 892970 macOS depot, `Flash probe` = 8×8 grid of the
presented `VkFormat 44` swapchain image):

| frame | sRGB backbuffer (`051_rp144`) | linearised (sRGB→linear, no re-encode) | `Flash probe` logged |
| --- | --- | --- | --- |
| `f3433_ground` | mean luma **55.8/255** (full image 57.2) | **14.5/255** (full 16.0) | **min 15 avg 16 max 18** |
| `f1017_menu` | **47.3** | **14.9** | **avg 12, max 16** |

Android phones with non-16:9 panels (e.g. 2362×1080) hid the bug because
`lw != sc_ext.width` forced the composited copy-shader path, where `blit_darkens()` +
`present_copy.frag` (`pc.srgb = 1`) already encode sRGB. The same
`pso c0=50 -> pass c0=44 (fs=fshader)` line appears in the Len's Island and Thronefall logs.

### Solution

- `runtime/graphics/vulkan/vk_context.{hpp,cpp}`: `srgb_surface_`, `want_srgb_`,
  `srgb_active_`, `set_srgb_swapchain()` / `srgb_surface()` / `srgb_swapchain_active()`;
  `create_swapchain()` picks `VK_FORMAT_B8G8R8A8_SRGB` / `VK_FORMAT_R8G8B8A8_SRGB`
  (`SRGB_NONLINEAR`) when wanted and not HDR10; `srgb_active_` cleared on failure/reset.
- `runtime/graphics/metal/metal_runtime_present_layer.inl`: `layer_set_fmt` logs the first
  8 `setPixelFormat:` calls and calls `update_layer_srgb()`, which sets
  `g_vk->set_srgb_swapchain()` and flags `g_srgb_dirty` when the surface offers sRGB;
  `apply_surface_changes()` recreates the SDR swapchain when the flag matches-off.
- `runtime/graphics/metal/metal_runtime_present_drawable.inl`: `srgb_mismatch` check in
  `next_drawable()` also takes the composited path when the layer's pixel format sRGB-ness
  differs from the swapchain's.
- `runtime/graphics/metal/metal_runtime_present.inl`: `record_composite_into()` uses
  `vkCmdCopyImage` for UNORM → sRGB twin copies of the same size (no implicit encode).

### Validation

- **Valheim** (892970, macOS depot, Unity 6000.0.85f2) on Odin 3 (Adreno 830, Armada OS):
  human-verified in Game Mode — the dark meadow ground / shadows now match the intended
  sRGB brightness; log shows `CAMetalLayer setPixelFormat: BGRA8Unorm_sRGB (81, ...)` →
  `sRGB swapchain: recreated, VkFormat 50, sRGB ON` and no `pso c0=50 -> pass c0=44` line.
- **Shaders/caches:** no `kShaderCacheVersion` bump needed (no shader translation change).
  `machlator-dev 0.5.48-dev+g325bd98` clean build 132/132.
- No regressions expected for non-sRGB layers (default `MTLPixelFormatBGRA8Unorm` = 80):
  `want_srgb_` stays false and the swapchain selection is unchanged.

### Checklist

- [x] Built cleanly (`tools/build-machlator.sh` against `325bd98`)
- [x] Validated on device (AYN Odin 3, Armada OS, Adreno 830)
- [x] Commit author `Kevin Hester <kevinh@geeksville.com>`; single commit, applies with `git am` on `325bd98`
- [x] No shader-cache version bump required (no AIR/SPIR-V lowering change)

