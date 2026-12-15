# Eden Crafters under FEX + Proton on ARM64 — capture and findings

> **Status (2026-12-15): first on-device capture, pipeline working, root cause
> still open.** The crash reproduces on the AYN Odin 3 (Armada OS, Proton 11
> ARM64 + arm64ec FEX). nativizer's `--fex-debug` now collects the material a
> FEX or game maintainer will ask for, including FEX's own diagnostic log —
> which on this platform is *only* obtainable by merging settings into
> Armada's `FEX_APP_CONFIG` (see §4). The remaining question is whether the
> failure is a FEX mis-translation or a game/`steamworks4j` bug; §7 lists the
> experiments that decide it.

## 1. Symptom

After a few clicks on co-op-related controls the game stops (in one run the
window closed with no dialog; in an earlier run the game logged an exception
and kept running).

The game writes its own files next to the exe (`edencraftersLogs.txt`,
`edencraftersErrorLogs.txt`). The recorded Java failure is:

```text
com.codedisaster.steamworks.SteamException: Couldn't retrieve callback method.
    at com.codedisaster.steamworks.SteamAPI.runCallbacks(Native Method)
    at net.osaris.alchemist.a.render(AlchemistGame.java:523)
    at com.badlogic.gdx.backends.lwjgl3.Lwjgl3Window.update(Lwjgl3Window.java:387)
    at com.badlogic.gdx.backends.lwjgl3.Lwjgl3Application.loop(Lwjgl3Application.java:207)
    at com.badlogic.gdx.backends.lwjgl3.Lwjgl3Application.<init>(Lwjgl3Application.java:129)
    at com.badlogic.gdx.backends.lwjgl.DesktopLauncher.main(DesktopLauncher.java:289)
```

`Couldn't retrieve callback method.` is a string inside the depot's own
`libs/steamworks4j64.dll`, thrown from
`Java_com_codedisaster_steamworks_SteamAPI_runCallbacks` →
`SteamAPI_RunCallbacks`. The failing lookup is therefore between steamworks4j's
native callback dispatcher and the Java callback class the game registered.
Osaris's patched `SteamNetworkingSockets`/`SteamNetworkingMessages` callbacks
are the prime suspects: they are the only non-upstream callbacks.

## 2. Environment

| | |
| --- | --- |
| Device | AYN Odin 3, 8 CPUs, 14.9 GB RAM, Adreno 830, Game Mode (gamescope) |
| OS | Armada `20261214.f3f57ca`, kernel `7.2.6` aarch64 |
| Steam | ARM64 client, appid `2570210`, build `26836948`, SD-card library |
| Compat tool | `armada-proton` `11.0-20261203-6` (`config_info`: `11.0-100`) |
| Emulator | arm64ec/wow64 FEX inside Proton: `libarm64ecfex.dll` sha256 `9c69adce…b093e82`, `libwow64fex.dll` sha256 `ee779527…879df5a3` |
| FEX profile | `/etc/armada/game-tweaks.json` → `2570210.fexProfile = "compatible"` (Multiblock=0, TSO on, vector+memcpy TSO on, precise x87) |
| Game runtime | Oracle JDK 17.0.2 (Windows), LibGDX 1.12.1, LWJGL 3.3.3, steamworks4j 1.9.0 + Osaris networking extras |

**Already-negative result:** the crash still happens with Armada's `compatible`
profile, i.e. with block linking off, full x86 TSO emulation and precise x87.
That makes a plain JIT/TSO emulation bug less likely and is why the next
experiments are O0/thunks, not "turn TSO on".

## 3. Reproduction

Steam's own launch chain (from `~/.local/share/Steam/logs/console_log.txt`):

```text
/usr/libexec/armada/armada-game-launch \
  $STEAM/linuxarm64/steam-launch-wrapper --oom-score-adjust 900 -- \
  $STEAM/steamrtarm64/reaper SteamLaunch AppId=2570210 -- \
  $STEAM/steamapps/common/SteamLinuxRuntime_4-arm64/_v2-entry-point \
    --verb=waitforexitandrun -- \
  $STEAM/compatibilitytools.d/armada-proton/proton waitforexitandrun \
  "$LIB/common/Eden Crafters/EdenCrafters.exe"
```

