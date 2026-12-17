#!/usr/bin/env python3
"""Diagnostic instrumentation: fence lifecycle logging, to test the mesa#17138 shape.

mesa#17138 is a NULL deref in `fd_pipe_wait_timeout()` reached from `fd_pipe_fence_finish()`,
where `fence->fence` (the submit fence attached by `fd_pipe_fence_set_submit_fence()`) is NULL
while `use_fence_fd` is false - i.e. a `struct fd_fence` that looks as if it had been freed and
reused, or a fence that was flushed without ever getting a submit fence.

It logs into the same sink as the FREE/USE/DEL lines (enabled by `FD_FREE_LOG`), so fence events
interleave with submit teardowns in one file:

  FENCE-CREATE     a pipe fence was created
  FENCE-SET        a submit fence was attached (CREATE without SET = the "flushed without a
                   submit fence" case above)
  FENCE-DESTROY    the pipe fence object was freed
  FENCE-WAIT       fd_pipe_fence_finish() is about to wait, pipe fence non-NULL
  FENCE-WAIT-NULL  the same wait with a NULL pipe fence - the exact precondition of #17138

Placement rules learned the hard way (both cost a failed -Werror build):

* the helper and its includes go to the *top* of the file, immediately before the first
  `#include`.  Including a system header mid-file collides with the tree's own declarations
  (`bits/fcntl.h:34: two or more data types in declaration specifiers`).
* never anchor an insertion on a function signature that another specifier may precede.
  `fd_fence_destroy` is declared `static void` there, so an anchor of `void\nfd_fence_destroy`
  matches *inside* the declaration and inserting before it yields `static <helper> void ...`
  => "error: duplicate 'static'".  The DESTROY log is therefore inserted inside the body.

The patch is idempotent: it first reverts any previous run of this script (current or an older
shim / extern-block / mid-file-helper revision), then applies. `--pristine PATH` copies a
known-good freedreno_fence.c in instead of reverting.

Usage: mesa-instrument-fences.py <mesa tree> [--pristine PATH]
"""
import os
import re
import shutil
import sys

INCLUDES = ('/* --- diagnostic: fence_log() needs these (added at top on purpose) --- */\n'
            '#include <fcntl.h>\n'
            '#include <stdio.h>\n'
            '#include <stdlib.h>\n'
            '#include <sys/syscall.h>\n'
            '#include <unistd.h>\n'
            '/* --- end fence_log includes --- */\n\n')

HELPER = '''/* --- diagnostic (mesa#17138 shape): fence lifecycle -> $FD_FREE_LOG, self-contained --- */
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
   n = snprintf(buf, sizeof(buf), "%s tid=%d fence=%p a=%p\\n", what, (int)syscall(SYS_gettid), a, b);
   if (n > 0 && n < (int)sizeof(buf))
      write(fd, buf, n);
}

'''

TOP = INCLUDES + HELPER
DESTROY = 'fd_fence_destroy(struct pipe_fence_handle *fence)\n{\n'
CREATE_OLD = '   return fence_create(batch->ctx, batch, -1, 0);'
SET_OLD = '   fence->fence = submit_fence;\n'
WAIT_OLD = ('   if (fd_pipe_wait_timeout(fence->pipe, fence->fence, timeout))\n'
            '      return false;')


def log(tag, a, b):
    return '   fence_log("%s", (const void *)%s, (const void *)%s);\n' % (tag, a, b)


