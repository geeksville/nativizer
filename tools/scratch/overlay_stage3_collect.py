#!/usr/bin/env python3
"""Stage 3 raw-data collector for the Odin 3 composition pipeline audit (2026-12-19).

Answers doc/plans/mangohud-overhead.md Stage 3 (H1-H9): per-second samples + rich raw
dumps across ABBA/forced-composition/preset/HDR/uncapped/capped Valheim cases.
Requires Valheim (892970) running on the target, sitting still in a complex scene.

Usage:
  python3 tools/scratch/overlay_stage3_collect.py [--host armada@odin3] [--out DIR]
  python3 tools/scratch/overlay_stage3_collect.py --context-only   # quick device survey
"""
import argparse
import csv
import json
import os
import shlex
import shutil
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone

REMOTE_COMMON = r'''
import sys, os, json, time, glob, re, subprocess, ctypes, select, signal

DISPLAY0 = ":0"
DISPLAY1 = ":1"
DRM_DIR = "/sys/kernel/debug/dri/1"
GPUDEV = "/sys/class/devfreq/3d00000.gpu"
RUNDIR = "/run/user/1000"
CONFIG_PREFIX = "control=mangohud\n"
SELECTED_ATOMS = [
    "GAMESCOPE_FPS_LIMIT", "GAMESCOPE_COMPOSITE_FORCE", "GAMESCOPE_COMPOSITE_DEBUG",
    "GAMESCOPE_DISPLAY_HDR_ENABLED", "GAMESCOPE_HDR_OUTPUT_FEEDBACK",
    "GAMESCOPE_DISPLAY_SUPPORTS_HDR", "GAMESCOPE_DYNAMIC_REFRESH",
    "GAMESCOPE_DISPLAY_REFRESH_RATE_FEEDBACK",
    "GAMESCOPE_DISPLAY_DYNAMIC_REFRESH_BASED_ON_GAME_PRESENCE",
    "GAMESCOPE_VRR_CAPABLE", "GAMESCOPE_VRR_ENABLED", "GAMESCOPE_ALLOW_TEARING",
    "GAMESCOPE_FOCUSED_APP", "GAMESCOPE_FOCUSED_WINDOW", "GAMESCOPE_FOCUSED_APP_GFX",
    "GAMESCOPE_NEW_SCALING_SCALER", "GAMESCOPE_NEW_SCALING_FILTER",
    "GAMESCOPE_SDR_ON_HDR_CONTENT_BRIGHTNESS", "GAMESCOPE_HDR_ON_SDR_TONEMAP_OPERATOR",
    "GAMESCOPE_HDR_INPUT_GAIN", "GAMESCOPE_SDR_INPUT_GAIN",
    "GAMESCOPE_DISPLAY_VIRTUAL_WHITE", "GAMESCOPE_COLOR_SDR_GAMUT_WIDENESS",
    "GAMESCOPE_COLOR_NIGHT_MODE", "GAMESCOPE_PID", "GAMESCOPE_LIMITER_FEEDBACK",
    "GAMESCOPE_CURSOR_VISIBLE_FEEDBACK", "GAMESCOPE_XWAYLAND_SERVER_ID",
    "GAMESCOPE_INPUT_COUNTER",
]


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


def read_proc_drm_clients(pid):
    out = []
    if pid is None or not os.path.isdir(f"/proc/{pid}"):
        return out
    seen = set()
    for path in glob.glob(f"/proc/{pid}/fdinfo/*"):
        txt = read_text(path)
        if not txt or "drm-engine-gpu" not in txt:
            continue
        cid = re.search(r"drm-client-id:\s*(\d+)", txt)
        if not cid or int(cid.group(1)) in seen:
            continue
        seen.add(int(cid.group(1)))
        def g(pat):
            m = re.search(pat, txt)
            return int(m.group(1)) if m else None
        out.append({
            "fdinfo": path,
            "client_id": int(cid.group(1)),
            "engine_gpu_ns": g(r"drm-engine-gpu:\s*(\d+) ns"),
            "cycles_gpu": g(r"drm-cycles-gpu:\s*(\d+)"),
            "maxfreq_hz": g(r"drm-maxfreq-gpu:\s*(\d+) Hz"),
            "total_memory_kib": g(r"drm-total-memory:\s*(\d+) KiB"),
            "shared_memory_kib": g(r"drm-shared-memory:\s*(\d+) KiB"),
            "resident_memory_kib": g(r"drm-resident-memory:\s*(\d+) KiB"),
        })
    out.sort(key=lambda x: x["client_id"])
    return out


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


def read_io(pid):
    if pid is None:
        return None
    txt = read_text(f"/proc/{pid}/io")
    if txt is None:
        return None
    out = {}
    for line in txt.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        try:
            out[k.strip()] = int(v.strip())
        except Exception:
            out[k.strip()] = v.strip()
    return out


def read_proc_status_selected(pid):
    if pid is None:
        return None
    txt = read_text(f"/proc/{pid}/status")
    if txt is None:
        return None
    keys = {
        "Name", "State", "Pid", "PPid", "Threads", "Cpus_allowed_list", "Mems_allowed_list",
        "CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp",
        "voluntary_ctxt_switches", "nonvoluntary_ctxt_switches",
        "VmPeak", "VmSize", "VmHWM", "VmRSS", "RssAnon", "RssFile", "RssShmem",
    }
    out = {}
    for line in txt.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        if k in keys:
            out[k] = v.strip()
    return out


def read_ctx_switches(pid):
    txt = read_text(f"/proc/{pid}/status") if pid else None
    if not txt:
        return None
    out = {}
    for line in txt.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        if k in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches", "Threads"):
            try:
                out[k] = int(v.strip())
            except Exception:
                out[k] = v.strip()
    return out
def read_threads(pid):
    if pid is None or not os.path.isdir(f"/proc/{pid}/task"):
        return []
    hz = os.sysconf("SC_CLK_TCK")
    out = []
    for t in os.listdir(f"/proc/{pid}/task"):
        base = f"/proc/{pid}/task/{t}"
        try:
            s = read_text(base + "/stat") or ""
            rp = s.rfind(")")
            comm = s[s.find("(") + 1:rp]
            rest_s = s[rp + 2:].split()
            utime = int(rest_s[11])
            stime = int(rest_s[12])
            prio = int(rest_s[15])
            nice = int(rest_s[16])
            proc_no = int(rest_s[36])
            rtprio = int(rest_s[37])
            policy = int(rest_s[38])
            wchan = (read_text(base + "/wchan") or "").strip()
            out.append({
                "tid": int(t), "comm": comm,
                "cpu_ms": (utime + stime) * 1000.0 / hz,
                "utime_ms": utime * 1000.0 / hz, "stime_ms": stime * 1000.0 / hz,
                "policy": policy, "rt_priority": rtprio, "nice": nice,
                "last_cpu": proc_no, "wchan": wchan,
            })
        except Exception:
            pass
    out.sort(key=lambda x: x["tid"])
    return out


def sudo_read_named(named_paths):
    pieces = []
    for name, path in named_paths:
        q = path.replace("'", "'\\''")
        pieces.append("printf '@@@%s@@@\\n' '" + name + "'; cat '" + q + "' 2>/dev/null || true")
    script = "; ".join(pieces)
    try:
        r = subprocess.run(["sudo", "-n", "sh", "-c", script], capture_output=True, text=True, timeout=15)
        out = r.stdout if r.returncode == 0 else ""
    except Exception:
        out = ""
    res = {}
    parts = re.split(r"^@@@([A-Za-z0-9_]+)@@@\n", out, flags=re.M)
    for i in range(1, len(parts) - 1, 2):
        res[parts[i]] = parts[i + 1]
    return res


def read_debugfs_all():
    script = (
        "cat " + DRM_DIR + "/crtc-0/status; echo '@@@STATE@@@'; cat " + DRM_DIR + "/state; "
        "echo '@@@IC@@@'; cat /sys/kernel/debug/interconnect/interconnect_summary; "
        "echo '@@@CORE@@@'; cat " + DRM_DIR + "/debug/core_perf/core_clk_rate; "
        "echo '@@@IRQ@@@'; cat " + DRM_DIR + "/debug/core_irq"
    )
    try:
        r = subprocess.run(["sudo", "-n", "sh", "-c", script], capture_output=True, text=True, timeout=5)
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
    rest3 = parts3[1] if len(parts3) > 1 else ""
    parts4 = rest3.split("@@@IRQ@@@")
    core = parts4[0].strip() if parts4 else ""
    irq = parts4[1] if len(parts4) > 1 else ""
    try:
        core_clk = int(core.splitlines()[0].strip())
    except Exception:
        core_clk = None
    return status, state, ic, core_clk, irq


def read_crtc_state():
    try:
        r = subprocess.run(["sudo", "-n", "cat", DRM_DIR + "/crtc-0/state"], capture_output=True, text=True, timeout=3)
        txt = r.stdout if r.returncode == 0 else ""
    except Exception:
        txt = ""
    clk = re.search(r"core_clk_rate:\s*(\d+)", txt)
    bw = re.search(r"bw_ctl:\s*(\d+)k", txt)
    ib = re.search(r"max_per_pipe_ib:\s*(\d+)", txt)
    return {
        "raw": txt,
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
        def grab(pat, default=None):
            mm = re.search(pat, b, re.M)
            return mm.group(1) if mm else default
        mod = grab(r"modifier=(0x[0-9a-fA-F]+)")
        mod_s = "ubwc" if (mod and mod.lower() == "0x500000000000001") else (mod if mod else "?")
        sz = grab(r"size\[0\]=(\d+x\d+)") or grab(r"^\t\tsize=(\d+x\d+)") or "?"
        px = 0
        pm = re.match(r"(\d+)x(\d+)", sz)
        if pm:
            px = int(pm.group(1)) * int(pm.group(2))
        planes.append({
            "plane_id": int(m.group(1)),
            "name": m.group(2),
            "fb": int(fb_m.group(1)),
            "fmt": grab(r"format=(\S+)", "?"),
            "modifier_hex": mod,
            "mod": mod_s,
            "size": sz,
            "pixels": px,
            "allocated_by": grab(r"allocated by = (.+)"),
            "crtc_pos": grab(r"^\tcrtc-pos=(\S+)"),
            "src_pos": grab(r"^\tsrc-pos=(\S+)"),
            "rot": int(grab(r"^\trotation=(\d+)")) if grab(r"^\trotation=(\d+)") else None,
            "zpos": int(grab(r"^\tnormalized-zpos=(\d+)")) if grab(r"^\tnormalized-zpos=(\d+)") else None,
            "stage": int(grab(r"^\tstage=(\d+)")) if grab(r"^\tstage=(\d+)") else None,
            "cp": int(grab(r"^\tcolor-pipeline=(\d+)")) if grab(r"^\tcolor-pipeline=(\d+)") else None,
            "sspp": grab(r"^\tsspp\[0\]=(\S+)"),
            "multirect_mode": grab(r"^\tmultirect_mode\[0\]=(.+)$"),
            "multirect_index": grab(r"^\tmultirect_index\[0\]=(.+)$"),
            "src0": grab(r"^\tsrc\[0\]=(.+)$"),
            "dst0": grab(r"^\tdst\[0\]=(.+)$"),
            "pitch0": int(grab(r"pitch\[0\]=\s*(\d+)")) if grab(r"pitch\[0\]=\s*(\d+)") else None,
            "color_encoding": grab(r"^\tcolor-encoding=(.+)$"),
            "color_range": grab(r"^\tcolor-range=(.+)$"),
        })
    planes.sort(key=lambda p: (p["stage"] if p["stage"] is not None else 99, p["name"]))
    return planes


def planes_compact(planes):
    return ";".join(
        f"{p['name']}:{p['fmt']},{p['size']},{p['mod']},rot{p['rot']},st{p['stage']},z{p['zpos']},{p['sspp']},cp{p['cp']},pos{p['crtc_pos']},by={p.get('allocated_by')}"
        for p in planes
    )


def parse_colorops(state):
    ops = []
    if not state:
        return ops
    blocks = re.split(r"(?m)^(?=colorop\[\d+\]:)", state)
    for b in blocks:
        m = re.match(r"colorop\[(\d+)\]:", b)
        if not m:
            continue
        def grab(pat):
            mm = re.search(pat, b, re.M)
            return mm.group(1).strip() if mm else None
        ops.append({
            "id": int(m.group(1)),
            "type": grab(r"type=(.+)"),
            "bypass": int(grab(r"bypass=(\d+)")) if grab(r"bypass=(\d+)") else None,
            "size": int(grab(r"size=(\d+)")) if grab(r"size=(\d+)") else None,
            "interpolation": grab(r"interpolation=(.+)"),
            "data_blob_id": int(grab(r"data blob id=(\d+)")) if grab(r"data blob id=(\d+)") else None,
            "next": int(grab(r"next=(\d+)")) if grab(r"next=(\d+)") else None,
        })
    return ops


def parse_framebuffers(txt):
    fbs = []
    if not txt:
        return fbs
    blocks = re.split(r"(?m)^(?=framebuffer\[\d+\]:)", txt)
    for b in blocks:
        m = re.match(r"framebuffer\[(\d+)\]:", b)
        if not m:
            continue
        def grab(pat):
            mm = re.search(pat, b, re.M)
            return mm.group(1) if mm else None
        size = grab(r"^\t\tsize=(\d+x\d+)") or grab(r"^\tsize=(\d+x\d+)")
        fbs.append({
            "id": int(m.group(1)),
            "allocated_by": grab(r"^\tallocated by = (.+)$"),
            "refcount": grab(r"^\trefcount=(\d+)"),
            "fmt": grab(r"^\tformat=(\S+)"),
            "modifier": grab(r"^\tmodifier=(0x[0-9a-fA-F]+)"),
            "size": size,
            "pitch": grab(r"pitch\[0\]=\s*(\d+)"),
        })
    return fbs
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


def read_all_thermal():
    out = []
    for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        typ = (read_text(tz + "/type") or "").strip()
        val = read_text(tz + "/temp")
        try:
            t = int(val.strip()) / 1000.0
        except Exception:
            t = None
        out.append({"zone": tz, "type": typ, "temp_c": t})
    return out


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


def read_cpufreq():
    out = []
    for d in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq")):
        out.append(read_int(d))
    return out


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
        if self.fd is None and self.path:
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
class X11:
    def __init__(self, disp):
        self.display = disp
        self.x11 = None
        self.dpy = None
        try:
            self.x11 = ctypes.CDLL("libX11.so.6")
            self.x11.XOpenDisplay.restype = ctypes.c_void_p
            self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            self.x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            self.x11.XDefaultRootWindow.restype = ctypes.c_ulong
            self.x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            self.x11.XQueryTree.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong,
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
        except Exception:
            self.dpy = None

    def windows(self):
        if not self.dpy or not self.x11:
            return []
        try:
            root = self.x11.XDefaultRootWindow(self.dpy)
            r, p = ctypes.c_ulong(), ctypes.c_ulong()
            children = ctypes.POINTER(ctypes.c_ulong)()
            n = ctypes.c_uint()
            if not self.x11.XQueryTree(self.dpy, root, ctypes.byref(r), ctypes.byref(p),
                                       ctypes.byref(children), ctypes.byref(n)):
                return []
            out = []
            for i in range(n.value):
                w = children[i]
                nm_p = ctypes.c_char_p()
                name = ""
                try:
                    self.x11.XFetchName(self.dpy, w, ctypes.byref(nm_p))
                    if nm_p.value:
                        name = nm_p.value.decode("utf-8", "replace")
                except Exception:
                    pass
                geom = None
                try:
                    a = self.A()
                    self.x11.XGetWindowAttributes(self.dpy, w, ctypes.byref(a))
                    geom = {"x": a.x, "y": a.y, "w": a.width, "h": a.height,
                            "map_state": a.map_state, "override_redirect": int(a.override_redirect)}
                except Exception:
                    pass
                out.append({"xid": int(w), "name": name, "geom": geom})
            return out
        except Exception:
            return []

    def close(self):
        if self.dpy and self.x11:
            try:
                self.x11.XCloseDisplay(self.dpy)
            except Exception:
                pass
            self.dpy = None


def xprop_get(atom):
    try:
        r = subprocess.run(["xprop", "-display", DISPLAY0, "-root", "-notype", atom],
                           capture_output=True, text=True, timeout=2)
        out = (r.stdout or "").replace("\0", "").strip()
        if "=" in out:
            return out.split("=", 1)[1].strip()
    except Exception:
        pass
    return None


def xprop_set(atom, value):
    try:
        subprocess.run(["xprop", "-display", DISPLAY0, "-root", "-f", atom, "32c", "-set", atom, str(value)],
                       capture_output=True, text=True, timeout=2)
        return True
    except Exception:
        return False
ENV_ALLOW_PREFIXES = (
    "GAMESCOPE_", "STEAM_GAMESCOPE_", "STEAM_MANGOAPP_", "STEAM_DISPLAY_", "STEAM_",
    "MESA_", "TU_", "VK_", "AMD_VK_", "ENABLE_", "__GL", "MANGOHUD", "MACHLATOR_", "MLR_",
    "XDG_", "WAYLAND_", "DISPLAY", "LD_PRELOAD", "LD_LIBRARY_PATH", "mesa_", "vblank_mode",
    "SDL_", "SteamAppId", "SteamGameId", "SteamClientLaunch", "SteamOverlayGameId",
    "SteamOS", "SteamEnv", "SteamDeck", "SteamTenfoot", "SteamGamepadUI",
    "SteamVirtualGamepadInfo", "SteamGenericControllers", "CURSOR_FILE",
)
ENV_DROP_TOKENS = ("SteamUser", "SteamAppUser", "SteamID", "SteamId", "SteamLogin",
                   "TOKEN", "PASS", "SECRET", "PASSWORD")


def filter_env(env):
    out = {}
    for k, v in sorted(env.items()):
        if any(t in k for t in ENV_DROP_TOKENS):
            continue
        if k.startswith(ENV_ALLOW_PREFIXES) or k in ("DISPLAY", "WAYLAND_DISPLAY", "LD_PRELOAD", "LD_LIBRARY_PATH"):
            out[k] = v
    return out


def resolve_env():
    gs = find_pids("gamescope-wl")
    ma = find_pids("mangoapp")
    xw = find_pids("Xwayland")
    sw = find_pids("steamwebhelper")
    st = find_pids("steam")
    vh = find_valheim_pid()
    if not gs:
        raise SystemExit("gamescope-wl not found")
    gs_pid = gs[0]
    gs_env = read_environ(gs_pid)
    ma_pid = ma[0] if ma else None
    ma_env = read_environ(ma_pid) if ma_pid else {}
    stats_path = gs_env.get("GAMESCOPE_STATS")
    if not stats_path or not os.path.exists(stats_path):
        cands = glob.glob(RUNDIR + "/gamescope.*/stats.pipe") + glob.glob(RUNDIR + "/gamescope-stats/stats.pipe")
        stats_path = cands[0] if cands else None
    config_path = ma_env.get("MANGOHUD_CONFIGFILE")
    if not config_path:
        cands = glob.glob("/tmp/mangohud.*")
        config_path = cands[0] if cands else None
    data_dir = log_path = None
    if vh:
        cmd = read_cmdline(vh)
        if "--data" in cmd:
            idx = cmd.index("--data")
            if idx + 1 < len(cmd):
                data_dir = cmd[idx + 1]
                log_path = os.path.join(data_dir, "logs", "last-run.txt")
    pids = {"gamescope": gs_pid, "mangoapp": ma_pid, "valheim": vh,
            "xwayland": xw, "steamwebhelper": sw, "steam": st}
    return {"pids": pids, "stats_path": stats_path, "config_path": config_path,
            "data_dir": data_dir, "log_path": log_path, "gs_env": gs_env, "ma_env": ma_env}
CORE_PERF_FILES = ["core_clk_rate", "enable_bw_release", "fix_core_ab_vote", "fix_core_clk_rate",
                   "fix_core_ib_vote", "low_core_ab", "max_core_ab", "max_core_clk_rate",
                   "min_core_ib", "min_dram_ib", "min_llcc_ib", "perf_mode"]
SSPP_FILES = ["clk_ctrl", "csc_blk", "features", "scaler_blk", "src_blk", "xin_id"]


def debug_files():
    out = [("debug_core_irq", DRM_DIR + "/debug/core_irq"),
           ("debug_lutdma", DRM_DIR + "/debug/lutdma"),
           ("debug_hw_log_mask", DRM_DIR + "/debug/hw_log_mask")]
    for n in CORE_PERF_FILES:
        out.append(("debug_core_perf_" + n, DRM_DIR + "/debug/core_perf/" + n))
    for i in range(1, 15):
        for n in SSPP_FILES:
            out.append((f"debug_sspp_{i}_{n}", DRM_DIR + f"/debug/sspp/{i}/{n}"))
    return out


def parse_crtc0_state(txt):
    clk = re.search(r"core_clk_rate:\s*(\d+)", txt or "")
    bw = re.search(r"bw_ctl:\s*(\d+)k", txt or "")
    ib = re.search(r"max_per_pipe_ib:\s*(\d+)", txt or "")
    return {
        "core_clk_rate": int(clk.group(1)) if clk else None,
        "bw_ctl_kb_s": int(bw.group(1)) if bw else None,
        "max_per_pipe_ib": int(ib.group(1)) if ib else None,
    }


def snapshot_debugfs(include_crtc_state=False):
    named = [
        ("dri_crtc0_status", DRM_DIR + "/crtc-0/status"),
        ("dri_state", DRM_DIR + "/state"),
        ("dri_framebuffer", DRM_DIR + "/framebuffer"),
        ("dri_clients", DRM_DIR + "/clients"),
        ("interconnect", "/sys/kernel/debug/interconnect/interconnect_summary"),
    ]
    if include_crtc_state:
        named.append(("dri_crtc0_state", DRM_DIR + "/crtc-0/state"))
    named += debug_files()
    raw = sudo_read_named(named)
    out = {
        "ts": time.time(),
        "raw": raw,
        "dri_state": raw.get("dri_state"),
        "dri_framebuffer": raw.get("dri_framebuffer"),
        "dri_clients": raw.get("dri_clients"),
        "dri_crtc0_status": raw.get("dri_crtc0_status"),
        "dri_crtc0_state": raw.get("dri_crtc0_state"),
        "interconnect": raw.get("interconnect"),
        "planes": parse_planes(raw.get("dri_state")),
        "colorops": parse_colorops(raw.get("dri_state")),
        "framebuffers": parse_framebuffers(raw.get("dri_framebuffer")),
        "interconnect_parsed": parse_interconnect(raw.get("interconnect")),
    }
    if include_crtc_state:
        out["crtc0_state_parsed"] = parse_crtc0_state(raw.get("dri_crtc0_state"))
    return out
'''

