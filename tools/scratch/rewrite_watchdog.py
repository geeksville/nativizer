"""Rewrite the guest-handler watchdog in darwin_signals.cpp (debug branch).

Run after `git am 0004-...`: the always-on, single-slot watchdog becomes one that is armed
only with MACHLATOR_TRACE_SIGNALS=1 and only for the hang-prone signals, with one watch
slot per thread. The replacement block lives in /tmp/watchdog_block.cpp.txt.
"""
path = "runtime/darwin/darwin_signals.cpp"
s = open(path).read()


def sub1(old, new):
    global s
    assert s.count(old) == 1, f"expected 1 occurrence, got {s.count(old)}: {old[:70]!r}"
    s = s.replace(old, new, 1)


def suball(old, new):
    global s
    assert s.count(old) >= 1, f"no occurrence of {old[:70]!r}"
    s = s.replace(old, new)


sub1(
    "// Watches a guest fatal-signal handler that never returns (defined with the handler entry below).\n"
    "void start_guest_handler_watchdog();\n",
    "// Watches a guest fatal-signal handler that never returns (defined with the handler entry below). Only armed with\n"
    "// MACHLATOR_TRACE_SIGNALS=1: darwin_sigaction sets g_watch_guest_handlers.\n"
    "void start_guest_handler_watchdog();\n",
)

sub1(
    "    if (fatal) {\n"
    "        start_guest_handler_watchdog();  // a guest fatal handler may not return: see guest_handler_watchdog\n"
    "        const DarwinSigaction previous = g_guest_fatal_actions[lsig];\n",
    "    if (fatal) {\n"
    "        if (trace_guest_faults()) {\n"
    "            g_watch_guest_handlers.store(true, std::memory_order_relaxed);\n"
    "            start_guest_handler_watchdog();  // a guest fatal handler may not return: guest_handler_watchdog\n"
    "        }\n"
    "        const DarwinSigaction previous = g_guest_fatal_actions[lsig];\n",
)

marker = "// --- A guest crash handler that never returns"
disarm = "void disarm_guest_handler_watch() { g_watch.tid.store(0, std::memory_order_release); }"
start = s.index(marker)
end = s.index(disarm) + len(disarm)
block = open("/tmp/watchdog_block.cpp.txt").read().rstrip("\n")
s = s[:start] + block + s[end:]

sub1(
    "    const int dsig = linux_sig_to_darwin(lsig);\n"
    "    const bool fatal = runtime_keeps_signal(lsig);\n"
    "    if (!(act.sa_flags & 0x0040 /* SA_SIGINFO */)) {\n",
    "    const int dsig = linux_sig_to_darwin(lsig);\n"
    "    // Armed only with MACHLATOR_TRACE_SIGNALS=1 (g_watch_guest_handlers), and only for the signals a guest handler\n"
    "    // is likely to wait on for ever (No Man's Sky's HandleSignal does it on SIGSEGV): a probe handler (SIGILL /\n"
    "    // SIGTRAP for a CPU-feature test) recovers by siglongjmp and never comes back through this frame, so it must not\n"
    "    // leave a watch armed.\n"
    "    const bool watched = g_watch_guest_handlers.load(std::memory_order_relaxed) &&\n"
    "                         (lsig == SIGSEGV || lsig == SIGBUS || lsig == SIGABRT);\n"
    "    if (!(act.sa_flags & 0x0040 /* SA_SIGINFO */)) {\n",
)
for old, new in (
    ("        if (fatal) arm_guest_handler_watch(lsig, info, uctx);",
     "        if (watched) arm_guest_handler_watch(lsig, info, uctx);"),
    ("        if (fatal) disarm_guest_handler_watch();", "        if (watched) disarm_guest_handler_watch();"),
    ("    if (fatal) arm_guest_handler_watch(lsig, info, uctx);",
     "    if (watched) arm_guest_handler_watch(lsig, info, uctx);"),
    ("    if (fatal) disarm_guest_handler_watch();", "    if (watched) disarm_guest_handler_watch();"),
):
    suball(old, new)

assert "const bool fatal = runtime_keeps_signal" not in s
assert "g_watch.tid" not in s
open(path, "w").write(s)
print("watchdog rewritten:", path)
