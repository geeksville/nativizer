#!/usr/bin/env python3
"""Experiment A'': make the FLUSH PATH stop deciding the submit's lifetime.

Applied to a pristine tree plus the FREE/USE instrumentation, with one change:

  * fd_submit_sp_flush_cleanup() no longer drops the reference taken in
    fd_submit_sp_flush() - that reference is handed to the batch teardown;
  * cleanup_submit() releases it (and its own) when the batch dies, via
    fd_submit_sp_release_flush_ref().

No deferred teardown, no ring pins. If this survives, the bug is the flush-path
release ordering and a caller/tc-side fence is the natural fix; if it crashes,
the batch teardown itself is still too early.

usage: mesa-exp-flush-ref.py <mesa source root>
"""
import sys

DECL_ANCHOR = "struct fd_submit *fd_submit_new(struct fd_pipe *pipe);\n"
DECL_NEW = DECL_ANCHOR + (
    "\n/* EXPERIMENT A'': release the reference the flush job took, from the batch\n"
    " * teardown (see fd_submit_sp_flush_cleanup).\n */\n"
    "void fd_submit_sp_release_flush_ref(struct fd_submit *submit);\n"
)

FLAG_ANCHOR = "   /* maps fd_bo to idx in bos table: */\n"
FLAG_NEW = ("   /* EXPERIMENT A'': the flush job handed its reference to the batch teardown */\n"
            "   bool flush_ref_held;\n\n" + FLAG_ANCHOR)

CLEANUP_OLD = "   struct fd_submit *submit = job;\n   fd_submit_del(submit);\n}\n"
CLEANUP_NEW = (
    "   struct fd_submit *submit = job;\n\n"
    "   /* EXPERIMENT A'': do not drop the reference here. The flush queue must not\n"
    "    * decide this submit lifetime while recorded driver work may still\n"
    "    * reference it; the batch teardown releases it instead.\n"
    "    */\n"
    "   (void)submit;\n"
    "}\n\n"
    "/* EXPERIMENT A'': release the reference taken in fd_submit_sp_flush(), which\n"
    " * the flush job used to drop. */\n"
    "void\n"
    "fd_submit_sp_release_flush_ref(struct fd_submit *submit)\n"
    "{\n"
    "   struct fd_submit_sp *fd_submit = to_fd_submit_sp(submit);\n\n"
    "   if (!fd_submit->flush_ref_held)\n"
    "      return;\n\n"
    "   fd_submit->flush_ref_held = false;\n"
    "   fd_submit_del(submit);\n"
    "}\n"
)

TAKE_ANCHOR = "   list_addtail(&fd_submit_ref(submit)->node, &dev->deferred_submits);\n"
TAKE_NEW = TAKE_ANCHOR + "   to_fd_submit_sp(submit)->flush_ref_held = true;\n"

BATCH_OLD = "   fd_submit_del(batch->submit);\n   batch->submit = NULL;\n"
BATCH_NEW = (
    "   /* EXPERIMENT A'': also release the reference the flush job handed over. */\n"
    "   fd_submit_sp_release_flush_ref(batch->submit);\n"
    "   fd_submit_del(batch->submit);\n"
    "   batch->submit = NULL;\n"
)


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
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = sys.argv[1].rstrip("/")
    d = root + "/src/freedreno/drm/"
    sp, sph = d + "freedreno_ringbuffer_sp.c", d + "freedreno_ringbuffer_sp.h"
    rh = d + "freedreno_ringbuffer.h"
    bc = root + "/src/gallium/drivers/freedreno/freedreno_batch.c"

    ok = edit(sph, FLAG_ANCHOR, FLAG_NEW, "flush_ref_held field")
    ok &= edit(sp, CLEANUP_OLD, CLEANUP_NEW, "flush cleanup keeps the reference + release helper")
    ok &= edit(sp, TAKE_ANCHOR, TAKE_NEW, "mark the flush reference held")
    ok &= edit(rh, DECL_ANCHOR, DECL_NEW, "declare fd_submit_sp_release_flush_ref")
    ok &= edit(bc, BATCH_OLD, BATCH_NEW, "batch teardown releases both refs")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
