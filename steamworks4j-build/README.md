# steamworks4j-build — ARM64 `libsteamworks4j.so`

Builds the JNI wrapper the depot's Java expects (`steamworks4j-1.10.2-FAIR`),
so `nativizer` can run Necesse with **real** Steamworks on ARM64.

* upstream `code-disaster/steamworks4j` tag **1.10.0** (commit `84790ac`) —
  shallow-cloned into `artifacts/steamworks4j-src/` on demand, never committed;
  the script verifies the commit and fails if the tag moved.
* `fetch-sdk.sh` — downloads the Steamworks SDK 1.64 `linuxarm64` payload
  (build input only; never committed).
* `build.sh` — copies upstream, patches the two FAIR SteamUGC signatures,
  generates the natives with libgdx jnigen, links `fair-compat.cpp` (the 18
  FAIR-only functions), and verifies all 369 `Java_*` exports.
* `fair-compat.cpp` — all 18 FAIR-only functions: achievement unlock times,
  gamepad text input, Steam Input action-set layers, SteamApps callback,
  networking debug hook, and SteamNetworkingMessages (send/receive/sessions +
  callbacks). Their behavior was reconstructed from the Intel FAIR JNI
  (`r2`/`objdump`) and is exercised by `tools/probes/NetworkingProbe.java` (armada-tools repo).

## Build

```bash
steamworks4j-build/build.sh          # or: just build-steamworks4j
```

Requires `aarch64-linux-gnu-g++`, a JDK (`javac`/`java`) and network access for
the SDK + jnigen jars on the first run. The upstream checkout is a shallow
clone under `artifacts/steamworks4j-src/<tag>` (git-ignored; override with
`STEAMWORKS4J_SRC_DIR`, the remote with `STEAMWORKS4J_URL`, the accepted commit
with `STEAMWORKS4J_COMMIT`). Output:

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

Single-player, stats, achievements and Workshop are validated on the Steam
Frame; the SteamNetworkingMessages surface is implemented and passes a loopback
probe, but a two-client multiplayer session has not been play-tested yet. See
`doc/plans/steamworks4j.md` for the full picture and the reverse-engineering
notes.
