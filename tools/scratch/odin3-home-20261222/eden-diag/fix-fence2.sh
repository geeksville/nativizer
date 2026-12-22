#!/bin/bash
# De-duplicate the fence instrumentation in the tree: both the logger shim (freedreno_ringbuffer_sp.c)
# and the wait tag block (freedreno_fence.c) were inserted twice, which -Werror rejects.
set -e
F=/var/home/armada/mesa-sym/mesa-26.3.1/src/gallium/drivers/freedreno/freedreno_fence.c
S=/var/home/armada/mesa-sym/mesa-26.3.1/src/freedreno/drm/freedreno_ringbuffer_sp.c
python3 - "$F" "$S" <<'PYEOF'
import sys
f, s = sys.argv[1], sys.argv[2]

# --- freedreno_ringbuffer_sp.c: exactly one prototype + one definition of the shim ---
u = open(s).read()
i = u.index('fd_free_log_public')
anchor = 'static void\nfd_submit_sp_destroy(struct fd_submit *submit)'
j = u.index(anchor, i)
shim = ('void fd_free_log_public(const char *what, void *a, void *b);   /* prototype for -Wmissing-prototypes */\n'
        '\n'
        '/* non-static shim so other files (freedreno_fence.c) log into the same sink */\n'
        'void\n'
        'fd_free_log_public(const char *what, void *a, void *b)\n'
        '{\n'
        '   fd_free_log(what, a, b);\n'
        '}\n\n')
u = u[:i] + shim + u[j:]
open(s, 'w').write(u)
print('shim: replaced region, definitions now =', u.count('fd_free_log_public(const char *what, void *a, void *b)\n{'))

# --- freedreno_fence.c: exactly one FENCE-WAIT / FENCE-WAIT-NULL block before the wait ---
t = open(f).read()
wait_anchor = '   if (fd_pipe_wait_timeout(fence->pipe, fence->fence, timeout))'
k = t.index(wait_anchor)
# walk back to the start of the (possibly duplicated) tag lines
start = t.rindex('   if (fence->fence)\n', 0, k)
block = ('   if (fence->fence)\n'
         '      fd_free_log_public("FENCE-WAIT", fence, fence->fence);\n'
         '   else\n'
         '      fd_free_log_public("FENCE-WAIT-NULL", fence, NULL);\n')
t = t[:start] + block + t[k:]
open(f, 'w').write(t)
print('wait tags now =', t.count('fd_free_log_public("FENCE-WAIT"'), '/', t.count('"FENCE-WAIT-NULL"'))
PYEOF
echo FIX2-DONE
