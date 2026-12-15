#!/usr/bin/env python3
"""Fix 1 (deferred teardown) for the freedreno tc-worker race.

freedreno frees a batch's rings + submit (with its BO hash tables) in
__fd_batch_destroy_locked(), which can run on the app thread while the
threaded-context worker still emits relocations through those rings
(fd_ringbuffer_sp_attach_bo_nonobj -> check_append_bo(submit->bo_table) ->
SIGSEGV in hash_table_search() on 'gdrv0').  Eden Crafters 2570210 on Armada
Proton/FEX; leaking the submit+tables removes every crash.

Rejected attempt (tools/mesa-fix-teardown.py): drain via the *frontend* flush at
teardown - that path is re-entrant with batch maintenance and on device gave an
instant GLFW/GL "failed to clear current context" plus an early crash.

This patch defers: the destroy still unlinks the batch from the cache, but
queues the tail (rings, subpasses, submit, free) on ctx->deferred_batches when
the context is threaded; the queue drains at the top of fd_context_flush()
(tc worker: earlier calls already ran; sync flush: tc_sync() ran everything).

Usage:  tools/mesa-fix-teardown-defer.py /path/to/mesa-26.3.1 [--revert]
"""

import sys

DEFER = '''/* Queue this batch's teardown for the next driver flush: freeing its rings and
 * its submit here races the threaded-context worker, which may still be
 * emitting relocations through them. */
void
fd_batch_defer_cleanup(struct fd_context *ctx, struct fd_batch *batch)
{
   simple_mtx_lock(&ctx->deferred_lock);
   list_addtail(&batch->deferred_node, &ctx->deferred_batches);
   simple_mtx_unlock(&ctx->deferred_lock);
}

/* Free the batches queued by fd_batch_defer_cleanup(): at this point every
 * recorded driver call that could reference them has been executed. */
void
fd_batch_flush_deferred(struct fd_context *ctx)
{
   struct list_head list;

   if (list_is_empty(&ctx->deferred_batches))
      return;

   simple_mtx_lock(&ctx->deferred_lock);
   list_replace(&ctx->deferred_batches, &list);
   list_inithead(&ctx->deferred_batches);
   simple_mtx_unlock(&ctx->deferred_lock);

   list_for_each_entry_safe (struct fd_batch, batch, &list, deferred_node) {
      list_del(&batch->deferred_node);
      __fd_batch_destroy_tail(batch);
   }
}

'''

DEFER_CALL = """   if (ctx->tc) {
      /* The threaded-context worker may still be emitting relocations through
       * this batch's rings; free them on the next driver flush instead. */
      fd_batch_defer_cleanup(ctx, batch);
      fd_screen_lock(ctx->screen);
      return;
   }

   __fd_batch_destroy_tail(batch);
"""


def edit(path, old, new):
    t = open(path).read()
    n = t.count(old)
    if n != 1:
        print("ERROR %s: anchor found %dx" % (path, n))
        return False
    open(path, "w").write(t.replace(old, new, 1))
    print("ok:", path.rsplit("/", 1)[-1])
    return True


def strip_old_attempt(bc):
    lines = open(bc).read().split("\n")
    out, i, dropped = [], 0, 0
    while i < len(lines):
        if "fd_batch_tc_barrier" in lines[i] and "struct fd_batch *batch" in lines[i]:
            while out and (out[-1].strip().startswith(("*", "/")) or not out[-1].strip()):
                out.pop()
            while i < len(lines) and lines[i] != "}":
                i += 1
            i += 1
            out.append("")
            dropped += 1
            continue
        if "fd_batch_tc_barrier(batch);" in lines[i]:
            while out and (out[-1].strip().startswith("*") or not out[-1].strip()):
                out.pop()
            i += 1
            continue
        out.append(lines[i])
        i += 1
    if dropped:
        print("removed rejected flush-based drain")
    open(bc, "w").write("\n".join(out))


