## Requirements on the host

* `ssh` and `rsync`.
* An SSH key on the device: `ssh-copy-id odin` (or set `ODIN_USER`).
* A `~/.ssh/config` entry is the easiest way to name the target:

```sshconfig
Host odin
    HostName 192.168.1.50
    User deck
    # the device may take a while to wake up
    ServerAliveInterval 5
```

`ODIN_SSH_OPTS` defaults to `-o BatchMode=yes -o ConnectTimeout=10 -T`, so a
missing key fails fast instead of prompting.

## Commands

```bash
ODIN_HOST=odin tools/odin/odin.sh check
ODIN_HOST=odin tools/odin/odin.sh deploy-run -- --steam --seconds 5
ODIN_HOST=odin tools/odin/odin.sh launcher-run -- env
ODIN_HOST=odin tools/odin/odin.sh logs
```

The polite wrappers for the common cases live in the repo root `Justfile`:
`just run-n-arm` (build + `launcher-run`) and `just test`.

| Command | Does |
| --- | --- |
| `build` | `./gradlew installDist` in this container |
| `check` / `facts` | connectivity + environment report (Java, Steam, depot, DRM, Gamescope) |
| `deploy` | rsync `build/install/necesse-sim` to `$ODIN_WORKDIR/necesse-sim` |
| `run [-- args]` | run the sim on the target with a timeout, stream output, collect artifacts |
| `deploy-run` | `build` → `deploy` → `run` |
| `launcher-run [-- args]` | push the aarch64 `nativizer` and run it (default `version`); qemu in local mode |
| `collect` | pull the last run and the sim state dir |
| `simlog [N]` | last N lines of the sim log on the target (remote debugging) |
| `shell` | interactive shell on the target |
| `logs` | tail the newest collected run |

`run` exits with the sim's exit code (124 when the timeout killed it), so it can
be used directly in a CI or a `&&` chain.

## Artifacts

Every command writes `artifacts/odin/<UTC timestamp>-<command>/`:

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

`artifacts/` is git-ignored. `odin.sh logs` shows the newest one.

## Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `ODIN_HOST` | `odin` | SSH host or alias |
| `ODIN_USER` | *(empty)* | remote user; empty uses `~/.ssh/config` |
| `ODIN_SSH_OPTS` | batch, 10 s timeout, no TTY | extra ssh options |
| `ODIN_WORKDIR` | `~/nativizer` | remote work dir |
| `ODIN_TIMEOUT` | `120` | seconds before the sim is killed |
| `ODIN_ARTIFACTS` | `<repo>/artifacts/odin` | local artifact root |
| `ODIN_LOCAL` | `0` | `1` = run the "remote" side in this container (no ssh) |
| `SIM_JAVA` | `java` | JVM on the target |
| `SIM_RUNTIME` | `system` | `depot` = the game's bundled `jre/bin/java` |
| `SIM_DEPOT` | auto-detected | Necesse install dir on the target |
| `SIM_MODE` | `standalone` | `depot` = add `<Necesse>/lib/*` to the classpath |
| `SIM_PREEXTRACT` | *(unset)* | dir of `.so` files to pre-populate the LWJGL extraction dir |
| `SIM_KEEP_LD_PRELOAD` | `0` | `1` = keep `LD_PRELOAD` (diagnostics only) |
| `SIM_EXTRA_CP` | *(unset)* | extra classpath entries (colon separated) |
| `SIM_STATE_DIR` | `~/.local/state/nativizer/necesse-sim` | sim state dir on the target |
| `LAUNCHER_BIN` | `swapper/target/aarch64-unknown-linux-gnu/release/nativizer` | aarch64 launcher pushed by `launcher-run` |

## Testing the harness without the device

`ODIN_LOCAL=1` swaps ssh for the current container, so the whole deploy/run/collect
flow can be exercised before the Odin 3 arrives:

```bash
ODIN_LOCAL=1 tools/odin/odin.sh deploy-run -- --headless --no-steam --no-audio
ODIN_LOCAL=1 ODIN_TIMEOUT=5 tools/odin/odin.sh run -- --steam-init-fail
#   -> exit code 124, "killed after 5s", artifacts contain the log up to the hang
```

## On-device checklist (once the Odin 3 arrives)

1. `tools/odin/odin.sh check` — confirm: `machine aarch64`, ARM64 `java`,
   `necesse-dir` found, `sdkarm64` present, `drm-nodes` non-empty.
2. `deploy-run -- --headless --no-audio --steam` — the key question:
   does the official Steamworks path initialize on Armada's Steam client?
3. `deploy-run -- --seconds 10 --fullscreen --gamepad-seconds 5` inside Game
   Mode — rendering, controller, audio, and (with `drm_info` in a second ssh
   session) direct scanout.
4. `ODIN_TIMEOUT=20 run -- --steam-init-fail` — confirm the hang is detected
   and the watchdog window is realistic.
5. `SIM_RUNTIME=depot SIM_MODE=depot deploy-run -- --headless --no-steam` — the
   FEX baseline, using the game's own x86 JRE and jars.

## Notes

* The remote scripts are streamed over stdin (`bash -s`), so there is no
  separate "install the harness" step; only the sim distribution is copied.
* `LD_PRELOAD` and `LD_LIBRARY_PATH` are stripped before launch. That is
  deliberate: x86 Steam overlay hooks must not leak into an ARM64 JVM.
* The scripts never write inside `steamapps/common/`. All state goes to
  `~/.local/state/nativizer/` and `~/.cache/` (deploy dir under `$ODIN_WORKDIR`).
