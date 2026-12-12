#!/usr/bin/env bash
# check-no-pii.sh - fail if personal identifiers are (about to be) committed.
#
#   tools/check-no-pii.sh             # staged + working tree (default)
#   tools/check-no-pii.sh --staged    # index only (pre-commit hook friendly)
#   tools/check-no-pii.sh --history   # every commit reachable from any ref
#
# The patterns are regexes on purpose: putting a real account ID in a scanner
# would re-publish exactly what we are trying to keep out of the repo. See
# .clinerules/privacy-rules.md for what counts as PII.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

# Steam identity shapes. Game *content* IDs (appid, depotid, buildid, workshop
# item id) are not PII and deliberately do not match.
patterns=(
  '\b7656119[0-9]{10}\b'                                  # SteamID64
  '\[U:1:[0-9]{4,}\]'                                     # SteamID3
  'STEAM_[0-5]:[01]:[0-9]{4,}'                            # SteamID2
  '[Aa]ccount( ?[Ii][Dd])?[^0-9A-Za-z]{0,4}[0-9]{5,10}\b' # account <digits>
)

combined=$(printf '%s|' "${patterns[@]}")
combined=${combined%|}

# This script's own source is excluded: its documentation contains example
# phrasing that the patterns would (correctly) flag.
self=':!tools/check-no-pii.sh'

mode="${1:-}"
case "$mode" in
  ""|--all) mode=all ;;
  --staged) mode=staged ;;
  --history) mode=history ;;
  *)
    echo "usage: $0 [--all|--staged|--history]" >&2
    exit 2
    ;;
esac

status=0

report() {
  printf '\n[PII?] %s\n%s\n' "$1" "$2" >&2
  status=1
}

scan_index() {
  local out
  if out=$(git grep --cached -n -I -E -e "$combined" -- . "$self"); then
    report "staged content matches /$combined/" "$out"
  fi
}

scan_worktree() {
  local out
  if out=$(git grep -n -I -E -e "$combined" -- . "$self"); then
    report "tracked files match /$combined/" "$out"
  fi
}

scan_history() {
  local commit count=0
  while read -r commit; do
    if git grep -q -I -E -e "$combined" "$commit" -- . "$self"; then
      printf '  %s %s\n' \
        "$(git show -s --format=%h "$commit")" \
        "$(git show -s --format=%s "$commit")" >&2
      count=$((count + 1))
    fi
  done < <(git rev-list --all)
  if ((count > 0)); then
    report "$count commit(s) contain PII" "(listed above; rewrite the affected refs and force-push)"
  fi
}

case "$mode" in
  staged) scan_index ;;
  history) scan_history ;;
  all)
    scan_index
    scan_worktree
    ;;
esac

if ((status == 0)); then
  echo "ok: no Steam account identifiers found ($mode)"
else
  cat >&2 <<'EOF'

Blocked: the matches above look like personal identifiers (Steam account IDs
or SteamID forms). Replace them with a placeholder such as `<redacted>`.
Content identifiers (appid, depotid, buildid, workshop item id) are fine.
See .clinerules/privacy-rules.md.
EOF
fi

exit "$status"
