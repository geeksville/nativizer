#!/usr/bin/env bash
# Build Armada's armada-proton (Proton for ARM64) with a PERSISTENT tree.
#
# Why not packages/build-local.sh directly: it runs the build in a
# `podman run --rm` container whose /tmp holds the whole Proton checkout and
# object tree, so a stopped run or a reboot throws hours of work away -- and
# build.sh deletes that tree on every start anyway.
#
# This wrapper:
#   * mounts $ARMADA_BUILD_WORK/tmp (default ~/armada-build/tmp) at /tmp, so the
#     Proton source and objects live in the home directory,
#   * keeps ccache in packages/armada-proton/.ccache (as build-local.sh does),
#   * runs a copy of build.sh whose `rm -rf out "${src}" "${obj}"` is guarded by
#     KEEP_SRC (default 1), so a rerun continues with what is already there,
#   * still writes the release tree to packages/armada-proton/out/armada-proton/.
#
# Usage:
#   tools/armada-proton-build.sh [ARMADA_SRC]      # default ~/armada-src
#   KEEP_SRC=0 tools/armada-proton-build.sh        # start from scratch
#
# Needs podman; on an arm64 host (Odin 3, Steam Frame) the build runs natively.
# On x86_64 it runs the arm64 SDK under emulation, which build.sh itself warns
# is "very slow".
set -euo pipefail

ROOT=${1:-${ARMADA_SRC:-$HOME/armada-src}}
PKG="$ROOT/packages/armada-proton"
WORK=${ARMADA_BUILD_WORK:-$HOME/armada-build}
TMP="$WORK/tmp"
SCRIPTS="$WORK/scripts"

[[ -f "$PKG/BASE.env" && -f "$PKG/build.sh" ]] || {
    echo "armada-proton-build: no armada checkout at $ROOT" >&2
    echo "  git clone --depth 1 https://github.com/armada-os/armada $ROOT" >&2
    exit 2
}
command -v podman >/dev/null || { echo "armada-proton-build: podman not found" >&2; exit 2; }

# The SDK image is pinned by digest in BASE.env, so a base bump cannot drift it.
SDK=$(sed -n 's/^PROTON_SDK_IMAGE=//p' "$PKG/BASE.env")
[[ -n "$SDK" ]] || { echo "armada-proton-build: PROTON_SDK_IMAGE missing" >&2; exit 2; }

mkdir -p "$TMP" "$SCRIPTS" "$PKG/.ccache"
# The generated build.sh keeps /tmp/proton and /tmp/proton-build unless
# KEEP_SRC=0 (they are the reason this wrapper exists), and with FEX_UPSTREAM=1
# replaces the pinned FEX with FEX-Emu's main branch (Armada's FEX patches are
# then skipped) to test an upstream fix for a game that Armada's series misses.
UPSTREAM=0
[[ "${FEX_UPSTREAM:-0}" == 1 ]] && UPSTREAM=1
python3 - "$PKG/build.sh" "$SCRIPTS/build.sh" "$UPSTREAM" <<'PY'
import pathlib
import sys

src, dst, upstream = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3] == "1"
text = src.read_text()

guard_old = 'rm -rf out "${src}" "${obj}"'
guard_new = 'if [[ "${KEEP_SRC:-1}" != 1 ]]; then rm -rf out "${src}" "${obj}"; fi'
if guard_old not in text:
    sys.exit("armada-proton-build: build.sh changed; no rm -rf line to guard")
text = text.replace(guard_old, guard_new, 1)

# A kept tree (/tmp/proton, /tmp/proton-build) makes "git remote add origin"
# fail on the next run, so make the remote setup idempotent for both repos.
for repo in ('"${src}"', '"${sarek}"'):
    add = f'git -C {repo} remote add origin '
    if add in text:
        text = text.replace(
            add,
            f'git -C {repo} remote remove origin 2>/dev/null || true\n{add}',
            1,
        )

# A kept tree already has the patches applied; re-applying them aborts under
# set -e, so skip a patch that reverse-applies cleanly.
apply_old = '    git -C "${tree}" apply --whitespace=nowarn "/work/${patch}"\n'
if apply_old not in text:
    sys.exit("armada-proton-build: build.sh changed; no patch apply line")
text = text.replace(apply_old, (
    '    if git -C "${tree}" apply --reverse --check --whitespace=nowarn "/work/${patch}" 2>/dev/null; then\n'
    '        echo "${patch} already applied" >&2\n'
    '    else\n'
    '        git -C "${tree}" apply --whitespace=nowarn "/work/${patch}"\n'
    '    fi\n'), 1)

