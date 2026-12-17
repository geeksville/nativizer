#!/bin/sh
# Build the freedreno threaded-context submit/ring UAF reproducer.
#
# Needs GLX + X11 + desktop-GL headers.  In a Fedora container:
#   dnf install -y gcc make mesa-libGL-devel libglvnd-devel libX11-devel
#
# usage: ./build.sh [output-name]
set -e

CC=${CC:-cc}
CFLAGS=${CFLAGS:--O2 -g -Wall -Wextra}
out=${1:-repro}

$CC $CFLAGS -o "$out" repro.c -lGL -lX11 -lpthread
echo "built ./$out"
