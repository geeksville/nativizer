#!/bin/sh
# Run the reproducer in the configuration that triggers the bug: the threaded
# context (MESA_GLTHREAD=true) with the tc worker enabled (GALLIUM_THREAD=1).
#
#   exit 0    survived  -> the fix works / the race did not happen
#   exit 139  SIGSEGV   -> reproduce the bug (crash in hash_table_search on gdrv0)
#
# usage: ./run.sh [--iters N] [--fbos N] [--threads N] [--seconds N]
set -e
[ -x ./repro ] || ./build.sh
[ $# -eq 0 ] && set -- --seconds 120
MESA_GLTHREAD=true GALLIUM_THREAD=1 exec ./repro "$@"
