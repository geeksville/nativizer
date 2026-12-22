#!/bin/bash
set -e
R=/var/home/armada
podman run --rm -v "$R:/w:Z" -w /w registry.fedoraproject.org/fedora:44 bash -c "
  set -e
  dnf -y --setopt=install_weak_deps=False install gcc mesa-libGL-devel libglvnd-devel libX11-devel >/dev/null
  cc -O2 -g -Wall -Wextra -o repro repro.c -lGL -lX11 -lpthread
"
echo REPRO-BUILD-OK
ls -l $R/repro
