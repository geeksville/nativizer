#!/bin/sh
# Build the freedreno threaded-context submit/ring UAF reproducer.
# Needs EGL + GLES2 headers (Debian/Ubuntu: libegl1-mesa-dev libgles2-mesa-dev).
set -e

CC=${CC:-cc}
CFLAGS=${CFLAGS:--O2 -g -Wall -Wextra}
out=${1:-repro}

$CC $CFLAGS -o "$out" repro.c -lEGL -lGLESv2 -lpthread
echo "built ./$out"
