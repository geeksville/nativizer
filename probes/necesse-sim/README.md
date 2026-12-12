# necesse-sim

A miniature *Necesse* runtime: the same JVM, LWJGL, window/audio and Steamworks
startup path, in a few hundred lines of Java. It exists so the risky parts of
`nativizer` can be proved in seconds instead of launching the real game.

Formerly `necesse-probe`; renamed to `necesse-sim` because it simulates the
game's stack rather than probing a single API.

## What it exercises

| Subsystem | What it does | What it proves |
| --- | --- | --- |
| `env` | Prints JVM, arch, LWJGL, `LD_PRELOAD`, `Steam*`, Mesa and XDG facts | The wrapper sees the environment it thinks it does |
| `classpath` | For each native resource, lists every classpath entry that provides it, in classloader order | Classpath shadowing is deterministic; the ARM64 jar wins |
| `window` / `gl` | Creates a GLFW window (X11/XWayland), renders animated scissor bars, logs `GL_VENDOR`/`GL_RENDERER`/`GL_VERSION`/GLSL and FPS | OpenGL works natively; Gamescope has moving content to scan out |
| `gamepad` | Enumerates GLFW joysticks, axes and buttons | Steam Input / InputPlumber virtual pads are visible |
| `audio` | Opens OpenAL, plays a 440 Hz tone | ARM64 OpenAL + PipeWire work after stripping x86 `LD_PRELOAD` |
| `steam` | `SteamAPI.loadLibraries(GameSteamLibraryLoader clone)`, `restartAppIfNecessary(1169040)`, `initEx()`/`init()`, SteamID / AppBuildId / stats / UGC readout | The rebuilt JNI + Valve's `libsteam_api.so` initialize against Armada's Steam |
| `extraction` | Reads `/proc/self/maps` and shows where each `.so` was actually loaded from | Natives came from the extraction dir, never from `steamapps/` |

## Pinned versions

Taken from `doc/plans/target-spec-necesse.md`; do not substitute "latest".

* **LWJGL 3.4.1** (`lwjgl`, `glfw`, `opengl`, `openal`, `stb`), both
  `natives-linux` and `natives-linux-arm64` on the runtime classpath so one
  install distribution runs on the Intel box *and* on the device.
* **steamworks4j 1.10.2-FAIR** — not on Maven Central. Resolved from, in order:
  1. `probes/necesse-sim/libs/steamworks4j-1.10.2-FAIR.jar`
  2. `-PnecesseDir=<install>` / `$NECESSE_DIR` / a default Steam path
* **JDK 17** for the build (the repo rule is: no host packages; use
  `distrobox enter ubuntu-dev2 -- ...`).

If the FAIR jar is missing the build falls back to upstream
`steamworks4j:1.10.0` from Maven Central. That artifact does not implement the
FAIR API the sim uses (`SteamApps(Pointer)`, no-arg
`SteamUGC.getNumSubscribedItems()`), so compilation fails: copy the jar or pass
`-PnecesseDir=` / `$NECESSE_DIR`.

## Build

```bash
# from the repo root; JDK 17 lives in the container, not on the host
distrobox enter ubuntu-dev2 -- bash -lc \
  'cd probes/necesse-sim && ./gradlew --console=plain installDist'
```

Output: `probes/necesse-sim/build/install/necesse-sim/{bin,lib}`.
`tools/odin/odin.sh build` does the same thing.

`./gradlew printSteamworksJar` prints which FAIR jar the build resolved.

## Run on the Intel dev box

```bash
# facts only, no window, no audio
distrobox enter ubuntu-dev2 -- bash -lc \
  'cd probes/necesse-sim && java -cp "build/install/necesse-sim/lib/*" \
     nativizer.sim.NecesseSim --headless --no-steam --no-audio'

# full stack (window + gamepads + OpenAL); needs DISPLAY/wayland on the host
distrobox enter ubuntu-dev2 -- bash -lc \
  'cd probes/necesse-sim && java -cp "build/install/necesse-sim/lib/*" \
     nativizer.sim.NecesseSim --seconds 2 --gamepad-seconds 0.5'

# Steamworks against the real (flatpak) Steam client
distrobox enter ubuntu-dev2 -- bash -lc \
  'cd probes/necesse-sim && SteamAppId=1169040 SteamGameId=1169040 \
     java -cp "build/install/necesse-sim/lib/*" \
     nativizer.sim.NecesseSim --headless --no-audio --steam-optional'
```

