#!/usr/bin/env python3
"""Apply the "fix 1" deferral patch to a Mesa tree (freedreno, tc worker race).

Bug: freedreno tears a batch down (its ringbuffers + the submit with its two
hash tables) while Mesa's threaded-context worker is still executing recorded
driver calls that emit relocations through those rings
(fd_ringbuffer_sp_attach_bo_nonobj() -> check_append_bo(submit->bo_table)).
Symptom: SIGSEGV in hash_table_search() on the tc worker ('gdrv0'), reproduced
with Eden Crafters (Steam 2570210) under Armada's Proton/FEX stack.  A leaked
submit+tables removes every crash, so the teardown must be deferred/fenced
against the worker.

Fix: drain the tc queue before the rings/submit are freed.  The window is
exactly right in __fd_batch_destroy_locked(): it drops screen->lock before
calling cleanup_submit(), and that lock must NOT be held while we wait for the
worker (the worker takes it itself, so waiting under it would deadlock).  A
synchronous flush (no PIPE_FLUSH_ASYNC) makes threaded_context tc_sync() the
queue - waiting for the worker - and then run the driver flush inline.

Usage:  tools/mesa-fix-teardown.py /path/to/mesa-26.3.1 [--revert]
"""

import sys

HELPER = '''/**
 * nativizer "fix 1": make sure the threaded-context worker is done with the
 * recorded driver calls that can still reference this batch's ringbuffers and
 * its submit before __fd_batch_destroy_locked() frees them.
 *
 * The tc queue can still hold calls (queued, or in the not-yet-flushed batch)
 * that emit relocations through this batch's rings.  Freeing or recycling them
 * under the worker is a use-after-free, seen as a crash in hash_table_search()
 * from fd_ringbuffer_sp_attach_bo_nonobj() on the tc worker thread.
 *
 * Must be called with screen->lock NOT held (the worker takes that lock).
 * A non-async flush tc_sync()s the queue - waiting for the worker - and then
 * runs the driver flush inline, so afterwards nothing can still touch what we
 * are about to free.
 */
static void
fd_batch_tc_barrier(struct fd_batch *batch)
{
   struct fd_context *ctx = batch->ctx;
   struct threaded_context *tc = ctx->tc;

   if (!tc)
      return;

   /* A non-async flush makes threaded_context tc_sync(): it waits for the last
    * queued batch and then executes the unflushed calls directly, so when this
    * returns every recorded driver call has been executed.  (No fence is
    * needed - we only care that the worker is done.) */
   tc->base.flush(&tc->base, NULL, 0);
}

'''

ANCHOR = """   _mesa_set_destroy(batch->resources, NULL);

   fd_screen_unlock(ctx->screen);
"""
REPLACED = """   _mesa_set_destroy(batch->resources, NULL);

   fd_screen_unlock(ctx->screen);

   /* nativizer "fix 1": the tc worker must be done with this batch before the
    * rings and submit below are freed (see fd_batch_tc_barrier). */
   fd_batch_tc_barrier(batch);
"""

INCLUDE = '#include "util/u_threaded_context.h"\n'


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2

    root = sys.argv[1].rstrip("/")
    revert = "--revert" in sys.argv
    path = f"{root}/src/gallium/drivers/freedreno/freedreno_batch.c"

    with open(path) as f:
        text = f.read()

    applied = "fd_batch_tc_barrier" in text

    if revert:
        if not applied:
            print("not applied; nothing to revert")
            return 0
        text = text.replace(HELPER, "")
        text = text.replace(REPLACED, ANCHOR)
        with open(path, "w") as f:
            f.write(text)
        print("reverted")
        return 0

    if applied:
        print("already applied")
        return 0

    if text.count(ANCHOR) != 1:
        print(f"ERROR: anchor found {text.count(ANCHOR)} times, expected 1")
        return 1
    if "u_threaded_context.h" not in text:
        # needed for struct threaded_context / &tc->base
        marker = '#include "freedreno_context.h"\n'
        if marker not in text:
            print("ERROR: no include anchor found")
            return 1
        text = text.replace(marker, marker + INCLUDE, 1)

    helper_at = text.index("void\n__fd_batch_destroy_locked")
    text = text[:helper_at] + HELPER + text[helper_at:]
    text = text.replace(ANCHOR, REPLACED, 1)

    with open(path, "w") as f:
        f.write(text)

    print("applied fd_batch_tc_barrier to", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
