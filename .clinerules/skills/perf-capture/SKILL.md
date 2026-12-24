---
name: perf-capture
description: Collect generic Steam-game performance data on an ARM64 Linux handheld (Armada OS / Odin 3) — launch any Steam game while logging, take a deep snapshot when the player reaches a busy scene, and attribute bottlenecks across the app, FEX, Mesa/Turnip, gamescope and the msm DPU. Use when the user says "collect performance data on <game>", "profile <game>", "capture logs at a busy scene", or wants Stage-3-style pipeline data for a game other than Valheim.
---

# Generic game performance capture (`perf-capture`)

Turn a request like **"collect performance data on Stray (a game)"** into a
reproducible session: launch the game through Steam while a 1 Hz logger runs on
the device, capture a rich snapshot when the player says they are at a busy
scene, then pull the data locally and write a bottleneck report.

- **Tool (host):** `tools/perf_capture.py`
- **Device helper:** `tools/perf_capture_remote.py` (stdlib only; copied to the target automatically)
- **Artifacts:** `artifacts/perf-capture/<session>/` (git-ignored) with `report.md`, `summary.json`, raw samples/dumps/logs
- **Default target:** `armada@odin3` (`PERF_HOST` or `--host` overrides; e.g. `--host steamos@frame`)

Not this skill:

- `benchmarking` — A/B numbers recorded in `doc/benchmarks.md`: Class A
  native-vs-FEX Steam game reports, Class B C compute suite
  (`armor/benchmarks/`), and Class C Factorio CLI (`tools/factorio_bench.py`).
- `debug-stacked-runtimes` — attributing a crash/hang to a layer.
- The Valheim overlay case matrix (`tools/scratch/overlay_stage3_collect.py`,
  `overlay_bench.py`) — keep those for the MangoHud/DPU experiments in
  `doc/plans/mangohud-overhead.md`; they are hard-coded to Valheim.

## Quick flow (what the agent does)

1. **Resolve and confirm the game** (optional dry run; does not launch):
   ```bash
   python3 tools/perf_capture.py resolve --app "Stray"
   ```
   A numeric appid also works (`--app 1332010`). If the name is ambiguous the
   tool prints candidates; ask the user which one.
