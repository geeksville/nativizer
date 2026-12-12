# Measurement & Reporting Plan (Phase 1.6)

**Status:** implemented 2026-12-12 (Phase 1.6). The design below is the shipped
behaviour; validation notes are at the end of this section.

**Implementation snapshot**

* `swapper/src/measure.rs`: options/CLI, sampler (proc tree, `/proc`, `/sys`,
  PSI, RAPL/battery, hwmon/thermal, GPU, meminfo), MangoHud discovery + CSV
  feed, marker feed, summaries and text/JSON/CSV rendering, `nativizer report`.
* `swapper/src/launch.rs`: shared spawn/supervise path for observation and swap,
  stop-signal handling (SIGTERM/INT/HUP) with a report on `timeout`, MangoHud
  preload injection, measurement wiring and fallback reports.
  `main.rs` gains the leading measurement flags and the `report` subcommand.
* `probes/necesse-sim` prints `SIM_FPS <n>` once per second while rendering.
* `.devcontainer/Dockerfile` installs Ubuntu `mangohud`; 0.6.x needs
  `libMangoHud_dlsym.so` preloaded before `libMangoHud.so` (verified).
* `just test` includes a headless measurement smoke assertion; `just
  measure-sim` / `measure-intel` / `measure-swapped` / `report` wrap real runs.
* Validated: 41 Rust unit tests; sim with marker FPS (30.0) and with MangoHud
  (30.0, 0.6.9 CSV); real Necesse depot measured (`fps=120.9`, RSS 2.10 GB /
  PSS 2.05 GB, 1.22 cores, CPU/GPU temps and GPU power) with `steam=ok` and a
  complete report on `--timeout`; aarch64 cross-build + qemu measurement run.

**Still open (not blocking the phase):** true per-frame 1% lows, on-device
sensor verification, multi-instance report naming, and the open choices at the
end of §13.

Related documents: `doc/plans/idea.md` (Phase 2 benchmarks),
`doc/plans/build-and-test.md` (commands), `doc/user-guide.md` (user-facing
behaviour), `swapper/src/launch.rs` (the supervisor this plugs into).

## 1. Goal

Let `nativizer` answer, for every launch it supervises:

* How much **CPU** did the game use per second (cores, % of the machine,
  CPU-ms per frame)?
* How much **RAM** did it use (RSS, approximate PSS, share of physical memory),
  and how did that change over the session?
* How much **power** did it draw, and how much **energy per frame**?
* How hot did the **CPU/GPU** get, and did frequency/temperature drift?
* What was the **frame rate** (average, worst second) where it is cheaply
  observable?
* What did the **GPU** do (busy %, clocks, watts)?

…and print a short summary on exit, persist the per-second series, and emit the
same summary as JSON on request (`--json`).

### Non-goals

* No root, no `perf`/eBPF, no new crates, no daemons, no network. Everything is
  `std` + `/proc` + `/sys`, a few dozen file reads per second.
* No true per-frame percentile statistics (1% lows) in v1. We report the
  **worst 1-second window** and label it as such. True frametimes need an
  in-process hook; see §14.
* No measurement of launches that bypass the wrapper (`--via-steam`, Steam's
  own launch config). Measurement covers `nativizer %command%` launches only.
* No benchmarking UI, charts or uploads. The CSV/JSON is the interface.

### Success criteria (summary)

1. On this host, `nativizer --measure --json --ignore-start=2 run -- <sim>`
   emits valid JSON with non-null CPU, memory and (where available) sensor
   data, and preserves the child's exit code.
2. On Intel with the real depot, a measured launch reports FPS, CPU cores, GPU
   power/temperature and battery-or-AC state, persisted under
   `~/.local/state/nativizer/measure/`.
3. Missing sensors produce warnings, never errors; the game always launches.
4. `--no-measure` restores today's exact behaviour (observation = `exec`).
5. Sampling cost ≤ ~2 ms per second and state ≤ ~2 MB per hour.
6. No PII in code, fixtures or committed docs (see `.clinerules/privacy-rules.md`).

## 2. What the user sees

### Defaults

* Measurement is **on by default wherever `nativizer` already supervises** a
  child: the aarch64 swap and the x86_64 forced swap (`NATIVIZER_FORCE_SWAP=1`).
* **Observation mode** (x86_64 default, and the new `--observe` on aarch64, used
  for the FEX baseline) changes from `exec` to *spawn + supervise + measure* so
  it can be measured too. It still runs the command and environment untouched
  (no JVM/native substitution, no fallback), and its exit code is mirrored.
  `--no-measure` (`NATIVIZER_MEASURE=0`) restores the old `exec` behaviour.
* FPS is best-effort and only appears when a host-arch MangoHud is available
  (see §4) or the app emits FPS markers.

### CLI

```text
nativizer [measure flags] %command%          # wrapper mode (Steam launch option)
nativizer [measure flags] run [flags] -- <cmd> [args...]
nativizer report [--json]                    # re-print the last report
```

Measurement flags (accepted before the command and after `run`):

| Flag | Default | Meaning |
| --- | --- | --- |
| `--measure` / `--no-measure` | on (supervised) | force / disable measurement |
| `--json` | off | JSON report on **stdout**; the child's stdout is forwarded to stderr |
| `--observe` | off | force observation mode even on aarch64 (FEX baseline) |
| `--ignore-start=SECS` | **10** | warm-up window excluded from the summary |
| `--interval=SECS` | 1.0 | sample period (clamped to 0.25–60 s) |
| `--fps=MODE` | `auto` | source policy: `auto`, `mangohud`, `marker`, `off` (§4) |
| `--fps-marker=PREFIX` | – | parse `<PREFIX> <number>` lines from the child |
| `--report=DIR` | `<state>/measure` | where CSV/TXT/JSON reports are written |
| `--verbose` | off | one line per sample on stderr |

Environment equivalents (CLI wins): `NATIVIZER_MEASURE`, `NATIVIZER_JSON`,
`NATIVIZER_OBSERVE`, `NATIVIZER_IGNORE_START`, `NATIVIZER_MEASURE_INTERVAL`,
`NATIVIZER_FPS`, `NATIVIZER_FPS_MARKER`, `NATIVIZER_REPORT_DIR`,
`NATIVIZER_MANGOHUD_LIB`, `NATIVIZER_MANGOHUD_LOG_INTERVAL_MS`,
`NATIVIZER_NO_MANGOHUD`, `NATIVIZER_MEASURE_VERBOSE`. Both `--flag=value` and
`--flag value` are accepted for valued flags.

