#!/usr/bin/env bash
# Builds Machlator's Linux (aarch64) runtime from the submodule + patches/<game>/, unstripped.
#
#   ./build-machlator.sh                 # pinned submodule commit + every patch, build
#   ./build-machlator.sh --install       # ... and install it on the device as machlator-dev
#   ./build-machlator.sh --base 61a1879  # Armada's package base (v0.4.25) instead of main
#   ./build-machlator.sh --no-patch      # the bare commit, for a control run
#
# The submodule is never touched: the source tree is a copy in artifacts/build/src, made
# from `git -C machlator archive`, and the patches are `git am`-ed onto it. The build runs
# in upstream's own cross image (linux/docker, an amd64 Ubuntu that cross-compiles), so it
# needs docker/podman on this machine and nothing else; no --package, so linux/out/machlator
# keeps its symbol table (that is what tools/symbolize.py needs for `machlator+0x…`).
#
# Result: artifacts/build/machlator-<base7>[-patched] (copy), and with --install
# ~/.local/share/Steam/compatibilitytools.d/machlator-dev/ on $MAC_HOST.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
exp=$(cd "$here/.." && pwd)
sub=$exp/machlator
out=$exp/artifacts/build
src=$out/src
image=${MLR_LINUX_IMAGE:-machlator-linux-cross:3}
host=${MAC_HOST:-odin3}
docker=${DOCKER:-docker}
jobs=${JOBS:-$(nproc)}
# The patches go upstream under the owner's identity (also .clinerules/privacy-rules.md).
git_name=${GIT_NAME:-Kevin Hester}
git_email=${GIT_EMAIL:-kevinh@geeksville.com}
base=""
install=0
apply_patches=1

while [ $# -gt 0 ]; do
  case $1 in
    --base) base=${2:?--base needs a commit}; shift 2 ;;
    --install) install=1; shift ;;
    --no-patch) apply_patches=0; shift ;;
    -j) jobs=${2:?}; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "build-machlator.sh: unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -n "$base" ] || base=$(git -C "$sub" rev-parse HEAD)
base7=$(git -C "$sub" rev-parse --short=7 "$base") || exit 1

mkdir -p "$out"
echo "build-machlator.sh: base $base7, patches $apply_patches, image $image"

