# steam-stub build outputs — licensing

`aarch64/` and `x86_64/` hold the fake Steamworks pair produced by
`steam-stub/build.sh`: a generated no-op `libsteamworks4j.so` (369 `Java_*`
exports plus a few startup overrides) and an empty `libsteam_api.so` shim. The
directories are git-ignored; only this README is tracked. See
`steam-stub/README.md` at the repo root for what the stub does.

| Component | License | Notes |
| --- | --- | --- |
| `steam-stub/build.sh`, `steam-stub/symbols.txt`, the generated C | **GPL-3.0-or-later** (repo `LICENSE`) | Authored in this repo. |
| Exported `Java_*` symbol names | API identifiers | Derived from the exported symbol table of Necesse's FAIR jar (`nm -D`); no code is copied from the game or from steamworks4j. |
| `libsteam_api.so` (empty shim) | **GPL-3.0-or-later** | Written by the build script; it contains no Valve code and satisfies only the loader's file-name lookup. |

The stub contains **no Valve SDK binaries and no steamworks4j code**. It is a
development/demo tool (no achievements, Workshop, friends, networking or real
SteamID), not a Steam implementation and not a redistributable replacement for
the real pair.
