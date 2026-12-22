#!/bin/bash
# Surgical fixes for the two -Werror issues in the fence instrumentation already applied to the tree
# (malformed tag line in freedreno_fence.c, missing prototype for the shim in freedreno_ringbuffer_sp.c).
set -e
F=/var/home/armada/mesa-sym/mesa-26.3.1/src/gallium/drivers/freedreno/freedreno_fence.c
S=/var/home/armada/mesa-sym/mesa-26.3.1/src/freedreno/drm/freedreno_ringbuffer_sp.c
python3 - "$F" "$S" <<'PYEOF'
import sys
f, s = sys.argv[1], sys.argv[2]
t = open(f).read()
bad = '     fd_free_log_public("fence->fence ? "FENCE-WAIT" : "FENCE-WAIT-NULL"", fence, fence->fence); }'
good = ('     if (fence->fence)\n'
        '        fd_free_log_public("FENCE-WAIT", fence, fence->fence);\n'
        '     else\n'
        '        fd_free_log_public("FENCE-WAIT-NULL", fence, NULL); }')
if bad in t:
    t = t.replace(bad, good, 1)
    open(f, 'w').write(t)
    print('fence.c tag line fixed')
else:
    print('fence.c tag line already fixed')
u = open(s).read()
old = 'void\nfd_free_log_public(const char *what, void *a, void *b)'
assert old in u, 'shim not found'
if 'prototype: -Wmissing-prototypes' not in u:
    u = u.replace(old,
                  'void fd_free_log_public(const char *what, void *a, void *b);   /* prototype: -Wmissing-prototypes */\n\n'
                  + old, 1)
    open(s, 'w').write(u)
    print('shim prototype added')
else:
    print('shim prototype already present')
PYEOF
echo FIX-DONE
