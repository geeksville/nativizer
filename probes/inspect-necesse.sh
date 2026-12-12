#!/usr/bin/env bash
# inspect-necesse.sh -- Phase 0 reconnaissance for nativizer / armada-native-swap.
#
# Read-only: never writes inside the Steam install. Safe to run repeatedly.
#
# Environment overrides:
#   APPID=1169040     Steam AppID to inspect (default: Necesse)
#   STEAM_ROOT=...    Steam root (auto-detected: native, then Flatpak)
#
# Options:
#   --hashes          also print sha256 sums of the game jars
#   --symbols         also print JNI symbols exported by libsteamworks4j.so
#   --out FILE        tee the report to FILE
#   -h, --help        show this help
set -euo pipefail

APPID="${APPID:-1169040}"
WANT_HASHES=0
WANT_SYMBOLS=0
OUT=""

while (($#)); do
  case "$1" in
    --hashes) WANT_HASHES=1 ;;
    --symbols) WANT_SYMBOLS=1 ;;
    --out) shift; OUT="${1:?--out needs a path}" ;;
    -h|--help) awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done

TMP="$(mktemp -d "${TMPDIR:-/tmp}/inspect-necesse.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

have() { command -v "$1" >/dev/null 2>&1; }
section() { printf '\n== %s ==\n' "$*"; }

find_steam_root() {
  local c
  for c in \
    "${STEAM_ROOT:-}" \
    "$HOME/.steam/steam" \
    "$HOME/.local/share/Steam" \
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"; do
    [[ -n "$c" && -f "$c/steamapps/libraryfolders.vdf" ]] || continue
    readlink -f "$c"
    return 0
  done
  return 1
}

vdf_paths() {
  sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' "$1"
}

acf_field() {
  sed -n "s/^[[:space:]]*\"$1\"[[:space:]]*\"\([^\"]*\)\".*/\1/p" "$2" | head -n1
}

STEAM="$(find_steam_root || true)"
if [[ -z "$STEAM" ]]; then
  echo "error: could not find a Steam root (set STEAM_ROOT=...)" >&2
  exit 1
fi
VDF="$STEAM/steamapps/libraryfolders.vdf"
mapfile -t LIBS < <({ printf '%s\n' "$STEAM"; vdf_paths "$VDF"; } | awk 'NF && !seen[$0]++')

ACF=""
for lib in "${LIBS[@]}"; do
  if [[ -f "$lib/steamapps/appmanifest_${APPID}.acf" ]]; then
    ACF="$lib/steamapps/appmanifest_${APPID}.acf"
    LIB="$lib"
    break
  fi
done
if [[ -z "$ACF" ]]; then
  echo "error: appmanifest_${APPID}.acf not found in any library" >&2
  printf 'searched:\n  %s\n' "${LIBS[@]}" >&2
  exit 1
fi

NAME="$(acf_field name "$ACF")"
INSTALLDIR="$(acf_field installdir "$ACF")"
BUILDID="$(acf_field buildid "$ACF")"
STATE="$(acf_field StateFlags "$ACF")"
GAME="$LIB/steamapps/common/$INSTALLDIR"

