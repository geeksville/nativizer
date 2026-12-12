## What this is

`target.sh` drives **any** remote target over SSH — the Steam Frame
(`steamos@frame`, the default), an Odin 3, or the devcontainer itself with
`TARGET_LOCAL=1`. It deploys `necesse-sim`, the aarch64 `nativizer` binary, and
runs the real installed depot through the wrapper; every command keeps its
output under `artifacts/target/`.

## Requirements on the host

* `ssh` and `rsync`.
* An SSH key on the device: `ssh-copy-id steamos@frame` (or set `TARGET_USER`).
* A `~/.ssh/config` entry is the easiest way to name the target:

```sshconfig
Host frame
    HostName 192.168.1.60
    User steamos
    # the device may take a while to wake up
    ServerAliveInterval 5
```

`TARGET_SSH_OPTS` defaults to `-o BatchMode=yes -o ConnectTimeout=10 -T`, so a
missing key fails fast instead of prompting.

## Commands

```bash
tools/target/target.sh check                 # facts from ssh frame
tools/target/target.sh provision-java        # pinned ARM64 Temurin 17 JRE
tools/target/target.sh deploy-run -- --headless --no-steam --no-audio
tools/target/target.sh launcher-run -- fingerprint --appid 1169040
tools/target/target.sh game-run --appid 1169040
tools/target/target.sh logs
```

The polite wrappers live in the repo root `Justfile`: `just target-check`,
`just target-java`, `just target-sim`, `just target-launcher`, `just target-game`,
plus `just run-n-arm` (the old name, same thing) and `just test`.

| Command | Does |
| --- | --- |
| `build` | `./gradlew installDist` in this container |
| `check [APPID]` / `facts` | connectivity + environment report (Java, Steam, depot, DRM, Gamescope, sensors) |
| `provision-java [VERSION]` | install the pinned ARM64 JRE under `~/.local/share/nativizer/runtimes/` |
| `deploy` | rsync `build/install/necesse-sim` to `$TARGET_WORKDIR/necesse-sim` |
| `run [-- args]` | run the sim on the target with a timeout, stream output, collect artifacts |
| `deploy-run` | `build` → `deploy` → `run` |
| `launcher-run [-- args]` | push the aarch64 `nativizer` and run it (default `version`); qemu in local mode |
| `game-run [--appid ID]` | run the installed depot through nativizer (`%command%` semantics) |
| `collect` | pull the last run, the sim state dir and the measurement report |
| `simlog [N]` | last N lines of the sim log on the target (remote debugging) |
| `shell` | interactive shell on the target |
| `logs` | tail the newest collected run |

`run` exits with the sim's exit code (124 when the timeout killed it), so it can
be used directly in a CI or a `&&` chain.

## Artifacts

Every command writes `artifacts/target/<UTC timestamp>-<command>/`:

```text
20261212T175036Z-run/
├── console.log        # everything the target printed
├── exit-code          # sim / timeout exit code
├── result.json        # copy of the sim's result.json
└── last-run/
    ├── console.log
    ├── exit-code
    ├── latest.log     # sim log
    └── result.json
```

