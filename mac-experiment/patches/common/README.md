# patches/common — general Darwin & Foundation fixes for Machlator

Standalone, game-agnostic fixes on top of upstream Machlator `main` (the dev base is currently
`8c5a585`, 0.4.74), applied by `tools/build-machlator.sh` — the only series left there now that the
NMS work is upstream (see `patches/nms/README.md`). Every patch here is independent of any specific
game and ready to be sent to `K1rAQu/Machlator`; as of `8c5a585` none of them is upstream yet — the
`___clear_cache` symbol registration and the `CFString` encoding handling, for instance, are still
missing there.

**PR branch.** The whole series is the fork branch **`pr-zomboid`** on `geeksville/Machlator`, based
on upstream `main` (`6fd0014`) so the PR's diff is only these eleven commits and the branch merges
straight into `main` with **no conflicts**. Ask the maintainer to merge **PR #77**
(`virtudude:opengl-main`, `98fd307`, "graphics: OpenGL games draw through the host's GL") **first** —
that is a functional dependency (Project Zomboid draws through the OpenGL framework #77 adds), not a
git one: an earlier `pr-zomboid` was based on #77's head and then carried #77 into the PR, which
conflicts with `main`'s Steam-Cloud work in `runtime/game/game_runner.cpp` (the same conflict #77
itself has when it merges into today's `main`: `steam_cloud.hpp` vs `gl_api.hpp` includes). Verified:
every patch `git am`s cleanly onto both `98fd307` and `6fd0014`; the series merges **without
conflicts** into today's `main` and into `main` with #77 merged in; and it builds (`120/120`, `122/122`
with #77). Upstream PR #78 (already merged) added its own `_CFBundleCopyResourcesDirectoryURL`, so
`0009`'s copy is a harmless duplicate registration once both are in `main`.

| Patch | What it fixes |
| --- | --- |
| `fixes/0001-darwin-implement-dladdr-from-the-guest-image-range-t.patch` | Implement `darwin_dladdr()` from `DyldRuntime::find_image_for_address()` (with host `dladdr()` fallback) instead of returning 0, so self-locating dylibs/plugins/launchers get a real `dli_fname` and `dli_fbase` |
| `fixes/0002-darwin-register-___clear_cache-alongside-sys_icache_.patch` | Register `___clear_cache(begin, end)` (the compiler-rt/libSystem builtin clang lowers `__builtin___clear_cache` to) next to `_sys_icache_invalidate`, so guest JITs calling it flush the arm64 icache |
| `fixes/0003-darwin-track-non-RWX-MAP_JIT-reservations-so-JIT-fau.patch` | Record non-RWX `MAP_JIT` reservations (e.g. `PROT_NONE` code-cache reserves later committed via `mprotect(..., RWX)`) in `g_jit_regions` so `darwin_mprotect()` recognizes them as `MAP_JIT` and `guest_fault_dispatch()` forwards faults in committed JIT code to the guest's `SA_SIGINFO` handler (marking only committed ranges `rwx_active` so W^X toggle mode never unguards `PROT_NONE` pages) |
| `fixes/0004-frameworks-implement-CFStringCreateMutable-CFStringA.patch` | Implement `CFStringCreateMutable`, `CFStringAppendCString` (including Latin-1→UTF-8 conversion), and `CFStringNormalize` on top of Machlator's existing `NSMutableString`/`CFStringObj` backing |
| `fixes/0005-frameworks-honour-requested-encoding-in-CFStringGetC.patch` | Honour the requested `CFStringEncoding` in `CFStringGetCStringPtr` (returning `NULL` when not stored in that encoding, per `CFString.h`) and `CFStringGetCString` (encoding UTF-16LE/BE and Latin-1 accurately instead of returning raw UTF-8 bytes) |
| `fixes/0006-foundation-parse-top-level-string-array-values-in-Co.patch` | Parse top-level `<key>/<array><string>…</string></array>` entries in `Contents/Info.plist` and expose them as retaining `CFArray`s in both `objectForInfoDictionaryKey:`/`CFBundleGetValueForInfoDictionaryKey` and `infoDictionary` |
| `fixes/0007-frameworks-implement-NSBlockOperation.patch` | Register `NSBlockOperation` (`+blockOperationWithBlock:`, `-start`, `-main`, `-cancel`, `-isFinished`, `-isExecuting`, `-isCancelled`) with block copy + destructor cleanup |
| `fixes/0008-objc-implement-the-objc-runtime.h-reflection-API-ove.patch` | Implement the `objc/runtime.h` reflection API over Machlator's real `g_classes`, `g_selectors`, `g_objc_mtx`, and `g_assoc_objects` (keeping all existing `rt_*` functions untouched), unblocking LWJGL's `ObjCRuntime$Functions` static initializer |
| `fixes/0009-frameworks-system-framework-CFBundles-OpenGL-Cocoa-H.patch` | Back `/System/Library/[Private]Frameworks/*` in `CFBundleCreate` and `com.apple.*` in `CFBundleGetBundleWithIdentifier` with runtime shims (so GLFW/LWJGL can resolve `OpenGL.framework` and `HIToolbox`), implement `CFBundleCopyResourcesDirectoryURL` and `NSSelectorFromString`, and add the Carbon TIS and CoreGraphics display symbols GLFW checks at init |
| `fixes/0010-iokit_hid-set-virtual-Xbox-360-VersionNumber-to-0-so.patch` | Set the virtual Xbox 360 HID device's `VersionNumber` to `0` (`030000005e0400008e02000000000000`) instead of `0x0114` (Linux-only xpad GUID) so GLFW/SDL recognize it as an Xbox 360 gamepad, and expose a standard HID Hat Switch (`0x01/0x39`) mirroring the D-pad bits so `glfwGetJoystickHats()` (used by Project Zomboid for D-pad navigation) works too |
| `fixes/0011-darwin-export-mach_task_self-function-alongside-mach.patch` | Export the `_mach_task_self()` function wrapper next to `_mach_task_self_` so FFI/JNA callers (`dlsym("mach_task_self")`) succeed |
| `fixes/0012-linux-host-report-the-real-X11-display-refresh-rate-to.patch` | Query XRandR's current display refresh rate via `dlopen` of `libX11.so.6`/`libXrandr.so.2` (honoring `MLR_REFRESH_HZ` override, 60 Hz fallback) and pass it to `frameworks::set_screen_rate()` on Linux so `NSScreen`/`CGDisplayMode`/`CVDisplayLink` see 120 Hz on the Odin 3 instead of staying stuck at 60 Hz |
| `fixes/0013-metal-dispatch-addScheduledHandler-blocks-on-submit-.patch` | Mark command buffers Scheduled on `vkQueueSubmit` in `enqueue_completion()` and run `addScheduledHandler:` blocks on a dedicated `mlr-mtl-sched` thread instead of behind earlier frames' `vkWaitForFences()` on `mlr-mtl-done`; fixes Unity 6's `CVDisplayLink` blit → `addScheduledHandler:^{ [drawable present]; }` starving the 3-image swapchain at 100% GPU load (Valheim 120 Hz: ~50 → ~76.6 FPS shown, +53%) |
