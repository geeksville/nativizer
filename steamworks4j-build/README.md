# steamworks4j-build — ARM64 `libsteamworks4j.so`

Builds the JNI wrapper the depot's Java expects (`steamworks4j-1.10.2-FAIR`),
so `nativizer` can run Necesse with **real** Steamworks on ARM64.

* `vendor/steamworks4j` — pinned upstream submodule (tag 1.10.0).
* `fetch-sdk.sh` — downloads the Steamworks SDK 1.64 `linuxarm64` payload
  (build input only; never committed).
* `build.sh` — copies upstream, patches the two FAIR SteamUGC signatures,
  generates the natives with libgdx jnigen, links `fair-compat.cpp` (the 18
  FAIR-only functions), and verifies all 369 `Java_*` exports.
* `fair-compat.cpp` — implemented: achievement unlock times, gamepad text
  input, Steam Input action-set layers. Safe no-ops: SteamNetworkingMessages
  (multiplayer), SteamApps callback, networking debug hook.

## Build

```bash
git submodule update --init vendor/steamworks4j
steamworks4j-build/build.sh          # or: just build-steamworks4j
```

Requires `aarch64-linux-gnu-g++`, a JDK (`javac`/`java`) and network access for
the SDK + jnigen jars on the first run. Output:

```text
swapper/native-overrides/steamworks4j/1.10.2/aarch64/
├── libsteamworks4j.so   # our build, 369 Java_* exports
└── libsteam_api.so      # Valve SDK 1.64 linuxarm64 (SHA-256 179bfb24…)
```

## Install

```bash
bin/install-native-overrides.sh      # copies native-overrides/ into ~/.local/share/nativizer/
```

`nativizer` then finds the pair automatically for a game whose fingerprint says
`steamworks4j=1.10.2-FAIR` (override `NATIVIZER_STEAMWORKS_LIB=<dir>` to point
somewhere else). The pair is staged into the LWJGL extraction dir and the
staged native-override dir that goes on `org.lwjgl.librarypath`.

## Limits

Multiplayer over Steam P2P is stubbed out; single-player, stats, achievements
and Workshop are real. See `doc/plans/steamworks4j.md` for the full picture and
the validation results on the Steam Frame.
