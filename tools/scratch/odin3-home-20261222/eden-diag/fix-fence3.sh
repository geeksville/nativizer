#!/bin/bash
# Add a file-level prototype for the fence-lifecycle logger in freedreno_fence.c, so every
# instrumented block in that file has a declaration in scope (some were inserted without an extern).
set -e
F=/var/home/armada/mesa-sym/mesa-26.3.1/src/gallium/drivers/freedreno/freedreno_fence.c
python3 - "$F" <<'PYEOF'
import sys
f = sys.argv[1]
t = open(f).read()
proto = 'void fd_free_log_public(const char *what, void *a, void *b);   /* fence-lifecycle logging */\n\n'
anchor = 'fd_fence_destroy(struct pipe_fence_handle *fence)\n{\n'
assert anchor in t, 'anchor missing'
if proto not in t:
    t = t.replace(anchor, proto + anchor, 1)
    open(f, 'w').write(t)
    print('prototype inserted')
else:
    print('prototype already present')
PYEOF
grep -n 'fence-lifecycle logging' "$F" | cut -c1-100
echo FIX3-DONE