REMOTE_CONTEXT = REMOTE_COMMON + r'''
def main():
    env = resolve_env()
    pids = env["pids"]
    gs_pid = pids["gamescope"]
    ma_pid = pids["mangoapp"]
    vh = pids["valheim"]
    ctx = {"ts": time.time(), "pids": pids, "stats_path": env["stats_path"],
           "config_path": env["config_path"], "data_dir": env["data_dir"], "log_path": env["log_path"]}
    ctx["hostname"] = (read_text("/etc/hostname") or "").strip()
    ctx["uname"] = list(os.uname())
    ctx["os_release"] = read_text("/etc/os-release")
    ctx["cmdline"] = read_text("/proc/cmdline")
    ctx["proc_version"] = read_text("/proc/version")
    ctx["uptime"] = read_text("/proc/uptime")
    ctx["loadavg"] = read_text("/proc/loadavg")
    mi = read_text("/proc/meminfo") or ""
    ctx["meminfo_selected"] = [l for l in mi.splitlines() if l.startswith(("MemTotal", "MemFree", "MemAvailable", "SwapTotal", "SwapFree"))]
    ctx["cpuinfo_count"] = len([l for l in (read_text("/proc/cpuinfo") or "").splitlines() if l.startswith("processor")])
    ctx["cmdline_gamescope"] = read_cmdline(gs_pid)
    ctx["cmdline_mangoapp"] = read_cmdline(ma_pid) if ma_pid else None
    ctx["cmdline_valheim"] = read_cmdline(vh) if vh else None
    ctx["cmdline_xwayland"] = {str(p): read_cmdline(p) for p in pids["xwayland"]}
    ctx["env_gamescope"] = filter_env(env["gs_env"])
    ctx["env_mangoapp"] = filter_env(env["ma_env"])
    ctx["env_valheim"] = filter_env(read_environ(vh)) if vh else None
    ctx["mango_config"] = read_text(env["config_path"]) if env["config_path"] else None
    ctx["exe"] = {}
    for name, pid in [("gamescope", gs_pid), ("mangoapp", ma_pid), ("valheim", vh)]:
        if pid:
            ctx["exe"][name] = os.path.realpath(f"/proc/{pid}/exe")
    ctx["getcap"] = {}
    for name, path in [("gamescope", "/usr/bin/gamescope"), ("mangoapp", "/usr/bin/mangoapp"), ("Xwayland", "/usr/bin/Xwayland")]:
        try:
            r = subprocess.run(["getcap", path], capture_output=True, text=True, timeout=2)
            ctx["getcap"][name] = (r.stdout or "").strip()
        except Exception:
            ctx["getcap"][name] = None
    def proc_entry(pid):
        if not pid:
            return None
        maps = read_text(f"/proc/{pid}/maps") or ""
        map_lines = maps.splitlines()
        libs = []
        for l in map_lines:
            parts = l.split(None, 5)
            if len(parts) == 6 and parts[5].startswith("/"):
                pth = parts[5]
                if pth not in libs:
                    libs.append(pth)
        fds = []
        for f in sorted(glob.glob(f"/proc/{pid}/fd/*")):
            try:
                fds.append({"fd": os.path.basename(f), "target": os.readlink(f)})
            except Exception:
                pass
        return {
            "pid": pid, "comm": (read_text(f"/proc/{pid}/comm") or "").strip(),
            "exe": os.path.realpath(f"/proc/{pid}/exe"),
            "cmdline": read_cmdline(pid),
            "cwd": os.path.realpath(f"/proc/{pid}/cwd") if os.path.exists(f"/proc/{pid}/cwd") else None,
            "environ_filtered": filter_env(read_environ(pid)),
            "status": read_proc_status_selected(pid),
            "io": read_io(pid),
            "maps_count": len(map_lines),
            "maps_libs": libs,
            "fds": fds,
            "threads": read_threads(pid),
        }
    ctx["procs"] = {}
    for name, pid in [("gamescope", gs_pid), ("mangoapp", ma_pid), ("valheim", vh)]:
        if pid:
            ctx["procs"][name] = proc_entry(pid)
    ctx["procs_xwayland"] = [proc_entry(p) for p in pids["xwayland"]]
    ctx["procs_steamwebhelper"] = [proc_entry(p) for p in pids["steamwebhelper"][:2]]
    ctx["drm_clients"] = {
        "gamescope": read_proc_drm_clients(gs_pid),
        "mangoapp": read_proc_drm_clients(ma_pid),
        "valheim": read_proc_drm_clients(vh),
    }
    ctx["atoms_selected"] = {a: xprop_get(a) for a in SELECTED_ATOMS}
    try:
        r = subprocess.run(["xprop", "-display", DISPLAY0, "-root", "-notype"], capture_output=True, text=True, timeout=5)
        ctx["xprop_root"] = r.stdout
    except Exception:
        ctx["xprop_root"] = None
    for name, cmd in [("xrandr_0", ["xrandr", "-display", DISPLAY0]),
                      ("xrandr_1", ["xrandr", "-display", DISPLAY1]),
                      ("xdpyinfo_0", ["xdpyinfo", "-display", DISPLAY0]),
                      ("vulkaninfo_summary", ["vulkaninfo", "--summary"]),
                      ("glxinfo_b", ["glxinfo", "-display", DISPLAY0, "-B"])]:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            ctx[name] = r.stdout if r.returncode == 0 else (r.stdout + "\nSTDERR:\n" + r.stderr)
        except Exception as e:
            ctx[name] = "ERROR: " + str(e)
    try:
        r = subprocess.run(["sudo", "-n", "dmesg"], capture_output=True, text=True, timeout=5)
        ctx["dmesg"] = r.stdout if r.returncode == 0 else None
    except Exception:
        ctx["dmesg"] = None
    try:
        r = subprocess.run(["journalctl", "--user", "-b", "--no-pager"], capture_output=True, text=True, timeout=10)
        ctx["journal_user_boot"] = r.stdout if r.returncode == 0 else None
    except Exception:
        ctx["journal_user_boot"] = None
    if env["data_dir"]:
        logs = os.path.join(env["data_dir"], "logs")
        ctx["machlator_logs_listing"] = []
        try:
            for fn in sorted(os.listdir(logs)):
                p = os.path.join(logs, fn)
                try:
                    st = os.stat(p)
                    ctx["machlator_logs_listing"].append({"name": fn, "size": st.st_size, "mtime": st.st_mtime})
                except Exception:
                    pass
        except Exception:
            pass
        if env["log_path"]:
            ctx["machlator_last_run_head"] = (read_text(env["log_path"]) or "")[:20000]
    ctx["machlator_dev_version"] = read_text("/var/home/armada/.local/share/Steam/compatibilitytools.d/machlator-dev/version")
    ctx["machlator_tool"] = read_text("/var/home/armada/.local/share/Steam/compatibilitytools.d/machlator-dev/machlator-tool")
    ctx["snapshot"] = snapshot_debugfs(include_crtc_state=True)
    ctx["devfreq"] = {
        "cur_freq": read_int(f"{GPUDEV}/cur_freq"),
        "available_frequencies": read_text(f"{GPUDEV}/available_frequencies"),
        "governor": (read_text(f"{GPUDEV}/governor") or "").strip(),
        "trans_stat": read_text(f"{GPUDEV}/trans_stat"),
    }
    ctx["thermal"] = read_all_thermal()
    ctx["power"] = read_power()
    ctx["cpufreq_khz"] = read_cpufreq()
    ctx["armada_etc"] = {}
    for fn in sorted(glob.glob("/etc/armada/*")):
        if os.path.isfile(fn) and os.path.getsize(fn) < 100000:
            ctx["armada_etc"][fn] = read_text(fn)
    try:
        for cand in ["/run/media/armada/sd512/steamapps/appmanifest_892970.acf",
                     "/var/home/armada/.local/share/Steam/steamapps/appmanifest_892970.acf"]:
            if os.path.exists(cand):
                txt = read_text(cand) or ""
                mm = re.search(r'"buildid"\s+"(\d+)"', txt)
                ctx["appmanifest_buildid"] = mm.group(1) if mm else None
                break
    except Exception:
        pass
    print(json.dumps(ctx))


if __name__ == "__main__":
    main()
'''
REMOTE_CASE = REMOTE_COMMON + r'''
def main():
    spec = json.loads(sys.argv[1])
    case = spec.get("case", "case")
    cspec = spec.get("spec", {})
    window = int(spec.get("window", 60))
    ignore = int(spec.get("ignore", 10))
    env = resolve_env()
    pids = env["pids"]
    vh = pids["valheim"]
    if not vh:
        raise SystemExit("valheim not running")
    ma = pids["mangoapp"]
    gs = pids["gamescope"]
    xw = pids["xwayland"]
    sw = pids["steamwebhelper"]
    st = pids["steam"]
    config_path = env["config_path"]
    stats_path = env["stats_path"]
    log_path = env["log_path"]
    baseline = spec.get("baseline_config")
    if baseline is None:
        baseline = read_text(config_path) or ""

    atoms_touched = []
    if "fps_limit" in cspec:
        atoms_touched.append("GAMESCOPE_FPS_LIMIT")
    if "composite_force" in cspec:
        atoms_touched.append("GAMESCOPE_COMPOSITE_FORCE")
    if "display_hdr_enabled" in cspec:
        atoms_touched.append("GAMESCOPE_DISPLAY_HDR_ENABLED")
    atoms_before = {a: xprop_get(a) for a in atoms_touched}

    mode = cspec.get("mode", "off")
    if mode == "off":
        content = CONFIG_PREFIX + "no_display\n"
    elif mode == "preset":
        content = CONFIG_PREFIX + f"preset={int(cspec.get('preset', 4))}\n"
    elif mode == "baseline":
        content = baseline
    elif mode == "raw":
        content = cspec.get("config", CONFIG_PREFIX + "no_display\n")
    else:
        content = CONFIG_PREFIX + "no_display\n"

    start_wall = time.time()
    sigstopped = False
    config_applied = None
    try:
        if config_path:
            with open(config_path, "w") as f:
                f.write(content)
            config_applied = content
        if "fps_limit" in cspec:
            xprop_set("GAMESCOPE_FPS_LIMIT", str(int(cspec["fps_limit"])))
        if "composite_force" in cspec:
            xprop_set("GAMESCOPE_COMPOSITE_FORCE", str(int(cspec["composite_force"])))
        if "display_hdr_enabled" in cspec:
            xprop_set("GAMESCOPE_DISPLAY_HDR_ENABLED", str(int(cspec["display_hdr_enabled"])))
        if cspec.get("sigstop") and not cspec.get("sigstop_after_settle") and ma:
            try:
                os.kill(ma, signal.SIGSTOP)
                sigstopped = True
            except Exception:
                pass
        time.sleep(float(cspec.get("settle", 2.0)))
        if cspec.get("sigstop") and cspec.get("sigstop_after_settle") and ma:
            try:
                os.kill(ma, signal.SIGSTOP)
                sigstopped = True
            except Exception:
                pass
            time.sleep(0.5)

        stats_pipe = StatsPipe(stats_path)
        mach_log = MachLog(log_path)
        xdpy = [X11(DISPLAY0), X11(DISPLAY1)]

        def windows_dump():
            try:
                return {"0": xdpy[0].windows(), "1": xdpy[1].windows()}
            except Exception:
                return {"0": [], "1": []}

        def threads_dump():
            out = {
                "gamescope": read_threads(gs),
                "mangoapp": read_threads(ma) if ma else [],
                "valheim": read_threads(vh) if vh else [],
                "xwayland": [],
            }
            for p in xw:
                out["xwayland"].extend(read_threads(p))
            return out

        def make_dump(include_crtc_state):
            d = snapshot_debugfs(include_crtc_state=include_crtc_state)
            d["ts"] = time.time()
            try:
                r = subprocess.run(["xprop", "-display", DISPLAY0, "-root", "-notype"],
                                   capture_output=True, text=True, timeout=5)
                d["xprop_root"] = r.stdout
            except Exception:
                d["xprop_root"] = None
            d["atoms"] = {a: xprop_get(a) for a in SELECTED_ATOMS}
            d["windows"] = windows_dump()
            d["threads"] = threads_dump()
            d["proc_status"] = {
                "gamescope": read_proc_status_selected(gs),
                "mangoapp": read_proc_status_selected(ma),
                "valheim": read_proc_status_selected(vh),
            }
            d["proc_io"] = {
                "gamescope": read_io(gs),
                "mangoapp": read_io(ma),
                "valheim": read_io(vh),
            }
            d["drm_clients"] = {
                "gamescope": read_proc_drm_clients(gs),
                "mangoapp": read_proc_drm_clients(ma),
                "valheim": read_proc_drm_clients(vh),
            }
            d["trans_stat"] = parse_trans_stat()
            d["cpufreq_khz"] = read_cpufreq()
            d["thermal"] = read_all_thermal()
            d["power"] = read_power()
            return d
        def take_raw():
            status, state, ic_txt, core_clk, irq_txt = read_debugfs_all()
            stt = parse_status(status)
            planes = parse_planes(state)
            ic = parse_interconnect(ic_txt)
            irqs = [int(x) for x in re.findall(r"count:(\d+)", irq_txt or "")]
            sfps, sfocus = stats_pipe.poll()
            mframe, mfps, mdraws = mach_log.poll()
            return {
                "total_framecount": stt["total_framecount"],
                "vblank_mode_fps": stt["vblank_mode_fps"],
                "mode": stt["mode"],
                "planes": planes,
                "ic": ic,
                "irq_counts": irqs,
                "core_clk_rate": core_clk,
                "gpu_freq_hz": read_int(f"{GPUDEV}/cur_freq"),
                "cpufreq_khz": read_cpufreq(),
                "temps": read_thermal(),
                "power": read_power(),
                "stats_fps": sfps,
                "stats_focus": sfocus,
                "mach_frame": mframe,
                "mach_fps_reported": mfps,
                "mach_draws": mdraws,
                "valheim": read_proc_gpu(vh),
                "gamescope": read_proc_gpu(gs),
                "mangoapp": read_proc_gpu(ma),
                "steamwebhelper": sum_proc_gpu(sw),
                "xwayland": sum_proc_gpu(xw),
                "steam": sum_proc_gpu(st),
                "valheim_cpu_ms": read_cpu_ms(vh),
                "gamescope_cpu_ms": read_cpu_ms(gs),
                "mangoapp_cpu_ms": read_cpu_ms(ma),
                "steamwebhelper_cpu_ms": sum_cpu_ms(sw),
                "xwayland_cpu_ms": sum_cpu_ms(xw),
                "steam_cpu_ms": sum_cpu_ms(st),
                "io_gamescope": read_io(gs),
                "io_mangoapp": read_io(ma),
                "io_valheim": read_io(vh),
                "ctx_gamescope": read_ctx_switches(gs),
                "ctx_mangoapp": read_ctx_switches(ma),
                "ctx_valheim": read_ctx_switches(vh),
                "windows": windows_dump(),
            }

        def per_s(a, b, dt):
            if a is None or b is None:
                return None
            return (a - b) / dt

        def gpu_ns(v):
            return None if v is None or v[0] is None else v[0] / 1e6

        def gpu_cyc(v):
            return None if v is None or v[1] is None else v[1] / 1e6

        dump_start = make_dump(False)
        t0 = time.monotonic()
        prev = take_raw()
        prev_elapsed = time.monotonic() - t0
        samples = []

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
            s = {
                "t": i, "dt": dt, "wall": time.time(),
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
                "irq_counts": cur["irq_counts"],
                "irq_per_s": [per_s(a, b, dt) for a, b in zip(cur["irq_counts"], prev["irq_counts"])],
                "gpu_freq_mhz": (cur["gpu_freq_hz"] / 1e6) if cur["gpu_freq_hz"] else None,
                "cpufreq_khz": cur["cpufreq_khz"],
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
                "power": cur["power"],
                "valheim_gpu_ms_s": per_s(gpu_ns(cur["valheim"]), gpu_ns(prev["valheim"]), dt),
                "valheim_gpu_mcyc_s": per_s(gpu_cyc(cur["valheim"]), gpu_cyc(prev["valheim"]), dt),
                "gamescope_gpu_ms_s": per_s(gpu_ns(cur["gamescope"]), gpu_ns(prev["gamescope"]), dt),
                "gamescope_gpu_mcyc_s": per_s(gpu_cyc(cur["gamescope"]), gpu_cyc(prev["gamescope"]), dt),
                "mangoapp_gpu_ms_s": per_s(gpu_ns(cur["mangoapp"]), gpu_ns(prev["mangoapp"]), dt),
                "mangoapp_gpu_mcyc_s": per_s(gpu_cyc(cur["mangoapp"]), gpu_cyc(prev["mangoapp"]), dt),
                "steamwebhelper_gpu_ms_s": per_s(gpu_ns(cur["steamwebhelper"]), gpu_ns(prev["steamwebhelper"]), dt),
                "xwayland_gpu_ms_s": per_s(gpu_ns(cur["xwayland"]), gpu_ns(prev["xwayland"]), dt),
                "steam_gpu_ms_s": per_s(gpu_ns(cur["steam"]), gpu_ns(prev["steam"]), dt),
                "valheim_cpu_ms_s": per_s(cur["valheim_cpu_ms"], prev["valheim_cpu_ms"], dt),
                "gamescope_cpu_ms_s": per_s(cur["gamescope_cpu_ms"], prev["gamescope_cpu_ms"], dt),
                "mangoapp_cpu_ms_s": per_s(cur["mangoapp_cpu_ms"], prev["mangoapp_cpu_ms"], dt),
                "steamwebhelper_cpu_ms_s": per_s(cur["steamwebhelper_cpu_ms"], prev["steamwebhelper_cpu_ms"], dt),
                "xwayland_cpu_ms_s": per_s(cur["xwayland_cpu_ms"], prev["xwayland_cpu_ms"], dt),
                "steam_cpu_ms_s": per_s(cur["steam_cpu_ms"], prev["steam_cpu_ms"], dt),
                "io": {"gamescope": cur["io_gamescope"], "mangoapp": cur["io_mangoapp"], "valheim": cur["io_valheim"]},
                "ctx": {"gamescope": cur["ctx_gamescope"], "mangoapp": cur["ctx_mangoapp"], "valheim": cur["ctx_valheim"]},
                "windows": cur["windows"],
            }
            for tag, key in [("gamescope", "io_gamescope"), ("mangoapp", "io_mangoapp"), ("valheim", "io_valheim")]:
                c = cur[key] or {}
                p = prev[key] or {}
                for m in ("syscr", "syscw", "rchar", "wchar"):
                    s[f"{tag}_{m}_per_s"] = per_s(c.get(m), p.get(m), dt)
            for tag, key in [("gamescope", "ctx_gamescope"), ("mangoapp", "ctx_mangoapp"), ("valheim", "ctx_valheim")]:
                c = cur[key] or {}
                p = prev[key] or {}
                for m in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"):
                    s[f"{tag}_{m}_per_s"] = per_s(c.get(m), p.get(m), dt)
            samples.append(s)
            prev = cur
        dump_end = make_dump(True)
        return_obj = {
            "case": case, "spec": cspec, "window": window, "ignore": ignore,
            "started_at": start_wall, "ended_at": time.time(),
            "pids": pids, "config_path": config_path, "stats_path": stats_path, "log_path": log_path,
            "baseline_config": baseline,
            "applied_config": config_applied if config_applied is not None else content,
            "config_at_end": read_text(config_path),
            "atoms_before": atoms_before, "atoms_touched": atoms_touched,
            "atoms_after": {a: xprop_get(a) for a in atoms_touched},
            "dumps_start": dump_start, "dumps_end": dump_end,
            "samples": samples,
        }
        print(json.dumps(return_obj))
    finally:
        if sigstopped and ma:
            try:
                os.kill(ma, signal.SIGCONT)
            except Exception:
                pass
        for a, v in atoms_before.items():
            if v is not None:
                xprop_set(a, v)
        if config_path:
            try:
                with open(config_path, "w") as f:
                    f.write(baseline)
            except Exception:
                pass
        try:
            for d in xdpy:
                d.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
'''
REMOTE_FINAL = REMOTE_COMMON + r'''
def main():
    env = resolve_env()
    out = {"ts": time.time(), "pids": env["pids"],
           "config_path": env["config_path"],
           "config_at_end": read_text(env["config_path"]) if env["config_path"] else None,
           "atoms_selected": {a: xprop_get(a) for a in SELECTED_ATOMS},
           "last_run_path": env["log_path"]}
    try:
        out["dmesg"] = subprocess.run(["sudo", "-n", "dmesg"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        out["dmesg"] = None
    try:
        out["journal_user_boot"] = subprocess.run(["journalctl", "--user", "-b", "--no-pager"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        out["journal_user_boot"] = None
    out["snapshot"] = snapshot_debugfs(include_crtc_state=True)
    if env["data_dir"]:
        logs = os.path.join(env["data_dir"], "logs")
        out["machlator_logs_listing"] = []
        try:
            for fn in sorted(os.listdir(logs)):
                p = os.path.join(logs, fn)
                try:
                    st = os.stat(p)
                    out["machlator_logs_listing"].append({"name": fn, "size": st.st_size, "mtime": st.st_mtime})
                except Exception:
                    pass
        except Exception:
            pass
        out["newest_log"] = None
        out["newest_unity_log"] = None
        try:
            ts_logs = sorted(glob.glob(os.path.join(logs, "machlator_2*.log")))
            ts_logs = [p for p in ts_logs if not p.endswith("_unity.log")]
            if ts_logs:
                newest = max(ts_logs, key=os.path.getmtime)
                out["newest_log"] = newest
                un = newest[:-4] + "_unity.log"
                if os.path.exists(un):
                    out["newest_unity_log"] = un
        except Exception:
            pass
    print(json.dumps(out))


if __name__ == "__main__":
    main()
'''