The last one is the baseline: on the development workstation it reports
`SteamAPI.init=true`, SteamID `<redacted:steamid64>`, `AppBuildId=27112537`,
51 achievements and 2 subscribed Workshop items.

## Flags

| Flag | Meaning |
| --- | --- |
| `--headless` | no GLFW window / GL context |
| `--fullscreen` | window on the primary monitor |
| `--vsync` | `glfwSwapInterval(1)` |
| `--seconds N` | render duration (default 3; `0` = until ESC) |
| `--fps N` | frame cap (default 60; `0` = uncapped) |
| `--no-audio` | skip OpenAL |
| `--audio-seconds N` | tone length (default 0.4) |
| `--gamepad-seconds N` | poll joysticks for N seconds |
| `--require-gamepad` | fail the run if no joystick appears |
| `--steam` | run Steamworks, and require it |
| `--steam-optional` | run Steamworks, but do not require it |
| `--no-steam` | do not run Steamworks (default) |
| `--no-restart` | skip `SteamAPI.restartAppIfNecessary` |
| `--steam-init-fail[=hang]` | reproduce the "steamfailed" dialog + hang |
| `--steam-init-fail=exit` | reproduce the init failure, then exit 15 |
| `--crash-early` | halt with 139 right after the env report |
| `--bad-jni` | force an `UnsatisfiedLinkError` (exit 20) |
| `--slow-start MS` | sleep before doing anything |
| `--require a,b,c` | explicit required-subsystem list |
| `--state-dir DIR` | log/result root (default `$XDG_STATE_HOME/nativizer/necesse-sim`) |
| `--log FILE`, `--json FILE` | explicit log/result paths |

Required subsystems are derived from the flags: `env` and `classpath` always;
`window`+`gl` unless `--headless`; `audio` unless `--no-audio`; `steam` when
`--steam` (not with `--steam-optional`); `gamepad` only with
`--require-gamepad`.

## Exit codes

`0` pass · `1` failure · `2` usage · `10` env/classpath · `11` window ·
`12` OpenGL · `13` audio · `14` gamepad · `15` steam · `16` extraction ·
`20` bad-jni · `139` crash-early · `124` killed by the harness timeout.

## Results

Every run writes `<state-dir>/latest.log` and `<state-dir>/result.json` (valid
JSON; `jq .overall` works) and prints a machine-readable summary:

```text
SIM_RESULT steam=PASS (init ok, initEx=OK)
SIM_RESULT overall=PASS exit=0 required=[env, classpath, window, gl, audio]
SIM_RESULT_JSON {"tool":"necesse-sim", ...}
```

Fault-injection modes print `SIM_FAULT ...` markers so watchdog tests can grep
for them.

## Mirroring Necesse's launch contract

`tools/odin/remote/run-sim.sh` supports the same shapes the wrapper will use:

* `SIM_MODE=depot` — classpath becomes `<sim libs>:<Necesse>/lib/*`, i.e. the
  game's own jars are present but the sim's jars shadow them.
* `SIM_RUNTIME=depot` — run with the depot's bundled `jre/bin/java` (the x86
  JRE under FEX on the device, for the baseline).
* `SIM_PREEXTRACT=<dir>` — copy `.so` files into
  `${TMPDIR}/lwjgl_<user>/3.4.1+2/<arch>/` before launch, to test the
  pre-populated-extraction hypothesis.

## Known limitation

The FAIR jar itself only contains **x86_64** natives. `--steam` therefore fails
on ARM64 until the aarch64 `libsteamworks4j.so` is built (Phase 1 next step) and
either packed into a shadow jar or placed in the pre-populated extraction dir
together with Valve's SDK 1.64 ARM64 `libsteam_api.so`.

