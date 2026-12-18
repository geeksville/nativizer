"""Turn 0005 into just the "one report per signal" change (0004 already carries the watch gating)."""
path = "runtime/darwin/darwin_signals.cpp"
s = open(path).read()

anchor = "machlator::game::report_fault(lsig, info, uctx,"
i = s.index(anchor)
j = s.index(");", i) + len(");")
stmt = s[i:j]
assert "guest's own crash handler runs after this report" in stmt, stmt

reindented = "\n".join(("    " + line) if line else line for line in stmt.split("\n"))
new = (
    "// One report per signal number: a game's own probes (SIGILL for CPU features, HttpClient and PlayFab take\n"
    "    // one each) repeat, and each report costs a few hundred lines and a stack walk - after the first, the\n"
    "    // guest's handler gets its signals as it always did.\n"
    "    static std::atomic<bool> s_reported[65];\n"
    "    if (lsig > 0 && lsig < 65 && !s_reported[lsig].exchange(true, std::memory_order_acq_rel)) {\n"
    "        " + reindented + "\n"
    "    }"
)
s = s[:i] + new + s[j:]

# keep the comment tidy: the "one report" note moves next to the code
s = s.replace("// (Mono's NullReferenceException), not reported. A handler that hangs (No Man's Sky's does) leaves the report.",
              "// (Mono's NullReferenceException), not reported. A handler that hangs (No Man's Sky's does) leaves the report.")
open(path, "w").write(s)
print("0005 rewritten")
