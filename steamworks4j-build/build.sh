#!/usr/bin/env bash
# build.sh -- build Steamworks JNI variants for nativizer payloads.
#
#   steamworks4j-build/build.sh [--variant fair-1.10.2] [--arch aarch64]
#
# Variants:
#   fair-1.10.2      Necesse's FAIR jar (upstream tag 1.10.0 + FAIR compat).
#                    Output: native-overrides/steamworks4j/1.10.2/aarch64/
#   upstream-1.10.0  Space Haven's bundled steamworks4j 1.10.0 (no patches).
#                    Output: payloads/steamworks4j/1.10.0/linux-arm64/
#   osaris-1.9.0     Eden Crafters' patched 1.9.0 + the 17 custom
#                    SteamNetworkingSockets natives (osaris-compat.cpp).
#                    Output: payloads/steamworks4j/1.9.0-osaris/linux-arm64/
#                    (files are 64-suffixed, as the game's loader expects).
#
# Inputs: a pinned upstream checkout (a shallow clone of the tag under
# artifacts/, fetched on demand), SDK 1.64 (fetch-sdk.sh), and the compat
# sources next to this script. Only build inputs are downloaded.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_URL="${STEAMWORKS4J_URL:-https://github.com/code-disaster/steamworks4j}"
SRC_ROOT="${STEAMWORKS4J_SRC_DIR:-$ROOT/artifacts/steamworks4j-src}"
SDK="${STEAMWORKS_SDK_DIR:-$ROOT/artifacts/steamworks-sdk/1.64}"
VARIANT="fair-1.10.2"
ARCH="aarch64"
OUT=""

say() { printf '== %s\n' "$*"; }
die() { printf 'build-steamworks4j: %s\n' "$*" >&2; exit 1; }

# Shallow-clone the pinned upstream tag into artifacts/ (git-ignored) and
# verify the commit the pin names. A stale checkout is replaced.
fetch_src() {
    local head=""
    if [[ -d "$SRC/.git" ]]; then
        head="$(git -C "$SRC" rev-parse HEAD 2>/dev/null || true)"
    fi
    if [[ "$head" != "$COMMIT" ]]; then
        rm -rf "$SRC"
        say "cloning steamworks4j $TAG ($COMMIT)"
        mkdir -p "$SRC_ROOT"
        git clone --quiet --depth 1 --branch "$TAG" "$SRC_URL" "$SRC" ||
            die "git clone failed: $SRC_URL @ $TAG"
        head="$(git -C "$SRC" rev-parse HEAD)"
        [[ "$head" == "$COMMIT" ]] ||
            die "tag $TAG is at $head, expected $COMMIT; pass STEAMWORKS4J_COMMIT=$head to accept it"
    fi
    [[ -f "$SRC/java-wrapper/src/main/java/com/codedisaster/steamworks/SteamAPI.java" ]] ||
        die "$SRC does not look like a steamworks4j checkout"
}

while (($#)); do
    case "$1" in
        --variant) VARIANT="${2:?--variant needs a value}"; shift 2 ;;
        --arch) ARCH="${2:?--arch needs a value}"; shift 2 ;;
        --out) OUT="${2:?--out needs a value}"; shift 2 ;;
        -h|--help) awk 'NR==1{next} /^#/{sub(/^# ?/,""); print; next} {exit}' "$0"; exit 0 ;;
        *) die "unknown argument: $1" ;;
    esac
done

case "$VARIANT" in
    fair-1.10.2)
        TAG=1.10.0; COMMIT=84790acfcb16f4ee25f25f5725bd0df39c527f6d
        FAIR=1; COMPAT=fair-compat.cpp; VDIR=1.10.2; SUFFIX="" ;;
    upstream-1.10.0)
        TAG=1.10.0; COMMIT=84790acfcb16f4ee25f25f5725bd0df39c527f6d
        FAIR=0; COMPAT=""; VDIR=1.10.0; SUFFIX="" ;;
    osaris-1.9.0)
        TAG=1.9.0; COMMIT=33ae54e87657afe8464eb01845e62b79403f5bfa
        FAIR=0; COMPAT=osaris-compat.cpp; VDIR=1.9.0-osaris; SUFFIX=64 ;;
    *) die "unknown variant: $VARIANT" ;;
esac
COMMIT="${STEAMWORKS4J_COMMIT:-$COMMIT}"
SRC="$SRC_ROOT/$TAG"

