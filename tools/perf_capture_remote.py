#!/usr/bin/env python3
"""Device-side helper for tools/perf_capture.py.

Runs on the target (Armada OS / Odin 3 or another Linux handheld) and does the
actual sampling, context collection and deep snapshots. Standard library only;
the host copies this file to the target at session start.

Modes:
  resolve  --app QUERY            find a Steam app in the installed libraries
  launch   --appid ID             start a Steam app through the running Steam
  context  --session-dir DIR      write DIR/context.json
  logs     --session-dir DIR [--out DIR/logs]
  logger   --session-dir DIR      continuous 1 Hz sampler until DIR/stop
  snapshot --session-dir DIR --snapshot-id ID --seconds N [--label L]
           [--wait-button BTN] [--wait-timeout SEC]
  status   --session-dir DIR      summary of logger / game / snapshots (JSON)

All time-series files are NDJSON; dumps are JSON with raw debugfs text plus
parsed summaries. The tool never modifies the game depot or the OS.
"""
import argparse
import ctypes
import glob
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time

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

ENV_ALLOW_PREFIXES = (
    "GAMESCOPE_", "STEAM_GAMESCOPE_", "STEAM_MANGOAPP_", "STEAM_DISPLAY_", "STEAM_",
    "MESA_", "TU_", "VK_", "AMD_VK_", "ENABLE_", "__GL", "MANGOHUD", "MACHLATOR_", "MLR_",
    "FEX_", "WINEDEBUG", "WINE", "PROTON", "DXVK_", "VKD3D_", "RADV_", "vblank_mode",
    "XDG_", "WAYLAND_", "DISPLAY", "LD_PRELOAD", "LD_LIBRARY_PATH", "mesa_",
    "SDL_", "SteamAppId", "SteamGameId", "SteamClientLaunch", "SteamOverlayGameId",
    "SteamOS", "SteamEnv", "SteamDeck", "SteamTenfoot", "SteamGamepadUI",
    "SteamVirtualGamepadInfo", "SteamGenericControllers", "CURSOR_FILE",
    "STEAM_COMPAT_DATA_PATH", "STEAM_COMPAT_TOOL_PATHS", "STEAM_COMPAT_CLIENT_INSTALL_PATH",
    "STEAM_COMPAT_MOUNTS", "PRESSURE_VESSEL_",
)
ENV_DROP_TOKENS = ("SteamUser", "SteamAppUser", "SteamID", "SteamId", "SteamLogin",
                   "TOKEN", "PASS", "SECRET", "PASSWORD")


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


def run_cmd(cmd, timeout=5, env=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        return {"rc": r.returncode, "stdout": r.stdout or "", "stderr": r.stderr or ""}
    except Exception as e:
        return {"rc": -1, "stdout": "", "stderr": str(e)}


def read_cmdline(pid):
    raw = read_text(f"/proc/{pid}/cmdline") or ""
    return [x for x in raw.split("\0") if x]


def read_environ(pid):
    env = {}
    raw = read_text(f"/proc/{pid}/environ") or ""
    for item in raw.split("\0"):
        if "=" in item:
            k, v = item.split("=", 1)
            env[k] = v
    return env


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


def find_pids_any(*names):
    out = set()
    for n in names:
        out.update(find_pids(n))
    return sorted(out)


def filter_env(env):
    out = {}
    for k, v in sorted(env.items()):
        if any(tok in k for tok in ENV_DROP_TOKENS):
            continue
        if k.startswith(ENV_ALLOW_PREFIXES) or k in ("DISPLAY", "WAYLAND_DISPLAY",
                                                     "LD_PRELOAD", "LD_LIBRARY_PATH"):
            out[k] = v
    return out


def read_cpu_ms(pid):
    try:
        s = read_text(f"/proc/{pid}/stat") or ""
        rp = s.rfind(")")
        rest = s[rp + 2:].split()
        return (int(rest[11]) + int(rest[12])) * 1000.0 / os.sysconf("SC_CLK_TCK")
    except Exception:
        return None


def read_rss_kb(pid):
    try:
        s = read_text(f"/proc/{pid}/stat") or ""
        rp = s.rfind(")")
        rest = s[rp + 2:].split()
        return int(rest[21]) * (os.sysconf("SC_PAGE_SIZE") // 1024)
    except Exception:
        return None


def read_io(pid):
    txt = read_text(f"/proc/{pid}/io") if pid else None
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
    txt = read_text(f"/proc/{pid}/status") if pid else None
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
    st = read_proc_status_selected(pid) or {}
    out = {}
    for k in ("voluntary_ctxt_switches", "nonvoluntary_ctxt_switches", "Threads"):
        if k in st:
            try:
                out[k] = int(st[k])
            except Exception:
                out[k] = st[k]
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
            rest = s[rp + 2:].split()
            out.append({
                "tid": int(t), "comm": comm,
                "cpu_ms": (int(rest[11]) + int(rest[12])) * 1000.0 / hz,
                "utime_ms": int(rest[11]) * 1000.0 / hz,
                "stime_ms": int(rest[12]) * 1000.0 / hz,
                "policy": int(rest[38]), "rt_priority": int(rest[37]), "nice": int(rest[16]),
                "last_cpu": int(rest[36]),
                "wchan": (read_text(base + "/wchan") or "").strip(),
            })
        except Exception:
            pass
    out.sort(key=lambda x: x["tid"])
    return out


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
            "client_id": int(cid.group(1)),
            "engine_gpu_ns": g(r"drm-engine-gpu:\s*(\d+) ns"),
            "cycles_gpu": g(r"drm-cycles-gpu:\s*(\d+)"),
            "maxfreq_hz": g(r"drm-maxfreq-gpu:\s*(\d+) Hz"),
            "resident_memory_kib": g(r"drm-resident-memory:\s*(\d+) KiB"),
            "total_memory_kib": g(r"drm-total-memory:\s*(\d+) KiB"),
            "shared_memory_kib": g(r"drm-shared-memory:\s*(\d+) KiB"),
        })
    out.sort(key=lambda x: x["client_id"])
    return out


def sum_drm_clients(clients):
    if not clients:
        return (None, None, None)
    eng = sum(c["engine_gpu_ns"] or 0 for c in clients)
    cyc = sum(c["cycles_gpu"] or 0 for c in clients)
    mem = sum(c["resident_memory_kib"] or 0 for c in clients)
    return (eng, cyc, mem)


def proc_maps_libs(pid):
    maps = read_text(f"/proc/{pid}/maps") if pid else None
    libs = []
    seen = set()
    for line in (maps or "").splitlines():
        parts = line.split(None, 5)
        if len(parts) == 6 and parts[5].startswith("/"):
            p = parts[5]
            if p not in seen:
                seen.add(p)
                libs.append(p)
    return libs


def strip_ansi(s):
    return re.sub(r"\x1b\[[0-9;]*m", "", s or "")


def find_drm_debug_dir():
    """Locate the debugfs DRM directory for the active display controller (msm on Odin 3)."""
    cands = []
    for d in sorted(glob.glob("/sys/kernel/debug/dri/*")):
        base = os.path.basename(d)
        if not base.isdigit() or not os.path.isdir(d):
            continue
        if os.path.exists(os.path.join(d, "state")) or glob.glob(os.path.join(d, "crtc-*")):
            cands.append(d)
    for d in cands:
        n = os.path.basename(d)
        try:
            target = os.path.realpath(f"/sys/class/drm/card{n}/device/driver")
        except Exception:
            target = ""
        if "msm" in target:
            return d
    for d in cands:
        if os.path.exists(os.path.join(d, "state")):
            return d
    return cands[0] if cands else "/sys/kernel/debug/dri/1"


def find_active_crtc(drm_dir, state_text=None):
    if state_text is None:
        r = run_cmd(["sudo", "-n", "cat", os.path.join(drm_dir, "state")], timeout=3)
        state_text = r["stdout"] if r["rc"] == 0 else ""
    for m in re.finditer(r"(?m)^crtc\[\d+\]: (\S+)\n(.*?)(?=^crtc\[|\Z)", state_text):
        name, body = m.group(1), m.group(2)
        if "enable=1" in body and "active=1" in body:
            return name
    for d in sorted(glob.glob(os.path.join(drm_dir, "crtc-*"))):
        return os.path.basename(d)
    return "crtc-0"


def find_gpu_devfreq():
    cands = sorted(glob.glob("/sys/class/devfreq/*"))
    for c in cands:
        if "gpu" in os.path.basename(c).lower() or "3d" in os.path.basename(c).lower():
            return c
    return cands[0] if cands else "/sys/class/devfreq/3d00000.gpu"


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


def parse_status(status):
    m = re.search(r"total_framecount:(\d+)", status or "")
    fps = re.search(r"vblank fps:(\d+)", status or "")
    mode = re.search(r"crtc:\d+ width:(\d+) height:(\d+)", status or "")
    return {
        "total_framecount": int(m.group(1)) if m else None,
        "vblank_mode_fps": int(fps.group(1)) if fps else None,
        "mode": f"{mode.group(1)}x{mode.group(2)}" if mode else None,
    }


def parse_planes(state, crtc="crtc-0"):
    planes = []
    if not state:
        return planes
    for b in re.split(r"(?m)^(?=plane\[\d+\]:)", state):
        m = re.match(r"plane\[(\d+)\]: (\S+)", b)
        if not m:
            continue
        crtc_m = re.search(r"^\tcrtc=(.+)$", b, re.M)
        if not crtc_m or crtc_m.group(1).strip() in ("(null)", "0"):
            continue
        if not crtc_m.group(1).strip().startswith(crtc):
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
        pm = re.match(r"(\d+)x(\d+)", sz)
        planes.append({
            "plane_id": int(m.group(1)), "name": m.group(2), "fb": int(fb_m.group(1)),
            "fmt": grab(r"format=(\S+)", "?"), "modifier_hex": mod, "mod": mod_s,
            "size": sz, "pixels": (int(pm.group(1)) * int(pm.group(2))) if pm else 0,
            "allocated_by": grab(r"allocated by = (.+)"),
            "crtc_pos": grab(r"^\tcrtc-pos=(\S+)"), "src_pos": grab(r"^\tsrc-pos=(\S+)"),
            "rot": int(grab(r"^\trotation=(\d+)")) if grab(r"^\trotation=(\d+)") else None,
            "zpos": int(grab(r"^\tnormalized-zpos=(\d+)")) if grab(r"^\tnormalized-zpos=(\d+)") else None,
            "stage": int(grab(r"^\tstage=(\d+)")) if grab(r"^\tstage=(\d+)") else None,
            "cp": int(grab(r"^\tcolor-pipeline=(\d+)")) if grab(r"^\tcolor-pipeline=(\d+)") else None,
            "sspp": grab(r"^\tsspp\[0\]=(\S+)"),
            "multirect_mode": grab(r"^\tmultirect_mode\[0\]=(.+)$"),
            "multirect_index": grab(r"^\tmultirect_index\[0\]=(.+)$"),
            "src0": grab(r"^\tsrc\[0\]=(.+)$"), "dst0": grab(r"^\tdst\[0\]=(.+)$"),
            "pitch0": int(grab(r"pitch\[0\]=\s*(\d+)")) if grab(r"pitch\[0\]=\s*(\d+)") else None,
            "color_encoding": grab(r"^\tcolor-encoding=(.+)$"),
            "color_range": grab(r"^\tcolor-range=(.+)$"),
        })
    planes.sort(key=lambda p: (p["stage"] if p["stage"] is not None else 99, p["name"]))
    return planes


