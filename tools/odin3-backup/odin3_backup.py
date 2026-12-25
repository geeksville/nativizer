#!/usr/bin/env python3
"""odin3_backup.py - back up / restore the hand-made parts of our odin3 (Armada OS).

Runs ON the odin3 (Armada OS), writes to the SD card. Standard library only;
each group is a GNU tar archive (keeps owners, modes, symlinks). See README.md.

    sudo python3 odin3_backup.py backup       # before wiping the flash
    sudo python3 odin3_backup.py status       # what is on the SD card
    sudo python3 odin3_backup.py restore      # on the freshly installed Armada
    sudo python3 odin3_backup.py uninstall    # remove the backup from the SD card
    sudo python3 odin3_backup.py groups       # list the groups
"""
from __future__ import annotations

import argparse
import filecmp
import hashlib
import json
import os
import pwd
import shutil
import socket
import subprocess
import sys
import tempfile
import time

TOOL = "odin3_backup"
VERSION = 1
BACKUP_NAME = "odin3-backup"
USER = os.environ.get("ODIN3_BACKUP_USER", "armada")
HOME_ABS = f"/home/{USER}"
SD_FS = {"ext4", "ext3", "ext2", "xfs", "btrfs", "vfat", "exfat", "f2fs"}
MARKER = "manifest.json"


def rel(p: str) -> str:
    """Archive member path: absolute path without the leading slash (tar -C /)."""
    return p.lstrip("/")


def human(n: float) -> str:
    n = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TiB"


class Group:
    def __init__(self, name, desc, paths, excludes=(), optional=False):
        self.name = name
        self.desc = desc
        self.paths = [p.replace("{home}", HOME_ABS) for p in paths]
        self.excludes = [rel(e.replace("{home}", HOME_ABS)) for e in excludes]
        self.optional = optional


def group_defs() -> list[Group]:
    """Canonical order: `etc` first so the restore puts the hostname back early."""
    return [
        Group("etc", "our /etc customisations: /etc/armada (incl. the btrfs SD-card mounter), hostname+locale, "
                      "vela-npu units/sudoers, decky plugin_loader.service, the btrfs SD-card udev rule",
              ["/etc/armada", "/etc/hostname", "/etc/localtime", "/etc/locale.conf", "/etc/vconsole.conf",
               "/etc/systemd/system/plugin_loader.service",
               "/etc/systemd/system/vela-npu-boot.service",
               "/etc/systemd/system/multi-user.target.wants/vela-npu.service",
               "/etc/systemd/system/multi-user.target.wants/vela-npu-boot.service",
               "/etc/sudoers.d/vela-npu-update",
               "/etc/udev/rules.d/99-zz-armada-sd-btrfs.rules"]),
        Group("accounts", "/etc/sudoers + /etc/sudoers.d, passwd/group/gshadow/shadow "
                          "(restore re-applies sudoers and armada's password hash; the others are "
                          "compared, not overwritten)",
              ["/etc/sudoers", "/etc/sudoers.d", "/etc/passwd", "/etc/group",
               "/etc/gshadow", "/etc/shadow"]),
        Group("ssh", "SSH host keys + sshd config + ~/.ssh (logins today are Tailscale SSH; no authorized_keys)",
              ["{home}/.ssh", "/etc/ssh/sshd_config", "/etc/ssh/sshd_config.d",
               "/etc/ssh/ssh_host_ed25519_key", "/etc/ssh/ssh_host_ed25519_key.pub",
               "/etc/ssh/ssh_host_ecdsa_key", "/etc/ssh/ssh_host_ecdsa_key.pub",
               "/etc/ssh/ssh_host_rsa_key", "/etc/ssh/ssh_host_rsa_key.pub"]),
        Group("tailscale", "Tailscale auth/node state (resumes this node in the tailnet) + the enable link "
                           "(tailscale is in the Armada image, but tailscaled is disabled on a fresh install)",
              ["/var/lib/tailscale", "/etc/default/tailscale", "/etc/tailscale",
               "/etc/systemd/system/multi-user.target.wants/tailscaled.service"],
              ["/var/lib/tailscale/tailscaled.log*.txt", "/var/lib/tailscale/tailscaled.log.conf"]),
        Group("wifi", "NetworkManager connection profiles (contains the wifi PSK - secrets)",
              ["/etc/NetworkManager/system-connections"]),
        Group("vela-npu", "Vela NPU system extension + QNN/DSP files + updater helper",
              ["/var/lib/extensions/armada-vela-npu.raw", "/var/lib/extensions/armada-vela-npu-qnn",
               "/var/lib/vela-npu"],
              ["/var/lib/vela-npu/.backup"]),
        Group("homebrew", "Decky homebrew: our plugins + settings (incl. Vela upscale kits) + data; the loader "
                          "binary and armada's own plugins are re-shipped by the image",
              ["{home}/homebrew"],
              ["{home}/homebrew/logs", "{home}/homebrew/services",
               "{home}/homebrew/plugins/armada-control",
               "{home}/homebrew/plugins/armada-emulation",
               "{home}/homebrew/plugins/armada-store",
               "{home}/homebrew/settings/upscale/sgsr3-logs"]),
        Group("machlator-dev", "our Machlator dev build (Steam compatibilitytools.d/machlator-dev)",
              ["{home}/.local/share/Steam/compatibilitytools.d/machlator-dev"]),
        Group("home-config", "~/.config (minus the mod-manager cache/logs), armada turnip drivers, vela launcher",
              ["{home}/.config", "{home}/.local/share/armada/turnip", "{home}/.local/share/vela"],
              ["{home}/.config/AmethystModManager/download_cache",
               "{home}/.config/AmethystModManager/logs",
               "{home}/.config/AmethystModManager/run-qt-stderr.log"]),
        Group("nativizer", "nativizer runtimes + payloads (~/.local/share/nativizer minus run/)",
              ["{home}/.local/share/nativizer"], ["{home}/.local/share/nativizer/run"]),
        # opt-in groups (--groups all, or name them)
        Group("apps", "Amethyst Mod Manager AppImage (~/Applications)", ["{home}/Applications"], optional=True),
        Group("games", "Factorio saves (~/.factorio)", ["{home}/.factorio"], optional=True),
        Group("machlator", "packaged Machlator compat tool (non-dev)",
              ["{home}/.local/share/Steam/compatibilitytools.d/machlator"], optional=True),
        Group("eden-debug", "Eden crash-debug leftovers (/etc/eden-core-hook, coredump tuning)",
              ["/etc/eden-core-hook", "/etc/systemd/coredump.conf.d"], optional=True),
    ]