2. **Start the session** (starts the detached logger, then launches the game
   with Steam's `-applaunch`):
   ```bash
   python3 tools/perf_capture.py start --app "Stray"
   ```
   This returns quickly (non-blocking). `--wait 20` optionally polls for the
   game process before returning. If the game is already running, use
   `start --app "Stray" --attach` instead of launching it.
3. **Tell the user what to do.** Example: *"Launched Stray. Play into a busy
   scene and tell me when you're ready; I'll capture a snapshot there."*
   Meanwhile poll:
   ```bash
   python3 tools/perf_capture.py status
   ```
   Wait until `game now: main_pid=... stack=...` is populated (and ideally FPS
   is reporting). The Steam launch can take 15–60 s; `stack=not-running` means
   the game is not detected yet.
4. **When the user says they are at the busy scene** (e.g. "I'm here", "now"),
   start a deep snapshot:
   ```bash
   python3 tools/perf_capture.py snapshot --label busy --seconds 30
   ```
   It starts a detached snapshot on the target and returns immediately. Poll
   `status` until `snapshot <id>: state=done` (the default `--seconds 30` takes
   ~35 s; use `--seconds 15` if you need it faster). From a normal terminal you
   can instead use `snapshot --label busy --seconds 20 --wait`, which blocks
   until done. Take more snapshots if the player moves to other scenes
   (`--label combat`, `--label menu`, …).
   **Player-triggered capture (open-world games):** if only the player can set
   up a repeatable scene (e.g. Enshrouded, Valheim, a driving game), add
   `--wait-to-capture`. The snapshot starts in `state=waiting` and only begins
   sampling after the player presses the controller's **right-stick button (R3)**
   — so you can say *"set up the high-stress scene, then press the right stick
   when ready"* and it captures on their cue:
   ```bash
   python3 tools/perf_capture.py snapshot --wait-to-capture --label busy --seconds 20
   ```
   Poll `status` (`state=waiting` → `running` → `done`) or use `--wait` from a
   terminal. `--wait-button r3` (default) selects another evdev button,
   `--wait-timeout N` bounds the wait (0 = until triggered or `stop`); `stop`
   cancels a snapshot that is still waiting. See
   "Player-triggered capture (`--wait-to-capture`)" below.
5. **Finish and analyze:**
   ```bash
   python3 tools/perf_capture.py stop
   ```
   Stops the logger, waits for running snapshots, captures final logs, pulls
   everything to `artifacts/perf-capture/<session>/`, and writes `report.md` +
   `summary.json`. Read the report, then give the user a concise attribution
   (what is saturated, which layer owns it, what to check next).
   **The game is left running**; tell the user to quit it from Steam when done.

### Session commands

| Command | What it does |
| --- | --- |
| `resolve --app NAME\|ID` | Scan the target's Steam libraries (`libraryfolders.vdf` + `appmanifest_*.acf`) and print appid/name/build/install dir. |
| `start --app NAME\|ID [--attach] [--wait N] [--gpu-profile] [--turnip-trace] [--env K=V] [--turnip-driver NAME]` | Create `~/nativizer/perf/<utc>-<slug>/`, copy the helper + `meta.json`, optionally apply temporary per-appid overrides to `/etc/armada/game-tweaks.json` (backed up and auto-restored on `stop`), write initial `context.json`, start the detached 1 Hz logger (`systemd-run --user`, falling back to `nohup setsid`), and (unless `--attach`) run `steam -applaunch <appid>` with `DISPLAY`/`XDG_RUNTIME_DIR` from gamescope. |
| `status [--session ID] [--json]` | Show logger state/sample count, live game pids/stack, focus/fps-limit/HDR atoms, latest sample metrics, and snapshots. |
| `snapshot [--label L] [--seconds N] [--wait] [--wait-to-capture] [--wait-button r3] [--wait-timeout N]` | Capture a deep snapshot: `context.json`, `dump_start.json`/`dump_end.json`, `samples.ndjson`, `logs/` (dmesg, journal, Steam/FEX/Proton/Machlator logs, plus `mesa_gpu_trace.txt` when `--turnip-trace` is active), in `snapshots/<utc>-<label>/`. With `--wait-to-capture`, waits for the controller right-stick button (R3, evdev `BTN_THUMBR` = 318) press before capturing (`state=waiting` → `running` → `done`). |
| `input [--button a\|b\|x\|y\|lb\|rb\|start\|select\|r3\|l3\|enter\|...] [--count N] [--interval S] [--script "..."]` | Inject synthetic gamepad/keyboard presses on the target via writable evdev (e.g. `Microsoft X-Box 360 pad 0` `/dev/input/event12` or `InputPlumber Keyboard`) to automate skipping title screens / reaching a gameplay scene (e.g. Stray: `input --button a --count 8 --interval 1.0` after ~15 s boot). `r3`/`right-stick` = `BTN_THUMBR` (318), `l3`/`left-stick` = `BTN_THUMBL` (317). |
| `stop [--wait N] [--cleanup-remote]` | Touch `stop`, wait for logger/snapshots, run final log capture, restore `/etc/armada/game-tweaks.json` if modified, drop any raw `mesa_gpu_trace.log`, `tar` the session back, build `report.md`/`summary.json`. Remote session is kept unless `--cleanup-remote`. |

### Optional GPU-deep-dive flags on `start`

When a baseline capture shows a game is GPU-bound (~1000 ms/s), re-run `start` with:

- `--gpu-profile`: temporarily sets `MACHLATOR_PERF_DIAG=1` for that appid in `/etc/armada/game-tweaks.json` (restored on `stop`). Machlator then logs sampled per-pass/per-RT GPU timestamps (`GPU profile`, `GPU top`, `GPU rt`), `VK_KHR_pipeline_executable_properties` `ir3` stats (`mwpc`, `ru`, `hru`, `ic`, `pic`, `sc`/`lc` spills), and saves `shader_cache/hot_pipelines.txt` so a *second* `--gpu-profile` run automatically dumps full `IR3` assembly for the hottest render/compute pipelines.
- `--turnip-trace`: temporarily sets `TU_DEBUG=perf`, `MESA_GPU_TRACES=print`, `TU_GPU_TRACEPOINT=-all,render_pass`, and `MESA_GPU_TRACEFILE=<session>/mesa_gpu_trace.log` (works for **all** Vulkan games — Proton/DXVK/vkd3d-proton, native, and Machlator). Snapshots capture a bounded tail as `logs/mesa_gpu_trace.txt` and `report.md` summarizes GMEM vs sysmem passes, timed ms, UBWC status, and LRZ disable reasons (`lrzDisableReason`, `lrzWriteDisableReason`). Note: the raw trace grows ~1–2 MB/s; `stop` deletes it before tarring.
- `--env KEY=VAL` (repeatable; `KEY=` removes) and `--turnip-driver NAME` (e.g. `stable`, `user:armada-turnip`, `user:gungnir`): temporary zero-code A/B overrides (e.g. `--env TU_DEBUG=sysmem`, `--env TU_DEBUG=gmem`, `--env TU_AUTOTUNE_ALGO=profiled`), auto-restored on `stop`.

### Player-triggered capture (`--wait-to-capture`)

For open-world games where the high-stress scene cannot be reached by scripted
button presses, let the player trigger the snapshot:

```bash
python3 tools/perf_capture.py snapshot --wait-to-capture --label enshrouded-busy --seconds 20
# tell the user: "Set up the high-stress scene, then press the right stick (R3) to trigger the capture."
python3 tools/perf_capture.py status   # snapshot ...: state=waiting (press right-stick / R3 to capture)
```

- The device-side snapshot process opens every readable gamepad evdev device
  (the InputPlumber virtual pad — e.g. `Microsoft X-Box 360 pad 0` at
  `/dev/input/event12` — plus any physical pad that is readable) and blocks in
  `select()` until an `EV_KEY` press (`value=1`) of **R3 (`BTN_THUMBR` = 318)**
  arrives. Then it runs the normal capture.
- `status.json` transitions `waiting → running → done` (or `error` on
  `--wait-timeout`, or `cancelled` if `stop` is requested while waiting). The
  host `snapshot --wait-to-capture --wait` prints those transitions and waits
  up to 15 min (or `--wait-timeout`) for the button.
- `--wait-button NAME` selects a different evdev button (`a`, `start`, `l3`,
  ...); `--wait-timeout SEC` bounds the wait (`0` = until triggered or `stop`).
- `stop` writes the session `stop` file, which cancels a waiting snapshot; the
  snapshot is recorded as `state=cancelled` and does not block `stop`.

The active session is remembered in `artifacts/perf-capture/.active_session.json`,
so `status`, `snapshot` and `stop` need no `--session`. Pass `--session ID` to
work with an older session whose remote directory still exists.

## What is captured

Everything is read-only against `/proc`, `/sys/kernel/debug`, Steam logs and the
game's own logs. Nothing is written into the game depot and no env/atom/config
is changed.

### Continuous logger (`samples.ndjson`, 1 Hz from `start` to `stop`)

Each line is one rich sample:

- **Frame pacing:** gamescope `stats.pipe` `fps=`/`focus=` (the logger is the
  sole reader of the FIFO and publishes the latest values in `stats.json`;
  snapshots read that file, falling back to the FIFO if the logger is gone),
  DRM CRTC status `total_framecount` → `flips_per_s` and `vblank_mode_fps`
  (when the kernel exposes the status line during active presentation),
  `extra_flips_per_s = flips_per_s − stats_fps`, DPU `core_clk_rate`, `irq_per_s`.
- **Per-process GPU (`/proc/<pid>/fdinfo/` `drm-engine-gpu`, `drm-cycles-gpu`,
  `drm-maxfreq-gpu`, `drm-resident-memory`)** and CPU/RSS for:
  - every process in the game's tree (`game.procs`; `game.gpu_ms_s`,
    `game.gpu_mcyc_s`, `game.cpu_ms_s`, `game.cpu_cores`, `game.rss_kb`),
  - `gamescope`, `mangoapp`, `Xwayland`, `steamwebhelper`, `steam` wrappers.
