# patches/nms — our patch series on top of the Machlator submodule

Nothing here is applied automatically: `tools/build-machlator.sh` (Stage 1) is
the only place that applies them, and it does so on a clean
`machlator/` checkout. The submodule must stay pristine, so that upstream can be
re-pinned at any time (`git -C machlator checkout <commit>`).

Naming and rules:

- `NNNN-<area>-<what>.patch`, in application order, made with
  `git -C machlator format-patch` (so they carry a message, an author and a
  `Signed-off-by`-able body).
- Each header names **the log line it answers** — e.g. the
  `Caught SIGSEGV: Segmentation Fault` + `MainThread` stack in
  `recon/01-baseline-triage-2026-12-17.md`. A patch without a log line is a
  guess and does not belong here.
- Each patch is meant to be sent upstream (`K1rAQu/Machlator`) on its own, with
  the reporter's log attached to the PR. Keep them independent of each other
  where possible; Armada's `packages/machlator/PATCHES.md` shows the shape they
  want (source upstream URL + upstream submission URL).

Planned first two (see `../PLAN.md`, Stage 1 and Stage 2):

| Patch | Purpose | State |
| --- | --- | --- |
| `0001-signals-report-a-guest-handled-fatal-signal-before-t.patch` | Opt-in `MACHLATOR_TRACE_SIGNALS=1`: the runtime's crash report (registers, guest call chain, memory at the registers, file IO, pipelines in flight) is written *before* a fatal signal a guest `signal()` handler takes; the handler still runs unchanged. A finished report lets its thread report again (an app's own signal probes are not crashes) | **validated on NMS** (`recon/02-fault-2026-12-17.md`) |
| `0002-signals-watchdog-for-guest-crash-handlers.patch` | A guest fatal-signal handler that does not return within ~2 s must not hang the process: write the report, say the handler did not return, exit | to write (Stage 2, D2) |

The report body of `crash_handler` moved into `write_fault_report()` with a public
`report_fault()` wrapper (`runtime/game/game_runner.{hpp,cpp}`), so both the
runtime's own handlers and `darwin_signals.cpp`'s trace thunk write the same report;
the runtime's handler keeps its two non-crash fast paths (unresolved-import data
slot calls, JIT faults the guest turns into exceptions) and its chaining to
debuggerd.
