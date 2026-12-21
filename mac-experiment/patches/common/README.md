# patches/common — general Darwin & Foundation fixes for Machlator

Game-agnostic fixes for upstream Machlator `main`, applied by `tools/build-machlator.sh`.

**The first eleven patches (`0001`–`0011`) are merged upstream** via
[K1rAQu/Machlator#83](https://github.com/K1rAQu/Machlator/pull/83) ("games in Java
(Project Zomboid)", merge commit `a09a507`, 11 commits `e872da4`..`82be4ee` on
upstream `main` `d5088dd`), so their `.patch` files were deleted on 2026-12-19.
For the record:

| Merged patch | Upstream commit |
| --- | --- |
| `0001` `dladdr()` from the guest image-range table | `e872da4` |
| `0002` register `___clear_cache` alongside `sys_icache_invalidate` | `531c1c7` |
| `0003` track non-RWX `MAP_JIT` reservations so JIT fault dispatch sees committed chunks | `011dde7` |
| `0004` `CFStringCreateMutable`, `CFStringAppendCString`, `CFStringNormalize` | `bc1fe16` |
| `0005` honour requested encoding in `CFStringGetCString` / `CFStringGetCStringPtr` | `170cb84` |
| `0006` parse top-level string `<array>` values in `Contents/Info.plist` | `febc685` |
| `0007` implement `NSBlockOperation` | `5593b9b` |
| `0008` implement the `objc/runtime.h` reflection API | `add4044` |
| `0009` system-framework CFBundles (OpenGL/Cocoa/HIToolbox), `NSSelectorFromString`, TIS & CGDisplay shims | `e539a82` |
| `0010` `iokit_hid`: virtual Xbox 360 `VersionNumber` 0 + HID Hat Switch for the D-pad | `37a1780` |
| `0011` export `_mach_task_self()` alongside `_mach_task_self_` | `82be4ee` |

**Merged upstream (PR #105 / PR #106; patch files deleted 2026-12-20):**

| Merged patch | Upstream commit |
| --- | --- |
| `0012` Linux XRandR display refresh rate (`set_screen_rate`) | `4dd9759` (PR #105, merge `c17d97b`) |
| `0013` `addScheduledHandler:` runs on submit (`mlr-mtl-sched`) | `6f5ad27` (PR #105) |
| `0014` Linux `GAMESCOPE_FPS_LIMIT` / `MLR_FPS_LIMIT` frame limit | `53019de` (PR #105, merge `0859696`) |
| `0015` drawable-present worker skips `in_flight::wait()` | `06547e6` |
| `0016` ask for a 4th swapchain image when the surface allows it | `9555967` |
| `0017` gate `GAMESCOPE_FPS_LIMIT` on `GAMESCOPE_LIMITER_FEEDBACK` | `43674df` (PR #106, merge `bb396e7`, 2026-12-21) |

**Merged upstream (PR #118; patch files deleted 2026-12-21):**

| Merged patch | Upstream commit |
| --- | --- |
| `optimize/0004` prove non-negative scalar allocas + fold `(x * C) / C` | `19431dd` (PR #118, merge `32f8645`, follow-up `43ba868`) |
| `optimize/0005` selective push-descriptor `uvec4` loop UBOs on Turnip | `6de3ff1` (PR #118, merge `32f8645`) |

The `pr-zomboid` fork branch (`geeksville/Machlator`, `82be4ee`) was the source of
the merged eleven-commit series; upstream `main` contains it, PR #77
(OpenGL-over-host-EGL, `1f35646`), PR #105, PR #106 and PR #118. The dev base refreshed on
2026-12-21 is upstream `main` `325bd98` (`0.5.48-dev+g325bd98`).

**Still applied on top of upstream `325bd98`** (rebased on 2026-12-21; `kShaderCacheVersion`
is bumped from upstream `72 → 73` by `optimize/0001`; the exported files apply cleanly in
this order):

| Patch | What it fixes |
| --- | --- |
| `fixes/0001-metal-honor-sRGB-CAMetalLayer-pixelFormat-on-direct-.patch` | Match `CAMetalLayer.pixelFormat` sRGB (`BGRA8Unorm_sRGB` / `RGBA8Unorm_sRGB`) by recreating the SDR swapchain in `VK_FORMAT_B8G8R8A8_SRGB` / `R8G8B8A8_SRGB` when supported (falling back to the composited copy shader with `pc.srgb = 1` if the surface only offers UNORM). Fixes severely darkened Unity games (Valheim, Len's Island, Thronefall) on 1920×1080 direct-swapchain displays (`doc/bug-reports/valheim-bug.md`). **Pushed for upstream as `geeksville/Machlator:pr-valheim` (`e1ae448`) — PR [K1rAQu/Machlator#128](https://github.com/K1rAQu/Machlator/pull/128); body in `doc/reports/pr-valheim.md`** |
| `optimize/0001-air-lower-StageArgs-slot-loads-through-one-shared-re.patch` | Lower `StageArgs` slot loads through one shared read-only array deref (NIR vectorizes adjacent texture/sampler/buffer slots into `ldg.u32 ..., 4`; preamble shrinks ~15–30%; `kShaderCacheVersion` `72 → 73`) |
| `optimize/0002-linux-detect-Turnip-via-VK_DRIVER_FILES-VK_ICD_FILEN.patch` | On a Linux system Vulkan loader (`cfg.vk_driver_lib` empty), detect Turnip via `VK_DRIVER_FILES`/`VK_ICD_FILENAMES` so Mesa's `shader_cache/driver_cache` is enabled without forcing `TU_DEBUG=sysmem` (rebased onto the `compiler_cache_tag()` code) |
| `optimize/0003-metal-sort-pass-PSOs-by-use-in-the-GPU-profile.patch` | GPU profile pass trace tracks per-PSO draws/vertices, sorts the pass description heaviest-first (so `GPU top` and `dump_heavy_shaders` name the workhorse PSOs instead of Draw 0/1) and logs a one-time `GPU pass PSOs` breakdown; validated on Len's Island Phase 2 (`doc/plans/lens-optim.md`) |

The earlier fork branches `pr-8fps`, `pr-lens-l2`, `pr-speedups` and local
`pr-presentation` remain in history. A build of `325bd98` + these 4 common patches
(`fixes/0001`, `optimize/0001`–`0003`) + 2 `patches/jvm/` patches is the current
`machlator-dev 0.5.48-dev+g325bd98` (132/132, installed on `odin3` 2026-12-21).
