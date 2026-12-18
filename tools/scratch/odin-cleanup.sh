#!/bin/bash
# One-shot cleanup of debug leftovers on odin3 (2026-12-17), per the agreed proposal:
#  Tier A: trees + the Eden core + SDK/dangling images;  Tier B: shrink the big logs.
# Tier C (built .so variants, harness, small scripts/logs, FEX/wine backups, gdb+fedora
# images) is deliberately kept. Safe to re-run.
set -u
H=/var/home/armada
log() { echo "[$(date +%T)] $*"; }

log "=== before ==="; df -h /var/home | tail -1

log "--- Tier A: trees, core, empty log ---"
for p in "$H/eden-diag/core.1139719" "$H/armada-build/tmp" "$H/armada-build/proton-7-out" \
         "$H/armada-src" "$H/mesa-build" "$H/mesa-sym"; do
  if [ -e "$p" ]; then log "rm -rf $p"; rm -rf "$p"; log "  done"; else log "absent $p"; fi
done
rm -f "$H/install-proton7.log"

log "--- Tier B: shrink the three big logs (keep the record) ---"
for f in "$H/armada-build.log" "$H/armada-build-upstream.log" "$H/steam-2570210.log"; do
  if [ -f "$f" ]; then log "gzip $f ($(stat -c %s "$f") bytes)"; gzip -9 -f "$f"; fi
done
log "log sizes now: $(ls -l "$H"/*.log.gz 2>/dev/null | awk '{print $5" "$9}' | tr '\n' ' ')"

log "--- podman: drop the SDK image + dangling/duplicate fedora images ---"
podman rmi 592dd6bec957 ff918341dfc9 d8b0ffad8b62 fb522ef767dd 2>&1 | tail -6
log "--- podman after ---"; podman system df 2>/dev/null | head -3

log "--- keep-list sanity: built .so variants still present ---"
for d in mesa-fix mesa-fence mesa-asan mesa-teardown mesa-fix-instr mesa-fix-test mesa-sym-run mesa-fix-main; do
  printf '%-16s %s\n' "$d" "$(ls "$H/$d" 2>/dev/null | tr '\n' ' ')"
done
log "harness/scripts: $(ls -d "$H"/steam-repro* "$H"/repro* "$H"/eden-trace "$H"/eden-diag "$H"/apitrace "$H"/armada-build/scripts 2>/dev/null | wc -l) paths present"

log "=== after ==="; df -h /var/home | tail -1
timeout 25 du -sh "$H"/* 2>/dev/null | sort -rh | head -8
echo CLEANUP-DONE
