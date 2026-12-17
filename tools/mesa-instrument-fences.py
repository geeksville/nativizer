#!/usr/bin/env python3
"""Diagnostic instrumentation: fence lifecycle logging, to test the mesa#17138 shape.

mesa#17138 is a NULL deref in `fd_pipe_wait_timeout()` reached from `fd_pipe_fence_finish()`,
where `fence->fence` (the pipe/submit fence attached by `fd_pipe_fence_set_submit_fence()`) is NULL
while `use_fence_fd` is false, `last_fence` is NULL - i.e. a `struct fd_fence` that looks as if the
memory had been freed and reused, or a fence that was flushed without ever getting a submit fence.

This patch logs the fence lifecycle into the *same* sink as the existing FREE/USE/DEL lines
(`fd_free_log`, enabled by FD_FREE_LOG), so fence events interleave with submit teardowns in one file:

  FENCE-CREATE       a pipe fence was created
  FENCE-SET          a submit fence was attached (pairs with CREATE; CREATE without SET is the
                     "flushed without a submit fence" case)
  FENCE-DESTROY      the pipe fence object was freed
  FENCE-WAIT         fd_pipe_fence_finish() is about to wait, with a non-NULL pipe fence
  FENCE-WAIT-NULL    the same wait with a NULL pipe fence - the exact precondition of #17138

Usage: mesa-instrument-fences.py <mesa tree>
"""
import os
import sys

SHIM = '''void fd_free_log_public(const char *what, void *a, void *b);   /* prototype: -Wmissing-prototypes */

/* non-static shim so other files (freedreno_fence.c) can log into the same sink */
void
fd_free_log_public(const char *what, void *a, void *b)
{
   fd_free_log(what, a, b);
}

'''


def edit(path, old, new):
    with open(path) as f:
        src = f.read()
    if new in src:
        print('fence-instr: already applied to', os.path.basename(path))
        return
    if old not in src:
        sys.exit('fence-instr: anchor not found in %s:\n%s' % (path, old))
    with open(path, 'w') as f:
        f.write(src.replace(old, new, 1))
    print('fence-instr: instrumented', os.path.basename(path))


def log(tag, a, b):
    return ('   { extern void fd_free_log_public(const char *, void *, void *);\n'
            '     fd_free_log_public("%s", %s, %s); }\n' % (tag, a, b))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    T = sys.argv[1]
    sp = os.path.join(T, 'src/freedreno/drm/freedreno_ringbuffer_sp.c')
    fence = os.path.join(T, 'src/gallium/drivers/freedreno/freedreno_fence.c')

    # the shared shim (the logger itself is static in the sp file)
    edit(sp, 'static void\nfd_submit_sp_destroy(struct fd_submit *submit)',
         SHIM + 'static void\nfd_submit_sp_destroy(struct fd_submit *submit)')

    # create
    edit(fence, '   return fence_create(batch->ctx, batch, -1, 0);',
         '   struct pipe_fence_handle *f = fence_create(batch->ctx, batch, -1, 0);\n\n'
         + log('FENCE-CREATE', 'f', 'NULL') + '   return f;')

    # submit fence attached
    edit(fence, '   fence->fence = submit_fence;\n',
         '   fence->fence = submit_fence;\n'
         + log('FENCE-SET', 'fence', 'submit_fence'))

    # the wait: FENCE-WAIT-NULL is the #17138 precondition
    edit(fence, '   if (fd_pipe_wait_timeout(fence->pipe, fence->fence, timeout))\n      return false;',
         '   if (fence->fence)\n'
         + log('FENCE-WAIT', 'fence', 'fence->fence')
         + '   else\n'
         + log('FENCE-WAIT-NULL', 'fence', 'NULL')
         + '   if (fd_pipe_wait_timeout(fence->pipe, fence->fence, timeout))\n      return false;')

    # destroy
    edit(fence, 'fd_fence_destroy(struct pipe_fence_handle *fence)\n{\n',
         'fd_fence_destroy(struct pipe_fence_handle *fence)\n{\n'
         + log('FENCE-DESTROY', 'fence', 'NULL'))

    print('mesa-instrument-fences: applied to', T)
    return 0


if __name__ == '__main__':
    sys.exit(main())
