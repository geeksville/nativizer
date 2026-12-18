#!/bin/sh
# -XX:OnOutOfMemoryError hook: make HotSpot dump every Java thread's stack (SIGQUIT) so the frame
# that raises the OutOfMemoryError is named. The option value must have no spaces (it travels in
# _JAVA_OPTIONS), so this is a script rather than "kill -3 %p".
pkill -3 -f 'machlator-dev/machlator' 2>/dev/null
sleep 2