- **Threads:** top game/gamescope/mangoapp threads per second
  (`threads_top`) with `cpu_ms_s`, `wchan`, `nice`, policy.
- **System:** GPU `cur_freq`, cpufreq vector, hottest CPU/GPU/DDR/battery
  temperatures, battery power (when readable), interconnect votes (`llcc_mc`,
  display subsystem, GPU), DPU active planes (name/format/size/modifier
  UBWC/rotation/stage/sspp/color pipeline/pos/allocated_by), mapped X11
  windows on all detected displays, selected Gamescope root atoms
  (`GAMESCOPE_FOCUSED_APP`, `GAMESCOPE_FPS_LIMIT`, HDR/composite/HDR gain/…).
- **I/O & scheduling:** `syscr/syscw/rchar/wchar` and voluntary/nonvoluntary
  context switches per second for the game main process and gamescope.

### Snapshot (`snapshots/<utc>-<label>/`)

Written when the player says they are at the busy scene; default 30 s of 1 Hz
samples, plus:

- `context.json` — device/kernel/OS, gamescope/mangoapp/Steam env (filtered,
  no SteamID/tokens), Steam app info, game process tree, deep process entries
  for the main pids (`maps_libs`, `threads`, `fds`, `smaps_rollup`,
  `environ_filtered`, `status`, `io`, `drm_clients`), Vulkan/GL summary,
  installed Mesa/gamescope/MangoHud/FEX/Proton/Wine package versions, FEX
  config (`FEXGetConfig --all-emu-info`, `Config.json`, `FEX_APP_CONFIG`),
  atoms, thermal/power/CPU-freq, and a full DRM debugfs snapshot.