### Example text report (stderr, also `last-report.txt`)

```text
== nativizer measurement: swap · 87 samples · steady state 87.4 s (first 10.0 s ignored)
   fps        59.8 avg   51.2 worst second   16.7 ms avg frame   [mangohud]
   cpu game   2.31 cores (7.2% of 32)   38.6 CPU-ms/frame
   ram        2.4 GB RSS (7.5% of 32 GB)   2.1 GB PSS
   cpu        66.8 °C avg   71.9 °C max   3.61 GHz avg   [k10temp]
   gpu        41% busy   12.3 W avg   48.9 °C   [amdgpu]
   battery    21.8 W (discharging, 76%)   27.3 %/h   0.365 J/frame
   report     ~/.local/state/nativizer/measure/last.csv
== end of measurement
```

When a source is missing the line is replaced by a note *inside* the report,
for example `power: package power unavailable (RAPL energy_uj is root-only)`.
The report is printed even when the child crashed or was stopped by
`--timeout`; for a failed native attempt it is printed *before* the `exec`
fallback, with `outcome=fallback-…`.

### Example JSON (stdout with `--json`, also `last-report.json`)

```json
{
  "schema": "nativizer.measure/1",
  "tool": { "name": "nativizer", "version": "0.1.0" },
  "started_at": 1765540000,
  "mode": "swap",
  "host": { "arch": "x86_64", "cpus": 32, "kernel": "7.3.6-…",
            "cpu_model": "AMD Ryzen AI MAX+ 395 w/ Radeon 8060S" },
  "game": { "pid": 12345, "argv": ["…/jre/bin/java", "-jar", "Necesse.jar"],
            "exit": 0, "signal": null, "fallback": null },
  "window": { "duration_s": 97.4, "ignored_start_s": 10.0,
              "interval_s": 1.0, "samples": 87, "gaps": 0 },
  "sources": { "fps": "mangohud", "cpu_temp": "k10temp", "gpu": "amdgpu",
               "battery": "BAT0", "cpu_power": null },
  "metrics": {
    "fps":         { "unit": "fps",   "count": 87, "avg": 59.8, "min": 51.2,
                     "max": 60.1, "p50": 59.9, "p95": 60.0 },
    "cpu_cores":   { "unit": "cores", "count": 87, "avg": 2.31, "min": 1.80,
                     "max": 3.10, "p50": 2.28, "p95": 2.90 },
    "game_rss_mb": { "unit": "MB",    "count": 87, "avg": 2458, "min": 2410,
                     "max": 2530, "p50": 2455, "p95": 2510 },
    "game_ram_pct":{ "unit": "%",     "count": 87, "avg": 7.5, "min": 7.4,
                     "max": 7.7, "p50": 7.5, "p95": 7.7 },
    "cpu_temp_c":  { "unit": "C",     "count": 87, "avg": 66.8, "min": 63.0,
                     "max": 71.9, "p50": 66.5, "p95": 70.2 },
    "gpu_power_w": { "unit": "W",     "count": 87, "avg": 12.3, "min": 9.1,
                     "max": 15.0, "p50": 12.4, "p95": 14.2 },
    "battery_power_w": { "unit": "W", "count": 87, "avg": 21.8, "min": 20.9,
                     "max": 22.7, "p50": 21.8, "p95": 22.4 }
  },
  "derived": { "cpu_ms_per_frame": 38.6, "joules_per_frame": 0.365,
               "fps_per_watt": 2.74, "energy_wh": 0.53,
               "battery_pct_per_hour": 27.3 },
  "warnings": ["package power unavailable: /sys/class/powercap/intel-rapl:0/energy_uj is root-only"]
}
```

`argv` and paths are runtime artifacts (they can contain user paths); they are
never committed (see §9).

## 3. What is measured, and where it comes from

All values are sampled once per interval (default 1 s). "Proc" means the game's
process tree, discovered from the child PID each tick (`/proc/<pid>/task/*/children`,
falling back to a `/proc/*/stat` PPID scan). The tree matters because the game
may be launched through `env`/Steam reaper wrappers and FEX forks helper threads.

### Per-second metrics (written to `last.csv`)

| Column | Unit | Source (cheap path) | Notes |
| --- | --- | --- | --- |
| `t_s`, `wall_s` | s | monotonic clock + epoch | `wall_s` aligns with external logs |
| `game_pid`, `game_threads` | – | `/proc/<pid>/stat` | threads from `num_threads` |
| `game_cpu_cores` | cores | `/proc/<pid>/stat` `utime+stime`, summed over tree | Δticks/`HZ`/Δt; `HZ` via `sysconf(_SC_CLK_TCK)` |
| `game_cpu_user_cores`, `game_cpu_sys_cores` | cores | same, split | |
| `game_cpu_pct` | % | `game_cpu_cores / nproc × 100` | |
| `sys_cpu_pct`, `load1` | %, – | `/proc/stat`, `/proc/loadavg` | machine-wide context |
| `psi_cpu_some_pct` | % | `/proc/pressure/cpu` `total` µs | Δtotal/Δt, contention not just busy |
| `game_rss_mb` | MB | `/proc/<pid>/stat` `rss` pages, summed over the tree | resident memory; no extra open |
| `game_pss_mb` | MB | `/proc/<pid>/smaps_rollup` `Pss:` | approximate private+shared share; every 10th sample only |
| `game_ram_pct` | % | `game_rss_mb / MemTotal` | approximate share of physical RAM |
| `sys_ram_used_pct` | % | `/proc/meminfo` `MemTotal`/`MemAvailable` | machine-wide context |
| `game_read_mb_s`, `game_write_mb_s` | MB/s | `/proc/<pid>/io` `read_bytes`/`write_bytes` | block I/O deltas |
| `cpu_freq_mhz` | MHz | `/sys/devices/system/cpu/cpufreq/policy*/scaling_cur_freq` | mean over policies, weighted by `affected_cpus`; `max` kept too |
| `cpu_temp_c` | °C | hwmon/thermal, see below | |
| `soc_power_w` | W | RAPL `energy_uj` delta (÷Δt), or hwmon `power1_input` | may be unavailable (root-only) |
| `gpu_busy_pct` | % | `/sys/class/drm/card*/device/gpu_busy_percent` | AMD + msm; Intel often absent |
| `gpu_freq_mhz` | MHz | amdgpu hwmon `freq1_input`, Intel `gt_cur_freq_mhz`, devfreq | best effort |
| `gpu_power_w` | W | amdgpu hwmon `power1_average`/`power1_input` (µW) | APU ⇒ GPU domain only |
| `gpu_temp_c`, `gpu_junction_c` | °C | amdgpu hwmon `temp1`/`temp2` by label | `edge` / `junction` |
| `bat_power_w` | W | `power_now`, else `voltage_now × current_now` (sign-aware) | whole-device draw on handhelds |
| `bat_pct`, `bat_status` | %, word | `capacity`, `status` (`Discharging`/`Charging`/`Full`) | |
| `fps`, `frametime_ms` | fps, ms | MangoHud CSV or marker protocol (§4) | empty if unavailable |