report() {
  section "Steam"
  echo "root:        $STEAM"
  echo "library:     $LIB"
  echo "appmanifest: $ACF"
  echo "library dirs:"
  printf '  %s\n' "${LIBS[@]}"

  section "App ($NAME)"
  echo "appid:       $APPID"
  echo "installdir:  $INSTALLDIR"
  echo "buildid:     $BUILDID"
  echo "StateFlags:  $STATE"
  echo "install:     $GAME"
  echo "InstalledDepots:"
  sed -n '/"InstalledDepots"/,/^[[:space:]]*}/p' "$ACF" |
    sed -n 's/^[[:space:]]*"\([0-9][0-9]*\)"[[:space:]]*$/\1/p' | sed 's/^/  /' || true

  local compat="$LIB/steamapps/compatdata/$APPID"
  if [[ -d "$compat" ]]; then
    if find "$compat" -mindepth 1 -maxdepth 1 -print -quit | grep -q .; then
      echo "compatdata:  present (Proton/Wine prefix exists)"
    else
      echo "compatdata:  present but empty (no Proton prefix -> Linux depot)"
    fi
  else
    echo "compatdata:  absent (Linux depot)"
  fi

  if [[ ! -d "$GAME" ]]; then
    echo "warning: install dir missing; is the game installed for this account?" >&2
    return 0
  fi

  section "Install inventory"
  find "$GAME" -maxdepth 1 -type f -printf '%10s  %f\n' | sort -k2
  echo "lib jars: $(find "$GAME/lib" -maxdepth 1 -name '*.jar' 2>/dev/null | wc -l)"
  for d in natives controller_config locale; do
    [[ -d "$GAME/$d" ]] && echo "$d/: present" || true
  done
  if [[ -f "$GAME/Necesse.jar" ]] && have unzip; then
    echo "Main-Class: $(unzip -p "$GAME/Necesse.jar" META-INF/MANIFEST.MF | tr -d '\r' | sed -n 's/^Main-Class: //p')"
  fi

  if [[ -f "$GAME/jre/release" ]]; then
    section "Bundled JRE (jre/release)"
    sed -n 's/^\([A-Z_]*\)="\(.*\)"/\1=\2/p' "$GAME/jre/release" |
      grep -E '^(JAVA_VERSION|JAVA_RUNTIME_VERSION|IMPLEMENTOR|IMPLEMENTOR_VERSION|OS_ARCH|OS_NAME|JVM_VARIANT|IMAGE_TYPE|LIBC)=' | sed 's/^/  /'
    if have "$GAME/jre/bin/java"; then
      echo -n "  java -version: "; "$GAME/jre/bin/java" -version 2>&1 | head -n1
    fi
  fi

  section "LWJGL"
  local f v
  for f in "$GAME"/lib/lwjgl-*.jar; do
    [[ -f "$f" ]] || continue
    v="$(basename "$f" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n1 || true)"
    printf '  %-42s %s\n' "$(basename "$f")" "${v:-?}"
  done
  if have unzip; then
    for f in "$GAME"/lib/lwjgl-*-natives-linux.jar; do
      [[ -f "$f" ]] || continue
      echo "  $(basename "$f") contains:"
      unzip -l "$f" | awk '$4 ~ /^linux\/[a-z0-9]+\/.*\.so$/ {print "    " $4}'
    done
  fi

  section "steamworks4j"
  local sw
  sw="$(find "$GAME/lib" -maxdepth 1 -name 'steamworks4j-*.jar' 2>/dev/null | head -n1 || true)"
  if [[ -n "$sw" ]]; then
    echo "jar: $(basename "$sw")"
    if have unzip; then
      local pom
      pom="$(unzip -Z1 "$sw" 2>/dev/null | grep 'META-INF/maven/.*/pom.properties$' | head -n1 || true)"
      [[ -n "$pom" ]] && unzip -p "$sw" "$pom" | tr -d '\r' | sed 's/^/  /'
      echo "  embedded natives:"
      unzip -l "$sw" | awk '$4 ~ /\.(so|dll|dylib)$/ {printf "    %9d %s\n", $1, $4}'
      if unzip -o -q "$sw" libsteamworks4j.so libsteam_api.so -d "$TMP/sw" 2>/dev/null; then
        local n
        for n in libsteamworks4j.so libsteam_api.so; do
          [[ -f "$TMP/sw/$n" ]] || continue
          echo "  --- $n ---"
          if have file; then file "$TMP/sw/$n" | sed 's/^/    /'; fi
          if have readelf; then
            readelf -d "$TMP/sw/$n" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/    NEEDED \1/p'
            readelf -d "$TMP/sw/$n" | sed -n 's/.*(SONAME).*\[\(.*\)\]/    SONAME \1/p'
          fi
          if have nm; then
            local count
            count="$(nm -D --defined-only "$TMP/sw/$n" 2>/dev/null | grep -c ' Java_' || true)"
            echo "    JNI symbols (Java_*): $count"
            if (( WANT_SYMBOLS )) && [[ "$n" == libsteamworks4j.so ]]; then
              nm -D --defined-only "$TMP/sw/$n" | grep ' Java_' | sed 's/^/    /'
            fi
          fi
        done
      fi
    fi
  else
    echo "not found"
  fi

  section "Game log (last run)"
  local log
  log="$(ls -t "$HOME/.config/Necesse/latest-log.txt" \
               "$HOME/.var/app/com.valvesoftware.Steam/.config/Necesse/latest-log.txt" \
               2>/dev/null | head -n1 || true)"
  if [[ -n "$log" ]]; then
    echo "log: $log"
    grep -E '(OS arch|Java version|Java path|LWJGL version|Root path|AppData path|Working dir|Natives path):' "$log" |
      sed -E 's/^\[[^]]+\][[:space:]]*/  /' || true
    echo "  JVM arguments:"
    grep -E '^\[[^]]+\][[:space:]]+-' "$log" | sed -E 's/^\[[^]]+\][[:space:]]*//; s/^/    /' || true
    grep -E 'Launched game with arguments:' "$log" | sed -E 's/^\[[^]]+\] /  /' || true
    grep -E 'Started client|authentication' "$log" | tail -n2 | sed -E 's/^\[[^]]+\] /  /' || true
  else
    echo "no latest-log.txt found (game has not been launched by this user)"
  fi

  section "Launch contract"
  local p first found=0
  for p in $(pgrep -f 'Necesse\.jar' 2>/dev/null || true); do
    [[ -r "/proc/$p/cmdline" ]] || continue
    first="$(tr '\0' '\n' < "/proc/$p/cmdline" 2>/dev/null | head -n1 || true)"
    case "$first" in
      */jre/bin/java)
        found=1
        echo "running java pid $p:"
        tr '\0' ' ' < "/proc/$p/cmdline" | sed 's/ $//; s/^/  /'
        echo
        echo "  selected environment:"
        tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null |
          grep -E '^(SteamAppId|SteamGameId|SteamClientLaunch|SteamEnv|SteamOverlayGameId|LD_PRELOAD|LD_LIBRARY_PATH|SDL_|MESA_|__GL_)=' |
          sed 's/^/    /' || true
        ;;
    esac
  done
  if (( ! found )); then
    echo "game not running; Steam's launch config for this depot is:"
    echo "  cwd = $GAME"
    echo "  <jre>/bin/java <flags from log> -jar Necesse.jar"
    echo "  (game arguments come after 'Necesse.jar', e.g. -datadir <path>)"
    [[ -f "$GAME/StartServer.sh" ]] && { echo "StartServer.sh:"; sed 's/^/  /' "$GAME/StartServer.sh"; }
  fi

  section "Native loading pattern"
  local lw
  for lw in "${TMPDIR:-/tmp}"/lwjgl_*; do
    [[ -d "$lw" ]] || continue
    echo "LWJGL extraction dir: $lw"
    find "$lw" -mindepth 1 -maxdepth 3 -type f -printf '  %9s %p\n' | head -n20
  done
  if [[ -d "$GAME/natives" ]]; then
    echo "fallback natives dir present: $GAME/natives"
  else
    echo "fallback natives dir absent: $GAME/natives (created only on load failure)"
  fi

  if (( WANT_HASHES )); then
    section "Hashes"
    { sha256sum "$GAME"/*.jar "$GAME"/jre/release "$GAME"/lib/*.jar 2>/dev/null || true; } | sed 's/^/  /'
  fi
}

if [[ -n "$OUT" ]]; then
  report | tee "$OUT"
else
  report
fi
