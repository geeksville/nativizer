#!/bin/bash
# Full-trace GL call histogram + per-frame call counts (slow: dumps the whole 311 MB trace).
A=/var/home/armada/apitrace-build/apitrace/build/apitrace
cd /var/home/armada/eden-trace || exit 1
rm -f full-fns.txt full-perframe.txt
"$A" dump app.trace 2>/dev/null | awk "{ if (\$2 ~ /SwapBuffers/) { fr++; pf[int(c/100)]++; c=0 } else { c++; fn[\$2]++ } } END { for (k in pf) printf \"%d\t%d\n\", k, pf[k] > \"full-perframe.txt\"; for (k in fn) printf \"%d\t%s\n\", k, fn[k] > \"full-fns.txt\" }"
echo TRACE-HIST-DONE
