# Bug reports (drafts)

Drafted from the Eden Crafters investigation (`doc/plans/eden-fex-crash.md` §15–§17).
Both are ready to be turned into upstream issues/MRs; the evidence they cite is in
that plan document and in the git-ignored `artifacts/eden-fex-debug/` captures.

| report | target | summary |
| --- | --- | --- |
| [`mesa-freedreno-submit-bo-table-uaf.md`](mesa-freedreno-submit-bo-table-uaf.md) | Mesa / freedreno (gitlab.freedesktop.org/mesa/mesa) | `submit->bo_table` is used from Mesa's threaded-context worker (`gdrv0`) while/after that submit is destroyed ⇒ SIGSEGV in `hash_table_search()`; main already grew the flush serialisation that 26.3.1 lacks |
| [`wine-arm64-segv-handler-no-teb.md`](wine-arm64-segv-handler-no-teb.md) | wine (gitlab.winehq.org/wine/wine) / Armada's wine patches | `aarch64-unix` `segv_handler` double-faults when the fault arrives on a thread without a TEB (`NtCurrentTeb()` → NULL), hiding the real fault and producing no log at all |

Related local tooling: `tools/wine-segv-teb-guard.py` + `tools/wine-patch-build.sh`
(wine mitigation, tested), `tools/mesa-fix-build.sh` + `tools/mesa-main-build.sh`
(Mesa builds for A/B testing), `tools/core-dump-map.py` (core → module/offset).
