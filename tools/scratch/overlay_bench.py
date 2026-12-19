#!/usr/bin/env python3
"""Odin 3 / Armada Gamescope+MangoHud overlay overhead benchmark harness.

Stage 0/1 harness for doc/plans/mangohud-overhead.md.  Drives a remote, stdlib-only
collector over ssh (Armada OS / Odin 3) that writes nothing to the device's filesystem
except toggling the existing `$MANGOHUD_CONFIGFILE` and Gamescope root X11 atoms
(both restored after every case), and records:

  * gamescope stats.pipe FPS/focus + exact DRM flip rate (crtc-0/status total_framecount)
  * Machlator's Present frame counter/rate from the game's last-run.txt
  * per-process GPU time/cycles from /proc/<pid>/fdinfo (Valheim, gamescope, mangoapp,
    steamwebhelper, Xwayland) - the kernel drm-fdinfo counters on msm
  * DRM plane layout from /sys/kernel/debug/dri/1/state (planes, format, UBWC modifier,
    inline rotation, stage/zpos, SSPP, color pipeline)
  * DPU core clock (per-second from debug/core_perf/core_clk_rate), DPU bw_ctl and
    interconnect votes (llcc_mc; display-subsystem, gpu), GPU freq residency (trans_stat)
  * CPU time per process, thermal zones, battery, mangoapp/Valheim X11 window geometry

Evidence it answered (2026-12-19, odin3, Valheim 892970 under machlator-dev):
  - With mangoapp visible (preset 4) Gamescope did 0.00 ms/s GPU work: three direct
    inline-rotated planes (Valheim XR24 1920x1080, mangoapp AR24 352x768, blank
    Steam-overlay placeholder AR24 1920x1080).  `no_display` unmaps mangoapp and
    drops to two planes (bw_ctl 4.37 -> 5.17 GB/s, core clk 269 -> 417 MHz).
  - Valheim stayed at 60 FPS either way (Machlator tells the game 60 Hz).

Usage (from the repo root in the devcontainer):
  ./tools/scratch/overlay_bench.py --label stage1 --window 60 --ignore 10 \
      --case 'V0-off={"mode":"off"}' --case 'V4-p4={"mode":"preset","preset":4}' \
      --order V0-off,V4-p4,V4-p4,V0-off

Case spec keys:
  mode: "off" (no_display) | "preset" (+preset=1..4) | "baseline" | "raw" (+config)
  preset: 1..4 (for mode=preset)
  sigstop: true -> SIGSTOP mangoapp for the case (resumed at end)
  composite_force: 1|0 -> GAMESCOPE_COMPOSITE_FORCE root atom (restored at end)
  fps_limit: N -> GAMESCOPE_FPS_LIMIT root atom (restored at end)
"""
import argparse
import csv
import json
import os
import re
import shlex
import statistics
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REMOTE_SCRIPT = r'''
import sys, os, json, time, glob, re, subprocess, ctypes, select, signal

DISPLAY = ":0"
DRM_DIR = "/sys/kernel/debug/dri/1"
GPUDEV = "/sys/class/devfreq/3d00000.gpu"
CONFIG_PREFIX = "control=mangohud\n"
BASELINE_FILE = "/tmp/overlay_bench_baseline.conf"


def read_text(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except Exception:
        return None


def read_int(path):
    t = read_text(path)
    if t is None:
        return None
    try:
        return int(t.strip())
    except Exception:
        return None


def find_pids(comm):
    out = []
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        try:
            with open(f"/proc/{p}/comm", "rb") as f:
                if f.read().decode("utf-8", "replace").strip() == comm:
                    out.append(int(p))
        except Exception:
            pass
    return sorted(out)


def read_environ(pid):
    env = {}
    raw = read_text(f"/proc/{pid}/environ") or ""
    for item in raw.split("\0"):
        if "=" in item:
            k, v = item.split("=", 1)
            env[k] = v
    return env


def read_cmdline(pid):
    raw = read_text(f"/proc/{pid}/cmdline") or ""
    return [x for x in raw.split("\0") if x]


def find_valheim_pid():
    cands = find_pids("MainValheimThre")
    if cands:
        return cands[0]
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        cmd = read_cmdline(p)
        if cmd and "machlator-dev/machlator" in cmd[0] and "--data" in cmd and "valheim" in " ".join(cmd).lower():
            return int(p)
    return None


def read_cpu_ms(pid):
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            s = f.read().decode("utf-8", "replace")
        rp = s.rfind(")")
        rest = s[rp + 2:].split()
        ticks = int(rest[11]) + int(rest[12])
        return ticks * 1000.0 / os.sysconf("SC_CLK_TCK")
    except Exception:
        return None


def read_proc_gpu(pid):
    if pid is None or not os.path.isdir(f"/proc/{pid}"):
        return (None, None, None, [])
    clients = {}
    for path in glob.glob(f"/proc/{pid}/fdinfo/*"):
        txt = read_text(path)
        if not txt or "drm-engine-gpu" not in txt:
            continue
        cid = re.search(r"drm-client-id:\s*(\d+)", txt)
        eng = re.search(r"drm-engine-gpu:\s*(\d+) ns", txt)
        cyc = re.search(r"drm-cycles-gpu:\s*(\d+)", txt)
        mem = re.search(r"drm-resident-memory:\s*(\d+) KiB", txt)
        if cid and eng:
            clients[int(cid.group(1))] = (
                int(eng.group(1)),
                int(cyc.group(1)) if cyc else 0,
                int(mem.group(1)) if mem else 0,
            )
    if not clients:
        return (None, None, None, [])
    return (
        sum(v[0] for v in clients.values()),
        sum(v[1] for v in clients.values()),
        sum(v[2] for v in clients.values()),
        sorted(clients.keys()),
    )


def sum_proc_gpu(pids):
    if not pids:
        return (None, None, None)
    e = c = m = 0
    seen = False
    for pid in pids:
        a, b, c_, _ = read_proc_gpu(pid)
        if a is not None:
            seen = True
            e += a
            c += b
            m += c_
    return (e, c, m) if seen else (None, None, None)


def sum_cpu_ms(pids):
    if not pids:
        return None
    vals = [read_cpu_ms(p) for p in pids]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


def read_debugfs_all():
    """One sudo invocation per sample: crtc status, drm state, interconnect, DPU clk."""
    script = (
        f"cat {DRM_DIR}/crtc-0/status; echo '@@@STATE@@@'; cat {DRM_DIR}/state; "
        f"echo '@@@IC@@@'; cat /sys/kernel/debug/interconnect/interconnect_summary; "
        f"echo '@@@CORE@@@'; cat {DRM_DIR}/debug/core_perf/core_clk_rate"
    )
    try:
        r = subprocess.run(["sudo", "-n", "sh", "-c", script], capture_output=True, text=True, timeout=3)
        out = r.stdout if r.returncode == 0 else ""
    except Exception:
        out = ""
    parts = out.split("@@@STATE@@@")
    status = parts[0] if parts else ""
    rest = parts[1] if len(parts) > 1 else ""
    parts2 = rest.split("@@@IC@@@")
    state = parts2[0] if parts2 else ""
    rest2 = parts2[1] if len(parts2) > 1 else ""
    parts3 = rest2.split("@@@CORE@@@")
    ic = parts3[0] if parts3 else ""
    core = parts3[1].strip() if len(parts3) > 1 else ""
    try:
        core_clk = int(core.splitlines()[0].strip())
    except Exception:
        core_clk = None
    return status, state, ic, core_clk


def read_crtc_state():
    """Read crtc-0/state once per case (it logs a dpu_crtc_get_intf_mode kernel WARN)."""
    try:
        r = subprocess.run(["sudo", "-n", "cat", f"{DRM_DIR}/crtc-0/state"], capture_output=True, text=True, timeout=3)
        txt = r.stdout if r.returncode == 0 else ""
    except Exception:
        txt = ""
    clk = re.search(r"core_clk_rate:\s*(\d+)", txt)
    bw = re.search(r"bw_ctl:\s*(\d+)k", txt)
    ib = re.search(r"max_per_pipe_ib:\s*(\d+)", txt)
    return {
        "core_clk_rate": int(clk.group(1)) if clk else None,
        "bw_ctl_kb_s": int(bw.group(1)) if bw else None,
        "max_per_pipe_ib": int(ib.group(1)) if ib else None,
    }


def parse_status(status):
    m = re.search(r"total_framecount:(\d+)", status or "")
    fps = re.search(r"vblank fps:(\d+)", status or "")
    mode = re.search(r"crtc:\d+ width:(\d+) height:(\d+)", status or "")
    return {
        "total_framecount": int(m.group(1)) if m else None,
        "vblank_mode_fps": int(fps.group(1)) if fps else None,
        "mode": f"{mode.group(1)}x{mode.group(2)}" if mode else None,
    }


def parse_planes(state):
    planes = []
    if not state:
        return planes
    blocks = re.split(r"(?m)^(?=plane\[\d+\]:)", state)
    for b in blocks:
        m = re.match(r"plane\[(\d+)\]: (\S+)", b)
        if not m:
            continue
        crtc = re.search(r"^\tcrtc=(.+)$", b, re.M)
        if not crtc or crtc.group(1).strip() in ("(null)", "0"):
            continue
        crtc = crtc.group(1).strip()
        if not crtc.startswith("crtc-0"):
            continue
        fb_m = re.search(r"^\tfb=(\d+)", b, re.M)
        if not fb_m or int(fb_m.group(1)) == 0:
            continue
        fmt_m = re.search(r"format=(\S+)", b)
        fmt = fmt_m.group(1) if fmt_m else "?"
        mod_m = re.search(r"modifier=(0x[0-9a-fA-F]+)", b)
        mod = "ubwc" if (mod_m and mod_m.group(1).lower() == "0x500000000000001") else (mod_m.group(1) if mod_m else "?")
        sz_m = re.search(r"size\[0\]=(\d+x\d+)", b) or re.search(r"^\t\tsize=(\d+x\d+)", b, re.M)
        sz = sz_m.group(1) if sz_m else "?"
        cpos = re.search(r"^\tcrtc-pos=(\S+)", b, re.M)
        rot = re.search(r"^\trotation=(\d+)", b, re.M)
        zpos = re.search(r"^\tnormalized-zpos=(\d+)", b, re.M)
        stage = re.search(r"^\tstage=(\d+)", b, re.M)
        cp = re.search(r"^\tcolor-pipeline=(\d+)", b, re.M)
        sspp = re.search(r"^\tsspp\[0\]=(\S+)", b, re.M)
        px = 0
        pm = re.match(r"(\d+)x(\d+)", sz)
        if pm:
            px = int(pm.group(1)) * int(pm.group(2))
        planes.append({
            "name": m.group(2),
            "fb": int(fb_m.group(1)),
            "fmt": fmt,
            "mod": mod,
            "size": sz,
            "pixels": px,
            "crtc_pos": cpos.group(1) if cpos else None,
            "rot": int(rot.group(1)) if rot else None,
            "zpos": int(zpos.group(1)) if zpos else None,
            "stage": int(stage.group(1)) if stage else None,
            "cp": int(cp.group(1)) if cp else None,
            "sspp": sspp.group(1) if sspp else None,
        })
    planes.sort(key=lambda p: (p["stage"] if p["stage"] is not None else 99, p["name"]))
    return planes


def planes_compact(planes):
    return ";".join(
        f"{p['name']}:{p['fmt']},{p['size']},{p['mod']},rot{p['rot']},st{p['stage']},z{p['zpos']},{p['sspp']},cp{p['cp']},pos{p['crtc_pos']}"
        for p in planes
    )


def parse_interconnect(txt):
    res = {"llcc_avg": None, "llcc_peak": None, "disp_avg": None, "disp_peak": None, "gpu_avg": None, "gpu_peak": None}
    for line in (txt or "").splitlines():
        s = line.strip()
        if s.startswith("llcc_mc@"):
            nums = [int(x) for x in s.split() if x.isdigit()]
            if len(nums) >= 2:
                res["llcc_avg"], res["llcc_peak"] = nums[-2], nums[-1]
        elif s.startswith("ae00000.display-subsystem"):
            nums = [int(x) for x in s.split() if x.isdigit()]
            if len(nums) >= 3:
                a, p = nums[-2], nums[-1]
                res["disp_avg"] = (res["disp_avg"] or 0) + a
                res["disp_peak"] = max(res["disp_peak"] or 0, p)
        elif s.startswith("3d00000.gpu"):
            nums = [int(x) for x in s.split() if x.isdigit()]
            if len(nums) >= 3:
                a, p = nums[-2], nums[-1]
                res["gpu_avg"] = (res["gpu_avg"] or 0) + a
                res["gpu_peak"] = max(res["gpu_peak"] or 0, p)
    return res


def parse_trans_stat():
    txt = read_text(f"{GPUDEV}/trans_stat") or ""
    out = {}
    for line in txt.splitlines():
        if ":" not in line:
            continue
        left, right = line.split(":", 1)
        toks = left.replace("*", " ").split()
        if not toks or not toks[-1].isdigit():
            continue
        nums = [x for x in right.split() if x.lstrip("-").isdigit()]
        if nums:
            out[int(toks[-1])] = int(nums[-1])
    return out


def read_thermal():
    cpu, gpu, ddr, bat = [], [], None, None
    for tz in glob.glob("/sys/class/thermal/thermal_zone*"):
        typ = read_text(tz + "/type")
        val = read_text(tz + "/temp")
        if not typ or not val:
            continue
        typ = typ.strip()
        try:
            t = int(val.strip()) / 1000.0
        except Exception:
            continue
        if typ.startswith("cpu") or typ.startswith("cpuss"):
            cpu.append(t)
        elif typ.startswith("gpu"):
            gpu.append(t)
        elif typ == "ddr-thermal":
            ddr = t
        elif typ == "battery":
            bat = t
    return (max(cpu) if cpu else None, max(gpu) if gpu else None, ddr, bat)


def read_power():
    base = "/sys/class/power_supply/battery"
    def val(name):
        t = read_text(f"{base}/{name}")
        return t.strip() if t else None
    return {
        "status": val("status"),
        "current_ua": val("current_now"),
        "voltage_uv": val("voltage_now"),
        "power_uw": val("power_now"),
        "capacity": val("capacity"),
    }


class StatsPipe:
    def __init__(self, path):
        self.path = path
        self.fd = None
        self.buf = b""
        self.fps = None
        self.focus = None
        self.updates = 0
        self._open()

    def _open(self):
        try:
            self.fd = os.open(self.path, os.O_RDONLY | os.O_NONBLOCK)
        except Exception:
            self.fd = None

    def poll(self):
        if self.fd is None:
            self._open()
        if self.fd is not None:
            try:
                r, _, _ = select.select([self.fd], [], [], 0)
            except Exception:
                r = []
            if r:
                try:
                    data = os.read(self.fd, 4096)
                except (BlockingIOError, OSError):
                    data = b""
                if not data:
                    try:
                        os.close(self.fd)
                    except Exception:
                        pass
                    self.fd = None
                else:
                    self.buf += data
                    while b"\n" in self.buf:
                        line, self.buf = self.buf.split(b"\n", 1)
                        s = line.decode("utf-8", "replace").strip()
                        if s.startswith("fps="):
                            try:
                                self.fps = float(s.split("=", 1)[1])
                                self.updates += 1
                            except Exception:
                                pass
                        elif s.startswith("focus="):
                            self.focus = s.split("=", 1)[1]
        return self.fps, self.focus


class MachLog:
    def __init__(self, path):
        self.path = path
        self.last_frame = None
        self.last_fps = None
        self.last_draws = None

    def poll(self):
        if not self.path:
            return self.last_frame, self.last_fps, self.last_draws
        try:
            with open(self.path, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - 16384))
                txt = f.read().decode("utf-8", "replace")
        except Exception:
            return self.last_frame, self.last_fps, self.last_draws
        ms = re.findall(r"Present frame #(\d+) \(.*?fps=([\d.]+), total_draws=(\d+)", txt)
        if ms:
            self.last_frame = int(ms[-1][0])
            self.last_fps = float(ms[-1][1])
            self.last_draws = int(ms[-1][2])
        return self.last_frame, self.last_fps, self.last_draws


class XWin:
    """Track a top-level X11 window's geometry (mangoapp on :0, Valheim on :1)."""

    def __init__(self, disp, name_contains):
        self.disp = disp
        self.name_contains = name_contains
        self.dpy = None
        self.xid = None
        self.errors = []
        try:
            self.x11 = ctypes.CDLL("libX11.so.6")
            self.x11.XOpenDisplay.restype = ctypes.c_void_p
            self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
            self.x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            self.x11.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                            ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                                            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint)]
            self.x11.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
            class A(ctypes.Structure):
                _fields_ = [
                    ("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                    ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                    ("root", ctypes.c_ulong), ("c_class", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                    ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                    ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                    ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long),
                    ("your_event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
                    ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p),
                ]
            self.A = A
            self.x11.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(A)]
            self.dpy = self.x11.XOpenDisplay(disp.encode())
            if self.dpy:
                self._find()
        except Exception as e:
            self.errors.append(str(e))

    def _fetch_name(self, w):
        p = ctypes.c_char_p()
        self.x11.XFetchName(self.dpy, w, ctypes.byref(p))
        return p.value.decode("utf-8", "replace") if p.value else ""

    def _find(self):
        root = self.x11.XDefaultRootWindow(self.dpy)
        r, p = ctypes.c_ulong(), ctypes.c_ulong()
        children = ctypes.POINTER(ctypes.c_ulong)()
        n = ctypes.c_uint()
        self.x11.XQueryTree(self.dpy, root, ctypes.byref(r), ctypes.byref(p), ctypes.byref(children), ctypes.byref(n))
        for i in range(n.value):
            w = children[i]
            nm = self._fetch_name(w)
            if self.name_contains in nm:
                self.xid = w
                return

    def geom(self):
        if not self.dpy or self.xid is None:
            return None
        try:
            a = self.A()
            self.x11.XGetWindowAttributes(self.dpy, self.xid, ctypes.byref(a))
            return {"w": a.width, "h": a.height, "x": a.x, "y": a.y, "map_state": a.map_state}
        except Exception:
            return None


def xprop_get(atom):
    try:
        r = subprocess.run(["xprop", "-display", DISPLAY, "-root", "-notype", atom],
                           capture_output=True, text=True, timeout=2)
        out = (r.stdout or "").replace("\0", "").strip()
        if "=" in out:
            return out.split("=", 1)[1].strip()
    except Exception:
        pass
    return None


def xprop_set(atom, value):
    try:
        subprocess.run(["xprop", "-display", DISPLAY, "-root", "-f", atom, "32c", "-set", atom, str(value)],
                       capture_output=True, text=True, timeout=2)
        return True
    except Exception:
        return False


def apply_config(config_path, mode, preset, baseline, spec):
    if mode == "off":
        content = CONFIG_PREFIX + "no_display\n"
    elif mode == "preset":
        content = CONFIG_PREFIX + f"preset={int(preset)}\n"
    elif mode == "baseline":
        content = baseline
    elif mode == "raw":
        content = spec.get("config", CONFIG_PREFIX + "no_display\n")
    else:
        content = CONFIG_PREFIX + "no_display\n"
    with open(config_path, "w") as f:
        f.write(content)
    return content


def main():
    spec = json.loads(sys.argv[1])
    window = int(spec.get("window", 60))
    label = spec.get("case", "case")
    cspec = spec.get("spec", {})

    gs_pids = find_pids("gamescope-wl")
    ma_pids = find_pids("mangoapp")
    vh_pid = find_valheim_pid()
    sw_pids = find_pids("steamwebhelper")
    xw_pids = find_pids("Xwayland")
    if not gs_pids:
        raise SystemExit("overlay_bench: gamescope-wl process not found")
    gs_pid = gs_pids[0]
    gs_env = read_environ(gs_pid)
    ma_env = read_environ(ma_pids[0]) if ma_pids else {}
    stats_path = gs_env.get("GAMESCOPE_STATS") or os.path.join(
        os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"),
        "gamescope-stats", "stats.pipe")
    if not os.path.exists(stats_path):
        cand = glob.glob(os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/run/user/1000"),
                                      "gamescope.*", "stats.pipe"))
        if cand:
            stats_path = cand[0]
    config_path = ma_env.get("MANGOHUD_CONFIGFILE")
    if not config_path:
        cand = glob.glob("/tmp/mangohud.*")
        config_path = cand[0] if cand else None
    if not config_path:
        raise SystemExit("overlay_bench: MANGOHUD_CONFIGFILE not found")
    baseline = read_text(BASELINE_FILE)
    if baseline is None:
        baseline = read_text(config_path) or (CONFIG_PREFIX + "preset=4\n")
        try:
            with open(BASELINE_FILE, "w") as f:
                f.write(baseline)
        except Exception:
            pass
    log_path = None
    if vh_pid:
        cmd = read_cmdline(vh_pid)
        if "--data" in cmd:
            idx = cmd.index("--data")
            if idx + 1 < len(cmd):
                log_path = os.path.join(cmd[idx + 1], "logs", "last-run.txt")

    pids = {
        "gamescope": gs_pid,
        "mangoapp": ma_pids[0] if ma_pids else None,
        "valheim": vh_pid,
        "steamwebhelper": sw_pids,
        "xwayland": xw_pids,
    }

    atoms_before = {}
    atoms_touched = []
    if cspec.get("composite_force") is not None:
        atoms_touched.append("GAMESCOPE_COMPOSITE_FORCE")
    if cspec.get("fps_limit") is not None:
        atoms_touched.append("GAMESCOPE_FPS_LIMIT")
    for a in atoms_touched:
        atoms_before[a] = xprop_get(a)

    config_applied = None
    sigstopped = False
    try:
        config_applied = apply_config(config_path, cspec.get("mode", "off"), cspec.get("preset", 4), baseline, cspec)
        if cspec.get("composite_force") is not None:
            xprop_set("GAMESCOPE_COMPOSITE_FORCE", int(cspec["composite_force"]))
        if cspec.get("fps_limit") is not None:
            xprop_set("GAMESCOPE_FPS_LIMIT", str(cspec["fps_limit"]))
        if cspec.get("sigstop") and not cspec.get("sigstop_after_settle") and pids["mangoapp"]:
            try:
                os.kill(pids["mangoapp"], signal.SIGSTOP)
                sigstopped = True
            except Exception:
                pass
        time.sleep(float(cspec.get("settle", 1.5)))
        if cspec.get("sigstop") and cspec.get("sigstop_after_settle") and pids["mangoapp"]:
            try:
                os.kill(pids["mangoapp"], signal.SIGSTOP)
                sigstopped = True
            except Exception:
                pass
            time.sleep(0.5)

        stats_pipe = StatsPipe(stats_path)
        mach_log = MachLog(log_path)
        mango_win = XWin(":0", "mangoapp")
        valheim_win = XWin(":1", "Valheim")
        trans_start = parse_trans_stat()

        def take_raw():
            status, drm_state, ic_txt, core_clk = read_debugfs_all()
            st = parse_status(status)
            planes = parse_planes(drm_state)
            ic = parse_interconnect(ic_txt)
            freq = read_int(f"{GPUDEV}/cur_freq")
            temps = read_thermal()
            power = read_power()
            sfps, sfocus = stats_pipe.poll()
            mframe, mfps, mdraws = mach_log.poll()
            vg = read_proc_gpu(pids["valheim"])
            gg = read_proc_gpu(pids["gamescope"])
            mg = read_proc_gpu(pids["mangoapp"])
            sw = sum_proc_gpu(pids["steamwebhelper"])
            xw = sum_proc_gpu(pids["xwayland"])
            return {
                "total_framecount": st["total_framecount"],
                "vblank_mode_fps": st["vblank_mode_fps"],
                "mode": st["mode"],
                "planes": planes,
                "ic": ic,
                "core_clk_rate": core_clk,
                "gpu_freq_hz": freq,
                "temps": temps,
                "power": power,
                "stats_fps": sfps,
                "stats_focus": sfocus,
                "mach_frame": mframe,
                "mach_fps_reported": mfps,
                "mach_draws": mdraws,
                "valheim": vg,
                "gamescope": gg,
                "mangoapp": mg,
                "steamwebhelper": sw,
                "xwayland": xw,
                "valheim_cpu_ms": read_cpu_ms(pids["valheim"]),
                "gamescope_cpu_ms": read_cpu_ms(pids["gamescope"]),
                "mangoapp_cpu_ms": read_cpu_ms(pids["mangoapp"]),
                "steamwebhelper_cpu_ms": sum_cpu_ms(pids["steamwebhelper"]),
                "xwayland_cpu_ms": sum_cpu_ms(pids["xwayland"]),
                "mango_win": mango_win.geom(),
                "valheim_win": valheim_win.geom(),
            }

        t0 = time.monotonic()
        prev = take_raw()
        prev_elapsed = time.monotonic() - t0
        samples = []

        def per_s(cur_val, prev_val, dt):
            if cur_val is None or prev_val is None:
                return None
            return (cur_val - prev_val) / dt

        for i in range(1, window + 1):
            target = t0 + i
            dt_sleep = target - time.monotonic()
            if dt_sleep > 0:
                time.sleep(dt_sleep)
            cur = take_raw()
            elapsed = time.monotonic() - t0
            dt = max(0.1, elapsed - prev_elapsed)
            prev_elapsed = elapsed
            disp = cur["planes"]
            mgeom = cur["mango_win"]
            vgeom = cur["valheim_win"]
            def gpu_ns(v):
                return None if v is None or v[0] is None else v[0] / 1e6  # ns -> ms
            def gpu_cyc(v):
                return None if v is None or v[1] is None else v[1] / 1e6  # cycles -> Mcyc
            sample = {
                "t": i,
                "dt": dt,
                "mode": cur["mode"],
                "vblank_mode_fps": cur["vblank_mode_fps"],
                "stats_fps": cur["stats_fps"],
                "stats_focus": cur["stats_focus"],
                "mach_frame": cur["mach_frame"],
                "mach_fps_reported": cur["mach_fps_reported"],
                "mach_draws": cur["mach_draws"],
                "flips_total": cur["total_framecount"],
                "flips_per_s": per_s(cur["total_framecount"], prev["total_framecount"], dt),
                "core_clk_rate_hz": cur["core_clk_rate"],
                "core_clk_rate_mhz": (cur["core_clk_rate"] / 1e6) if cur["core_clk_rate"] else None,
                "gpu_freq_mhz": (cur["gpu_freq_hz"] / 1e6) if cur["gpu_freq_hz"] else None,
                "ic_llcc_avg": cur["ic"]["llcc_avg"],
                "ic_llcc_peak": cur["ic"]["llcc_peak"],
                "ic_disp_avg": cur["ic"]["disp_avg"],
                "ic_disp_peak": cur["ic"]["disp_peak"],
                "ic_gpu_avg": cur["ic"]["gpu_avg"],
                "ic_gpu_peak": cur["ic"]["gpu_peak"],
                "planes_count": len(disp),
                "planes": planes_compact(disp),
                "planes_raw": disp,
                "cpu_t": cur["temps"][0],
                "gpu_t": cur["temps"][1],
                "ddr_t": cur["temps"][2],
                "bat_t": cur["temps"][3],
                "bat_status": cur["power"]["status"],
                "bat_power_uw": cur["power"]["power_uw"],
                "bat_current_ua": cur["power"]["current_ua"],
                "bat_voltage_uv": cur["power"]["voltage_uv"],
                "valheim_gpu_ms_s": per_s(gpu_ns(cur["valheim"]), gpu_ns(prev["valheim"]), dt),
                "valheim_gpu_mcyc_s": per_s(gpu_cyc(cur["valheim"]), gpu_cyc(prev["valheim"]), dt),
                "gamescope_gpu_ms_s": per_s(gpu_ns(cur["gamescope"]), gpu_ns(prev["gamescope"]), dt),
                "gamescope_gpu_mcyc_s": per_s(gpu_cyc(cur["gamescope"]), gpu_cyc(prev["gamescope"]), dt),
                "mangoapp_gpu_ms_s": per_s(gpu_ns(cur["mangoapp"]), gpu_ns(prev["mangoapp"]), dt),
                "mangoapp_gpu_mcyc_s": per_s(gpu_cyc(cur["mangoapp"]), gpu_cyc(prev["mangoapp"]), dt),
                "steamwebhelper_gpu_ms_s": per_s(gpu_ns(cur["steamwebhelper"]), gpu_ns(prev["steamwebhelper"]), dt),
                "xwayland_gpu_ms_s": per_s(gpu_ns(cur["xwayland"]), gpu_ns(prev["xwayland"]), dt),
                "valheim_cpu_ms_s": per_s(cur["valheim_cpu_ms"], prev["valheim_cpu_ms"], dt),
                "gamescope_cpu_ms_s": per_s(cur["gamescope_cpu_ms"], prev["gamescope_cpu_ms"], dt),
                "mangoapp_cpu_ms_s": per_s(cur["mangoapp_cpu_ms"], prev["mangoapp_cpu_ms"], dt),
                "steamwebhelper_cpu_ms_s": per_s(cur["steamwebhelper_cpu_ms"], prev["steamwebhelper_cpu_ms"], dt),
                "xwayland_cpu_ms_s": per_s(cur["xwayland_cpu_ms"], prev["xwayland_cpu_ms"], dt),
                "mango_w": mgeom["w"] if mgeom else None,
                "mango_h": mgeom["h"] if mgeom else None,
                "mango_x": mgeom["x"] if mgeom else None,
                "mango_y": mgeom["y"] if mgeom else None,
                "mango_map": mgeom["map_state"] if mgeom else None,
                "valheim_win_w": vgeom["w"] if vgeom else None,
                "valheim_win_h": vgeom["h"] if vgeom else None,
                "valheim_win_map": vgeom["map_state"] if vgeom else None,
            }
            samples.append(sample)
            prev = cur

        crtc_state = read_crtc_state()
        trans_end = parse_trans_stat()
        return_obj = {
            "case": label,
            "spec": cspec,
            "window": window,
            "started_at": time.time(),
            "pids": pids,
            "config_path": config_path,
            "stats_path": stats_path,
            "mach_log_path": log_path,
            "baseline_config": baseline,
            "applied_config": config_applied,
            "config_at_end": read_text(config_path),
            "atoms_before": atoms_before,
            "atoms_touched": atoms_touched,
            "atoms_after": {a: xprop_get(a) for a in atoms_touched},
            "trans_stat_start": trans_start,
            "trans_stat_end": trans_end,
            "crtc_state_end": crtc_state,
            "mango_win_xid": mango_win.xid,
            "valheim_win_xid": valheim_win.xid,
            "xwin_errors": [mango_win.errors, valheim_win.errors],
            "samples": samples,
        }
        print(json.dumps(return_obj))
    finally:
        if sigstopped and pids["mangoapp"]:
            try:
                os.kill(pids["mangoapp"], signal.SIGCONT)
            except Exception:
                pass
        for a, v in atoms_before.items():
            if v is not None:
                xprop_set(a, v)
        try:
            with open(config_path, "w") as f:
                f.write(baseline)
        except Exception:
            pass


if __name__ == "__main__":
    main()
'''

