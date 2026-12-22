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
| plain, FEX **upstream** `main` `5c82a4d3` (Armada FEX patches skipped) | **dies in 24.2 s** during asset load: unhandled `c0000409` (fastfail / stack-buffer-overrun status) at `0x6ffff4f72b05` | — |

The upstream row is deliberately *without* Armada's `patches/FEX/0001–0024`, and
upstream does not export `BTCpu64NotifyMemoryWrite`, so their write-protect +
write-notification scheme is absent there. HotSpot then fails almost at once —
consistent with the patch notes ("Java games (HotSpot) hung on Steam's launch
screen or crashed at start"). So upstream `main` alone neither confirms nor
refutes an upstream fix; it shows the Java/SMC patches are load-bearing, and the
remaining bug sits on top of the *full* series.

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
mv "$CT/armada-proton" ~/backups/armada-proton-11.0-20261203-6.bak
cp -a ~/armada-src/packages/armada-proton/out/armada-proton "$CT/"
```

**Keep the backup OUTSIDE `compatibilitytools.d`.** Every directory there is
scanned by Steam; a `.bak` copy still carries a `compatibilitytool.vdf` whose
`compat_tools` key is `armada-proton`, so it collides with the real tool and
Steam can resolve `armada-proton` to the backup (observed on `odin3` 2026-12-21
with Grounded, `962130`: launches hung in `ProcessingInstallScript` with
`wineboot.exe --init` spinning because the mutated `.bak` was selected). After
moving a tool directory, restart the Steam session
(`systemctl --user restart gamescope-session-plus@steam.service`) so it rescans
— Steam caches the resolved tool path in memory for the client session.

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
```
## 9. Issue draft (armada-os/armada — the FEX patch series lives there)

> **Superseded (2026-12-15):** this draft was written while the failure was
> believed to be in FEX's SMC-invalidation path. The root cause is now known
> to be in **wine's host-side `ntdll.so` `segv_handler`** (Armada's wine
> patch) - see **section 15** for the core-dump evidence and the issue draft
> that should be filed instead.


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
> is *required*; `DisableL2Cache=1` → same (78 s); `DiskCache=0` → same
> (18 pass-throughs, `0x091E0000` ×15 — the code region had moved to
> `0x09200000`); `O0=1,Multiblock=0` → dies in 5.6 s with `C000001D` at
> `steam.exe+0x24D0`. We also built FEX-Emu `main` (`5c82a4d3`) *without* your
> `patches/FEX/*` series: that fails much earlier (`c0000409` at 24 s during
> asset load), so your Java/SMC patches are load-bearing and the remaining bug
> is on top of the full series.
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
## 10. Instrumented FEX loop (set up 2026-12-15)

The iteration loop is now minutes, not a Proton rebuild:

```bash
# one-off, and already done: full build leaves a persistent tree in ~/armada-build/tmp
tools/armada-proton-build.sh

# edit the Armada-patched FEX source (pin efe2bb7c + patches 0001-0024)
$EDITOR ~/armada-build/tmp/proton/FEX/Source/Windows/ARM64EC/Module.cpp

# add the opt-in trace hooks (idempotent, anchor-checked)
tools/fex-trace-instrument.py ~/armada-build/tmp/proton/FEX

# rebuild ONLY FEX (aarch64 + arm64ec + unixlib) and install into armada-proton
tools/fex-rebuild.sh        # ~1-3 min with ccache; previous libs in ~/armada-build/fex-prev
```

The trace is inert unless `FEX_TRACE_SMC=1` is set for the game
(`FEX_TRACE_MAX=<n>` caps untracked ranges, `FEX_TRACE_WATCH=a,b` always logs
ranges touching those addresses). It prints, through FEX's logger, into
`PROTON_LOG`:

```text
SMC-FLUSH addr: 6FFFF3EC0000 size: 19B4000
Passing through exception fault: 92E0000 host_pc: 9B827D0
```

`SMC-WRITE`, `SMC-FLUSH` and `SMC-DIRTY` mark `BTCpu64NotifyMemoryWrite`,
`BTCpu64FlushInstructionCache` and `BTCpu64NotifyMemoryDirty`; the pass-through
line now carries the guest fault address and the native JIT pc.

**First smoke run (30 s, game at the menu):**

* `Passing through exception fault: 92E0000` from `0x9B827D0` and `0x9B868D8` —
  the `<code-region base> - 0x20000` fault already happens *during startup*
  and recurs; it is not a one-off at the end of the session.
* `SMC-WRITE` count **0** — `BTCpu64NotifyMemoryWrite` (FEX 0011 + wine 0027) is
  never called by this game: the JVM rewrites code with plain stores handled by
  the mprotect path (`Handled self-modifying code`), so the write-notification
  fix is not involved in this failure.
* `SMC-FLUSH` arrives with very large ranges (25 MB, 1.8 MB) — mapping-wide
  flushes rather than per-method ones; worth correlating with the faults.

Next: a full click-through with `FEX_TRACE_SMC=1` and
`FEX_TRACE_WATCH=<fault>`, treating `SMC-FLUSH`/`Handled self-modifying code`
for the faulting page as the interesting correlation (is the page ever
invalidated, or only translated once and executed stale?).
> Repro is the plain Steam chain (`armada-game-launch → steam-launch-wrapper →
> reaper SteamLaunch → SLR4 _v2-entry-point → armada-proton/proton
> waitforexitandrun → EdenCrafters.exe`); `nativizer --fex-debug` is only the log
> collector, the fault reproduces without it.
## 11. False lead resolved: the `0x92E0000` faults are JVM safepoint polls

The instrumented build (§10) now logs the guest rip, registers and 16 opcode
bytes at every pass-through. The faults decode as:

```text
fault: 92E0000 host_pc: 10E77731 guest_rip: 10E77731
SMC-GUEST      rax: 4B rbx: 60C76FED0 rcx: 5 rdx: 60C7A95B0 rsi: F2 rdi: 0 r11: 60C7A9988 rsp: 11EC20
SMC-GUESTBYTES 41 85 02 44 8B 54 24 38 45 85 D2 0F 8F D2 00 00
```

`41 85 02` is `test dword ptr [r10], eax`, and the fault address *is* the
memory operand, so `r10 = 0x92E0000`. That is HotSpot's **safepoint polling
page**: a permanently unmapped page the JVM reads on purpose and turns into a
safepoint check. It is placed just below the code cache
(`0x9300000 - 0x20000`), which explains why every run showed the same
`<base> - 0x20000` value, why it surfaced at different times depending on the
run, and why Wine reports "unknown module". The two `fault: 0` events are the
same idiom for implicit null checks (`mov eax, [rsi]` with `rsi = 0`).

Consequences for the investigation:

* The FEX-side signals in §5/§6a are **expected behaviour**, not corruption:
  12/14 faults are safepoint polls, `SMC-WRITE` is never called (the JVM writes
  code with plain stores through the mprotect path), and FEX's only flushes are
  two mapping-wide Wine flushes.
* What remains is the *silent, clean exit*, which coincides with the game's own
  Steamworks failure (`SteamException: Couldn't retrieve callback method`).
  That points away from FEX and toward the game's callback contract.
* The decisive test is therefore the same depot on **x86-64** (native JVM via
  nativizer, or Proton) with the same clicks: if it dies there too, FEX is
  exonerated and the report belongs to the game developers; the capture and the
  instrumentation remain useful either way.

The instrumentation itself is kept: `tools/fex-trace-instrument.py` +
`tools/fex-rebuild.sh` turn a FEX hypothesis into a ~1-2 minute rebuild, and the
## 12. The exit is a deliberate game quit (exit hook)

> **Corrected by section 15:** there is no Java-level exit at all; the process is killed by a SIGSEGV inside wine's host `ntdll.so` `segv_handler`.


