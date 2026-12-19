# Implementation Plan: Machlator Linux Presentation, Swapchain Pacing & Gamescope FPS Limit Fixes

**Date:** 2026-12-19
**Author / Evidence Source:** Stage 3 Odin 3 Valheim (`892970`) full-pipeline audit (`doc/reports/odin3-stage3-pipeline-audit.md`, raw data in `artifacts/mangohud-overhead/stage3-valheim/`)
**Target Repo / Submodule:** `mac-experiment/machlator` (upstream `K1rAQu/Machlator`, base branch `upstream-main` at `d5088dd` + existing `patches/common/fixes/0012` & `0013` / fork branch `geeksville/Machlator:pr-speedups`)
**Target Build / Deploy Workflow:** `mac-experiment/tools/build-machlator.sh --install` (builds in `machlator-linux-cross:3` Docker image and deploys to `armada@odin3` as `machlator-dev`; follow `.clinerules/skills/mac-on-arm-linux/SKILL.md` for patch hygiene and incremental builds)

---

## 0. Context & Measured Problem Statement

On AYN Odin 3 (Adreno 830 / Turnip, 120 Hz panel under `terra-gamescope 3.17`, Armada OS `20261218.f5af3ab`), patches `0012` (XRandR 120 Hz) and `0013` (dispatch `addScheduledHandler:` on submit via `mlr-mtl-sched`) lifted Valheim (Unity 6000.0.85, Metal → Vulkan) from `50.1 → 78.4 FPS`.

Stage 3 instrumentation (`context/machlator_run.log` + 16 cases at 100% GPU saturation) exposed **two remaining Machlator-side defects**:

1. **Defect A — ~10–14% of GPU-rendered frames are still discarded (`88.6 began/s` → `78.4 shown/s` even with `mangoapp` `SIGSTOP`ped):**
   - `Frame timer 10.0s`: Unity's `TimerTick` starts **88.6 frames/s** (`11.28 ms` of GPU work per rendered frame at 1100 MHz).
   - `Present 10.0s`: only **78.4 frames/s** reach `vkQueuePresentKHR` (`~10.2 rendered frames/s` overwritten/discarded before display).
   - `CVDisplayLink 10.0s`: `callback 3.08 ms avg / 18–25 ms max`, **`145–170 skipped ticks / 10 s`** (at 120 Hz, `8.33 ms` period).
   - `Present 10.0s`: `wait for the GPU (from commit) avg 16.0 ms`, `the game waited for the frame before (in_flight::wait) avg 4.4–5.0 ms`.
   - **Why it happens (verified in code):**
     1. **`mlr-drw-present` serializes `in_flight::wait()` inside `[drawable present]`:** Unity's `CVDisplayLink` blits its offscreen frame into a `CAMetalDrawable` and calls `[drawable present]` from that blit command buffer's `addScheduledHandler:` (`mlr-mtl-sched`). `drawable_present_worker::run()` (`runtime/graphics/metal/metal_runtime_setup_register.inl:19-43`) runs on a **single** thread (`mlr-drw-present`) and executes `cb_present_drawable(cb, nullptr, d); cb_commit(cb, nullptr);`. Inside `cb_commit()` → `present_after_commit()` (`metal_runtime_submit_commit.inl:1155-1175`), the plain-present path calls `in_flight::wait(prev)` (`~4.5 ms` avg!) **synchronously on `mlr-drw-present`**. While `mlr-drw-present` sleeps in `in_flight::wait()`, it cannot drain the next drawable from `g_queue`, delaying `fg_pacer::enqueue()` and `vkQueuePresentKHR`, which delays swapchain image release back to `CVDisplayLink`! Note also `in_flight::wait()` was meant to throttle *the game's rendering thread* (keeping the CPU ≤1 frame ahead of the GPU) — blocking `mlr-drw-present` does *not* throttle Unity's `MainValheimThre` or `UnityGfxDeviceW` at all!
     2. **Only 3 swapchain images (`minImageCount = 3`, `extra_swapchain_images_ = 0`) with `mlr-fg-pacer` holding an image until GPU done (`~16 ms`):** In `vk_context.cpp:1562`, `img_cnt = std::max(caps.minImageCount, 2u) + extra_swapchain_images_`. On XCB/gamescope, `caps.minImageCount` is `3` (and `caps.maxImageCount` is `0` / ≥4). At 100% GPU load:
        - Image 1: currently scanned out / held by `gamescope` until the next vblank + commit;
        - Image 2: queued in `mlr-fg-pacer` waiting `~16 ms` in `game_fg_pacing::wait_gpu()` before calling `vkQueuePresentKHR`;
        - Image 3: held by the next `CVDisplayLink` blit or queued in `mlr-drw-present`.
        With zero spare image, `acquire_drawable_image()` (`metal_runtime_present_drawable.inl:242`) gets `VK_NOT_READY` and polls in `500 µs` sleeps inside `CVDisplayLink`, stalling the callback (`3.0 ms` avg, `18–25 ms` max) and causing `145–170` skipped ticks/10 s.
     3. **No GPU backpressure on Unity's decoupled `TimerTick` (`NSTimer`):** `frameworks_core.cpp:248-315` runs `TimerTick` on a fixed `8.333 ms` grid (`120 Hz`) regardless of GPU queue depth. Even when the GPU takes `11.3 ms/frame` (max sustainable `~88.5 FPS` if 0% dropped, or `~80–85 FPS` with present cadence), `TimerTick` fires faster than the GPU finishes, so `UnityGfxDeviceW` queues extra frames that overwrite the offscreen backbuffer before `CVDisplayLink` acquires a drawable and blits it.

