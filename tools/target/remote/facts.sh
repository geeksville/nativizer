#!/usr/bin/env bash
# facts.sh -- environment report from a test target.
#
# Runs on the device (streamed over ssh by target.sh) or inside the devcontainer
# (TARGET_LOCAL=1). Read-only: never modifies the Steam install.
#
# usage: facts.sh [APPID]   (default appid 1169040 = Necesse)
set -uo pipefail

APPID="${1:-1169040}"

say() { printf '%-24s %s\n' "$1" "$2"; }
have() { command -v "$1" >/dev/null 2>&1; }

say hostname "$(uname -n)"
say kernel "$(uname -r)"
say machine "$(uname -m)"
if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    say os "$( . /etc/os-release; printf '%s' "${PRETTY_NAME:-unknown}" )"
fi
say session-type "${XDG_SESSION_TYPE:-<unset>}"
say display "${DISPLAY:-<unset>}"
say wayland-display "${WAYLAND_DISPLAY:-<unset>}"
say gamescope-display "${GAMESCOPE_WAYLAND_DISPLAY:-<unset>}"
say xdg-runtime-dir "${XDG_RUNTIME_DIR:-<unset>}"
say ld-preload "${LD_PRELOAD:-<unset>}"
cpu_model="$(awk -F': ' '/^(model name|Hardware|Processor)/{print $2; exit}' /proc/cpuinfo 2>/dev/null)"
if [[ -z "$cpu_model" && -r /sys/devices/soc0/machine ]]; then
    cpu_model="$(tr -d '\n' < /sys/devices/soc0/machine)"
fi
say cpu-model "${cpu_model:-?}"
say cpu-count "$(nproc 2>/dev/null || echo '?')"
if [[ -r /sys/devices/virtual/dmi/id/product_name ]]; then
    say device "$(tr -d '\n' < /sys/devices/virtual/dmi/id/product_name)"
fi
say mem-total "$(awk '/^MemTotal:/{printf "%.1f GB", $2/1048576}' /proc/meminfo 2>/dev/null || echo '?')"

# Prefer a nativizer-provisioned runtime: many handhelds ship no system JVM.
sys_java="$(command -v java || true)"
runtime_java=""
for candidate in "$HOME"/.local/share/nativizer/runtimes/*/bin/java; do
    [[ -x "$candidate" ]] && runtime_java="$candidate"
done
say java-path "${runtime_java:-${sys_java:-<missing>}}"
say java-source "$([ -n "$runtime_java" ] && echo runtimes || ([ -n "$sys_java" ] && echo system || echo none))"
runtime_names=""
for dir in "$HOME"/.local/share/nativizer/runtimes/*/; do
    [[ -d "$dir" ]] && runtime_names+="$(basename "$dir") "
done
say java-runtimes "${runtime_names:-<none>}"
java_bin="${runtime_java:-$sys_java}"
if [[ -n "$java_bin" ]]; then
    while IFS= read -r line; do say "java-version" "$line"; done < <("$java_bin" -version 2>&1)
fi
say rsync "$(command -v rsync || echo '<missing>')"
say drm-info "$(command -v drm_info || echo '<missing>')"
say gamescope "$(command -v gamescope || echo '<missing>')"
say mangoapp "$(command -v mangoapp || echo '<missing>')"
say bwrap "$(command -v bwrap || echo '<missing>')"
say drm-nodes "$(ls /dev/dri 2>/dev/null | tr '\n' ' ' || echo '<none>')"
say mesa-vars "MESA_LOADER_DRIVER_OVERRIDE=${MESA_LOADER_DRIVER_OVERRIDE:-<unset>} TU_DEBUG=${TU_DEBUG:-<unset>}"

steam_root=""
for candidate in \
    "$HOME/.steam/steam" \
    "$HOME/.local/share/Steam" \
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"; do
    if [[ -f "$candidate/steamapps/libraryfolders.vdf" ]]; then
        steam_root="$candidate"
        break
    fi
done
say steam-root "${steam_root:-<not found>}"
say sdk64 "$(readlink -f "$HOME/.steam/sdk64" 2>/dev/null || echo '<absent>')"
say sdkarm64 "$(readlink -f "$HOME/.steam/sdkarm64" 2>/dev/null || echo '<absent>')"