DEFAULT_CASES = [
    ("V0-off", {"mode": "off"}),
    ("V1-p1", {"mode": "preset", "preset": 1}),
    ("V2-p2", {"mode": "preset", "preset": 2}),
    ("V3-p3", {"mode": "preset", "preset": 3}),
    ("V4-p4", {"mode": "preset", "preset": 4}),
    ("V5-killed", {"mode": "off", "sigstop": True}),
    ("V6-forcecomp", {"mode": "off", "composite_force": 1}),
]


def run_remote(host, spec, label, window, timeout, verbose=False):
    payload = json.dumps({"case": label, "spec": spec, "window": window})
    cmd = ["ssh", "-o", "ConnectTimeout=10", host, "python3 - " + shlex.quote(payload)]
    r = subprocess.run(cmd, input=REMOTE_SCRIPT, text=True, capture_output=True, timeout=timeout)
    if verbose and r.stderr.strip():
        print(f"[{label}] remote stderr:\n{r.stderr[-2000:]}", file=sys.stderr)
    if r.returncode != 0:
        raise RuntimeError(f"remote failed rc={r.returncode}\nSTDERR:\n{r.stderr[-3000:]}")
    try:
        return json.loads(r.stdout)
    except Exception as e:
        raise RuntimeError(f"remote output not JSON: {e}\nSTDOUT head:\n{r.stdout[:1000]}\nSTDERR:\n{r.stderr[-2000:]}")