Adding an `SMC-TERM` hook on `ProcessTerm` (i.e. `NtTerminateProcess`) settles
what the "crash" is:

```text
D 24 SMC-TERM after: 0 status: 0
D 24 SMC-TERM after: 1 status: 0
```

The process terminates itself from the **main thread (tid 24)** with
**status 0**, immediately after ordinary code patching — no fault, no unhandled
exception, no `hs_err`. So the game/JVM chooses to exit (consistent with it
handling the `SteamException: Couldn't retrieve callback method` and quitting).
That is not an emulator crash: FEX and wine faithfully execute an `exit(0)`.

Remaining question (the user's framing: *if it only breaks under our stack, we
have to make our stack behave*): is the callback-lookup failure specific to the
x86-64 JNI running under wine/FEX? The native ARM64 A/B could not be driven:
the native build runs (audio plays, window `Eden Crafters 1920x1080 viewable`
on `:0` and `:1`) but Game Mode does not present or focus a window Steam did not
launch, and the `:1` attempt produced no further game-log output. `tools/xfocus.py`
(new, ctypes/libX11 only) can raise/activate/force-fullscreen such a window —
it found and moved the window, but the screen stayed blank, so the native path
also needs a rendering investigation before it can serve as an A/B.

Cheaper decisive tests, in order of effort:

1. **Run the game on x86-64** (any desktop Steam/Windows machine) and click the
   same controls. If it fails there too, the bug is the game's and FEX is
   exonerated; if it does not, the failure is specific to our ARM stack.
2. **Headless JNI probe** using the game's own jar classes: register a
   `SteamNetworkingSocketsCallback` the way the game does and call
   `SteamAPI.runCallbacks()`, built for x86-64 Linux and ARM64 (both payload
   variants exist). This tests the callback contract without a game window.
3. **Native-rendering debug** to make the ARM native A/B usable
   (GLFW/EGL presentation under gamescope on a Wayland-only device).
### 12.1 x86-64 control run checklist (to compare against the ARM captures)

Run the same depot on an x86-64 machine and repeat the *same* clicks. Best
control order (most comparable first):

1. **Steam Linux on x86-64 (Proton)** — same depot, x86-64 JNI, Wine, no FEX.
   This isolates FEX/wow64 completely.
2. **Windows** — the platform the game targets.

Record, for each attempt:

| Observation | Why |
| --- | --- |
| Which controls were clicked, in order, and how long after reaching `Ready.` | the ARM runs fail 30–80 s in; the report needs the exact inputs |
| Did the window vanish to desktop, freeze, or show a dialog? | ARM runs exit silently, `child_exit=0` |
| `edencraftersErrorLogs.txt` next to `EdenCrafters.exe` after the failure | does it gain `SteamException: Couldn't retrieve callback method. / at com.codedisaster.steamworks.SteamAPI.runCallbacks(Native Method) / at net.osaris.alchemist.a.render(AlchemistGame.java:523)`? |
| `edencraftersLogs.txt` tail | our runs stop at `punkgeek is ready.` with no shutdown line |
| Exit code / does Steam still think it is running | our runs end `child_exit=0` |

Interpretation:

* fails identically on x86-64 → the bug is not FEX/wow64; it is the game's
  callback contract (or Wine/Proton on both hosts), and the report goes to the
  Eden/Osaris developers with our capture as evidence.
* works on x86-64 → the failure is specific to the ARM stack, i.e. ours to fix
  (candidates: JNI callback lookup under arm64ec FEX, the ARM64 aspect of the
  JVM's thread/classloader behaviour, or the ARM64 `libsteamworks4j` build),
  and we continue with the FEX/wine loop we now have.

Reference points from the ARM captures: `artifacts/eden-fex-debug/run1..run10/`
(error log with the 3 stacked traces at 09:01:15, silent exits at 178 s / 142 s /
108 s / 78 s / 73 s, `SMC-TERM status 0`).
guest dump (rip, `test [r10]`, registers, opcode bytes) is the tool that
resolved this one.

## 13. The JVM's own crash log: DEP violation into a Java object (SIMD hypothesis)

> **Corrected by sections 14/15:** FEX emulates HotSpot's code faithfully (section 14), and the real kill is in wine's host signal handler (section 15).


While resetting the game's append-only logs, `hs_err_pid324.log` (55 KB, written
11:08 by the upstream-FEX run) turned up in the depot. It is the JVM's own
account of the failure:

```text
#  EXCEPTION_ACCESS_VIOLATION (0xc0000005) at pc=0x0000000605c1f240, pid=324, tid=328
# JRE version: OpenJDK Runtime Environment (17.0.2+8)
Command Line: -Xmx8G
Current thread: JavaThread "main" [_thread_in_Java, id=328]
siginfo: EXCEPTION_ACCESS_VIOLATION, data execution prevention violation at address 0x0000000605c1f240
RIP=0x0000000605c1f240 is an oop: com.badlogic.gdx.assets.AssetManager
  ('toLoad' 'I' @16  112)
CPU: total 8 ... family 6 model 166 stepping 1, cx8, cmov, fxsr, mmx, 3dnowpref, sse, sse2,
     sse3, ssse3, sse4.1, sse4.2, popcnt, lzcnt, tsc, tscinvbit, avx, avx2, aes, clmul,
     bmi1, bmi2, adx, sha, fma, vzeroupper, clflush, clflushopt, clwb, hv
```

Two things stand out:

1. The fault is a **DEP/execute violation with `main` jumping *into* a live Java
   heap object** while `AssetManager` was still loading (`toLoad = 112`). That is
   corrupted control flow — a wrong address or branch computed in compiled Java
   code — not an emulator translation fault (the trace showed none) and not a
   Steamworks/JNI error.
2. The guest JVM sees **AVX2 + FMA + BMI1/2 + ADX + SHA/AES** (no AVX-512), so
   HotSpot's C2 compiled this code with AVX2/FMA/BMI. If FEX mis-emulates one of
   those, the result is exactly this: silent wrong results and a jump into data,
   with no fault at the emulator level.

Test that needs no rebuild: the JVM created by the game's launcher honours
`JAVA_TOOL_OPTIONS`, so the instruction mix can be restricted from outside:

```bash
JAVA_TOOL_OPTIONS="-XX:UseAVX=0" nativizer --fex-debug …
```

`UseAVX=0` forces SSE2-only codegen. If the game then loads a world and survives
the controls that previously killed it, the bug is in FEX's AVX2/FMA/BMI
emulation, and the bisect is `UseAVX=1` (AVX1) / `UseAVX=2` (AVX2, the default)
to name the instruction class; if it still fails, the hypothesis moves to
another advertised family (ADX, BMI, AES/SHA, POPCNT, or the `xgetbv` path).

**First result:** with `JAVA_TOOL_OPTIONS=-XX:UseAVX=0` and the game logs reset,
the run reached `Ready.` with a *fresh* log (12:04:55) and sat in-world at
~52 fps / 2 GB RSS — the load completed inside that run rather than showing a
line left over from an earlier session. (Whether the previously fatal controls
survive is the pending behavioural check.) The JVM's stdout is not attached to
the game's stdout, so the "Picked up JAVA_TOOL_OPTIONS" banner does not appear in
our capture; the flag is verified by behaviour, or directly by running the
depot's `jre/bin/java -XX:UseAVX=0 -version` through the same chain.

## 14. Differential CPU/JIT probe: FEX is *not* generally mis-emulating HotSpot (2026-12-15)

