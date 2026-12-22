# odin3 `$HOME` device-side scripts, archived 2026-12-22

Snapshot of every build / experiment script under `/home/armada` on odin3 that was
**not** already tracked in this repo, taken before cleaning `$HOME` up (36 GB
apparent, mostly experiment output). These ran on the device against a persistent
tree in `$HOME` and a Fedora podman container - see
`.clinerules/skills/target-container-build/SKILL.md` and
`doc/plans/eden-fex-crash.md`.

Nothing here is part of a build or a test. Everything is small text (~360 KB);
the binaries, logs, traces, Mesa trees and the podman images are all reproducible
from these scripts and were deliberately not copied.

## What is here

| Path | Source on odin3 | What it is |
| --- | --- | --- |
| `eden-diag/` | `~/eden-diag/{*.sh,*.py}` (76 files) | The Eden Crafters wine/Mesa/fence/teardown investigation (Dec 15-18): the `podman` build scripts (`*-build.sh`, `mesa-download.py`), the driver-swap run harnesses (`start-dut*.sh`, `fence-run.sh`, `teardown-run.sh`, `variant-build.sh`, `restore-verified-fix.sh`), and the sniffers (tid/maps/pss/tname/regs/trace-histogram) |
| `steam-repro.sh` | `~/steam-repro.sh` | Non-Steam-game entry for the freedreno submit/ring UAF reproducer, launched from Game Mode by Steam so the window is composited (`doc/bug-reports/mesa-freedreno-submit-bo-table-uaf/`) |
| `nms-probe/run-nms.sh` | `~/nms-probe/run-nms.sh` | Off-Steam No Man's Sky run harness on the device. Only difference from `mac-experiment/tools/run-nms.sh` is one comment line; the repo copy is the current one |
| `nms-probe/symbolize.py` | `~/nms-probe/symbolize.py` | Byte-identical to `mac-experiment/tools/symbolize.py` |
| `armada-build/build.sh` | `~/armada-build/scripts/build.sh` | Armada's `packages/armada-proton/build_files/build.sh` with the one-off "FEX at upstream main" edit that produced the FEX-upstream test (`doc/plans/eden-fex-crash.md` §10). Upstream armada owns the file; only this edited variant is non-reproducible |
| `regen-containers.sh` | - | Recreates the two podman images that were in `~/.local/share/containers` (`fedora:44`, `localhost/gdb:44`) |

## Already in git (not copied)