CASES = [
    # Regime A — uncapped (GAMESCOPE_FPS_LIMIT=0, GPU saturated, 120 Hz panel)
    ("A0-off", {"mode": "off", "fps_limit": 0}, 60, 10),
    ("A4-p4", {"mode": "preset", "preset": 4, "fps_limit": 0}, 60, 10),
    ("A4-p4-b", {"mode": "preset", "preset": 4, "fps_limit": 0}, 60, 10),
    ("A0-off-b", {"mode": "off", "fps_limit": 0}, 60, 10),
    ("A1-p1", {"mode": "preset", "preset": 1, "fps_limit": 0}, 45, 5),
    ("A2-p2", {"mode": "preset", "preset": 2, "fps_limit": 0}, 45, 5),
    ("A3-p3", {"mode": "preset", "preset": 3, "fps_limit": 0}, 45, 5),
    ("A5-sigstop", {"mode": "off", "fps_limit": 0, "sigstop": True, "sigstop_after_settle": True}, 45, 5),
    ("A6-forcecomp", {"mode": "off", "fps_limit": 0, "composite_force": 1}, 50, 10),
    ("A6b-forcecomp-p4", {"mode": "preset", "preset": 4, "fps_limit": 0, "composite_force": 1}, 50, 10),
    ("A0-off-hdr0", {"mode": "off", "fps_limit": 0, "display_hdr_enabled": 0}, 45, 5),
    ("A4-p4-hdr0", {"mode": "preset", "preset": 4, "fps_limit": 0, "display_hdr_enabled": 0}, 45, 5),
    # Regime B — capped 60 FPS (normal Steam QAM setting)
    ("B0-off", {"mode": "off", "fps_limit": 60}, 50, 10),
    ("B4-p4", {"mode": "preset", "preset": 4, "fps_limit": 60}, 50, 10),
    ("B4-p4-b", {"mode": "preset", "preset": 4, "fps_limit": 60}, 50, 10),
    ("B0-off-b", {"mode": "off", "fps_limit": 60}, 50, 10),
]


