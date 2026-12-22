# tools/scratch — one-off investigation scripts (kept on purpose)

Scripts written to answer one question during a debugging session. They are **not** part of any build or
test, but they are kept in git because the technique is usually reusable — write new ones here instead of
leaving them in `/tmp`.

Conventions:

- Name: `<area>-<what>.sh|py`, the area being the thing under test (`mesa-`, `eden-`, `wine-`, `fex-`, `mac-`…).
  The older flat one-off scripts directly in `tools/` follow the same idea (they predate this directory).
- A header comment names the evidence it produced (the log line, the crash report, the run). A script that
  answers nothing in particular does not belong here.
- Binaries, cores, logs and run output do **not** go here — those live under `artifacts/` (git-ignored).
- Real tooling lives elsewhere: `tools/` (`check-no-pii.sh`, `target/`, the `*-build.sh` scripts),
  `mac-experiment/tools/` (`nms.sh`, `run-nms.sh`, `symbolize.py`, `build-machlator.sh`, `build-vela-fsr4.sh`).

## Mach-O / arm64 / core-dump triage

| Script | What it does |
| --- | --- |
| `macho_xref.py` | Find where a string is referenced in a Mach-O arm64 slice, and disassemble around it: `./macho_xref.py <macho> "<needle>"` |
| `macho_stubs.py` | Resolve `__stubs` addresses to imported symbol names: `./macho_stubs.py <macho>` |
| `disarm2.py` | Disassemble a Mach-O region, naming import stubs and string operands: `./disarm2.py <macho> 0xADDR N` |
| `disasm_macho.py` | The earlier, simpler version of `disarm2.py` (no stub/string naming) |
| `gcscan.py` / `gcscan2.py` / `gcscan3.py` | List the ObjC selectors (`__objc_methname`) and the undefined symbols a game's arm64 Mach-O uses — written to find what No Man's Sky looks for on a controller (`gcscan3.py` is the last of the three) |
| `gcspec.py` | Which controller *types* a game knows: its spec/metadata files, gainput HID parsers, identity strings |
| `gcstr.py` | Whether a game's own strings contain Steam's glyph paths / style names (who loads `controller_base/*.png`) |
| `diag_gckind.py` / `diag_gckind2.py` | Machlator-side diagnostic: log the `-isKindOfClass:` chain a game uses to decide a pad's type |
| `sym.py` | Symbolize fixed (module, offset) frames against Mach-O images through `mac-experiment/tools/symbolize.py`; `MLR_BIN_DIR=…` overrides the image directory (the default is that investigation's `/tmp/lens/bin`) and the `frames` list is that crash's — edit it for another |
| `readcore.py` | Read a mapped address out of an ELF core dump (`MLR_CORE=<core> ./readcore.py 0xADDR N`); it also provides the `read(va, n)` that `disarm.py` / `extract.py` import. The 1.8 GB core it was written for is not in the repo — `tools/core-dump-map.py` is the general version |
| `disarm.py` / `extract.py` | Disassemble / dump the bytes at an address in that core |
| `pfdis.py` / `pfdump.py` | Scan / dump the PlayFab Party macOS framework binary's Mach-O load commands (`__TEXT`/`__DATA` layout, sections, symbols) — written to find the symbol and string behind NMS's PlayFab crash |

`macho_*.py`, `disarm2.py`, `disasm_macho.py`, `gc*.py` need `capstone`:
`python3 -m venv /tmp/venv && /tmp/venv/bin/pip install capstone`.

## No Man's Sky / Machlator run harness

| Script | What it does |
| --- | --- |
| `clean-run.sh` | On the device: a 4-minute off-Steam NMS run with `MACHLATOR_PERF_DIAG=1` and nothing else switched on, then prints the run's summary |
| `long-run.sh` | The same, backgrounded, so the player can land / pass the point where a short run stalls |
| `next-run.sh` | Waits (over ssh) for the current off-Steam run to exit, then starts a long one |
| `ctrl-thronefall.sh` | The control run for the black-screen work: a Unity macOS game under the same `machlator-dev`, with the present-brightness probe |
| `build-corpus.sh` | Builds the AIR-corpus tool for aarch64 in the Machlator cross image (it runs on the Odin 3, not under qemu) |
| `odin-cleanup.sh` | One-shot cleanup of debug leftovers on `odin3` (build trees, the Eden core, oversized logs); safe to re-run |
| `gamescope-revert-odin3.sh` | Revert `odin3` to stock `/usr/bin/gamescope` after the shelved coalescing test: remove the `sessions.d/steam` `GAMESCOPE_BIN` override, drop `gs-dev`, delete `~/gs-build` and `~/gs-test`; safe to re-run |
| `probe-run.sh` | NMS run that lets the built-in frame probe sample one frame ~22 s in (`MACHLATOR_PERF_DIAG=1`) and prints the brightness it read from the present drawable |
| `texdump-run.sh` | NMS run with `machlator_texdump`: dumps the textures the final composite shader reads |

## Machlator shader dumps / IR3 (Len's Island Phase 2)

Written for `doc/plans/lens-optim.md` Phase 2 ("Identify & Profile the Real Shaders Inside RP#20"):
`mac-msl-ir3.py` unpacks Machlator's `MLRMSL01` `.air.bc` dumps into MSL, splits the `IR3 <key> <stage> | ...`
lines of a `machlator_full.log` into stage files and reports the per-vertex loop body stats (the 59-instruction
200-iteration `_BendData` loop in the three `vs:33e8`/`450a`/`d796` workhorses), and prints the one-time
`GPU pass PSOs` breakdown lines (`pso <log> 0x100004b3`).

| Script | What it does |
| --- | --- |
| `mac-msl-ir3.py msl <air.bc-or-dir> [outdir]` | Extract the MSL source from Machlator shader dumps |
| `mac-msl-ir3.py ir3 <machlator_full.log> <outdir>` | Split hot-pipeline IR3 by pipeline/stage and print VS loop stats |
| `mac-msl-ir3.py pso <machlator_full.log> [rt-id]` | Print `GPU pass PSOs` lines for one render target |

## Patch authoring (`fix_*`)

One script per patch: each edits the Machlator submodule in place so the change can be exported as a
`patches/**/NNNN-*.patch` with a proper message. They are the *method*, not the patch — the patches
themselves live in `mac-experiment/patches/`.

| Script | The patch it produced |
| --- | --- |
| `fix_r1.py`, `fix_padtype.py`, `fix_padtype2.py`, `fix_padtype3.py` | R1 (controller glyphs): `-productCategory` hands back the constant object, and the Steam Input type wrapper with its later revisions → the patches that became upstream PR #65's `fixes/0014`, `0015` |
| `fix_0005.py` | Trimmed the "one report per signal" change out of a patch that had grown two changes (upstream now) |
| `fix_swapclear.py` | Reads `MACHLATOR_SWAP_CLEAR` once (`env_flag`) instead of per colour attachment of every swapchain pass |
| `strip_hunk.py` | Keep only the listed hunks of a patch: `./strip_hunk.py <patch> <target-file> <comma-separated hunk numbers> <out>` — used to split a patch that had grown two changes |
| `strip_patch.py` | Drop every hunk for one target file out of a multi-file patch |
| `rewrite_watchdog.py` | Rewrites the guest-handler watchdog block in `darwin_signals.cpp` after `git am` (its replacement source was `/tmp/watchdog_block.cpp.txt`) |

## JVM harness

| Script | What it does |
| --- | --- |
| `oom.sh` | `-XX:OnOutOfMemoryError` hook for a Java game (Project Zomboid): SIGQUITs the process so every Java thread's stack is dumped and the frame raising the OutOfMemoryError is named. It is a script because the option's value may not contain spaces |

## Eden Crafters — a Windows-Java game under Proton/FEX (device-side)

Pulled back from `odin3:~/nativizer/` (2026-12-18). These are the experiment variants used to find out
whether Eden's crash was the game, FEX or wine (`doc/plans/eden-fex-crash.md`); they run on the device and
write nothing into the depot.

| Script | The variant it runs |
| --- | --- |
| `run-dut.sh` | The base device-under-test runner: Eden's stock Steam launch (Proton 11 ARM64 / FEX) through nativizer's `--fex-debug` capture |
| `run-dut-stock.sh` | The same, with the **unfixed** GL stack (stock Mesa), for crash-stack capture |
| `run-dut-mesafix.sh` | The same, with the locally built fixed Mesa GL stack (`LD_LIBRARY_PATH` to the built `libgallium`) |
| `run-dut-clean.sh` | The same, from a clean environment with no preloaded probes |
| `run-dut-sym.sh` | The same, with symbolised wine/FEX libraries so a core's frames can be named |
| `eden-fex-debug.sh` | The `nativizer --fex-debug` capture on its own |
| `eden-agentjava.sh` / `eden-agentjava-errlog.sh` | With `-javaagent` (the ExitDumpAgent) so the JVM's exit path is recorded, with and without the game's own error log |
| `eden-agentpath.sh` | With `-agentpath` instead of `-javaagent` |
| `eden-exitdump.sh` | With the exit probe: dumps what the process did before it stopped |
| `eden-jfr.sh` | With Java Flight Recorder writing a recording |
| `eden-native.sh` | The **native ARM64** A/B (no Proton, no FEX): the depot with an ARM64 JVM / LWJGL payload swap |
| `eden-clean.sh` | A clean baseline of the stock launch |
| `probe-guest.sh` | The deterministic `CpuProbe` under the *same* Proton/FEX chain, using the depot's Windows JVM instead of `EdenCrafters.exe` (no window, no clicks, no Steam) |
| `probe-matrix.sh` | A matrix of `java.exe` variants through the stock chain under a pty, answering whether *any* Java program survives that path |

## Odin 3 Gamescope / MangoHud overlay overhead

Stage 0/1 harness for `doc/plans/mangohud-overhead.md` (Valheim `892970` on Armada OS / Odin 3).
For **any other Steam game**, use `tools/perf_capture.py` (host) +
`tools/perf_capture_remote.py` (device helper) and the `perf-capture` skill
(`.clinerules/skills/perf-capture/SKILL.md`): it launches the game, logs 1 Hz
telemetry from launch, takes deep snapshots at the player's busy scene, and
pulls a `report.md` with app/FEX/Mesa/graphics-driver attribution. The two
scripts below remain the Valheim-specific overlay case matrix.

| Script | What it does |
| --- | --- |
| `overlay_bench.py` | Host-side orchestrator that streams a stdlib-only 1 Hz collector over ssh (`drm-fdinfo` GPU ns/cycles per process, DRM planes with format/UBWC/inline rotation/SSPP/color pipeline, DPU `bw_ctl`/core clock, interconnect votes, GPU freq residency, CPU, temps, `mangoapp` window geometry, Machlator/`stats.pipe` FPS). Drives the Case matrix by toggling `$MANGOHUD_CONFIGFILE` and Gamescope root atoms (`GAMESCOPE_COMPOSITE_FORCE`, `GAMESCOPE_FPS_LIMIT`, `SIGSTOP` mangoapp), restoring baseline after every case. Artifacts under git-ignored `artifacts/mangohud-overhead/<run>/<seq>-<case>/{raw.json,samples.csv,summary.json}` plus `report.md`. |
| `overlay_stage3_collect.py` | Stage 3 raw-data collector: captures full-pipeline context + 16 Valheim cases (uncapped/capped ABBA, presets 1–4, SIGSTOP mangoapp, `GAMESCOPE_COMPOSITE_FORCE`, HDR off) as 1 Hz samples plus per-case debugfs dumps (`dri/1/{state,framebuffer,clients,crtc-0/state,status}`, `debug/{core_irq,lutdma,core_perf,sspp}`, interconnect, xprop root, X11 windows, threads/scheduler, `/proc/io`, ctx switches, DRM fdinfo). Writes `artifacts/mangohud-overhead/stage3-valheim/` with `README.md` + `results.json`. `--context-only` is a quick device survey; requires Valheim in a static complex scene. |

## Valheim dark-ground investigation (`doc/bug-reports/valheim-bug.md`)

| Script | What it does |
| --- | --- |
| `valheim-ground-probe.py` | Reads a Machlator `machlator_rtdump` directory (raw `.mrt` + `RdFileHeader`) and prints the main-light visibility mask (`0x10000c9a`) histogram/floor share and a per-point table of the HDR scene colour (`0x10000c92`) before the sun pass (`pass#85`), after it (`pass#88`), after `pass#108`, and the final backbuffer. Reproduces the numbers quoted in `doc/bug-reports/valheim-bug.md` (frame `f3433`, odin3, 2026-12-21). |

## odin3 `$HOME` cleanup archive (2026-12-22)

`odin3-home-20261222/` is a snapshot of the device-side scripts that were **not**
already in this repo before freeing space in `~/` on odin3: `eden-diag/` (the 57
Eden Crafters build/sniffer scripts that were only on the device), `steam-repro.sh`,
`nms-probe/{run-nms.sh,symbolize.py}` and the FEX-upstream variant of Armada's
Proton `build.sh`. Its `README.md` maps the rest of `~/` to the tracked copies,
lists the podman images that were there, and records what was safe to delete;
`regen-containers.sh` rebuilds the `fedora:44` + `localhost/gdb:44` images.


