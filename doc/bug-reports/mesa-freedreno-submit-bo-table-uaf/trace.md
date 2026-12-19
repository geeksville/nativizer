# The failing-run apitrace (Eden Crafters, stock driver)

Status: **kept.** The trimmed trace is on the workstation in the git-ignored
`artifacts/` tree (`.gitignore:11:artifacts/`), together with the two analysis
sidecars produced from it.

| | |
| --- | --- |
| file | `artifacts/eden-apitrace/tail.trace` |
| size | 40 899 735 bytes |
| sha256 | `d7d0fb7d19623009f626ac1d9d42fab7f62de6be68a795cba16beafe98b1859d` |
| format | apitrace 6 (`at6/` header) |
| covers | the **last 160 frames** of the failing run: boot -> asset load -> in-world `Ready.` -> the co-op UI actions -> exit, on the driver **without** the submit-lifetime fix |
| captured | 2026-12-16 17:56, host-side preload into the real Steam chain (recipe below) |
| sidecars | `fns.txt` (per-call counts across those 160 frames), `full-perframe.txt` (calls per frame) |

The GL profile of the failure region is tabulated in `rob-response.md` ("The apitrace"):
22 057 calls over 160 frames, `glDrawElementsBaseVertex` **exactly once per frame**, and
**zero** `glDeleteTextures` / `glDeleteFramebuffers` / `glBlitFramebuffer` /
`glGenerateMipmap` / `glReadPixels`.

**The full 860-frame trace (~555 MB of call data, 311 MB packed) is no longer on the
device.** A 2026-12-17 search of the device home (`*.trace*`, >= 500 KB) and of the SD
`steamapps` tree plus the Eden Proton prefix (all files > 20 MB) found no trace - it most
likely lived in the RAM-backed `/tmp` and did not survive a reboot. Only this trimmed copy
remains; the full one can be re-captured with the recipe below, because the tooling and the
game install were deliberately kept.

## How it was captured

Host-side, with no changes to the game: apitrace's GLX wrapper is preloaded into the
**real Steam launch chain**, so Wine's host GL load is interposed:

```
armada-game-launch -> steam-launch-wrapper -> reaper SteamLaunch
  -> SteamLinuxRuntime_4-arm64 _v2-entry-point -> armada-proton -> java.exe
```

* build (once): container, `-DENABLE_GUI=OFF`, `-DCMAKE_POLICY_VERSION_MINIMUM=3.5`,
  plus git submodules -> `/var/home/armada/apitrace/{apitrace,glxtrace.so,egltrace.so}`
  (kept on the device);
* run with `LD_PRELOAD=/var/home/armada/apitrace/glxtrace.so` and
  **`TRACE_FILE=/var/home/armada/eden-trace/eden-full.trace`** - the variable the wrapper
  reads (`cli_trace.cpp:342` sets exactly this for the `apitrace trace` case), with
  `DISPLAY` / `XDG_RUNTIME_DIR` as in Game Mode, and the crash state selected by *not*
  applying the fix (stock driver, or the instrumented build with its leaky control
  `FD_KEEP_BO_TABLE=1 FD_KEEP_SUBMIT=1`);
* interposition is confirmed by the wrapper's own line in the log:
  `apitrace: redirecting dlopen("libGL.so.1", ...) from .../armada-proton/files/lib/wine...`;
* the reporter's co-op UI actions have to be reproduced while it records - the failure
  needs the same button presses (the traced run did fail again, so it is reachable);
* trim for sharing: `apitrace trim -o tail.trace <full trace>` (how this file was made),
  then `sha256sum`; keep traces on disk (`$HOME`), never in `/tmp`.

No account identifiers are in the trace (checked for SteamID64 and login-name shapes:
0 hits). It does contain asset paths and shader sources.

## 2026-12-18: the failing run reproduced again (for the maintainer)

Asked whether the trace still existed, I checked: this 40.9 MB file is intact and untouched
(it was never on any delete list - only the device was cleaned, and the only `eden-diag`
casualty there was a core dump). The *original* full capture did not survive, so I
re-captured one.

| | |
| --- | --- |
| driver | stock **Mesa 26.3.1** (`freedreno`, Adreno 830) - i.e. **without** the submit-lifetime fix |
| how | `tools/eden-apitrace-launch.sh` - the real Steam chain plus `LD_PRELOAD=glxtrace.so` and `TRACE_FILE`, `TRACE_PROCESS_NAME=java.exe` |
| run | menu (17:48) -> auto-rejoined its session ("<player> is ready.", 17:49:44) -> crash |
| trace | `app.trace` **536 766 620 bytes**, sha256 `c2c1309709966ab832e0d424d4781a57f45263a71a89eb0e95372d57d25db4d3`, frozen 17:51:29; fetched to `artifacts/eden-apitrace/full-20261218.trace` (hash verified identical to the device) |
| crash | `java.exe` PID 99736, **SIGSEGV**, 17:50:42, executable `wine-preloader` - the same signature as the failure in this report |
| core | in systemd's store on the device, zstd-compressed: `core.java\x2eexe…99736….zst`, ~330 MB, in `/var/lib/systemd/coredump/`.  Copy **that `.zst`** - `coredumpctl dump` decompresses it to a 22 GB file (I did exactly that once, then deleted it) |

**Caveat, stated rather than hidden:** a crash truncates the file the wrapper is still
writing, so the fresh trace is only *partially* parseable - `apitrace trim` and
`repack` stop with `invalid compressed chunk length in trace` (trim still emits a 232 KB
valid prefix; `repack --zstd=19` aborts). Treat the 40.9 MB `tail.trace` above as the
clean artifact and the 536 MB file as a full-session reproduction. `--frames=` was not
usable to cut a tail from the new file: this apitrace build has no frame markers in
`dump`/`dump -v` and no `info`/`gltrim`, and the truncation blocks whole-file passes
anyway.

Two things learned while driving it, worth keeping:

* **No screenshots under gamescope.** `XGetImage` on the root returns NULL (BadMatch) and
  a window grab returns a blank 4 KB image - the GL content never lands in an X pixmap.
  Drive the game blind and use **the game's own log** as ground truth (`edencraftersLogs.txt`
  reports world load and session state).
* **Catch a late crash without polling blindly:** `tools/eden-apitrace-collect.sh` watches
  the trace file and declares the run over after "no growth for 60 s" (the writer dies with
  the process), then records size, sha256, the log tail and any new core.

The tools used are in `tools/`: `eden-apitrace-launch.sh`, `eden-apitrace-collect.sh`,
`xgrab.py` (window grab, prints `abs=x,y` for click translation), `xinput.py` (XTest
clicks/keys), `xshot.py` (root grab), plus the pre-existing `xfocus.py`.