case "$ARCH" in
    aarch64)
        PAYLOAD_ARCH=arm64
        CXX="${STEAMWORKS4J_CXX:-aarch64-linux-gnu-g++}" ;;
    x86_64)
        PAYLOAD_ARCH=x64
        CXX="${STEAMWORKS4J_CXX:-g++}" ;;
    *) die "unsupported arch: $ARCH" ;;
esac

if [[ -z "$OUT" ]]; then
    if [[ "$VARIANT" == fair-1.10.2 && "$ARCH" == aarch64 ]]; then
        OUT="$ROOT/swapper/native-overrides/steamworks4j/$VDIR/aarch64"
    else
        OUT="$ROOT/swapper/payloads/steamworks4j/$VDIR/linux-$PAYLOAD_ARCH"
    fi
fi
WORK="${STEAMWORKS4J_BUILD_DIR:-$ROOT/artifacts/steamworks4j-build-$VARIANT-$ARCH}"
JARS="$ROOT/artifacts/jnigen"
JAVAC="${JAVAC:-javac}"
JAVA="${JAVA:-java}"
JNI_NAME="libsteamworks4j${SUFFIX}.so"
API_NAME="libsteam_api${SUFFIX}.so"

command -v git >/dev/null 2>&1 || die "git not found"
command -v "$CXX" >/dev/null 2>&1 || die "compiler not found: $CXX"
command -v "$JAVAC" >/dev/null 2>&1 || die "javac not found"
command -v "$JAVA" >/dev/null 2>&1 || die "java not found"
fetch_src

if [[ ! -f "$SDK/include/steam/steam_api.h" || ! -f "$SDK/lib/steam/libsteam_api.so" ]]; then
    "$ROOT/steamworks4j-build/fetch-sdk.sh" 1.64
fi
[[ -f "$SDK/include/steam/steam_api.h" ]] || die "SDK headers missing under $SDK"
[[ -f "$SDK/lib/steam/libsteam_api.so" ]] || die "SDK lib missing under $SDK"
case "$(file -b "$SDK/lib/steam/libsteam_api.so")" in
    *aarch64* | *AArch64*) [[ "$ARCH" == aarch64 ]] || die "SDK is aarch64, not $ARCH" ;;
    *x86-64*) [[ "$ARCH" == x86_64 ]] || die "SDK is x86-64, not $ARCH" ;;
    *) die "unknown SDK architecture" ;;
esac

say "variant $VARIANT, arch $ARCH (tag $TAG @ $COMMIT)"
say "source: $SRC"
say "work tree: $WORK"
rm -rf "$WORK"
mkdir -p "$WORK/src" "$WORK/classes" "$WORK/jnigen-classes" "$JARS"
git -C "$SRC" archive --format=tar HEAD | tar -x -C "$WORK/src"

# steamworks4j 1.9.0 predates SDK 1.57: ISteamFriends::SetPersonaName and its
# call result were removed from the SDK. Eden only reads persona names, but its
# bundled classes still bind the native method, so keep the Java API and make
# the native a no-op instead of dropping a symbol the game may call.
if [[ "$VARIANT" == osaris-1.9.0 ]]; then
    FRIENDS_JAVA="$WORK/src/java-wrapper/src/main/java/com/codedisaster/steamworks/SteamFriendsNative.java"
    perl -0777 -pi -e 's/SteamAPICall_t handle = SteamFriends\(\)->SetPersonaName\(personaName\);\s*\n\s*cb->onSetPersonaNameResponseCall\.Set\(handle, cb, &SteamFriendsCallback::onSetPersonaNameResponse\);\s*\n\s*return handle;/\(void\) callback; (void) personaName; return 0;/' "$FRIENDS_JAVA"
    grep -q '(void) callback; (void) personaName; return 0;' "$FRIENDS_JAVA" ||
        die "SteamFriends.setPersonaName shim did not apply"
    FRIENDS_H="$WORK/src/java-wrapper/src/main/native/SteamFriendsCallback.h"
    FRIENDS_CPP="$WORK/src/java-wrapper/src/main/native/SteamFriendsCallback.cpp"
    perl -ni -e 'print unless /onSetPersonaNameResponse/' "$FRIENDS_H"
    perl -0777 -pi -e 's/void SteamFriendsCallback::onSetPersonaNameResponse.*?\n\}\n//s' "$FRIENDS_CPP"
fi