# --- source tree: a copy of the submodule at $base, plus our patch series -------------------------------
rm -rf "$src"
mkdir -p "$src"
git -C "$sub" archive "$base" | tar -x -C "$src" || { echo "build-machlator.sh: cannot archive $base" >&2; exit 1; }
git -C "$src" init -q .
git -C "$src" config user.name "$git_name"
git -C "$src" config user.email "$git_email"
git -C "$src" add -A
git -C "$src" commit -qm "machlator $base7 (upstream) baseline"
if [ "$apply_patches" = 1 ]; then
  shopt -s nullglob
  # One series per game: patches/<game>/{fixes,optimize,debug}/NNNN-*.patch. The shared engine series
  # (patches/nms) lands first; every other game's series then builds on it (e.g. patches/lensisland
  # fixes the Steam Input wrapper that patches/nms/fixes/0015 adds). Within a game: fixes/ (engine
  # fixes), then optimize/ (general GPU/translator optimizations), then debug/ (the MACHLATOR_* switches).
  game_dirs=("$exp"/patches/nms/)
  for d in "$exp"/patches/*/; do
    case "$(basename "$d")" in nms) ;; *) game_dirs+=("$d") ;; esac
  done
  patches=()
  for d in "${game_dirs[@]}"; do
    for kind in fixes optimize debug; do
      patches+=("$d$kind"/[0-9]*.patch)
    done
  done
  shopt -u nullglob
  for p in "${patches[@]}"; do
    echo "  applying $(basename "$(dirname "$p")")/$(basename "$p")"
    if ! git -C "$src" -c advice.detachedHead=false am -3 -q "$p" 2>/dev/null; then
      # Both fixes/ and optimize/ are independent standalone PRs that bump kShaderCacheVersion in
      # runtime/graphics/metal/metal_shaders.hpp from upstream v68 -> v69. When combined in one
      # local build, resolve only that single header conflict by keeping both comment blocks and
      # bumping kShaderCacheVersion by 1 so the combined cache stays distinct.
      unmerged=$(git -C "$src" diff --name-only --diff-filter=U)
      if [ "$unmerged" = "runtime/graphics/metal/metal_shaders.hpp" ]; then
        python3 - "$src/runtime/graphics/metal/metal_shaders.hpp" <<'PY'
import re, sys
p = sys.argv[1]
txt = open(p).read()
def resolve(m):
    ours, theirs = m.group(1), m.group(2)
    ours_c = "\n".join(l for l in ours.splitlines() if not l.startswith("constexpr uint32_t kShaderCacheVersion"))
    theirs_c = "\n".join(l for l in theirs.splitlines() if not l.startswith("constexpr uint32_t kShaderCacheVersion"))
    return f"{ours_c}\n{theirs_c}"
new_txt, n = re.subn(r"<<<<<<< HEAD\n(.*?)\n=======\n(.*?)\n>>>>>>> [^\n]*", resolve, txt, flags=re.S)
assert n == 1, f"expected 1 conflict in {p}, got {n}"
# Bump the single kShaderCacheVersion declaration by 1 so the combined build has its own cache dir.
new_txt, n2 = re.subn(
    r"(constexpr uint32_t kShaderCacheVersion = )(\d+)(;)",
    lambda m: f"{m.group(1)}{int(m.group(2)) + 1}{m.group(3)}",
    new_txt,
    count=1,
)
assert n2 == 1, f"expected kShaderCacheVersion in {p}"
open(p, "w").write(new_txt)
PY
        git -C "$src" add runtime/graphics/metal/metal_shaders.hpp
        git -C "$src" -c advice.detachedHead=false am --continue -q || {
          echo "build-machlator.sh: $(basename "$p") failed after metal_shaders.hpp resolve" >&2; exit 1; }
      else
        echo "build-machlator.sh: $(basename "$p") does not apply to $base7 (unmerged: $unmerged)" >&2
        exit 1
      fi
    fi
  done
  [ ${#patches[@]} -gt 0 ] && echo "  ${#patches[@]} patch(es) applied"
fi

# --- the cross image (upstream's linux/docker; built once) ----------------------------------------------
if ! $docker image inspect "$image" >/dev/null 2>&1; then
  echo "build-machlator.sh: building the cross image $image (LLVM libc++ for aarch64; several minutes)"
  # With buildx's docker-container driver the result stays in the build cache unless --load is given.
  load=()
  $docker buildx version >/dev/null 2>&1 && load=(--load)
  $docker build "${load[@]}" -t "$image" "$src/linux/docker" || exit 1
  $docker image inspect "$image" >/dev/null 2>&1 || {
    echo "build-machlator.sh: $image is not in the local image store; retry with" >&2
    echo "  $docker build --load -t $image $src/linux/docker" >&2
    exit 1; }
fi

# --- build ---------------------------------------------------------------------------------------------
echo "build-machlator.sh: compiling (ninja -j$jobs)"
$docker run --rm -v "$src:/src:Z" -w /src "$image" python3 linux/build_linux.py -j "$jobs" || {
  echo "build-machlator.sh: build failed" >&2; exit 1; }

name=machlator-$base7
[ "$apply_patches" = 1 ] && name=$name-patched
bin=$out/$name
cp "$src/linux/out/machlator" "$bin"
chmod +x "$bin"

# Unstripped is the point: check that the symbol table is there before anyone tries to symbolize with it.
sections=$(mktemp)
{ readelf -S "$bin" 2>/dev/null || aarch64-linux-gnu-readelf -S "$bin" 2>/dev/null; } > "$sections"
if grep -q '\.symtab' "$sections"; then
  echo "build-machlator.sh: $bin ($(du -h "$bin" | cut -f1), symbol table present)"
else
  echo "build-machlator.sh: WARNING $bin has no .symtab; machlator+0x… frames cannot be named" >&2
fi
rm -f "$sections"

if [ "$install" = 1 ]; then
  stage=$out/stage/machlator-dev
  rm -rf "$out/stage" && mkdir -p "$stage"
  cp "$bin" "$stage/machlator"
  cp "$src/linux/steam/machlator-tool" "$src/linux/steam/toolmanifest.vdf" "$stage/"
  cp "$src/LICENSE" "$src/THIRD_PARTY_NOTICES.md" "$stage/"
  printf '%s\n' "$(sed -n 's/.*versionName *= *"\([^"]*\)".*/\1/p' "$src/android-app/build.gradle.kts" | head -1)-dev+g$base7" > "$stage/version"
  # Its own compat-tool id and name, so the user's Armada "machlator" package stays selectable next to it.
  cat > "$stage/compatibilitytool.vdf" <<'VDF'
"compatibilitytools"
{
  "compat_tools"
  {
    "machlator-dev"
    {
      "install_path" "."
      "display_name" "Machlator DEV (macOS arm64)"
      "from_oslist" "macos"
      "to_oslist" "linux"
    }
  }
}
VDF
  remote=${MAC_TOOLS_DIR:-}
  if [ -z "$remote" ]; then
    remote=$("${SSH:-ssh}" -o BatchMode=yes "$host" 'printf %s "$HOME"')/.local/share/Steam/compatibilitytools.d
  fi
  rsync -a --delete "$stage/" "$host:$remote/machlator-dev/" || exit 1
  echo "build-machlator.sh: installed $host:$remote/machlator-dev ($(cat "$stage/version"))"
  echo "                   pick \"Machlator DEV (macOS arm64)\" under Properties > Compatibility"
fi