2. **Defect B — Linux `GAMESCOPE_FPS_LIMIT` (Steam QAM Frame Limit slider) has zero effect on Machlator games:**
   - In Stage 3 cases `B0–B4`, `GAMESCOPE_FPS_LIMIT=60` was set on the X11 root window (confirmed via `xprop -root`: `GAMESCOPE_FPS_LIMIT = 60`, `GAMESCOPE_LIMITER_FEEDBACK = 1`, `/tmp/gamescope-limiter.* = 1`), yet Valheim still ran uncapped at `75.6–78.8 FPS`.
   - Machlator *already* implements a Unity-aware FPS cap: `gfx::metal::set_fps_limit(uint32_t fps)` (`metal_runtime.cpp:693`), which inside `pace_next_drawable()` (`metal_runtime_present_drawable.inl:168`) detects `on_display_link_thread()` and calls `frameworks::hold_frame_timer(game_period)` (`frameworks_core.cpp:7400`) — throttling Unity's `TimerTick` directly so Unity stops wasting GPU power on hidden frames!
   - Android calls `set_fps_limit()` from JNI (`nativeSetFpsLimit`), **but `linux/host/` never reads `GAMESCOPE_FPS_LIMIT` (or an env override like `MLR_FPS_LIMIT`) and never watches root-window property changes while the game runs**.
   - Additionally, `HostWindow::refresh_hz_` is only queried once at startup (`0012`); if the user changes the Gamescope refresh-rate slider (60 ↔ 120 Hz) via `GAMESCOPE_DYNAMIC_REFRESH` / XRandR mid-game, `frameworks::set_screen_rate()` is not updated (optional bonus if clean).


---

## 1. Deliverables (Patch Series Structure)

Implement as clean, single-purpose, upstream-ready patches on top of `patches/common/fixes/0012` + `0013` (on submodule branch `upstream-main` `d5088dd` — or appended to `pr-speedups`), exported via `git format-patch` into `mac-experiment/patches/common/fixes/` as:

1. **`0014-linux-host-honor-GAMESCOPE_FPS_LIMIT-and-MLR_FPS_LIMIT.patch`** (lowest risk, immediate user-facing bug fix, also enables clean capped vs. uncapped testing)
2. **`0015-metal-do-not-block-mlr-drw-present-in-in_flight-wait.patch`** (removes the spurious ~4.5 ms serialization inside `[CAMetalDrawable present]`)
3. **`0016-metal-prevent-swapchain-starvation-for-async-drawable-present.patch`** (4th swapchain image when `[drawable present]` / pacer is active, or direct-present fast-path — choose empirically per §2.2–2.3 below)
4. **`0017-metal-backpressure-frame-timer-when-gpu-saturated.patch`** *(only if needed after 0015 + 0016 — measure `began/s` vs `shown/s` first!)*

