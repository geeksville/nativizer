#!/bin/bash
# Revert odin3 to stock Gamescope and reclaim the coalescing test build (2026-12-19):
# the Gamescope PRs are shelved (doc/plans/gamescope-coalesce-mangoapp.md), so the
# GAMESCOPE_BIN session override and the ~/gs-build / ~/gs-test trees go away.
# The running session keeps the patched binary until the next Game Mode start / reboot.
# Safe to re-run.
set -u
H=/var/home/armada
log() { echo "[$(date +%T)] $*"; }

log "=== before ==="; df -h /var/home | tail -1

log "--- remove the GAMESCOPE_BIN session override (back to stock /usr/bin/gamescope) ---"
if [ -f "$H/.config/gamescope-session-plus/sessions.d/steam" ]; then
  log "had: $(tr '\n' ' ' < "$H/.config/gamescope-session-plus/sessions.d/steam")"
  rm -f "$H/.config/gamescope-session-plus/sessions.d/steam"
  log "removed"
else
  log "absent (already stock)"
fi

log "--- drop the gs-dev build container ---"
timeout 60 podman rm -f gs-dev 2>&1 | tail -2

log "--- remove the Gamescope test build trees ---"
for p in "$H/gs-build" "$H/gs-test"; do
  if [ -e "$p" ]; then
    log "rm -rf $p ($(du -sh "$p" 2>/dev/null | cut -f1))"
    rm -rf "$p"
  else
    log "absent $p"
  fi
done

log "--- sanity: stock binary + override gone ---"
/usr/bin/gamescope --version 2>/dev/null | head -1
log "session override present? $(test -f "$H/.config/gamescope-session-plus/sessions.d/steam" && echo YES || echo no)"

log "=== after ==="; df -h /var/home | tail -1
echo REVERT-DONE