The rest of `~/eden-diag`, `~/nativizer` (a copy of this repo's `tools/`),
`~/armada-build/*.sh *.py`, `~/turnip-ai/scripts`, `~/pz-probe`, `~/ctrl-thronefall`,
the `~/nms-probe` and top-level run wrappers were byte-identical to tracked files:

| On odin3 | Tracked copy |
| --- | --- |
| `eden-diag/` `coremap.py`, `crash-capture.sh`, `eden-core-gdb.sh`, `eden-ctx-run.sh`, `eden-exp-run.sh`, `eden-gdb-attach.sh`, `eden-trace-collect.sh`, `eden-trace-launch.sh`, `mesa-exp-flush-ref.py`, `mesa-fix-submit-pin.py`, `mesa-fix-teardown-defer.py`, `mesa-instrument-contexts.py`, `mesa-instrument-fences.py`, `mesa-instrument-submit-free.py`, `mesa-instrument-teardown-origin.py`, `mesa-sym-build.sh`, `xgrab.py`, `xinput.py`, `xshot.py` | `tools/` (same names, except `coremap.py` = `tools/core-dump-map.py` and `eden-trace-*` = `tools/eden-apitrace-*`) |
| `nativizer/{mesa,wine,eden}-*`, `nativizer/run-dut*.sh`, `nativizer/tools/`, `nativizer/perf/perf_capture_remote.py` | `tools/`, `tools/scratch/` |
| `armada-build/{build-armada-proton.sh,fex-rebuild.sh,fex-trace-instrument.py,run-under-pty.py,xfocus.py}` | `tools/` |
| `turnip-ai/scripts/*` | `turnip-ai/scripts/*` |
| `pz-probe/run-pz.sh` | `mac-experiment/tools/run-pz.sh` |
| `submit-uaf/*` | `doc/bug-reports/mesa-freedreno-submit-bo-table-uaf/` (device copy is the older, pre-author patch) |
| `long-run.sh`, `clean-run.sh`, `probe-run.sh`, `texdump-run.sh`, `odin-cleanup.sh`, `ctrl-thronefall/run.sh`, `build.sh`, `run.sh` | `tools/scratch/` |

The only fork in the other direction: `~/nativizer/mesa-fix-{teardown,teardown-defer,submit-pin}.py`
were older revisions of the `tools/` versions.

## Containers that were on the device

`podman system df` on 2026-12-22: 3 images, 0 containers, 0 volumes - 865 MB total.

| Image | Size | Notes |
| --- | --- | --- |
| `registry.fedoraproject.org/fedora:44` | 203 MB | base for every `*-build.sh`; `regen-containers.sh` pulls it |
| `localhost/gdb:44` | 464 MB | fedora 44 + `dnf -y install gdb` (its own history says so); only the name matters (`IMAGE=localhost/gdb:44` in `eden-diag/attach-run.sh`) |
| `registry.fedoraproject.org/fedora:<none>` | 199 MB | dangling, 6 months old - predates this work |

Every other image the scripts name (`registry.fedoraproject.org/fedora:44`,
`docker.io/library/fedora:44`, Valve's `steamrt4/sdk/arm64-llvm`) is pulled, not
built locally. `regen-containers.sh` is the whole recipe.

## What was safe to delete (2026-12-22)

All regenerable from these scripts and the repo. Sizes are `du` apparent on btrfs
(`compress=zstd:1`), so the real reclaim is smaller:

| Path | Apparent | Why |
| --- | --- | --- |
| `~/nms-probe/` | 4.1 GB | 68 runs' shader dumps (1.7 GB `.spv`, 1.1 GB `.bc`) + 456 MB shader cache + 235 MB corpus |
| `~/backups/armada-proton-11.0-20261203-6.bak` | 2.1 GB | superseded by `armada-proton` `-7` (a *copy* of Proton, not a patch) |
| `~/eden-trace/` | 512 MB | 537 MB apitrace of Eden Crafters |
| `~/turnip-ai/mesa-*/` + tarball | 440 MB | Mesa source snapshot; `turnip-ai/scripts/` is in the repo |
| `~/apitrace-build/` | 342 MB | apitrace git checkout used to build `~/apitrace/*.so` |
| `~/.cache/mesa_shader_cache/` | 223 MB | shader cache |
| `~/eden-diag/` (after this copy) | 168 MB | logs + 4 built `libgallium` `.so` variants |
| `~/armada-build/` | 103 MB | FEX/Proton builds (`fex-7-backup`, `fex-prev`, `wine-prev`) |
| `~/pz-probe/`, `~/nms-fresh/` | 96 MB | run output |
| `~/mesa-fix{,-main,-test,-instr}/`, `~/mesa-teardown/`, `~/mesa-fence/`, `~/mesa-sym-run/`, `~/mesa-asan/` | ~175 MB | the Eden A/B `.so`s (the skill keeps the last working one: `~/mesa-fix`) |
| `~/.local/share/containers` | 860 MB | the three podman images above |
| `~/tmp/` | 33 MB | `PluginLoader` binary + an AppImage zip |
| `~/vela-0.27.3.zip`, `~/l1-turnip-artifact/`, `~/ctrl-thronefall/`, `~/apitrace/` | ~40 MB | old kit zip / built driver / run logs |
| `~/.local/share/Steam/{logs,appcache,config/htmlcache,package}` | ~1.1 GB | Steam caches, rebuilt on demand |
| `~/.local/share/Steam/steamapps/shadercache` | 4.6 GB | shader precompilation cache (2.4 GB Valheim) - re-warms over play |

Left alone on purpose: `~/.local/share/Steam/steamapps/common`, `compatdata`,
`userdata` (saves/cloud), `~/.factorio`, `~/.config`, `~/homebrew` (in use),
`~/.local/share/nativizer` (runtimes/payloads) and the mapped compat tools.
Candidates the human should decide on: the unmapped compat tools `ge-proton` (2.1 GB)
and `machlator` (16 MB), and `~/backups/vela-*` (125 MB).