Empty fields in the CSV mean "not available in this interval"; the report says
why.

### Sensor discovery (once at launch, then cached)

| Metric | Priority order | Fallbacks / notes |
| --- | --- | --- |
| CPU temperature | hwmon `k10temp` (Tctl/Tdie, AMD), `coretemp` / thermal zone `x86_pkg_temp` (Intel), `zenpower` | ARM: thermal zone whose `type` matches `cpu-thermal`, `soc-thermal`, `big*-thermal`, `little*-thermal`; `acpitz` only as a last resort, flagged as a poor proxy |
| CPU package power | RAPL package domain `/sys/class/powercap/intel-rapl:*/energy_uj` (delta, wrap at `max_energy_range_uj`), `zenpower`/`amd_energy` hwmon `power*_input` | `energy_uj` is `0400 root` on many distros (verified on this host) → warn once, disable; **no root escalation** |
| GPU busy | `/sys/class/drm/card*/device/gpu_busy_percent` (amdgpu, msm/Freedreno) | Adreno via `kgsl-3d0/gpubusy` if the DRM file is absent; Intel i915/xe: unavailable → omit |
| GPU power | amdgpu hwmon `power1_*` | Intel/ARM: unavailable → omit (battery covers system draw) |
| GPU clock | amdgpu hwmon `freq1_input`; Intel `gt_cur_freq_mhz`; `/sys/class/devfreq/*/cur_freq` | |
| Battery | `/sys/class/power_supply/*` with `type=Battery` | any name (`BAT0`, `battery`, `macsmc-battery`, …); AC via `type=Mains` `online` |
| System CPU | `/proc/stat` | |
| PSI | `/proc/pressure/{cpu,io,memory}` | optional; older kernels lack it |

### Verified on the current host (Ryzen AI MAX+ 395 / Radeon 8060S)

| Signal | Path | State today |
| --- | --- | --- |
| GPU busy | `/sys/class/drm/card0/device/gpu_busy_percent` | ✅ readable |
| GPU power | `hwmon8` (`amdgpu`) `power1_average` | ✅ µW, ~15.7 W idle |
| GPU temp / clock | `hwmon8` `temp1_input` (`edge`), `freq1_input` (`sclk`) | ✅ |
| CPU temp | `hwmon9` (`k10temp`) `temp1_input` (Tctl) | ✅ |
| CPU freq | 32 × `cpufreq/policy*/scaling_cur_freq` | ✅ (one policy per CPU here) |
| CPU package power | `/sys/class/powercap/intel-rapl:0/energy_uj` | ❌ `-r--------` (root-only) → warning |
| Battery | `BAT0` (`power_now` reads 0 on AC) | ⚠️ desktop is on AC; V/I available |
| PSI | `/proc/pressure/cpu` | ✅ |
| MangoHud | not installed in the image yet (§10) | ❌ → add `mangohud` |

This is deliberately the cheapest possible set: no `sensors`, `radeontop`,
`intel_gpu_top`, `turbostat`, `drm_info` or `perf` invocations (spawning a
monitor costs more than the whole sampler), and nothing needs root except the
optional RAPL package domain.

## 4. FPS: what is actually cheap to observe

There is no portable, read-only "frames per second" file in `/proc` or
`/sys`. The compositor knows the presented frame rate, but:

* **`mangoapp` cannot be used as a source.** It receives gamescope's frame
  timings over a SysV message queue (`ftok("mangoapp", 65)` + `msgrcv`) that
  gamescope fills. It is a single-consumer queue: a second reader would steal
  messages from the HUD. (Newer gamescope does expose a passive text pipe — see
  §4.0.)
* **DRM vblank counts are the panel refresh rate, not the game's.** They do not
  show dropped/duplicated frames.
* **In-process hooks (MangoHud or an engine-specific counter) are the only
  honest cheap source.** MangoHud already implements the hook for GL/Vulkan on
  x86_64 and ARM64 and can write a 1 Hz CSV without displaying anything.

### 4.0 Preferred on SteamOS: the gamescope stats pipe

SteamOS's gamescope (`--backend openvr/wayland --mangoapp`) publishes its own
stats on a FIFO: `$XDG_RUNTIME_DIR/gamescope-stats` is a symlink to
`gamescope.<random>/`, and `stats.pipe` delivers lines like

```text
fps=179.964005
focus=1169040
```

about once per second. `nativizer --fps=gamescope` (and `auto` on SteamOS) opens
it `O_NONBLOCK`, keeps a partial-line buffer, and:

* treats `fps` as stale after ~3 s without a line;
* only uses `fps` while `focus` equals `SteamAppId`/`SteamGameId` (when either
  is set). For non-Steam windows `focus=0` and the value is the compositor's
  present rate, not the app's — the report then carries a warning instead of a
  misleading number;
* records `focus_appid`/`focus_pct` in the report and prints a `focus` line.
  Caveat (seen on the Steam Frame): a game started with `steam -applaunch` from
  an ssh session can leave `focus=0` (the window never takes compositor focus),
  so the FPS value stays suppressed. A/B measurements should use a launch from
  Game Mode (or a focused window) so `focus=<appid>` is real.

