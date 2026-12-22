#!/bin/bash
# CLEAN FIX: revert the leaky test edit, then give the batch an extra submit
# reference that is released in the (already deferred) cleanup_submit().
set -uo pipefail
D=/var/home/armada/eden-diag
MB=/var/home/armada/mesa-build/mesa-26.3.1/src/gallium/drivers/freedreno
DST=/var/home/armada/mesa-sym/mesa-26.3.1/src/gallium/drivers/freedreno
# 1. revert the leaky test patch (known-good fix-1 version from the ~/mesa-build tree)
for f in freedreno_batch.c freedreno_batch.h freedreno_context.c freedreno_context.h; do
    cp -f "$MB/$f" "$DST/$f"
done
grep -c "VARIANT TEST" "$DST/freedreno_batch.c" || true
python3 - <<PY
p='$DST/freedreno_batch.c'
t=open(p).read()
assert 'VARIANT TEST' not in t
# (1) the batch holds its submit until its own (deferred) teardown
old1='   batch->submit = fd_submit_new(ctx->pipe);\n'
new1=(old1 +
  '   /* Hold the submit until this batch deferred teardown: the driver in-flight\n'
  '    * (submit-queue) reference is dropped by the flush job callback, which does\n'
  '    * not know whether the threaded-context worker still has recorded calls\n'
  '    * referencing this batch submit.\n'
  '    */\n   fd_submit_ref(batch->submit);\n')
assert t.count(old1)==1, t.count(old1)
t=t.replace(old1,new1,1)
# (2) release both references in the deferred cleanup
old2='   fd_submit_del(batch->submit);\n   batch->submit = NULL;\n'
new2=('   /* Two references: the one fd_submit_new() gave us and the one taken in\n'
  '    * fd_batch_create_subpass(); both are released here, i.e. after the driver\n'
  '    * flush that runs this deferred teardown.\n'
  '    */\n   fd_submit_del(batch->submit);\n   fd_submit_del(batch->submit);\n   batch->submit = NULL;\n')
assert t.count(old2)==1, t.count(old2)
t=t.replace(old2,new2,1)
open(p,'w').write(t)
print('clean fix applied to freedreno_batch.c')
PY
grep -n "fd_submit_ref(batch->submit)\|fd_submit_del(batch->submit)" "$DST/freedreno_batch.c"
bash "$D/mesa-sym-build.sh"
echo "build rc=$?"
cp -f /var/home/armada/mesa-sym/symbolised-libgallium-26.3.1.so /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
sha256sum /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