- `dump_start.json` / `dump_end.json` — `dri/<N>/state` (planes + colorops),
  `framebuffer`, `clients`, `fb`, active crtc `status` and (at end) `state`
  (`core_clk_rate`, `bw_ctl`, `max_per_pipe_ib` — reading it logs one benign
  `dpu_crtc_get_intf_mode` kernel warning, filtered from the report),
  interconnect summary, `debug/core_irq`, `debug/lutdma`, `core_perf/*`,
  `sspp/1..14/*`, per-process threads/io/drm clients, `trans_stat`, atoms,
  root xprop and all X11 windows.
- `logs/` — `dmesg.txt`, `journal_user.txt`, `journal_kernel.txt`, Steam
  `console_log.txt`/`systemperfmanager.txt`/`controller.txt` tails,
  `proton_log.txt` if `~/steam-<appid>.log` exists, `fex_info.json` +
  `fex_output.log` if `FEX_OUTPUTLOG` is set, `process_table.tsv`, and for
  Machlator games `machlator_last-run.txt` / `machlator_run.log` /
  `machlator_logs_listing.txt` from the `--data <dir>/logs` directory.
- `samples.ndjson`, `summary.json` (per-snapshot aggregate), `status.json`.

`stop` adds a final `logs/` directory and the host writes `summary.json` and
`report.md` into the pulled session.

### Stack and process detection

- The game tree is found from the Steam `reaper SteamLaunch AppId=<appid>`
  subtree, `compatdata/<appid>`/install-dir command lines, and
  `SteamAppId`/`SteamGameId`/`SteamOverlayGameId` env values.
  `main_pid` = candidate with the most DRM GPU time, then RSS.
- Stack classification uses executable/cmdline AND mapped library names:
  `machlator`, `proton`/`wine`, `fex`, `java`, else `native`. Steam sets
  `STEAM_COMPAT_*`, `WINEDLLOVERRIDES` and `PROTON_CRASH_REPORT_DIR` for *every*
  compat tool (Machlator too), so those env keys alone are NOT used to infer
  Proton/FEX. FEX is recognized from `FEXInterpreter`/`lib*FEX*`/fex-emu
  paths in cmdline or `/proc/<pid>/maps`; FEX is not declared from
  `FEX_APP_CONFIG` alone.
- `stack=not-running` means no game process matched: check that Steam launched
  it (or rerun `start --app <game> --attach` while it is running) and that
  `GAMESCOPE_FOCUSED_APP` shows the expected appid.

### What is not captured automatically

- Game-internal logs that only exist if the game is launched with special env
  (e.g. `PROTON_LOG=1` produces `~/steam-<appid>.log`; `WINEDEBUG` / `DXVK_HUD`
  etc. are only recorded in env). Set those via Steam launch options before
  `start --attach`, or rerun with the env set; `context.json` records the
  filtered env so the run is self-describing.
- MangoHud overlay presets/atoms are recorded, never changed. For overlay
  experiments change `$MANGOHUD_CONFIGFILE`/atoms externally between labelled
  snapshots (see `doc/plans/h2-overlay-bandwidth-fixes.md`).
- `perf`/ftrace/apitrace traces: not used by this tool (use
  `tools/eden-apitrace-*` or the target-container-build skill for deeper
  instrumentation).

## How to attribute bottlenecks

Always start with `report.md` (human summary) and `summary.json` (numbers), then
open raw files when a hypothesis needs proof. The report's "Bottleneck hints"
are heuristics — verify them against the numbers and raw files before telling
the user what is wrong.