The "HotSpot jits valid x86, FEX translates it wrongly" hypothesis needed a test
that does not depend on the game, on a window, on clicks, or on the user. The
answer is differential testing of *architectural results*: one `.class` file,
executed by the same x86-64 JVM build through FEX and by a native JVM, comparing
per-section checksums. The JVM specification makes these results platform- and
implementation-independent (integer/long arithmetic is exact, `hashCode`,
`Arrays.sort`, `TreeMap`/`LinkedHashMap` order, `CRC32`, SHA-256/MD5, AES,
`System.arraycopy`, `AtomicLong`/`synchronized` totals and exception paths are
fully specified; Java 17 mandates strict IEEE-754 per JEP 306, so `+ - * /`,
`sqrt`, `fma`, `rint`, `abs` are bit-exact). Any difference is therefore silent
mis-emulation. Transcendentals (`sin/cos/pow/exp/atan2/cbrt/log1p`) come from
each platform's libm/`StrictMath`, so they are printed as an *advisory* line and
excluded from the compared total.

`probes/fex-cpu-probe/CpuProbe.java` (13 compared sections + advisory):
`int_alu`, `long_alu` (incl. `multiplyHigh`, `divideUnsigned`, rotates),
`double_math`/`float_math` (`sqrt`, `fma`, `copySign`, `rint/floor/ceil/min/max`,
`nextUp`), `string_ops` (builder, `hashCode`, `substring`, `format`, switch on
string, UTF-8 length), `array_ops` (`System.arraycopy`, `Arrays.sort` TimSort,
`binarySearch`, `copyOf`, `String.join`), `branch_switch`,
`poly_calls` (interface dispatch, `instanceof` patterns),
`collections` (LinkedHashMap/TreeMap/ArrayList + streams),
`crypto` (CRC32, SHA-256, MD5, AES/CBC - exercises SHA-NI/AES-NI intrinsics),
`threads_atomics` (8 threads x 200k, `AtomicLong` + `synchronized`),
`gc_churn` (25 MB of short-lived arrays), `exceptions` (100k throw/catch/finally).

**Harness** (`artifacts/eden-fex-debug/probe-guest.sh`, `probe-matrix.sh`):
the *stock* Steam command line (same
`armada-game-launch -> steam-launch-wrapper -> reaper -> SLR4 -> armada-proton`
chain, same env) with the depot's `jre/bin/java.exe` instead of
`EdenCrafters.exe` - no window, no Steam API, no interaction. Two operational
findings that cost real time:

* **The guest's stdout/stderr never reach us.** Proton/wine plumbing swallows
  it: even `java.exe -version` produced zero bytes in the wrapper log, the pty
  log *and* the game-output tee, while exiting rc=0. Everything is therefore
  written to a *file* on `Z:` (`-Dprobe.out=Z:/…/probe.txt`), appended per
  section so a mid-run crash still leaves the earlier sections - and that works
  reliably.
* **`tools/run-under-pty.py`** still earns its place: it gives the chain a
  console (and returns the child's exit status).

**Result:**

| run | JVM | TOTAL |
| --- | --- | --- |
| native, no emulation | Temurin 17.0.21.1 x86-64 | `98ef1ad220231b6a` |
| **guest through FEX/wine+arm64ec** | **depot Oracle JDK 17.0.2 x86-64** | **`98ef1ad220231b6a`** |
| guest, `-XX:TieredStopAtLevel=1` (C1 only) | same | `98ef1ad220231b6a` |

Every section matches, including `crypto`, `threads_atomics` and `gc_churn`, and
even the advisory libm CRC matches (`3718f26c`, `acc=4672760611838972973`) - so
the Windows and Linux libm agree *and* FEX reproduces them. All three runs
complete and print `DONE sections=13`; no new `hs_err_pid*.log` appears in the
game directory.

**Consequences.**

1. "FEX mis-emulates HotSpot's JIT output in general" is **ruled out**, along
   with the specific SIMD-codegen story of section 13: 13 sections of
   JIT-compiled integer/FP/SIMD/crypto/thread/GC code, compiled by this exact
   JVM under this exact FEX build, produce bit-identical results. (The
   `UseAVX=0`/C1-only A/Bs failing on the real game point the same way: the bug
   is not in ordinary generated-code semantics.)
2. The remaining ARM-specific candidates are the ones this probe does *not*
   exercise: the **JNI/`arm64ec`+SEH boundary**, Steam callback dispatch
   across threads, LWJGL/GL, and the launcher's own JNI attach path. The
   `SteamException: Couldn't retrieve callback method` from
   `SteamAPI.runCallbacks` (section 4) is a callback-dispatch failure and stays
   the prime suspect; the DEP-violation `hs_err` (section 13) may be a
   *consequence* of it.
3. The harness is the reusable part: **any** Java code, including the game's own
   classes and its x86-64 Steamworks DLLs, can now be run headlessly in the
   guest under FEX (file output, no clicks) - and the same class can be run on
   the native ARM64 JVM for the A/B. That is the next experiment (§15).


## 15. Root cause: wine's `segv_handler` crashes while dispatching a guest exception (2026-12-15)

`coredumpctl` (the device has no strace/gdb, but `systemd-coredump` is enabled)
turned five silent failures into five identical SIGSEGV cores:

| pid | command | result |
| --- | --- | --- |
| 575239 | `EdenCrafters.exe` (stock launcher path) | SIGSEGV |
| 576360 / 577462 / 578278 / 579854 | `jre/bin/java.exe … DesktopLauncher` | SIGSEGV |

All five: `#0 = <ntdll.so base>+0x41c4c` — the **same code offset**, the base
varying only with ASLR (`0xffff8cac1c4c`, `0xffffaa071c4c`, `0xffff88e31c4c`,
`0xfffface71c4c`, `0xffff917c1c4c`). Mapping the last one in its core
(`tools/core-dump-map.py core.579854 0xffff917c1c4c`):

```
PC 0xffff917c1c4c -> …/armada-proton/files/lib/wine/aarch64-unix/ntdll.so+0x41c4c
registers: x24 = 0x00000000c0000005    (STATUS_ACCESS_VIOLATION being dispatched)
           x30 == pc, x8 = 0x0000ffff91875000, x27 = 0x00000000aa858fc6
```

Symbolising the installed `ntdll.so` (`aarch64-linux-gnu-nm -S`):

```
0x41b20 +0x424  t segv_handler
0x66020 +0x5f0  t virtual_handle_emulated_code_write
```

and disassembling `0x41c20..0x41c70`:

```
41c3c:  bl   virtual_handle_emulated_code_write   <-- Armada's FEX SMC write-support patch
41c40:  cbnz w0, 41f28                            ; "handled?" -> branch away
41c44:  ldr  x22, [x19, #432]
41c48:  bl   NtCurrentTeb
41c4c:  ldr  x8, [x0, #936]                       <-- SIGSEGV, x0 (TEB) unusable
```

The fault is therefore **inside wine's host-side signal handler**
(`aarch64-unix/ntdll.so`), on the *not-handled* branch just after
`virtual_handle_emulated_code_write` returns 0, while wine was dispatching a
guest `c0000005`. `virtual_handle_emulated_code_write` is a **static function
upstream wine does not have** — it belongs to Armada's FEX/SMC wine patch (the
emulated-code-write / `BTCpu64NotifyMemoryWrite` work that `armada-os/armada`
carries alongside FEX 0011/0027).

**This explains every symptom chased in §10–§14.** The JVM is never terminated
*by Java* — the *host* process dies inside a signal handler:

| observation | explanation |
| --- | --- |
| `checkExit` never fires; no uncaught handler; no shutdown hook | no Java-level exit was ever called |
| JFR `dumponexit` gives a 0-byte file and no chunks anywhere | there was no JVM shutdown or managed exit |
| no `hs_err_pid*.log` | HotSpot's own handler never ran |
| the wrapper reports a "clean" end (rc=0, FEX `SMC-TERM status: 0`) | the host died by signal; wine's teardown looks orderly |
| the game "restarts" after the failure | Steam / the launcher relaunches after the crash |
| FEX-side signals are all benign (19–38 pass-throughs, no `SMC-WRITE`) | ordinary JIT work; the faults are safepoint polls |
| identical depot + Proton on x86-64 works | no arm64ec wine, no `segv_handler` SMC path |