def planes_compact(planes):
    return ";".join(
        f"{p['name']}:{p['fmt']},{p['size']},{p['mod']},rot{p['rot']},st{p['stage']},z{p['zpos']},"
        f"{p['sspp']},cp{p['cp']},pos{p['crtc_pos']},by={p.get('allocated_by')}"
        for p in planes
    )


def parse_colorops(state):
    ops = []
    if not state:
        return ops
    for b in re.split(r"(?m)^(?=colorop\[\d+\]:)", state):
        m = re.match(r"colorop\[(\d+)\]:", b)
        if not m:
            continue

        def grab(pat):
            mm = re.search(pat, b, re.M)
            return mm.group(1).strip() if mm else None
        ops.append({
            "id": int(m.group(1)), "type": grab(r"type=(.+)"),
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
    for b in re.split(r"(?m)^(?=framebuffer\[\d+\]:)", txt):
        m = re.match(r"framebuffer\[(\d+)\]:", b)
        if not m:
            continue

        def grab(pat):
            mm = re.search(pat, b, re.M)
            return mm.group(1) if mm else None
        fbs.append({
            "id": int(m.group(1)),
            "allocated_by": grab(r"^\tallocated by = (.+)$"),
            "refcount": grab(r"^\trefcount=(\d+)"),
            "fmt": grab(r"^\tformat=(\S+)"),
            "modifier": grab(r"^\tmodifier=(0x[0-9a-fA-F]+)"),
            "size": grab(r"^\t\tsize=(\d+x\d+)") or grab(r"^\tsize=(\d+x\d+)"),
            "pitch": grab(r"pitch\[0\]=\s*(\d+)"),
        })
    return fbs


def parse_interconnect(txt):
    res = {"llcc_avg": None, "llcc_peak": None, "disp_avg": None, "disp_peak": None,
           "gpu_avg": None, "gpu_peak": None}
    for line in (txt or "").splitlines():
        s = line.strip()
        if s.startswith("llcc_mc@"):
            nums = [int(x) for x in s.split() if x.isdigit()]
            if len(nums) >= 2:
                res["llcc_avg"], res["llcc_peak"] = nums[-2], nums[-1]
        elif s.startswith("ae00000.display-subsystem"):
            nums = [int(x) for x in s.split() if x.isdigit()]
            if len(nums) >= 3:
                res["disp_avg"] = (res["disp_avg"] or 0) + nums[-2]
                res["disp_peak"] = max(res["disp_peak"] or 0, nums[-1])
        elif s.startswith("3d00000.gpu"):
            nums = [int(x) for x in s.split() if x.isdigit()]
            if len(nums) >= 3:
                res["gpu_avg"] = (res["gpu_avg"] or 0) + nums[-2]
                res["gpu_peak"] = max(res["gpu_peak"] or 0, nums[-1])
    return res


def parse_trans_stat(devfreq):
    txt = read_text(f"{devfreq}/trans_stat") or ""
    out = {}
    for line in txt.splitlines():
        m = re.match(r"^\*?\s*(\d+):\s*(.*)$", line)
        if not m:
            continue
        nums = [x for x in m.group(2).split() if x.lstrip("-").isdigit()]
        if nums:
            out[int(m.group(1))] = int(nums[-1])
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
    base = None
    for p in sorted(glob.glob("/sys/class/power_supply/*")):
        if (read_text(p + "/type") or "").strip().lower() == "battery":
            base = p
            break
    if base is None:
        base = "/sys/class/power_supply/battery"

    def val(name):
        t = read_text(f"{base}/{name}")
        return t.strip() if t else None
    return {
        "base": base, "status": val("status"), "current_ua": val("current_now"),
        "voltage_uv": val("voltage_now"), "power_uw": val("power_now"),
        "capacity": val("capacity"),
    }


def read_cpufreq():
    out = []
    for d in sorted(glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq")):
        out.append(read_int(d))
    return out


class StatsPipe:
    """Read gamescope's stats.pipe FIFO without blocking."""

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


def parse_xprop_atoms(text):
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = re.sub(r"\([A-Za-z0-9_]+\)$", "", key.strip()).strip()
        out[key] = val.strip().strip('"')
    return out


def xprop_get_many(atoms, display=":0"):
    if not atoms:
        return {}
    try:
        r = subprocess.run(["xprop", "-display", display, "-root", "-notype"] + list(atoms),
                           capture_output=True, text=True, timeout=3)
        parsed = parse_xprop_atoms(r.stdout or "")
        return {a: parsed.get(a) for a in atoms}
    except Exception:
        return {a: None for a in atoms}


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
                    ("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int),
                    ("height", ctypes.c_int), ("border_width", ctypes.c_int), ("depth", ctypes.c_int),
                    ("visual", ctypes.c_void_p), ("root", ctypes.c_ulong), ("c_class", ctypes.c_int),
                    ("bit_gravity", ctypes.c_int), ("win_gravity", ctypes.c_int),
                    ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                    ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int),
                    ("colormap", ctypes.c_ulong), ("map_installed", ctypes.c_int),
                    ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long),
                    ("your_event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
                    ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p),
                ]
            self.A = A
            self.x11.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(A)]
            self.dpy = self.x11.XOpenDisplay(disp.encode())
        except Exception:
            self.dpy = None

    def windows(self, only_mapped=True):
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
                if only_mapped and (not geom or geom.get("map_state") != 2):
                    continue
                out.append({"display": self.display, "xid": int(w), "name": name, "geom": geom})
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


def find_x_displays():
    out = []
    for p in sorted(glob.glob("/tmp/.X11-unix/X*")):
        base = os.path.basename(p)[1:]
        if base.isdigit():
            out.append(":" + base)
    return out or [":0", ":1"]


def read_debugfs_all(env):
    drm = env["drm_dir"]
    crtc = env["crtc"]
    ic = "/sys/kernel/debug/interconnect/interconnect_summary"
    script = (
        f"cat {drm}/{crtc}/status; echo '@@@STATE@@@'; cat {drm}/state; "
        f"echo '@@@IC@@@'; cat {ic}; "
        f"echo '@@@CORE@@@'; cat {drm}/debug/core_perf/core_clk_rate; "
        f"echo '@@@IRQ@@@'; cat {drm}/debug/core_irq"
    )
    try:
        r = subprocess.run(["sudo", "-n", "sh", "-c", script], capture_output=True, text=True, timeout=5)
        out = r.stdout if r.returncode == 0 else ""
    except Exception:
        out = ""
    parts = out.split("@@@STATE@@@")
    status = parts[0] if parts else ""
    rest = parts[1] if len(parts) > 1 else ""
    p2 = rest.split("@@@IC@@@")
    state = p2[0] if p2 else ""
    r2 = p2[1] if len(p2) > 1 else ""
    p3 = r2.split("@@@CORE@@@")
    ic_txt = p3[0] if p3 else ""
    r3 = p3[1] if len(p3) > 1 else ""
    p4 = r3.split("@@@IRQ@@@")
    core = p4[0].strip() if p4 else ""
    irq = p4[1] if len(p4) > 1 else ""
    try:
        core_clk = int(core.splitlines()[0].strip())
    except Exception:
        core_clk = None
    return status, state, ic_txt, core_clk, irq


def read_crtc_state(env):
    try:
        r = subprocess.run(["sudo", "-n", "cat", f"{env['drm_dir']}/{env['crtc']}/state"],
                           capture_output=True, text=True, timeout=3)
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


def parse_crtc_state(txt):
    clk = re.search(r"core_clk_rate:\s*(\d+)", txt or "")
    bw = re.search(r"bw_ctl:\s*(\d+)k", txt or "")
    ib = re.search(r"max_per_pipe_ib:\s*(\d+)", txt or "")
    return {
        "core_clk_rate": int(clk.group(1)) if clk else None,
        "bw_ctl_kb_s": int(bw.group(1)) if bw else None,
        "max_per_pipe_ib": int(ib.group(1)) if ib else None,
    }


CORE_PERF_FILES = ["core_clk_rate", "enable_bw_release", "fix_core_ab_vote", "fix_core_clk_rate",
                   "fix_core_ib_vote", "low_core_ab", "max_core_ab", "max_core_clk_rate",
                   "min_core_ib", "min_dram_ib", "min_llcc_ib", "perf_mode"]
SSPP_FILES = ["clk_ctrl", "csc_blk", "features", "scaler_blk", "src_blk", "xin_id"]


def debug_files(env):
    drm = env["drm_dir"]
    out = [("debug_core_irq", f"{drm}/debug/core_irq"),
           ("debug_lutdma", f"{drm}/debug/lutdma"),
           ("debug_hw_log_mask", f"{drm}/debug/hw_log_mask")]
    for n in CORE_PERF_FILES:
        out.append(("debug_core_perf_" + n, f"{drm}/debug/core_perf/{n}"))
    for i in range(1, 15):
        for n in SSPP_FILES:
            out.append((f"debug_sspp_{i}_{n}", f"{drm}/debug/sspp/{i}/{n}"))
    return out


def snapshot_debugfs(env, include_crtc_state=False):
    drm = env["drm_dir"]
    crtc = env["crtc"]
    named = [
        ("dri_crtc_status", f"{drm}/{crtc}/status"),
        ("dri_state", f"{drm}/state"),
        ("dri_framebuffer", f"{drm}/framebuffer"),
        ("dri_clients", f"{drm}/clients"),
        ("dri_fb", f"{drm}/fb"),
        ("interconnect", "/sys/kernel/debug/interconnect/interconnect_summary"),
    ]
    if include_crtc_state:
        named.append(("dri_crtc_state", f"{drm}/{crtc}/state"))
    named += debug_files(env)
    raw = sudo_read_named(named)
    state = raw.get("dri_state")
    out = {
        "ts": time.time(),
        "raw": raw,
        "drm_debug_dir": drm,
        "crtc": crtc,
        "dri_state": state,
        "dri_framebuffer": raw.get("dri_framebuffer"),
        "dri_clients": raw.get("dri_clients"),
        "dri_crtc_status": raw.get("dri_crtc_status"),
        "dri_crtc_state": raw.get("dri_crtc_state"),
        "interconnect": raw.get("interconnect"),
        "planes": parse_planes(state, crtc),
        "colorops": parse_colorops(state),
        "framebuffers": parse_framebuffers(raw.get("dri_framebuffer")),
        "interconnect_parsed": parse_interconnect(raw.get("interconnect")),
    }
    if include_crtc_state:
        out["crtc_state_parsed"] = parse_crtc_state(raw.get("dri_crtc_state"))
    return out


