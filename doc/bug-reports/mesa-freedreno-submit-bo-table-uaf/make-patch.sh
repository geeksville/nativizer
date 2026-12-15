#!/bin/sh
# Regenerate the patch from the local Mesa clone (artifacts/mesa, git-ignored)
# with your own git identity, so that `git am` keeps you as the author:
#   ./make-patch.sh && git am 0001-*.patch
set -e
here=$(cd "$(dirname "$0")" && pwd)
git -C "$here/../../artifacts/mesa" format-patch -1 -o "$here"
echo "wrote $(ls "$here"/0001-*.patch)"
