#!/usr/bin/env python3
"""Fix 2: every ringbuffer pins its submit for the ring's lifetime.

freedreno's `fd_submit` owns the two BO hash tables and the ring slab pool, and
`fd_submit_sp_destroy()` frees all of that on *any* last-unref of the submit -
not only from the batch's `cleanup_submit()`.  Meanwhile Mesa's threaded-context
worker can still be executing recorded driver calls that walk a ring created
from that submit (`fd_ringbuffer_sp_attach_bo_nonobj()` ->
`check_append_bo(submit->bo_table)` -> SIGSEGV in `hash_table_search()` on
'gdrv0'; Eden Crafters 2570210 on Armada Proton/FEX).  Leaking the submit
removes every crash; deferring only the batch teardown (see
tools/mesa-fix-teardown-defer.py) is not enough.

This patch makes `fd_submit_sp_new_ringbuffer()` take a reference on the submit
and `fd_ringbuffer_sp_destroy()` drop it, so a live ring keeps the submit (and
with it the hash tables and the ring pool) alive - for *every* last-unref path.

The submit holds references to its own `primary` and `suballoc_ring`, which
would otherwise form a reference cycle (the submit would never be freed, and
freeing it would recurse into `fd_submit_del()` with a zero refcount).  Those
two are therefore unpinned just before the submit releases them.

Usage:  tools/mesa-fix-submit-pin.py /path/to/mesa-26.3.1
"""

import sys

EDITS = [
    # 1. take the pin in the ring constructor
    ("""   fd_ring->base.refcnt = 1;

   if (flags & FD_RINGBUFFER_STREAMING) {
""",
     """   fd_ring->base.refcnt = 1;

      /* nativizer fix: pin the submit for the lifetime of this ring, so a
       * submit (with the BO hash tables and ring pool it owns) cannot be
       * destroyed while another thread - e.g. the threaded-context worker
       * emitting relocations - can still reach it through this ring.
       */
      fd_ring->pins_submit = true;
      fd_submit_ref(submit);

   if (flags & FD_RINGBUFFER_STREAMING) {
"""),
    # 2. undo the pin if construction fails
    ("""   if (!fd_ringbuffer_sp_init(fd_ring, size, flags))
      return NULL;
""",
     """   if (!fd_ringbuffer_sp_init(fd_ring, size, flags)) {
      if (fd_ring->pins_submit) {
         fd_ring->pins_submit = false;
         fd_submit_del(submit);
      }
      return NULL;
   }
"""),
    # 3. drop the pin when the ring dies (after the slab_free, which needs the submit)
    ("""      slab_free(&to_fd_submit_sp(submit)->ring_pool, fd_ring);
""",
     """      slab_free(&to_fd_submit_sp(submit)->ring_pool, fd_ring);

      /* nativizer fix: release the pin taken in fd_submit_sp_new_ringbuffer();
       * this may be the submit's last reference, so it has to happen after the
       * ring was given back to the pool above.
       */
      if (fd_ring->pins_submit) {
         fd_ring->pins_submit = false;
         fd_submit_del(submit);
      }
"""),
    # 4. break the submit <-> suballoc-ring cycle
    ("""   if (fd_submit->suballoc_ring)
      fd_ringbuffer_del(fd_submit->suballoc_ring);
""",
     """   if (fd_submit->suballoc_ring) {
      /* nativizer fix: break the submit <-> ring reference cycle (the ring
       * pins the submit; see fd_submit_sp_new_ringbuffer).
       */
      fd_ringbuffer_sp_unpin_submit(fd_submit->suballoc_ring);
      fd_ringbuffer_del(fd_submit->suballoc_ring);
   }
"""),
]

PIN_FIELD = ("""   struct fd_bo *ring_bo;
};
FD_DEFINE_CAST(fd_ringbuffer, fd_ringbuffer_sp);
""",
             """   struct fd_bo *ring_bo;

   /* nativizer fix: this ring holds a reference on u.submit (see
    * fd_submit_sp_new_ringbuffer); pinned=false means the submit is destroying
    * this ring itself, which breaks the reference cycle.
    */
   bool pins_submit;
};
FD_DEFINE_CAST(fd_ringbuffer, fd_ringbuffer_sp);

/* nativizer fix: clear the pin on a ring the submit is destroying itself. */
static inline void
fd_ringbuffer_sp_unpin_submit(struct fd_ringbuffer *ring)
{
   to_fd_ringbuffer_sp(ring)->pins_submit = false;
}
""")

# the submit drops its own primary ring in freedreno_ringbuffer.c
PRIMARY = ("""   if (submit->primary)
      fd_ringbuffer_del(submit->primary);
""",
           """   if (submit->primary) {
      /* nativizer fix: break the submit <-> primary-ring reference cycle. */
      fd_ringbuffer_sp_unpin_submit(submit->primary);
      fd_ringbuffer_del(submit->primary);
   }
""")


def edit(path, old, new, what):
    t = open(path).read()
    n = t.count(old)
    if n != 1:
        print("ERROR %s: %s anchor found %dx" % (path.rsplit("/", 1)[-1], what, n))
        return False
    open(path, "w").write(t.replace(old, new, 1))
    print("ok:", what)
    return True


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    d = sys.argv[1].rstrip("/") + "/src/freedreno/drm/"
    sp_c, sp_h, rb_c = d + "freedreno_ringbuffer_sp.c", d + "freedreno_ringbuffer_sp.h", d + "freedreno_ringbuffer.c"

    if "--revert" in sys.argv:
        return 0

    if "pins_submit" in open(sp_c).read():
        print("already applied")
        return 0

    ok = True
    if "pins_submit" not in open(sp_h).read():
        ok = edit(sp_h, PIN_FIELD[0], PIN_FIELD[1], "pins_submit field + unpin helper")
    if not ok:
        return 1
    for i, (old, new) in enumerate(EDITS, 1):
        if not edit(sp_c, old, new, "edit %d" % i):
            return 1
    if not edit(rb_c, PRIMARY[0], PRIMARY[1], "primary unpin"):
        return 1
    # fd_ringbuffer.c needs the _sp header for the inline unpin helper
    t = open(rb_c).read()
    if "freedreno_ringbuffer_sp.h" not in t:
        anchor = '#include "freedreno_priv.h"\n'
        if anchor not in t:
            print("ERROR: no include anchor in freedreno_ringbuffer.c")
            return 1
        open(rb_c, "w").write(t.replace(anchor, anchor + '#include "freedreno_ringbuffer_sp.h"\n', 1))
        print("ok: include")
    print("applied submit-pin fix (fix 2) - rebuild needed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