`launcher-run` and `game-run` add `measure/` with `last.csv`,
`last-report.json` and `last-report.txt` from the target's state dir.
`artifacts/` is git-ignored. `target.sh logs` shows the newest one.

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `TARGET_HOST` | `frame` | SSH host or alias |
| `TARGET_USER` | *(empty)* | remote user; empty uses `~/.ssh/config` |
| `TARGET_SSH_OPTS` | batch, 10 s timeout, no TTY | extra ssh options |
| `TARGET_WORKDIR` | `~/nativizer` | remote work dir |
| `TARGET_TIMEOUT` | `120` | seconds before a run is killed |
| `TARGET_ARTIFACTS` | `<repo>/artifacts/target` | local artifact root |
| `TARGET_LOCAL` | `0` | `1` = run the "remote" side in this container (no ssh) |
| `SIM_JAVA` | provisioned runtime, then `java` | JVM on the target |
| `SIM_RUNTIME` | `runtimes` | `system`, `depot` (bundled `jre/bin/java`) |
| `SIM_DEPOT` | auto-detected | Necesse install dir on the target |
| `SIM_MODE` | `standalone` | `depot` = add `<Necesse>/lib/*` to the classpath |
| `SIM_PREEXTRACT` | *(unset)* | dir of `.so` files to pre-populate the LWJGL extraction dir |
| `SIM_KEEP_LD_PRELOAD` | `0` | `1` = keep `LD_PRELOAD` (diagnostics only) |
| `SIM_EXTRA_CP` | *(unset)* | extra classpath entries (colon separated) |
| `SIM_STEAM` | `0` | `1` = export `SteamAppId`/`SteamGameId`/`SteamClientLaunch` |
| `SIM_DISPLAY` | *(unset)* | `DISPLAY` for the sim (e.g. `:1` on the Steam Frame) |
| `SIM_XDG_RUNTIME_DIR` | *(unset)* | `XDG_RUNTIME_DIR` (gamescope stats, audio, Steam) |
| `SIM_STATE_DIR` | `~/.local/state/nativizer/necesse-sim` | sim state dir on the target |
| `GAME_NATIVIZER_ARGS` | `--measure --observe` | nativizer flags for `game-run` |
| `GAME_JAVA_ARGS` | *(unset)* | extra JVM flags for the depot's `java -jar` form |
| `GAME_COMMAND` | discovered | explicit launch command for `game-run` |
| `GAME_DISPLAY` / `GAME_XDG_RUNTIME_DIR` | *(unset)* | exported to the game |
| `LAUNCHER_BIN` | `swapper/target/aarch64-unknown-linux-gnu/release/nativizer` | aarch64 launcher pushed by `launcher-run`/`game-run` |

`ODIN_*` (the old name) are still accepted as aliases for `TARGET_*`.

## Testing the harness without the device

`TARGET_LOCAL=1` swaps ssh for the current container, so the whole
deploy/run/collect flow can be exercised without a device:

```bash
TARGET_LOCAL=1 tools/target/target.sh deploy-run -- --headless --no-steam --no-audio
TARGET_LOCAL=1 TARGET_TIMEOUT=5 tools/target/target.sh run -- --steam-init-fail
#   -> exit code 124, "killed after 5s", artifacts contain the log up to the hang
```

## On-target checklist (Steam Frame)

1. `target.sh check` — `machine aarch64`, Steam root, `app-dir` (Necesse),
   `sdkarm64`, `/dev/dri`, `gamescope-stats`, `mangohud`, power rails.
2. `target.sh provision-java` — aarch64 Temurin 17 in
   `~/.local/share/nativizer/runtimes/` (`java-path` then points at it).
3. `target.sh launcher-run -- version` and `launcher-run -- fingerprint --appid 1169040`.
4. `target.sh deploy-run -- --headless --no-steam --no-audio` — ARM64 JVM + LWJGL.
5. Windowed: `SIM_DISPLAY=:1 SIM_XDG_RUNTIME_DIR=/run/user/1000 target.sh deploy-run -- --no-steam --seconds 20`.
6. `target.sh game-run --appid 1169040` — the real depot through the wrapper.

## Notes

* The remote scripts are streamed over stdin (`bash -s`), so there is no
  separate "install the harness" step; only the distributions are copied.
* `SIM_*`/`GAME_*` variables are forwarded explicitly (ssh does not send the
  local environment).
* `LD_PRELOAD` and `LD_LIBRARY_PATH` are stripped before launch. That is
  deliberate: x86 Steam overlay hooks must not leak into an ARM64 JVM.
* The scripts never write inside `steamapps/common/`. All state goes to
  `~/.local/state/nativizer/` and `~/.cache/` (deploy dir under `$TARGET_WORKDIR`).
