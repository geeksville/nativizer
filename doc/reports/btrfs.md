tried btrfs for the sdcard instead of ext4.

compression ratio 1.3
3 min btrfs

ext4 is supposedly slightly more tolerant to random unplugging.  so if doing this - I'd recommend not hot unplugging the sd-card.  (not a problem for me because I just leave the same card in)

ymmv - no warantees ;-) 

## Mount options (tools/armada-btrfs.sh, installed as /etc/armada/sd-btrfs-mount.sh)

`noatime,compress=zstd:3,discard=async,nodev,nosuid`

- `noatime` - no access-time writes (it implies `nodiratime`). A Steam library
  is read constantly (game assets, shader caches); atime updates would be pure
  write amplification and flash wear for no benefit.
- `compress=zstd:3` - compress new data (the root subvolume's `compression`
  property is set to the same, so it sticks even if mounted with other
  options). Plain `compress` rather than `compress-force`: incompressible
  assets (audio/video/textures) are skipped instead of burning CPU, and zstd
  decompression on read is cheap. Measured ratio so far: ~1.3.
- `discard=async` - batched background TRIM. The odin3 card advertises discard
  (`DISC-MAX` 104 MiB, 4 MiB granularity), so async discard schedules it in the
  background instead of stalling writes. If a particular card has a slow/buggy
  discard implementation, `nodiscard` is the fallback.
- `nodev,nosuid` - removable-media hardening (no device nodes or setuid
  binaries from the card). `noexec` is deliberately NOT set: Steam runs games
  straight from this mount.
- `ssd` and `space_cache=v2` are added automatically by the kernel (the card is
  non-rotational, and `mkfs.btrfs` enables the free-space tree), so no need to
  pass them.

Deliberately kept at btrfs defaults:
- checksums remain on (`datacow`/`datasum`) - they are the main reason to
  prefer btrfs here, catching SD bit rot; no `nodatacow`/`nodatasum`.
- no `autodefrag` (it adds writes on a card that is already slow at random IO).
- barriers on, `commit=30`. Raising `commit=` would write metadata less often
  (less wear) but loses more unsynced data on a power cut, and this card is
  not hot-unplugged anyway. btrfs is still less forgiving than ext4 of a card
  yanked mid-write, hence the recommendation above to leave it in.