def stat_block(vals):
    vals = [v for v in vals if isinstance(v, (int, float))]
    if not vals:
        return None
    return {
        "n": len(vals),
        "mean": sum(vals) / len(vals),
        "min": min(vals),
        "max": max(vals),
        "std": statistics.pstdev(vals) if len(vals) > 1 else 0.0,
    }


def summarize_case(raw, ignore):
    samples = raw.get("samples", [])
    steady = [s for s in samples if s.get("t", 0) > ignore]
    out = {
        "case": raw.get("case"),
        "spec": raw.get("spec"),
        "window": raw.get("window"),
        "ignored_secs": ignore,
        "n_steady_samples": len(steady),
        "config_applied": raw.get("applied_config"),
        "config_at_end": raw.get("config_at_end"),
        "atoms_before": raw.get("atoms_before"),
        "atoms_after": raw.get("atoms_after"),
        "pids": raw.get("pids"),
        "crtc_state_end": raw.get("crtc_state_end"),
    }
    keys = [
        "stats_fps", "flips_per_s", "core_clk_rate_mhz", "gpu_freq_mhz",
        "ic_llcc_avg", "ic_disp_avg", "ic_gpu_avg",
        "valheim_gpu_ms_s", "valheim_gpu_mcyc_s",
        "gamescope_gpu_ms_s", "gamescope_gpu_mcyc_s",
        "mangoapp_gpu_ms_s", "mangoapp_gpu_mcyc_s",
        "steamwebhelper_gpu_ms_s", "xwayland_gpu_ms_s",
        "valheim_cpu_ms_s", "gamescope_cpu_ms_s", "mangoapp_cpu_ms_s",
        "steamwebhelper_cpu_ms_s", "xwayland_cpu_ms_s",
        "cpu_t", "gpu_t", "ddr_t", "bat_t",
        "planes_count",
    ]
    for k in keys:
        out[k] = stat_block([s.get(k) for s in steady])

    mf = [s for s in steady if isinstance(s.get("mach_frame"), (int, float))]
    if len(mf) >= 2:
        dt = mf[-1]["t"] - mf[0]["t"]
        out["mach_fps_counter"] = (mf[-1]["mach_frame"] - mf[0]["mach_frame"]) / dt if dt > 0 else None
    else:
        out["mach_fps_counter"] = None
    out["mach_fps_reported"] = stat_block([s.get("mach_fps_reported") for s in steady])
    rep = out["mach_fps_reported"]
    out["mach_fps"] = rep["mean"] if rep else out["mach_fps_counter"]

    def mean_of(key):
        b = out.get(key)
        return b["mean"] if b else None
    v_ms = mean_of("valheim_gpu_ms_s")
    flips = mean_of("flips_per_s")
    v_cyc = mean_of("valheim_gpu_mcyc_s")
    game_fps = out.get("mach_fps") or flips
    out["valheim_gpu_ms_per_frame"] = (v_ms / game_fps) if (v_ms is not None and game_fps) else None
    out["valheim_gpu_mcyc_per_frame"] = (v_cyc / game_fps) if (v_cyc is not None and game_fps) else None
    out["commits_per_game_frame"] = (flips / game_fps) if (flips is not None and game_fps) else None

    ts0 = raw.get("trans_stat_start") or {}
    ts1 = raw.get("trans_stat_end") or {}
    resid = {}
    if ts0 and ts1:
        delta = {int(f): ts1.get(f, 0) - ts0.get(f, 0) for f in set(ts0) | set(ts1)}
        total = sum(v for v in delta.values() if v > 0)
        if total > 0:
            resid = {str(int(f) // 1000000): round(100.0 * v / total, 1)
                     for f, v in sorted(delta.items()) if v > 0}
    out["gpu_freq_residency_pct"] = resid

    pc = Counter(s.get("planes") for s in steady if s.get("planes"))
    out["planes_top"] = [
        {"planes": p, "count": n, "pct": round(100.0 * n / max(1, len(steady)), 1)}
        for p, n in pc.most_common(3)
    ]
    wc = Counter((s.get("mango_w"), s.get("mango_h"), s.get("mango_x"), s.get("mango_y"), s.get("mango_map"))
                 for s in steady)
    out["mango_window_top"] = [{"geom": list(g), "count": n} for g, n in wc.most_common(3)]
    out["stats_focus_top"] = Counter(s.get("stats_focus") for s in steady).most_common(3)
    return out


CSV_FIELDS = [
    "t", "dt", "stats_fps", "stats_focus", "mach_frame", "mach_fps_reported",
    "flips_per_s", "core_clk_rate_mhz", "gpu_freq_mhz",
    "ic_llcc_avg", "ic_llcc_peak", "ic_disp_avg", "ic_disp_peak", "ic_gpu_avg", "ic_gpu_peak",
    "planes_count", "planes",
    "valheim_gpu_ms_s", "valheim_gpu_mcyc_s", "gamescope_gpu_ms_s", "gamescope_gpu_mcyc_s",
    "mangoapp_gpu_ms_s", "mangoapp_gpu_mcyc_s", "steamwebhelper_gpu_ms_s", "xwayland_gpu_ms_s",
    "valheim_cpu_ms_s", "gamescope_cpu_ms_s", "mangoapp_cpu_ms_s",
    "steamwebhelper_cpu_ms_s", "xwayland_cpu_ms_s",
    "cpu_t", "gpu_t", "ddr_t", "bat_t", "bat_status", "bat_power_uw",
    "mango_w", "mango_h", "mango_x", "mango_y", "mango_map",
    "valheim_win_w", "valheim_win_h", "valheim_win_map",
]


def write_case_artifacts(out_dir, raw, summary):
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "raw.json", "w") as f:
        json.dump(raw, f, indent=1)
    with open(out_dir / "summary.json", "w") as f:
        json.dump(summary, f, indent=1)
    with open(out_dir / "samples.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for s in raw.get("samples", []):
            w.writerow(s)


def fmt(v, nd=2, suffix=""):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}{suffix}"
    return f"{v}{suffix}"


