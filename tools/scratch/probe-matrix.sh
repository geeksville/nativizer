#!/bin/bash
# Run java.exe variants through the stock Proton/FEX chain under a pty (so the
# JVM has a real console and its stdout is visible).
#
# Answers: does *any* Java program survive this path? Is the crash JIT-specific?
set -u
OUT=$HOME/eden-diag/matrix
FILES=$HOME/eden-diag/probe-out
mkdir -p "$OUT" "$FILES"
: > "$OUT/summary.txt"
PROBE_WIN='Z:/var/home/armada/eden-diag/probe'
FILES_WIN='Z:/var/home/armada/eden-diag/probe-out'

run() {
  local name=$1; shift
  local outf="$FILES/$name.txt"
  { echo "==== $name: java.exe $* ===="; } | tee -a "$OUT/summary.txt"
  timeout -s TERM -k 10 300 python3 "$HOME/armada-build/run-under-pty.py" \
      --log "$OUT/$name.log" -- "$HOME/nativizer/probe-guest.sh" "$@"
  local rc=$?
  echo "rc=$rc name=$name outfile=$(wc -c < "$outf" 2>/dev/null || echo 0) bytes" | tee -a "$OUT/summary.txt"
  grep -a -E "SECTION|TOTAL|HELLO|ADVISORY|DONE|emit failed" "$outf" 2>/dev/null \
      | head -18 | tee -a "$OUT/summary.txt"
}

run hello "-Dprobe.out=$FILES_WIN/hello.txt" -cp "$PROBE_WIN" HelloProbe
run probe "-Dprobe.out=$FILES_WIN/probe.txt" -cp "$PROBE_WIN" CpuProbe
run probe_c1 "-Dprobe.out=$FILES_WIN/probe_c1.txt" -XX:TieredStopAtLevel=1 -cp "$PROBE_WIN" CpuProbe
echo DONE_MATRIX | tee -a "$OUT/summary.txt"