`nativizer` is inserted where `armada-game-launch` execs its command, so it
inherits the `FEX_APP_CONFIG` Armada generated for this launch:

```text
armada-game-launch \
  nativizer --fex-debug --measure --ignore-start 5 \
  <steam-launch-wrapper …> -- <reaper …> -- <_v2-entry-point …> -- <proton …> -- EdenCrafters.exe
```

The full script (exports the Steam/Game Mode environment, then runs the chain)
is `artifacts/eden-fex-debug/eden-fex-debug.sh` (git-ignored). A run ends with:

```text
nativizer: decision=fex-debug
nativizer: fex_capture=$HOME/.local/state/nativizer/fex/2570210-<epoch>
nativizer: fex_app_config_patched=SilentLog,OutputLog
nativizer: fex_log_bytes=0
nativizer: child_exit=0
```

**Short paths for Steam launch options.** Steam runs launch options through
`/bin/sh -c` with `PATH=/usr/local/bin:/usr/bin`, and `/usr` is a read-only
overlay here, so nothing can be linked into `PATH`. Keep the binary in the home
directory and use `~/bin` helpers (tilde expands in `sh`, so the typed string is
short):

| Launch option | What it does |
| --- | --- |
| `~/bin/eden-native %command%` | the **native A/B**: `nativizer --measure` swaps in the ARM64 JVM + payloads (the Proton chain is ignored) |
| `~/bin/eden-fex %command%` | a **Steam-driven FEX capture**: re-execs `armada-game-launch` with nativizer inserted *inside* it, so `FEX_APP_CONFIG` exists and the FEX log/SMC isolation settings apply |
| `~/bin/nativizer …` | plain symlink to `~/nativizer/nativizer` |

`eden-fex` is deliberately not just `nativizer --fex-debug %command%`: outside
`armada-game-launch` there is no `FEX_APP_CONFIG` yet, and the arm64ec FEX would
ignore every `FEX_*` variable (see §4).

Measurements from the first full run: 181 samples, `gamescope_focus=2570210`
for 100% of samples, 30.3 fps average, 2.11 CPU cores, 2.18 GB RSS / 1.54 GB
PSS, 64.5 °C max.
## 4. Platform finding: the Proton FEX only reads `FEX_APP_CONFIG`

* Proton 11 ARM64 runs x86-64 code with `libarm64ecfex`/`libwow64fex` inside
  Wine, not `/usr/bin/FEX`.
* That FEX **ignores `FEX_*` environment variables** and the on-disk
  `compatibilitytools.d/armada-proton/files/share/fex-emu/Config.json`
  (verified: adding `SilentLog`/`OutputLog` there changed nothing). Armada's
  wrapper documents `FEX_APP_CONFIG` as the only channel it reads.
* `FEX_APP_CONFIG` does work for `SilentLog`: after nativizer merged it into
  Armada's per-launch file, FEX emitted its `D <tid> …` diagnostics — 139,330
  lines in one 3-minute run.
* `OutputLog` is **not implemented** in this build: during a live run no
  process held the requested log file open and it stayed 0 bytes. FEX's log is
  therefore recovered from `PROTON_LOG`'s `steam-2570210.log`; nativizer copies
  that into the capture as `proton.log`, and the extracted FEX-only lines are
  kept as `fex-from-proton.log`.

This is why `--fex-debug` must wrap the *inside* of `armada-game-launch`, and
why nativizer now restores the launcher's `FEX_APP_CONFIG` after the run.

## 5. FEX-side evidence from the capture

`fex-from-proton.log` (139,330 lines) contains:

| Pattern | Count | Interpretation |
| --- | --- | --- |
| `Handled self-modifying code` | 63,411 | expected for HotSpot (code-cache patching) |
| `Call-ret stack inbalance` | 6,032 | FEX's shadow return-stack mismatch; high volume |
| `Exception: Code: C0000005` (handled) | 21 dispatched to Wine | JVM implicit null checks / SMC probing |
| `Passing through exception` | 1 (last event) | FEX forwarded a guest access violation |

The final event:

