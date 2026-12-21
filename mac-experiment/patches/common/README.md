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

The `pr-zomboid` fork branch (`geeksville/Machlator`, `82be4ee`) was the source of
the merged eleven-commit series; upstream `main` contains it, PR #77
(OpenGL-over-host-EGL, `1f35646`), PR #105 and PR #106. The dev base refreshed on
2026-12-21 is upstream `main` `898ebef` (`0.5.47`, `0.5.47-dev+g898ebef`).
`optimize/0004`–`0005` are also pushed as the upstream PR branch
`geeksville/Machlator:pr-lens-l2` (`19431dd` + `6de3ff1`, based on `b3499a1`; PR body in
`doc/reports/pr-lens-l2.md`).

**Still applied on top of upstream `898ebef`** (the series was rebased onto `898ebef`
on 2026-12-21, `git am -3` clean; `optimize/0002` now merges with upstream's
`turnip_options` refactor in `configure_driver`, and `0001`/`0004`/`0005` keep the
`kShaderCacheVersion` chain `70 → 71 → 72`; the exported files are a sequential series
applied in this order):

| Patch | What it fixes |
| --- | --- |
| `optimize/0001-air-lower-StageArgs-slot-loads-through-one-shared-re.patch` | Lower `StageArgs` slot loads through one shared read-only array deref (NIR vectorizes adjacent texture/sampler/buffer slots into `ldg.u32 ..., 4`; preamble shrinks ~15–30%) |
| `optimize/0002-linux-detect-Turnip-via-VK_DRIVER_FILES-VK_ICD_FILEN.patch` | On a Linux system Vulkan loader (`cfg.vk_driver_lib` empty), detect Turnip via `VK_DRIVER_FILES`/`VK_ICD_FILENAMES` so Mesa's `shader_cache/driver_cache` is enabled without forcing `TU_DEBUG=sysmem` (rebased onto the `compiler_cache_tag()` code) |
| `optimize/0003-metal-sort-pass-PSOs-by-use-in-the-GPU-profile.patch` | GPU profile pass trace tracks per-PSO draws/vertices, sorts the pass description heaviest-first (so `GPU top` and `dump_heavy_shaders` name the workhorse PSOs instead of Draw 0/1) and logs a one-time `GPU pass PSOs` breakdown; validated on Len's Island Phase 2 (`doc/plans/lens-optim.md`) |
| `optimize/0004-air-prove-nonneg-scalar-allocas-and-fold-mul-div.patch` | Track non-escaping `<=32`-bit integer allocas in `AirLowering::is_nonneg()` so MSL loop counters keep 32-bit unsigned dynamic offsets (`ldg.a.u32`, 0 64-bit carry ops, `kShaderCacheVersion` `71 → 72`), and fold `(x * C) / C -> x` for Unity HLSLcc instanced shaders (`fs:71b6` `ic=106 → 64`, `ru=6 → 5`) |
| `optimize/0005-metal-selective-uvec4-loop-UBO-on-Turnip.patch` | Enable push-descriptor `uvec4[kUboWords/4]` UBOs (`kUboSet`, cache variant bit `16384`) on Turnip selectively for `constant [[buffer(0..7)]]` slots with 16-byte-strided dynamically indexed vec4 loads inside a loop (`2× ldc.u.4`/iter into shared regs, `ecsos_SY 113 → 34`; Len's Island `23.27 → 24.86 FPS` **+6.8%**, `RP#20 −1.38 ms`, `RP#3 −0.98 ms`; Stray `35.03 FPS`, only 7.8 UBO pushes/frame, zero regression) |

The earlier fork branches `pr-8fps` (`43674df`, now upstream),
`pr-speedups` and local `pr-presentation` remain in the history. A build of
`898ebef` + these 5 `optimize/` patches + 2 `patches/jvm/` patches is the current
`machlator-dev 0.5.47-dev+g898ebef` (installed on `odin3` 2026-12-21; the patches
apply in one `git am -3` run and keep `kShaderCacheVersion` at 72 in the combined
local series).
