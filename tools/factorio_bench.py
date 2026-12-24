#!/usr/bin/env python3
"""Factorio CLI benchmark on odin3: FEX vs Armor under armada-proton.

Runs Factorio's built-in benchmark mode on the factoriobench community map
(`flame_Sla 10k - 10x1000spm Belt Module`) through the game's Steam Windows
install (Factorio 2.1.28, x64, under armada-proton) and compares the emulator
DLLs:

  fex    stock armada-proton: HKLM\\Software\\Microsoft\\Wow64\\amd64 =
         libarm64ecfex.dll (x86 = libwow64fex.dll)
  armor  Armor standalone DLLs copied into the prefix system32 and selected in
         the prefix registry: amd64 = libarm64ecarmor.dll,
         x86 = libwow64armor.dll

Each batch is one `proton runinprefix <factorio.exe> --mod-directory <empty>
--benchmark <save.zip> --benchmark-ticks N --benchmark-runs R --benchmark-verbose all
--benchmark-sanitize` wrapped by the Stage 2 static `benchwrap` (wall, CPU time,
perf cycles/instructions, peak RSS).  Factorio prints one
`Performed N updates in X ms` line per run; UPS = ticks * 1000 / ms, matching
https://factoriobench.com/scripts/benchmark.sh (defaults TICKS=1000, RUNS=5).
Engines are interleaved AB/BA per block to cancel drift.

The prefix registry/system32 state is restored to stock FEX on exit; a backup
of `system.reg` is kept as `system.reg.factorio-bench.orig`.  Nothing inside
the game directory is modified.  See doc/plans/armor.md Stage 3.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time

SAVE_HASH = "4c5f65003d84370f16d6950f639be1d6f92984f24c0240de6335d3e161705504"
SAVE_URL = f"https://assets.factoriobench.com/maps/{SAVE_HASH}.zip"
ARMOR_DLLS = ("libarm64ecarmor.dll", "libwow64armor.dll")
FEX_REG = {"amd64": "libarm64ecfex.dll", "x86": "libwow64fex.dll"}
ARMOR_REG = {"amd64": "libarm64ecarmor.dll", "x86": "libwow64armor.dll"}
PERFORMED_RE = re.compile(r"Performed\s+(\d+)\s+updates\s+in\s+([0-9.]+)\s+ms")
CHECKSUM_RE = re.compile(r"checksum:\s*([0-9]+)")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_save(work_dir, force=False):
    path = pathlib.Path(work_dir) / f"{SAVE_HASH}.zip"
    if force or not path.exists() or sha256_file(path) != SAVE_HASH:
        print(f"== downloading save {SAVE_URL}", flush=True)
        tmp = path.with_suffix(".zip.tmp")
        subprocess.run(["curl", "-fsSL", "-m", "300", "-o", str(tmp), SAVE_URL],
                       check=True)
        if sha256_file(tmp) != SAVE_HASH:
            raise SystemExit("save sha256 mismatch")
        tmp.replace(path)
    return path


def read_hw():
    hw = {}
    try:
        temps = []
        for z in pathlib.Path("/sys/class/thermal").glob("thermal_zone*"):
            try:
                temps.append(int((z / "temp").read_text().strip()) / 1000.0)
            except (OSError, ValueError):
                pass
        if temps:
            hw["temp_c"] = max(temps)
    except OSError:
        pass
    try:
        hw["cooling2_state"] = int(
            pathlib.Path("/sys/class/thermal/cooling_device2/cur_state")
            .read_text().strip())
    except (OSError, ValueError):
        pass
    return hw


def parse_engine_spec(spec):
    spec = spec.strip()
    if spec == "fex":
        return {"name": "fex", "kind": "wine", "tso": None}
    if spec.startswith("armor"):
        tso = "proven"
        for sep in (":", "-"):
            if sep in spec:
                tso = spec.split(sep, 1)[1]
        if tso not in ("proven", "game", "strict"):
            raise SystemExit(f"bad ARMOR_TSO {tso!r}")
        return {"name": f"armor-{tso}", "kind": "wine", "tso": tso}
    if spec == "machlator":
        return {"name": "machlator", "kind": "machlator", "tso": None}
    if spec == "native":
        return {"name": "native", "kind": "native", "tso": None}
    raise SystemExit(f"unknown engine spec {spec!r}")


class Prefix:
    """Prefix registry / system32 state for switching the emulator DLL."""

    def __init__(self, args):
        self.proton = str(args.proton)
        self.compat_data = pathlib.Path(args.compat_data)
        self.pfx = self.compat_data / "pfx"
        self.system32 = self.pfx / "drive_c/windows/system32"
        self.backup = self.pfx / "system.reg.factorio-bench.orig"
        self.armor_dlls_dir = pathlib.Path(args.armor_dlls)
        self.env = dict(os.environ)
        self.env["STEAM_COMPAT_DATA_PATH"] = str(self.compat_data)
        self.env["STEAM_COMPAT_CLIENT_INSTALL_PATH"] = str(args.steam_client)
        for k in ("DISPLAY", "WAYLAND_DISPLAY"):
            self.env.pop(k, None)
        for k in list(self.env):
            if k.startswith("ARMOR_"):
                del self.env[k]
        self.current = None

    def backup_once(self):
        if not self.backup.exists():
            shutil.copy2(self.pfx / "system.reg", self.backup)
            print(f"== backed up system.reg -> {self.backup}", flush=True)

    def wine(self, argv):
        cmd = [self.proton, "runinprefix"] + argv
        res = subprocess.run(cmd, env=self.env, capture_output=True,
                             text=True, timeout=120)
        if res.returncode != 0:
            raise SystemExit(f"proton failed ({res.returncode}): {' '.join(cmd)}\n"
                             f"{res.stdout[-500:]}\n{res.stderr[-500:]}")
        return res.stdout + res.stderr

    def reg_add(self, key, value):
        return self.wine([
            r"c:\windows\system32\reg.exe", "add",
            rf"HKLM\Software\Microsoft\Wow64\{key}", "/ve", "/t", "REG_SZ",
            "/d", value, "/f", "/reg:64",
        ])

    def reg_query(self, key):
        out = self.wine([
            r"c:\windows\system32\reg.exe", "query",
            rf"HKLM\Software\Microsoft\Wow64\{key}", "/ve",
        ])
        m = re.search(r"REG_SZ\s+(\S+)", out)
        return m.group(1) if m else None

    def set_engine(self, engine):
        """Put the prefix into `fex` or `armor` state (idempotent)."""
        want = "armor" if engine["tso"] is not None else "fex"
        self.backup_once()
        if want == "armor":
            for name in ARMOR_DLLS:
                src = self.armor_dlls_dir / name
                if not src.is_file():
                    raise SystemExit(f"missing {src}")
                shutil.copy2(src, self.system32 / name)
            reg = ARMOR_REG
        else:
            for name in ARMOR_DLLS:
                (self.system32 / name).unlink(missing_ok=True)
            reg = FEX_REG
        self.reg_add("amd64", reg["amd64"])
        self.reg_add("x86", reg["x86"])
        got = {k: self.reg_query(k) for k in ("amd64", "x86")}
        if got != reg:
            raise SystemExit(f"registry switch failed: {got} != {reg}")
        self.current = want
        print(f"== prefix set to {want}: amd64={got['amd64']} "
              f"x86={got['x86']}", flush=True)

    def restore_fex(self):
        try:
            self.set_engine({"name": "fex", "tso": None})
        except SystemExit as exc:
            print(f"warning: could not restore FEX state: {exc}",
                  file=sys.stderr)


def engine_env(base_env, engine):
    env = dict(base_env)
    for k in list(env):
        if k.startswith("ARMOR_"):
            del env[k]
    if engine["tso"]:
        env["ARMOR_TSO"] = engine["tso"]
    return env


def _poll_maps(stop, seen):
    """Watch for the guest factorio.exe process and record mapped emulator DLLs."""
    while not stop.is_set():
        try:
            for pid_dir in pathlib.Path("/proc").iterdir():
                if not pid_dir.name.isdigit():
                    continue
                try:
                    cmd = (pid_dir / "cmdline").read_bytes().decode(
                        "utf-8", "replace")
                except OSError:
                    continue
                if "factorio.exe" not in cmd:
                    continue
                try:
                    maps = (pid_dir / "maps").read_text(errors="replace")
                except OSError:
                    continue
                for line in maps.splitlines():
                    low = line.lower()
                    if ("arm64ec" in low or "wow64" in low or
                            "armor" in low or "fex" in low):
                        parts = line.split()
                        if parts:
                            seen.add(pathlib.Path(parts[-1]).name.lower())
        except OSError:
            pass
        time.sleep(0.5)


def run_batch(args, prefix, engine, block, work):
    """Run one Factorio benchmark batch under benchwrap; return a row dict."""
    out_file = work / f"batch-{block}-{engine['name']}.log"
    moddir = work / f"mods-{block}-{engine['name']}"
    shutil.rmtree(moddir, ignore_errors=True)
    moddir.mkdir(parents=True)
    bench_args = ["--mod-directory", str(moddir),
                  "--benchmark", str(args.save),
                  "--benchmark-ticks", str(args.ticks),
                  "--benchmark-runs", str(args.runs),
                  "--benchmark-verbose", "all",
                  "--benchmark-sanitize"]
    kind = engine["kind"]
    if kind == "wine":
        base = [str(args.proton), "runinprefix", str(args.factorio)] + bench_args
        env = engine_env(prefix.env, engine)
    elif kind == "machlator":
        mlr_data = work / f"mlr-data-{block}"
        mlr_data.mkdir(parents=True, exist_ok=True)
        # Drop Machlator's own per-printf [I/MLR_STDIO] log on stderr so
        # benchwrap's merged output stays clean and fast (Factorio still writes
        # the full benchmark output directly to stdout).
        base = [str(args.machlator), "--data", str(mlr_data),
                "--log", "/dev/null", str(args.factorio_macos)] + bench_args
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0")
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
        env["DISABLE_VK_LAYER_VALVE_steam_fossilize_1"] = "1"
    elif kind == "native":
        base = [str(args.factorio_native)] + bench_args
        env = dict(os.environ)
    else:
        raise SystemExit(f"unknown engine kind {kind!r}")
    cmd = [str(args.benchwrap), "--label", engine["name"],
           "--output", str(out_file), "--"] + base
    seen = set()
    stop = threading.Event()
    poller = None
    if kind == "wine":
        poller = threading.Thread(target=_poll_maps, args=(stop, seen), daemon=True)
        poller.start()
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True,
                              timeout=args.timeout)
    except subprocess.TimeoutExpired:
        proc = None
    finally:
        stop.set()
        if poller is not None:
            poller.join(timeout=2)
    elapsed = time.time() - t0
    row = {"block": block, "engine": engine["name"], "tso": engine["tso"],
           "ticks": args.ticks, "runs": args.runs,
           "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "elapsed_s": round(elapsed, 1)}
    if proc is not None:
        line = (proc.stdout.strip().splitlines() or [""])[-1]
        if line.startswith("{"):
            row["wrap"] = json.loads(line)
        else:
            row["wrap"] = {}
            row["wrapper_error"] = (proc.stderr or "")[-300:]
    else:
        row["wrap"] = {"timeout": True}
    text = out_file.read_text(errors="replace") if out_file.exists() else ""
    # Machlator mirrors guest printf to [I/MLR_STDIO] lines on stderr as well
    # as real stdout; filter out Machlator's own log prefix so each run is
    # counted once.
    clean_lines = [l for l in text.splitlines()
                   if not l.startswith("[I/MLR_") and not l.startswith("[W/MLR_")]
    clean = "\n".join(clean_lines)
    times = [float(m.group(2)) for m in PERFORMED_RE.finditer(clean)]
    cks = sorted(set(CHECKSUM_RE.findall(clean)))
    row["run_ms"] = times
    row["best_ms"] = min(times) if times else None
    row["median_ms"] = statistics.median(times) if times else None
    row["ups_best"] = (args.ticks * 1000.0 / row["best_ms"]) if times else None
    row["ups_median"] = (args.ticks * 1000.0 / row["median_ms"]) if times else None
    row["checksums"] = cks
    row["maps_seen"] = sorted(seen)
    row["has_armor_dll"] = any("armor" in m for m in seen)
    row["has_fex_dll"] = any("fex" in m for m in seen)
    row["armor_stats_line"] = "armor: stats" in text
    row["hw"] = read_hw()
    prop = row["wrap"]
    row["wall_s"] = (prop.get("wall_ns") / 1e9) if prop.get("wall_ns") else None
    row["cycles"] = prop.get("cycles")
    row["instructions"] = prop.get("instructions")
    row["maxrss_kb"] = prop.get("maxrss_kb")
    row["exit_code"] = prop.get("exit_code",
                                proc.returncode if proc else None)
    row["ok"] = bool(row["exit_code"] == 0 and len(times) == args.runs and cks)
    if args.keep_logs:
        summary = [l for l in clean_lines
                   if not re.match(r"^t(ick|\d+),", l) and not l.startswith(",")]
        (work / f"batch-{block}-{engine['name']}.summary.txt").write_text(
            "\n".join(summary) + "\n")
    if out_file.exists():
        out_file.unlink()
    shutil.rmtree(moddir, ignore_errors=True)
    return row


def median_or_none(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def pct(a, b):
    if a is None or b is None or b == 0:
        return None
    return (a / b - 1.0) * 100.0


def fmt(v, scale=1.0, digits=1):
    return "–" if v is None else f"{v / scale:.{digits}f}"


def write_report(meta, rows, path):
    engines = []
    for r in rows:
        if r["engine"] not in engines:
            engines.append(r["engine"])
    base = "fex" if "fex" in engines else engines[0]
    lines = ["# Factorio CLI benchmark — FEX vs Armor (armada-proton) — odin3\n",
             f"- Device: `{meta.get('uname', '?')}`",
             f"- Factorio: `{meta.get('version_line', '?')}` "
             f"(version {meta.get('factorio_version')}, build "
             f"{meta.get('factorio_build')}, {meta.get('platform')}, "
             f"{meta.get('distribution')})",
             f"- factorio.exe sha256 `{meta.get('factorio_sha256')}`; "
             f"proton `{meta.get('proton_version')}`",
             f"- Save: `{meta.get('save_hash')}` (sha256 verified); "
             f"ticks={meta.get('ticks')} runs={meta.get('runs')} "
             f"blocks={meta.get('blocks')}",
             f"- Engines: {', '.join(engines)} (baseline: {base}); "
             f"power profile: {meta.get('power_profile')}",
             "- Mode: `proton runinprefix factorio.exe --mod-directory <empty> "
             "--benchmark <save> --benchmark-ticks N --benchmark-runs R "
             "--benchmark-verbose all --benchmark-sanitize`, headless "
             "(DISPLAY unset), wrapped by `benchwrap`; AB/BA blocks.\n"]

    lines.append("## Per-block results\n")
    lines.append("| Block | Engine | runs ms | UPS best | UPS median | wall s | "
                 "cycles (M) | instr (M) | peak RSS MB | armor dll | fex dll | ok |")
    lines.append("|---:|---|---|---:|---:|---:|---:|---:|---:|:--:|:--:|:--:|")
    for r in rows:
        rms = ", ".join(f"{t:.1f}" for t in r["run_ms"]) or "–"
        lines.append(
            f"| {r['block']} | {r['engine']} | {rms} | "
            f"{fmt(r['ups_best'], digits=1)} | {fmt(r['ups_median'], digits=1)} | "
            f"{fmt(r['wall_s'], digits=1)} | {fmt(r['cycles'], 1e6)} | "
            f"{fmt(r['instructions'], 1e6)} | {fmt(r['maxrss_kb'], 1024.0)} | "
            f"{'yes' if r['has_armor_dll'] else 'no'} | "
            f"{'yes' if r['has_fex_dll'] else 'no'} | "
            f"{'yes' if r['ok'] else 'NO'} |")

    lines.append("\n## Medians across blocks\n")
    lines.append("| Engine | blocks | UPS best | UPS median | wall s | cycles (M) | "
                 "instr (M) | peak RSS MB | checksums |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for eng in engines:
        rs = [r for r in rows if r["engine"] == eng and r["ok"]]
        cks = sorted({c for r in rs for c in r["checksums"]})
        lines.append(
            f"| {eng} | {len(rs)} | "
            f"{fmt(median_or_none([r['ups_best'] for r in rs]), digits=1)} | "
            f"{fmt(median_or_none([r['ups_median'] for r in rs]), digits=1)} | "
            f"{fmt(median_or_none([r['wall_s'] for r in rs]), digits=1)} | "
            f"{fmt(median_or_none([r['cycles'] for r in rs]), 1e6)} | "
            f"{fmt(median_or_none([r['instructions'] for r in rs]), 1e6)} | "
            f"{fmt(median_or_none([r['maxrss_kb'] for r in rs]), 1024.0)} | "
            f"{','.join(cks) or '–'} |")

    for eng in engines:
        if eng == base:
            continue
        lines.append(f"\n## Paired deltas: {eng} vs {base}\n")
        lines.append("Per block both engines ran back-to-back (AB/BA); median of "
                     f"the per-block ratio ({eng}/{base} − 1), in percent. "
                     "Positive UPS = Armor faster; negative wall/cycles/RSS = "
                     "Armor cheaper.\n")
        lines.append("| Block | UPS best % | UPS median % | wall % | cycles % | "
                     "instr % | peak RSS % |")
        lines.append("|---:|---:|---:|---:|---:|---:|---:|")
        by = {}
        for r in rows:
            if r["ok"]:
                by.setdefault(r["block"], {})[r["engine"]] = r
        for blk in sorted(by):
            if set(by[blk]) < {eng, base}:
                continue
            a, b = by[blk][eng], by[blk][base]
            vals = [pct(a["ups_best"], b["ups_best"]),
                    pct(a["ups_median"], b["ups_median"]),
                    pct(a["wall_s"], b["wall_s"]),
                    pct(a["cycles"], b["cycles"]),
                    pct(a["instructions"], b["instructions"]),
                    pct(a["maxrss_kb"], b["maxrss_kb"])]
            lines.append(f"| {blk} | " +
                         " | ".join("–" if v is None else f"{v:+.1f}"
                                    for v in vals) + " |")
    lines.append("\n## Notes\n")
    lines.append("- UPS = ticks * 1000 / run_time_ms per run; `UPS best` uses the "
                 "best (minimum ms) run of the batch, as factoriobench.com does.")
    lines.append("- `runinprefix` is used because `proton run` goes through Wine's "
                 "`steam.exe` stub and drops Factorio's stdout.")
    lines.append("- `cycles`/`instructions`/peak RSS cover the whole batch process "
                 "(Wine + translator + 5 benchmark runs); wall includes load time.")
    lines.append("- Engine identity: mapped `lib*arm64ec/wow64*` DLLs seen in the "
                 "guest process's `/proc/<pid>/maps` while running.")
    path.write_text("\n".join(lines) + "\n")


def factorio_version_info(prefix, factorio):
    res = subprocess.run([prefix.proton, "runinprefix", str(factorio),
                          "--version"], env=prefix.env, capture_output=True,
                         text=True, timeout=120)
    out = res.stdout + res.stderr
    line = next((l.strip() for l in out.splitlines()
                 if l.strip().startswith("Version:")), "")
    info = {"version_line": line}
    m = re.search(r"Version:\s*([0-9]+(?:\.[0-9]+){1,2})", line)
    info["factorio_version"] = m.group(1) if m else None
    m = re.search(r"build\s+([0-9]+)", line)
    info["factorio_build"] = m.group(1) if m else None
    m = re.search(r"build\s+[0-9]+,\s*([^,)]+)", line)
    info["platform"] = m.group(1).strip() if m else None
    m = re.search(r"build\s+[0-9]+,\s*[^,)]+,\s*([^)]+)", line)
    info["distribution"] = m.group(1).strip() if m else None
    return info


def cpu_model():
    try:
        for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def memory_gib():
    try:
        for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / 1048576.0, 2)
    except (OSError, ValueError):
        pass
    return None


def power_profile():
    try:
        res = subprocess.run(["armada-power", "status"], capture_output=True,
                             text=True, timeout=10)
        for line in res.stdout.splitlines():
            if line.startswith("profile="):
                return line.split("=", 1)[1].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def main():
    home = pathlib.Path.home()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--work-dir", default=str(home / "armor-game/factorio"))
    ap.add_argument("--factorio", default="/run/media/armada/sd512/steamapps/"
                    "common/Factorio/bin/x64/factorio.exe")
    ap.add_argument("--factorio-macos", default="/run/media/armada/sd512/steamapps/"
                    "common/Factorio/factorio.app/Contents/MacOS/factorio")
    ap.add_argument("--factorio-native", default=str(
        home / "armor-game/factorio/native/factorio/bin/arm64/factorio"))
    ap.add_argument("--machlator", default=str(
        home / ".local/share/Steam/compatibilitytools.d/machlator-dev/machlator"))
    ap.add_argument("--compat-data",
                    default="/run/media/armada/sd512/steamapps/compatdata/427520")
    ap.add_argument("--proton", default=str(
        home / ".local/share/Steam/compatibilitytools.d/armada-proton/proton"))
    ap.add_argument("--steam-client", default=str(home / ".local/share/Steam"))
    ap.add_argument("--armor-dlls", default=None)
    ap.add_argument("--benchwrap",
                    default=str(home / "armor/bench/bin/arm64/benchwrap"))
    ap.add_argument("--save", default=None)
    ap.add_argument("--ticks", type=int, default=1000)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--blocks", type=int, default=3)
    ap.add_argument("--engines", default="fex,armor")
    ap.add_argument("--out", default=None)
    ap.add_argument("--meta", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--timeout", type=float, default=2400.0)
    ap.add_argument("--keep-logs", action="store_true")
    ap.add_argument("--probe", action="store_true",
                    help="short run: 100 ticks, 1 run, 1 block")
    args = ap.parse_args()
    if args.probe:
        args.ticks, args.runs, args.blocks = 100, 1, 1

    args.work_dir = pathlib.Path(args.work_dir).expanduser().resolve()
    work = args.work_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    args.factorio = pathlib.Path(args.factorio).expanduser()
    args.factorio_macos = pathlib.Path(args.factorio_macos).expanduser()
    args.factorio_native = pathlib.Path(args.factorio_native).expanduser()
    args.machlator = pathlib.Path(args.machlator).expanduser()
    args.compat_data = pathlib.Path(args.compat_data).expanduser()
    args.proton = pathlib.Path(args.proton).expanduser()
    args.steam_client = pathlib.Path(args.steam_client).expanduser()
    args.benchwrap = pathlib.Path(args.benchwrap).expanduser()
    if args.armor_dlls is None:
        args.armor_dlls = args.work_dir / "armor-dlls"
    args.armor_dlls = pathlib.Path(args.armor_dlls).expanduser()
    args.save = (pathlib.Path(args.save).expanduser() if args.save
                 else ensure_save(args.work_dir))
    if not args.save.is_file():
        raise SystemExit(f"missing save {args.save}")
    if sha256_file(args.save) != SAVE_HASH:
        raise SystemExit(f"save {args.save} does not match pinned sha256")
    if not os.access(args.benchwrap, os.X_OK):
        raise SystemExit(f"benchwrap not executable: {args.benchwrap}")

    engines = [parse_engine_spec(s) for s in args.engines.split(",")
               if s.strip()]
    kinds = {e["kind"] for e in engines}
    prefix = None
    vinfo = {}
    if "wine" in kinds:
        if not args.factorio.is_file():
            raise SystemExit(f"factorio.exe not found: {args.factorio}")
        prefix = Prefix(args)
        vinfo = factorio_version_info(prefix, args.factorio)
        prefix.backup_once()
    if "machlator" in kinds:
        if not args.factorio_macos.is_file():
            raise SystemExit(f"macOS factorio not found: {args.factorio_macos}")
        if not os.access(args.machlator, os.X_OK):
            raise SystemExit(f"machlator not executable: {args.machlator}")
    if "native" in kinds:
        if not os.access(args.factorio_native, os.X_OK):
            raise SystemExit(f"native factorio not executable: {args.factorio_native}")
        if not vinfo:
            res = subprocess.run([str(args.factorio_native), "--version"],
                                 capture_output=True, text=True, timeout=60)
            line = next((l.strip() for l in (res.stdout + res.stderr).splitlines()
                         if l.strip().startswith("Version:")), "")
            vinfo = {"version_line": line}
    meta = {
        "uname": " ".join(os.uname()),
        "host": os.uname().nodename,
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ticks": args.ticks, "runs": args.runs, "blocks": args.blocks,
        "engines": [e["name"] for e in engines],
        "save_hash": SAVE_HASH,
        "factorio": str(args.factorio) if "wine" in kinds else None,
        "factorio_sha256": sha256_file(args.factorio) if "wine" in kinds else None,
        "factorio_macos": str(args.factorio_macos) if "machlator" in kinds else None,
        "factorio_macos_sha256": (sha256_file(args.factorio_macos)
                                  if "machlator" in kinds else None),
        "machlator": str(args.machlator) if "machlator" in kinds else None,
        "machlator_sha256": sha256_file(args.machlator) if "machlator" in kinds else None,
        "machlator_version": ((args.machlator.parent / "version").read_text().strip()
                              if "machlator" in kinds and (args.machlator.parent / "version").exists()
                              else None),
        "factorio_native": str(args.factorio_native) if "native" in kinds else None,
        "factorio_native_sha256": (sha256_file(args.factorio_native)
                                   if "native" in kinds else None),
        "proton": str(args.proton) if "wine" in kinds else None,
        "proton_version": ((args.proton.parent / "version").read_text().strip()
                           if "wine" in kinds and (args.proton.parent / "version").exists()
                           else None),
        "compat_data": str(args.compat_data) if "wine" in kinds else None,
        "armor_dlls": ({n: (sha256_file(args.armor_dlls / n)
                            if (args.armor_dlls / n).exists() else None)
                        for n in ARMOR_DLLS} if "wine" in kinds else None),
        "cpu": cpu_model(), "memory_gib": memory_gib(),
        "power_profile": power_profile(),
        "probe": args.probe,
    }
    meta.update(vinfo)
    suffix = "probe-" if args.probe else ""
    out_path = (pathlib.Path(args.out).expanduser() if args.out
                else work / f"{suffix}raw.jsonl")
    meta_path = (pathlib.Path(args.meta).expanduser() if args.meta
                 else work / f"{suffix}meta.json")
    report_path = (pathlib.Path(args.report).expanduser() if args.report
                   else work / f"{suffix}report.md")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    print(f"== Factorio {vinfo.get('version_line')} "
          f"(sha {(meta['factorio_sha256'] or meta['factorio_native_sha256'] or meta['factorio_macos_sha256'] or '?')[:12]}), engines "
          f"{[e['name'] for e in engines]}, {args.blocks} block(s) of "
          f"{args.runs} run(s) x {args.ticks} ticks", flush=True)

    rows = []
    try:
        with out_path.open("w") as out:
            for block in range(args.blocks):
                order = engines if block % 2 == 0 else list(reversed(engines))
                for engine in order:
                    if engine["kind"] == "wine":
                        prefix.set_engine(engine)
                    row = run_batch(args, prefix, engine, block, work)
                    rows.append(row)
                    out.write(json.dumps(row) + "\n")
                    out.flush()
                    print(f"block {block} {engine['name']}: "
                          f"ok={row['ok']} ups={fmt(row['ups_best'])} "
                          f"wall={fmt(row['wall_s'])}s "
                          f"cycles={row['cycles']} "
                          f"armor={row['has_armor_dll']} "
                          f"fex={row['has_fex_dll']}", flush=True)
    finally:
        if prefix is not None:
            prefix.restore_fex()

    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    meta["out"] = str(out_path)
    meta["out_sha256"] = sha256_file(out_path)
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    write_report(meta, rows, report_path)
    print(f"wrote {out_path}, {meta_path} and {report_path}")


if __name__ == "__main__":
    main()
