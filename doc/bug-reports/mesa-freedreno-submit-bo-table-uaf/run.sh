#!/bin/sh
# Run the reproducer in the configuration that triggers the bug: one window on
# the X11/Xwayland display (GLX - what the game's GLFW uses), with the threaded
# context and its tc worker enabled.
#
#   exit 0    survived               -> no crash
#   exit 139  SIGSEGV in hash_table_search() on gdrv0 -> the reported bug
#   exit 134  malloc() abort         -> the *other* symptom (see README)
#
# usage: ./run.sh [--seconds N] [--fbos N] [--churn-threads N] [--no-tex]
#                 [--no-swap] [--single-thread] [--pbuffer] [--finish-every N]
#
#   DISPLAY=:0 ./run.sh                     # windowed, 60 s (default)
#   MESA_LIB=$HOME/mesa-fix-test ./run.sh   # test a specific libgallium build
#   ./run.sh --pbuffer --no-swap --no-tex   # headless churn only (any display)
set -e
[ -x ./repro ] || ./build.sh
[ $# -eq 0 ] && set -- --seconds 60

DISPLAY=${DISPLAY:-:0}
export DISPLAY

if [ -n "${MESA_LIB:-}" ]; then
    LD_LIBRARY_PATH="$MESA_LIB:${LD_LIBRARY_PATH:-}"
    export LD_LIBRARY_PATH
    echo "[run.sh] libgallium under test: $MESA_LIB"
fi

MESA_GLTHREAD=true GALLIUM_THREAD=1 exec ./repro "$@"