The last Java stack an instrumented agent saw (200 ms before the crash) was the
render thread in `GL43C.glMultiDrawElementsIndirect` ← `InstancedCloudRenderer` ←
`InGame.render` — what a *host*-side crash looks like from inside the JVM: it only
says what the renderer was doing, not what faulted.

### 15.1 What is still missing, and the next experiment

The guest exception that *triggered* the dispatch is not yet identified. The
instrumented FEX already logs it when `FEX_TRACE_SMC=1`:
`Passing through exception fault: <addr> host_pc: <pc> guest_rip: <rip>` — the
last such line before the core dump is the trigger, and `guest_rip` can be
attributed to a module from FEX's own `Load module <name> (<hash>): <base>` lines
in the same log. (In the crash run those detail lines were off because the run
did not export `FEX_TRACE_SMC=1`; note the last JNI library loaded before death
was `liblz4-java<…>.so`, and the interaction is co-op/networking.)

For upstream the actionable part is the patch itself: `segv_handler+0x12c`
(`0x41c4c`) runs after `virtual_handle_emulated_code_write` reports "not handled"
and dereferences `NtCurrentTeb()`'s result; the fault means the handler ran on a
thread whose TEB pointer was unusable (or the patch left state it later relies on
inconsistent).

### 15.2 Harness pitfalls worth remembering (these cost hours)

1. **The guest's stdout/stderr never reach the caller** through Proton/wine (even
   `java.exe -version` yields zero bytes while exiting 0). Write to a *file*
   (`-Dprobe.out=Z:/…`), appending per step so a crash keeps the earlier output.
2. **`-javaagent` cannot load when the launcher creates the JVM.** `EdenCrafters.exe`
   uses `JNI_CreateJavaVM`; when the JVM then loads `jre\bin\instrument.dll`
   dynamically, wine cannot resolve its `java.dll`/`jli.dll` imports
   (`err:module:import_dll … not found`) and the JVM aborts before the game's
   first log line. Running the same jar with `jre/bin/java.exe` preloads
   `java.dll`, and the agent loads.
3. **The game only tees stderr to `edencraftersErrorLogs.txt` if that file already
   exists at launch** (`DesktopLauncher.main`). Delete it and exceptions vanish.
4. **`edencraftersLogs.txt` is truncated per session** (`new PrintStream(...)`), so
   the failure state is erased ~10 s later by the restart. A 1 Hz md5-based
   sniffer of both logs preserves it.
5. `JAVA_TOOL_OPTIONS` *is* honoured by the launcher's JVM, but `-Xlog:…:file=Z:/…`
   is not (the `-Xlog` parser splits on `:`); `-XX:` options with `Z:/` paths are fine.
6. JFR is useless for this class of bug — but `-XX:StartFlightRecording` did prove
   that *no* JVM shutdown happened.
7. **`coredumpctl` is the high-value tool on this device** (no strace/ltrace/perf/gdb),
   and `tools/core-dump-map.py` maps a crash PC to its module without a debugger.

### 15.3 Tooling added (reusable)

| tool | purpose |
| --- | --- |
| `probes/fex-cpu-probe/CpuProbe.java` | differential CPU/JIT conformance probe, 13 sections (§14) |
| `probes/fex-cpu-probe/SteamProbe.java` | headless JNI/native-boundary probe: loads the depot's Steamworks JNI, `runCallbacks` loop, zip/IO/mmap/threads/GC/stack-overflow |
| `probes/fex-cpu-probe/ExitDumpAgent.java` (+ `exitdump.jar`) | `-javaagent` hooking `SecurityManager.checkExit`, uncaught exceptions, shutdown, and periodic all-thread snapshots |
| `probes/fex-cpu-probe/{ExitProbe,HelloProbe}.java` | agent/probe self-tests |
| `probes/fex-cpu-probe/{probe-guest,probe-matrix,eden-agentjava,eden-agentjava-errlog,eden-jfr,eden-exitdump}.sh` | run any Java (or the game) through the stock Steam chain, with file output |
| `tools/core-dump-map.py` | core-dump PC → module+offset, faulting registers, stack scan |
| `tools/run-under-pty.py`, `tools/fex-trace-instrument.py`, `tools/fex-rebuild.sh`, `tools/armada-proton-build.sh` | console/pty, FEX instrumentation, FEX/Proton rebuilds |
| `artifacts/eden-fex-debug/wine-crash-evidence.txt` | the five `coredumpctl info` summaries + the core mapping |

### 15.4 Issue draft (armada-os/armada — the wine patch / armada-proton)

> **Title:** `armada-proton: wine aarch64-unix ntdll.so segv_handler faults while
> dispatching a guest exception (Eden Crafters 2570210 co-op)`
>
> **Environment:** Odin 3, Armada `20261214.f3f57ca`, kernel 7.2.6, SM8750;
> `armada-proton 11.0-20261203-6` *and* a self-built `-7` from `main` (FEX patches
> 0001–0024 enabled). Game: Eden Crafters `2570210` (Windows depot, Oracle JDK
> 17.0.2, LibGDX 1.12.1, steamworks4j 1.9.0) launched through the stock Steam
> chain (`armada-game-launch → steam-launch-wrapper → reaper → SLR4 → proton`).
>
> **Symptom:** a few seconds after a co-op interaction the game disappears with
> no message. No Java-level exit (`SecurityManager.checkExit` hooked and never
> fired), no uncaught exception, no JVM shutdown hook, no JFR recording (0-byte
> file even with `dumponexit`), no `hs_err_pid*.log`. The process "exits 0"
> from the wrapper's point of view. Steam relaunches the app afterwards. The same
> depot + Proton on x86-64 works, so the game and its DLLs are not implicated.
>
> **Root cause (core dumps):** `coredumpctl` holds a SIGSEGV core for every
> failure, all with an identical crash site:
>
> ```
> PID 579854 (java.exe)  Signal: 11 (SEGV)
> Stack trace of thread 579988:  #0 = #1 = 0x0000ffff917c1c4c
> ```
>
> which maps to `…/armada-proton/files/lib/wine/aarch64-unix/ntdll.so+0x41c4c`
> (`tools/core-dump-map.py`), i.e. **inside `segv_handler`** (symbol table:
> `segv_handler` = `0x41b20..0x41f44`, crash at `segv_handler+0x12c`). The five
> cores differ only by ASLR base (`…8cac1c4c`, `…aa071c4c`, `…88e31c4c`,
> `…ace71c4c`, `…917c1c4c`) — a deterministic fault. Registers at the fault:
>
> ```
> x24 = 0x00000000c0000005   (the guest STATUS_ACCESS_VIOLATION being dispatched)
> x30 == pc, x8 = 0x0000ffff91875000, sp = 0x0000fffd19dabfb0
> ```
>
> Disassembly of the crash path:
>
> ```
> 41c3c:  bl   virtual_handle_emulated_code_write    <- static; not in upstream wine
> 41c40:  cbnz w0, 41f28                             ; "handled?" -> branch away
> 41c44:  ldr  x22, [x19, #432]
> 41c48:  bl   NtCurrentTeb
> 41c4c:  ldr  x8, [x0, #936]                        <- fault: x0 (TEB) unusable
> ```
>
> **Ask (with the source):** `dlls/ntdll/unix/signal_arm64.c:1182` calls
> `virtual_handle_emulated_code_write()` (`dlls/ntdll/unix/virtual.c:5258`) and,
> when it declines, continues into `handle_syscall_fault()`/`setup_exception()`,
> which use `NtCurrentTeb()` - and on this crash the core shows `x0 = 0` (NULL
> TEB) at the dereference, with `x18 = 0x711` (a *guest* value) in the platform
> register. Can that path run on an emulated (FEX/arm64ec) thread context where
> the TEB register no longer holds a TEB, and should it fall back to the thread
> data / pass the exception through instead? Separately,
> `virtual_handle_emulated_code_write()` takes `virtual_mutex` inside a signal
> handler, which is unsafe if the interrupted thread holds it.
>
> **Attachments:** `artifacts/eden-fex-debug/wine-crash-evidence.txt` (the five
> `coredumpctl info` summaries + the core mapping), `tools/core-dump-map.py`,
> and a `FEX_TRACE_SMC=1` capture showing the triggering guest exception.

