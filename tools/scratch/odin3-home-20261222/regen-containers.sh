#!/bin/bash
# Recreate the podman images that were used on odin3 for the 2026-12 device-side
# builds (Mesa/Wine/FEX/gdb work, doc/plans/eden-fex-crash.md). Run it ON odin3.
#
#   ssh odin3 'bash -s' < regen-containers.sh
#
# What was there on 2026-12-22 (~/.local/share/containers, 860 MB):
#   registry.fedoraproject.org/fedora:44   203 MB  base image, pulled
#   localhost/gdb:44                       464 MB  fedora:44 + `dnf -y install gdb`
#                                                  (eden-diag/attach-run.sh, and
#                                                   .clinerules/skills/target-container-build)
#   registry.fedoraproject.org/fedora:<none> 199 MB  dangling, predates this work
# The Fedora image is also what tools/mesa-sym-build.sh, eden-diag/*-build.sh and
# .clinerules/skills/target-container-build/scripts/build-libgallium.sh use; none
# of them need an image that was not pulled from the registry.
set -euo pipefail

podman pull registry.fedoraproject.org/fedora:44

# localhost/gdb:44: the image's own history is `FROM docker.io/library/fedora:44`
# plus `dnf -y install gdb`, which is exactly a run + commit.
podman rm -f gdb-build >/dev/null 2>&1 || true
podman run --name gdb-build registry.fedoraproject.org/fedora:44 dnf -y install gdb
podman commit gdb-build localhost/gdb:44
podman rm gdb-build

podman images
