#!/bin/bash
# Clean, self-contained fence-lifecycle instrumentation for the tree (replaces the earlier shim mess).
#   1. strip every fd_free_log_public copy from freedreno_ringbuffer_sp.c
#   2. restore a pristine freedreno_fence.c (the fix does not touch that file) and add:
#      a self-contained fence_log() writing to $FD_FREE_LOG, plus FENCE-CREATE/SET/DESTROY/WAIT/WAIT-NULL.
set -e
T=/var/home/armada/mesa-sym/mesa-26.3.1
PRISTINE=/var/home/armada/mesa-build/mesa-26.3.1/src/gallium/drivers/freedreno/freedreno_fence.c
S=$T/src/freedreno/drm/freedreno_ringbuffer_sp.c
F=$T/src/gallium/drivers/freedreno/freedreno_fence.c

python3 - "$S" <<'PYEOF'
import re, sys
p = sys.argv[1]
t = open(p).read()
before = t.count('fd_free_log_public')
t = re.sub(r'/\* non-static shim[^\n]*\n', '', t)
t = re.sub(r'void fd_free_log_public\(const char \*what, void \*a, void \*b\);[^\n]*\n', '', t)
t = re.sub(r'void\nfd_free_log_public\(const char \*what, void \*a, void \*b\)\n\{[^}]*\}\n', '', t)
t = re.sub(r'\n\n\n+', '\n\n', t)
open(p, 'w').write(t)
print('ringbuffer_sp.c: fd_free_log_public refs %d -> %d' % (before, t.count('fd_free_log_public')))
PYEOF

cp -f "$PRISTINE" "$F"
python3 - "$F" <<'PYEOF'
import sys
p = sys.argv[1]
t = open(p).read()
helper = '''/* --- diagnostic (mesa#17138 shape): fence lifecycle logging into $FD_FREE_LOG, self-contained --- */
#include <fcntl.h>
#include <unistd.h>
static void
fence_log(const char *what, const void *a, const void *b)
{
   static int fd = -2;
   char buf[256];
   int n;

   if (fd == -2) {
      const char *path = getenv("FD_FREE_LOG");
      fd = path ? open(path, O_WRONLY | O_CREAT | O_APPEND, 0644) : -1;
   }
   if (fd < 0)
      return;
   n = snprintf(buf, sizeof(buf), "%s tid=%d fence=%p a=%p\\n", what, (int)gettid(), a, b);
   if (n > 0 && n < (int)sizeof(buf))
      write(fd, buf, n);
}

'''
prod_anchor = 'fd_fence_destroy(struct pipe_fence_handle *fence)\n{\n'
assert prod_anchor in t
t = t.replace(prod_anchor, helper + prod_anchor, 1)
t = t.replace(prod_anchor + '   fd_pipe_fence_ref(&fence->last_fence, NULL);',
              prod_anchor + '   fence_log("FENCE-DESTROY", fence, NULL);\n   fd_pipe_fence_ref(&fence->last_fence, NULL);', 1)
old = '   return fence_create(batch->ctx, batch, -1, 0);'
assert old in t
t = t.replace(old, '   struct pipe_fence_handle *f = fence_create(batch->ctx, batch, -1, 0);\n\n'
                   '   fence_log("FENCE-CREATE", f, NULL);\n   return f;', 1)
old = '   fence->fence = submit_fence;\n'
assert old in t
t = t.replace(old, old + '   fence_log("FENCE-SET", fence, submit_fence);\n', 1)
old = '   if (fd_pipe_wait_timeout(fence->pipe, fence->fence, timeout))\n      return false;'
assert old in t
t = t.replace(old, '   if (fence->fence)\n      fence_log("FENCE-WAIT", fence, fence->fence);\n'
                   '   else\n      fence_log("FENCE-WAIT-NULL", fence, NULL);\n' + old, 1)
open(p, 'w').write(t)
print('fence.c: tags =', t.count('FENCE-CREATE'), t.count('FENCE-SET'), t.count('FENCE-DESTROY'),
      t.count('FENCE-WAIT"'), t.count('FENCE-WAIT-NULL'))
PYEOF
echo FENCE-FRESH-DONE