def revert(src):
    """Undo this script's log edits (any past revision), so applying is idempotent."""
    src = re.sub(r'/\* --- diagnostic: fence_log\(\) needs.*?static void\nfence_log.*?\n\}\n\n',
                 '', src, flags=re.S)                                            # helper at top
    src = re.sub(r'/\* --- diagnostic \(mesa#17138 shape\)[^\n]*\nstatic void\nfence_log.*?\n\}\n\n',
                 '', src, flags=re.S)                                            # legacy helper
    src = re.sub(r'^[ \t]*\{ extern void fd_free_log_public\([^\n]*\n[^\n]*\}\n',
                 '', src, flags=re.M)                                            # legacy extern-block
    src = re.sub(r'^[ \t]*fence_log\(".*?\);\n', '', src, flags=re.M)                # all log lines
    src = re.sub(r'   struct pipe_fence_handle \*f = fence_create\(batch->ctx, batch, -1, 0\);\n+'
                 r'   return f;', CREATE_OLD, src)                                # undo create hunk
    src = re.sub(r'   if \(fence->fence\)\n+   else\n+', '', src)                  # undo wait hunk
    return re.sub(r'\n{3,}', '\n\n', src)


def add_top(path):
    with open(path) as f:
        src = f.read()
    if 'end fence_log includes' in src:
        print('fence-instr: helper + includes already at top')
        return
    m = re.search(r'^#include', src, flags=re.M)
    if not m:
        sys.exit('fence-instr: no #include anchor in ' + path)
    with open(path, 'w') as f:
        f.write(src[:m.start()] + TOP + src[m.start():])
    print('fence-instr: helper + includes added at top')


def edit(path, edits):
    with open(path) as f:
        src = revert(f.read())
    for old, new in edits:
        if src.count(old) == 0:
            sys.exit('fence-instr: anchor not found in %s:\n%s' % (os.path.basename(path), old))
        src = src.replace(old, new, 1)
    with open(path, 'w') as f:
        f.write(src)
    tags = [src.count(t) for t in ('FENCE-CREATE', 'FENCE-SET', 'FENCE-DESTROY',
                                   'FENCE-WAIT"', 'FENCE-WAIT-NULL')]
    print('fence-instr: instrumented', os.path.basename(path), '| tags:', *tags)


def strip_shim(path):
    with open(path) as f:
        src = f.read()
    n = src.count('fd_free_log_public')
    if not n:
        return
    src = re.sub(r'/\* non-static shim[^\n]*\n', '', src)
    src = re.sub(r'void fd_free_log_public\(const char \*what, void \*a, void \*b\);[^\n]*\n', '', src)
    src = re.sub(r'void\nfd_free_log_public\(const char \*what, void \*a, void \*b\)\n\{[^}]*\}\n', '', src)
    src = re.sub(r'\n{3,}', '\n\n', src)
    with open(path, 'w') as f:
        f.write(src)
    print('fence-instr: stripped old shim from', os.path.basename(path),
          '(%d refs -> %d)' % (n, src.count('fd_free_log_public')))


def main():
    args = sys.argv[1:]
    pristine = None
    if '--pristine' in args:
        i = args.index('--pristine')
        pristine = args[i + 1]
        del args[i:i + 2]
    if len(args) != 1:
        sys.exit(__doc__)
    T = args[0]
    sp = os.path.join(T, 'src/freedreno/drm/freedreno_ringbuffer_sp.c')
    fence = os.path.join(T, 'src/gallium/drivers/freedreno/freedreno_fence.c')

    strip_shim(sp)
    if pristine:
        shutil.copyfile(pristine, fence)
        print('fence-instr: restored pristine', os.path.basename(fence), 'from', pristine)
    edit(fence, [
        (DESTROY, DESTROY + log('FENCE-DESTROY', 'fence', 'NULL')),
        (CREATE_OLD, '   struct pipe_fence_handle *f = fence_create(batch->ctx, batch, -1, 0);\n\n'
                     + log('FENCE-CREATE', 'f', 'NULL') + '   return f;'),
        (SET_OLD, SET_OLD + log('FENCE-SET', 'fence', 'submit_fence')),
        (WAIT_OLD, '   if (fence->fence)\n' + log('FENCE-WAIT', 'fence', 'fence->fence')
                   + '   else\n' + log('FENCE-WAIT-NULL', 'fence', 'NULL') + WAIT_OLD),
    ])
    add_top(fence)


if __name__ == '__main__':
    main()