Multiple readers are fine (it is a broadcast, not the single-consumer
mangoapp queue), and nothing is injected into the game.

### 4.1 Secondary: MangoHud CSV logger (opt-in injection)

MangoHud's overlay library computes frametimes in the game process and its
`Logger` writes one CSV row per `log_interval` with, depending on version:

```text
fps, frametime, cpu_load, [cpu_power,] gpu_load, cpu_temp, gpu_temp,
gpu_core_clock, gpu_mem_clock, gpu_vram_used, gpu_power, ram_used,
[swap_used,] [process_rss,] [cpu_mhz,] elapsed
```

This is read with the same cheap-file budget as `/sys`. `nativizer` uses only
`fps`, `frametime` and `elapsed` from it: MangoHud collects the other columns
(e.g. `cpu_power`) only when the matching HUD element is enabled, so they are
version- and config-dependent. Power, temperatures and loads stay our own
`/sys` sampler's job — one source of truth across AMD, Intel and ARM — and any
extra CSV columns are tolerated and ignored. Version drift (0.6.9 vs 0.8.x) is
handled by mapping columns **by header name**, never by position.

What `nativizer` does when the FPS source is `mangohud`:

1. **Find the library** (first hit wins):
   `NATIVIZER_MANGOHUD_LIB`; `libMangoHud_shim.so` (newer single entry point);
   otherwise `libMangoHud_dlsym.so:libMangoHud.so` (0.6.x, which needs the dlsym
   shim preloaded first — verified on Ubuntu noble); otherwise
   `libMangoHud.so`. Directories searched:
   `{/usr/lib,/usr/lib64,/usr/local/lib}/…/mangohud/` and the multiarch
   `lib/<triplet>/` dirs; `$HOME/.local/lib/mangohud/`.
2. **Verify the architecture** by reading the ELF header (`e_machine`: `0x3E`
   = x86-64, `0xB7` = AArch64; `EI_CLASS` = 64-bit). A mismatch is a warning
   and FPS stays off — this is what prevents a 32-bit lib from being preloaded
   into a 64-bit JVM, or an ARM64 lib into an x86 process under FEX.
3. **Prepare the environment** for the child:
   * `MANGOHUD=1`;
   * `LD_PRELOAD` += the preload chain. In swap mode this happens *after*
     `LD_PRELOAD`/`LD_LIBRARY_PATH` sanitising; in observation mode the existing
     entries are preserved and ours is appended.
   * `MANGOHUD_CONFIG` — merge, do not clobber: split the existing comma list,
     remove the keys we own, then append
     `no_display=1,log_interval=1000,autostart_log=1,log_duration=0,output_folder=<run_dir>`
     (`no_display` is added/removed only when *we* injected the library; if the
     user already had MangoHud loaded, their HUD settings are left alone).
     `log_interval` is milliseconds; `0` would disable logging, so it is
     validated.
4. **Read the CSV**: MangoHud creates `<run_dir>/<program>_<date>_<time>.csv`
   ~1 s after the first frame. Keep a file offset, read only complete appended
   lines, map by header, feed `fps`/`frametime_ms` into the current sample.
   `log_interval=1000` matches the sampler; `NATIVIZER_MANGOHUD_LOG_INTERVAL_MS`
   may lower it for detailed runs.
5. **Fail soft**: if no CSV appears within 5 s, disable the source, warn
   `mangohud: no log file (driver/version?)` once, and finish the report with
   `fps_source=null`. No retry loop, no process spawning.

Injection is a deliberate, documented perturbation: one preload library and a
1 Hz logger. The report always names the source, and `--fps=off` provides the
untouched baseline. `NATIVIZER_NO_MANGOHUD=1` is the same as `--fps=off` for
the injection step (marker parsing, if configured, still works).

### 4.2 Fallback: in-band FPS markers

For the sim, CI and any engine that can count its own frames, `nativizer`
parses child output lines of the form

```text
SIM_FPS 59.8
SIM_FPS=59.8
```

using the prefix from `--fps-marker=PREFIX` / `NATIVIZER_FPS_MARKER`
(case-sensitive; first decimal number after the prefix). Marker parsing reuses
the existing `pump_stream` threads, so there is no extra pipe or process. The
sim prints one `SIM_FPS <measured>` line per second while rendering (headless
runs simply never print it). This path works under qemu and on CI with no
graphics hooks at all, and it is the deterministic fixture for unit tests.

### 4.3 Unavailable is a valid answer

With `--fps=off`, or no host-arch MangoHud and no marker, the report contains
`fps: null` and a one-line reason. CPU, memory, power, temperature and energy
per second are still reported — on the FEX baseline (an x86_64 game under FEX)
an ARM64 MangoHud is intentionally *not* injected, so `fps` will usually be
unavailable there; the report says so instead of guessing.

### 4.4 Not doing: reading `mangoapp` or gamescope

Documented here so it does not get attempted: mangoapp's queue is destructive
to read, mangoapp's log-session control (`mangohudctl set log_session …`) would
hijack the user's HUD logger and writes to an uncontrolled directory, and
gamescope has no supported passive stats socket. If a first-party gamescope
stats interface appears, it can be added as another `FpsSource` behind the same
interface with zero changes to the report code.

## 5. Sampling & lifecycle

### 5.1 One loop, no sampler thread

The existing supervisor already polls `try_wait()` every 50 ms. The sampler is
driven from that same loop:

```text
spawn child
  sampler = Sampler::new(opts, child_pid, report_facts)   // discovery + first sample
  loop every 50 ms:
      if stop_requested (SIGTERM/SIGINT/SIGHUP) -> terminate child tree, break
      if child exited -> break
      if now >= next_tick -> sampler.tick(now)
  sampler.finish(outcome) -> summary
  write CSV/TXT/JSON, print, update last-run.log
```

No extra thread, no timerfd, no `tokio`. This keeps the process/teardown model
identical to the Phase 1.5 supervisor (PDEATHSIG, 50 ms poll, marker threads).

### 5.2 Sample mechanics

* First tick initialises counters (CPU ticks, RAPL/battery energy, I/O bytes);
  rates are only produced from the second tick. The first CSV row has empty
  rate columns.