# --- FAIR compatibility: the depot's Java has no *includeLocallyDisabled args
if (( FAIR )); then
    UGCNATIVE="$WORK/src/java-wrapper/src/main/java/com/codedisaster/steamworks/SteamUGCNative.java"
    perl -pi -e \
        's/static native int getNumSubscribedItems\(boolean includeLocallyDisabled\);/static native int getNumSubscribedItems();/;' \
        -e 's/GetNumSubscribedItems\(includeLocallyDisabled\)/GetNumSubscribedItems()/;' \
        -e 's/static native int getSubscribedItems\(long\[\] files, int maxEntries, boolean includeLocallyDisabled\);/static native int getSubscribedItems(long[] files, int maxEntries);/;' \
        -e 's/GetSubscribedItems\(\(PublishedFileId_t\*\) files, maxEntries, includeLocallyDisabled\)/GetSubscribedItems((PublishedFileId_t*) files, maxEntries)/;' \
        "$UGCNATIVE"
    UGCJAVA="$WORK/src/java-wrapper/src/main/java/com/codedisaster/steamworks/SteamUGC.java"
    perl -pi -e \
        's/SteamUGCNative\.getNumSubscribedItems\(includeLocallyDisabled\)/SteamUGCNative.getNumSubscribedItems()/;' \
        -e 's/SteamUGCNative\.getSubscribedItems\(ids, publishedFileIds\.length, includeLocallyDisabled\)/SteamUGCNative.getSubscribedItems(ids, publishedFileIds.length)/;' \
        "$UGCJAVA"
    grep -q 'static native int getNumSubscribedItems();' "$UGCNATIVE" ||
        die "SteamUGC signature patch did not apply"
fi

fetch_jar() {
    local url="$1" dest="$2"
    [[ -f "$dest" ]] && return 0
    say "fetching $(basename "$dest")"
    curl -fsSL --retry 3 -o "$dest.tmp" "$url" || die "download failed: $url"
    mv "$dest.tmp" "$dest"
}
fetch_jar "https://repo1.maven.org/maven2/com/badlogicgames/gdx/gdx-jnigen/2.3.1/gdx-jnigen-2.3.1.jar" \
    "$JARS/gdx-jnigen-2.3.1.jar"
fetch_jar "https://repo1.maven.org/maven2/com/github/javaparser/javaparser-core/3.14.14/javaparser-core-3.14.14.jar" \
    "$JARS/javaparser-core-3.14.14.jar"

