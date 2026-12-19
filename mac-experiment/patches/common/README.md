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
| `fixes/0014-linux-honor-GAMESCOPE_FPS_LIMIT-Steam-QAM-frame-limi.patch` | Linux counterpart of the Android launcher's `nativeSetFpsLimit()`: read gamescope's `GAMESCOPE_FPS_LIMIT` root property (Steam QAM frame limit slider; on the first Xwayland `:0` when the game runs on `:1` under `--xwayland-count 2`), follow live changes via `XCB_PROPERTY_CHANGE` and call `gfx::metal::set_fps_limit()`; `MLR_FPS_LIMIT` overrides it. Before this patch the QAM frame limit had no effect on Machlator games (Valheim ran uncapped ~76–79 FPS even with the atom at 60) |
| `fixes/0015-metal-do-not-block-the-drawable-present-worker-in-in.patch` | Mark the `-[CAMetalDrawable present]` worker's command buffer `skip_in_flight_wait` so `present_after_commit()` does not sleep in `in_flight::wait()` (~4.5 ms/frame in Valheim) or the low-latency delay on the single `mlr-drw-present` thread (that wait is meant to pace the game's render thread); also apply the runtime's `"present"` thread policy to `mlr-drw-present` |
| `fixes/0016-vk-ask-for-one-extra-swapchain-image-when-the-surfac.patch` | Ask for 4 swapchain images instead of the surface's minimum 3 when `extra_swapchain_images_ == 0` and `maxImageCount` allows it (X11/XCB under gamescope reports `3..0`): the pacer holds an acquired image until the GPU finishes its frame while the compositor holds the scanned-out one, so Unity's `CVDisplayLink` found no free image and skipped ticks. With 4 images + `0015` + `0014`, Valheim at 120 Hz uncapped reaches **86.9–87.2 FPS** overlay-hidden / **85.9–86.0 FPS** preset 4 at `~999 ms/s` GPU (vs 75–78 FPS in Stage 3); `CVDisplayLink` callback 2.7–3.1 → 0.44–0.56 ms avg, skipped ticks 123–180 → 2–6/10 s, dropped frames 7–14% → 1.6–2.9%, `in_flight` wait 4.2–6.0 → 0.0 ms; details in `doc/reports/odin3-stage3-pipeline-audit.md` §5 |

The `pr-zomboid` fork branch (`geeksville/Machlator`, `82be4ee`) was the source of
the merged eleven-commit series; upstream `main` now contains it and also
PR #77 (OpenGL-over-host-EGL, `1f35646`), so the dev base is upstream `main`.

**PR branches:** upstream `main` has since moved to `3588441` (0.5.20) and contains
`0012` (`4dd9759`) and `0013` (`6f5ad27`) via PR #105 (merge `c17d97b`), so a PR against
current upstream only needs `0014`–`0016`: **`geeksville/Machlator:pr-8fps`** is
`3588441` + `53019de` + `06547e6` + `9555967` (the rebased `0014`–`0016`; built cleanly,
131/131, `artifacts/build/machlator-9555967`). The earlier fork branch `pr-speedups`
(`4dd9759`, `6f5ad27` on `d5088dd`) and local `pr-presentation` (`39fdad3`, `6c4875f`,
`5ae59a9` on `pr-speedups`) remain in the history; `patches/common/fixes/` (0012–0016)
still applies cleanly to the pinned dev base `d5088dd` for local builds (7 patches with
`patches/jvm/`).