### 1. Frame rate, pacing and DRM commits

- `fps` = gamescope `stats.pipe` reported fps (mean/min/max over the window).
  `flips_per_s` = actual DRM atomic commits from `crtc-*/status`
  `total_framecount` (available when the kernel prints the vblank line; if it
  is absent the column is `-`, use fps).
- `extra_flips_per_s = flips_per_s − stats_fps`. A sustained |delta| > ~2/s
  means extra standalone commits are stealing vblanks (external overlay,
  Steam overlay placeholder, compositor repaints, async flips).
- Per-second variance is in `samples.ndjson`; a large min/max spread at the
  same mean points at hitching/spikes rather than steady-state cost.

### 2. GPU saturation and per-process attribution

- `game.gpu_ms_s` is the game tree's GPU active time per wall second
  (`drm-fdinfo` `drm-engine-gpu` ns/s). `1000 ms/s` = one fully busy GPU.
  - `game.gpu_ms_s / 1000` = GPU busy fraction attributable to the game.
  - Sum of all tracked clients (`game + gamescope + mangoapp + Xwayland +
    steamwebhelper + steam`) near 1000 ms/s ⇒ GPU saturated.
  - `game.gpu_ms_s / fps` ≈ GPU ms per rendered frame (e.g. `999.8 / 42.8 ≈
    23.4 ms/frame`).
  - `game.gpu_mcyc_s` is GPU cycles/s (`drm-cycles-gpu`); with
    `drm-maxfreq-gpu` it is an independent busy-time measure.
- `gpu_freq_mhz` (samples) and residency (`summary.json` → snapshot
  `residency.top_states`, computed from `trans_stat` deltas between
  `dump_start` and `dump_end`) show whether the GPU is pinned at max OPP
  (e.g. 1100 MHz on Odin 3) or throttled low. High GPU time at low/oscillating
  clock, or temperatures near the limit, suggests thermal/power throttling
  rather than pure shader cost.
- If `gamescope.gpu_ms_s` is ~0, gamescope is not compositing on the GPU
  (direct scanout / plane composition only). If it is non-zero, check planes:
  the game may be composited instead of scanned out directly, or the cost is
  an overlay/Steam UI layer.
- `mangoapp.gpu_ms_s` / `mangoapp.cpu_cores` attribute MangoHud overlay cost;
  `steamwebhelper`/`Xwayland`/`steam` catch Steam UI repaints and X11 overhead.

### 3. App vs FEX (CPU) vs driver

Combine the GPU fraction with CPU cores (`game.cpu_cores`, top threads):

| Observed | Likely owner | What to inspect next |
| --- | --- | --- |
| game GPU ≈ 1000 ms/s; GPU freq at max; CPU moderate | GPU-bound: game render cost or Mesa/Turnip | GPU ms/frame, resolution/scaling/FSR, shader/driver cost, `vulkaninfo`/`glxinfo`, `dmesg` msm errors, Turnip/Mesa version (rpm list), planes/format, per-second GPU time. Try lowering resolution to see if GPU time scales. |
| game CPU cores high (≥ half the CPUs, or one/few game threads pegged) and game GPU < ~750 ms/s | CPU/app-bound, or FEX translation overhead if `stack.fex` | Top game threads (`comm`, `cpu_ms_s`, `wchan`); FEX config in `context.json` (`fex.config_lines`, TSO/memcpy/vector emulation), `FEX_*` env, FEX paths in `maps_libs`; check whether a native swap (`nativizer`) changes it. |
| game CPU low and game GPU low; fps low | App pacing/sync, cap/vsync, load/shader compile, compositor scheduling | `GAMESCOPE_FPS_LIMIT` atom, `stats_focus`, per-second `samples.ndjson`, thread `wchan` (futex/epoll), loading vs steady state, top threads in `dump_end.json`. |
| `gamescope.gpu_ms_s` notable or `extra_flips_per_s` large | Compositor/overlay/DPU | Planes table (count, format, UBWC vs linear modifier, rotation, stage, SSPP, `allocated_by`), atoms (`GAMESCOPE_COMPOSITE_FORCE`, HDR), `mangoapp`, Steam overlay/placeholder; `core_clk_rate`, `bw_ctl`, interconnect votes. |
| `dmesg.txt`/`journal_*.txt` has msm/dpu/drm faults, timeouts, underruns, reset lines | Driver/kernel | Exact lines in report/logs, GPU freq/thermal, DRM planes (`dump_end.json`), kernel version and Mesa/Turnip build; reproduce with a minimal test and file a driver report with the captured dump. |