### 15.5 The exact defect (source level)

The patched tree is still on the device (`~/armada-build/tmp/proton-build/src-wine`),
so both halves of Armada's change can be read:

```c
/* dlls/ntdll/unix/virtual.c:5258  (new function, arm64ec-only) */
BOOL virtual_handle_emulated_code_write( void *addr )
{
    if (!is_arm64ec()) return FALSE;
    mutex_lock( &virtual_mutex );   /* comment claims this is safe in a signal handler */
    if ((view = find_view( page, host_page_size )) && …)
    { … set_page_vprot_bits( page, host_page_size, VPROT_WRITE, 0 );
      ret = !mprotect_range( page, host_page_size, 0, 0 ); }
    mutex_unlock( &virtual_mutex );
    if (ret) queue_emulated_code_write( page, host_page_size );
    return ret;
}

/* dlls/ntdll/unix/signal_arm64.c:1182  (call site, inside segv_handler) */
    if (rec.ExceptionCode == STATUS_ACCESS_VIOLATION &&
        rec.ExceptionInformation[0] == EXCEPTION_WRITE_FAULT &&
        is_inside_syscall( SP_sig(context) ) &&
        virtual_handle_emulated_code_write( siginfo->si_addr ))
        return;
    if (handle_syscall_fault( context, &rec )) return;   /* <-- crash is in here */
    setup_exception( context, &rec );
```

which is exactly the disassembly already quoted: `bl virtual_handle_emulated_code_write`
→ `cbnz w0, …` (taken only when it *handled* the write) → fall through to the
`handle_syscall_fault`/`setup_exception` path → `bl NtCurrentTeb` → fault.

Re-reading the real registers out of the core (`coredumpctl dump` + a
registers-only variant of the mapper):

```
x0 = 0x0            <-- what NtCurrentTeb() returned inside the signal handler
x18 = 0x711         <-- the ARM64 platform/TEB register holding a *guest* value
x8 = 0xffff91875000, x19..x21 = stack-ish pointers, sp = 0xfffd19dabfb0
pc = 0xffff917c1c4c  (ldr x8, [x0, #936])   pstate = 0x80001000
```

So the handler dereferenced a **NULL TEB** (`ldr x8, [x0,#936]` with `x0 == 0`).
`x18 = 0x711` is the guest's (FEX-emulated x86-64) value, i.e. the handler ran in a
context where the register wine uses for the TEB no longer holds one — the classic
arm64ec/FEX hazard. Nothing in the *guest* is at fault: wine's own exception
dispatch is what dies, which is why the JVM never sees an exit path.

Two things for upstream to review:

1. `segv_handler`'s new branch runs `NtCurrentTeb()` on the *decline* path — i.e.
   the handler continues into `handle_syscall_fault()`/`setup_exception()` with
   whatever the emulated context left in the TEB register. A guard that falls back
   to the thread data (or passes the exception through) when the TEB is unusable
   would turn a hard kill into a diagnosable path.
2. `virtual_handle_emulated_code_write()` takes `virtual_mutex` **inside a signal
   handler**; if the interrupted (or another) thread already holds it, that is
   deadlock/undefined behaviour even on the success path.

## 16. Candidate fix, built and tested: wine must not die inside its own handler (2026-12-15)

