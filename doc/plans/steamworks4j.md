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

`steamworks4j-build/build.sh` shallow-clones upstream tag **1.10.0**
(commit `84790ac`) on demand into the git-ignored
`artifacts/steamworks4j-src/1.10.0/` and refuses to build if the tag no longer
resolves to that commit (override with `STEAMWORKS4J_COMMIT`). That tag is the
base the depot's private `1.10.2-FAIR` build derives from. Upstream master also
has an ARM64 build script (`0161e4a`), but we compile directly so the exact
native source is pinned and reproducible.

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
2. The pinned upstream tag is extracted (`git archive`) to
   `artifacts/steamworks4j-build/src` and the SteamUGC signatures are patched.
3. Upstream generates its interface natives with libgdx **jnigen**
   (`gdx-jnigen 2.3.1` + `javaparser-core 3.14.14`, fetched from Maven Central).
4. `steamworks4j-build/fair-compat.cpp` adds all 18 FAIR-only functions:
   achievement unlock times, the gamepad text-input trio, Steam Input
   action-set layers, the SteamApps callback (`DlcInstalled_t`), the
   SteamNetworkingUtils debug-output hook, and the full
   `SteamNetworkingMessages` surface (session/channel open+close, send, receive,
   release, plus the session-request/failed callbacks).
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

## 3a. Reverse engineering the Intel FAIR JNI

The FAIR build is private, so the missing functions were reconstructed from the
x86-64 `libsteamworks4j.so` shipped with the depot:

* the library is stripped but keeps its dynamic RTTI: `SteamAppsCallback`,
  `SteamNetworkingMessagesCallback` and `SteamNetworkingUtilsCallback` are
  visible, including their `CCallback<…>` members and callback IDs
  (`DlcInstalled_t`, `SteamNetworkingMessagesSessionRequest_t`/`Failed_t`);
* `r2 -A`/`objdump -d` on the exported `Java_*` entry points showed the exact
  calls: `SteamAPI_RegisterCallback`, `ISteamNetworkingMessages002` /
  `ISteamNetworkingUtils004` vtable slots, `SetDebugOutputFunction`, and the
  Java side (`FindClass("…/SteamNetworkingMessage")`,
  `GetMethodID("<init>", "(JLjava/nio/ByteBuffer;IIJ)V")`,
  `NewDirectByteBuffer`, `SetObjectArrayElement`, and the
  `(I)V`/`(J)V`/`(ILjava/lang/String;)V` callback signatures);
* the identity argument is a `SteamNetworkingIdentity` built from the raw
  SteamID64 (`type = k_ESteamNetworkingIdentityType_SteamID`, size 8); our code
  uses the official `Clear()`/`SetSteamID64()` helpers instead of the partial
  struct the Intel build writes;
* the Java `SteamNetworkingMessage` is constructed with
  `(messagePointer, direct ByteBuffer over m_pData/m_cbSize, size, m_nChannel,
  peerSteamID)` and `free()` calls `releaseMessage(messagePointer)`.

`tools/probes/NetworkingProbe.java` in the armada-tools repo exercises the result directly against a real
Steam client (see below), so the callbacks/hook/networking do not rely on the
game hitting those paths.

The reusable method is written up as a skill:
`.clinerules/skills/reverse-engineering/SKILL.md` in the `armada-tools` repo (workflow, JNIEnv call-table
indices, pitfalls, checklist, `scripts/disas.sh`).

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

Direct probe of the new natives on the Frame (`tools/probes/NetworkingProbe.java` in the armada-tools repo,
real Steam client, `SteamAppId=1169040`):

```text
init=true
steamID valid=true
app build=27112537 language=english
debug hook enabled / disabled          (SetDebugOutputFunction round-trip)
sendToSelf=OK                          (ISteamNetworkingMessages SendMessageToUser)
receiveMessagesOnChannel=1             (size=4 channel=0 data=4, then free())
closeSession=true  closeChannel=false  acceptSession=false
```

The `sendToSelf` loopback also showed Valve's networking layer logging
`Unlinking connection in state 1` when the probe closes a synthetic self
session — expected noise from a one-process loopback, not a failure.

## 5. Known gaps and caveats

* **Two-client multiplayer has not been exercised end to end yet.** The
  `SteamNetworkingMessages` implementation is validated by the one-process
  loopback probe above (send, receive, free, close, callbacks registered), but a
  real host/join session between two machines still needs a play test.
* The SteamApps callback is wired for `DlcInstalled_t` (the only method the
  FAIR adapter exposes); the networking debug hook is wired to
  `SetDebugOutputFunction`.
* Java-side API oddities found during the reconstruction: `sendMessageToUser`
  passes `buffer.position()` as the offset, and the `int` in
  `getEnteredGamepadTextInput(int)` is used as the buffer capacity.
* The game refuses to start when it finds a recent `hs_err_pid*.log` next to
  `Necesse.jar` (a modal dialog). Test runs killed by `timeout` can leave one;
  delete those game-written logs before the next run.
* A SIGTERM stop can log a harmless `NullPointerException` from the menu tick
  thread while the game tears down; results are already written.
