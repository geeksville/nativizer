# odin3-backup — back up the hand-made parts of odin3 before wiping its flash

`odin3_backup.py` copies everything we customised on the Odin 3 (Armada OS) to the
**SD card** (`/run/media/armada/sd1tb/odin3-backup/`; the card is btrfs with
`compress=zstd:3`, set up by `tools/armada-btrfs.sh`), so the device can be
re-partitioned / re-flashed and then brought back to (almost) this exact state.
It runs **on the device** (standard-library Python 3, GNU tar archives) and
elevates itself with `sudo`.

Steam and games are **not** backed up (you reinstall those yourself) — the SD
card's own `steamapps/` tree and `libraryfolder.vdf` are left untouched.

## Files

| File | Purpose |
| --- | --- |
| `odin3_backup.py` | the tool (runs on odin3; also copies itself into the backup dir) |
| `odin3-backup.sh` | convenience wrapper: scp the tool to odin3 and run it over ssh (pre-wipe path) |

## What is backed up

Default groups (`--groups default`). Each is one `groups/<name>.tar` (numeric
owners, modes, symlinks) + a `manifest.json` (sizes, sha256, entry counts).

| Group | Contents | ~Size |
| --- | --- | --- |
| `etc` | `/etc/armada` (game-tweaks, panel, rgb, power, sleep, input-calibration…, plus the btrfs SD-card mounter `sd-btrfs-mount.sh`), `/etc/hostname` (odin3), `localtime`/`locale.conf`/`vconsole.conf`, `/etc/systemd/system/{plugin_loader.service,vela-npu-boot.service}` + the `multi-user.target.wants` links for `vela-npu*.service`, `/etc/sudoers.d/vela-npu-update`, the btrfs SD-card udev rule `/etc/udev/rules.d/99-zz-armada-sd-btrfs.rules` (the stock Armada automount only accepts ext4; `tools/armada-btrfs.sh` installs the mounter + rule); the `%wheel NOPASSWD` fact is recorded in the manifest and re-applied as `/etc/sudoers.d/10-wheel-nopasswd` | tiny |
| `accounts` | `/etc/sudoers`, `/etc/sudoers.d/*`, `/etc/passwd`, `/etc/group`, `/etc/gshadow`, `/etc/shadow`. Restore installs the sudoers files (each validated with `visudo -c`), **restores `armada`'s password hash** (`usermod -p`; the only `/etc/shadow` line that differs from the image default — `--keep-password` skips it), and only *reports* on passwd/group/gshadow (they are byte-identical to the image defaults; nothing is overwritten) | tiny |
| `ssh` | `~/.ssh`, sshd config, the host keys (`/etc/ssh/ssh_host_*_key*`). Note: logins to odin3 today are **Tailscale SSH** (no `authorized_keys`); this group is the belt-and-braces part | tiny |
| `tailscale` | `/var/lib/tailscale` (auth/node state → resumes the node under its old name in the tailnet) + the `multi-user.target.wants/tailscaled.service` enable link. Tailscale is in the base Armada image, but a fresh install leaves `tailscaled` **disabled** and has no state: restore enables it and applies `tailscale set --ssh=true --operator=armada` | 60 KB |
| `wifi` | `/etc/NetworkManager/system-connections` — the wifi profile incl. its PSK (**secret**) | few KB |
| `vela-npu` | `/var/lib/extensions/armada-vela-npu.raw` + `armada-vela-npu-qnn`, `/var/lib/vela-npu` (the sudo helper) — the Vela NPU sysext, so no download needed | ~100 MB |
| `homebrew` | `~/homebrew`: our Decky plugins (`upscale` with its kit-repair `OptiScaler.dll`, `Aparejo`, `Decky LSFG-VK`, `tailscale-control`), `settings/` (incl. the Vela `kits/`), `data/`, `loader.json`. Excluded: `logs`, `services` (loader binary) and the image's own `plugins/{armada-control,armada-emulation,armada-store}` — the fresh image re-installs those (`armada-decky-loader` / `armada-decky-sync`) | ~570 MB |
| `machlator-dev` | `~/.local/share/Steam/compatibilitytools.d/machlator-dev` (our dev build) | 40 MB |
| `home-config` | `~/.config` (minus `AmethystModManager/{download_cache,logs}`), `~/.local/share/armada/turnip` (our turnip drivers), `~/.local/share/vela` | ~60 MB |
| `nativizer` | `~/.local/share/nativizer` minus `run/` (Temurin runtime + our payloads) | ~180 MB |

Opt-in (`--groups all` or by name): `apps` (AmethystModManager AppImage),
`games` (`~/.factorio`), `machlator` (the packaged non-dev tool), `eden-debug`
(`/etc/eden-core-hook`, coredump tuning — Dec 16 debugging leftovers).

Deliberately **not** backed up: Steam, games, `~/.cache`, `~/.local/share/Steam`
(beyond `machlator-dev`), `~/homebrew/{logs,services}`, `/etc/fstab`,
`/etc/machine-id`, the `~/` scratch logs.

## Usage

```bash
python3 odin3_backup.py groups                 # list groups/paths
python3 odin3_backup.py backup                 # write <SD>/odin3-backup/ (auto-finds the SD card)
python3 odin3_backup.py backup --groups all    # include the opt-in groups
python3 odin3_backup.py backup --skip wifi     # leave one out
python3 odin3_backup.py backup --dest DIR      # explicit backup root (…/odin3-backup)
python3 odin3_backup.py backup --force         # replace an existing backup
python3 odin3_backup.py status [--verify]      # what is on the SD card ("here" = paths exist now)
python3 odin3_backup.py restore [--dry-run]    # restore every group from the manifest
python3 odin3_backup.py restore --groups tailscale
python3 odin3_backup.py uninstall --yes        # delete the backup from the SD card
```