The guard lives in `tools/wine-segv-teb-guard.py` (applies to
`dlls/ntdll/unix/signal_arm64.c`), is built/installed by
`tools/wine-patch-build.sh` (wine's unix ntdll only, ~3 min in the SDK container)
and was tested on the device:

```c
static void segv_handler( int signal, siginfo_t *siginfo, void *sigcontext )
{
    EXCEPTION_RECORD rec = { 0 };
    ucontext_t *context = sigcontext;
    /* A fault on a thread without a TEB cannot be turned into a Windows
     * exception: the dispatch below dereferences NtCurrentTeb() unconditionally,
     * and with a NULL TEB that is an instant double fault inside this handler. */
    if (!NtCurrentTeb())
    {
        static const char no_teb[] = "wine: page fault on a thread without a TEB\\n";
        struct sigaction default_action;

        write( 2, no_teb, sizeof(no_teb) - 1 );   /* ERR_() needs the TEB too */
        memset( &default_action, 0, sizeof(default_action) );
        default_action.sa_handler = SIG_DFL;
        sigaction( signal, &default_action, NULL );
        raise( signal );
        return;
    }
    DWORD64 esr = get_fault_esr( context );
```

What the test runs proved (two iterations, each with one in-game co-op action):

1. **Iteration 1** used `ERR_(seh)(...)` for the message. The guard *fired*
   (the core moved off the old double-fault site) but the process then died in
   `ntdll.so+0x113a0` = **`__wine_dbg_header`**, i.e. **wine's own logging needs
   the TEB as well** - which is exactly why this failure had never produced a
   single log line. Fixed by using a raw `write(2, ...)`.
2. **Iteration 2** (installed ntdll.so `2df6fb07dc9f`) works as intended:

   ```
   212014:wine: page fault on a thread without a TEB
   D 1D0 Handled self-modifying code: pc: 7FE9E4243CFC fault: C7B3888
   D 1D0 Exception: Code: C0000005 Address: 7FE9E3A10D08
   D 1D0 Handled self-modifying code: pc: 7FE9E3A10D08 fault: C7B4000
   wine: page fault on a thread without a TEB
   ```

   and the new core names the *real* fault instead of the handler:
   `PID 633569 (java.exe)`, thread 633722, `#0 = 0xfffd11c7ae6c`, which maps to a
   39 MB anonymous/temp-named executable mapping - **FEX's translated-code
   (JIT/code cache) region** (`+0x53ae6c`).

**Verdict: the patch is a real, tested improvement but not a cure.** The game
still dies, because the underlying event is a page fault on a thread wine has no
TEB for: wine cannot dispatch a Windows exception to it at all. What changed is
that the failure is now visible (one log line + a coredump at the true fault)
instead of an unexplained process kill.

Two possible cures, in order of cost:

* **Route the fault to the emulator.** The faulting pc is inside FEX's code
  region; run with `FEX_TRACE_SMC=1` so the instrumented FEX logs
  `Passing through exception fault: <addr> host_pc: <pc> guest_rip: <rip>` right
  before the guard message. If the fault is one FEX itself would handle (e.g. a
  JVM safepoint poll or an SMC write on a thread FEX owns), wine must not
  preempt it - the handler should chain to the next disposition rather than
  re-raise.
* **Give the thread a TEB.** Make wine lazily initialise thread data (and the
  arm64ec TEB) for a faulting thread that has none, so the normal SEH delivery
  works. Bigger and riskier, but it is the only way faults from
  emulator-owned threads become ordinary Windows exceptions.

Revert at any time: `python3 tools/wine-segv-teb-guard.py --revert`, drop the
stamps, rebuild with `tools/wine-patch-build.sh`, or simply restore
`~/armada-build/wine-prev/ntdll.so` over the installed one.

### 16.1 The fault is in Mesa, and `GALLIUM_THREAD=0` converts the crash into a stall (2026-12-15)

Two things happened after the guard made the failure diagnosable:

1. **The fault pc is inside `libgallium-26.3.1.so`, not in FEX-translated code.** The
   live map settles it: `fffd55740000-fffd57c87000 r-xp … /run/host/usr/lib64/libgallium-26.3.1.so`
   - the same `0x2547000` mapping (base + `0x53ae6c`) our core reports every run.
   (My earlier "FEX JIT" reading came from mangled file names in the core's `NT_FILE`
   notes; `map_files` in `/proc` gives the real path.) The disassembly at
   `libgallium+0x53ae6c`:

   ```
   53ae60:  ldr  x1, [x22, #8]     ; table base pointer from a struct
   53ae64:  umull x0, w19, w26     ; index * stride
   53ae68:  add  x20, x1, x0       ; element pointer
   53ae6c:  ldrb w2, [x20, #4]     ; <-- FAULT: flag byte at element+4
   ```

   with `flock`, `fwrite`, `fflush`, `fileno`, `syscall`, `strcmp`, `__stack_chk_fail`
   in the same function: a **cache-database table walk**, whose base pointer is
   null/invalid - which is why the fault address is small and *varies* per run
   (`0x13c`, `0xdc`, `0x25c`).
2. **The faulting thread is Mesa's own worker.** The guard's tid lookup names it
   `java.exe:gdrv0`; the guest side contains no `gdrv` string at all, while
   `/usr/lib64/libgallium-26.3.1.so` has `gdrv` next to `GALLIUM_THREAD` - i.e.
   **Mesa's threaded-context worker**, a *host* pthread, which is exactly why it has
   no wine TEB and why route 2 (give the thread a TEB) is inapplicable (see 15.4).

**Experiments (one in-game co-op action each):**

| experiment | result |
| --- | --- |
| clear all caches (505 MB: `fex-emu`, `mesa_shader_cache`, `vkd3d-*`) | still crashes, same pc, `addr=0x25c` |
| `GALLIUM_THREAD=0 mesa_glthread=false` | **no crash for 9.7 min** (vs ~40 s), no `gdrv0` thread - but the game then *stalls*: render thread parked in a blocking GL call, `game_cpu_cores=0.08`, GPU clock 160 MHz (minimum), RSS 2.76 GB. A crash traded for a hang. |

So Mesa's threaded context is *required* for the crash and disabling it is only a
diagnostic, not a workaround. Next (experiment 3, staged as
`~/eden-diag/start-dut-cacheoff.sh`): threading **on** with
`MESA_SHADER_CACHE_DISABLE=true`, to see whether the cache-DB path alone is the
trigger while keeping the fast submission path.

**Symbolising it:** the exact source is available
(`~/armada-src/packages/mesa/BASE.env`: `SRPM=mesa-26.3.1-1.fc46`,
`SOURCE_URL=https://archive.mesa3d.org/mesa-26.3.1.tar.xz`) and so is the build
recipe (`packages/mesa/build.sh` + `build-local.sh`, builder image
`registry.fedoraproject.org/fedora@sha256:0c607236…`, ccache, and
`ARMADA_MARCH="-march=armv8.2-a+fp16+dotprod+i8mm -mtune=cortex-a78"`). Fedora's
published debuginfo for 26.3.1 does **not** match the device binary (Armada's own
march/tuning: `.text` differs at the fault offset, sizes 41,223,776 vs
41,355,424), so symbols need a build with that recipe (or Armada shipping
debuginfo, which their packaging does not do). Device lib BuildID:
`4ccb520c0e9d991774132f23ee55772e7e25effd`.

### 16.2 Named: the crash is inside Mesa's `hash_table_search()` (2026-12-15)

**How it was named without a matching build.** The 16 bytes at the fault site are
unique in *both* the device binary and Fedora's same-version build:

```
ldr x1,[x22,#8] ; umull x0,w19,w26 ; add x20,x1,x0 ; ldrb w2,[x20,#4]
device  libgallium+0x53ae60 (faulting insn at +0x53ae6c)
fedora  libgallium+0x5426e0

$ addr2line -f -C -e libgallium.debug 0x5426e0
hash_table_search
/usr/src/debug/mesa-26.3.1-1.fc46.aarch64/.../src/util/hash_table.c:385
```

(The instruction pattern carries no build-dependent branch immediates, so it
survives the differing build flags where a return-address/`bl` pattern does not.)

**The code** (`src/util/hash_table.c:376-400`, identical in Mesa *main*):

```c
static struct hash_entry *
hash_table_search(const struct hash_table *ht, uint32_t hash, const void *key)
{
   uint32_t size = ht->size;
   uint32_t start_hash_address = util_fast_urem32(hash, size, ht->size_magic);
   ...
      struct hash_entry *entry = ht->table + hash_address;
      if (!entry->present && !entry->deleted)   /* <-- our fault: entry->present */
```

Every register in the core matches this function (`ht->table` loaded from the
struct at +8, per-entry `hash` at +0, `present` at +4, and
`ht->key_equals_function` called through the struct at +24) - and the fault address
is `hash_address * entry_size + 4`, which is exactly why it was small and varied
(`0x13c`, `0xdc`, `0x25c`, `0x31c`).

**What it means.** `hash_table_search()` dereferences `ht->table` with no guard
for the empty/uninitialised state, and the crash pattern (small *varying* address,
`size` apparently non-zero so `table` should have been set) points at a **stale or
uninitialised `ht`**: a hash table that has never been inserted into, or one whose
owning object was freed / is mid-(re)creation while the threaded-context worker
uses it. Mesa *main* has the same unguarded code, i.e. this is live upstream, not
a regression fixed later.

**Experiments (one in-game co-op action each, all at the same pc):**

| env | result |
| --- | --- |
| default (`GALLIUM_THREAD` on, `gdrv0` worker present) | SIGSEGV in `hash_table_search` |
| caches cleared (505 MB) | same |
| `MESA_SHADER_CACHE_DISABLE=true` (threading on) | same ⇒ the shader cache is incidental |
| `GALLIUM_THREAD=0 mesa_glthread=false` | **no crash** (>9 min) but the game then stalls (GPU at min clock, 0.08 cores) ⇒ diagnostic only |

**Candidate fixes**

1. *One-liner, upstreamable, defensive:*
   ```c
   static struct hash_entry *
   hash_table_search(const struct hash_table *ht, uint32_t hash, const void *key)
   {
      if (unlikely(!ht->table))   /* empty/uninitialised (or raced) table */
         return NULL;
      uint32_t size = ht->size;
   ```
   This turns the crash into a not-found result. It does not explain *why* the
table is unusable, so it should be paired with (2).
2. *The real fix:* find the caller that passes an uninitialised/stale table from
the threaded-context path. That needs the caller's return address resolved - i.e.
a **symbolised** libgallium (the device build's `BuildID 4ccb520c…` has no
published debuginfo; Fedora's debuginfo does not match Armada's ARMADA_MARCH build).

**Testing a fix** needs a Mesa built from the same source with the patch and
overridden per-process: the consumers link a versioned soname
(`libgallium-26.3.1.so`), so a locally built library must have its `SONAME` set to
match and be placed first on `LD_LIBRARY_PATH` (build recipe:
`~/armada-src/packages/mesa/` + `build-local.sh`; builder
`registry.fedoraproject.org/fedora@sha256:0c607236…`).

## 17. Root cause (option 3): Freedreno uses a *destroyed submit's* bo-table from the threaded-context worker (2026-12-15)

The guard build was built, injected and tested (the JVM mapped
`~/mesa-fix/libgallium-26.3.1.so` and *only* that copy), but the crash persisted -
because the guard had been inserted into the wrong function by a mis-anchored
patch, **and** because the argument itself is bad: from the core,

```
faulting thread registers:  x22 (ht) = 0xfffcf400cf60  (a heap pointer, not NULL)
                            x1 = [x22+8] = 0x0      => ht->table == NULL
                            pc = libgallium+0x64ac84 (inside hash_table_search)
                            lr = libgallium+0xA1BA94 (return address in the caller)
```

Symbolising `lr` against our **unstripped** build's `.symtab` (22 290 functions):

```
0x00a1ba00 size=0x25c  fd_ringbuffer_sp_attach_bo_nonobj   <== contains lr (+0x94)
  a1ba74: mov  x0, x2                              ; x0 = bo
  a1ba7c: bl   _mesa_hash_pointer
  a1ba8c: ldr  x0, [x19, #104]                     ; ht = ring->submit->bo_table
  a1ba90: bl   _mesa_hash_table_search_pre_hashed   ; tail-calls hash_table_search -> fault
  a1ba94: <-- lr
```

Which maps to this source (`src/freedreno/drm/freedreno_ringbuffer_sp.c`):

```c
static uint32_t check_append_bo(struct fd_submit_sp *submit, struct fd_bo *bo, bool check)
{
   /* NOTE: it is legal to use the same bo on different threads for
    * different submits.  But it is not legal to use the same submit
    * from different threads. */
   uint32_t idx = READ_ONCE(bo->idx);
   if (unlikely((idx >= submit->nr_bos) || (submit->bos[idx] != bo))) {
      entry = _mesa_hash_table_search_pre_hashed(submit->bo_table, hash, bo);  /* <-- crash */

fd_ringbuffer_sp_attach_bo_nonobj(struct fd_ringbuffer *ring, struct fd_bo *bo)
{
   struct fd_submit_sp *fd_submit = to_fd_submit_sp(fd_ring->u.submit);
   fd_submit_append_bo(fd_submit, bo);
}
```

**So:** `submit->bo_table` (created in `fd_submit_sp_new`, destroyed in
`fd_submit_sp_destroy`) is used while/after that submit is being torn down, and the
second thread touching it is Mesa's own **threaded-context worker** (`gdrv0`) -
precisely the case Freedreno's comment declares illegal. That also explains every
earlier observation: `GALLIUM_THREAD=0` (no worker) never crashes but stalls; the
co-op action is what makes the main thread flush/destroy submits while the worker
touches them; and the faulting addresses were small and variable because the table
struct is freed/reused.

**Upstream status:** Mesa *main* keeps the same helper (and the same comment), but
has grown **flush serialisation** that 26.3.1 lacks:
`flush_mtx`/`flush_cnd` with `fd_submit_sp_flush_execute()` ("In the pipe->flush()
path, we don't have a util_queue_fence we can wait on") plus `fence_lock` - i.e.
the submit-vs-flush lifetime is exactly where upstream has been working. So the
cheapest path to a real fix is to test a newer Mesa (see below); Armada's
`armada-turnip` package already tracks Mesa *main*, while the GL stack comes from
the `mesa` package (26.3.1).

**Recommended next step:** build the freedreno/SWR parts (or just `libgallium`) from
Mesa **main** with the same recipe (`tools/mesa-fix-build.sh`, swapping
`SOURCE_URL`), drop it in `~/mesa-fix` and repeat the one-click test - if main
fixes it, the report becomes "please backport the flush serialisation", otherwise
the report to Mesa/freedreno carries the evidence above.

**Two separate defects are now on record:**
1. Freedreno submit bo-table lifetime vs. the threaded context (this section).
2. Wine's `segv_handler` double-faulting on a thread without a TEB (section 15) -
   our guard (`tools/wine-segv-teb-guard.py`) turns that into a log line plus a
   core at the true fault, which is what made this analysis possible.

### 17.1 A/B against Mesa *main*: reproduced identically (2026-12-15)

Built Mesa **main** today (`libgallium-27.0.0-devel.so`, freedreno-only, aarch64) with
`tools/mesa-main-build.sh`, installed the whole GL stack (frontend `libGL.so.1.2.0` +
megadriver) into `~/mesa-fix`, verified from `/proc/<pid>/maps` that both were the
ones in use, and repeated the one-click test. It crashed **identically**:

```
26.3.1  pc = hash_table_search+0x84  <- fd_ringbuffer_sp_attach_bo_nonobj+0x94
main    pc = hash_table_search+0x84  <- fd_ringbuffer_sp_attach_bo_nonobj+0x94
both    x1 = [ht+8] = 0 and the same fd_bo hash (0x39b0ad12073615b) as the key
```

So main's newer flush serialisation (`flush_mtx`/`flush_cnd`,
`fd_submit_sp_flush_execute`, `fence_lock`) does **not** fix this: submit lifetime vs.
the threaded-context worker is still open upstream, and the same run confirms the
`if (!ht->table)` guard idea is not a fix (the argument itself is unusable).

Two other things this A/B settled: a freedreno-only rebuild is enough (no LLVM, no
Vulkan) and the version-mismatch worry was unfounded *provided the frontend and
megadriver come from the same build* (LD_LIBRARY_PATH order supplies both).

Artifacts on the device: `~/mesa-fix/` (both libraries; the last test used main's
`libGL` + megadriver), `~/mesa-build/` (both source trees + objects, incremental
rebuilds ~1 min). Bug drafts: `doc/bug-reports/`.

### 17.2 Proof by diagnostic builds: it is a use-after-free of the submit (2026-12-15)

Three env-gated diagnostic patches in the 26.3.1 tree (leaks, on purpose; each used
only to answer "is this state still in use?"), each tested with one in-game action:

```c
/* src/freedreno/drm/freedreno_ringbuffer_sp.c — fd_submit_sp_destroy() */
   if (getenv("FD_KEEP_BO_TABLE")) {
      /* leak on purpose */
   } else {
      _mesa_hash_table_destroy(fd_submit->bo_table, NULL);
      _mesa_hash_table_destroy(fd_submit->suballoc_bo_table, NULL);
   }

/* src/gallium/drivers/freedreno/freedreno_batch.c:208 */
   if (!getenv("FD_KEEP_SUBMIT"))
      fd_submit_del(batch->submit);

/* src/util/hash_table.c — hash_table_search(), placed before any deref of ht */
   if (!ht->table)
      return NULL;
```

| build (installed into `~/mesa-fix/`) | result |
| --- | --- |
| 26.3.1 as shipped | SIGSEGV `hash_table_search+0x84` ← `fd_ringbuffer_sp_attach_bo_nonobj+0x94` |
| Mesa main (27.0.0-devel) | identical (same two functions, same `fd_bo` hash) |
| correctly-placed `hash_table_search` guard, diagnostics off | crashes **earlier** (the guard reads a freed `ht`) |
| `FD_KEEP_BO_TABLE=1` | **reaches real gameplay** (a couple of seconds) then dies |
| `FD_KEEP_BO_TABLE=1 FD_KEEP_SUBMIT=1` | **plays properly, no crash at all** |

So the batch teardown (`freedreno_batch.c:208 fd_submit_del`) frees the submit and
its two hash tables while the threaded-context worker still has queued driver calls
that emit relocations through that batch's rings; keeping them alive removes every
crash. **The fix is a deferral/fence of the submit teardown relative to the tc
worker** (proposal in `doc/bug-reports/mesa-freedreno-submit-bo-table-uaf.md`).

Note the guard result is worth keeping in the record: it shows the *first* deref of
`ht` is already on freed memory, so no guard inside `hash_table_search()` can help -
the earlier §16.2 idea was a dead end (its mis-anchoring in the tree is also why the
first guard test looked like a plain negative).

State on the device: `~/mesa-fix/libgallium-26.3.1.so` = the 26.3.1 build with all
three diagnostics compiled in (both env gates verified by `grep -a`), the game runs
crash-free with `FD_KEEP_BO_TABLE=1 FD_KEEP_SUBMIT=1`; `~/mesa-build/` holds the
26.3.1 and main trees, so a real fix can be coded and A/B'd in minutes.

### 17.3 Fix option 1 (defer/fence) vs option 2 (submit refcount): the two compared

Read out of the tree at `/tmp/msrc/mesa-26.3.1` (26.3.1) before choosing:

| | **1. defer/fence the teardown** | **2. refcount the submit for its rings** |
| --- | --- | --- |
| what it changes | *when* the batch/submit is freed relative to the tc worker | *who* keeps the submit alive (rings hold a ref) |
| cures this crash? | **yes** | **no** (see below) |
| covers | rings, submit, BO arrays, slab pool, tables | only the submit struct + its tables |
| size | ~20-40 lines across `freedreno_batch.c` / `drm/` | ~5 lines in `src/freedreno/drm/` |
| new tc API | none - public `tc_unflushed_batch_token` + `threaded_context_flush()` already exist and are used by `freedreno_fence.c:48` | none |
| risk | touches a hot ownership path; app-thread teardown may block on the *worker* queue (CPU-side, not the GPU fence); needs care with `screen->lock`/`_locked()` and the deferred-submit list | cycle: `fd_submit->suballoc_ring` refs its own submit (`freedreno_ringbuffer_sp.c:151`) so that ring must be carved out; refcount is atomic already (`fd_submit_ref`/`fd_submit_del`) |
| upstream fit | the shape a Mesa reviewer is likely to want (matches tc's deferred-destroy model) | useful hardening; would likely be asked to come *with* option 1 |

**Why 2 alone cannot work** (the part that is easy to miss): the batch frees its own
rings *before* the submit (`freedreno_batch.c:188-206` then `:208`), and
`fd_ringbuffer_sp_attach_bo_nonobj()` asserts the ring is non-object - non-object
rings are only ever created from a submit (`fd_submit_sp_new_ringbuffer()`), so the
ring the worker is walking is freed in the same teardown. Refcounting the submit
from its rings would drop that ref in the very same `fd_ringbuffer_del()` calls, so
the submit still dies at the same instant; the stale read of `ring->u.submit` (freed
slab memory) then still reads a dead submit. Only *deferring* the teardown makes
both the ring memory and the submit live while the worker finishes - which is
exactly the state our leaked-submit diagnostic created (and why it ran clean).

**Chosen path:** implement option 1 (token per batch/submit + `threaded_context_flush()`
before freeing, everything still outstanding released at context destroy where tc has
already drained), and carry option 2 only if the reviewer asks for the invariant to
be enforced; keep the env-gated leak as the A/B control. The `tools/mesa-fix-build.sh`
incremental loop (~1-2 min) plus the one-click in-game trigger is the test harness:
crash -> fix -> crash-free *and* stable RSS (the leak control must grow RSS, the real
fix must not).

### 17.4 Fix-1 attempts on the device: what was rejected and what is still missing (2026-12-15)

**Attempt A - drain via the frontend flush at teardown (rejected).**
`fd_batch_tc_barrier()` called `tc->base.flush(&tc->base, NULL, 0)` (a non-async flush,
which makes threaded_context `tc_sync()` the queue and then runs the driver flush
inline) from the unlocked window in `__fd_batch_destroy_locked()`. Result on device:
immediate GLFW/GL "failed to clear current context" + early crash. Cause: the
batch-teardown path is re-entrant with batch maintenance (`fd_context_flush()` itself
drops a batch reference via `fd_batch_reference(&batch, NULL)`), so calling the
frontend flush from there runs driver work at an arbitrary point. Dead end - the
frontend flush is not a legal drain primitive here.

**Attempt B - defer `cleanup_submit()` to the next driver flush (built, tested, not
sufficient).** `tools/mesa-fix-teardown-defer.py` splits `__fd_batch_destroy_locked()`
into a locked prelude plus `__fd_batch_destroy_tail()` (rings + subpasses + submit +
free), and when the context is threaded queues the batch on `ctx->deferred_batches`
(mutex-protected, new `struct fd_batch::deferred_node`). The queue drains at the top of
`fd_context_flush()`, which is safe by construction: on the tc worker all earlier
recorded calls have already executed, and in the synchronous path `tc_sync()` has just
executed every recorded call (queued *and* unflushed). Build was clean and installed
(`libgallium-26.3.1.so` 24,665,232 B / 14:45), diagnostics off - **the game still
crashes exactly like the stock driver at the co-op action.**

**Why B is not enough (the remaining gap).** Deferring the *batch's* teardown only
postpones the explicit `fd_ringbuffer_del()`/`fd_submit_del()` calls. The submit is
reference-counted, and `fd_submit_sp_destroy()` - which frees the submit's ring slab
pool and **both BO hash tables** - runs on *any* last-unref, not only from
`cleanup_submit()`. So while the worker is still emitting relocations the submit can
still be destroyed by another ref drop, which also recycles the ring objects out from
under it. That matches the earlier diagnostics: leaking `bo_table` alone still crashed;
leaking the *submit* (i.e. preventing every free of it, not just the batch's) removed
every crash.

**Conclusion: the fix is deferral plus submit lifetime coverage.**
1. keep the deferred `cleanup_submit()` (Attempt B's shape: frees at the next driver
   flush - a point where no recorded call can still reference the batch), and
2. give the *rings* a reference on their submit, taken in
   `fd_submit_sp_new_ringbuffer()` and dropped in `fd_ringbuffer_sp_destroy()`, so a
   live ring pins the submit (and therefore its tables and ring pool). Carve out
   `FD_RINGBUFFER_STREAMING` (the submit's own suballoc ring already refs back through
   `fd_submit->suballoc_ring`, which `fd_submit_suballoc_ring_bo()` sets from an
   `fd_ringbuffer_ref()` - otherwise the pair is a reference cycle and the submit is
   never freed).
Fix 2 alone is not a cure (the ring is freed in the same teardown), and Fix 1 alone is
not a cure either (tested above) - together they cover both orderings.

Device state: `~/mesa-build/mesa-26.3.1` has Attempt B applied (with by-hand placement
fixes: the helper must precede the function's `void`, `struct fd_batch::deferred_node`
must exist, and `__fd_batch_destroy_tail()` needs a forward declaration - the repo
script still needs those three fixes) and builds clean; the env-gated leak diagnostics
are still compiled in, so `FD_KEEP_BO_TABLE=1 FD_KEEP_SUBMIT=1` (what the game is
running with now) remains the playable control.

### 17.5 RESOLVED on device: fix 1 + fix 2 together (2026-12-15)

The crash is fixed by the *combination*:

* **fix 1** (`tools/mesa-fix-teardown-defer.py`) - the batch's `cleanup_submit()` (rings,
  subpasses, submit, free) is queued on `ctx->deferred_batches` and released at the top
  of the next driver flush, so the frees happen after every recorded call that could
  still reference the batch (worker order, or `tc_sync()` in the synchronous path);
* **fix 2** (`tools/mesa-fix-submit-pin.py`) - every ringbuffer pins its submit
  (`fd_submit_ref()` in `fd_submit_sp_new_ringbuffer()`, dropped in
  `fd_ringbuffer_sp_destroy()`), so **no** last-unref path (`fd_submit_sp_destroy()`
  frees both BO hash tables *and* recycles the ring slab pool) can destroy the submit
  while a ring the worker walks is alive.  The submit's own `primary` and
  `suballoc_ring` are unpinned just before it releases them, which breaks the
  reference cycle without weakening the guarantee.

Device validation: build 14:52 (drm objects provably recompiled - `freedreno_ringbuffer_sp.c.o`
and `freedreno_ringbuffer.c.o`), `libgallium-26.3.1.so` installed, diagnostics **off**
(`FD_KEEP_BO_TABLE`/`FD_KEEP_SUBMIT` unset), game launched, co-op action triggered:
**no crash, gameplay continues**; `coredumpctl` still shows the 14:46 Attempt-B crash as
its newest entry (no new core), and the game processes are alive.

For the upstream patch: fold both scripts into one commit, drop the env-gated
`FD_KEEP_*` diagnostics (keep them as the A/B control described in the bug report), and
note in the message that leaking the submit+tables removes the crash while each
mechanism alone is insufficient.