def build_report(results, meta):
    lines = []
    lines.append("# Odin 3 MangoHud Overlay Overhead — Stage 1 Valheim A/B Report")
    lines.append("")
    lines.append(f"- Generated: {meta['generated']}")
    lines.append(f"- Host: `{meta['host']}`")
    lines.append(f"- Window: {meta['window']} s per case, first {meta['ignore']} s ignored")
    lines.append("")
    lines.append("| Seq | Case | Spec | Mach FPS | FPS Δ | Flips/s | Valheim GPU ms/s (ms/f) | Valheim Mcyc/f | gamescope GPU ms/s | mangoapp GPU ms/s | GPU MHz | DPU clk MHz | bw_ctl MB/s | Display IC avg | Planes | mangoapp win |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    base_fps = None
    for r in results:
        s = r["summary"]
        if base_fps is None and s.get("mach_fps"):
            base_fps = s.get("mach_fps")
        fps = s.get("mach_fps")
        dfps = (fps - base_fps) if (fps is not None and base_fps is not None) else None
        vg = s.get("valheim_gpu_ms_s") or {}
        vms = vg.get("mean")
        vmf = s.get("valheim_gpu_ms_per_frame")
        vmcyc = s.get("valheim_gpu_mcyc_per_frame")
        gsc = (s.get("gamescope_gpu_ms_s") or {}).get("mean")
        mag = (s.get("mangoapp_gpu_ms_s") or {}).get("mean")
        flips = s.get("flips_per_s") or {}
        freq = (s.get("gpu_freq_mhz") or {}).get("mean")
        dpuclk = (s.get("core_clk_rate_mhz") or {}).get("mean")
        crtc = s.get("crtc_state_end") or {}
        bw = crtc.get("bw_ctl_kb_s")
        bw_mb = (bw / 1000.0) if bw else None
        dispic = (s.get("ic_disp_avg") or {}).get("mean")
        pstr = str((s.get("planes_count") or {}).get("mean", "-"))
        mwin = s.get("mango_window_top") or []
        mwinstr = ""
        if mwin:
            g = mwin[0]["geom"]
            mwinstr = f"{g[0]}x{g[1]} map={g[4]}"
        dfps_s = "-"
        if dfps is not None:
            dfps_s = f"{'+' if dfps >= 0 else ''}{dfps:.2f}"
        lines.append(
            f"| {r['seq']} | {s.get('case')} | `{json.dumps(s.get('spec'))}` | {fmt(fps, 2)} | "
            f"{dfps_s} | {fmt(flips.get('mean'), 2)} | {fmt(vms, 1)} ({fmt(vmf, 2)}) | {fmt(vmcyc, 2)} | "
            f"{fmt(gsc, 2)} | {fmt(mag, 2)} | {fmt(freq, 0)} | {fmt(dpuclk, 0)} | {fmt(bw_mb, 0)} | "
            f"{fmt(dispic, 0)} | {pstr} | {mwinstr} |"
        )
    lines.append("")
    lines.append("## Per-case detail")
    for r in results:
        s = r["summary"]
        lines.append("")
        lines.append(f"### {r['seq']}. {s.get('case')} — `{json.dumps(s.get('spec'))}`")
        lines.append("")
        lines.append(f"- samples: {s.get('n_steady_samples')} steady; config applied: `{(s.get('config_applied') or '').strip()}`")
        lines.append(f"- Machlator FPS: {fmt(s.get('mach_fps'), 2)} (reported {fmt((s.get('mach_fps_reported') or {}).get('mean'), 2)})")
        fl = s.get("flips_per_s") or {}
        lines.append(f"- flips/s: {fmt(fl.get('mean'), 2)} ± {fmt(fl.get('std'), 2)} (min {fmt(fl.get('min'), 2)}, max {fmt(fl.get('max'), 2)})")
        lines.append(f"- stats.pipe fps: {fmt((s.get('stats_fps') or {}).get('mean'), 2)}; focus: {s.get('stats_focus_top')}")
        vg = s.get("valheim_gpu_ms_s") or {}
        lines.append(f"- Valheim GPU: {fmt(vg.get('mean'), 1)} ms/s ± {fmt(vg.get('std'), 1)}, "
                     f"{fmt(s.get('valheim_gpu_ms_per_frame'), 3)} ms/frame, {fmt(s.get('valheim_gpu_mcyc_per_frame'), 3)} Mcyc/frame")
        gs = s.get("gamescope_gpu_ms_s") or {}
        ma = s.get("mangoapp_gpu_ms_s") or {}
        sw = s.get("steamwebhelper_gpu_ms_s") or {}
        lines.append(f"- gamescope GPU: {fmt(gs.get('mean'), 2)} ms/s (max {fmt(gs.get('max'), 2)}); "
                     f"mangoapp GPU: {fmt(ma.get('mean'), 2)} ms/s (max {fmt(ma.get('max'), 2)}); "
                     f"steamwebhelper GPU: {fmt(sw.get('mean'), 2)} ms/s")
        lines.append(f"- CPU ms/s: Valheim {fmt((s.get('valheim_cpu_ms_s') or {}).get('mean'), 0)}, "
                     f"gamescope {fmt((s.get('gamescope_cpu_ms_s') or {}).get('mean'), 1)}, "
                     f"mangoapp {fmt((s.get('mangoapp_cpu_ms_s') or {}).get('mean'), 1)}, "
                     f"steamwebhelper {fmt((s.get('steamwebhelper_cpu_ms_s') or {}).get('mean'), 1)}")
        lines.append(f"- GPU freq: mean {fmt((s.get('gpu_freq_mhz') or {}).get('mean'), 0)} MHz; residency %: {s.get('gpu_freq_residency_pct')}")
        crtc = s.get("crtc_state_end") or {}
        clk = crtc.get("core_clk_rate")
        bw = crtc.get("bw_ctl_kb_s")
        lines.append(f"- DPU crtc-0 steady end: core_clk {fmt((clk / 1e6) if clk else None, 0)} MHz, "
                     f"bw_ctl {fmt((bw / 1000.0) if bw else None, 0)} MB/s, max_per_pipe_ib {crtc.get('max_per_pipe_ib')}")
        cc = s.get("core_clk_rate_mhz") or {}
        lines.append(f"- DPU per-second clk: mean {fmt(cc.get('mean'), 0)} MHz (min {fmt(cc.get('min'), 0)}, max {fmt(cc.get('max'), 0)})")
        lines.append(f"- interconnect avg: display {fmt((s.get('ic_disp_avg') or {}).get('mean'), 0)}, "
                     f"gpu {fmt((s.get('ic_gpu_avg') or {}).get('mean'), 0)}, "
                     f"llcc {fmt((s.get('ic_llcc_avg') or {}).get('mean'), 0)}")
        ct = s.get("cpu_t") or {}
        gt = s.get("gpu_t") or {}
        dt = s.get("ddr_t") or {}
        lines.append(f"- temps mean/max: cpu {fmt(ct.get('mean'), 1)}/{fmt(ct.get('max'), 1)} °C, "
                     f"gpu {fmt(gt.get('mean'), 1)}/{fmt(gt.get('max'), 1)} °C, ddr {fmt(dt.get('mean'), 1)} °C")
        for p in s.get("planes_top") or []:
            lines.append(f"- planes ({p['count']}/{s.get('n_steady_samples')} samples, {p['pct']}%): `{p['planes']}`")
        lines.append(f"- mangoapp windows: {s.get('mango_window_top')}")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Odin 3 Gamescope/MangoHud overlay benchmark harness")
    ap.add_argument("--host", default="armada@odin3")
    ap.add_argument("--label", default="stage1")
    ap.add_argument("--out", default=None, help="output directory (default artifacts/mangohud-overhead/<ts>-<label>)")
    ap.add_argument("--window", type=int, default=60, help="seconds sampled per case (default 60)")
    ap.add_argument("--ignore", type=int, default=10, help="first N seconds ignored in summary (default 10)")
    ap.add_argument("--case", action="append", default=[], metavar="LABEL=JSON",
                    help="case definition; repeatable")
    ap.add_argument("--order", default=None, help="comma-separated labels to run (default: case definition order)")
    ap.add_argument("--timeout", type=int, default=None, help="per-case ssh timeout (default window+120)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    cases = {}
    order = []
    if args.case:
        for item in args.case:
            if "=" not in item:
                ap.error(f"bad --case {item!r}: expected LABEL=JSON")
            label, js = item.split("=", 1)
            cases[label] = json.loads(js)
            order.append(label)
    else:
        for label, spec in DEFAULT_CASES:
            cases[label] = spec
            order.append(label)
    if args.order:
        order = [x.strip() for x in args.order.split(",") if x.strip()]
    for label in order:
        if label not in cases:
            ap.error(f"order label {label!r} has no --case definition")
    if args.out:
        out_root = Path(args.out)
    else:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        out_root = Path("artifacts/mangohud-overhead") / f"{ts}-{args.label}"
    out_root.mkdir(parents=True, exist_ok=True)
    timeout = args.timeout or (args.window + 120)
    results = []
    meta = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "host": args.host,
        "label": args.label,
        "window": args.window,
        "ignore": args.ignore,
    }
    print(f"overlay_bench: {len(order)} cases, window={args.window}s ignore={args.ignore}s -> {out_root}", flush=True)
    for idx, label in enumerate(order, 1):
        spec = dict(cases[label])
        spec.setdefault("settle", 1.5)
        print(f"[{idx}/{len(order)}] {label} {json.dumps(spec)} ...", flush=True)
        t0 = time.monotonic()
        raw = run_remote(args.host, spec, label, args.window, timeout, args.verbose)
        elapsed = time.monotonic() - t0
        summary = summarize_case(raw, args.ignore)
        case_dir = out_root / f"{idx:02d}-{label}"
        write_case_artifacts(case_dir, raw, summary)
        results.append({"seq": idx, "case_dir": str(case_dir), "summary": summary})
        with open(out_root / "results.json", "w") as f:
            json.dump({"meta": meta, "results": results}, f, indent=1)
        fps = summary.get("mach_fps")
        flips = (summary.get("flips_per_s") or {}).get("mean")
        vg = (summary.get("valheim_gpu_ms_s") or {}).get("mean")
        gs = (summary.get("gamescope_gpu_ms_s") or {}).get("mean")
        ma = (summary.get("mangoapp_gpu_ms_s") or {}).get("mean")
        print(f"    done in {elapsed:.1f}s: mach_fps={fmt(fps, 2)} flips/s={fmt(flips, 2)} "
              f"valheim={fmt(vg, 1)}ms/s gamescope={fmt(gs, 2)}ms/s mangoapp={fmt(ma, 2)}ms/s", flush=True)
    report = build_report(results, meta)
    with open(out_root / "report.md", "w") as f:
        f.write(report + "\n")
    print(report)
    print(f"\nartifacts in {out_root}")


if __name__ == "__main__":
    main()
