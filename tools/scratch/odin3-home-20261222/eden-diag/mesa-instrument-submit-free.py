#!/usr/bin/env python3
"""Instrument freedreno's submit lifetime to log both sides of the UAF.

Adds two diagnostic log lines (only when FD_FREE_LOG names a writable file):

  FREE tid=<tid> submit=<p> bo_table=<p> n=<n> <frames...>
      at the top of fd_submit_sp_destroy(), before anything is freed;
  USE  tid=<tid> submit=<p> bo_table=<p> n=<n> <frames...>
      in check_append_bo(), immediately before the hash-table lookup, when the
      submit about to be searched has already been destroyed.

The USE line is the point: the crash happens one instruction later inside
hash_table_search(), so logging before the lookup captures the stack of the
thread using the freed submit - and does so without needing a core dump at all
(the app may exit cleanly via the wine/TEB fault instead of SEGV'ing).

A diagnostic, not a fix: nothing about the teardown or the lookup changes.

usage: mesa-instrument-submit-free.py <path to freedreno_ringbuffer_sp.c>
"""
import sys

HELPER = '''
/* --- temporary diagnostic: record submit teardown and later use ------------
 * Active only when FD_FREE_LOG points at a writable file. The teardown and the
 * lookup below are unchanged; this only observes them.
 */
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <unistd.h>
#include <sys/syscall.h>
#include <unwind.h>

#define FD_FREE_RING 64

static int fd_free_log_fd = -1;
static struct { void *submit; void *bo_table; } fd_free_ring[FD_FREE_RING];
static int fd_free_ring_n;

static _Unwind_Reason_Code
fd_free_log_cb(struct _Unwind_Context *ctx, void *arg)
{
   struct fd_free_log_state { uintptr_t *ips; int *n; } *st = arg;

   if (*st->n < 32)
      st->ips[(*st->n)++] = _Unwind_GetIP(ctx);

   return _URC_NO_REASON;
}

static void
fd_free_log(const char *what, void *submit, void *bo_table)
{
   if (fd_free_log_fd == -1) {
      const char *p = getenv("FD_FREE_LOG");
      fd_free_log_fd = p ? open(p, O_WRONLY | O_CREAT | O_APPEND, 0644) : -2;
   }
   if (fd_free_log_fd < 0)
      return;

   uintptr_t ips[32];
   int n = 0;
   struct fd_free_log_state { uintptr_t *ips; int *n; } st = { ips, &n };

   _Unwind_Backtrace(fd_free_log_cb, &st);

   char buf[512];
   int len = snprintf(buf, sizeof(buf), "%s tid=%ld submit=%p bo_table=%p n=%d",
                      what, (long)syscall(SYS_gettid), submit, bo_table, n);
   if (len > 0)
      write(fd_free_log_fd, buf, len);
   for (int i = 0; i < n; i++) {
      len = snprintf(buf, sizeof(buf), " %lx", (unsigned long)ips[i]);
      if (len > 0)
         write(fd_free_log_fd, buf, len);
   }
   write(fd_free_log_fd, "\\n", 1);
}

static void
fd_free_note_free(void *submit, void *bo_table)
{
   fd_free_ring[fd_free_ring_n % FD_FREE_RING].submit = submit;
   fd_free_ring[fd_free_ring_n % FD_FREE_RING].bo_table = bo_table;
   fd_free_ring_n++;
   if (fd_free_ring_n > FD_FREE_RING)
      fd_free_ring_n = FD_FREE_RING;
}

/* Called immediately before the submit bo-table is searched: if this submit
 * has already been destroyed, the lookup that follows is a use-after-free.
 * Log it once, then forget the entry so a legitimate reuse is not reported.
 */
static void
fd_free_check_use(void *submit, void *bo)
{
   for (int i = 0; i < fd_free_ring_n; i++) {
      if (fd_free_ring[i].submit != submit)
         continue;
      fd_free_log("USE", submit, bo);
      fd_free_ring[i].submit = NULL;
      fd_free_ring[i].bo_table = NULL;
      return;
   }
}

'''

INC_ANCHOR = '#include "freedreno_ringbuffer_sp.h"\n'
FREE_ANCHOR = 'static void\nfd_submit_sp_destroy(struct fd_submit *submit)\n{\n'
FREE_BODY = '   struct fd_submit_sp *fd_submit = to_fd_submit_sp(submit);\n'
FREE_CALL = FREE_BODY + '\n   fd_free_log("FREE", submit, fd_submit->bo_table);\n   fd_free_note_free(submit, fd_submit->bo_table);\n'
USE_ANCHOR = '      entry = _mesa_hash_table_search_pre_hashed(submit->bo_table, hash, bo);\n'
USE_CALL = '      fd_free_check_use(submit, bo);\n' + USE_ANCHOR


def main():
    path = sys.argv[1]
    src = open(path).read()
    if 'fd_free_log' in src:
        print('mesa-instrument-submit-free: already instrumented')
        return 0
    if FREE_ANCHOR not in src:
        print('mesa-instrument-submit-free: fd_submit_sp_destroy anchor missing', file=sys.stderr)
        return 1
    if FREE_BODY not in src:
        print('mesa-instrument-submit-free: destroy body anchor missing', file=sys.stderr)
        return 1
    if src.count(USE_ANCHOR) != 1:
        print('mesa-instrument-submit-free: use anchor not unique (%d)' % src.count(USE_ANCHOR),
              file=sys.stderr)
        return 1

    # the helper must be defined before check_append_bo() (line ~68) as well as
    # before fd_submit_sp_destroy(), so insert it right after the include block.
    if INC_ANCHOR not in src:
        print('mesa-instrument-submit-free: include anchor missing', file=sys.stderr)
        return 1

    src = src.replace(INC_ANCHOR, INC_ANCHOR + HELPER, 1)

    start = src.index(FREE_ANCHOR) + len(FREE_ANCHOR)
    pos = src.index(FREE_BODY, start)
    src = src[:pos] + FREE_CALL + src[pos + len(FREE_BODY):]

    src = src.replace(USE_ANCHOR, USE_CALL, 1)

    open(path, 'w').write(src)
    print('mesa-instrument-submit-free: instrumented', path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