### 4. FEX specifics

- Detected when cmdline/exe or mapped libs contain `fex` (FEXInterpreter,
  `lib*FEX*`, fex-emu paths). Steam's `STEAM_COMPAT_*`/`PROTON_*` env keys are
  present for Machlator too, so they are not used as FEX/Proton proof.
- `context.json` → `fex`: `FEXGetConfig --all-emu-info` (TSO/memcpy/vector
  emulation, atomics, fault granularity), `Config.json` paths, and
  `FEX_APP_CONFIG` content if set. Use these to know whether software TSO /
  half-barriers / split-locks are in play.
- FEX costs CPU, not GPU. A FEX-bound game shows high game-tree CPU (often
  spread over several emulation/guest threads) with GPU below saturation;
  compare against the same script with a native ARM64 runtime (or
  `--observe` vs swap via `nativizer`) to quantify.
- Deeper FEX logs: set `FEX_SILENTLOG=0`/`FEX_OUTPUTLOG=<file>` (or use
  `nativizer --fex-debug`) before launching; the generic tool collects
  `FEX_OUTPUTLOG` if it is already set.

### 5. Mesa / Turnip / graphics-driver specifics

- Identity: `context.json` → `gpu.vulkaninfo_summary` (driverName/driverInfo/
  deviceName), `glxinfo_b`, `driver_links`, `drm_version`, `rpm_packages`
  (Mesa/gamescope/MangoHud/FEX/Proton/Wine versions).
- `logs/dmesg.txt` and `journal_kernel.txt` catch `msm`/DPU/GPU faults,
  timeouts, underruns, resets. The report filters the benign
  `dpu_crtc_get_intf_mode` warning caused by reading `crtc-*/state`.
- DRM/DPU state is in `dump_end.json`: active planes (fmt, modifier — `ubwc`
  vs linear, rotation, SSPP, stage, color-pipeline, `allocated_by`),
  `framebuffers`, `clients`, `crtc_state_parsed` (`core_clk_rate`,
  `bw_ctl_kb_s`, `max_per_pipe_ib`), `interconnect_parsed`, and raw
  `raw.debug_*` (`core_perf/*`, `sspp/*`, `lutdma`, `core_irq`).
- For driver experiments (patched Mesa/gallium/Turnip, symbol builds,
  LD_LIBRARY_PATH overrides), use the `target-container-build` skill; keep the
  immutable root untouched and record the driver build in the session notes.

### 6. Compositor / overlay / DPU specifics

- Compare `planes` count and geometry with what the game should need: one game
  plane (direct scanout) vs multiple planes (MangoHud, Steam overlay
  placeholder, composited game).
- `gamescope.gpu_ms_s > 0` ⇒ GPU composition path active; quantify via
  `dump_end` planes and `GAMESCOPE_COMPOSITE_FORCE` atom.
- `bw_ctl` is the DPU bandwidth vote (kB/s); compare against `core_clk_rate`
  and interconnect votes. The Odin 3 DPU formulas and overlay findings are in
  `doc/reports/odin3-stage3-pipeline-audit.md` §5.4 — use them as reference,
  not as proof for another game.
- For a Stage-3-style matrix on another game, take labelled snapshots while
  toggling one knob at a time externally (MangoHud preset via
  `$MANGOHUD_CONFIGFILE`, `GAMESCOPE_FPS_LIMIT`, `GAMESCOPE_COMPOSITE_FORCE`
  via `xprop -display :0 -root -f ATOM 32c -set ATOM value`). The generic tool
  only records the state; it never changes these knobs.
- Take multiple snapshots at the same scene to check reproducibility; compare
  `summary.json` numbers before believing a small delta.

## Pitfalls / rules learned