def need_root() -> None:
    if os.geteuid() == 0:
        return
    me = os.path.abspath(__file__) if "__file__" in globals() else None
    if not me or not os.path.isfile(me):
        sys.exit("odin3_backup: run as root (sudo); cannot re-exec from stdin")
    os.execvp("sudo", ["sudo", sys.executable, me] + sys.argv[1:])


def run(cmd, check=True, quiet=False):
    if not quiet:
        print("  $ " + " ".join(cmd))
    p = subprocess.run(cmd, text=True, check=False)
    if check and p.returncode != 0:
        sys.exit(f"command failed ({p.returncode}): {' '.join(cmd)}")
    return p


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def mounts_by_point() -> dict:
    info = {}
    try:
        with open("/proc/self/mounts", "r", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    info[parts[1].replace("\\040", " ")] = (parts[0], parts[2])
    except OSError:
        pass
    return info


def sdcard_candidates() -> list:
    """Mounted removable volumes (ext4/vfat/...) under /run/media, /media, /mnt; most free first."""
    out = []
    for mp, (_src, fs) in mounts_by_point().items():
        if fs not in SD_FS:
            continue
        if not (mp.startswith("/run/media/") or mp.startswith("/media/") or
                mp.startswith("/var/mnt/") or mp.startswith("/mnt/")):
            continue
        if not os.path.isdir(mp):
            continue
        try:
            st = os.statvfs(mp)
        except OSError:
            continue
        out.append((mp, st.f_bavail * st.f_frsize, fs))
    return sorted(out, key=lambda t: -t[1])


def probe_root(path: str) -> str:
    """A directory that holds manifest.json, or one that contains odin3-backup/."""
    for cand in (path, os.path.join(path, BACKUP_NAME)):
        if os.path.isfile(os.path.join(cand, MARKER)):
            return cand
    return path


def resolve_backup_root(arg_dest) -> str:
    """Existing backup root (restore / status / uninstall)."""
    if arg_dest:
        root = probe_root(os.path.expanduser(arg_dest))
        if not os.path.isfile(os.path.join(root, MARKER)):
            sys.exit(f"no {MARKER} under {arg_dest} (and no {BACKUP_NAME}/ inside it)")
        return root
    for mp, _free, _fs in sdcard_candidates():
        root = os.path.join(mp, BACKUP_NAME)
        if os.path.isfile(os.path.join(root, MARKER)):
            return root
    cands = sdcard_candidates()
    extra = ("; mounted volumes: " + ", ".join(c[0] for c in cands)) if cands else ""
    sys.exit(f"no {BACKUP_NAME}/ backup found on a mounted SD card{extra}. "
             f"Pass --dest <dir> (e.g. --dest /run/media/{USER}/sd1tb/{BACKUP_NAME}).")


def resolve_new_backup_root(arg_dest) -> str:
    """Where a new backup goes: --dest, or <largest SD card>/odin3-backup."""
    if arg_dest:
        p = os.path.expanduser(arg_dest)
        if os.path.basename(os.path.normpath(p)) != BACKUP_NAME:
            p = os.path.join(p, BACKUP_NAME)
        return p
    cands = sdcard_candidates()
    if not cands:
        sys.exit("no SD card / removable volume found (looked under /run/media, /media, /var/mnt, /mnt). "
                 "Pass --dest <dir> explicitly.")
    mp, free, fs = cands[0]
    print(f"SD card: {mp} ({fs}, {human(free)} free)")
    return os.path.join(mp, BACKUP_NAME)


def os_info() -> dict:
    out = {}
    try:
        with open("/etc/os-release", "r", errors="replace") as f:
            for line in f:
                if "=" in line:
                    k, v = line.rstrip("\n").split("=", 1)
                    out[k] = v.strip('"')
    except OSError:
        pass
    return {k: out[k] for k in ("NAME", "VERSION", "IMAGE_VERSION", "BUILD_ID") if k in out}


def wheel_nopasswd() -> bool:
    """Does some sudoers file give %wheel passwordless sudo (our 2026-12-14 tweak)?"""
    files = ["/etc/sudoers"]
    d = "/etc/sudoers.d"
    if os.path.isdir(d):
        files += [os.path.join(d, f) for f in sorted(os.listdir(d))]
    for path in files:
        try:
            with open(path, "r", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if s.startswith("#"):
                        continue
                    if "%wheel" in s and "NOPASSWD" in s and "ALL" in s:
                        return True
        except OSError:
            continue
    return False


def select_groups(args, manifest_names=None) -> list:
    """Group definitions to act on, in canonical order.

    No --groups: backup = the default (non-optional) groups; restore = every
    group recorded in the manifest. `--groups` takes names, `default` or `all`;
    `--skip a,b` removes names afterwards.
    """
    defs = group_defs()
    names = {g.name for g in defs}
    if args.groups:
        want = []
        for tok in args.groups.split(","):
            tok = tok.strip()
            if not tok:
                continue
            if tok == "default":
                want += [g.name for g in defs if not g.optional]
            elif tok == "all":
                want += [g.name for g in defs]
            elif tok in names:
                want.append(tok)
            else:
                sys.exit(f"unknown group '{tok}' (see: odin3_backup.py groups)")
        wanted = set(want)
    elif manifest_names is not None:
        wanted = set(manifest_names)
    else:
        wanted = {g.name for g in defs if not g.optional}
    for tok in (args.skip or "").split(","):
        wanted.discard(tok.strip())
    return [g for g in defs if g.name in wanted]


def load_manifest(root: str) -> dict:
    with open(os.path.join(root, MARKER), "r") as f:
        return json.load(f)


RESTORE_TXT = """odin3-backup - backup of the hand-made parts of our odin3
=================================================================

Written by tools/odin3-backup/odin3_backup.py (see the repo's README.md).

After the flash is wiped and Armada is reinstalled, from a terminal on the
device (Desktop Mode -> Konsole) or over ssh:

    sudo python3 /run/media/armada/sd1tb/odin3-backup/odin3_backup.py restore

The SD card is btrfs, and a virgin Armada's stock automount only accepts ext4,
so mount it first if it is not under /run/media yet:

    sudo mkdir -p /run/media/armada/sd1tb
    sudo mount -t btrfs -o noatime,compress=zstd:3,discard=async,nodev,nosuid /dev/disk/by-label/sd1tb /run/media/armada/sd1tb

The restore re-installs the btrfs mounter (/etc/armada/sd-btrfs-mount.sh) and
its udev rule, then reloads udev and triggers the card, so it is mounted
automatically from then on (also at boot and when the card is inserted).

That restores /etc customisations (hostname odin3, /etc/armada tweaks, vela-npu
units), /etc/sudoers + armada's password hash, sshd, wifi, the Vela NPU system
extension, decky homebrew (plugins + settings + Vela kits), the machlator-dev
compat tool and the small home configs.

Tailscale is in the Armada image, but a fresh install leaves tailscaled disabled
and has no node state. The restore enables tailscaled, puts back the auth/node
state in /var/lib/tailscale and runs `tailscale set --ssh=true --operator=armada`
- so after this one pass `ssh armada@odin3` (Tailscale SSH, same node name)
works again from the tailnet.

Steam and games are NOT in this backup (the SD card's own steamapps/ tree and
libraryfolder.vdf are untouched); reinstall Steam yourself - it auto-adds the
mounted SD card as a library. Remove this directory with
`odin3_backup.py uninstall --yes`.

The backup contains secrets (tailscale node state, wifi PSK, ssh host keys).
"""


def cmd_groups(args) -> None:
    for g in group_defs():
        tag = "opt-in" if g.optional else "default"
        print(f"{g.name:14s} [{tag}] {g.desc}")
        for p in g.paths:
            print(f"                 {p}")
        for e in g.excludes:
            print(f"                 (exclude /{e})")


def cmd_backup(args) -> None:
    need_root()
    dest = resolve_new_backup_root(args.dest)
    if os.path.exists(dest) and os.listdir(dest):
        if not args.force or not os.path.isfile(os.path.join(dest, MARKER)):
            sys.exit(f"{dest} already exists. Remove it (`uninstall --yes`) or pass --force.")
        print(f"replacing existing backup in {dest}")
        shutil.rmtree(dest)
    groups = select_groups(args)
    if not groups:
        sys.exit("no groups selected")
    os.makedirs(os.path.join(dest, "groups"), exist_ok=True)
    os.chmod(dest, 0o700)

    manifest = {
        "tool": TOOL, "version": VERSION,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "hostname": socket.gethostname(),
        "kernel": os.uname().release,
        "os": os_info(),
        "user": USER,
        "wheel_nopasswd": wheel_nopasswd(),
        "groups": {},
        "total_bytes": 0,
        "skipped_groups": [],
    }
    print(f"backing up to {dest}")
    for g in groups:
        roots = [p for p in g.paths if os.path.lexists(p)]
        missing = [p for p in g.paths if p not in roots]
        for m in missing:
            print(f"[{g.name}] skip (missing): {m}")
        if not roots:
            manifest["skipped_groups"].append(g.name)
            print(f"[{g.name}] skipped: none of its paths exist")
            continue
        tar = os.path.join(dest, "groups", g.name + ".tar")
        cmd = ["tar", "--numeric-owner", "--warning=no-file-changed",
               "--warning=no-file-removed", "--anchored"]
        cmd += [f"--exclude={e}" for e in g.excludes]
        cmd += ["-cpf", tar, "-C", "/"] + [rel(p) for p in roots]
        p = run(cmd, check=False, quiet=True)
        if p.returncode not in (0, 1):
            sys.exit(f"tar failed for group {g.name} ({p.returncode})")
        os.chmod(tar, 0o600)  # the tar files hold secrets (shadow, tailscale state, wifi PSK)
        listing = subprocess.run(["tar", "-tf", tar], text=True, capture_output=True)
        entries = len([ln for ln in listing.stdout.splitlines() if ln.strip()])
        size = os.path.getsize(tar)
        digest = sha256_file(tar)
        manifest["groups"][g.name] = {
            "tar": "groups/" + g.name + ".tar", "bytes": size, "sha256": digest,
            "entries": entries, "roots": roots, "missing": missing,
            "excludes": g.excludes,
        }
        manifest["total_bytes"] += size
        print(f"[{g.name}] {human(size):>10s}  {entries:6d} entries  "
              f"({len(roots)} path(s)"
              f"{', ' + str(len(missing)) + ' missing' if missing else ''})")

    me = os.path.abspath(__file__) if "__file__" in globals() else None
    if me and os.path.isfile(me):
        shutil.copy2(me, os.path.join(dest, os.path.basename(me)))
    with open(os.path.join(dest, "README.txt"), "w") as f:
        f.write(RESTORE_TXT)
    tmp = os.path.join(dest, MARKER + ".tmp")
    with open(tmp, "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    os.replace(tmp, os.path.join(dest, MARKER))
    print(f"done: {len(manifest['groups'])} group(s), {human(manifest['total_bytes'])} in {dest}")
    if manifest["skipped_groups"]:
        print("skipped (nothing on this system): " + ", ".join(manifest["skipped_groups"]))


def _sudoers_dropin(dry: bool) -> None:
    path = "/etc/sudoers.d/10-wheel-nopasswd"
    if dry:
        print(f"  [dry-run] write {path}: %wheel ALL=(ALL) NOPASSWD: ALL")
        return
    os.makedirs("/etc/sudoers.d", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write("%wheel ALL=(ALL) NOPASSWD: ALL\n")
    os.chmod(tmp, 0o440)
    if shutil.which("visudo"):
        v = subprocess.run(["visudo", "-c", "-f", tmp], capture_output=True, text=True, check=False)
        if v.returncode != 0:
            os.unlink(tmp)
            print("  WARNING: sudoers drop-in failed visudo -c, skipped")
            return
    os.replace(tmp, path)
    print(f"  wrote {path} (%wheel NOPASSWD)")


def pre_restore(name: str, dry: bool) -> None:
    if name == "tailscale" and shutil.which("tailscaled"):
        if dry:
            print("  [dry-run] would stop tailscaled before replacing its state")
            return
        run(["systemctl", "stop", "tailscaled"], check=False)


def hook_tailscale(man: dict, args) -> None:
    """Tailscale ships in the Armada image; what a fresh install lacks is the enable
    link and the node/auth state in /var/lib/tailscale (restored by the tar)."""
    dry = args.dry_run
    script = os.path.join(args.root, "odin3_backup.py")
    if not shutil.which("tailscaled"):
        print("  tailscaled is not on this image (it is in the base Armada image since 2026-12-22).")
        print("  install tailscale the way this image expects, then re-run:")
        print(f"    sudo python3 {script} restore --groups tailscale")
        return
    if dry:
        print("  [dry-run] systemctl enable --now tailscaled + tailscale set --ssh --operator=" + USER)
        return
    run(["chown", "-R", "root:root", "/var/lib/tailscale"], check=False)
    if os.path.isdir("/var/lib/tailscale"):
        os.chmod("/var/lib/tailscale", 0o700)
    run(["systemctl", "enable", "tailscaled"], check=False)
    run(["systemctl", "start", "tailscaled"], check=False)
    # wait for the daemon to bring the restored node state up (usually < 2 s)
    for _ in range(10):
        time.sleep(1)
        st = subprocess.run(["tailscale", "status"], capture_output=True, text=True, check=False)
        if st.returncode == 0 and st.stdout.strip():
            break
    cmd = ["tailscale", "set", "--ssh=true"]
    try:
        pwd.getpwnam(USER)
        cmd.append(f"--operator={USER}")
    except KeyError:
        pass
    run(cmd, check=False)
    st = subprocess.run(["tailscale", "status"], capture_output=True, text=True, check=False)
    for line in st.stdout.splitlines()[:3]:
        print("  " + line)
    print("  tailscaled.service: " + subprocess.run(
        ["systemctl", "is-active", "tailscaled"], capture_output=True, text=True).stdout.strip())


def post_restore(name: str, man: dict, args) -> None:
    dry = args.dry_run
    if name == "etc":
        host = None
        try:
            with open("/etc/hostname") as f:
                host = f.read().strip()
        except OSError:
            pass
        if host:
            if dry:
                print(f"  [dry-run] hostnamectl set-hostname {host}")
            elif shutil.which("hostnamectl"):
                run(["hostnamectl", "set-hostname", host], check=False)
        if dry:
            print("  [dry-run] systemctl daemon-reload")
        else:
            run(["systemctl", "daemon-reload"], check=False)
        # btrfs SD card: /etc/armada/sd-btrfs-mount.sh + the udev rule that runs it
        if os.path.isfile("/etc/udev/rules.d/99-zz-armada-sd-btrfs.rules"):
            if dry:
                print("  [dry-run] udevadm control --reload; "
                      "udevadm trigger --action=add --sysname-match='mmcblk*p*'")
            else:
                run(["udevadm", "control", "--reload"], check=False)
                run(["udevadm", "trigger", "--action=add", "--sysname-match=mmcblk*p*"], check=False)
                time.sleep(2)
                out = subprocess.run(["findmnt", "-rn", "-o", "TARGET"],
                                     capture_output=True, text=True).stdout
                mps = [m for m in out.splitlines() if m.startswith("/run/media/armada/")]
                print("  btrfs SD card mount: " + (", ".join(mps) if mps else "not mounted"))
        if man.get("wheel_nopasswd"):
            _sudoers_dropin(dry)
    elif name == "ssh":
        if dry:
            print("  [dry-run] systemctl enable --now sshd")
            return
        run(["systemctl", "enable", "sshd"], check=False)
        if subprocess.run(["systemctl", "is-active", "--quiet", "sshd"]).returncode == 0:
            run(["systemctl", "try-restart", "sshd"], check=False)
        else:
            run(["systemctl", "start", "sshd"], check=False)
        st = subprocess.run(["systemctl", "is-active", "sshd"],
                            capture_output=True, text=True).stdout.strip()
        print(f"  sshd.service: {st or 'unknown'}")
    elif name == "wifi":
        if dry:
            print("  [dry-run] chmod 600 the NetworkManager profiles + nmcli connection reload")
            return
        d = "/etc/NetworkManager/system-connections"
        if os.path.isdir(d):
            for fn in os.listdir(d):
                fp = os.path.join(d, fn)
                if os.path.isfile(fp):
                    os.chown(fp, 0, 0)
                    os.chmod(fp, 0o600)
            if shutil.which("nmcli"):
                run(["nmcli", "connection", "reload"], check=False)
            else:
                run(["systemctl", "reload-or-restart", "NetworkManager"], check=False)
    elif name == "tailscale":
        hook_tailscale(man, args)
    elif name == "vela-npu":
        if dry:
            print("  [dry-run] systemd-sysext refresh; enable + start vela-npu-boot.service")
            return
        p = subprocess.run(["systemd-sysext", "refresh"], capture_output=True, text=True, check=False)
        if p.returncode != 0:
            run(["systemd-sysext", "merge"], check=False)
        run(["udevadm", "control", "--reload"], check=False)
        run(["systemctl", "daemon-reload"], check=False)
        run(["systemctl", "enable", "vela-npu-boot.service"], check=False)
        run(["systemctl", "start", "--no-block", "vela-npu-boot.service"], check=False)
        time.sleep(3)
        st = subprocess.run(["systemctl", "is-active", "vela-npu.service"],
                            capture_output=True, text=True).stdout.strip()
        print(f"  vela-npu.service: {st or 'unknown'}")
    elif name == "homebrew":
        if dry:
            print("  [dry-run] enable + restart plugin_loader.service")
            return
        run(["systemctl", "daemon-reload"], check=False)
        if os.path.isfile("/etc/systemd/system/plugin_loader.service"):
            run(["systemctl", "enable", "plugin_loader.service"], check=False)
            run(["systemctl", "try-restart", "plugin_loader.service"], check=False)
            st = subprocess.run(["systemctl", "is-active", "plugin_loader.service"],
                                capture_output=True, text=True).stdout.strip()
            print(f"  plugin_loader.service: {st or 'unknown'}")
        print("  note: armada-decky-sync re-installs the image's own plugins on boot "
              "(armada-control/store/emulation)")
    elif name == "machlator-dev":
        print("  note: restart Steam; machlator-dev appears in the compat-tool list")


def _shadow_hash(path: str, user: str):
    try:
        with open(path, "r", errors="replace") as f:
            for line in f:
                parts = line.rstrip("\n").split(":")
                if len(parts) >= 2 and parts[0] == user:
                    return parts[1]
    except OSError:
        pass
    return None


def _visudo_ok(path: str) -> bool:
    if not shutil.which("visudo"):
        return True
    return subprocess.run(["visudo", "-c", "-f", path], capture_output=True,
                          text=True, check=False).returncode == 0


def restore_accounts(root: str, ent: dict, args) -> None:
    """sudoers + armada's password hash; passwd/group/gshadow are compared, not overwritten."""
    dry = args.dry_run
    tar = os.path.join(root, ent["tar"])
    tmp = tempfile.mkdtemp(prefix="odin3-backup-accounts-")
    try:
        run(["tar", "--numeric-owner", "-xpf", tar, "-C", tmp], quiet=True)
        # 1. /etc/sudoers + /etc/sudoers.d: install each file after a visudo check
        candidates = []
        if os.path.isfile(os.path.join(tmp, "etc/sudoers")):
            candidates.append((os.path.join(tmp, "etc/sudoers"), "/etc/sudoers"))
        d = os.path.join(tmp, "etc/sudoers.d")
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                f = os.path.join(d, fn)
                if os.path.isfile(f):
                    candidates.append((f, os.path.join("/etc/sudoers.d", fn)))
        for src, dst in candidates:
            mode = os.stat(src).st_mode & 0o777
            if dry:
                print(f"  [dry-run] install {dst} (mode {mode:o})")
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            new = dst + ".odin3tmp"
            shutil.copyfile(src, new)
            os.chmod(new, mode)
            os.chown(new, 0, 0)
            if not _visudo_ok(new):
                os.unlink(new)
                print(f"  WARNING: {dst} from the backup fails visudo -c, left alone")
                continue
            os.replace(new, dst)
            print(f"  installed {dst}")
        # 2. account databases: report only (passwd/group are the image defaults)
        for fn in ("passwd", "group", "gshadow"):
            old = os.path.join(tmp, "etc", fn)
            cur = "/etc/" + fn
            if os.path.isfile(old):
                same = os.path.isfile(cur) and filecmp.cmp(old, cur, shallow=False)
                print(f"  /etc/{fn}: "
                      f"{'identical to the backup' if same else 'differs from the backup (not overwritten)'}")
        # 3. armada's password hash: the one /etc/shadow line that differs from the image default
        old_hash = _shadow_hash(os.path.join(tmp, "etc/shadow"), USER)
        cur_hash = _shadow_hash("/etc/shadow", USER)
        if not old_hash:
            print(f"  no '{USER}' entry in the backup's /etc/shadow - password not touched")
        elif old_hash == cur_hash:
            print(f"  {USER}'s password hash already matches the backup")
        elif args.keep_password:
            print(f"  {USER}'s password hash differs; --keep-password given, leaving the current one")
        elif dry:
            print(f"  [dry-run] set {USER}'s password hash from the backup (usermod -p)")
        elif shutil.which("usermod"):
            p = subprocess.run(["usermod", "-p", old_hash, USER], text=True, check=False)
            if p.returncode == 0:
                print(f"  {USER}'s password hash restored from the backup (same password as before)")
            else:
                print(f"  WARNING: usermod -p failed ({p.returncode}); password left as is")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_restore(args) -> None:
    need_root()
    root = resolve_backup_root(args.dest)
    args.root = root
    man = load_manifest(root)
    o = man.get("os") or {}
    print(f"backup: {root}")
    print(f"  from host '{man.get('hostname')}' on {man.get('created_at')} "
          f"({o.get('PRETTY_NAME') or o.get('VERSION', '?')}, kernel {man.get('kernel')})")
    cur = socket.gethostname()
    if man.get("hostname") and man["hostname"] != cur:
        print(f"  note: this host is '{cur}'; /etc/hostname will be restored to '{man['hostname']}'")
    groups = select_groups(args, manifest_names=list(man["groups"].keys()))
    if not groups:
        sys.exit("no groups selected")
    restored = []
    for g in groups:
        ent = man["groups"].get(g.name)
        if not ent:
            print(f"[{g.name}] not in the manifest - skipped")
            continue
        tar = os.path.join(root, ent["tar"])
        if not os.path.isfile(tar):
            print(f"[{g.name}] archive missing: {tar}")
            if args.force:
                continue
            sys.exit(f"missing archive {tar} (pass --force to skip it)")
        if not args.no_verify:
            if sha256_file(tar) != ent["sha256"]:
                msg = f"[{g.name}] sha256 mismatch for {tar}"
                if not args.force:
                    sys.exit(msg + " (pass --force to extract anyway)")
                print(msg + " - continuing (--force)")
        if g.name == "accounts":
            if args.dry_run:
                print(f"[accounts] [dry-run] sudoers + password hash ({ent['entries']} entries "
                      f"from {ent['tar']})")
            else:
                print(f"[accounts] restoring sudoers + password hash ({ent['entries']} entries "
                      f"from {ent['tar']})")
            restore_accounts(root, ent, args)
            restored.append(g.name)
            continue
        if args.dry_run:
            print(f"[{g.name}] [dry-run] {ent['entries']} entries ({human(ent['bytes'])}) "
                  f"from {ent['tar']}")
            pre_restore(g.name, True)
            post_restore(g.name, man, args)
            restored.append(g.name)
            continue
        print(f"[{g.name}] restoring {ent['entries']} entries ({human(ent['bytes'])})")
        pre_restore(g.name, False)
        run(["tar", "--numeric-owner", "-xpf", tar, "-C", "/"])
        post_restore(g.name, man, args)
        restored.append(g.name)

    script = os.path.join(root, "odin3_backup.py")
    print("\nrestore pass complete.")
    if "tailscale" in restored:
        print("tailscale: state restored, tailscaled enabled - `ssh armada@odin3` (Tailscale SSH,")
        print("           same node name) should work again from the tailnet.")
    elif not shutil.which("tailscaled"):
        print("manual: tailscaled is not on this image; install tailscale, then run:")
        print(f"    sudo python3 {script} restore --groups tailscale")
    else:
        print(f"tailscale: its state was not restored in this pass - run: "
              f"sudo python3 {script} restore --groups tailscale")
    print("manual: Steam and games are not in this backup - reinstall Steam and add the SD card")
    print("        library (its steamapps/ + libraryfolder.vdf were not touched).")
    print("        machlator-dev is restored under compatibilitytools.d; restart Steam for it to show.")
    print(f"cleanup when happy: sudo python3 {script} uninstall --yes")


def cmd_status(args) -> None:
    root = resolve_backup_root(args.dest)
    man = load_manifest(root)
    o = man.get("os") or {}
    print(f"backup root : {root}")
    print(f"created     : {man.get('created_at')}   host '{man.get('hostname')}'   "
          f"kernel {man.get('kernel')}")
    print(f"armada      : {o.get('PRETTY_NAME') or o.get('VERSION', '?')}")
    print(f"wheel NOPASSWD recorded: {man.get('wheel_nopasswd')}   "
          f"total {human(man.get('total_bytes', 0))}")
    print()
    print(f"{'group':14s} {'size':>10s} {'entries':>8s}  {'here':7s} verify  paths")
    for name, ent in man["groups"].items():
        here = "present" if all(os.path.lexists(p) for p in ent["roots"]) else "missing"
        ver = ""
        if getattr(args, "verify", False):
            tar = os.path.join(root, ent["tar"])
            ver = "ok" if (os.path.isfile(tar) and sha256_file(tar) == ent["sha256"]) else "BAD"
        print(f"{name:14s} {human(ent['bytes']):>10s} {ent['entries']:8d}  {here:7s} {ver:6s} "
              f"{', '.join(ent['roots'])}")
    if man.get("skipped_groups"):
        print("skipped at backup time: " + ", ".join(man["skipped_groups"]))
    print("\n'here' = the group's paths exist on this machine right now.")


def cmd_uninstall(args) -> None:
    need_root()
    root = resolve_backup_root(args.dest)
    total = 0
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(dirpath, fn))
            except OSError:
                pass
    print(f"remove {root} ({human(total)})")
    if not args.yes:
        if not sys.stdin.isatty():
            sys.exit("refusing to delete without --yes")
        ans = input("delete this backup from the SD card? [y/N] ").strip().lower()
        if ans not in ("y", "yes"):
            print("cancelled")
            return
    shutil.rmtree(root)
    print(f"removed {root} ({human(total)} freed)")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(
        description="Back up / restore the hand-made parts of odin3 (Armada OS).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--dest", help=f"backup dir (default: <SD card>/{BACKUP_NAME})")
        p.add_argument("--groups",
                       help="comma separated groups, or 'default' / 'all' (see the groups command)")
        p.add_argument("--skip", help="comma separated groups to leave out")

    p = sub.add_parser("backup", help="write the backup to the SD card")
    common(p)
    p.add_argument("--force", action="store_true", help="replace an existing backup")
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser("restore", help="restore from the SD card onto this system")
    common(p)
    p.add_argument("--dry-run", action="store_true", help="verify and print what would happen")
    p.add_argument("--force", action="store_true",
                   help="continue past a hash mismatch / missing archive")
    p.add_argument("--no-verify", action="store_true", help="skip sha256 verification")
    p.add_argument("--keep-password", action="store_true",
                   help="do not restore armada's password hash from the backup")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("status", help="show the backup on the SD card")
    p.add_argument("--dest")
    p.add_argument("--verify", action="store_true", help="re-hash every archive")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("uninstall", help="delete the backup from the SD card")
    p.add_argument("--dest")
    p.add_argument("--yes", action="store_true", help="do not ask")
    p.set_defaults(func=cmd_uninstall)

    p = sub.add_parser("groups", help="list the backup groups")
    p.set_defaults(func=cmd_groups)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
