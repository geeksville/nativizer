# Boot log — every blocker on the way to the menu (Stage 3)

One row per iteration: what the run said, what was fixed, what came next. The runs are
`tools/nms.sh run 40` against `machlator-dev` (the submodule + `patches/nms/`, unstripped).

| # | Date | Blocking line | Fix | Next |
| --- | --- | --- | --- | --- |
| 1 | 2026-12-17 | `Caught SIGSEGV` at `[mainWindow level]`, then `HandleSignal` deadlocks (`recon/01`) | not yet — first: a way to see the fault | the trace (`patches/nms/0001`) |
| 2 | 2026-12-17 | `[CRASH SIGNAL 11]` in `mlr_objc_lookup_imp` → `cur->methods.find("level")` with `cur` unmapped (`recon/02`) | refuse a pointer the runtime did not create (+ heal a written-over isa) — `0002` | the window had no class at all |
| 3 | 2026-12-17 | `freed the last reference of a ForgeNSWindow … caller openWindow()+0x4a4` | a window on screen holds a reference — `0003` | the game survives its first second |
| 4 | 2026-12-17 | `rc=132` after 0.3 s: concurrent `SIGILL` probes (HttpClient, PlayFab) replayed unhandled | report once per signal; watch only SEGV/BUS/ABRT — `0005` | **no crash at all**; the game stalls before a frame |
| 5 | 2026-12-17 | `No first frame yet, 20 s`: MainThread in a timed wait, 9 threads with game/runtime frames | **next** | — |

## Open: the first-frame stall (iteration 5)

The run of `2026-12-17_071917` (45 s, all five patches):

- nothing faults, nothing is refused, the window is alive;
- `Frame stall: no present … 9 threads with game/runtime frames shown, 2 silent`;
- the engine is loading (`GAMEDATA/gpu.cfg`, `Library/Application Support/HelloGames/NMS`,
  Metal libraries compile, Steam interfaces come up) but no frame is presented in 20 s.

Next steps for this row: symbolize the MainThread and the busiest worker from that run's
stall sample against `artifacts/build/machlator-5c4cdaf-patched`, look at what the engine
waits for (`GcMain::Construct::Start/End` markers are in the game's own strings), and
watch `FullLog.txt`/`No Man's Sky.log` (the game's own logs) for what it thinks it is
doing. A 300 s run is cheap: `<data>/shader_cache` keeps whatever has been translated.
