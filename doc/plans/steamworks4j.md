# ARM64 `libsteamworks4j.so`: built and validated

Status: **implemented** (2026-12-12). The real depot now initialises Steamworks
natively on the Steam Frame: `SteamAPI_Init()` loads the ARM64
`steamclient.so`, the client authenticates, Workshop items and mods load, and
the game runs its menu on the ARM64 JVM with no FEX.

Two libraries are involved, and only one is Valve's:

| Library | Origin | How we get an ARM64 copy |
| --- | --- | --- |
| `libsteam_api.so` | Valve, Steamworks SDK | official `linuxarm64` payload since SDK 1.63; fetched (build input only) |
| `libsteamworks4j.so` | `code-disaster/steamworks4j` (MIT JNI wrapper) | **we build it** from the pinned upstream + FAIR compatibility code |

## 1. Pinned dependency

`vendor/steamworks4j` is a git submodule at upstream tag **1.10.0**
(commit `84790ac`), the base the depot's private `1.10.2-FAIR` build derives
from. Upstream master also has an ARM64 build script (`0161e4a`), but we compile
directly so the exact native source is pinned and reproducible.

The FAIR jar differs from upstream 1.10.0 in two ways (verified with `javap`
on both jars):

* **18 extra natives** — `SteamNetworkingMessages*`, Steam Input action-set
  layers, `SteamUserStats.getAchievementAndUnlockTime`, the gamepad text-input
  trio, `SteamApps.createCallback`, `SteamNetworkingUtils` callback/debug hook.
  Necesse references the networking and Steam Input classes.
* **two changed natives** — `SteamUGC.getNumSubscribedItems()` and
  `getSubscribedItems(long[], int)` have no `includeLocallyDisabled` argument
  (upstream 1.10.0 added one). The build patches upstream's Java sources before
  generating C so the JNI signatures match the depot's Java.

## 2. Build pipeline (`steamworks4j-build/build.sh`)

1. `fetch-sdk.sh` downloads the Steamworks SDK **1.64 `linuxarm64`** payload
   from the public CI mirror (`julianxhokaxhiu/SteamworksSDKCI`); the resulting
   `libsteam_api.so` SHA-256 is `179bfb24…`, exactly the build ID recorded in
   `doc/plans/recon/steamworks-sdk-linuxarm64.txt`. Only build inputs are
   downloaded; Valve's binaries are never committed.
2. The upstream sources are copied to `artifacts/steamworks4j-build/src` and
   the SteamUGC signatures are patched.
3. Upstream generates its interface natives with libgdx **jnigen**
   (`gdx-jnigen 2.3.1` + `javaparser-core 3.14.14`, fetched from Maven Central).
4. `steamworks4j-build/fair-compat.cpp` adds the 18 FAIR-only functions:
   * **implemented**: achievement unlock times, gamepad text input
     (`ShowGamepadTextInput`, `GetEnteredGamepadTextLength/Input`), Steam Input
     action-set layers (`ActivateActionSetLayer`, …);
   * **safe no-ops**: `SteamNetworkingMessages` (multiplayer P2P), the SteamApps
     callback, the SteamNetworkingUtils debug callback.
5. Everything is cross-compiled with `aarch64-linux-gnu-g++` against SDK 1.64,
   linked with `-lsteam_api -Wl,-rpath,'$ORIGIN'`, and the export set is
   compared with `steam-stub/symbols.txt` (the 369 FAIR `Java_*` names): the
   build fails unless all 369 are present.

Output: `swapper/native-overrides/steamworks4j/1.10.2/aarch64/`
(`libsteamworks4j.so` + the SDK's `libsteam_api.so`), git-ignored.

## 3. Staging and discovery

`nativizer` stages the pair exactly like `NATIVIZER_STEAMWORKS_LIB`: into the
LWJGL extraction directory and the staged native-override directory that is put
on `org.lwjgl.librarypath`/`java.library.path`. Resolution order in a swap:

1. `NATIVIZER_STEAMWORKS_LIB=<dir>` (explicit),
2. `--steam-stub` (the fake JNI in `steam-stub/`),
3. an installed pair matching the fingerprint's `steamworks4j` version:
   `~/.local/share/nativizer/native-overrides/steamworks4j/<version>/<arch>`
   (`bin/install-native-overrides.sh` publishes it), or the repo build output.

Facts in `last-run.log`: `steamworks_lib`, `steamworks_lib_kind=explicit|override`,
`steam_stub`, `steamworks_shadowed`.

## 4. Validation (Steam Frame, 2026-12-12)

```bash
steamworks4j-build/build.sh        # 369/369 exports, aarch64
GAME_DISPLAY=:1 GAME_XDG_RUNTIME_DIR=/run/user/1000 just target-game 1169040 60
```

* `steamworks_lib_kind=override`, `decision=swap`.
* `[S_API] SteamAPI_Init(): Loaded '…/Steam/linuxarm64/steamclient.so' OK.`
* client authenticated, **2 subscribed Workshop items**, both mods loaded, menu
  reached — all on the ARM64 Temurin JVM (no FEX).
* measured 1.18 cores, 2.49 GB RSS (50 s); earlier stub runs: 1.14 cores,
  2.10 GB, 11.5 W.

## 5. Known gaps and caveats

* **Multiplayer over Steam P2P does not work yet**: `SteamNetworkingMessages`
  is a no-op in `fair-compat.cpp`. Single-player, achievements, stats and
  Workshop are real.
* The SteamApps app-change callback and the networking debug hook are no-ops.
* The game refuses to start when it finds a recent `hs_err_pid*.log` next to
  `Necesse.jar` (a modal dialog). Test runs killed by `timeout` can leave one;
  delete those game-written logs before the next run.
* A SIGTERM stop can log a harmless `NullPointerException` from the menu tick
  thread while the game tears down; results are already written.