if [[ -n "$steam_root" ]]; then
    while IFS= read -r lib; do
        [[ -f "$lib/steamapps/appmanifest_${APPID}.acf" ]] || continue
        acf="$lib/steamapps/appmanifest_${APPID}.acf"
        installdir="$(sed -n 's/^[[:space:]]*"installdir"[[:space:]]*"\([^"]*\)".*/\1/p' "$acf" | head -n1)"
        buildid="$(sed -n 's/^[[:space:]]*"buildid"[[:space:]]*"\([^"]*\)".*/\1/p' "$acf" | head -n1)"
        game="$lib/steamapps/common/$installdir"
        say app-acf "$acf"
        say app-dir "$game"
        say app-buildid "${buildid:-?}"
        if [[ -x "$game/jre/bin/java" ]]; then
            while IFS= read -r line; do say "depot-java" "$line"; done \
                < <("$game/jre/bin/java" -version 2>&1)
        fi
        if have file && [[ -f "$game/jre/bin/java" ]]; then
            say depot-java-elf "$(file -b "$game/jre/bin/java" | cut -c1-60)"
        fi
        if [[ -f "$game/lib/steamworks4j-1.10.2-FAIR.jar" ]]; then
            say steamworks4j "present"
        else
            say steamworks4j "missing"
        fi
        break
    done < <({ printf '%s\n' "$steam_root"; \
        sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' \
            "$steam_root/steamapps/libraryfolders.vdf"; } | awk 'NF && !seen[$0]++')
fi

say state-dir "$HOME/.local/state/nativizer/measure"
say work-dir-exists "$( [[ -d "$HOME/nativizer" ]] && echo yes || echo no )"

# Measurement sources: what the sampler will actually find on this device.
mangohud_lib=""
for candidate in /usr/lib/libMangoHud_shim.so /usr/lib/libMangoHud.so \
    /usr/lib64/libMangoHud_shim.so /usr/lib64/libMangoHud.so \
    /usr/lib/mangohud/libMangoHud_shim.so /usr/lib/mangohud/libMangoHud.so \
    /usr/lib64/mangohud/libMangoHud_shim.so; do
    if [[ -f "$candidate" ]]; then
        mangohud_lib="$candidate"
        break
    fi
done
say mangohud "${mangohud_lib:-<none>}"
for devfreq in /sys/class/devfreq/*; do
    [[ -r "$devfreq/name" ]] || continue
    case "$(cat "$devfreq/name")" in
        *gpu* | *3d*)
            say gpu-devfreq "$(cat "$devfreq/name") cur=$(cat "$devfreq/cur_freq" 2>/dev/null || echo ?) max=$(cat "$devfreq/max_freq" 2>/dev/null || echo ?)"
            ;;
    esac
done
for hwmon in /sys/class/hwmon/hwmon*; do
    [[ -r "$hwmon/name" ]] || continue
    case "$(cat "$hwmon/name")" in
        max34417*|*pmic*)
            [[ -r "$hwmon/power1_input" ]] && \
                say power-rail "$(cat "$hwmon/name") $(cat "$hwmon/power1_input" 2>/dev/null || echo ?)uW"
            ;;
        *bat*)
            say battery "$(cat "$hwmon/name") curr=$(cat "$hwmon/curr1_input" 2>/dev/null || echo ?) in=$(cat "$hwmon/in0_input" 2>/dev/null || echo ?)"
            ;;
    esac
done
for supply in /sys/class/power_supply/*; do
    [[ -r "$supply/type" ]] || continue
    [[ "$(cat "$supply/type")" == "Battery" ]] || continue
    say battery-supply "$(basename "$supply") status=$(cat "$supply/status" 2>/dev/null || echo ?) capacity=$(cat "$supply/capacity" 2>/dev/null || echo ?) current=$(cat "$supply/current_now" 2>/dev/null || echo ?) voltage=$(cat "$supply/voltage_now" 2>/dev/null || echo ?)"
done
cpu_zones=0
thermal_zones=0
for z in /sys/class/thermal/thermal_zone*; do
    [[ -r "$z/type" ]] || continue
    thermal_zones=$((thermal_zones + 1))
    case "$(cat "$z/type" 2>/dev/null)" in
        cpu*) cpu_zones=$((cpu_zones + 1)) ;;
    esac
done
say cpu-thermal-zones "$thermal_zones total, $cpu_zones cpu/cpuss"
if [[ -n "${XDG_RUNTIME_DIR:-}" && -p "$XDG_RUNTIME_DIR/gamescope-stats/stats.pipe" ]]; then
    say gamescope-stats "$XDG_RUNTIME_DIR/gamescope-stats/stats.pipe"
else
    say gamescope-stats "<absent>"
fi
echo FACTS_DONE