* `Δt` is measured with `Instant`; `dt > 5 × interval` (suspend/resume,
  debugger pause, VM migration) or a wall-clock jump is treated as a **gap**:
  rates for that interval are dropped and `gaps` is incremented, so a resumed
  handheld does not poison the averages.
* Process tree: BFS from the spawned PID each tick via
  `/proc/<pid>/task/<tid>/children`; a `/proc/*/stat` PPID scan is the fallback
  when the `children` files are unavailable. Cap at 64 processes. CPU is summed
  over the tree; RSS/PSS/IO come from the largest member (the JVM).
* `HZ` for `/proc/pid/stat` ticks comes from `sysconf(_SC_CLK_TCK)` (extern C,
  no crate). If a value looks implausible (negative delta, > `nproc × dt`), the
  sample is rejected with a warning and the average uses the remaining ones.
* PSS (`smaps_rollup`) is read every 10th tick (≈ 10 s); it is the one file
  that can cost a millisecond on a large JVM.
* Sensor reads are all "open, read ≤ 64 bytes, parse, close" against cached
  paths. Discovery runs once; a path that fails twice is disabled for the rest
  of the run (no repeated EACCES noise).

### 5.3 Cost and bounds

| Concern | Budget | Enforcement |
| --- | --- | --- |
| Per-tick time | ≤ 2 ms/s (0.2 % of one core) | `sample_cost_ms` tracked (max + avg) and shown with `--verbose` |
| Memory | ≤ 4 MB | running sums + a bounded ring (3600 samples) per metric for percentiles |
| Disk | ≤ ~2 MB/h | 1 Hz CSV (~300 B/row); MangoHud run dirs pruned to the newest 5 |
| Startup | ≤ 1 ms added | one `readdir` of `/sys/class/hwmon` + `/sys/class/power_supply`, one `readdir` of `/sys/class/drm` |

### 5.4 Shutdown and signals (important)

Today `timeout -s TERM …` kills the wrapper, which dies before printing
anything (the game dies via `PR_SET_PDEATHSIG`). Measurement must survive that:

* Install handlers for `SIGTERM`, `SIGINT`, `SIGHUP` (`signal(2)` into an
  `AtomicBool`; async-signal-safe). On stop: forward `SIGTERM` to the child
  tree, wait up to 5 s, then `SIGKILL`; mark `outcome=terminated signal=15`,
  emit the report, exit 143 (TERM) / 130 (INT).
* `PR_SET_PDEATHSIG` stays for `SIGKILL`-style deaths. In that case no final
  report is printed, but the CSV and the periodic checkpoint (§7.3) remain.
* The child's exit code is mirrored as today; measurement never changes the
  launch verdict.

## 6. Summary statistics and derived metrics

The summary covers only the **steady-state window**: samples with
`t_s >= ignore_start` (default 10 s). If the run is shorter than the window,
the summary says `window=startup (run shorter than warm-up)` and still reports
the data — a 4 s crash is useful data, just not a steady-state claim.

Ten seconds is a default for the sim and quick checks; a real game's menu and
save load can take much longer, and averaging them in understates steady-state
performance. Set `--ignore-start` past the load (30–60 s for Necesse) for an
A/B run. The CSV keeps every sample, so a run can be re-summarised later without
relaunching.

For every metric series (fps, cpu_cores, cpu_pct, cpu_temp, cpu_freq, gpu_busy,
gpu_power, soc_power, battery_power, rss, pss, ram_pct, sys_ram_used, psi_cpu):
`count`, `avg`, `min`, `max`, `p50`, `p95` (plus `p99` for fps). Empty series
are `null`, never zero.

Derived values (computed only when both inputs exist; otherwise `null`):

| Metric | Formula | Why it matters |
| --- | --- | --- |
| `cpu_ms_per_frame` | `1000 × avg(cpu_cores) / avg(fps)` | CPU cost of one frame, comparable across GPUs |
| `joules_per_frame` | `avg(power_w) / avg(fps)` | the headline "energy per frame" |
| `fps_per_watt` | `avg(fps) / avg(power_w)` | higher is better |
| `energy_wh` | `∫ power dt` over the window | integrates counters when available (more accurate than sampling watts) |
| `battery_pct_per_hour` | `Δcapacity% / Δt × 3600` | handheld battery life at this load |
| `fps_worst_second` | `min(fps)` over 1 s windows | labelled *worst second*, not 1% low |
| `fps_low_1pct_window` | 1st percentile of the 1 s FPS series | explicitly a *window* statistic |
| `stalled_s` | count of rows with `fps ≤ 0` | load screens/pauses, excluded from avg |

**Power basis** for `joules_per_frame` is chosen in this order and recorded in
`sources`/`derived`:

1. `battery` — whole-device draw while discharging (most meaningful on a
   handheld; includes screen and RAM);
2. `soc+gpu` — RAPL package plus the GPU domain (desktop/AC, both readable);
3. `gpu` — GPU domain only (last resort; `power_basis=gpu`, flagged).

Averaging is time-weighted (each sample represents its own `Δt`), not a plain
mean of rows, so a dropped/gap sample does not bias the result.

## 7. Files, formats and storage

### 7.1 Locations

Default root: `$XDG_STATE_HOME/nativizer/measure/` (fallback
`~/.local/state/nativizer/measure/`), overridable with `--report DIR` or
`NATIVIZER_REPORT_DIR`.

| File | Written | Contents |
| --- | --- | --- |
| `last.csv` | incrementally, 1 Hz | the per-second series (below) |
| `last-report.txt` | at exit / on stop | the text summary, identical to stderr |
| `last-report.json` | checkpoint every 15 s, final at exit | the JSON report (`"complete": false` for checkpoints) |
| `mangohud/<epoch>/…csv` | by MangoHud | raw logger output for the run (pruned to the newest 5 dirs) |

`~/.local/state/nativizer/last-run.log` also gains `measure_*` facts
(`measure_report`, `measure_csv`, `measure_window_s`, `measure_samples`,
`measure_fps_avg`, `measure_fps_worst`, `measure_cpu_cores_avg`,
`measure_cpu_temp_max_c`, `measure_gpu_power_avg_w`,
`measure_battery_power_avg_w`, `measure_joules_per_frame`,
`measure_warnings`) so the existing Steam-facing log remains the one place to
look.