def resolve_env():
    uid = os.getuid()
    gs = find_pids_any("gamescope-wl", "gamescope")
    if not gs:
        raise SystemExit("gamescope not found")
    gs_pid = gs[0]
    gs_env = read_environ(gs_pid)
    ma = find_pids("mangoapp")
    ma_pid = ma[0] if ma else None
    ma_env = read_environ(ma_pid) if ma_pid else {}
    xw = find_pids("Xwayland")
    sw = find_pids("steamwebhelper")
    st = find_pids("steam")
    rundir = gs_env.get("XDG_RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    display = gs_env.get("DISPLAY") or ":0"
    stats_path = gs_env.get("GAMESCOPE_STATS")
    if not stats_path or not os.path.exists(stats_path):
        cands = glob.glob(rundir + "/gamescope.*/stats.pipe") + glob.glob(rundir + "/gamescope-stats/stats.pipe")
        stats_path = cands[0] if cands else None
    config_path = ma_env.get("MANGOHUD_CONFIGFILE") or ma_env.get("MANGOHUD_CONFIG")
    if not config_path or not os.path.exists(config_path):
        cands = sorted(glob.glob("/tmp/mangohud.*"))
        config_path = cands[0] if cands else config_path
    displays = find_x_displays()
    drm_dir = find_drm_debug_dir()
    crtc = find_active_crtc(drm_dir)
    return {
        "uid": uid, "rundir": rundir, "display0": display,
        "drm_dir": drm_dir, "crtc": crtc,
        "gpu_devfreq": find_gpu_devfreq(),
        "pids": {"gamescope": gs_pid, "mangoapp": ma_pid, "xwayland": xw,
                 "steamwebhelper": sw, "steam": st},
        "stats_path": stats_path, "config_path": config_path,
        "gs_env": gs_env, "ma_env": ma_env, "displays": displays,
    }


def parse_acf(path):
    txt = read_text(path) or ""

    def field(name):
        m = re.search(r'"' + re.escape(name) + r'"\s+"([^"]*)"', txt)
        return m.group(1) if m else None
    return {
        "appid": field("appid"), "name": field("name"), "installdir": field("installdir"),
        "buildid": field("buildid"), "StateFlags": field("StateFlags"),
        "manifest_path": path,
    }


def find_steam_libraries():
    roots = []
    for r in (os.path.expanduser("~/.local/share/Steam"), os.path.expanduser("~/.steam/steam"),
              os.path.expanduser("~/.steam/root")):
        if os.path.isdir(r):
            roots.append(r)
    for pat in ("/run/media/*/*", "/media/*/*", "/mnt/*", "/var/mnt/*"):
        for r in glob.glob(pat):
            if os.path.isdir(os.path.join(r, "steamapps")):
                roots.append(r)
    steamapps_dirs = []
    seen = set()

    def add_sa(sa):
        if os.path.isdir(sa) and os.path.realpath(sa) not in seen:
            seen.add(os.path.realpath(sa))
            steamapps_dirs.append(sa)
    for r in roots:
        sa = os.path.join(r, "steamapps")
        add_sa(sa)
        lf = os.path.join(sa, "libraryfolders.vdf")
        txt = read_text(lf) or ""
        for m in re.finditer(r'"path"\s+"([^"]+)"', txt):
            add_sa(os.path.join(m.group(1), "steamapps"))
    return steamapps_dirs


def scan_apps():
    apps = []
    for sa in find_steam_libraries():
        for path in sorted(glob.glob(os.path.join(sa, "appmanifest_*.acf"))):
            info = parse_acf(path)
            if not info.get("appid"):
                m = re.search(r"appmanifest_(\d+)\.acf$", path)
                if m:
                    info["appid"] = m.group(1)
            if not info.get("appid"):
                continue
            info["steamapps_dir"] = sa
            info["library_path"] = os.path.dirname(sa)
            if info.get("installdir"):
                info["install_dir"] = os.path.join(sa, "common", info["installdir"])
            apps.append(info)
    # newest manifest wins for duplicate appids
    by_id = {}
    for a in apps:
        try:
            mtime = os.path.getmtime(a["manifest_path"])
        except Exception:
            mtime = 0
        cur = by_id.get(a["appid"])
        if cur is None or mtime > cur[0]:
            by_id[a["appid"]] = (mtime, a)
    return [v[1] for v in by_id.values()]


def resolve_app(query):
    q = str(query).strip()
    apps = scan_apps()
    if q.isdigit():
        for a in apps:
            if a["appid"] == q:
                return {"ok": True, "app": a}
        return {"ok": False, "error": f"appid {q} not found in Steam libraries", "apps": apps}
    ql = q.lower()
    exact = [a for a in apps if (a.get("name") or "").lower() == ql]
    if len(exact) == 1:
        return {"ok": True, "app": exact[0]}
    subs = [a for a in apps if ql in (a.get("name") or "").lower()]
    if len(subs) == 1:
        return {"ok": True, "app": subs[0]}
    if len(subs) > 1:
        return {"ok": False, "error": f"multiple matches for '{q}'",
                "candidates": [{"appid": a["appid"], "name": a.get("name")} for a in subs]}
    return {"ok": False, "error": f"no Steam app matches '{q}'",
            "apps": [{"appid": a["appid"], "name": a.get("name")} for a in apps]}


def find_steam_binary():
    for c in ("/usr/bin/steam", shutil.which("steam") or "",
              os.path.expanduser("~/.local/share/Steam/steamrtarm64/steam")):
        if c and os.path.exists(c):
            return c
    return None


def scan_proc_table():
    out = {}
    page = os.sysconf("SC_PAGE_SIZE") // 1024
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        pid = int(p)
        try:
            s = read_text(f"/proc/{pid}/stat") or ""
            rp = s.rfind(")")
            comm = s[s.find("(") + 1:rp]
            rest = s[rp + 2:].split()
            ppid = int(rest[1])
            exe = None
            try:
                exe = os.path.realpath(f"/proc/{pid}/exe")
            except Exception:
                pass
            out[pid] = {
                "pid": pid, "ppid": ppid, "comm": comm, "exe": exe,
                "cmdline": read_cmdline(pid),
                "rss_kb": int(rest[21]) * page,
                "state": rest[0],
            }
        except Exception:
            pass
    return out


def proc_gpu_ns(pid):
    clients = read_proc_drm_clients(pid)
    eng, _, _ = sum_drm_clients(clients)
    return eng or 0


def detect_stack(procs, pids, main_pid):
    if not pids:
        return {"kinds": [], "fex": False, "proton": False, "wine": False,
                "machlator": False, "java": False, "native": False, "summary": "not-running"}
    kinds = set()
    for p in pids:
        info = procs.get(p) or {}
        s = (" ".join(info.get("cmdline") or []) + " " + (info.get("exe") or "") + " " +
             (info.get("comm") or "")).lower()
        if "machlator" in s:
            kinds.add("machlator")
        if os.path.basename(info.get("exe") or "").lower() in ("java", "javaw"):
            kinds.add("java")
        if "fex" in s:
            kinds.add("fex")
        if "wine" in s or "proton" in s:
            kinds.add("proton")
            if "wine" in s:
                kinds.add("wine")
        env = read_environ(p) if os.path.isdir(f"/proc/{p}") else {}
        # Steam sets WINEDLLOVERRIDES/PROTON_CRASH_REPORT_DIR/STEAM_COMPAT_* for
        # every compat tool (Machlator included), so do not classify Wine/Proton
        # from those. Only a real WINEPREFIX or a Proton/Wine compat-tool path does.
        tool = ((env.get("STEAM_COMPAT_TOOL_PATHS") or "") + " " +
                (env.get("STEAM_COMPAT_TOOL_PATH") or "")).lower()
        if "machlator" in tool:
            kinds.add("machlator")
        elif "proton" in tool or "wine" in tool:
            kinds.add("proton")
            if "wine" in tool:
                kinds.add("wine")
        if "WINEPREFIX" in env:
            kinds.add("wine")
            kinds.add("proton")
    if main_pid in pids:
        scan_pids = [main_pid]
    else:
        scan_pids = sorted(pids, key=lambda x: (procs.get(x) or {}).get("rss_kb", 0), reverse=True)[:3]
    scan_pids = list(dict.fromkeys(scan_pids +
                                   sorted(pids, key=lambda x: (procs.get(x) or {}).get("rss_kb", 0),
                                          reverse=True)[:4]))[:6]
    for p in scan_pids:
        libs = proc_maps_libs(p)
        joined = " ".join(libs).lower()
        if "fex" in joined:
            kinds.add("fex")
        if "wine" in joined or "proton" in joined:
            kinds.add("proton")
            if "wine" in joined:
                kinds.add("wine")
        if "machlator" in joined:
            kinds.add("machlator")
    if not kinds:
        kinds.add("native")
    ordered = sorted(kinds)
    return {
        "kinds": ordered,
        "fex": "fex" in kinds, "proton": "proton" in kinds, "wine": "wine" in kinds,
        "machlator": "machlator" in kinds, "java": "java" in kinds,
        "native": "native" in kinds,
        "summary": " + ".join(ordered),
    }


def find_game_pids(appid, install_dir=None, procs=None):
    appid = str(appid)
    procs = procs or scan_proc_table()
    infra = set(find_pids_any("steam", "steamwebhelper", "gamescope", "gamescope-wl",
                              "mangoapp", "Xwayland", "steam_notif_daemon"))
    children = {}
    for p, info in procs.items():
        children.setdefault(info["ppid"], []).append(p)

    def subtree(root):
        seen = set()
        stack = [root]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack.extend(children.get(x, []))
        return seen
    roots = set()
    for pid, info in procs.items():
        cmd = " ".join(info.get("cmdline") or [])
        if (f"AppId={appid}" in cmd or f"SteamAppId={appid}" in cmd or
                f"SteamGameId={appid}" in cmd):
            roots.add(pid)
    tree = set()
    for r in roots:
        tree |= subtree(r)
    candidates = set()
    for pid in tree:
        if pid not in infra:
            candidates.add(pid)
    for pid, info in procs.items():
        if pid in infra or pid in candidates or pid == os.getpid():
            continue
        if info.get("comm") in ("sshd", "sshd-session", "tailscaled", "bash", "sh", "systemd"):
            continue
        cmd = " ".join(info.get("cmdline") or [])
        exe = info.get("exe") or ""
        if install_dir and install_dir in (cmd + " " + exe):
            candidates.add(pid)
            continue
        if f"compatdata/{appid}" in cmd:
            candidates.add(pid)
            continue
        env = read_environ(pid) if os.path.isdir(f"/proc/{pid}") else {}
        if (env.get("SteamAppId") == appid or env.get("SteamGameId") == appid or
                env.get("SteamOverlayGameId") == appid):
            candidates.add(pid)
    # drop bare launch wrappers from the candidate list, keep a separate tree record
    candidates = {p for p in candidates if procs.get(p, {}).get("comm") not in (
        "reaper", "steam-runtime-launcher-service", "steam-runtime-launcher")}
    main_pid = None
    best = (-1, -1)
    for p in candidates:
        info = procs.get(p) or {}
        score = (proc_gpu_ns(p), info.get("rss_kb", 0))
        if score > best:
            best = score
            main_pid = p
    stack = detect_stack(procs, sorted(candidates), main_pid)
    details = {}
    for p in sorted(candidates):
        info = procs.get(p) or {}
        details[str(p)] = {
            "pid": p, "ppid": info.get("ppid"), "comm": info.get("comm"),
            "exe": info.get("exe"), "cmdline": info.get("cmdline"),
            "rss_kb": info.get("rss_kb"),
        }
    return {
        "main_pid": main_pid, "pids": sorted(candidates),
        "launch_roots": sorted(roots), "stack": stack, "details": details,
    }


def fex_info(game_pids=None):
    exe = shutil.which("FEXGetConfig")
    out = {"getconfig": exe, "version": None, "all_emu_info": None, "tso_emulation_info": None,
           "install_prefix": None, "current_rootfs": None, "config_files": {}, "app_config_env": None}
    if exe:
        for flag, key in (("--version", "version"), ("--all-emu-info", "all_emu_info"),
                          ("--tso-emulation-info", "tso_emulation_info"),
                          ("--install-prefix", "install_prefix"), ("--current-rootfs", "current_rootfs")):
            r = run_cmd([exe, flag], timeout=5)
            out[key] = strip_ansi(r["stdout"]).strip() or None
    for p in ("/usr/share/fex-emu/Config.json", "/etc/fex-emu/Config.json",
              os.path.expanduser("~/.fex-emu/Config.json"), os.path.expanduser("~/.config/fex-emu/Config.json")):
        txt = read_text(p)
        if txt is not None:
            out["config_files"][p] = txt
    for p in (game_pids or []):
        env = read_environ(p) if os.path.isdir(f"/proc/{p}") else {}
        if env.get("FEX_APP_CONFIG"):
            out["app_config_env"] = {"value": env.get("FEX_APP_CONFIG"),
                                     "content": read_text(env.get("FEX_APP_CONFIG"))}
            break
    return out


def gpu_info(env):
    out = {
        "drm_debug_dir": env["drm_dir"], "crtc": env["crtc"],
        "devfreq": env["gpu_devfreq"],
        "cur_freq_hz": read_int(f"{env['gpu_devfreq']}/cur_freq"),
        "available_frequencies": read_text(f"{env['gpu_devfreq']}/available_frequencies"),
        "governor": (read_text(f"{env['gpu_devfreq']}/governor") or "").strip(),
        "trans_stat": parse_trans_stat(env["gpu_devfreq"]),
        "driver_links": {}, "rpm_packages": None,
    }
    for d in sorted(glob.glob("/sys/class/drm/card*")):
        try:
            target = os.path.realpath(os.path.join(d, "device/driver"))
        except Exception:
            target = None
        out["driver_links"][os.path.basename(d)] = target
    vi = shutil.which("vulkaninfo")
    if vi:
        r = run_cmd([vi, "--summary"], timeout=10)
        out["vulkaninfo_summary"] = (r["stdout"] + "\n" + r["stderr"]).strip()[:20000]
    gi = shutil.which("glxinfo")
    if gi:
        e = dict(os.environ)
        e["DISPLAY"] = env["display0"]
        r = run_cmd([gi, "-B"], timeout=5, env=e)
        out["glxinfo_b"] = (r["stdout"] + "\n" + r["stderr"]).strip()[:10000]
    rpm = shutil.which("rpm")
    if rpm:
        r = run_cmd([rpm, "-qa"], timeout=5)
        lines = []
        for line in r["stdout"].splitlines():
            low = line.lower()
            if any(t in low for t in ("mesa", "gamescope", "mangohud", "vulkan", "libdrm",
                                      "fex", "proton", "wine", "steam", "armada")):
                lines.append(line)
        out["rpm_packages"] = sorted(lines)
    dv = read_text("/sys/class/drm/version")
    if dv:
        out["drm_version"] = dv.strip()
    return out


def process_entry(pid, deep=False):
    if pid is None or not os.path.isdir(f"/proc/{pid}"):
        return None
    info = {
        "pid": pid,
        "comm": (read_text(f"/proc/{pid}/comm") or "").strip(),
        "exe": os.path.realpath(f"/proc/{pid}/exe") if os.path.exists(f"/proc/{pid}/exe") else None,
        "cmdline": read_cmdline(pid),
        "cwd": os.path.realpath(f"/proc/{pid}/cwd") if os.path.exists(f"/proc/{pid}/cwd") else None,
        "environ_filtered": filter_env(read_environ(pid)),
        "status": read_proc_status_selected(pid),
        "io": read_io(pid),
        "drm_clients": read_proc_drm_clients(pid),
        "rss_kb": read_rss_kb(pid),
    }
    if deep:
        info["maps_libs"] = proc_maps_libs(pid)
        info["threads"] = read_threads(pid)
        fds = []
        for f in sorted(glob.glob(f"/proc/{pid}/fd/*")):
            try:
                fds.append({"fd": os.path.basename(f), "target": os.readlink(f)})
            except Exception:
                pass
        info["fds"] = fds
        info["smaps_rollup"] = read_text(f"/proc/{pid}/smaps_rollup")
    return info


def build_context(env, appid):
    appid = str(appid)
    res = resolve_app(appid)
    app = res.get("app") if res.get("ok") else {"appid": appid}
    install_dir = (app or {}).get("install_dir")
    procs = scan_proc_table()
    game = find_game_pids(appid, install_dir, procs=procs)
    gs_pid = env["pids"]["gamescope"]
    ma_pid = env["pids"]["mangoapp"]
    game_procs = {}
    pids_by_rss = sorted(game["pids"], key=lambda p: (procs.get(p) or {}).get("rss_kb", 0), reverse=True)
    deep_set = set(pids_by_rss[:4])
    if game.get("main_pid"):
        deep_set.add(game["main_pid"])
    for p in game["pids"]:
        game_procs[str(p)] = process_entry(p, deep=(p in deep_set))
    infra_procs = {}
    for name, pids in (("gamescope", [gs_pid]), ("mangoapp", [ma_pid]),
                       ("xwayland", env["pids"]["xwayland"]),
                       ("steamwebhelper", env["pids"]["steamwebhelper"]),
                       ("steam", env["pids"]["steam"])):
        infra_procs[name] = [process_entry(p, deep=(name in ("gamescope", "mangoapp")))
                             for p in pids if p]
    cpu_count = len([l for l in (read_text("/proc/cpuinfo") or "").splitlines()
                     if l.startswith("processor")])
    meminfo = read_text("/proc/meminfo") or ""
    ctx = {
        "ts": time.time(),
        "hostname": (read_text("/etc/hostname") or "").strip(),
        "uname": list(os.uname()),
        "os_release": read_text("/etc/os-release"),
        "cmdline": read_text("/proc/cmdline"),
        "proc_version": read_text("/proc/version"),
        "uptime": read_text("/proc/uptime"),
        "loadavg": read_text("/proc/loadavg"),
        "cpu_count": cpu_count,
        "meminfo_selected": [l for l in meminfo.splitlines()
                             if l.startswith(("MemTotal", "MemFree", "MemAvailable", "SwapTotal", "SwapFree"))],
        "session": {"appid": appid, "app": app, "install_dir": install_dir},
        "pids": env["pids"],
        "stats_path": env["stats_path"],
        "config_path": env["config_path"],
        "mango_config": read_text(env["config_path"]) if env["config_path"] else None,
        "cmdline_gamescope": read_cmdline(gs_pid),
        "cmdline_mangoapp": read_cmdline(ma_pid) if ma_pid else None,
        "env_gamescope": filter_env(env["gs_env"]),
        "env_mangoapp": filter_env(env["ma_env"]),
        "atoms_selected": xprop_get_many(SELECTED_ATOMS, env["display0"]),
        "drm_debug_dir": env["drm_dir"], "crtc": env["crtc"],
        "gpu": gpu_info(env),
        "fex": fex_info(game["pids"]),
        "train": None,
        "game": {
            "main_pid": game["main_pid"],
            "pids": game["pids"],
            "launch_roots": game["launch_roots"],
            "stack": game["stack"],
            "details": game["details"],
            "procs": game_procs,
        },
        "infra_procs": infra_procs,
        "thermal": read_all_thermal(),
        "power": read_power(),
        "cpufreq_khz": read_cpufreq(),
        "snapshot": snapshot_debugfs(env, include_crtc_state=True),
    }
    return ctx


def tail_text(path, lines):
    txt = read_text(path)
    if txt is None:
        return None
    ls = txt.splitlines()
    return "\n".join(ls[-lines:]) + ("\n" if ls else "")


def write_logs(out_dir, appid, env, game_pids=None):
    os.makedirs(out_dir, exist_ok=True)

    def write(name, content):
        if content is None:
            return
        with open(os.path.join(out_dir, name), "w") as f:
            f.write(content)
    r = run_cmd(["sudo", "-n", "dmesg"], timeout=8)
    if r["rc"] == 0:
        write("dmesg.txt", "\n".join(r["stdout"].splitlines()[-4000:]) + "\n")
    r = run_cmd(["journalctl", "--user", "-b", "--no-pager", "-n", "4000"], timeout=12)
    if r["rc"] == 0:
        write("journal_user.txt", r["stdout"])
    r = run_cmd(["journalctl", "-k", "-b", "--no-pager", "-n", "2000"], timeout=12)
    if r["rc"] == 0:
        write("journal_kernel.txt", r["stdout"])
    steam_logs = os.path.expanduser("~/.local/share/Steam/logs")
    for src, dst in ((f"{steam_logs}/console_log.txt", "steam_console.txt"),
                     (f"{steam_logs}/systemperfmanager.txt", "steam_perfmanager.txt"),
                     (f"{steam_logs}/controller.txt", "steam_controller.txt")):
        t = tail_text(src, 500)
        if t:
            write(dst, t)
    proton_log = os.path.expanduser(f"~/steam-{appid}.log")
    t = tail_text(proton_log, 1500)
    if t:
        write("proton_log.txt", t)
    for p in (game_pids or []):
        en = read_environ(p) if os.path.isdir(f"/proc/{p}") else {}
        for k in ("FEX_OUTPUTLOG",):
            if en.get(k):
                t = tail_text(en[k], 1000)
                if t:
                    write("fex_output.log", t)
                break
    fx = fex_info(game_pids)
    write("fex_info.json", json.dumps(fx, indent=1))
    # Machlator games pass --data <dir>; capture its run/perf logs when present.
    for p in (game_pids or []):
        cmd = read_cmdline(p) if os.path.isdir(f"/proc/{p}") else []
        if "--data" in cmd:
            idx = cmd.index("--data")
            if idx + 1 < len(cmd):
                data_dir = cmd[idx + 1]
                logs = os.path.join(data_dir, "logs")
                if os.path.isdir(logs):
                    write("machlator_last-run.txt", tail_text(os.path.join(logs, "last-run.txt"), 2500))
                    try:
                        names = sorted(os.listdir(logs),
                                       key=lambda fn: os.path.getmtime(os.path.join(logs, fn)),
                                       reverse=True)
                        write("machlator_logs_listing.txt", "\n".join(names) + "\n")
                        newest = next((fn for fn in names if fn.startswith("machlator_")
                                       and fn.endswith(".log") and not fn.endswith("_unity.log")), None)
                        if newest:
                            full = os.path.join(logs, newest)
                            # Keep head (driver/cache/init info) + tail (latest 10 s windows & IR3 dumps).
                            try:
                                with open(full, "r", errors="replace") as f:
                                    all_lines = f.readlines()
                                if len(all_lines) > 4200:
                                    head = "".join(all_lines[:150])
                                    tail = "".join(all_lines[-4000:])
                                    write("machlator_run.log", head + "\n... [trimmed middle] ...\n" + tail)
                                else:
                                    write("machlator_run.log", "".join(all_lines))
                            except Exception:
                                write("machlator_run.log", tail_text(full, 4000))
                        unity = next((fn for fn in names if fn.endswith("_unity.log")), None)
                        if unity:
                            write("machlator_unity.log", tail_text(os.path.join(logs, unity), 1000))
                    except Exception:
                        pass
                break
    # Capture Mesa/Turnip GPU trace file if MESA_GPU_TRACEFILE was set on the game.
    for p in (game_pids or []):
        en = read_environ(p) if os.path.isdir(f"/proc/{p}") else {}
        tf = en.get("MESA_GPU_TRACEFILE")
        if tf and os.path.isfile(tf):
            t = tail_text(tf, 6000)
            if t:
                write("mesa_gpu_trace.txt", t)
            break
    # a short process tree snapshot for context
    procs = scan_proc_table()
    lines = []
    for pid in sorted(procs):
        info = procs[pid]
        lines.append(f"{pid}\t{info.get('ppid')}\t{info.get('comm')}\t{' '.join(info.get('cmdline') or [])[:300]}")
    write("process_table.tsv", "\n".join(lines) + "\n")
    return sorted(os.listdir(out_dir))


def infra_pids(env):
    return {
        "gamescope": find_pids_any("gamescope-wl", "gamescope"),
        "mangoapp": find_pids("mangoapp"),
        "xwayland": find_pids("Xwayland"),
        "steamwebhelper": find_pids("steamwebhelper"),
        "steam": find_pids("steam"),
    }


class Sampler:
    def __init__(self, env, appid, install_dir=None, interval=1.0, stats_file=None):
        self.env = env
        self.appid = str(appid)
        self.install_dir = install_dir
        self.interval = interval
        self.stats_file = stats_file
        # A FIFO's data is split among readers, so only the logger reads the
        # gamescope stats.pipe; snapshots read the latest values the logger
        # publishes in stats.json (falling back to the pipe if the logger is gone).
        self.stats_pipe = (StatsPipe(env["stats_path"])
                           if (env.get("stats_path") and not stats_file) else None)
        self.x11s = [X11(d) for d in env.get("displays", [":0", ":1"])]
        self.game = None
        self.game_scan_t = 0.0
        self.infra = {"gamescope": [env["pids"]["gamescope"]],
                      "mangoapp": [env["pids"]["mangoapp"]] if env["pids"]["mangoapp"] else [],
                      "xwayland": env["pids"]["xwayland"],
                      "steamwebhelper": env["pids"]["steamwebhelper"],
                      "steam": env["pids"]["steam"]}
        self.infra_scan_t = 0.0

    def close(self):
        for x in self.x11s:
            x.close()

    def poll_stats(self):
        if self.stats_file:
            txt = read_text(self.stats_file)
            if txt:
                try:
                    d = json.loads(txt)
                    if time.time() - float(d.get("ts") or 0) < 6.0:
                        return d.get("fps"), d.get("focus")
                except Exception:
                    pass
            if self.stats_pipe is None and self.env.get("stats_path"):
                self.stats_pipe = StatsPipe(self.env["stats_path"])
        if self.stats_pipe:
            return self.stats_pipe.poll()
        return None, None

    def raw_proc(self, pid):
        if not pid or not os.path.isdir(f"/proc/{pid}"):
            return None
        return {
            "pid": pid,
            "comm": (read_text(f"/proc/{pid}/comm") or "").strip(),
            "cpu_ms": read_cpu_ms(pid),
            "rss_kb": read_rss_kb(pid),
            "clients": read_proc_drm_clients(pid),
            "io": read_io(pid),
            "ctx": read_ctx_switches(pid),
        }

    def take_raw(self):
        now = time.time()
        if now - self.infra_scan_t > 10.0:
            self.infra = infra_pids(self.env)
            self.infra_scan_t = now
        if now - self.game_scan_t > 2.0 or self.game is None:
            self.game = find_game_pids(self.appid, self.install_dir)
            self.game_scan_t = now
        status, state, ic_txt, core_clk, irq_txt = read_debugfs_all(self.env)
        stt = parse_status(status)
        planes = parse_planes(state, self.env["crtc"])
        ic = parse_interconnect(ic_txt)
        irqs = [int(x) for x in re.findall(r"count:(\d+)", irq_txt or "")]
        sfps, sfocus = self.poll_stats()
        game_pids = self.game.get("pids", []) if self.game else []
        game_procs = {str(p): self.raw_proc(p) for p in game_pids}
        infra_procs = {}
        for name, pids in self.infra.items():
            infra_procs[name] = [self.raw_proc(p) for p in pids if p]
        threads = {}
        for p in game_pids:
            for t in read_threads(p):
                threads[f"{p}:{t['tid']}"] = {
                    "pid": p, "tid": t["tid"], "comm": t["comm"], "cpu_ms": t["cpu_ms"],
                    "wchan": t["wchan"], "policy": t["policy"], "rt_priority": t["rt_priority"],
                    "nice": t["nice"],
                }
        for group in ("gamescope", "mangoapp"):
            for p in self.infra.get(group, []):
                for t in read_threads(p):
                    threads[f"{group}:{p}:{t['tid']}"] = {
                        "pid": p, "group": group, "tid": t["tid"], "comm": t["comm"],
                        "cpu_ms": t["cpu_ms"], "wchan": t["wchan"], "policy": t["policy"],
                        "rt_priority": t["rt_priority"], "nice": t["nice"],
                    }
        windows = []
        for x in self.x11s:
            windows.extend(x.windows(only_mapped=True))
        atoms = xprop_get_many(SELECTED_ATOMS, self.env.get("display0", ":0"))
        return {
            "ts": now,
            "stats_fps": sfps, "stats_focus": sfocus,
            "total_framecount": stt["total_framecount"],
            "vblank_mode_fps": stt["vblank_mode_fps"], "crtc_mode": stt["mode"],
            "planes": planes, "ic": ic,
            "core_clk_rate": core_clk, "irq_counts": irqs,
            "gpu_cur_freq": read_int(f"{self.env['gpu_devfreq']}/cur_freq"),
            "cpufreq_khz": read_cpufreq(),
            "temps": read_thermal(),
            "power": read_power(),
            "game": self.game,
            "game_procs": game_procs,
            "infra_procs": infra_procs,
            "threads": threads,
            "windows": windows,
            "atoms": atoms,
        }


def _clients_sums(clients):
    eng, cyc, mem = sum_drm_clients(clients or [])
    return (eng or 0, cyc or 0, mem or 0)


def _io_rates(cur, prev, dt):
    if not cur or not prev:
        return None
    out = {}
    for k in ("syscr", "syscw", "rchar", "wchar",
              "voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"):
        a, b = cur.get(k), prev.get(k)
        out[k + "_per_s"] = ((a - b) / dt) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
    return out


def make_sample(raw, prev, dt):
    def per_s(a, b):
        if a is None or b is None or a < b:
            return None
        return (a - b) / dt

    prev = prev or {}
    prev_gp = prev.get("game_procs") or {}
    cur_gp = raw.get("game_procs") or {}
    proc_rows = []
    for pid_s, cur in cur_gp.items():
        if not cur:
            continue
        p = prev_gp.get(pid_s) or {}
        eng_c, cyc_c, _ = _clients_sums(cur.get("clients"))
        eng_p, cyc_p, _ = _clients_sums(p.get("clients"))
        proc_rows.append({
            "pid": cur.get("pid"), "comm": cur.get("comm"),
            "cpu_ms_s": per_s(cur.get("cpu_ms"), p.get("cpu_ms")),
            "gpu_ms_s": (per_s(eng_c, eng_p) / 1e6) if per_s(eng_c, eng_p) is not None else None,
            "gpu_mcyc_s": (per_s(cyc_c, cyc_p) / 1e6) if per_s(cyc_c, cyc_p) is not None else None,
            "rss_kb": cur.get("rss_kb"),
        })
    proc_rows.sort(key=lambda r: (r.get("gpu_ms_s") or 0, r.get("cpu_ms_s") or 0), reverse=True)
    game = {
        "main_pid": raw.get("game", {}).get("main_pid") if raw.get("game") else None,
        "pids": raw.get("game", {}).get("pids", []) if raw.get("game") else [],
        "stack": raw.get("game", {}).get("stack") if raw.get("game") else None,
        "cpu_ms_s": sum(r["cpu_ms_s"] or 0 for r in proc_rows) if proc_rows else None,
        "gpu_ms_s": sum(r["gpu_ms_s"] or 0 for r in proc_rows) if proc_rows else None,
        "gpu_mcyc_s": sum(r["gpu_mcyc_s"] or 0 for r in proc_rows) if proc_rows else None,
        "rss_kb": sum(r["rss_kb"] or 0 for r in proc_rows) if proc_rows else None,
        "procs": proc_rows,
    }
    game["cpu_cores"] = (game["cpu_ms_s"] / 1000.0) if game["cpu_ms_s"] is not None else None
    infra_out = {}
    for group in ("gamescope", "mangoapp", "xwayland", "steamwebhelper", "steam"):
        cur_list = raw.get("infra_procs", {}).get(group) or []
        prev_list = prev.get("infra_procs", {}).get(group) or []
        prev_by_pid = {str(x.get("pid")): x for x in prev_list if x}
        rows = []
        for cur in cur_list:
            if not cur:
                continue
            p = prev_by_pid.get(str(cur.get("pid"))) or {}
            eng_c, cyc_c, _ = _clients_sums(cur.get("clients"))
            eng_p, cyc_p, _ = _clients_sums(p.get("clients"))
            rows.append({
                "pid": cur.get("pid"),
                "cpu_ms_s": per_s(cur.get("cpu_ms"), p.get("cpu_ms")),
                "gpu_ms_s": (per_s(eng_c, eng_p) / 1e6) if per_s(eng_c, eng_p) is not None else None,
                "gpu_mcyc_s": (per_s(cyc_c, cyc_p) / 1e6) if per_s(cyc_c, cyc_p) is not None else None,
                "rss_kb": cur.get("rss_kb"),
            })
        infra_out[group] = {
            "pids": [r["pid"] for r in rows],
            "cpu_ms_s": sum(r["cpu_ms_s"] or 0 for r in rows) if rows else None,
            "cpu_cores": (sum(r["cpu_ms_s"] or 0 for r in rows) / 1000.0) if rows else None,
            "gpu_ms_s": sum(r["gpu_ms_s"] or 0 for r in rows) if rows else None,
            "gpu_mcyc_s": sum(r["gpu_mcyc_s"] or 0 for r in rows) if rows else None,
            "procs": rows,
        }
    cur_th = raw.get("threads") or {}
    prev_th = prev.get("threads") or {}
    top = {"game": [], "gamescope": [], "mangoapp": []}
    for key, t in cur_th.items():
        p = prev_th.get(key)
        if not p:
            continue
        d = (t.get("cpu_ms", 0) - p.get("cpu_ms", 0)) / dt
        grp = t.get("group") or "game"
        if grp not in top:
            continue
        top[grp].append({
            "pid": t.get("pid"), "tid": t.get("tid"), "comm": t.get("comm"),
            "cpu_ms_s": d, "wchan": t.get("wchan"), "policy": t.get("policy"),
            "nice": t.get("nice"), "rt_priority": t.get("rt_priority"),
        })
    for k in top:
        top[k].sort(key=lambda x: x["cpu_ms_s"], reverse=True)
        top[k] = top[k][:(10 if k == "game" else 6)]
    flips = per_s(raw.get("total_framecount"), prev.get("total_framecount"))
    ic = raw.get("ic") or {}
    game_main_io = None
    main_pid = game.get("main_pid")
    if main_pid is not None:
        c = cur_gp.get(str(main_pid)) or {}
        p = prev_gp.get(str(main_pid)) or {}
        game_main_io = _io_rates(c.get("io"), p.get("io"), dt)
        gc = _io_rates(c.get("ctx"), p.get("ctx"), dt)
        if game_main_io is not None and gc is not None:
            game_main_io.update(gc)
    gs_io = None
    gs_rows = infra_out.get("gamescope", {}).get("procs") or []
    if gs_rows:
        gspid = gs_rows[0].get("pid")
        c = next((x for x in (raw.get("infra_procs", {}).get("gamescope") or [])
                  if x and x.get("pid") == gspid), {})
        p = next((x for x in (prev.get("infra_procs", {}).get("gamescope") or [])
                  if x and x.get("pid") == gspid), {})
        gs_io = _io_rates(c.get("io"), p.get("io"), dt)
    battery_w = None
    pw = raw.get("power") or {}
    try:
        battery_w = abs(float(pw.get("current_ua")) * float(pw.get("voltage_uv"))) / 1e12
    except Exception:
        pass
    temps = raw.get("temps") or [None, None, None, None]
    return {
        "t": raw.get("ts"),
        "dt": dt,
        "stats_fps": raw.get("stats_fps"),
        "stats_focus": raw.get("stats_focus"),
        "flips_total": raw.get("total_framecount"),
        "flips_per_s": flips,
        "vblank_mode_fps": raw.get("vblank_mode_fps"),
        "crtc_mode": raw.get("crtc_mode"),
        "core_clk_rate_hz": raw.get("core_clk_rate"),
        "core_clk_rate_mhz": (raw.get("core_clk_rate") / 1e6) if raw.get("core_clk_rate") else None,
        "irq_per_s": [per_s(a, b) for a, b in zip(raw.get("irq_counts") or [],
                                                 prev.get("irq_counts") or [])],
        "ic_llcc_avg": ic.get("llcc_avg"), "ic_llcc_peak": ic.get("llcc_peak"),
        "ic_disp_avg": ic.get("disp_avg"), "ic_disp_peak": ic.get("disp_peak"),
        "ic_gpu_avg": ic.get("gpu_avg"), "ic_gpu_peak": ic.get("gpu_peak"),
        "gpu_freq_mhz": (raw.get("gpu_cur_freq") / 1e6) if raw.get("gpu_cur_freq") else None,
        "cpufreq_khz": raw.get("cpufreq_khz"),
        "cpu_temp_c": temps[0] if len(temps) > 0 else None,
        "gpu_temp_c": temps[1] if len(temps) > 1 else None,
        "ddr_temp_c": temps[2] if len(temps) > 2 else None,
        "battery_temp_c": temps[3] if len(temps) > 3 else None,
        "power": pw,
        "battery_power_w": battery_w,
        "game": game,
        "gamescope": infra_out["gamescope"],
        "mangoapp": infra_out["mangoapp"],
        "xwayland": infra_out["xwayland"],
        "steamwebhelper": infra_out["steamwebhelper"],
        "steam": infra_out["steam"],
        "threads_top": top,
        "io": {"game": game_main_io, "gamescope": gs_io},
        "planes": raw.get("planes"),
        "windows": raw.get("windows"),
        "atoms": raw.get("atoms"),
    }


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def load_meta(session_dir):
    txt = read_text(os.path.join(session_dir, "meta.json"))
    if not txt:
        return {}
    try:
        return json.loads(txt)
    except Exception:
        return {}


def last_jsonl(path, max_bytes=65536):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            txt = f.read().decode("utf-8", "replace")
    except Exception:
        return None
    for line in reversed(txt.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:
                pass
    return None


def count_lines(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except Exception:
        return 0


def rich_dump(env, appid, install_dir, include_crtc_state):
    d = snapshot_debugfs(env, include_crtc_state)
    d["ts"] = time.time()
    game = find_game_pids(appid, install_dir)
    gs = env["pids"]["gamescope"]
    ma = env["pids"]["mangoapp"]
    gp = game.get("pids", [])
    d["game"] = {"main_pid": game.get("main_pid"), "pids": gp, "stack": game.get("stack")}
    d["threads"] = {
        "game": {str(p): read_threads(p) for p in gp},
        "gamescope": read_threads(gs),
        "mangoapp": read_threads(ma) if ma else [],
    }
    d["proc_status"] = {"gamescope": read_proc_status_selected(gs),
                        "mangoapp": read_proc_status_selected(ma) if ma else None,
                        "game": {str(p): read_proc_status_selected(p) for p in gp}}
    d["proc_io"] = {"gamescope": read_io(gs),
                    "mangoapp": read_io(ma) if ma else None,
                    "game": {str(p): read_io(p) for p in gp}}
    d["drm_clients"] = {"gamescope": read_proc_drm_clients(gs),
                        "mangoapp": read_proc_drm_clients(ma) if ma else [],
                        "game": {str(p): read_proc_drm_clients(p) for p in gp}}
    d["trans_stat"] = parse_trans_stat(env["gpu_devfreq"])
    d["gpu_freq_hz"] = read_int(f"{env['gpu_devfreq']}/cur_freq")
    d["cpufreq_khz"] = read_cpufreq()
    d["thermal"] = read_all_thermal()
    d["power"] = read_power()
    d["atoms"] = xprop_get_many(SELECTED_ATOMS, env["display0"])
    r = run_cmd(["xprop", "-display", env["display0"], "-root", "-notype"], timeout=4)
    d["xprop_root"] = r["stdout"] if r["rc"] == 0 else None
    wins = {}
    for disp in env.get("displays", []):
        x = X11(disp)
        try:
            wins[disp] = x.windows(only_mapped=False)
        finally:
            x.close()
    d["windows"] = wins
    return d


def mean_of(vals):
    vals = [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not vals:
        return None
    return sum(vals) / len(vals)


def summarize_samples(samples):
    if not samples:
        return None

    def col(fn):
        return mean_of([fn(s) for s in samples])
    return {
        "n": len(samples),
        "fps_mean": col(lambda s: s.get("stats_fps")),
        "flips_per_s_mean": col(lambda s: s.get("flips_per_s")),
        "game_gpu_ms_s_mean": col(lambda s: (s.get("game") or {}).get("gpu_ms_s")),
        "game_cpu_cores_mean": col(lambda s: (s.get("game") or {}).get("cpu_cores")),
        "gamescope_gpu_ms_s_mean": col(lambda s: (s.get("gamescope") or {}).get("gpu_ms_s")),
        "mangoapp_gpu_ms_s_mean": col(lambda s: (s.get("mangoapp") or {}).get("gpu_ms_s")),
        "gpu_freq_mhz_mean": col(lambda s: s.get("gpu_freq_mhz")),
        "core_clk_mhz_mean": col(lambda s: s.get("core_clk_rate_mhz")),
        "gpu_temp_c_mean": col(lambda s: s.get("gpu_temp_c")),
        "cpu_temp_c_mean": col(lambda s: s.get("cpu_temp_c")),
        "battery_power_w_mean": col(lambda s: s.get("battery_power_w")),
    }


EVIOCGNAME = lambda l: 0x80004506 | (l << 16)
EV_SYN, SYN_REPORT, EV_KEY = 0x00, 0x00, 0x01
# Map friendly names to Linux input-event-codes.h values + preferred device kind
INPUT_BTN_MAP = {
    "a": (304, "gamepad"), "south": (304, "gamepad"), "btn_south": (304, "gamepad"),
    "b": (305, "gamepad"), "east": (305, "gamepad"), "btn_east": (305, "gamepad"),
    "x": (307, "gamepad"), "north": (307, "gamepad"), "btn_north": (307, "gamepad"),
    "y": (308, "gamepad"), "west": (308, "gamepad"), "btn_west": (308, "gamepad"),
    "lb": (310, "gamepad"), "rb": (311, "gamepad"),
    "select": (314, "gamepad"), "start": (315, "gamepad"), "guide": (316, "gamepad"),
    "l3": (317, "gamepad"), "left-stick": (317, "gamepad"), "left_stick": (317, "gamepad"),
    "btn_thumbl": (317, "gamepad"),
    "r3": (318, "gamepad"), "right-stick": (318, "gamepad"), "right_stick": (318, "gamepad"),
    "btn_thumbr": (318, "gamepad"),
    "up": (544, "gamepad"), "down": (545, "gamepad"), "left": (546, "gamepad"), "right": (547, "gamepad"),
    "enter": (28, "keyboard"), "return": (28, "keyboard"), "esc": (1, "keyboard"),
    "space": (57, "keyboard"), "tab": (15, "keyboard"),
}


def evdev_name(path):
    import fcntl
    fd = os.open(path, os.O_RDONLY)
    try:
        buf = bytearray(256)
        fcntl.ioctl(fd, EVIOCGNAME(256), buf)
        return buf.split(b"\0", 1)[0].decode(errors="replace")
    finally:
        os.close(fd)


def find_evdev_devices(kind, want_write=False):
    """Return [(path, name)] for evdev devices matching a kind (gamepad/keyboard)."""
    cands = []
    for path in sorted(glob.glob("/dev/input/event*")):
        if not os.access(path, os.W_OK if want_write else os.R_OK):
            continue
        try:
            name = evdev_name(path)
        except OSError:
            continue
        low = name.lower()
        if kind == "gamepad" and any(k in low for k in ("x-box", "xbox", "gamepad", "controller", "deck")):
            cands.append((path, name))
        elif kind == "keyboard" and "keyboard" in low:
            cands.append((path, name))
    return cands


def wait_for_button(button, timeout=0.0, stop_file=None, device=None, poll=0.25):
    """Block until `button` (e.g. r3 / right-stick) is pressed on a readable evdev gamepad.

    Polls all readable gamepad devices so whichever pad the player is holding can
    trigger the capture (the InputPlumber virtual pad and any physical pad).
    Returns (triggered, reason, devices) where devices is [(path, name)].
    """
    import struct
    btn = (button or "r3").lower()
    if btn not in INPUT_BTN_MAP:
        return False, f"unknown button {btn!r}", []
    code, kind = INPUT_BTN_MAP[btn]
    if device:
        cands = [(device, device)]
    else:
        cands = find_evdev_devices(kind)
    if not cands:
        return False, f"no readable {kind} evdev device found", []
    fds = {}
    for path, name in cands:
        try:
            fds[os.open(path, os.O_RDONLY | os.O_NONBLOCK)] = (path, name)
        except OSError:
            pass
    if not fds:
        return False, f"cannot open {kind} evdev device", cands
    ev_size = struct.calcsize("llHHi")
    t0 = time.monotonic()
    try:
        while True:
            if stop_file and os.path.exists(stop_file):
                return False, "stop requested", list(fds.values())
            if timeout and timeout > 0 and time.monotonic() - t0 >= timeout:
                return False, f"timed out after {timeout:g}s waiting for {btn}", list(fds.values())
            try:
                r, _, _ = select.select(list(fds.keys()), [], [], poll)
            except (OSError, ValueError):
                r = []
            for fd in r:
                try:
                    data = os.read(fd, ev_size * 32)
                except OSError:
                    continue
                for off in range(0, len(data) - ev_size + 1, ev_size):
                    _sec, _usec, typ, ev_code, val = struct.unpack("llHHi", data[off:off + ev_size])
                    if typ == EV_KEY and ev_code == code and val == 1:
                        return True, f"{btn} pressed on {fds[fd][1]}", list(fds.values())
    finally:
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass


def cmd_input(args):
    """Inject synthetic gamepad/key button presses via evdev (e.g. XBox 360 pad / InputPlumber keyboard)."""
    import struct
    BTN_MAP = INPUT_BTN_MAP

    def find_evdev(kind):
        cands = find_evdev_devices(kind, want_write=True)
        return cands[0] if cands else (None, None)

    def send_key(fd, code, val):
        now = time.time()
        sec = int(now)
        usec = int((now - sec) * 1_000_000)
        # struct input_event on 64-bit Linux: timeval (ll), type (H), code (H), value (i)
        os.write(fd, struct.pack("llHHi", sec, usec, EV_KEY, code, val))
        os.write(fd, struct.pack("llHHi", sec, usec, EV_SYN, SYN_REPORT, 0))

    steps = []
    # Support --script "sleep:8,press:a:12:1.0" or simple --button a --count N --interval 1.0 --delay 0
    if args.script:
        for tok in args.script.split(","):
            tok = tok.strip()
            if not tok:
                continue
            parts = tok.split(":")
            op = parts[0].lower()
            if op == "sleep" and len(parts) >= 2:
                steps.append(("sleep", float(parts[1])))
            elif op == "press" and len(parts) >= 2:
                btn = parts[1].lower()
                cnt = int(parts[2]) if len(parts) >= 3 else 1
                iv = float(parts[3]) if len(parts) >= 4 else 1.0
                hold = float(parts[4]) if len(parts) >= 5 else 0.08
                steps.append(("press", btn, cnt, iv, hold))
    else:
        if args.delay and args.delay > 0:
            steps.append(("sleep", float(args.delay)))
        steps.append(("press", (args.button or "a").lower(), int(args.count or 1),
                      float(args.interval or 1.0), float(args.hold or 0.08)))

    fds = {}
    used = {}
    sent = 0
    try:
        for st in steps:
            if st[0] == "sleep":
                time.sleep(st[1])
                continue
            _, btn, cnt, iv, hold = st
            if btn not in BTN_MAP:
                print(json.dumps({"ok": False, "error": f"unknown button {btn!r}", "known": sorted(BTN_MAP)}))
                return 2
            code, kind = BTN_MAP[btn]
            if args.device:
                dev_path, dev_name = args.device, args.device
            else:
                if kind not in used:
                    dev_path, dev_name = find_evdev(kind)
                    if not dev_path:
                        print(json.dumps({"ok": False, "error": f"no writable {kind} evdev device found"}))
                        return 1
                    used[kind] = (dev_path, dev_name)
                dev_path, dev_name = used[kind]
            if dev_path not in fds:
                fds[dev_path] = os.open(dev_path, os.O_WRONLY)
            fd = fds[dev_path]
            for i in range(cnt):
                send_key(fd, code, 1)
                time.sleep(hold)
                send_key(fd, code, 0)
                sent += 1
                if i + 1 < cnt and iv > hold:
                    time.sleep(iv - hold)
    finally:
        for fd in fds.values():
            try:
                os.close(fd)
            except OSError:
                pass
    print(json.dumps({"ok": True, "sent": sent, "devices": used}))
    return 0


def cmd_tweak(args):
    """Apply or restore temporary per-appid overrides in /etc/armada/game-tweaks.json."""
    tweaks_path = "/etc/armada/game-tweaks.json"
    backup_path = os.path.join(args.session_dir, "game-tweaks.backup.json")
    if args.restore:
        if not os.path.exists(backup_path):
            print(json.dumps({"ok": True, "restored": False, "note": "no backup present"}))
            return 0
        raw = read_text(backup_path)
        if raw is None:
            print(json.dumps({"ok": False, "error": "could not read backup"}))
            return 1
        r = subprocess.run(["sudo", "-n", "tee", tweaks_path], input=raw,
                           capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            print(json.dumps({"ok": False, "error": r.stderr}))
            return 1
        try:
            os.remove(backup_path)
        except OSError:
            pass
        print(json.dumps({"ok": True, "restored": True}))
        return 0
    raw = read_text(tweaks_path)
    if raw is None:
        print(json.dumps({"ok": False, "error": f"cannot read {tweaks_path}"}))
        return 1
    if not os.path.exists(backup_path):
        os.makedirs(args.session_dir, exist_ok=True)
        with open(backup_path, "w") as f:
            f.write(raw)
    data = json.loads(raw)
    games = data.setdefault("games", {})
    appid = str(args.appid)
    entry = games.setdefault(appid, {"enabled": True})
    env_map = entry.setdefault("env", {})
    applied_env = {}
    for kv in (args.env or []):
        if "=" not in kv:
            continue
        k, v = kv.split("=", 1)
        if v == "":
            env_map.pop(k, None)
            applied_env[k] = None
        else:
            env_map[k] = v
            applied_env[k] = v
    if args.turnip_driver is not None:
        if args.turnip_driver == "":
            entry.pop("turnipDriver", None)
        else:
            entry["turnipDriver"] = args.turnip_driver
    new_raw = json.dumps(data, indent=2, sort_keys=True) + "\n"
    r = subprocess.run(["sudo", "-n", "tee", tweaks_path], input=new_raw,
                       capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        print(json.dumps({"ok": False, "error": r.stderr}))
        return 1
    print(json.dumps({"ok": True, "appid": appid, "applied_env": applied_env,
                      "turnipDriver": entry.get("turnipDriver"), "backup": backup_path}))
    return 0


def cmd_resolve(args):
    out = resolve_app(args.app)
    print(json.dumps(out))


def cmd_launch(args):
    env = resolve_env()
    steam = find_steam_binary()
    if not steam:
        print(json.dumps({"ok": False, "error": "steam binary not found"}))
        return 1
    e = dict(os.environ)
    e["DISPLAY"] = env["display0"]
    e["XDG_RUNTIME_DIR"] = env["rundir"]
    cmd = [steam, "-applaunch", str(args.appid)]
    r = run_cmd(cmd, timeout=20, env=e)
    out = {"ok": r["rc"] == 0, "cmd": cmd, "rc": r["rc"],
           "stdout": r["stdout"][-2000:], "stderr": r["stderr"][-2000:]}
    print(json.dumps(out))
    return 0 if r["rc"] == 0 else 1


def cmd_context(args):
    session_dir = args.session_dir
    meta = load_meta(session_dir)
    appid = args.appid or meta.get("appid")
    if not appid:
        raise SystemExit("no appid in meta.json")
    env = resolve_env()
    ctx = build_context(env, appid)
    write_json(os.path.join(session_dir, "context.json"), ctx)
    if args.with_logs:
        game = ctx.get("game") or {}
        write_logs(os.path.join(session_dir, "logs"), appid, env, game.get("pids"))
    print(json.dumps({"ok": True, "context": os.path.join(session_dir, "context.json"),
                      "game": (ctx.get("game") or {}).get("stack")}))


def cmd_logs(args):
    session_dir = args.session_dir
    meta = load_meta(session_dir)
    appid = args.appid or meta.get("appid")
    env = resolve_env()
    game = find_game_pids(appid, meta.get("install_dir"))
    out_dir = args.out or os.path.join(session_dir, "logs")
    files = write_logs(out_dir, appid, env, game.get("pids"))
    print(json.dumps({"ok": True, "dir": out_dir, "files": files}))


def cmd_logger(args):
    session_dir = args.session_dir
    meta = load_meta(session_dir)
    appid = args.appid or meta.get("appid")
    install_dir = meta.get("install_dir")
    if not appid:
        raise SystemExit("no appid in meta.json")
    interval = float(args.interval or 1.0)
    stop_file = os.path.join(session_dir, "stop")
    state_path = os.path.join(session_dir, "logger.json")
    samples_path = os.path.join(session_dir, "samples.ndjson")
    started = time.time()

    def upd(**kw):
        d = {"pid": os.getpid(), "started": started, "appid": str(appid), "interval": interval}
        d.update(kw)
        try:
            write_json(state_path, d)
        except Exception:
            pass
    upd(state="running", last_ts=None, samples=0)
    env = resolve_env()
    sampler = Sampler(env, appid, install_dir, interval)
    n = 0
    try:
        with open(samples_path, "a") as fh:
            prev = sampler.take_raw()
            prev_t = time.monotonic()
            stats_path = os.path.join(session_dir, "stats.json")
            try:
                write_json(stats_path, {"ts": prev.get("ts"), "fps": prev.get("stats_fps"),
                                        "focus": prev.get("stats_focus")})
            except Exception:
                pass
            while not os.path.exists(stop_file):
                time.sleep(interval)
                if os.path.exists(stop_file):
                    break
                try:
                    cur = sampler.take_raw()
                    now = time.monotonic()
                    dt = max(0.05, now - prev_t)
                    s = make_sample(cur, prev, dt)
                    fh.write(json.dumps(s, separators=(",", ":")) + "\n")
                    fh.flush()
                    try:
                        write_json(stats_path, {"ts": cur.get("ts"), "fps": cur.get("stats_fps"),
                                                "focus": cur.get("stats_focus")})
                    except Exception:
                        pass
                    prev = cur
                    prev_t = now
                    n += 1
                    if n == 1 or n % 5 == 0:
                        upd(state="running", last_ts=s.get("t"), samples=n,
                            game_pid=((s.get("game") or {}).get("main_pid")))
                except Exception as e:
                    upd(state="running", last_ts=time.time(), samples=n, error=str(e))
    finally:
        sampler.close()
        upd(state="stopped", last_ts=time.time(), samples=n)
    print("logger stopped", n)


def cmd_snapshot(args):
    session_dir = args.session_dir
    meta = load_meta(session_dir)
    appid = args.appid or meta.get("appid")
    install_dir = meta.get("install_dir")
    if not appid:
        raise SystemExit("no appid in meta.json")
    snap_id = args.snapshot_id or time.strftime("%Y%m%d-%H%M%S")
    label = args.label or "busy"
    seconds = int(args.seconds or 30)
    snap_dir = os.path.join(session_dir, "snapshots", snap_id)
    os.makedirs(snap_dir, exist_ok=True)
    status_path = os.path.join(snap_dir, "status.json")
    started = time.time()

    def upd(**kw):
        d = {"snapshot_id": snap_id, "label": label, "seconds": seconds,
             "started": started, "dir": snap_dir}
        d.update(kw)
        try:
            write_json(status_path, d)
        except Exception:
            pass
    wait_button = getattr(args, "wait_button", None)
    wait_timeout = float(getattr(args, "wait_timeout", 0) or 0)
    triggered_at = None
    if wait_button:
        upd(state="waiting", wait_button=wait_button, wait_started=time.time())
        print(f"snapshot {snap_id}: waiting for {wait_button} (right-stick) button press ...", flush=True)
        ok, reason, devs = wait_for_button(
            wait_button, timeout=wait_timeout,
            stop_file=os.path.join(session_dir, "stop"),
            device=getattr(args, "device", None))
        if not ok:
            cancelled = reason == "stop requested"
            upd(state="cancelled" if cancelled else "error", error=reason,
                wait_button=wait_button, wait_devices=[p for p, _ in devs],
                finished=time.time())
            print(f"snapshot {snap_id}: aborted while waiting: {reason}", flush=True)
            return 0 if cancelled else 1
        triggered_at = time.time()
        print(f"snapshot {snap_id}: triggered ({reason})", flush=True)
        upd(state="running", wait_button=wait_button, triggered_at=triggered_at,
            triggered_by=reason, wait_devices=[p for p, _ in devs])
    else:
        upd(state="running")
    sampler = None
    try:
        env = resolve_env()
        game = find_game_pids(appid, install_dir)
        write_logs(os.path.join(snap_dir, "logs"), appid, env, game.get("pids"))
        ctx = build_context(env, appid)
        write_json(os.path.join(snap_dir, "context.json"), ctx)
        write_json(os.path.join(snap_dir, "dump_start.json"), rich_dump(env, appid, install_dir, False))
        sampler = Sampler(env, appid, install_dir, 1.0,
                          stats_file=os.path.join(session_dir, "stats.json"))
        samples = []
        with open(os.path.join(snap_dir, "samples.ndjson"), "w") as fh:
            prev = sampler.take_raw()
            t0 = time.monotonic()
            prev_t = t0
            for i in range(1, seconds + 1):
                delay = (t0 + i) - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                cur = sampler.take_raw()
                now = time.monotonic()
                dt = max(0.05, now - prev_t)
                s = make_sample(cur, prev, dt)
                samples.append(s)
                fh.write(json.dumps(s, separators=(",", ":")) + "\n")
                fh.flush()
                prev = cur
                prev_t = now
        write_json(os.path.join(snap_dir, "dump_end.json"), rich_dump(env, appid, install_dir, True))
        summary = summarize_samples(samples)
        write_json(os.path.join(snap_dir, "summary.json"), {
            "snapshot_id": snap_id, "label": label, "seconds": seconds,
            "started": started, "finished": time.time(), "samples": summary,
            "wait_button": wait_button, "triggered_at": triggered_at,
        })
        upd(state="done", finished=time.time(), summary=summary,
            wait_button=wait_button, triggered_at=triggered_at)
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        with open(os.path.join(snap_dir, "error.txt"), "w") as f:
            f.write(tb)
        upd(state="error", error=str(e), finished=time.time())
        raise
    finally:
        if sampler is not None:
            sampler.close()
    print("snapshot done", snap_dir)


def cmd_status(args):
    session_dir = args.session_dir
    meta = load_meta(session_dir)
    logger_txt = read_text(os.path.join(session_dir, "logger.json"))
    try:
        logger = json.loads(logger_txt) if logger_txt else None
    except Exception:
        logger = None
    samples_path = os.path.join(session_dir, "samples.ndjson")
    snaps = []
    sdir = os.path.join(session_dir, "snapshots")
    if os.path.isdir(sdir):
        for d in sorted(os.listdir(sdir)):
            sp = os.path.join(sdir, d, "status.json")
            st = None
            txt = read_text(sp)
            if txt:
                try:
                    st = json.loads(txt)
                except Exception:
                    st = None
            spath = os.path.join(sdir, d, "samples.ndjson")
            snaps.append({"snapshot_id": d, "dir": os.path.join(sdir, d),
                          "status": st, "sample_count": count_lines(spath),
                          "last_sample": last_jsonl(spath)})
    live = {}
    try:
        env = resolve_env()
        game = find_game_pids(meta.get("appid"), meta.get("install_dir"))
        live = {
            "game": {"main_pid": game.get("main_pid"), "pids": game.get("pids"),
                     "stack": game.get("stack")},
            "atoms": xprop_get_many(
                ["GAMESCOPE_FOCUSED_APP", "GAMESCOPE_FPS_LIMIT",
                 "GAMESCOPE_DISPLAY_HDR_ENABLED", "GAMESCOPE_COMPOSITE_FORCE"],
                env["display0"]),
        }
    except Exception as e:
        live = {"error": str(e)}
    print(json.dumps({
        "session_dir": session_dir, "meta": meta, "logger": logger,
        "stop_requested": os.path.exists(os.path.join(session_dir, "stop")),
        "sample_count": count_lines(samples_path),
        "last_sample": last_jsonl(samples_path),
        "snapshots": snaps, "live": live,
    }))


def main():
    ap = argparse.ArgumentParser(description="Device-side perf capture helper")
    sub = ap.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("input")
    p.add_argument("--button", default="a")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--interval", type=float, default=1.0)
    p.add_argument("--hold", type=float, default=0.08)
    p.add_argument("--delay", type=float, default=0.0)
    p.add_argument("--script", default=None)
    p.add_argument("--device", default=None)
    p.set_defaults(func=cmd_input)
    p = sub.add_parser("tweak")
    p.add_argument("--session-dir", required=True)
    p.add_argument("--appid")
    p.add_argument("--env", action="append", default=[])
    p.add_argument("--turnip-driver", default=None)
    p.add_argument("--restore", action="store_true")
    p.set_defaults(func=cmd_tweak)
    p = sub.add_parser("resolve")
    p.add_argument("--app", required=True)
    p.set_defaults(func=cmd_resolve)
    p = sub.add_parser("launch")
    p.add_argument("--appid", required=True)
    p.set_defaults(func=cmd_launch)
    p = sub.add_parser("context")
    p.add_argument("--session-dir", required=True)
    p.add_argument("--appid")
    p.add_argument("--with-logs", action="store_true")
    p.set_defaults(func=cmd_context)
    p = sub.add_parser("logs")
    p.add_argument("--session-dir", required=True)
    p.add_argument("--appid")
    p.add_argument("--out")
    p.set_defaults(func=cmd_logs)
    p = sub.add_parser("logger")
    p.add_argument("--session-dir", required=True)
    p.add_argument("--appid")
    p.add_argument("--interval", type=float, default=1.0)
    p.set_defaults(func=cmd_logger)
    p = sub.add_parser("snapshot")
    p.add_argument("--session-dir", required=True)
    p.add_argument("--snapshot-id")
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument("--label", default="busy")
    p.add_argument("--appid")
    p.add_argument("--wait-button", default=None,
                   help="wait for a gamepad button press (e.g. r3 / right-stick) before capturing")
    p.add_argument("--wait-timeout", type=float, default=0.0,
                   help="max seconds to wait for --wait-button (0 = until triggered or session stop)")
    p.add_argument("--device", default=None,
                   help="explicit /dev/input/eventN to read the trigger button from")
    p.set_defaults(func=cmd_snapshot)
    p = sub.add_parser("status")
    p.add_argument("--session-dir", required=True)
    p.set_defaults(func=cmd_status)
    args = ap.parse_args()
    r = args.func(args)
    sys.exit(r or 0)


if __name__ == "__main__":
    main()




