```text
D 2E0 Exception: Code: C0000005 Address: 7FEAFBC4CF8C
D 2E0 Reconstructing context
D 2E0 pc: 7FEAFBC4CF8C rip: 112B4ADD
D 2E0 Exception: Code: C0000005 Address: 112B4ADD
D 2E0 Passing through exception
warn:seh:… code=c0000005 addr=00000000112B4ADD  info[1]=00000000092E0000
warn:seh:virtual_unwind backtrace: 00000000112B4ADD: unknown module.
… unwind info at 000000000930039C … function 0000000009300000-0000000018300000
```

**This lands inside FEX's own SMC bookkeeping.** FEX registers the guest code
ranges it translates in `Add SMC interval:` lines; the faulting
`rip=0x112B4ADD` is inside `0x112B0000-0x112C0000`, one of 194 distinct
intervals (19.2 MB of guest code) seen in this run, with **21,188 distinct
guest addresses rewritten** (the `fault:` field of
`Handled self-modifying code`). No loaded module covers either the rip or
`0x09300000`, so both are anonymous JIT regions — the JVM's code cache. In
other words: the guest was executing a page it had just rewritten, i.e. right
in the path FEX invalidates and re-translates.

It reads `0x092E0000` at guest `rip=0x112B4ADD` (the value is also in `r11`),
with nonsensical unwind metadata. After that the game wound down and exited
without an `hs_err_pid*.log`, without a new entry in
`edencraftersErrorLogs.txt`, and with the Proton log ending in an ordinary DLL
unload. The run before it *did* write the Java exception above three times and
kept running.

## 6. What the game's own artifacts say

* `edencraftersLogs.txt` reaches `Ready.` and stops; there is no shutdown line.
* `edencraftersErrorLogs.txt` gained nothing on the second run, so the fatal
  path did not go through the game's uncaught-exception logger.
* No `hs_err_pid*.log` in the depot, `%TEMP%` under the prefix, or
  `~/.edencrafters`; no `.mdmp`.

## 6a. Isolation matrix (each run = one user click-through)

| `--fex-debug=` | Config written to `FEX_APP_CONFIG` | Result |
| --- | --- | --- |
| (plain) | `SilentLog`, `OutputLog` | runs ~178 s, silent exit; final guest AV `0x112B4ADD` inside SMC interval `0x112B0000-0x112C0000` |
| `mtrack` | `SMCChecks=mtrack` | same regime: 142 s, 61,917 SMC handlings, 5,693 imbalances, silent exit |
| `nosmc` | `SMCChecks=none` | **dies at 16.7 s** while compiling shaders: guest AV at `0x9304CCF` (JVM stub region) — without invalidation the JVM breaks immediately |
| `jit` (O0) | `Multiblock=0`, `O0=1` | **dies at 5.6 s**: `C000001D` (STATUS_ILLEGAL_INSTRUCTION) at `steam.exe+0x24D0` |
| plain, on `-7` (main, FEX 0001–0024) | `SilentLog`, `OutputLog` | **same failure**, 108 s: 15 pass-throughs, the last at `0x111B9AC2` inside SMC interval `0x111B0000-0x111C0000`; 57,113 SMC handlings, 5,139 imbalances |

The `-7` run adds the sharpest signal in the whole set: **13 of the 15 passed-through
access violations read the same unmapped address `0x092E0000`** from different guest
code sites (`0x9B8A4A9`, `0x10E7B172`, `0x1111A880`, `0x111BA588`, `0x111B9AC2`, …).
All of them are in anonymous JVM code regions, and `0x092E0000` sits `0x20000`
below `0x09300000` — the base of the first SMC interval / JVM stub region. One
shared bad pointer rather than one bad translation suggests the JVM is
dereferencing stale metadata just below its own code cache, which its code only
reaches after thousands of SMC invalidations.

Two further runs confirm the pattern is systematic, not one code site:

