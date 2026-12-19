# patches/nms — the NMS series is merged upstream (nothing to apply from here)

The three series this directory used to carry were merged upstream on 2026-12-18, so their
`.patch` files are gone. For the record:

| Series in here | Pull request | Merged as |
| --- | --- | --- |
| `fixes/` (`pr-nms-boots`, 21 commits) | [K1rAQu/Machlator#65](https://github.com/K1rAQu/Machlator/pull/65) "engine fixes from No Man's Sky (as tested in 0.4.59 - 0.4.73)" | `f348e24` (branch at `acb2ebf`) |
| `debug/` (`pr-nms-debug`, 7 commits) | [#67](https://github.com/K1rAQu/Machlator/pull/67) "developer support flags added while debugging NMS" | `66968d4` (at `9a18447`) |
| `optimize/` (`pr-optimize`, 3 commits) | [#73](https://github.com/K1rAQu/Machlator/pull/73) "general gpu fps improvements" | `7cf1ca8` (at `8719bbc`) |

The game-agnostic Vela FSR 4 work went in as [#71](https://github.com/K1rAQu/Machlator/pull/71)
(`e03e58e`), and the Len's Island patch (`patches/lensisland/`, the whole `ISteamClient` vtable
copy) is upstream too — `steam_bridge.cpp` now copies all 64 slots and says so in a comment.

The maintainer rebased the series on merge and refined it afterwards (`f0b4ccf` makes the shader
audit lines opt-in, `8c5a585` keeps a promoted alloca's index clamp), so upstream `main` — not the
branches — is the source of truth. The fork branches `pr-nms-boots` / `pr-nms-debug` /
`pr-optimize` were deleted from `geeksville/Machlator` at the same time; the `backup/pr-*` branches
in the submodule are the only local copies of the pre-merge commits.

What is still ours and applied on top of upstream `main` by `tools/build-machlator.sh`:
**`patches/common/fixes/`** — only `0012` (Linux XRandR refresh rate) and `0013`
(`addScheduledHandler:` dispatch on submit) remain unmerged as of `d5088dd`; the eleven
earlier common patches were merged upstream via [PR #83](https://github.com/K1rAQu/Machlator/pull/83)
(`a09a507`) on 2026-12-19 and their files were deleted (see `patches/common/README.md`).

The history of that work — one patch, one log line, the reviewer's feedback — is in
`recon/01`–`recon/03` and `PLAN.md`.