From the workstation, before the wipe: `tools/odin3-backup/odin3-backup.sh backup`
(scp + `sudo -n python3` over ssh; `ODIN3_HOST` overrides the alias). It needs
passwordless sudo on odin3 (ours has it); otherwise copy the file and run it in
a terminal on the device.

The backup dir is self-contained: `manifest.json`, `README.txt`, `odin3_backup.py`,
`groups/*.tar`.

## Before the wipe

```bash
tools/odin3-backup/odin3-backup.sh backup        # writes /run/media/armada/sd1tb/odin3-backup
tools/odin3-backup/odin3-backup.sh status --verify
```

Then wipe the flash / repartition / reinstall Armada as planned. **Leave the SD
card in the device** (the backup and the `steamapps/` library live on it).

## After the virgin Armada is up — the fixup runbook

1. **Boot the fresh Armada**, finish the first-boot setup, join wifi (or plug
   ethernet). The stock Armada automount only handles **ext4**, so the btrfs SD
   card (`label sd1tb`) is not mounted automatically on a virgin install —
   mount it by hand (the restored `etc` group installs the btrfs mounter +
   udev rule; the restore reloads udev and triggers it):

   ```bash
   sudo mkdir -p /run/media/armada/sd1tb
   sudo mount -t btrfs -o noatime,compress=zstd:3,discard=async,nodev,nosuid /dev/disk/by-label/sd1tb /run/media/armada/sd1tb
   ```

2. **Restore from the SD card, on the device** — there is no ssh yet, so open
   Desktop Mode → Konsole and run:

   ```bash
   sudo ls /run/media/armada/sd1tb/odin3-backup/manifest.json   # sanity check
   sudo python3 /run/media/armada/sd1tb/odin3-backup/odin3_backup.py restore
   ```

   (If the fresh install asks for a sudo password, type armada's password.)
   This restores, in order: `/etc` customisations + hostname `odin3` +
   passwordless sudo, `/etc/sudoers` + armada's password hash, sshd, the wifi
   profiles (NetworkManager reload), the Vela
   NPU sysext (`systemd-sysext refresh`, `vela-npu-boot.service` enabled),
   Decky homebrew (`plugin_loader.service` enabled/restarted), `machlator-dev`,
   `~/.config`, the turnip drivers and `~/.local/share/nativizer`.
   **Tailscale**: it is in the base image but `tailscaled` is disabled on a
   fresh install with no node state — the `tailscale` group enables the unit,
   puts back `/var/lib/tailscale` and runs
   `tailscale set --ssh=true --operator=armada`, so no reboot or package
   install is needed.
   `--dry-run` first if you want to see the plan without touching anything.
3. **ssh from the workstation again.** Logins are Tailscale SSH, so there is no
   key to copy: the node is back in the tailnet with its old name, and
   `ssh armada@odin3` (Tailscale MagicDNS name, same as before) works from the
   devcontainer/amdtop. Verify with `tailscale status` and
   `ssh odin3 hostname` (→ `odin3`). If MagicDNS is not resolving yet, use the
   node's tailnet IP from `tailscale status` on either side. Everything else
   can now be finished over ssh:

   ```bash
   ssh odin3 'systemctl is-active plugin_loader vela-npu tailscaled sshd'
   ```
4. **Steam is yours to reinstall.** Once the card mounts at
   `/run/media/armada/sd1tb` (via the restored mounter + udev rule),
   Steam auto-detects it as a library — it watches `/run/media` and picks up the
   drive's `libraryfolder.vdf` + `steamapps/` (both untouched) without needing
   "Add Drive". Restart Steam once and `machlator-dev` shows up in the
   compatibility-tool list again.
   The Vela upscale plugin's kits (`homebrew/settings/upscale/kits/`) and the
   `upscale` plugin itself are already restored, so per-game FSR4 kits and the
   tuned `/etc/armada/game-tweaks.json` come back with them.
5. **Check and clean up.** `systemctl status vela-npu` (daemon up after a boot),
   Decky plugins in the QAM, wifi, tailscale. When satisfied, delete the backup
   from the SD card:

   ```bash
   sudo python3 /run/media/armada/sd1tb/odin3-backup/odin3_backup.py uninstall --yes
   ```

## Notes / assumptions

- Assumes the SD card goes back into **this same odin3** and the image's user is
  still `armada` (uid 1000); archives use numeric owners.
- The backup contains **secrets** (tailscale node state, wifi PSK, ssh host
  keys, password hashes): the backup dir is created `0700` root-owned and the
  tar files `0600`; keep the SD card safe and do not commit its contents.
- `accounts` restore: `--keep-password` leaves the fresh install's armada
  password alone; `--dry-run` shows the plan. `passwd`/`group`/`gshadow` are
  never overwritten (the copies are in the tar if you ever need them).
- Locked-down images may not auto-mount the SD card; mount it by hand and pass
  `--dest /path/to/mount/odin3-backup`.
- `restore` never deletes files you already have; it unpacks over the existing
  tree (and does not touch Steam, games or `homebrew/{services,plugins/armada-*}`).
- Not included on purpose: Steam/games, `~/Applications` AppImage and
  `~/.factorio` (opt-in), `~/eden-*` experiment leftovers, `/etc/eden-core-hook`
  (opt-in `--groups eden-debug`).
