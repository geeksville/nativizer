#!/usr/bin/env python3
"""Diagnostic instrumentation: tag every submit teardown with the internal path that released it.

Context: an apitrace capture of the failing game showed the app is doing *no* resource deletion or
blitting at the point of failure, so the teardown that races the tc worker must come from the driver's
own machinery rather than from an app `glDelete*`.  This patch makes that visible: the existing FREE log
(in `fd_submit_sp_destroy()`) is changed to report the origin instead of a constant "FREE", with the
origin set immediately before each `fd_submit_del()` call site.

Tags:
  DEL_BATCH  - cleanup_submit() in freedreno_batch.c (batch teardown / batch-cache eviction)
  DEL_QUEUE  - fd_submit_sp_flush_cleanup() (the util_queue submit job dropping its reference)
  DEL_MSM    - the msm submit destroy path
  DEL_FREE   - any other path (not tagged)

Usage: mesa-instrument-teardown-origin.py <mesa tree>
"""
import os
import sys


def edit(path, old, new):
    with open(path) as f:
        src = f.read()
    if new in src:
        print('teardown-origin: already applied to', os.path.basename(path))
        return
    if old not in src:
        sys.exit('teardown-origin: anchor not found in %s:\n%s' % (path, old))
    with open(path, 'w') as f:
        f.write(src.replace(old, new, 1))
    print('teardown-origin: instrumented', os.path.basename(path))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    T = sys.argv[1]
    sp = os.path.join(T, 'src/freedreno/drm/freedreno_ringbuffer_sp.c')
    batch = os.path.join(T, 'src/gallium/drivers/freedreno/freedreno_batch.c')
    msm = os.path.join(T, 'src/freedreno/drm/msm/msm_ringbuffer_sp.c')

    # 1) the origin variable + name helper, and the FREE log carrying the origin
    edit(sp, 'static int fd_free_log_fd = -1;',
         'static int fd_free_log_fd = -1;\n'
         '\n'
         '/* DIAGNOSTIC: which internal path released the last reference of a submit.  Set immediately\n'
         ' * before each fd_submit_del() call site; read by the FREE log in fd_submit_sp_destroy(). */\n'
         'int fd_teardown_origin;\n'
         'static const char *\n'
         'fd_teardown_origin_name(void)\n'
         '{\n'
         '   switch (fd_teardown_origin) {\n'
         '   case 1: return "DEL_BATCH"; /* cleanup_submit() - batch teardown */\n'
         '   case 2: return "DEL_QUEUE"; /* fd_submit_sp_flush_cleanup() - submit-queue job */\n'
         '   case 3: return "DEL_MSM";   /* msm submit destroy */\n'
         '   default: return "DEL_FREE"; /* untagged */\n'
         '   }\n'
         '}\n')
    edit(sp, '   fd_free_log("FREE", submit, fd_submit->bo_table);',
         '   fd_free_log(fd_teardown_origin_name(), submit, fd_submit->bo_table);')
    edit(sp, '   fd_submit_del(submit);',
         '   { extern int fd_teardown_origin; fd_teardown_origin = 2; }\n'
         '   fd_submit_del(submit);')

    # 2) the batch-teardown path
    edit(batch, '   fd_submit_del(batch->submit);',
         '   { extern int fd_teardown_origin; fd_teardown_origin = 1; }\n'
         '   fd_submit_del(batch->submit);')

    # 3) the msm submit destroy path
    if os.path.exists(msm):
        edit(msm, '      fd_submit_del(submit);',
             '      { extern int fd_teardown_origin; fd_teardown_origin = 3; }\n'
             '      fd_submit_del(submit);')

    print('mesa-instrument-teardown-origin: applied to', T)
    return 0


if __name__ == '__main__':
    sys.exit(main())
