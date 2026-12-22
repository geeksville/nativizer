#!/bin/bash
# Fix the prototype placement in freedreno_fence.c: fix3 inserted it between the function's `void`
# return type and its name, orphaning fd_fence_destroy().  Move it above the return type.
set -e
F=/var/home/armada/mesa-sym/mesa-26.3.1/src/gallium/drivers/freedreno/freedreno_fence.c
python3 - "$F" <<'PYEOF'
import sys
f = sys.argv[1]
t = open(f).read()
bad = ('void\n'
       'void fd_free_log_public(const char *what, void *a, void *b);   /* fence-lifecycle logging */\n'
       '\n'
       'fd_fence_destroy(')
good = ('void fd_free_log_public(const char *what, void *a, void *b);   /* fence-lifecycle logging */\n'
        '\n'
        'void\n'
        'fd_fence_destroy(')
assert bad in t, 'broken shape not found'
t = t.replace(bad, good, 1)
open(f, 'w').write(t)
print('prototype moved above the return type')
PYEOF
sed -n '98,107p' "$F" | cut -c1-100
echo FIX4-DONE
