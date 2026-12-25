#!/usr/bin/env bash
# armada-btrfs - make the installed SD card a btrfs (zstd:3) Steam library and
# install the generic /etc automount that keeps it mounted.
#
# Run this on the Armada OS device (e.g. odin3):
#   scp tools/armada-btrfs.sh armada@odin3:
#   ssh -t armada@odin3 '~/armada-btrfs.sh'
# It elevates itself with sudo when needed.
#
# What it does
#   1. Finds the SD card: an mmcblk disk whose /sys/block/<disk>/device/type is
#      "SD", never the disk that holds the system (/, /var, /sysroot, /etc,
#      /boot, /boot/efi).
#   2. Formats it as GPT + btrfs (label --label, default "sdcard") only if it is
#      not already btrfs, after warning about the data loss and asking for
#      confirmation. A card that is already btrfs is left unformatted.
#   3. Writes the metadata a Steam games volume needs: root + steamapps/ (and
#      its standard subdirectories) owned by uid/gid 1000, and the btrfs
#      `compression` property set to zstd:3 on the root subvolume.
#   4. Installs/updates the generic mounter in /etc:
#        /etc/armada/sd-btrfs-mount.sh
#        /etc/udev/rules.d/99-zz-armada-sd-btrfs.rules
#      reloads udev and triggers the card. The mounter handles ANY btrfs SD card
#      (not UUID-bound): it mounts /dev/mmcblk*p* at /run/media/armada/<label>
#      with noatime,compress=zstd:3,discard=async,nodev,nosuid, makes the
#      root a writable Steam library and adds the /run/media/<label> compat
#      symlink. Armada's stock automount (steamos-automount.sh) only accepts ext4.
#
# Usage: armada-btrfs.sh [--yes] [--label LABEL] [--device /dev/mmcblk0] [--dry-run]
#   -y, --yes       do not ask for confirmation before formatting
#       --label L   filesystem label for a new format (default: sdcard)
#       --device D  SD card disk to use (default: auto-detect, e.g. /dev/mmcblk0)
#       --dry-run   print the card and the planned actions, change nothing
#   -h, --help      show this help
set -euo pipefail

OWNER_UID=1000
OWNER_GID=1000
MOUNTER="/etc/armada/sd-btrfs-mount.sh"
RULE="/etc/udev/rules.d/99-zz-armada-sd-btrfs.rules"

LABEL="sdcard"
YES=0
DRY_RUN=0
DEVICE_OPT=""

say() { echo "armada-btrfs: $*"; }
die() { echo "armada-btrfs: error: $*" >&2; exit 1; }

usage() {
    sed -n '2,34p' "$0" | sed 's/^# \{0,1\}//'
}

ORIG_ARGS=("$@")
while [[ $# -gt 0 ]]; do
    case "$1" in
        -y|--yes) YES=1 ;;
        --label)
            [[ $# -ge 2 ]] || die "--label needs a value"
            LABEL="$2"
            shift
            ;;
        --label=*) LABEL="${1#*=}" ;;
        --device)
            [[ $# -ge 2 ]] || die "--device needs a value"
            DEVICE_OPT="$2"
            shift
            ;;
        --device=*) DEVICE_OPT="${1#*=}" ;;
        --dry-run) DRY_RUN=1 ;;
        -h|--help)
            usage
            exit 0
            ;;
        *) die "unknown option: $1 (see --help)" ;;
    esac
    shift
done

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    command -v sudo >/dev/null 2>&1 || die "must be run as root"
    exec sudo -- "$0" "${ORIG_ARGS[@]}"
fi