- **`gamescope` `stats.pipe` FPS is inflated when MangoHud is visible (without overlay coalescing).**
  Because `mangoapp` commits standalone DRM overlay flips and stock `gamescope` counts every commit in `stats.pipe`, `stats_fps` and `flips_per_s` can over-report true game FPS by **+9 to +20 FPS** on GPU-bound games (e.g. Stray `tu_gmem`: `stats.pipe` reported 45.0 FPS while Machlator `Frame pacing` / `Present frame #` was actually **25.13 FPS**; default sysmem was **32.9–33.4 FPS** while `stats.pipe` read 42.4–43.5 FPS). `report.md` now flags this automatically whenever Machlator's `Frame pacing` FPS disagrees with `stats.pipe` by >2.5 FPS. For accurate FPS comparisons on any game, prefer the runtime's own present counter (`Frame pacing` / `Present frame #`, DXVK/vkd3d HUD log, or `nativizer`) or set MangoHud to hidden (`no_display`).
- **System `vulkaninfo` can disagree with the game's actual Vulkan ICD.** Armada's `armada-game-launch` overrides `VK_DRIVER_FILES` per game (e.g. `user:armada-turnip` Mesa 27.0.0-devel while system `vulkaninfo` reports Mesa 26.3.1). Always check `Game-mapped Vulkan/Turnip libs` and Machlator's `Driver [system]:` line in `report.md`, not just the host `vulkaninfo` block.
- **Machlator `hot_pipelines.txt` IR3 dumps take two `--gpu-profile` runs:** the first run records the hottest render/compute pipelines into `<compatdata>/machlator/shader_cache/hot_pipelines.txt` and dumps their `.air.bc`/`.spv`; the second `--gpu-profile` run recompiles those hot pipelines with `VK_PIPELINE_CREATE_CAPTURE_INTERNAL_REPRESENTATIONS_BIT_KHR` and logs full `IR3` assembly + `mwpc`/`ru`/`hru`/`pic`/`sc`/`lc` stats.
- **`stats.pipe` is a FIFO with one data stream shared among readers.** Only
  the logger reads it; it writes `stats.json` for snapshots. Do not run
  `cat stats.pipe` or another reader during a session — you will steal lines
  from the logger and get `fps=null` in snapshots.
- **`total_framecount`/`vblank fps` only appear in `crtc-*/status` when the
  display is actively presenting.** During idle/menus they may be missing;
  `flips_per_s` is then `-`, not an error.
- **Debugfs needs `sudo -n`** for `/sys/kernel/debug/dri/<N>/state`,
  `crtc-*/state`, `clients`, `framebuffer`, `interconnect_summary`. If the
  target denies it, planes/DPU fields are empty; check the report before
  blaming the game. Reading `crtc-*/state` logs one benign kernel warning
  (`dpu_crtc_get_intf_mode`); it is read once per snapshot end and filtered
  from the report.
- **`GAMESCOPE_FOCUSED_APP` can be stale** after a game quits (it may still
  show the old appid). Trust `game now: main_pid=...` / `stack` from process
  discovery; if no pid is found, the game is not running.
- **Steam launch from ssh:** `start` runs `steam -applaunch <appid>` with
  gamescope's `DISPLAY`/`XDG_RUNTIME_DIR`; it worked on `odin3` Game Mode and
  focuses the game. If a device/Steam refuses to launch or focus, start the
  game in the UI and use `start --app <game> --attach`.
- **Never infer Proton/FEX from Steam compat env alone** — Steam sets
  `STEAM_COMPAT_*`, `WINEDLLOVERRIDES`, `PROTON_CRASH_REPORT_DIR` for
  Machlator too. Use executable/cmdline/maps; `context.json` still records
  the env faithfully.
- **`pkill -f <pattern>` from an ssh command matches its own command line**
  and kills the ssh shell. To stop a game you launched for testing, use
  `pgrep -x <comm>` or an exact pid, or close it from Steam. The tool itself
  never kills the game; `stop` leaves it running.
- **Battery power** can read 0 W while charging/full; treat battery watts as
  meaningful only when discharging (`power.status`), and prefer relative
  comparisons under the same power state. Temperatures/GPU clock from the
  samples are better for thermal-throttle checks.
- **Artifacts are git-ignored (`artifacts/perf-capture/`)** and contain
  environment-filtered data plus device logs (`dmesg`, journal, Steam logs).
  Do not paste raw log excerpts into tracked docs without applying
  `.clinerules/privacy-rules.md`; redact paths/usernames/IDs as needed.
- **Do not use a single snapshot as a benchmark A/B.** For A/B numbers (Class A
  native-vs-FEX game, Class B C compute suite, Class C Factorio) use the
  `benchmarking` skill and record in `doc/benchmarks.md`; `perf-capture` is for
  attribution and deep dumps.