# A kept tree can leave a previous dist in place; mv would nest it.
dist_old = 'mv "${obj}/dist" "${dist}"\n'
if dist_old not in text:
    sys.exit("armada-proton-build: build.sh changed; no dist move")
text = text.replace(dist_old, 'rm -rf "${dist}"\n' + dist_old, 1)

# A kept tree still carries the previous run's patches, so reset every patched
# tree to its pinned sources before the patch loop (top level: tracked files
# only, or 'clean' would delete the dxvk-sarek clone).
patches_line = "patches=$(find patches -name '*.patch' | LC_ALL=C sort)\n"
if patches_line not in text:
    sys.exit("armada-proton-build: build.sh changed; no patches= line")
text = text.replace(patches_line, patches_line + (
    "for pdir in $(printf '%s\\n' \"${patches}\" | sed -n 's,^patches/\\([^/]*\\)/.*,\\1,p' | LC_ALL=C sort -u); do\n"
    "    ptree=${src}\n"
    "    [[ \"${pdir}\" == proton ]] || ptree=${src}/${pdir}\n"
    "    [[ -e \"${ptree}/.git\" ]] || continue\n"
    "    git -C \"${ptree}\" checkout -q -- . 2>/dev/null || true\n"
    "    git -C \"${ptree}\" clean -fdq -e dxvk-sarek 2>/dev/null || true\n"
    "done\n"), 1)

if upstream:
    anchor = 'git -C "${src}" submodule update -q --init --recursive --filter=tree:0 --jobs 8\n'
    if anchor not in text:
        sys.exit("armada-proton-build: build.sh changed; no submodule update line")
    text = text.replace(anchor, anchor + (
        '# nativizer experiment: FEX at upstream main instead of the Proton pin.\n'
        'git -C "${src}/FEX" fetch -q --filter=tree:0 origin main\n'
        'git -C "${src}/FEX" checkout -q FETCH_HEAD\n'
        'git -C "${src}/FEX" submodule update -q --init --recursive --filter=tree:0\n'
        'git -C "${src}/FEX" log -1 --format="FEX overridden to upstream main: %h %s" >&2\n'), 1)
    needle = '    name=$(dirname "${patch#patches/}")\n'
    if needle not in text:
        sys.exit("armada-proton-build: build.sh changed; no patch-name line")
    text = text.replace(needle, needle + (
        '    if [[ "${SKIP_FEX_PATCHES:-0}" == 1 && "${name}" == "FEX" ]]; then\n'
        '        echo "skipping ${patch} (FEX is upstream main)" >&2\n'
        '        continue\n'
        '    fi\n'), 1)
    # With every FEX patch skipped the "Armada patches" commit has nothing to
    # commit and 'git commit' would abort the script under set -e.
    commit_old = ('GIT_AUTHOR_DATE=\'@0 +0000\' GIT_COMMITTER_DATE=\'@0 +0000\' '
                  'git -C "${src}/FEX" -c user.name=Armada -c user.email=noreply@armada \\\n'
                  '    commit -q -m "Armada patches"')
    if commit_old not in text:
        sys.exit("armada-proton-build: build.sh changed; no FEX patch commit")
    text = text.replace(commit_old, (
        'if [[ -n "$(git -C "${src}/FEX" status --porcelain)" ]]; then\n'
        '    GIT_AUTHOR_DATE=\'@0 +0000\' GIT_COMMITTER_DATE=\'@0 +0000\' '
        'git -C "${src}/FEX" -c user.name=Armada -c user.email=noreply@armada \\\n'
        '        commit -q -m "Armada patches"\n'
        'fi'), 1)

dst.write_text(text)
PY
chmod +x "$SCRIPTS/build.sh"

exec podman run --rm --platform linux/aarch64 \
    --volume "$ROOT:/src:Z" \
    --volume "$PKG:/work:Z" \
    --volume "$TMP:/tmp:Z" \
    --volume "$SCRIPTS:/scripts:Z" \
    --volume "$PKG/.ccache:/ccache:Z" \
    --env CCACHE_DIR=/ccache \
    --env KEEP_SRC="${KEEP_SRC:-1}" \
    --env SKIP_FEX_PATCHES="$UPSTREAM" \
    --workdir /work \
    "$SDK" /scripts/build.sh