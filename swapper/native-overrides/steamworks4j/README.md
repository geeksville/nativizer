# Steamworks ARM64 pair — licensing

`1.10.2/aarch64/` holds the pair built by `steamworks4j-build/build.sh`:

* `libsteamworks4j.so` — our JNI build of upstream steamworks4j plus the FAIR
  compatibility functions and the two FAIR `SteamUGC` signature patches.
* `libsteam_api.so` — Valve's Steamworks SDK 1.64 `linuxarm64` redistributable
  shim, copied next to the JNI so `$ORIGIN` resolves it.

Both files are **git-ignored build outputs**, never committed.
`bin/install-native-overrides.sh` copies them into
`~/.local/share/nativizer/native-overrides/steamworks4j/1.10.2/aarch64/`, where
nativizer discovers them by fingerprint. The other variants (upstream 1.10.0,
Osaris 1.9.0) are written under `swapper/payloads/steamworks4j/`.

| Component | Version | License | Notes |
| --- | --- | --- | --- |
| Upstream steamworks4j (Java API + generated JNI) | tag 1.10.0; built against the FAIR 1.10.2 contract | **MIT**, Copyright (c) 2014-2025 Daniel Ludwig | Full text: `LICENSE` in <https://github.com/code-disaster/steamworks4j>; a copy is extracted to `artifacts/steamworks4j-build-*/src/LICENSE` when building. |
| nativizer additions (`fair-compat.cpp`, `osaris-compat.cpp`, `build.sh`, signature patches) | this repo | **GPL-3.0-or-later** (repo `LICENSE`) | Authored for nativizer; the FAIR-only functions were reconstructed from the Intel JNI's behavior. |
| `libsteam_api.so` | Valve Steamworks SDK 1.64 `linuxarm64` | **Valve Steamworks SDK License** (proprietary) | Copyright Valve Corporation, all rights reserved. Not open source. Fetched by `steamworks4j-build/fetch-sdk.sh` from a public CI mirror of the official SDK; the mirror packages only `include/` and `lib/`. |
| Necesse's `steamworks4j-1.10.2-FAIR` jar | game depot build | **proprietary** (part of the game) | Never copied or redistributed. Only its exported `Java_*` symbol names (API identifiers) are used for the 369/369 export check. |

Distribution cautions:

* **Do not commit or publish `libsteam_api.so`.** Valve's license only allows
  shipping the SDK redistributables as incorporated in a Steam-distributed
  application, and the official Steamworks SDK License Agreement (which ships
  with the partner SDK download; the download itself requires a Valve partner
  login) governs that use. nativizer fetches it per user at build time and
  stages it locally.
* `libsteamworks4j.so` is a **combined work**: MIT-licensed upstream code plus
  GPL-3.0-or-later nativizer additions. If you redistribute the built binary,
  retain the upstream MIT notice and make the corresponding GPL source
  available. The repo itself only carries sources; the `.so` stays ignored.

This summary is not legal advice; the upstream license files and Valve's SDK
license are authoritative.