### 7.2 CSV schema

Header line, then one row per tick; `-` is never used — an unavailable value is
an empty field. Decimal point `.`, no thousands separators, no quoting needed
(no field contains a comma). The header is a single line in the file:

```text
t_s,wall_s,game_pid,game_threads,game_cpu_cores,game_cpu_user_cores,game_cpu_sys_cores,game_cpu_pct,sys_cpu_pct,load1,psi_cpu_some_pct,game_rss_mb,game_pss_mb,game_ram_pct,sys_ram_used_pct,game_read_mb_s,game_write_mb_s,cpu_freq_mhz,cpu_temp_c,soc_power_w,gpu_busy_pct,gpu_freq_mhz,gpu_power_w,gpu_temp_c,gpu_junction_c,bat_power_w,bat_pct,bat_status,fps,frametime_ms
```

`t_s` is seconds since spawn (monotonic), `wall_s` epoch seconds. The header is
stable; new metrics are appended, never reordered.

### 7.3 Checkpoints vs. final report

A hard kill (SIGKILL, Steam force-quit, OOM) cannot run the exit path. The
sampler therefore rewrites `last-report.json` every 15 s with
`"complete": false`, and once at exit with `"complete": true` plus the text
report. CSV rows are flushed as they are written. A user who force-quits still
has a report that covers everything up to the last checkpoint, and a CSV that
is complete up to the kill.

### 7.4 `nativizer report`

```bash
nativizer report            # print last-report.txt (or a fallback rendering)
nativizer report --json     # print last-report.json verbatim
```

Exit 0 if a report exists, 1 otherwise. It reads the default state dir; use the
same `--report DIR` to point it elsewhere. Useful on a handheld over SSH and in
`tools/target` collection (see §10).

## 8. Mode integration

| Mode | Measurement | Substitution | Early-failure fallback |
| --- | --- | --- | --- |
| `inspect-only` (x86_64 default) | on: spawn + supervise + measure | none; argv and env are the original command (plus MangoHud only if FPS is enabled) | none — markers are recorded, never acted on |
| `observe` (new `--observe`, aarch64 FEX baseline) | same as inspect | none | none |
| `already-native` | same as inspect | none | none |
| `swap` (aarch64 default / forced) | on | JVM + natives as today | yes; the failed attempt is measured and reported *before* `exec` |
| `fallback-*` (decision made before spawn) | no child, no report beyond a zero-sample note | – | `exec` original |

Specific contracts:

* **Observation + measurement still runs the exact command.** No `LD_PRELOAD`
  stripping, no `LD_LIBRARY_PATH` change, no JVM replacement. The only additions
  are those explicitly requested by measurement (`MANGOHUD*` + preload when
  `--fps` enables it). `--no-measure` keeps the old pure `exec`.