def split_destroy(bc):
    lines = open(bc).read().split("\n")
    i_clean = next(i for i, l in enumerate(lines) if l.strip() == "cleanup_submit(batch);")
    i_free = next(i for i, l in enumerate(lines) if l.strip() == "free(batch);")
    i_fn = next(i for i, l in enumerate(lines) if l == "__fd_batch_destroy_locked(struct fd_batch *batch)")
    if not (i_fn < i_clean < i_free):
        print("ERROR: unexpected layout")
        return False
    tail = lines[i_clean:i_free + 1]
    helper = ("static void __fd_batch_destroy_tail(struct fd_batch *batch);\n\n" + DEFER +
              "static void\n__fd_batch_destroy_tail(struct fd_batch *batch)\n{\n" + "\n".join(tail) + "\n}\n")
    lines[i_clean:i_free + 1] = DEFER_CALL.split("\n")[:-1]
    lines.insert(i_fn - 1, helper)
    open(bc, "w").write("\n".join(lines))
    print("ok: freedreno_batch.c (destroy split)")
    return True


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = sys.argv[1].rstrip("/")
    d = root + "/src/gallium/drivers/freedreno/"
    bc, bh = d + "freedreno_batch.c", d + "freedreno_batch.h"
    ch, cc = d + "freedreno_context.h", d + "freedreno_context.c"

    if "--revert" in sys.argv:
        for p in (bc, cc):
            t = open(p).read()
            open(p, "w").write(t.replace(DEFER, "").replace(DEFER_CALL, "   cleanup_submit(batch);\n"))
        print("reverted")
        return 0

    strip_old_attempt(bc)
    if not split_destroy(bc):
        return 1
    ok = edit(bh, "void __fd_batch_destroy_locked(struct fd_batch *batch);",
              "void fd_batch_defer_cleanup(struct fd_context *ctx, struct fd_batch *batch);\n"
              "void fd_batch_flush_deferred(struct fd_context *ctx);\n\n"
              "void __fd_batch_destroy_locked(struct fd_batch *batch);")
    ok &= edit(bh, "   unsigned idx; /* index into cache->batches[] */",
               "   unsigned idx; /* index into cache->batches[] */\n\n"
               "   /* batches whose teardown is deferred to a driver flush. */\n"
               "   struct list_head deferred_node;")
    ok &= edit(ch, "   struct threaded_context *tc;",
               "   struct threaded_context *tc;\n\n"
               "   /* \"fix 1\": batches freed on the next driver flush. */\n"
               "   struct list_head deferred_batches;\n"
               "   simple_mtx_t deferred_lock;")
    ok &= edit(cc, "   list_inithead(&ctx->hw_active_queries);",
               "   list_inithead(&ctx->hw_active_queries);\n"
               "   list_inithead(&ctx->deferred_batches);\n"
               '   simple_mtx_init(&ctx->deferred_lock, "fd_batch_defer");')
    # fd_bc_last_batch(ctx) also appears elsewhere, so locate the flush function first
    lines = open(cc).read().split("\n")
    i0 = next(k for k, l in enumerate(lines) if l.startswith("fd_context_flush(struct pipe_context"))
    j = next(k for k in range(i0, i0 + 40)
             if lines[k].strip() == "struct fd_batch *batch = fd_bc_last_batch(ctx);")
    lines[j:j + 1] = ["   struct fd_batch *batch;",
                      "",
                      "   /* Release batches whose teardown was deferred (see fd_batch_defer_cleanup). */",
                      "   fd_batch_flush_deferred(ctx);",
                      "",
                      "   batch = fd_bc_last_batch(ctx);"]
    open(cc, "w").write("\n".join(lines))
    print("ok: freedreno_context.c (flush drain)")
    if not ok:
        return 1
    print("applied deferred-teardown fix to", root)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# NOTE (2026-12-15): this script is NOT yet sufficient as-is - on the device three
# placement fixes had to be made by hand, so fix them here before reusing it:
#   1. the DEFER helper block must be inserted *before* the `void` line of
#      __fd_batch_destroy_locked(), otherwise that `void` prefixes the helper;
#   2. `struct list_head deferred_node;` must be added to `struct fd_batch`
#      (freedreno_batch.h);
#   3. `static void __fd_batch_destroy_tail(struct fd_batch *batch);` must be
#      forward-declared before fd_batch_flush_deferred() uses it.
# The tree on the device (~/mesa-build/mesa-26.3.1) already has all three.
# Status: on its own it builds and runs but does not fix the crash (merging it onto a
# pristine tree also needs the deferred_node field and the __fd_batch_destroy_tail
# forward declaration added). Combined with tools/mesa-fix-submit-pin.py the crash is
# fixed on device - doc/plans/eden-fex-crash.md §17.5.
