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

## Patch authoring (`fix_*`)

One script per patch: each edits the Machlator submodule in place so the change can be exported as a
`patches/**/NNNN-*.patch` with a proper message. They are the *method*, not the patch — the patches
themselves live in `mac-experiment/patches/`.

| Script | The patch it produced |
| --- | --- |
| `fix_r1.py`, `fix_padtype.py`, `fix_padtype2.py`, `fix_padtype3.py` | R1 (controller glyphs): `-productCategory` hands back the constant object, and the Steam Input type wrapper with its later revisions → `patches/nms/fixes/0014`, `0015` |
| `fix_0005.py` | Trims `patches/nms/debug/0005` to the "one report per signal" change |
| `fix_swapclear.py` | Reads `MACHLATOR_SWAP_CLEAR` once (`env_flag`) instead of per colour attachment of every swapchain pass |

## JVM harness

| Script | What it does |
| --- | --- |
| `oom.sh` | `-XX:OnOutOfMemoryError` hook for a Java game (Project Zomboid): SIGQUITs the process so every Java thread's stack is dumped and the frame raising the OutOfMemoryError is named. It is a script because the option's value may not contain spaces |