# True when the disk holds any of the system mounts.
is_system_disk() {
    local disk="$1" target src srcd
    for target in / /var /sysroot /etc /boot /boot/efi; do
        src="$(findmnt -rn -o SOURCE --target "$target" 2>/dev/null | head -n1)" || true
        [[ -n "$src" ]] || continue
        src="${src%%[*}"
        [[ "$src" == /dev/* ]] || continue
        srcd="$(lsblk -no PKNAME "$src" 2>/dev/null | head -n1)" || true
        [[ -n "$srcd" ]] || srcd="${src#/dev/}"
        [[ "$srcd" == "$disk" ]] && return 0
    done
    return 1
}

find_sd_card() {
    local disk sys
    local -a found=()
    if [[ -n "$DEVICE_OPT" ]]; then
        [[ -b "$DEVICE_OPT" ]] || die "not a block device: $DEVICE_OPT"
        disk="$(basename "$(readlink -f "$DEVICE_OPT")")"
        [[ "$disk" =~ ^mmcblk[0-9]+$ ]] || die "--device expects an SD card disk such as /dev/mmcblk0"
        [[ -r "/sys/block/$disk/device/type" && "$(cat "/sys/block/$disk/device/type")" == "SD" ]] \
            || die "/dev/$disk is not an SD card"
        found=("$disk")
    else
        for sys in /sys/block/mmcblk[0-9]*; do
            [[ -e "$sys" ]] || continue
            disk="${sys##*/}"
            [[ "$disk" =~ ^mmcblk[0-9]+$ ]] || continue
            [[ -b "/dev/$disk" ]] || continue
            [[ -r "$sys/device/type" && "$(cat "$sys/device/type")" == "SD" ]] || continue
            found+=("$disk")
        done
        (( ${#found[@]} > 0 )) || die "no SD card found (looked for mmcblk* disks with device/type == SD)"
        (( ${#found[@]} == 1 )) || die "multiple SD cards found (${found[*]}); pass --device /dev/<disk>"
    fi
    DISK="${found[0]}"
    is_system_disk "$DISK" && die "/dev/$DISK holds the system storage; refusing"
    PART="${DISK}p1"
    VOL="/dev/${PART}"
    return 0
}

human_size() {
    local bytes="$1"
    if command -v numfmt >/dev/null 2>&1; then
        numfmt --to=iec --suffix=B "$bytes"
    else
        awk -v b="$bytes" 'BEGIN { u="B"; split("KiB MiB GiB TiB", a); for (i=1; i<=4 && b >= 1024; i++) { b/=1024; u=a[i] } printf "%.1f%s\n", b, u }'
    fi
}

card_info() {
    local model size fstype label
    model="$(cat "/sys/block/${DISK}/device/name" 2>/dev/null || echo "unknown")"
    size="$(lsblk -dnbo SIZE "/dev/${DISK}" 2>/dev/null || echo 0)"
    fstype="$(blkid -o value -s TYPE "$VOL" 2>/dev/null || true)"
    label="$(blkid -o value -s LABEL "$VOL" 2>/dev/null || true)"
    echo "  device : /dev/$DISK  (partition /dev/$PART)"
    echo "  model  : $model"
    echo "  size   : $(human_size "$size")"
    echo "  current: ${fstype:-none}${label:+ (label $label)}"
}

unmount_card() {
    local mp mounts
    mounts="$(lsblk -npo MOUNTPOINTS "/dev/$DISK" 2>/dev/null || lsblk -npo MOUNTPOINT "/dev/$DISK" 2>/dev/null || true)"
    while read -r mp; do
        [[ -n "$mp" ]] || continue
        say "unmounting $mp"
        umount "$mp" || die "failed to unmount $mp; close anything using the card and retry"
    done < <(printf '%s\n' "$mounts" | awk 'NF' | sort -u)
}

# drop broken /run/media compat symlinks left over from a previous label
cleanup_stale_links() {
    find /run/media -maxdepth 1 -xdev -xtype l -exec rm -f -- {} + 2>/dev/null || true
}

format_card() {
    say "formatting /dev/$DISK: GPT + mkfs.btrfs -L $LABEL"
    wipefs -a "$VOL" >/dev/null 2>&1 || true
    wipefs -a "/dev/$DISK" >/dev/null
    parted --script "/dev/$DISK" mklabel gpt mkpart primary 0% 100%
    udevadm settle 2>/dev/null || true
    for _ in $(seq 1 20); do
        [[ -b "$VOL" ]] && break
        sleep 0.25
        udevadm settle 2>/dev/null || true
    done
    [[ -b "$VOL" ]] || die "partition /dev/$PART did not appear after partitioning"
    mkfs.btrfs -f -L "$LABEL" "$VOL"
    sync
    udevadm settle 2>/dev/null || true
}

# The generic mounter installed as /etc/armada/sd-btrfs-mount.sh.
write_mounter() {
    cat > "$1" <<'MOUNTER_EOF'
#!/usr/bin/bash
# /etc/armada/sd-btrfs-mount.sh - mount/unmount btrfs SD cards as Steam libraries.
#
# Installed by tools/armada-btrfs.sh.  Armada's stock SD automount
# (/usr/lib/hwsupport/steamos-automount.sh) only accepts ext4, so btrfs cards
# are handled here via udev rule 99-zz-armada-sd-btrfs.rules:
#
#   /etc/armada/sd-btrfs-mount.sh add|remove <devbase>
#
# add:    mount /dev/<devbase> at /run/media/armada/<label> with the SD-card
#         options below, make the root a writable Steam library (root +
#         steamapps/ owned by uid 1000) and add the /run/media/<label> link.
# remove: unmount it and drop stale /run/media symlinks.
set -u

ACTION="${1:-}"
DEVBASE="${2:-}"
if [[ -z "$ACTION" || -z "$DEVBASE" ]]; then
    echo "usage: $0 {add|remove} <devbase>" >&2
    exit 1
fi

DEVICE="/dev/${DEVBASE}"
# Mount options for a removable SD card used as a Steam library:
#   noatime       - do not write inode access times (it implies nodiratime);
#                   game files are read constantly, so atime updates would be
#                   pure write amplification and flash wear
#   compress=...  - zstd:3 for new data (the root subvolume's `compression`
#                   property is set to the same); plain `compress` skips
#                   incompressible assets (audio/video/textures) instead of
#                   wasting CPU, and reads stay fast (zstd decompression is)
#   discard=async - batched background TRIM; SD cards expose discard (on odin3:
#                   104 MiB max / 4 MiB granularity).  Use nodiscard if a
#                   particular card's discard implementation is slow or buggy
#   nodev,nosuid  - hardening for removable media; noexec is deliberately NOT
#                   set because Steam runs games directly from this mount
# The kernel adds `ssd` (the card is non-rotational) and `space_cache=v2`
# itself.  Keep the btrfs defaults: checksums (datacow/datasum) stay on because
# they catch SD bit rot; no autodefrag (extra writes); barriers on and
# commit=30 (raising commit= writes less often but loses more on power loss).
MOUNT_OPTS="noatime,compress=zstd:3,discard=async,nodev,nosuid"
OWNER_UID=1000
OWNER_GID=1000

# only SD card partitions such as mmcblk0p1
if [[ ! "$DEVBASE" =~ ^mmcblk[0-9]+p[0-9]+$ ]]; then
    exit 0
fi
DISK="${DEVBASE%p*}"

# must be a real SD card, not the eMMC/boot device (on a real removal the sysfs
# node may already be gone, so only the add path requires it)
if [[ -r "/sys/block/${DISK}/device/type" ]]; then
    if [[ "$(cat "/sys/block/${DISK}/device/type")" != "SD" ]]; then
        exit 0
    fi
elif [[ "$ACTION" == "add" ]]; then
    exit 0
fi

is_system_disk() {
    local target src srcd
    for target in / /var /sysroot /etc /boot /boot/efi; do
        src="$(findmnt -rn -o SOURCE --target "$target" 2>/dev/null | head -n1)" || true
        [[ -n "$src" ]] || continue
        src="${src%%[*}"
        [[ "$src" == /dev/* ]] || continue
        srcd="$(lsblk -no PKNAME "$src" 2>/dev/null | head -n1)" || true
        [[ -n "$srcd" ]] || srcd="${src#/dev/}"
        if [[ "$srcd" == "$DISK" ]]; then
            return 0
        fi
    done
    return 1
}

mount_point() {
    findmnt -rn -o TARGET --source "$DEVICE" 2>/dev/null | head -n1
}

do_add() {
    if is_system_disk; then
        exit 0
    fi
    udevadm settle 2>/dev/null || true
    [[ -b "$DEVICE" ]] || exit 0
    local fstype label mp link
    fstype="$(blkid -o value -s TYPE "$DEVICE" 2>/dev/null)" || fstype=""
    if [[ "$fstype" != "btrfs" ]]; then
        exit 0
    fi
    if [[ -n "$(mount_point)" ]]; then
        exit 0
    fi
    label="$(blkid -o value -s LABEL "$DEVICE" 2>/dev/null)" || label=""
    [[ -n "$label" ]] || label="$DEVBASE"
    label="${label//\//_}"
    mp="/run/media/armada/${label}"
    # a card pulled without a clean remove event can leave a stale mount here;
    # unmount it before mounting the fresh card
    if findmnt -rn -o TARGET --mountpoint "$mp" >/dev/null 2>&1; then
        local cur_src
        cur_src="$(findmnt -rn -o SOURCE --mountpoint "$mp" 2>/dev/null | head -n1)" || cur_src=""
        if [[ -z "$cur_src" || "$cur_src" == "<missing disk>" || ! -b "$cur_src" ]]; then
            umount "$mp" 2>/dev/null || umount -l "$mp" 2>/dev/null || true
        else
            exit 0
        fi
    fi
    mkdir -p "$mp"
    if ! mount -t btrfs -o "$MOUNT_OPTS" "$DEVICE" "$mp"; then
        echo "sd-btrfs-mount: failed to mount ${DEVICE} at ${mp}" >&2
        exit 2
    fi
    # default compression for this subvolume + Steam volume metadata: writable
    # root, steamapps/ present (Steam auto-adds drives that contain it)
    btrfs property set "$mp" compression zstd:3 2>/dev/null || true
    mkdir -p "${mp}/steamapps"
    chown "${OWNER_UID}:${OWNER_GID}" "$mp" "${mp}/steamapps" 2>/dev/null || true
    if command -v setpriv >/dev/null 2>&1; then
        if ! setpriv --clear-groups --reuid "$OWNER_UID" --regid "$OWNER_GID" test -w "$mp"; then
            chmod 777 "$mp" 2>/dev/null || true
        fi
    fi
    link="/run/media/${label}"
    if [[ ! -e "$link" ]]; then
        ln -s -- "$mp" "$link" 2>/dev/null || true
    fi
    echo "sd-btrfs-mount: mounted ${DEVICE} at ${mp} (${MOUNT_OPTS})"
}

do_remove() {
    local mp fstype target src
    # udev remove while the device still exists (eject / udevadm trigger): unmount by source
    mp="$(mount_point)"
    if [[ -n "$mp" ]]; then
        fstype="$(findmnt -rn -o FSTYPE --source "$DEVICE" 2>/dev/null | head -n1)" || fstype=""
        if [[ "$fstype" == "btrfs" ]]; then
            umount "$mp" 2>/dev/null || umount -l "$mp" 2>/dev/null || true
            echo "sd-btrfs-mount: unmounted ${mp}"
        fi
        find /run/media -maxdepth 1 -xdev -type l -lname "$mp" -exec rm -f -- {} + 2>/dev/null || true
    fi
    # real card removal: the /dev node is gone and btrfs reports the source as
    # "<missing disk>", so findmnt --source cannot match; unmount any stale
    # btrfs mount under /run/media/armada that no longer has a device
    while read -r target; do
        [[ -n "$target" ]] || continue
        [[ "$target" == /run/media/armada/* ]] || continue
        src="$(findmnt -rn -o SOURCE --mountpoint "$target" 2>/dev/null | head -n1)" || src=""
        if [[ -z "$src" || "$src" == "<missing disk>" || ! -b "$src" ]]; then
            umount "$target" 2>/dev/null || umount -l "$target" 2>/dev/null || true
            echo "sd-btrfs-mount: unmounted stale ${target}"
            find /run/media -maxdepth 1 -xdev -type l -lname "$target" -exec rm -f -- {} + 2>/dev/null || true
        fi
    done < <(findmnt -rn -o TARGET -t btrfs 2>/dev/null)
    find /run/media -maxdepth 1 -xdev -xtype l -exec rm -f -- {} + 2>/dev/null || true
}

case "$ACTION" in
    add)
        do_add
        ;;
    remove)
        do_remove
        ;;
    *)
        echo "usage: $0 {add|remove} <devbase>" >&2
        exit 1
        ;;
esac
MOUNTER_EOF
}

# The udev rule installed as /etc/udev/rules.d/99-zz-armada-sd-btrfs.rules.
write_rule() {
    cat > "$1" <<'RULE_EOF'
# Mount btrfs SD cards as Steam libraries. Armada's stock automount
# (steamos-automount.sh) only accepts ext4. Installed by tools/armada-btrfs.sh.
ACTION=="add", SUBSYSTEM=="block", KERNEL=="mmcblk[0-9]*p[0-9]*", \
  ENV{ID_FS_USAGE}=="filesystem", ENV{ID_FS_TYPE}=="btrfs", \
  RUN+="/bin/systemd-run --no-block --collect /etc/armada/sd-btrfs-mount.sh add %k"
ACTION=="remove", SUBSYSTEM=="block", KERNEL=="mmcblk[0-9]*p[0-9]*", \
  RUN+="/bin/systemd-run --no-block --collect /etc/armada/sd-btrfs-mount.sh remove %k"
RULE_EOF
}

install_mounter() {
    local tmp
    tmp="$(mktemp -d)"
    write_mounter "$tmp/sd-btrfs-mount.sh"
    write_rule "$tmp/99-zz-armada-sd-btrfs.rules"
    install -d -m 0755 /etc/armada /etc/udev/rules.d
    if cmp -s "$tmp/sd-btrfs-mount.sh" "$MOUNTER"; then
        say "$MOUNTER is up to date"
    else
        install -m 0755 -o root -g root "$tmp/sd-btrfs-mount.sh" "$MOUNTER"
        say "installed $MOUNTER"
    fi
    if cmp -s "$tmp/99-zz-armada-sd-btrfs.rules" "$RULE"; then
        say "$RULE is up to date"
    else
        install -m 0644 -o root -g root "$tmp/99-zz-armada-sd-btrfs.rules" "$RULE"
        say "installed $RULE"
    fi
    rm -rf "$tmp"
}

# Make the mounted filesystem look like a Steam games volume: zstd:3 default on
# the root subvolume, steamapps/ skeleton owned by uid/gid 1000, writable root.
# Runs on the final mount point (the /etc mounter already mounted it and created
# steamapps/); mounting it anywhere temporary would make Steam add that path as
# a stray library.
write_steam_metadata() {
    local mp sub
    local subdirs=(common downloading temp shadercache compatdata workshop sourcemods)
    mp="$(findmnt -rn -o TARGET --source "$VOL" 2>/dev/null | head -n1)" || true
    [[ -n "$mp" ]] || die "$VOL is not mounted; refusing to write metadata"
    say "writing Steam library metadata on $mp"
    btrfs property set "$mp" compression zstd:3 2>/dev/null \
        || say "warning: could not set the btrfs compression property"
    mkdir -p "$mp/steamapps"
    for sub in "${subdirs[@]}"; do
        mkdir -p "$mp/steamapps/$sub"
    done
    chown "${OWNER_UID}:${OWNER_GID}" "$mp" "$mp/steamapps"
    for sub in "${subdirs[@]}"; do
        chown "${OWNER_UID}:${OWNER_GID}" "$mp/steamapps/$sub" 2>/dev/null || true
    done
    if command -v setpriv >/dev/null 2>&1; then
        if ! setpriv --clear-groups --reuid "$OWNER_UID" --regid "$OWNER_GID" test -w "$mp"; then
            chmod 777 "$mp" || true
        fi
    fi
    sync
}

# Reload udev, trigger the card and wait for the /etc mounter to mount it.
ensure_mounted_by_mounter() {
    local mp
    mp="$(findmnt -rn -o TARGET --source "$VOL" 2>/dev/null | head -n1)" || true
    if [[ -n "$mp" && "$mp" != /run/media/armada/* ]]; then
        say "unmounting $mp so the /etc mounter can mount it under /run/media/armada"
        umount "$mp" || die "failed to unmount $mp"
    fi
    udevadm control --reload 2>/dev/null || true
    udevadm trigger --action=add --sysname-match="$PART"
    for _ in $(seq 1 30); do
        mp="$(findmnt -rn -o TARGET --source "$VOL" 2>/dev/null | head -n1)" || true
        [[ -n "$mp" ]] && break
        sleep 0.25
    done
    if [[ -z "$mp" ]]; then
        say "warning: $VOL is not mounted yet; check: journalctl -b | grep sd-btrfs-mount; udevadm info --name=$VOL"
        return 1
    fi
    say "mounted: $(findmnt -no SOURCE,TARGET,FSTYPE,OPTIONS "$mp" 2>/dev/null)"
}

main() {
    local ans="" is_btrfs=0
    find_sd_card
    say "SD card found:"
    card_info
    if [[ -b "$VOL" && "$(blkid -o value -s TYPE "$VOL" 2>/dev/null || true)" == "btrfs" ]]; then
        is_btrfs=1
    fi
    if (( DRY_RUN )); then
        if (( is_btrfs )); then
            say "[dry-run] card is already btrfs: the format would be skipped"
        else
            say "[dry-run] card is not btrfs: would FORMAT /dev/$DISK (GPT + mkfs.btrfs -L $LABEL) after confirmation"
        fi
        say "[dry-run] would install $MOUNTER + $RULE, write steamapps/ metadata and trigger the mount"
        return 0
    fi
    if (( is_btrfs )); then
        say "card is already btrfs (label: $(blkid -o value -s LABEL "$VOL" 2>/dev/null || echo none)); skipping format"
        cleanup_stale_links
        unmount_card
    else
        echo
        echo "WARNING: this will FORMAT the SD card and erase everything on it:"
        card_info
        echo
        if (( YES == 0 )); then
            if [[ -r /dev/tty ]]; then
                read -r -p "Type 'yes' to format /dev/$DISK as btrfs: " ans < /dev/tty || true
            fi
            case "$ans" in
                yes|YES|y|Y) ;;
                *) die "aborted, nothing was changed (pass --yes to format unattended)" ;;
            esac
        fi
        cleanup_stale_links
        unmount_card
        format_card
    fi
    install_mounter
    ensure_mounted_by_mounter
    write_steam_metadata
    echo
    say "done: /dev/$DISK is a btrfs (zstd:3) Steam library, auto-mounted on insert and at boot."
    say "Steam auto-adds a mounted drive that has steamapps/ (see Settings -> Storage)."
}

main "$@"