say "compiling the Java wrapper (for jnigen)"
(
    cd "$WORK/src"
    mapfile -t JAVA_SOURCES < <(find java-wrapper/src/main/java -name '*.java')
    "$JAVAC" -nowarn -d java-wrapper/target/classes "${JAVA_SOURCES[@]}"
)
mapfile -t JNIGEN_SOURCES < <(find "$WORK/src/jnigen/src/main/java" -name '*.java')
[[ ${#JNIGEN_SOURCES[@]} -gt 0 ]] || die "jnigen sources missing"
"$JAVAC" -cp "$JARS/gdx-jnigen-2.3.1.jar" -d "$WORK/jnigen-classes" \
    "${JNIGEN_SOURCES[@]}"

say "generating native sources"
(
    cd "$WORK/src"
    "$JAVA" -cp "$JARS/gdx-jnigen-2.3.1.jar:$JARS/javaparser-core-3.14.14.jar:$WORK/jnigen-classes" \
        com.codedisaster.steamworks.jnigen.JNICodeGenerator >"$WORK/jnigen.log"
)
[[ -n "$(find "$WORK/src/java-wrapper/src/main/native" -name '*.cpp' -print -quit)" ]] ||
    die "jnigen produced no sources (see $WORK/jnigen.log)"

# Two more SDK removals that steamworks4j 1.9.0 still calls. Both are
# source-level shims; the Steam shim still provides the underlying behaviour.
if [[ "$VARIANT" == osaris-1.9.0 ]]; then
    USER_CPP="$WORK/src/java-wrapper/src/main/native/com_codedisaster_steamworks_SteamUserNative.cpp"
    perl -pi -e 's/GetAuthSessionTicket\(&authTicket\[bufferOffset\], bufferCapacity, \(uint32\*\) sizeInBytes\)/GetAuthSessionTicket(\&authTicket[bufferOffset], bufferCapacity, (uint32*) sizeInBytes, nullptr)/' "$USER_CPP"
    grep -q 'sizeInBytes, nullptr' "$USER_CPP" ||
        die "GetAuthSessionTicket SDK-1.64 shim did not apply"
    STATS_CPP="$WORK/src/java-wrapper/src/main/native/com_codedisaster_steamworks_SteamUserStatsNative.cpp"
    perl -pi -e 's/return SteamUserStats\(\)->RequestCurrentStats\(\);/return true;/' "$STATS_CPP"
    grep -q '^\s*return true;' "$STATS_CPP" ||
        die "RequestCurrentStats SDK-1.64 shim did not apply"
fi

say "compiling $JNI_NAME ($CXX)"
mapfile -t NATIVE_SOURCES < <(find "$WORK/src/java-wrapper/src/main/native" -name '*.cpp' | sort)
if [[ -n "$COMPAT" ]]; then
    NATIVE_SOURCES+=("$ROOT/steamworks4j-build/$COMPAT")
fi
mkdir -p "$OUT"
"$CXX" -std=c++11 -fPIC -shared -O2 -DNDEBUG -DLINUX \
    -I"$WORK/src/java-wrapper/src/main/native/include/jni" \
    -I"$WORK/src/java-wrapper/src/main/native/include/jni/linux" \
    -I"$WORK/src/java-wrapper/src/main/native" \
    -I"$SDK/include" -I"$SDK/include/steam" \
    "${NATIVE_SOURCES[@]}" \
    -L"$SDK/lib/steam" -lsteam_api \
    -Wl,-rpath,'$ORIGIN' -Wl,-soname,"$JNI_NAME" \
    -o "$OUT/$JNI_NAME"
cp -f "$SDK/lib/steam/libsteam_api.so" "$OUT/$API_NAME"
# A 64-suffixed pair still has a NEEDED on the shim's own SONAME
# (`libsteam_api.so`); ship both names so $ORIGIN resolves either way.
if [[ -n "$SUFFIX" ]]; then
    cp -f "$SDK/lib/steam/libsteam_api.so" "$OUT/libsteam_api.so"
fi

# --- verify the ABI the target game expects ----------------------------------
ours="$WORK/ours-symbols.txt"
nm -D --defined-only "$OUT/$JNI_NAME" | awk '{print $3}' | grep '^Java_' | sort -u > "$ours"
count="$(wc -l < "$ours")"

if (( FAIR )); then
    expected="$WORK/expected-symbols.txt"
    grep -v '^#' "$ROOT/steam-stub/symbols.txt" | sort -u > "$expected"
    missing="$(comm -23 "$expected" "$ours")"
    extra="$(comm -13 "$expected" "$ours")"
    [[ -z "$missing" ]] || {
        echo "$missing" | sed 's/^/  missing: /' >&2
        die "$(echo "$missing" | wc -l) FAIR symbols are not exported"
    }
    [[ -z "$extra" ]] || echo "$extra" | sed 's/^/  note: extra symbol: /'
else
    for symbol in \
        Java_com_codedisaster_steamworks_SteamAPI_nativeInit \
        Java_com_codedisaster_steamworks_SteamFriendsNative_createCallback \
        Java_com_codedisaster_steamworks_SteamUGCNative_createCallback; do
        grep -qx "$symbol" "$ours" || die "missing core symbol: $symbol"
    done
    (( count >= 300 )) || die "only $count Java_* symbols exported"
fi

if [[ "$VARIANT" == osaris-1.9.0 ]]; then
    for name in createCallback initRelayNetworkAccess getRelayNetworkStatus \
        connectP2P createListenSocketP2P acceptConnection closeConnection \
        closeListenSocket sendMessageToConnection receiveMessagesOnConnection \
        flushMessages createPollGroup destroyPollGroup setConnectionPollGroup \
        receiveMessagesOnPollGroup initAuthentication getAuthenticationStatus; do
        symbol="Java_com_codedisaster_steamworks_SteamNetworkingSocketsNative_$name"
        grep -qx "$symbol" "$ours" || die "missing Osaris symbol: $symbol"
    done
fi

for lib in "$OUT/$JNI_NAME" "$OUT/$API_NAME"; do
    case "$(file -b "$lib")" in
        *AArch64* | *aarch64*)
            [[ "$ARCH" == aarch64 ]] || die "$lib is not $ARCH" ;;
        *x86-64*)
            [[ "$ARCH" == x86_64 ]] || die "$lib is not $ARCH" ;;
        *)
            die "$lib has an unknown architecture" ;;
    esac
done
say "exports: $count Java_* symbols"
say "output: $OUT"
ls -l "$OUT"
sha256sum "$OUT"/*.so