def run_remote(host, script, payload, timeout, verbose=False):
    cmd = ["ssh", "-o", "ConnectTimeout=10", host, "python3 - " + shlex.quote(json.dumps(payload))]
    r = subprocess.run(cmd, input=script, text=True, capture_output=True, timeout=timeout)
    if verbose and r.stderr.strip():
        print(f"[remote stderr]\n{r.stderr[-2000:]}", file=sys.stderr)
    if r.returncode != 0:
        raise RuntimeError(f"remote failed rc={r.returncode}\nSTDERR:\n{r.stderr[-3000:]}\nSTDOUT head:\n{r.stdout[:500]}")
    try:
        return json.loads(r.stdout)
    except Exception as e:
        raise RuntimeError(f"remote output not JSON: {e}\nSTDOUT head:\n{r.stdout[:1000]}\nSTDERR:\n{r.stderr[-2000:]}")


def ssh_capture(host, cmdargs, timeout=60):
    cmd = ["ssh", "-o", "ConnectTimeout=10", host, " ".join(shlex.quote(a) for a in cmdargs)]
    r = subprocess.run(cmd, capture_output=True, timeout=timeout)
    return r.stdout if r.returncode == 0 else None


def stat_block(vals):
    vals = [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not vals:
        return None
    return {
        "n": len(vals),
        "mean": sum(vals) / len(vals),
        "min": min(vals),
        "max": max(vals),
        "std": statistics.pstdev(vals) if len(vals) > 1 else 0.0,
    }


def csv_value(v):
    if isinstance(v, (dict, list)):
        return json.dumps(v, separators=(",", ":"))
    return v


def write_samples_csv(path, samples):
    keys = []
    seen = set()
    for s in samples:
        for k in s:
            if k not in seen:
                seen.add(k)
                keys.append(k)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(keys)
        for s in samples:
            w.writerow([csv_value(s.get(k)) for k in keys])
def summarize_case(raw, ignore):
    samples = raw.get("samples", [])
    steady = [s for s in samples if s.get("t", 0) > ignore]
    out = {
        "case": raw.get("case"), "spec": raw.get("spec"), "window": raw.get("window"),
        "ignore": ignore, "n_total": len(samples), "n_steady": len(steady),
        "started_at": raw.get("started_at"), "ended_at": raw.get("ended_at"),
        "atoms_before": raw.get("atoms_before"), "atoms_after": raw.get("atoms_after"),
        "applied_config": raw.get("applied_config"), "config_at_end": raw.get("config_at_end"),
    }
    cols = {}
    for s in steady:
        for k, v in s.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cols.setdefault(k, []).append(v)
    out["columns"] = {k: stat_block(v) for k, v in cols.items()}
    mf = [(s.get("wall"), s.get("mach_frame")) for s in steady if s.get("mach_frame") is not None]
    if len(mf) >= 2 and mf[-1][0] > mf[0][0] and mf[-1][1] > mf[0][1]:
        out["mach_fps_exact"] = (mf[-1][1] - mf[0][1]) / (mf[-1][0] - mf[0][0])
    fl = [(s.get("wall"), s.get("flips_total")) for s in steady if s.get("flips_total") is not None]
    if len(fl) >= 2 and fl[-1][0] > fl[0][0]:
        out["flips_per_s_exact"] = (fl[-1][1] - fl[0][1]) / (fl[-1][0] - fl[0][0])
    foc = {}
    for s in steady:
        f = s.get("stats_focus")
        if f is not None:
            foc[str(f)] = foc.get(str(f), 0) + 1
    out["stats_focus_counts"] = foc
    try:
        ds = raw["dumps_start"]
        de = raw["dumps_end"]
        dt = de["ts"] - ds["ts"]
        if dt > 0:
            def map_threads(procs):
                m = {}
                for proc, lst in (procs or {}).items():
                    for t in lst or []:
                        m[(proc, t["tid"])] = t
                return m
            m0 = map_threads(ds.get("threads"))
            m1 = map_threads(de.get("threads"))
            rows = []
            for key, t1 in m1.items():
                t0 = m0.get(key)
                if not t0:
                    continue
                d = t1.get("cpu_ms", 0) - t0.get("cpu_ms", 0)
                rows.append({
                    "proc": key[0], "tid": key[1], "comm": t1.get("comm"),
                    "cpu_ms_s": d / dt, "policy": t1.get("policy"),
                    "rt_priority": t1.get("rt_priority"), "nice": t1.get("nice"),
                })
            rows.sort(key=lambda r: r["cpu_ms_s"], reverse=True)
            out["threads_top"] = rows[:60]
            out["threads_dt_s"] = dt
    except Exception as e:
        out["threads_error"] = str(e)
    try:
        out["dumps_end_planes"] = raw["dumps_end"].get("planes")
        out["dumps_end_crtc0"] = raw["dumps_end"].get("crtc0_state_parsed")
        out["dumps_end_colorops"] = raw["dumps_end"].get("colorops")
    except Exception:
        pass
    fps = out.get("mach_fps_exact")
    if fps:
        derived = {}
        for k in ("valheim_gpu_ms_s", "gamescope_gpu_ms_s", "mangoapp_gpu_ms_s"):
            if out["columns"].get(k):
                derived[k + "_per_frame"] = out["columns"][k]["mean"] / fps
        out["derived"] = derived
    return out


def write_case_artifacts(out_dir, index, name, raw, summary):
    d = os.path.join(out_dir, "cases", f"{index:02d}-{name}")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "raw.json"), "w") as f:
        json.dump(raw, f)
    with open(os.path.join(d, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    write_samples_csv(os.path.join(d, "samples.csv"), raw.get("samples", []))
    for k in ("dumps_start", "dumps_end"):
        with open(os.path.join(d, k + ".json"), "w") as f:
            json.dump(raw.get(k), f, indent=1)
    return d


HEAVY_CTX_KEYS = [
    "journal_user_boot", "dmesg", "xprop_root", "xrandr_0", "xrandr_1", "xdpyinfo_0",
    "vulkaninfo_summary", "glxinfo_b", "machlator_last_run_head", "machlator_tool", "snapshot",
]


def write_context(out_dir, ctx):
    d = os.path.join(out_dir, "context")
    os.makedirs(d, exist_ok=True)
    slim = {k: v for k, v in ctx.items() if k not in HEAVY_CTX_KEYS}
    with open(os.path.join(d, "context.json"), "w") as f:
        json.dump(slim, f, indent=2)
    for k, fn in [
        ("journal_user_boot", "journal_user_boot.txt"),
        ("dmesg", "dmesg_start.txt"),
        ("xprop_root", "xprop_root.txt"),
        ("xrandr_0", "xrandr_0.txt"),
        ("xrandr_1", "xrandr_1.txt"),
        ("xdpyinfo_0", "xdpyinfo_0.txt"),
        ("vulkaninfo_summary", "vulkaninfo_summary.txt"),
        ("glxinfo_b", "glxinfo_b.txt"),
        ("machlator_last_run_head", "machlator_last_run_head.txt"),
        ("machlator_tool", "machlator_tool.sh"),
    ]:
        if ctx.get(k) is not None:
            with open(os.path.join(d, fn), "w") as f:
                f.write(str(ctx[k]))
    if ctx.get("snapshot"):
        with open(os.path.join(d, "snapshot_start.json"), "w") as f:
            json.dump(ctx["snapshot"], f, indent=1)


def _fmt(v, nd=2):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)
REMOTE_RESTORE = REMOTE_COMMON + r'''
def main():
    spec = json.loads(sys.argv[1])
    env = resolve_env()
    if env["config_path"] is not None and spec.get("baseline_config") is not None:
        try:
            with open(env["config_path"], "w") as f:
                f.write(spec["baseline_config"])
        except Exception:
            pass
    for atom, val in (spec.get("atoms") or {}).items():
        if val is not None:
            xprop_set(atom, val)
    print(json.dumps({"config_at_end": read_text(env["config_path"]) if env["config_path"] else None,
                      "atoms": {a: xprop_get(a) for a in (spec.get("atoms") or {})}}))


if __name__ == "__main__":
    main()
'''


def build_readme(out_dir, meta, ctx, summaries):
    lines = []
    lines.append("# Odin 3 Stage 3 raw data — Valheim (Machlator) composition-pipeline audit")
    lines.append("")
    lines.append(f"- Collected: {meta['generated']} from `{meta['host']}`")
    lines.append("- Purpose: raw evidence for `doc/plans/mangohud-overhead.md` Stage 3 (H1–H9)")
    lines.append(f"- Valheim appid 892970 buildid {ctx.get('appmanifest_buildid')} · machlator-dev {str(ctx.get('machlator_dev_version') or '').strip()}")
    osrel = (ctx.get("os_release") or "").splitlines()
    lines.append(f"- OS: {osrel[0] if osrel else '?'} · kernel `{ctx.get('uname')}`")
    lines.append("")
    lines.append("## Baseline state")
    lines.append("")
    lines.append("MangoHud `MANGOHUD_CONFIGFILE` baseline:")
    lines.append("```")
    lines.append(str(ctx.get("mango_config") or "").rstrip())
    lines.append("```")
    lines.append("")
    lines.append("Selected root atoms at start (`context/context.json` has all):")
    lines.append("```json")
    lines.append(json.dumps(ctx.get("atoms_selected"), indent=1, sort_keys=True))
    lines.append("```")
    lines.append("")
    lines.append("## Cases (steady window = samples with `t > ignore`)")
    lines.append("")
    lines.append("| # | Case | Spec | Win/Ign | Mach FPS (log) | Flips/s (exact) | Valheim GPU ms/s | gamescope GPU ms/s | mangoapp GPU ms/s | Valheim CPU ms/s | mangoapp CPU ms/s | DPU clk MHz | bw_ctl kB/s | Planes (end) |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for i, s in enumerate(summaries, 1):
        cols = s.get("columns", {})
        def m(k):
            v = cols.get(k)
            return v["mean"] if v else None
        planes = s.get("dumps_end_planes")
        pcompact = "; ".join(
            f"{p['name']}:{p['fmt']} {p['size']} {p['mod']} rot{p['rot']} st{p['stage']} {p['sspp']} pos{p['crtc_pos']} by={p.get('allocated_by')}"
            for p in (planes or []))
        crtc = s.get("dumps_end_crtc0") or {}
        lines.append("| {} | `{}` | `{}` | {} / {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            i, s.get("case"), json.dumps(s.get("spec"), separators=(",", ":")), s.get("window"), s.get("ignore"),
            _fmt(s.get("mach_fps_log") or s.get("mach_fps_exact")), _fmt(s.get("flips_per_s_exact")),
            _fmt(m("valheim_gpu_ms_s"), 1), _fmt(m("gamescope_gpu_ms_s"), 2), _fmt(m("mangoapp_gpu_ms_s"), 2),
            _fmt(m("valheim_cpu_ms_s"), 0), _fmt(m("mangoapp_cpu_ms_s"), 1),
            _fmt(m("core_clk_rate_mhz"), 0), str(crtc.get("bw_ctl_kb_s")), pcompact))
    lines.append("")
    lines.append("## Directory layout")
    lines.append("")
    lines.append("- `context/context.json` — device/OS/kernel, pids, per-proc entries (cmdline, filtered environ, status/caps, io, libraries, fds, threads), caps, atoms, /etc/armada, devfreq, thermal, power, DRM clients.")
    lines.append("- `context/snapshot_start.json`, `context/snapshot_end.json` — full debugfs snapshot: `dri_state` (planes, colorops, crtcs), `dri_framebuffer`, `dri_clients`, `dri_crtc0_status`, `dri_crtc0_state` (end only), `interconnect`, `raw.debug_*` (`core_irq`, `lutdma`, `hw_log_mask`, `core_perf/*`, `sspp/1..14/*`).")
    lines.append("- `context/journal_user_boot.txt`, `journal_after.txt`, `dmesg_start.txt`, `dmesg_after.txt`.")
    lines.append("- `context/xprop_root.txt`, `xrandr_0.txt`, `xrandr_1.txt`, `xdpyinfo_0.txt`, `vulkaninfo_summary.txt`, `glxinfo_b.txt`.")
    lines.append("- `context/machlator_last-run.txt`, `machlator_run.log`, `machlator_run_unity.log`, `machlator_last_run_head.txt`, `machlator_tool.sh` (Valheim run logs; `Present frame` lines give exact FPS, `Frame pacing`/`Present 10.0s`/`CVDisplayLink 10.0s`/`GPU gaps` give Machlator's own diagnostics).")
    lines.append("- `cases/NN-<name>/samples.csv` — 1 Hz samples: stats.pipe fps/focus; Machlator `Present frame` frame/fps; DRM `total_framecount`/`flips_per_s`/`vblank_mode_fps`; DPU `core_clk_rate`, `irq_counts`/`irq_per_s`; interconnect `ic_*`; GPU freq; cpufreq; temps; battery; parsed active planes (`planes`, `planes_raw`); DRM fdinfo GPU ms/s & Mcyc/s per process (valheim, gamescope, mangoapp, steamwebhelper, xwayland, steam); CPU ms/s per process; io syscall/s (`*_syscr_per_s`, `*_syscw_per_s`, `rchar/wchar`); context-switch/s; X11 windows (`windows`).")
    lines.append("- `cases/NN-<name>/raw.json` — full remote return (meta, samples, dumps_start/end).")
    lines.append("- `cases/NN-<name>/summary.json` — per-column statistics over the steady window, `mach_fps_exact` (from Machlator frame counter), `flips_per_s_exact`, per-thread CPU deltas (`threads_top`), end planes/colorops/crtc0, derived GPU ms/frame at exact FPS.")
    lines.append("- `cases/NN-<name>/dumps_start.json`, `dumps_end.json` — raw per-case debugfs dumps + xprop root + atoms + top-level X11 windows + all threads (with scheduler policy/nice/rt_priority) + status/io + per-process DRM clients + GPU trans_stat + thermal + power.")
    lines.append("- `results.json` — meta + all case summaries.")
    lines.append("")
    lines.append("## Notes & caveats")
    lines.append("")
    lines.append("- Panel/output mode was fixed at **1080×1920 @ 120 Hz** for all cases; the panel 60 Hz mode was not toggled (Regime B instead caps the game with `GAMESCOPE_FPS_LIMIT=60`).")
    lines.append("- Regime A cases use `GAMESCOPE_FPS_LIMIT=0` (uncapped, GPU saturated at 1100 MHz); Regime B uses `GAMESCOPE_FPS_LIMIT=60` (normal Steam QAM setting).")
    lines.append("- `A6-forcecomp` / `A6b-forcecomp-p4` set `GAMESCOPE_COMPOSITE_FORCE=1` (forced full GPU composition, single plane).")
    lines.append("- `A0-off-hdr0` / `A4-p4-hdr0` toggle `GAMESCOPE_DISPLAY_HDR_ENABLED=0` (xprop) and restore it after the case; compare `colorops`/plane formats in their dumps against `A0-off`/`A4-p4`.")
    lines.append("- `A5-sigstop` hides the overlay then SIGSTOPs `mangoapp` (SIGCONT restored in the case's finally block).")
    lines.append("- Overlay state is toggled by rewriting `$MANGOHUD_CONFIGFILE` (`control=mangohud` + `no_display` or `preset=N`); the original baseline is restored after every case and again at the end.")
    lines.append("- `/sys/kernel/debug/dri/1/crtc-0/state` is read once per case (end dump) because each read logs a `dpu_crtc_get_intf_mode` kernel WARN; 1 Hz polling uses `crtc-0/status`, `state`, `interconnect_summary`, `core_perf/core_clk_rate` and `debug/core_irq`.")
    lines.append("- `samples.csv` is 1 Hz; detailed plane/colorops/framebuffer/debugfs snapshots are per case start/end (`dumps_*.json`), not per second. `planes_raw` in each sample contains the per-second parsed active planes from `dri/1/state`.")
    lines.append("- **FPS fields:** `mach_fps_log` (summary) is computed from the timestamped `Present frame #N` lines in `context/machlator_run.log` over the steady window (accurate, ±0.05%). `mach_fps_exact` (summary) comes from 1 Hz samples of the 120-frame-granular `Present frame` log counter and is quantized/noisy; prefer `mach_fps_log` or recompute from the log (timestamps are local PST = UTC−8). `stats_fps` is gamescope's present/commit rate (it over-reports when `mangoapp` is live).")
    lines.append("- **Regime B caveat:** setting root atom `GAMESCOPE_FPS_LIMIT=60` did **not** cap Valheim in this run — B cases ran at ~75–79 FPS (log FPS 75.6–78.8, flips/s 78.7–91.5), matching Regime A's uncapped numbers; the atom value was confirmed 60 in each B case's `atoms_before`/`atoms_after` and `dumps_*.atoms`. Treat the B cases as repeats/controls under the time drift below, not as capped-60 data.")
    lines.append("- **Time drift:** `off` cases went from 75.1/76.0 FPS (A0-off) to 78.3–78.8 FPS later (A0-off-hdr0, B0-off, B0-off-b) over the 14-minute run (scene/thermal drift, GPU always 100% at 1100 MHz). Compare with the interleaved ABBA order and per-case `dumps_end.thermal`.")
    lines.append("- Environment strings were filtered by an allowlist that drops Steam identity/token/password keys; paths are device-local (artifacts are git-ignored).")
    lines.append("- Valheim was sitting in a complex static scene (requested from the human); no keyboard/mouse input or camera motion was applied during the run.")
    lines.append("")
    lines.append("## Suggested Stage 3 hypothesis map (H1–H9)")
    lines.append("")
    lines.append("- **H1/H2** (`mangoapp` buffer/modifier & partial-overlay plane): `dumps_end_planes`, `dumps_end.dri_framebuffer` / `.framebuffers`, `context/procs.mangoapp.maps_libs`/`fds`, `summary.dumps_end_crtc0` (`bw_ctl_kb_s`), `interconnect_parsed` — compare `A0-off` vs `A1-p1`/`A2-p2`/`A3-p3`/`A4-p4`.")
    lines.append("- **H3** (GPU ring contention / priorities): `context.getcap`, per-thread `policy/rt_priority/nice` in `dumps_*.threads`, `context/env_gamescope`, `context/journal_user_boot.txt` (`CAP_SYS_NICE`), `flips_per_s` vs `mach_fps_exact`, `gamescope_gpu_ms_s`/`mangoapp_gpu_ms_s`.")
    lines.append("- **H4/H5** (`mangoapp` redraw rate & polling): `mangoapp_gpu_ms_s`/`mangoapp_gpu_mcyc_s`, `summary.threads_top` (mangoapp threads), `mangoapp_syscr_per_s`/`syscw_per_s`, `mangoapp_voluntary_ctxt_switches_per_s`, `context/procs.mangoapp.fds`/`maps_libs`, journal `[MANGOHUD]` lines.")
    lines.append("- **H6** (120 Hz/async flips): `flips_per_s` / `flips_per_s_exact`, `stats_fps`, `mach_fps_exact`, `irq_per_s`, `context/env_gamescope` (`GAMESCOPE_DISABLE_ASYNC_FLIPS`), `context/journal_user_boot.txt` (`Immediate flips disabled`).")
    lines.append("- **H7** (HDR/color pipelines): `dumps_*_hdr0.colorops` vs `dumps_*` and `dumps_end_planes[].cp`; `context/atoms_selected` HDR atoms; `context/env_gamescope` HDR/sampleable vars.")
    lines.append("- **H8** (composite shader / UBWC / layout): `A6-forcecomp`/`A6b-forcecomp-p4` `gamescope_gpu_ms_s`, `dumps_end.framebuffers` (gamescope output modifier), `raw.dri_framebuffer`, `raw.debug_lutdma`, `debug_sspp_*`.")
    lines.append("- **H9** (Machlator/Valheim WSI): `context/machlator_run.log` (`Swapchain created`, `the game is told 120 Hz`, `Present 10.0s`, `Frame pacing 10.0s`, `CVDisplayLink 10.0s`, `GPU gaps 10.0s`), `dumps_end_planes` (Valheim plane format/modifier/rotation), `context/procs.valheim.maps_libs`.")
    lines.append("")
    with open(os.path.join(out_dir, "README.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
def main():
    ap = argparse.ArgumentParser(description="Stage 3 Odin 3 composition-pipeline raw-data collector")
    ap.add_argument("--host", default="armada@odin3")
    ap.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "artifacts", "mangohud-overhead", "stage3-valheim"))
    ap.add_argument("--context-only", action="store_true")
    ap.add_argument("--only", default=None, help="comma-separated substrings of case names")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if not args.context_only:
        r = subprocess.run(["ssh", "-o", "ConnectTimeout=10", args.host, "pgrep -x MainValheimThre"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("Valheim (MainValheimThre) is not running on the target — start Valheim, move to a complex scene, then retry.")

    out = os.path.abspath(args.out)
    if os.path.exists(out):
        if args.force:
            shutil.rmtree(out)
        elif os.listdir(out):
            sys.exit(f"{out} already exists and is not empty (use --force to overwrite)")
    os.makedirs(out, exist_ok=True)

    print(f"collecting context from {args.host} ...", flush=True)
    ctx = run_remote(args.host, REMOTE_CONTEXT, {}, timeout=150, verbose=args.verbose)
    write_context(out, ctx)
    osrel = (ctx.get("os_release") or "").splitlines()
    print(f"  device: {ctx.get('hostname')} {osrel[0] if osrel else '?'} buildid={ctx.get('appmanifest_buildid')} "
          f"valheim_pid={ctx.get('pids', {}).get('valheim')} machlator={str(ctx.get('machlator_dev_version') or '').strip()!r}", flush=True)
    if args.context_only:
        print("context written to", out)
        return
    if not ctx.get("pids", {}).get("valheim"):
        sys.exit("Valheim was not found in context — start it, move to a complex scene, then retry.")

    baseline = ctx.get("mango_config") or ""
    atoms_baseline = {k: ctx.get("atoms_selected", {}).get(k) for k in
                      ("GAMESCOPE_FPS_LIMIT", "GAMESCOPE_COMPOSITE_FORCE", "GAMESCOPE_DISPLAY_HDR_ENABLED")}
    selected = CASES
    if args.only:
        toks = [t.strip() for t in args.only.split(",") if t.strip()]
        names = {c[0] for c in CASES}
        selected = [
            c for c in CASES
            if any((c[0] == t) if t in names else (t in c[0]) for t in toks)
        ]
    print(f"running {len(selected)} cases (~{sum(c[2] for c in selected)}s sampling + ~2s settle/dump each) ...", flush=True)
    summaries = []
    t_all = time.time()
    for idx, (name, spec, window, ignore) in enumerate(selected, 1):
        print(f"[{idx}/{len(selected)}] {name} {json.dumps(spec, separators=(',', ':'))} window={window}s ignore={ignore}s", flush=True)
        payload = {"case": name, "spec": spec, "window": window, "ignore": ignore, "baseline_config": baseline}
        t0 = time.time()
        raw = run_remote(args.host, REMOTE_CASE, payload, timeout=window + 180, verbose=args.verbose)
        summary = summarize_case(raw, ignore)
        write_case_artifacts(out, idx, name, raw, summary)
        summaries.append(summary)
        cols = summary.get("columns", {})
        def cm(k):
            v = cols.get(k)
            return v["mean"] if v else None
        print("    done in %.1fs: mach_fps=%s flips/s=%s valheim=%s ms/s gamescope=%s ms/s mangoapp=%s ms/s" % (
            time.time() - t0, _fmt(summary.get("mach_fps_exact")), _fmt(summary.get("flips_per_s_exact")),
            _fmt(cm("valheim_gpu_ms_s"), 1), _fmt(cm("gamescope_gpu_ms_s"), 2), _fmt(cm("mangoapp_gpu_ms_s"), 2)), flush=True)

    print("restoring baseline config/atoms and collecting final context + Machlator logs ...", flush=True)
    try:
        restored = run_remote(args.host, REMOTE_RESTORE, {"baseline_config": baseline, "atoms": atoms_baseline},
                              timeout=60, verbose=args.verbose)
    except Exception as e:
        print("WARN: restore failed:", e, file=sys.stderr)
        restored = None
    fin = run_remote(args.host, REMOTE_FINAL, {}, timeout=150, verbose=args.verbose)
    for key, fn in (("journal_user_boot", "journal_after.txt"), ("dmesg", "dmesg_after.txt")):
        if fin.get(key) is not None:
            with open(os.path.join(out, "context", fn), "w") as f:
                f.write(fin[key])
    if fin.get("snapshot"):
        with open(os.path.join(out, "context", "snapshot_end.json"), "w") as f:
            json.dump(fin["snapshot"], f, indent=1)
    copies = [(fin.get("last_run_path") or ctx.get("log_path"), "machlator_last-run.txt", 120),
              (fin.get("newest_log"), "machlator_run.log", 240),
              (fin.get("newest_unity_log"), "machlator_run_unity.log", 120)]
    for src, fn, tmo in copies:
        if src:
            data = ssh_capture(args.host, ["cat", src], timeout=tmo)
            if data:
                with open(os.path.join(out, "context", fn), "wb") as f:
                    f.write(data)
                print(f"  copied {fn} ({len(data)} bytes)", flush=True)

    meta = {
        "generated": datetime.now(timezone.utc).isoformat(),
        "host": args.host,
        "duration_s": round(time.time() - t_all, 1),
        "panel_refresh_mode": "1080x1920@120Hz (fixed)",
    }
    with open(os.path.join(out, "results.json"), "w") as f:
        json.dump({
            "meta": meta,
            "context_at_start": {k: ctx.get(k) for k in ("hostname", "uname", "os_release", "appmanifest_buildid",
                                                         "machlator_dev_version", "atoms_selected", "mango_config", "pids")},
            "final_atoms": fin.get("atoms_selected"),
            "final_config": fin.get("config_at_end"),
            "restored": restored,
            "cases": summaries,
        }, f, indent=1)
    build_readme(out, meta, ctx, summaries)
    print(f"done: {out}", flush=True)


if __name__ == "__main__":
    main()
