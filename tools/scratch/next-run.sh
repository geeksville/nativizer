#!/usr/bin/env bash
# Wait for the current off-Steam run to exit, then start a long one the player can land in.
set -x
for i in $(seq 1 120); do
  if ! ssh odin3 'pgrep -f "machlator-dev/machlator --data" >/dev/null'; then
    echo "previous run gone after ${i}0 s"
    break
  fi
  sleep 10
done
cd /var/home/kevinh/development/games/nativizer/mac-experiment || exit 1
exec env DEBUG=0 VELA=off SECS=1800 \
  MACHLATOR_BIN=/var/home/armada/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator \
  tools/nms.sh run 1800