| `--fex-debug=` | Result | Faulting address |
| --- | --- | --- |
| `nol2` (`DisableL2Cache=1`) | 78 s, 35 pass-throughs | `0x092E0000` ×33 |
| `nodisk` (`DiskCache=0`) | 18 pass-throughs | **`0x091E0000` ×15** (the JVM's code region moved to `0x09200000` that run) |

So in every configuration the bad pointer is exactly **`<code-region base> -
0x20000`** — an unmapped page just below the JVM's own code cache — regardless
of which FEX cache/SMC mode is used. Neither `DisableL2Cache` nor `DiskCache=0`
changes the outcome.

Conclusion so far: SMC invalidation is both *required* (no-SMC dies instantly)
and *sufficient to corrupt* this guest (default and MTrack both end in a guest
AV near freshly rewritten code). The failure survives the entire FEX patch
series up to 0024, so it is still open.

## 6b. The linked Armada fix is already in the crashing build

`armada-os/armada@67826dd` ("fix(proton): let a process write to code FEX
write-protected") adds **FEX 0011** + **wine 0027**, and the installed
`armada-proton` `11.0-20261203-6` already has both halves:

```text
libarm64ecfex.dll  BTCpu64NotifyMemoryWrite  (ARM64EC export)
ntdll.dll          BTCpu64NotifyMemoryWrite  (ARM64EC syscall wrapper)
libwow64fex.dll    BTCpuNotifyMemoryWrite    (WOW64 export)
wow64.dll          BTCpuNotifyMemoryWrite    (WOW64 write path)
```

So this is a **remaining hole in the same area**, not the bug that commit fixed.
What `-6` does *not* have is the rest of Armada's FEX series, which is entirely
about this machinery: 0012 (wow64: lock the JIT context while holding
`ThreadCreationMutex`), 0013–0015 (lock the JIT context around the self-write
notification, keep it across nested notifications, take a due suspend), 0016
(drop the guest opcode map of an abandoned compile attempt), 0017–0018
(execute-breakpoint instruction boundaries / per-thread translation isolation),
0019 (ARM64EC x64 debug registers), up to 0024. `-6` was built from armada
`0ceaf95`, which is behind those; `RELEASE.env` already says
`11.0-20261203-7`. Building `main` is therefore the next bisect step (§7.1).

**Done, and the answer is no:** `-7` was built on the Odin 3
(`experimental-11.0-20261203b-armada-11.0-20261203-7`, `libarm64ecfex.dll`
sha256 `f700623a…`) and installed over `-6`. Eden Crafters fails the same way
(108 s, same SMC-interval fault, 13/15 faults reading `0x092E0000`). So the
failure is **not** covered by Armada's FEX series up to 0024.

## 7. Open questions and the next experiments

1. **What exactly did the user see on the second run** (window closed, freeze,
   dialog)? That decides whether the last guest AV is the fatal one.
2. **O0 / no-block-linking — tested, unusable on this build.** With
   `--fex-debug=jit` (`Multiblock=0`, `O0=1` merged into `FEX_APP_CONFIG`) the
   launcher exits after **5.6 s** and FEX reports
   `D 24 Exception: Code: C000001D` (STATUS_ILLEGAL_INSTRUCTION) at guest
   `0x1400024D0` (`steam.exe + 0x24D0`) and `0x7FFFFEAE9BE0`, followed by a
   `C0000005` in `ntdll.dll`. That is the interpreter failing on an instruction
   at startup, not the co-op crash, so O0 cannot be used as a discriminator
   here (`artifacts/eden-fex-debug/run3-o0/`). (An earlier attempt also
   produced this, but with a duplicate `Multiblock` key in the merged config;
   the merge now replaces keys, and the result is identical, so the duplicate
   was not the cause.)
3. **SMC / host-code-cache A/B — the next runs.** Because the fault lands in
   an SMC interval, the order is `--fex-debug=mtrack` (`SMCChecks=mtrack`,
   a different invalidation mechanism), then `--fex-debug=nol2`
   (`DisableL2Cache=1`, stale blocks served across cores) and
   `--fex-debug=nodisk` (`DiskCache=0`, stale translations from an earlier
   launch). `--fex-debug=validate` adds disk-cache validation. If MTrack makes
   the crash disappear, the report is precise: *mprotect-based SMC invalidation
   of JVM-rewritten code pages yields a stale/incorrect translation*.
4. **Thunks are not applicable here**: `FEX_THUNKCONFIG` disables the
   *Linux-guest* GL/Vulkan/ALSA thunks; this is a Windows PE game, so the JNI
   path does not use them. (`--fex-debug=thunks` stays a tool for x86 Linux
   depots.)
5. **Native-JVM A/B** (on-device): run the same jar on the ARM64 JVM with the
   ARM64 `steamworks4j 1.9.0-osaris` pair (E3). If the Java exception does not
   occur there, the bug is in the FEX/Proton path rather than in the game's
   callback contract.
6. **x86_64 Proton A/B** (Intel host/container, same depot + Proton): if the
   same buttons crash there, FEX is exonerated and the report goes to the
   game/steamworks4j developers instead.

## 7.1 Building armada-proton `-7` on the device

Armada's own build path runs natively here (arm64 podman, no emulation):

```bash
git clone --depth 1 https://github.com/armada-os/armada ~/armada-src
cd ~/armada-src/packages && ./build-local.sh armada-proton
```

`build-local.sh` runs `packages/armada-proton/build.sh` inside Valve's
`steamrt4/sdk/arm64-llvm` image (pinned by digest in `BASE.env`): it fetches
Proton `experimental-11.0-20261203b`, applies `patches/` in path order, commits
the FEX patches so FEX's code-cache key changes, then runs one
`make … all` (wine + FEX + dxvk + vkd3d-proton + ffmpeg/gstreamer). Output is
`packages/armada-proton/out/armada-proton/` (the release workflow tars it as
`armada-proton.tar.gz`).

Installing a test build (reversible):

```bash
CT=~/.local/share/Steam/compatibilitytools.d
mv "$CT/armada-proton" "$CT/armada-proton-11.0-20261203-6.bak"
cp -a ~/armada-src/packages/armada-proton/out/armada-proton "$CT/"
```

**Where the tree lives.** `build.sh` compiles inside the container
(`/tmp/proton`, `/tmp/proton-build`) and `build-local.sh` runs `podman run
--rm`, so that tree is ephemeral — and `build.sh` deletes it on every start
anyway. Podman's *images* do persist in the graphroot
(`~/.local/share/containers/storage`, under the home btrfs), but a `--rm`
container's writable layer — which is where `/tmp/proton` lives — is deleted
when the build exits, and a reboot makes it exit. The armada checkout
(`~/armada-src`) and the release tree (`packages/armada-proton/out/`) are in
the home directory either way. For experiments that should survive a reboot use
`tools/armada-proton-build.sh` (deployed as
`~/armada-build/build-armada-proton.sh`): it mounts `~/armada-build/tmp` at
`/tmp`, keeps ccache in `packages/armada-proton/.ccache` and replaces the
`rm -rf` with a `KEEP_SRC` guard (default 1), so a rerun continues from what is
there:

```bash
~/armada-build/build-armada-proton.sh            # ~/armada-src, reuse tree
KEEP_SRC=0 ~/armada-build/build-armada-proton.sh # from scratch
```

The SMC/L2/disk-cache matrix stays useful afterwards: if `-7` fixes the fault,
the same runs say which mechanism changed; if it does not, the capture can be
filed as an Armada/FEX issue with `artifacts/eden-fex-debug/run2/` attached.

## 8. Artifacts (git-ignored)

`artifacts/eden-fex-debug/run1/` and `run2/`:

| File | Contents |
| --- | --- |
| `capture/env.txt` | kernel, page size, `FEXGetConfig --all-emu-info`, cwd, allowlisted FEX/Proton/Steam env, RootFS, Vulkan summary, compat-tool version + FEX DLL hashes |
| `capture/proton.log` | `PROTON_LOG=1` Wine log with FEX's diagnostics (15.8 MB) |
| `fex-from-proton.log` | the extracted `D/I/W <tid>` FEX lines (8 MB) |
| `capture/fex-app-config.json` | the per-launch FEX config nativizer merged into |
| `capture/fex.log` | empty on this build (see §4) |
| `capture/run.log` | nativizer facts, `child_exit`, focus/measurement summary |
| `edencrafters-logs.txt`, `edencrafters-errorlog.txt` | the game's own logs |
| `last-report.txt/json/csv` | measurement |
| `publish/` → `run2-redacted/` | capture + game logs, redacted for sharing (the tool reported persona ×3, SteamID64 ×1, home paths ×29; residual checks clean) |

**Privacy:** every capture contains the Steam persona and account id (the game
prints `<persona> (<steamid64>) joined the server`). Redact before publishing:

```bash
tools/redact-fex-capture.py artifacts/eden-fex-debug/run2/publish \
    artifacts/eden-fex-debug/run2-redacted --name <persona>
## 9. Issue draft (armada-os/armada — the FEX patch series lives there)

> **armada-proton: JVM game still faults in SMC-invalidated code with the FEX
> patches up to 0024**
>
> **Game / device.** *Eden Crafters* (`2570210`), Windows depot build `26836948`
> (Oracle JRE 17.0.2 + LibGDX 1.12.1 + LWJGL 3.3.3 + steamworks4j 1.9.0 with an
> Osaris `SteamNetworkingSockets`). AYN Odin 3, Armada `20261214.f3f57ca`,
> kernel `7.2.6`, Adreno 830, Game Mode.
>
> **Builds tried.** `armada-proton 11.0-20261203-6` (installed) and
> `11.0-20261203-7`, built here from `main` with
> `packages/build-local.sh armada-proton` (FEX pin `FEX-2611-149-gefe2bb7c` plus
> patches 0001–0024; `libarm64ecfex.dll` sha256 `f700623a…` vs `9c69adce…` in
> `-6`). **Both fail the same way**, so the 0011/0027 write-notification fix and
> the 0012–0024 locking/compile-map/breakpoint series do not cover this case.
>
> **Symptom.** After 1–3 minutes in a world the process exits silently:
> `child_exit=0`, **no** `hs_err_pid*.log`, no `.mdmp`, and no new entry in the
> game's own `edencraftersErrorLogs.txt`; Proton's log ends in a normal DLL
> unload.
>
> **What FEX logs** (`SilentLog=0` merged into `FEX_APP_CONFIG`; the arm64ec FEX
> ignores `FEX_*` and `share/fex-emu/Config.json`): 57k–63k `Handled
> self-modifying code`, 5–6k `Call-ret stack inbalance`, and 15–35 guest access
> violations that FEX passes through. **13/15 (and 33/35 with
> `DisableL2Cache=1`) read the same unmapped address `0x092E0000`** from
> *different* guest code sites in anonymous JVM code regions (`0x9B8A4A9`,
> `0x10E7B172`, `0x1111A880`, `0x111BA588`, `0x111B9AC2`, …); the last rip is
> inside one of FEX's own SMC intervals (`0x111B0000`–`0x111C0000`).
> `0x092E0000` is `0x20000` below `0x09300000`, the base of the first SMC
> interval / JVM stub region, and no loaded PE module covers either range.
>
> **Isolation matrix** (all keys merged into `FEX_APP_CONFIG`): default
> (mprotect) → fails 108–178 s; `SMCChecks=mtrack` → same; `SMCChecks=none` →
> dies in 16.7 s during shader compile (guest AV `0x9304CCF`), i.e. invalidation
> is *required*; `DisableL2Cache=1` → same (78 s); `O0=1,Multiblock=0` → dies in
> 5.6 s with `C000001D` at `steam.exe+0x24D0`.
>
> **Why FEX-side.** The faulting code is JVM-generated code that FEX invalidates
> and re-translates thousands of times per minute here; the failure changes
> immediately when SMC detection is disabled; and the same jar does not reach
> this state on x86-64. (In one earlier run the game also logged
> `SteamException: Couldn't retrieve callback method` from its own
> `libs/steamworks4j64.dll`, which may be the same corruption surfacing through
> JNI.)
>
> **Asks.** (1) Is this reproducible in your CI? (2) Is there a debug-only trace
> for the self-write notification / `InvalidationTracker` path
> (`BTCpu64NotifyMemoryWrite`, `BeginUntrackedWriteLocked`,
> `InvalidateAlignedInterval`) we could enable? We can build and test patch
> candidates on the device in ~1 h now. (3) If useful we can attach the redacted
> Proton log (15–38 MB with FEX's `D <tid>` lines), `env.txt` (`FEXGetConfig
> --all-emu-info`, compat-tool + FEX hashes) and the full fault table.
>
> Repro is the plain Steam chain (`armada-game-launch → steam-launch-wrapper →
> reaper SteamLaunch → SLR4 _v2-entry-point → armada-proton/proton
> waitforexitandrun → EdenCrafters.exe`); `nativizer --fex-debug` is only the log
> collector, the fault reproduces without it.
```