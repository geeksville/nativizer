#!/bin/bash
# Variant test: fix-1 (deferred batch teardown) from the known-good ~/mesa-build
# tree + a deliberately leaky "never free the submit from cleanup_submit()" to
# test whether the submit-free timing is the whole story. Instrumentation (FREE/
# USE logging) stays in, so the acceptance test is the USE counter.
set -uo pipefail
D=/var/home/armada/eden-diag
SRC=/var/home/armada/mesa-build/mesa-26.3.1/src/gallium/drivers/freedreno
DST=/var/home/armada/mesa-sym/mesa-26.3.1/src/gallium/drivers/freedreno
for f in freedreno_batch.c freedreno_batch.h freedreno_context.c freedreno_context.h; do
    cp -f "$SRC/$f" "$DST/$f"
    printf "%s: deferred=%s fdkeep=%s\n" "$f" "$(grep -c deferred "$DST/$f")" "$(grep -c FD_KEEP "$DST/$f")"
done
grep -n "fd_submit_del(batch->submit)" "$DST/freedreno_batch.c"
# test-only: keep the batch-submit reference (leaks submits until context teardown)
python3 - <<PY
p='$DST/freedreno_batch.c'
t=open(p).read()
old='   fd_submit_del(batch->submit);\n   batch->submit = NULL;\n'
new=('   /* VARIANT TEST (leaky on purpose): do not drop the batch submit reference\n'
     '    * here - the tc worker may still walk rings created from it. Bounded\n'
     '    * deferral would free it at the next driver flush; this tests whether\n'
     '    * the submit-free timing is the whole story.\n'
     '    */\n   batch->submit = NULL;\n')
assert t.count(old)==1, t.count(old)
open(p,'w').write(t.replace(old,new,1))
print('patched cleanup_submit (submit ref kept for the test)')
PY
bash "$D/mesa-sym-build.sh"
echo "build rc=$?"
cp -f /var/home/armada/mesa-sym/symbolised-libgallium-26.3.1.so /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
ls -la /var/home/armada/mesa-sym-run/libgallium-26.3.1.so; sha256sum /var/home/armada/mesa-sym-run/libgallium-26.3.1.so