> **Engineering rule:** Test **each patch individually** on `odin3` against Valheim (and ideally one non-Unity title like No Man's Sky) before moving to the next, recording `Frame timer 10.0s`, `CVDisplayLink 10.0s`, `Present 10.0s`, `drm-engine-gpu`, and exact `logFPS` after each step. Do not ship speculative complexity if `0015 + 0016` already brings dropped frames down to ~0–1%.

---

## 2. Detailed Technical Design per Fix

### Fix 1 (`0014`): Linux host — honor `GAMESCOPE_FPS_LIMIT` (live) and `MLR_FPS_LIMIT`

**Why:** SteamOS / Armada Game Mode's Quick Access Menu (QAM) Frame Limit slider sets the X11 root-window `CARDINAL` property `GAMESCOPE_FPS_LIMIT` (0 = uncapped, >0 = target FPS, e.g., 30, 40, 60, 90, 120). On Odin 3, Valheim ignores it because `linux/host/` never calls `gfx::metal::set_fps_limit()`. Calling `set_fps_limit(fps)` engages Machlator's existing `pace_next_drawable()` + `frameworks::hold_frame_timer()` mechanism, throttling Unity's `TimerTick` so neither CPU nor GPU wastes power on frames that will be dropped.

**Files to touch:** `linux/host/host_input.hpp`, `linux/host/host_input.cpp`, `linux/host/host_main.cpp`.

**Pre-flight check on `odin3` (MANDATORY before coding):**
Under Gamescope with `--xwayland-count 2`, Steam QAM writes `GAMESCOPE_FPS_LIMIT` on Xwayland `:0` (`DISPLAY=:0`), whereas the game runs on Xwayland `:1` (`DISPLAY=:1`). Verify which display(s) carry the atom:
```bash
ssh armada@odin3 'DISPLAY=:0 xprop -root GAMESCOPE_FPS_LIMIT; DISPLAY=:1 xprop -root GAMESCOPE_FPS_LIMIT'
```
- If `:1` mirrors `GAMESCOPE_FPS_LIMIT`, watching `screen->root` on Machlator's own `xcb_connection_t*` works directly.
- If `:1` does **not** mirror `GAMESCOPE_FPS_LIMIT` (only `:0` has it), open a lightweight second `xcb_connect(":0", ...)` watcher (or poll/event loop on `:0` when `DISPLAY != ":0"` and `GAMESCOPE_WAYLAND_DISPLAY` is set) so live QAM changes still reach `set_fps_limit()`.

**Implementation steps:**
1. **Read initial limit (`HostWindow::open()`):**
   - Check env `MLR_FPS_LIMIT` first (unsigned integer: `0` = off, `5..240` = explicit override; if set and valid, set `fps_limit_locked_ = true` so root-atom changes do not clobber an explicit user override).
   - Otherwise read `GAMESCOPE_FPS_LIMIT` (`CARDINAL`, 32-bit) via a helper `read_root_cardinal(xcb_connection_t*, xcb_window_t root, xcb_atom_t atom, uint32_t& out)` (same pattern as `gamescope_edid_path()` in `linux/host/host_main.cpp:143-163`).
   - Store `fps_limit_`, `root_window_`, `fps_limit_atom_`, and `fps_limit_cb_` (`std::function<void(uint32_t)>` or function pointer `void (*)(uint32_t)`).
2. **Watch live changes (`HostWindow::input_loop()`):**
   - When `!fps_limit_locked_`, intern `GAMESCOPE_FPS_LIMIT` (`only_if_exists = 0`) and subscribe to `XCB_EVENT_MASK_PROPERTY_CHANGE` on `root_window_` via `xcb_change_window_attributes()`. (In X11, event masks are per-client, so subscribing on `screen->root` affects only Machlator's connection.)
   - Handle `XCB_PROPERTY_NOTIFY`: if `p->window == root_window_ && p->atom == fps_limit_atom_`, read the new `CARDINAL` (`0` if `XCB_PROPERTY_DELETE`), update `fps_limit_`, and invoke `fps_limit_cb_(lim)`.
3. **Wire into `linux/host/host_main.cpp`:**
   - Include `"graphics/metal/metal_api.hpp"`.
   - Call `machlator::gfx::metal::set_fps_limit(window.fps_limit())` before `runner.run(cfg)` (`g_fps_limit` is a `std::atomic<uint32_t>` in `metal_runtime.cpp:693`, safe before `register_metal_framework()`).
   - Register `window.set_fps_limit_callback(&machlator::gfx::metal::set_fps_limit)` before `window.start_input_thread()`.
   - Log once to stderr: `machlator: FPS limit %u (%s)` (or `off`).
4. **Verify interaction with `pace_next_drawable()` (`metal_runtime_present_drawable.inl:164-194`):**
   - Confirm `60 → 0` calls `frameworks::hold_frame_timer(0)` at line 168 *before* early-returning at line 170 (it already does — double-check it stays that way).
   - Live test on `odin3`: toggle `GAMESCOPE_FPS_LIMIT` `60 → 40 → 0 → 60` while Valheim is running; verify within ≤1 s that at `60` FPS: `logFPS ≈ 60.0`, `began/s ≈ 60.0` (0% wasted GPU frames), and `vGPU` drops from `1000 ms/s` to `~680 ms/s`.


---

### Fix 2 (`0015`): Do not block `mlr-drw-present` in `in_flight::wait()` / `low_latency`

**Why:**
Look at `drawable_present_worker::run()` (`runtime/graphics/metal/metal_runtime_setup_register.inl:19-43`):
```cpp
auto* cb = static_cast<MlrMTLCommandBuffer*>(queue_command_buffer(queue, nullptr));
if (cb) {
    cb_present_drawable(cb, nullptr, d);
    cb_commit(cb, nullptr);
}
```
And look at `present_after_commit()` (`runtime/graphics/metal/metal_runtime_submit_commit.inl:1155-1175`):
```cpp
} else if (pp.gen_count == 0 && pp.gen_planned == 0) {
    fg_pacer::Item it{pp.image_index, pp.swap_gen, pp.wait_sem, pp.submit_seq, commit_ns};
    it.plain = true;
    it.gate = pp.gate;
    fg_pacer::enqueue(it);
    ...
    const uint64_t prev = in_flight::push(pp.submit_seq, 1);
    const int64_t gpu_wait = in_flight::wait(prev);
    plain_present_stats::note_wait(gpu_wait);
    ...
    const int64_t delay = low_latency::frame_start_delay(prev);
    if (delay > 0) std::this_thread::sleep_for(...);
}
```
Two bugs happen when `cb_commit()` is called by `mlr-drw-present` (for `-[CAMetalDrawable present]`):
1. `in_flight::wait(prev)` (`~4.5 ms` avg in Valheim) and `low_latency` sleep were designed to throttle the **game's rendering/committing thread** so the CPU does not queue >1 frame ahead of the GPU. Blocking `mlr-drw-present` does **not** throttle Unity's `MainValheimThre` or `UnityGfxDeviceW` at all.
2. Instead, blocking `mlr-drw-present` stalls draining `drawable_present_worker::g_queue`, delaying `cb_commit()` and `fg_pacer::enqueue(it)` for the next drawable. Meanwhile `mlr-fg-pacer` is *already* serializing presents in order and waiting for `it.submit_seq` on the GPU before calling `vkQueuePresentKHR`.
3. `mlr-drw-present` also omits `machlator::darwin::apply_runtime_thread_policy("present")` (unlike `mlr-fg-pacer` and `mlr-mtl-sched`).

**Files to touch:**
- `runtime/graphics/metal/metal_runtime_setup_register.inl`
- `runtime/graphics/metal/metal_runtime_submit_commit.inl` (plus `MlrMTLCommandBuffer` definition in `metal_runtime.cpp`)

**Implementation steps:**
1. Add `bool skip_in_flight_wait = false;` on `MlrMTLCommandBuffer` and copy it into `PendingPresent::skip_in_flight_wait` inside `cb_commit_now()`.
2. In `drawable_present_worker::run()`:
   - Call `machlator::darwin::apply_runtime_thread_policy("present");` right after `pthread_setname_np`.
   - Set `cb->skip_in_flight_wait = true;` before `cb_commit(cb, nullptr);`.
3. In `present_after_commit()` (`metal_runtime_submit_commit.inl:1155-1175`):
   - Always call `in_flight::push(pp.submit_seq, 1)` so `in_flight`'s recent-submission history stays accurate, **but** skip `in_flight::wait(prev)` and `low_latency::frame_start_delay(prev)` when `pp.skip_in_flight_wait` is true.
   - Check the other two branches (`game_fg` at line 1148 and `own_fg` at line 1200) carefully before touching them: leave FG pacing invariants intact unless `[drawable present]` + FG is tested.
4. **Safety / regression check:**
   - UE4's `FMetalViewport::Present` calls `[drawable present]` from a completed handler where GPU work is already done, so `in_flight::wait` was already a no-op there.
   - Non-`[drawable present]` games (No Man's Sky, Thronefall, etc. using `-[MTLCommandBuffer presentDrawable:]`) have `skip_in_flight_wait == false` → zero behavior change.
5. **Measure on `odin3` (Valheim, uncapped `GAMESCOPE_FPS_LIMIT=0`, `mangoapp` off):**
   - Record before vs. after `0015`: `logFPS`, `began/s`, drop %, `CVDisplayLink 10.0s` avg/max/skipped, `Present 10.0s` wait-for-GPU & `in_flight` wait.


---

### Fix 3 (`0016`): Eliminate swapchain starvation between `CVDisplayLink`, `mlr-fg-pacer`, and Gamescope

**Why:**
Even after `0015`, trace the lifetime of the **3 swapchain images** (`caps.minImageCount = 3`, `extra_swapchain_images_ = 0` in `vk_context.cpp:1562`) under `FIFO` on Gamescope/XCB at 100% GPU load (`~11.3 ms/frame` GPU, `8.33 ms` vblank):
- **Image A:** Currently scanned out / queued in Gamescope waiting for the next DRM atomic commit + vblank (and held up to 1 extra vblank when `mangoapp` steals a commit).
- **Image B:** Waiting inside `mlr-fg-pacer` (`metal_runtime_submit_commit.inl:1034`, `game_fg_pacing::wait_gpu(it.submit_seq, ...)`, ~16 ms from commit) *before* `vkQueuePresentKHR` is even called.
- **Image C:** Acquired by `CVDisplayLink`, blitted on the GPU, handed to `mlr-mtl-sched` → `mlr-drw-present` → `mlr-fg-pacer`.

Because Machlator's `mlr-fg-pacer` deliberately holds an acquired image until the GPU finishes rendering it (so `vkQueuePresentKHR` never blocks holding `g_vk->queue_mutex()`), **an extra image is held inside Machlator compared to a standard Vulkan client that passes `render_done_sem` straight to `vkQueuePresentKHR`**. With only 3 total images, whenever Image A is held for an extra vblank or GPU work takes >8.33 ms, Image C cannot be acquired without stalling `CVDisplayLink` in `acquire_drawable_image()`'s poll loop.

**Two concrete options to evaluate (Option 3A is simpler and cleaner; Option 3B is worth checking only if 3A increases latency undesirably):**

#### Option 3A (Primary): Request 1 extra swapchain image when `minImageCount < 4` (or on `-[CAMetalDrawable present]`)
- **Where:** `runtime/graphics/vulkan/vk_context.cpp:1560-1564` and `vk_context.hpp:need_extra_swapchain_images(uint32_t)` (which already exists and triggers a clean rebuild via `apply_surface_changes()`).
- **How:**
  - First verify `caps.minImageCount` and `caps.maxImageCount` on `odin3` (log them in `create_swapchain()`). On Turnip + XCB/`gamescope_wsi`, `minImageCount` is typically `3` and `maxImageCount` is `0` (unlimited) or `≥6`.
  - Test calling `g_vk->need_extra_swapchain_images(1)` (giving `img_cnt = 4` instead of `3`) either:
    - Dynamically on the first `-[CAMetalDrawable present]` (inside `drawable_present_worker::enqueue()` — triggers one clean swapchain rebuild at frame #1 via `take_rotation_stale()`), **OR**
    - Generally whenever `img_cnt < 4` and `(caps.maxImageCount == 0 || caps.maxImageCount >= 4)` (4 images = +8 MB VRAM at 1920×1080 BGRA8; non-Unity games remain capped at 1 frame in flight by `in_flight::wait(prev)`, so latency does not inflate for them).
  - **Audit fixed-size swapchain arrays:** Check `metal_runtime_present_layer.inl:360` (`s_tex[image_index % kSlots]`) and grep all occurrences of `kSlots` / `swapchain_images_` across `metal_runtime*.inl` and `vk_context.cpp` to confirm 4+ images have no fixed-3 assumption.
  - **Audit `acquire_drawable_image()` polling:** Inspect `acquire_drawable_image()` in `metal_runtime_present_drawable.inl` (check sleep interval on `VK_NOT_READY`; if it sleeps `500 µs` or `1 ms`, consider signaling a `condition_variable` from `present_image_now()` right after `vkQueuePresentKHR` so `CVDisplayLink` wakes immediately when an image returns).

#### Option 3B (Fallback / Caution): Pass `wait_sem` directly to `vkQueuePresentKHR`
- Read `metal_runtime_submit_commit.inl:1050,1156` carefully: upstream chose `wait_gpu` on `mlr-fg-pacer` so `vkQueuePresentKHR` never stalls while holding `g_swapchain_op_mtx` / `queue_mutex()` on Android Adreno/SurfaceFlinger. **Prefer Option 3A first**; only consider 3B if Option 3A does not resolve `CVDisplayLink` acquire stalls.

**Measure on `odin3` after `0016` (Valheim, uncapped `GAMESCOPE_FPS_LIMIT=0`, `mangoapp` off and `preset=4`):**
- Record `logFPS`, `began/s`, drop %, `CVDisplayLink 10.0s` avg/max/skipped ticks, `Present 10.0s`, and `A0-off` vs `A4-p4` delta.
- **Decision gate:** If dropped frames `(began - shown) / began` is now `≤ 2%` (i.e. `logFPS` climbs from `78.4` to `~86–88 FPS`, matching `began/s`), **STOP — do not implement Fix 4 (`0017`)!** Only proceed to Fix 4 if `began/s` is *still* running significantly faster than `shown/s` (`>4%` dropped).


---

### Fix 4 (`0017`, Conditional): Soft GPU backpressure on Unity's `TimerTick` when GPU queue backs up

*(Implement **ONLY** if the Decision Gate after Fix 3 still shows `>4%` dropped frames `(began - shown) / began`.)*

**Why:**
Unity's `MainValheimThre` renders frames driven by `NSTimer` (`-[PlayerAppDelegate TimerTick]`, `frameworks_core.cpp:248-329`), while `CVDisplayLink` blits the latest completed backbuffer into a `CAMetalDrawable`. When the GPU is saturated (`11.3 ms/frame`) and the panel is `120 Hz` (`8.33 ms/tick`), `TimerTick` fires on an `8.33 ms` grid unless held back. If `TimerTick` queues 2+ unpresented frames ahead of `CVDisplayLink`, Unity overwrites an offscreen render target before `CVDisplayLink` copies it — wasting 100% of that frame's GPU work AND adding 1 frame of input latency.

**Design (clean, decoupled, engine-agnostic via existing `frameworks_core` seam):**
- `frameworks_core.cpp` already owns the frame-timer firing point (`tick_run_loop_timers()`, lines 302–329, where `t->frames == true`) and already has `hold_frame_timer(int64_t period_ns)` (`frameworks_core.hpp:34`).
- In `metal_runtime`, track `g_last_present_submit_seq` and `g_completed_seq` (both already exist in `metal_runtime_submit_commit.inl` / `metal_runtime_submit_completion.inl`) — or expose a small callback/atomic in `frameworks_core`:
  - Option 4A: When `t->frames` is about to fire in `tick_run_loop_timers()` and the GPU still has `>= 2` uncompleted heavy frame submissions ahead of `g_completed_seq`, defer `TimerTick` briefly (e.g., until `in_flight_frames <= 1`, capped at `16 ms` so loading screens/stalls never deadlock).
  - Option 4B: If `began/s > shown/s` by a steady margin, apply a gentle adaptive `min_period_ns` when `g_fps_limit == 0`, resetting immediately when GPU utilization drops below ~95%.
- **Critical guardrails:**
  - Never starve the GPU: `drm-engine-gpu` on Valheim must stay **`≥990 ms/s`** (keep at least 1 frame queued ahead of the GPU at all times so Adreno 830 never idles between frames).
  - Never trigger when `g_fps_limit > 0` (Fix 1's explicit cap already holds `TimerTick`).
  - Verify smooth camera pan / frame-time pacing (no oscillation between 60 and 120 Hz intervals).


---

## 3. Build, Deploy, Test & Verification Protocol

### 3.1 Build & Deploy Workflow
Follow `.clinerules/skills/mac-on-arm-linux/SKILL.md`:
1. Work in `mac-experiment/machlator` on a clean branch based on `upstream-main` (`d5088dd`) with `patches/common/fixes/0012` + `0013` applied (or on `pr-speedups` `6f5ad27`).
2. **Build & deploy to `odin3` as `machlator-dev`:**
   ```bash
   cd /var/home/kevinh/development/games/nativizer/mac-experiment
   ./tools/build-machlator.sh --install
   ```
   `tools/build-machlator.sh` applies every `patches/common/fixes/*.patch` and `patches/jvm/fixes/*.patch` onto `upstream-main`, builds inside `machlator-linux-cross:3`, and installs the binary to `armada@odin3` (`machlator-dev` compat tool). For fast iteration you can also rebuild incrementally in `mac-experiment/artifacts/build/src` before exporting patches.
3. Keep `mac-experiment/machlator` clean (`git checkout upstream-main` after exporting patches via `git format-patch`) and store patches under `mac-experiment/patches/common/fixes/` with author `Kevin Hester <kevinh@geeksville.com>`.

### 3.2 On-Device Verification Matrix (`armada@odin3`)

Launch Valheim (`892970`) via Steam Game Mode using `machlator-dev` into a static GPU-saturated scene (`1100 MHz`, 100% GPU). Run these checks after **each** patch:

1. **Fix 1 (`0014`) — Steam QAM `GAMESCOPE_FPS_LIMIT` live control:**
   - Start with `GAMESCOPE_FPS_LIMIT=60` (`MLR_FPS_LIMIT` unset). Verify in `machlator_run.log`:
     - `machlator: FPS limit 60 (GAMESCOPE_FPS_LIMIT)`
     - `Frame rate limit: the game starts its frames from a timer of its run loop...`
     - `Frame timer 10.0s`: ~`600` frames begun / 10 s (`60.0/s`)
     - `Present 10.0s`: ~`600` shown / 10 s (`60.0 FPS`)
     - `drm-engine-gpu`: drops from `1000 ms/s` to `~680 ms/s` (Unity stops wasting GPU frames).
   - Live toggle while running (`DISPLAY=:0 xprop -root -f GAMESCOPE_FPS_LIMIT 32c -set GAMESCOPE_FPS_LIMIT <N>`):
     - `60 → 40`: stabilizes at `~40.0 FPS`, `began/s ≈ 40.0`, `vGPU ≈ 450 ms/s` within 1 s.
     - `40 → 0`: immediately unlocks to full GPU-bound FPS (`vGPU ≈ 1000 ms/s`).
     - `0 → 60`: cleanly re-engages `60.0 FPS`.
   - Test `MLR_FPS_LIMIT=45`: stays locked at `45 FPS` even when `GAMESCOPE_FPS_LIMIT` changes.

2. **Fix 2 (`0015`) + Fix 3 (`0016`) + (optional) Fix 4 (`0017`) — Uncapped 120 Hz throughput & overlay sensitivity:**
   - Run a focused benchmark with `tools/scratch/overlay_stage3_collect.py` (or `tools/scratch/overlay_bench.py`) at `GAMESCOPE_FPS_LIMIT=0`:
     - `A0-off` (overlay hidden), `A4-p4` (preset 4 visible), `A5-sigstop` (`mangoapp` `SIGSTOP`ped).
   - **Success targets (vs. Stage 3 baseline `78.41 FPS` off / `75.66 FPS` p4 / `88.6 began/s` / `11.5%` dropped):**
     - `(began - shown) / began` drops from **`~10–14%` → `≤ 2%`**.
     - `logFPS` (uncapped, `A0-off` / `A5-sigstop`) rises from **`78.4 FPS` → `~85–88 FPS`** (`+7` to `+10 FPS`, `+9–13%`) at the same `1000 ms/s` GPU load and power.
     - `CVDisplayLink 10.0s` callback avg drops from `3.0 ms` → **`< 0.5 ms`**, skipped ticks from `145–170 / 10 s` → **`~0–10 / 10 s`**.
     - `A4-p4` vs `A0-off` FPS drop shrinks (4th swapchain image cushions Gamescope's extra `mangoapp` commits).

3. **Non-Unity Regression Test:**
   - Boot a non-Unity Metal game (e.g. **No Man's Sky** `275850`, which uses `presentDrawable:` directly) with `machlator-dev`:
     - Verify boot, steady FPS, `GAMESCOPE_FPS_LIMIT=60/40/0` live switching, and zero crash/visual glitch.

4. **Hygiene & Upstream Packaging:**
   - Verify `./tools/build-machlator.sh` applies all patches cleanly from scratch on `upstream-main` (`d5088dd`).
   - Run `tools/check-no-pii.sh` before committing.
   - Update `mac-experiment/patches/common/README.md`, append validation results to `doc/reports/odin3-stage3-pipeline-audit.md`, and update `.clinerules/activeContext.md`.
   - Optionally push the validated commits to `geeksville/Machlator:pr-speedups`.
