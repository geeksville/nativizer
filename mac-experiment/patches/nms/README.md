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
| `0001-signals-trace-guest-fatal-signals.patch` | Opt-in `MACHLATOR_TRACE_SIGNALS=1`: log the runtime's `[CRASH SIGNAL …]` report (PC/LR/regs/fault address + guest chain) for fatal signals a guest handles with a plain `handler(int)`, then chain to that handler | to write |
| `0002-signals-watchdog-for-guest-crash-handlers.patch` | A guest fatal-signal handler that does not return within ~2 s must not hang the process: write the report, say the handler did not return, exit | to write |