- **`--wait-to-capture` reads evdev, it does not inject.** The helper only waits
  on readable gamepad nodes (`/dev/input/event12` `Microsoft X-Box 360 pad 0` on
  `odin3`); the built-in physical `AYN Odin3 Gamepad` (`event5`) is root-only,
  but InputPlumber mirrors physical presses onto the readable virtual pad, so
  pressing the real right stick triggers the capture. If no readable pad is
  found the snapshot fails immediately with `no readable gamepad evdev device
  found`.
- **Scripted `input` is not guaranteed to reach game logic.** On Stray the
  virtual pad `a` presses worked, but Valheim's `GameController` polling read
  the buttons 0 times even though Machlator logged `Virtual gamepad -> game:
  buttons=0x1` (no UI movement); the player had to hand-drive to the scene.
  Confirm a scripted press actually moved the game before relying on it.
- **Check focus before injecting input:** A presses opened the Steam overlay
  when `GAMESCOPE_FOCUSED_APP` was `769` (Steam overlay), and those sessions
  had to be discarded. The focused appid must be the game's appid (`status`
  shows it); for unscriptable scenes use `--wait-to-capture` (R3) and let the
  player set the scene.
- **Proton games using an alternative x86-64 translator still show
  `stack=proton`:** identify which translator is mapped from `maps_libs` /
  `/proc/<pid>/maps` (`libarm64ecfex.dll`/`libwow64fex.dll` vs
  `libarm64ecarmor.dll`/`libwow64armor.dll`); see
  `.clinerules/skills/armor-translator/` for the prefix registry switch.

## Example session

```
User: collect performance data on Stray (a game)

Agent:
  python3 tools/perf_capture.py start --app "Stray"
  # -> session: 20261220-175311-stray; logger started; steam -applaunch 1332010 rc=0 ok=True
  # tell user: Launched Stray. Play into a busy scene and say when you're ready.
  python3 tools/perf_capture.py status   # repeated until game now: main_pid=... stack=machlator

User: I'm at the busy scene, go ahead

Agent:
  python3 tools/perf_capture.py snapshot --label busy --seconds 30
  # poll status until: snapshot ...-busy: state=done (or --wait for short windows)
  # optionally: snapshot --label combat --seconds 15 --wait  (another scene)

User: that's enough

Agent:
  python3 tools/perf_capture.py stop
  # reads artifacts/perf-capture/20261220-175311-stray/report.md + summary.json
  # example summary: stack=machlator; 42.8 FPS; game GPU 999.8 ms/s (100% of wall,
  # ~23.4 ms/frame); game CPU 1.88/8 cores; gamescope GPU 0.00 ms/s; mangoapp
  # 0.45 ms/s; GPU 1100 MHz (max OPP); driver turnip/Mesa 26.3.1 on Adreno 830;
  # 3 UBWC planes (game XR24 1920x1080, MangoHud 1920x64, blank overlay
  # placeholder 1920x1080) with no GPU composition -> GPU-bound in Machlator/
  # Turnip render path, not overlay/compositor.
```

## Checklist

- [ ] Game name/appid resolved (`resolve --app`); target correct (`--host`/`PERF_HOST`).
- [ ] `start` launched the game (or `--attach` while already running); `status`
      shows a `main_pid`, a sane `stack` (machlator / proton+wine / fex /
      native / java) and `GAMESCOPE_FOCUSED_APP` matches the appid.
- [ ] Told the user to reach a busy scene and waited for their confirmation.
- [ ] `snapshot --label ... --seconds ...` finished `done` at the scene (one per
      scene/variant); `status` shows samples and fps (or explain if fps is
      unavailable).
- [ ] `stop` pulled `artifacts/perf-capture/<session>/` and wrote `report.md` +
      `summary.json`.
- [ ] Read the report: check stack, driver identity, GPU fraction/ms per frame,
      CPU cores/top threads, `gamescope`/`mangoapp` attribution, DRM planes,
      `dmesg`/journal warnings, FEX config if FEX.
- [ ] Reported attribution to the user with evidence and suggested next checks;
      noted any missing data (sudo/debugfs unavailable, no framecount line, no
      game logs, game left running).
- [ ] Optionally clean test remote sessions (`stop --cleanup-remote` or remove
      `~/nativizer/perf/<session>` on the target) when done; keep local
      artifacts per user request.




