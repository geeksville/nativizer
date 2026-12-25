# tools/remote — nativizer device flows

The generic SSH harness (`target.sh`: check, facts, provision-java, push, pull,
script, exec, shell, logs) now lives in the **`armada-tools`** repo at
`tools/device/target/target.sh`; see its `docs/devices.md`.

This directory keeps the nativizer-specific pieces:

- `nativizer-target.sh` — the wrapper the `just target-*` recipes call. It locates
  the armada-tools harness (`ARMADA_TOOLS_DIR`, or `./armada-tools`, or
  `../armada-tools`) and implements the nativizer flows on top of its generic
  `push` / `script` / `pull` / `exec` commands: `build`, `check`,
  `provision-java` (into `~/.local/share/nativizer/runtimes/`), `deploy`, `run`,
  `deploy-run`, `launcher-run`, `game-run`, `simlog`, `collect`, `shell`, `logs`.
- `run-sim.sh`, `run-launcher.sh`, `run-game.sh` — the device-side scripts streamed
  by `target.sh script` (nothing is pre-installed on the device).

Artifacts: generic harness output under `artifacts/target/<UTC>-<command>/`;
nativizer runs also pull `last-run/` and the measurement report into
`artifacts/nativizer-target/<UTC>-<command>/`.

Usage (same as before):

```bash
just target-check
just target-sim -- --headless --no-steam --no-audio
just target-launcher -- fingerprint --appid 1169040
just target-game 1169040 120
TARGET_LOCAL=1 just target-sim -- --headless --no-steam --no-audio
```

`TARGET_HOST` defaults to `odin3` in the armada-tools harness (was `frame`); set
`TARGET_HOST=frame TARGET_USER=steamos` for the Steam Frame. `ODIN_*` aliases still
work in the harness.
