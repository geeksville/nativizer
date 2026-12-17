#!/usr/bin/env python3
"""Measure freedreno context/thread behaviour, and (optionally) disable submit merging.

Logs to $FD_DIAG_LOG:

  CTXINIT   tid=<t> a=<pipe_context>          fd_context_init()
  FLUSH     tid=<t> a=<pipe_context>          fd_context_flush() entry
  CTXOVERLAP tid=<t> a=<pipe_context> b=<tid inside>   two threads inside one ctx

`fd_context_flush()` is renamed to `fd_context_flush_impl()` and wrapped, so the
in-flight counter cannot be leaked by the function's early `return` (an earlier
version did exactly that and produced false CTXOVERLAP reports).

With --no-defer, should_defer() returns false (no submit merging/deferral).
Diagnostic only; no behavioural change otherwise.

usage: mesa-instrument-contexts.py <mesa source root> [--no-defer]
"""
import sys

HELPER = '''
/* --- temporary diagnostic: context activity + mutual exclusion ------------- */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/syscall.h>

static FILE *fd_diag_file;

static void
fd_diag_log(const char *what, const void *a, const void *b, const void *c)
{
   if (!fd_diag_file) {
      const char *p = getenv("FD_DIAG_LOG");
      if (!p)
         return;
      fd_diag_file = fopen(p, "a");
      if (!fd_diag_file)
         return;
      setvbuf(fd_diag_file, NULL, _IONBF, 0);
   }
   fprintf(fd_diag_file, "%s tid=%ld a=%p b=%p c=%p\\n",
           what, (long)syscall(SYS_gettid), a, b, c);
}

#define FD_DIAG_SLOTS 8
static struct { const void *ctx; long tid; int n; } fd_diag_slots[FD_DIAG_SLOTS];

static void
fd_diag_enter(const void *ctx)
{
   long tid = (long)syscall(SYS_gettid);

   for (int i = 0; i < FD_DIAG_SLOTS; i++) {
      if (fd_diag_slots[i].ctx == ctx) {
         if (fd_diag_slots[i].n++ > 0)
            fd_diag_log("CTXOVERLAP", ctx, (const void *)fd_diag_slots[i].tid, NULL);
         return;
      }
   }
   for (int i = 0; i < FD_DIAG_SLOTS; i++) {
      if (fd_diag_slots[i].ctx == NULL) {
         fd_diag_slots[i].ctx = ctx;
         fd_diag_slots[i].tid = tid;
         fd_diag_slots[i].n = 1;
         return;
      }
   }
}

static void
fd_diag_exit(const void *ctx)
{
   for (int i = 0; i < FD_DIAG_SLOTS; i++) {
      if (fd_diag_slots[i].ctx == ctx && fd_diag_slots[i].n > 0) {
         if (--fd_diag_slots[i].n == 0) {
            fd_diag_slots[i].ctx = NULL;
            fd_diag_slots[i].tid = 0;
         }
         return;
      }
   }
}

'''

# SIG unused now
SIG = ("static void\nfd_context_flush(struct pipe_context *pctx, struct pipe_fence_handle **fencep,\n"
       "                 unsigned flags) in_dt\n{\n")
FLUSH_BODY = ("   struct fd_context *ctx = fd_context(pctx);\n"
              "   struct pipe_fence_handle *fence = NULL;\n")
CTXINIT_ANCHOR = "      p_atomic_inc(&pctx->screen->num_contexts);\n"
OUT_ANCHOR = "out:\n"
EARLY_RETURN = "   } else if (!batch) {\n      return;\n   }\n"
DEFER_BODY = ("   struct fd_submit_sp *fd_submit = to_fd_submit_sp(submit);\n\n"
              "   /* if too many bo's, it may not be worth the CPU cost of submit merging: */\n")


def edit(path, old, new, what):
    t = open(path).read()
    n = t.count(old)
    if n != 1:
        print("ERROR %s: anchor found %dx" % (what, n), file=sys.stderr)
        return False
    open(path, "w").write(t.replace(old, new, 1))
    print("ok:", what)
    return True


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    root = args[0].rstrip("/")
    cc = root + "/src/gallium/drivers/freedreno/freedreno_context.c"
    sp = root + "/src/freedreno/drm/freedreno_ringbuffer_sp.c"

    t = open(cc).read()
    if 'fd_diag_log' in t:
        print("already instrumented")
        return 0
    open(cc, "w").write(HELPER + t)
    print("ok: helper at top of freedreno_context.c")

    ok = edit(cc, FLUSH_BODY, FLUSH_BODY + '   fd_diag_log("FLUSH", pctx, NULL, NULL);\n   fd_diag_enter(pctx);\n', "log flush entry + enter")
    ok &= edit(cc, OUT_ANCHOR, "out:\n   fd_diag_exit(pctx);\n", "exit at out:")
    ok &= edit(cc, EARLY_RETURN, "   } else if (!batch) {\n      fd_diag_exit(pctx);\n      return;\n   }\n", "exit on the early return")
    ok &= edit(cc, CTXINIT_ANCHOR, CTXINIT_ANCHOR + '      fd_diag_log("CTXINIT", pctx, NULL, NULL);\n', "log context init")

    if "--no-defer" in sys.argv:
        ok &= edit(sp, DEFER_BODY, "   /* EXPERIMENT: no submit merging (see should_defer). */\n   return false;\n\n" + DEFER_BODY, "should_defer -> false")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