* **Swap fallback:** on an early failure marker/non-zero exit, the summary is
  written and printed first, with `outcome=fallback-<reason>` and
  `window=startup` when the run was shorter than `--ignore-start`; then the
  existing `exec` fallback runs. The fallback process itself is **not**
  measured (it is Steam's original command, and `exec` replaces the wrapper).
* **`--ignore-start`** applies to the summary only; the CSV keeps every sample.
  `--ignore-start=0` summarises from the first second.
* **`--json` stream contract:** the child's stdout is forwarded to *stderr* so
  stdout carries exactly one JSON object. The existing `nativizer: key=value`
  facts and `--verbose` lines already go to stderr. Scripts that tee output
  (e.g. `bin/run-necesse.sh`) keep working; use `last-report.json` if a file is
  preferred.
* **Exit codes** are unchanged: child code mirrored, 143/130 after a forwarded
  TERM/INT, fallback reasons as today. A report failure never changes the code;
  it adds a warning to stderr and `last-run.log`.
* **A/B recipe:** on aarch64, `--observe` (x86 depot JRE under FEX) vs. default
  (native swap) produce the same report schema, so the delta is a `jq`/CSV
  subtraction. On Intel, `--measure` vs `NATIVIZER_FORCE_SWAP=1 --measure`
  exercises the same code on one architecture.

## 9. Privacy

* Reports are **runtime artifacts** and live under `~/.local/state/nativizer/`
  or a caller-chosen `--report` dir. They are never committed; `artifacts/` is
  already git-ignored.
* The JSON includes `argv`, `game_dir` and CPU/kernel strings. Those may contain
  a user path (e.g. `-datadir /home/<user>/…`), which is PII-adjacent; keep
  captured reports out of docs and issues, same rule as the game's own log.
* Unit-test fixtures are synthetic (fake hwmon strings, fake MangoHud CSV).
  Never copy a real report into `swapper/src/` tests.
* Steam identity is never read: no `/proc/<pid>/environ` dump of
  `SteamAppId`-adjacent data is needed, and the sampler never opens the game's
  log. `tools/check-no-pii.sh` is unaffected.

## 10. Implementation plan (files and functions)

### 10.1 New module: `swapper/src/measure.rs`

Everything measurement-related lives here; `launch.rs` only drives it.

```text
pub(crate) struct Options { enabled, json, observe, ignore_start, interval,
                            fps: FpsMode, fps_marker, report_dir, verbose }
pub(crate) fn parse_leading(args: &[String]) -> io::Result<(Options, Vec<String>)>
    // consumes only recognised flags at the front; first non-flag starts the command

pub(crate) struct Sampler { ... }
impl Sampler {
    fn new(opts, child: u32, facts: &mut Report) -> Sampler   // discovery, first tick
    fn tick(&mut self, now: Instant)                          // called by supervise()
    fn note_marker(&mut self, line: &str, at: Duration)       // from pump_stream
    fn checkpoint(&mut self)                                  // every 15 s
    fn finish(self, outcome: &Outcome) -> Summary
}

struct Sensors { cpu_temp, soc_power, gpu, battery, ac, psi, ... }  // cached paths
fn discover_sensors(facts: &mut Report) -> Sensors
pub(crate) struct MangoHudPlan { preload: String, config: String, run_dir, injected }
fn find_mangohud_preload(host_arch) -> Option<String>            // + ELF check
fn merge_mangohud_config(existing, injected, out, interval_ms) -> String
fn elf_matches_host(path, host_arch) -> bool

// pure parsers, each unit-tested with a fixture string:
parse_proc_stat, parse_children, parse_io, parse_pressure, parse_stat_cpu,
parse_loadavg, parse_cpufreq, parse_hwmon_temp, parse_power_supply,
parse_rapl_energy, parse_mangohud_header, parse_mangohud_row,
parse_marker_line, summarize(series, window), render_text(summary),
render_json(summary), csv_header(), csv_row(sample)
```

Std-only additions: `sysconf(_SC_CLK_TCK)` and `signal()` via `extern "C"` —
both already the pattern used for `prctl` in `launch.rs`. No new crate.

### 10.2 Changes to `launch.rs`

* `run_command` takes the parsed `measure::Options`, installs the stop-flag
  signal handlers once, and passes the sampler into the supervisor.
* `choose_mode` gains an `observe` argument: `observe=true` always returns
  `Mode::Inspect` (recorded as `observe=forced`); it is how the aarch64 FEX
  baseline is measured.
* Refactor `launch_swapped` into one `spawn_supervised(argv, java_override,
  env_policy, measure)`:
  * `Mode::Inspect`/`AlreadyNative`: `java_override=None`, env untouched;
  * `Mode::Swap`: `java_override=Some(resolved)`, env sanitised + MangoHud;
  * both share pipes, marker threads, PDEATHSIG, the 50 ms loop, sampling and
    the exit-code mapping. Only the swap call site may fall back.
* `pump_stream` gains the marker feed (`Arc<Mutex<...>>` or a channel-free
  atomic slot); failure markers keep their current behaviour (swap only).
* Before spawning: build the child env (if measuring) — MangoHud discovery,
  preload/`MANGOHUD*`, and the report's `fps_source` fact.
* After the loop: `sampler.finish(...)` → write CSV/TXT/JSON (or checkpoint),
  print text to stderr / JSON to stdout, add `measure_*` facts, `report.sync()`,
  then fall back or return the exit code.

### 10.3 `main.rs`

* Parse leading measurement flags before the existing dispatch, so
  `nativizer --measure --json %command%` works; `--observe`, `--fps…`,
  `--ignore-start…`, `--interval…`, `--report…`, `--verbose`. `cmd_run` accepts
  the same flags before its `--`. `--observe` wins over `NATIVIZER_FORCE_SWAP`.
* Add the `report [--json]` subcommand (reads the state dir, no game involved).
* Update `usage()`: measurement block, defaults, environment, report paths.

### 10.4 Scripts, recipes, environment

* `Justfile`: `just measure-intel [SECS]`, `just measure-swapped [SECS]`,
  `just measure-sim`, `just report`; extend `just test` with a headless
  measurement smoke test.
* `bin/run-necesse.sh`: `--measure` and `--ignore-start SECS` (export
  `NATIVIZER_MEASURE=1` / `NATIVIZER_IGNORE_START=…`), print the report paths
  after the verdict; keep `--no-install`, `--dry-run`, `--nativizer` semantics.
* `.devcontainer/Dockerfile`: add the Ubuntu `mangohud` package (0.6.9.1 on
  noble; x86_64 only, for validating the CSV reader/injection). Autodiscovery
  finds `/usr/lib/x86_64-linux-gnu/mangohud/libMangoHud.so`; document
  `NATIVIZER_MANGOHUD_LIB` for other layouts. Do **not** add MangoHud to
  `just test` (needs a GL context).
* `probes/necesse-sim`: print `SIM_FPS <measured>` once per second in the
  render loop (not headless) so the marker path and `just measure-sim` are
  real. No CLI change required.
* `tools/target`: `launcher-run` copies `<state>/measure/last.csv` and
  `last-report.json|txt` into `artifacts/target/<ts>-launcher-run/` when present;
  add `MEASURE=1` to the remote run environment (default off until a game runs
  on the device).
* Docs: `doc/user-guide.md` "Measurements" section (what is measured, files,
  `nativizer report`, privacy, `--fps` caveats), `doc/plans/build-and-test.md`
  commands/expected output, `README.md` one paragraph.

### 10.5 Suggested implementation order

1. `measure.rs` pure parsers, summary maths and renderers with unit tests
   (no integration yet) — `cargo test` green.
2. Sampler + CSV/TXT/JSON + `nativizer report`; wire it into the existing swap
   path only (the supervisor already exists there).
3. Observation/`--observe` supervision, stop-flag signal handling, periodic
   checkpoints, `--no-measure` escape hatch.
4. MangoHud discovery/injection/CSV reader, `mangohud` in the devcontainer,
   `SIM_FPS` in the sim; validate FPS on the real depot.
5. Justfile/scripts/docs, `just test` smoke assertion; on-device sensor and
   FEX-vs-native A/B validation when the Odin 3 is available.

Each step is independently shippable; steps 1–3 already answer the CPU/memory
and exit-report requirements even where no sensor or MangoHud exists.

## 11. Tests and validation

### 11.1 Unit (cargo, no root, fixture strings)

* `/proc/pid/stat` with a `comm` containing spaces/parens; tick/HZ maths;
  negative-delta rejection.
* `/proc/pressure/cpu`, `/proc/stat`, `/proc/loadavg`, `/proc/pid/io`,
  `/proc/pid/smaps_rollup` fixtures.
* power_supply: `power_now`; `voltage_now × current_now`; charging sign;
  missing files.
* hwmon: millidegree parsing, label selection (`Tctl`, `edge`, `junction`),
  RAPL wrap at `max_energy_range_uj`, EACCES → disabled + warning.
* cpufreq weighting by `affected_cpus`.
* MangoHud CSV: header-driven mapping for 0.8.x and 0.6.9 headers, missing
  columns, CRLF, partial trailing line.
* marker parsing (`SIM_FPS 59.8`, `SIM_FPS=59.8`, unrelated lines).
* summary: ignore window, short-run (`startup`) path, fps ≤ 0 excluded,
  percentile ring bound, time-weighted means, gap handling.
* JSON rendering: escaping, `null` for empty series, `complete` flag.
* CLI: `--ignore-start=10`, leading flags vs. command, `--` handling,
  `--no-measure`, unknown-flag errors.
* ELF machine check on synthetic header bytes.

### 11.2 `just test` addition (headless, no display)

```bash
swapper/target/release/nativizer --measure --json --ignore-start=0 --fps=off \
  run -- java -cp '{{sim_dist}}/lib/*' nativizer.sim.NecesseSim \
  --headless --no-steam --no-audio --seconds 2 \
  | jq -e '.schema == "nativizer.measure/1" and .metrics.game_rss_mb.count > 0'
```

Plus: a `--no-measure` run creates no `last.csv`; the child exit code is
preserved; the `last.csv` header matches §7.2.

### 11.3 Integration / manual

| Scenario | Expected |
| --- | --- |
| sim with display, `--fps=marker --fps-marker=SIM_FPS` | `fps.avg ≈ --fps` value, `sources.fps=marker` |
| real depot on Intel, `NATIVIZER_MEASURE=1 just run-n-intel 60` with MangoHud | fps/temps/gpu power populated, ~60 CSV rows, report on exit |
| forced host-JVM swap, same command | same schema, `mode=swap`, Steamworks still ok |
| `--crash-early` through nativizer | `window=startup`, `outcome=fallback-early-exit`, report printed before fallback |
| `timeout -s TERM 20 nativizer …` | report printed on TERM, no orphan; exit semantics preserved |
| sensors absent (qemu, minimal `/sys`) | report with warnings; exit code unchanged |
| `--json` with a chatty child | stdout parses as one JSON object; child text on stderr |
| 1 h run (or simulated ring test) | bounded memory/file size, no growth |
| ARM64 on device | battery watts/temps/busy as available; `--observe` vs swap A/B; qemu validates parsing only |
| battery vs AC | battery basis while discharging; AC falls back to RAPL/GPU or warns |

### 11.4 Definition of done

Implementation, unit tests, `just test` green, one real Intel depot run with
FPS, one fallback run, one `--timeout` run that still produces a report, docs
updated, and the memory bank's next steps pointing at the on-device A/B.

## 12. Acceptance criteria

- [x] `nativizer --measure --json run -- <sim>` emits one valid JSON object on
      stdout; `jq` assertions in `just test` pass.
- [x] `--no-measure` reproduces the Phase 1.5 behaviour exactly (observation
      `exec`, no measurement files).
- [x] Real Necesse on Intel: report has fps, CPU cores, approximate game RAM
      (RSS/PSS and % of physical), CPU/GPU temperature, GPU power or battery
      watts (whichever exists), and a persisted CSV.
- [x] `timeout` and window-close stops leave a final report; no orphaned game
      process. (Steam force-quit relies on the 15 s checkpoint.)
- [x] Missing sensors/permissions produce warnings and never fail the launch.
- [x] Sampling cost and state size within §5.3 budgets.
- [x] Fallback attempts are reported before `exec`, with the failure reason.
- [x] ARM64 build cross-compiles and the sampler runs under qemu (`--observe`
      + `/bin/sleep` produced a complete aarch64 report).
- [ ] On-device sensors/battery/GPU busy verified when the Odin 3 is available.
- [x] No PII in fixtures/commits; `tools/check-no-pii.sh` and `just test` green.

## 13. Risks and open questions

| Risk | Impact | Mitigation |
| --- | --- | --- |
| MangoHud missing / wrong arch / Flatpak path | no FPS | arch-checked discovery, `NATIVIZER_MANGOHUD_LIB`, marker protocol, explicit `fps=null` |
| MangoHud version differences | parser breaks | header-driven mapping, 0.6.9 + 0.8.x tests |
| Injecting MangoHud perturbs the run | skewed A/B | source recorded, `--fps=off` for clean baselines, injection is one preload + 1 Hz logger |
| `MANGOHUD_CONFIG` already set by the user | HUD/log settings conflict | merge only our keys; leave display settings alone when MangoHud was already loaded |
| RAPL root-only (verified here) | no package watts | no root escalation; battery or GPU power; warning |
| ARM sensor layout unknown | missing battery/temps/busy | discovery by type/label, graceful `null`, verify on device |
| Battery counters in µW vs µA, sign, charging | wrong watts | sanity checks, `status` gating, basis recorded |
| Process-tree/`HZ` assumptions | wrong CPU numbers | tree BFS, `sysconf`, rejection + warning |
| Suspend/resume gaps | skewed averages | gap detection, skipped rates |
| Observation mode now spawns instead of `exec` | signal/stdio/process-tree semantics change | shared supervisor, TERM/INT/HUP forwarding, `--no-measure` escape hatch, tests |
| `--json` diverts child stdout | scripts expecting stdout break | documented stream contract; `last-report.json` alternative |
| Steam hides stderr | user never sees the report | persisted files + `nativizer report`; document |
| Two games at once | `last.*` collision | last-run semantics (most recent wins), per-run `--report` dir; multi-instance naming is an open question |
| PII in `argv`/paths | leaks in shared reports | runtime-artifact rule, no committed fixtures |

Open questions to settle during implementation:

1. Should observation-mode measurement stay default-on for *every* x86_64
   launch, or only when `SteamClientLaunch=1`/`--measure`? (Plan default: on,
   with `--no-measure` as the escape hatch.)
2. Do we want a `--keep` archive of per-run CSV/JSON history, or is
   `last.*` + external copy enough? (Plan default: `last.*` only.)
3. Is `mangohud` 0.6.9.1 good enough for devcontainer validation, or should the
   image build MangoHud 0.8.x from source? (Plan default: distro package; the
   parser is version-tolerant.)
4. Should `joules_per_frame` prefer battery or RAPL on a handheld that exposes
   both? (Plan default: battery while discharging — it is the user-visible
   number.)

## 14. Out of scope for this phase (future)

* True per-frame timing and real 1% lows (needs an in-process hook or an engine
  that can dump raw frametimes).
* FEX translation statistics (`/dev/shm/fex-<pid>-stats`, SMC faults,
  softfloat) as an A/B signal — a natural follow-up for the FEX baseline.
* Per-core frequency residency, thermal-throttle counters, `drm_info` scanout
  verification and `mangoapp` CSV capture.
* Automatic benchmark orchestration (launch FEX, then native, then diff) and
  upload/report sharing.
* Measuring `--via-steam` launches (no wrapper in the process tree).
* A GUI/HUD integration; the textual report and `nativizer report` are the
  user interface for this phase.
