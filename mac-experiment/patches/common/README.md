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

**Still applied on top of upstream `main` (not yet upstream as of `d5088dd`, 0.4.74):**

| Patch | What it fixes |
| --- | --- |
| `fixes/0012-linux-host-report-the-real-X11-display-refresh-rate-to.patch` | Query XRandR's current display refresh rate via `dlopen` of `libX11.so.6`/`libXrandr.so.2` (honoring `MLR_REFRESH_HZ` override, 60 Hz fallback) and pass it to `frameworks::set_screen_rate()` on Linux so `NSScreen`/`CGDisplayMode`/`CVDisplayLink` see 120 Hz on the Odin 3 instead of staying stuck at 60 Hz |
| `fixes/0013-metal-dispatch-addScheduledHandler-blocks-on-submit-.patch` | Mark command buffers Scheduled on `vkQueueSubmit` in `enqueue_completion()` and run `addScheduledHandler:` blocks on a dedicated `mlr-mtl-sched` thread instead of behind earlier frames' `vkWaitForFences()` on `mlr-mtl-done`; fixes Unity 6's `CVDisplayLink` blit → `addScheduledHandler:^{ [drawable present]; }` starving the 3-image swapchain at 100% GPU load (Valheim 120 Hz: ~50 → ~76.6 FPS shown, +53%) |

The `pr-zomboid` fork branch (`geeksville/Machlator`, `82be4ee`) was the source of
the merged eleven-commit series; upstream `main` now contains it and also
PR #77 (OpenGL-over-host-EGL, `1f35646`), so the dev base is upstream `main`.

**PR branch for `0012`–`0013`:** `pr-speedups` on `geeksville/Machlator`, based on
upstream `main` `d5088dd`, with the two remaining patches as one commit each
(`4dd9759`, `6f5ad27`). `patches/common/fixes/` still applies cleanly on `upstream-main`
(`d5088dd`) for local builds.
