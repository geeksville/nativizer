#!/usr/bin/env python3
"""Generic Steam-game performance capture for Armada OS / Linux handhelds.

Usage:
    tools/perf_capture.py start  --app "Stray"
    tools/perf_capture.py status
    tools/perf_capture.py snapshot --label busy --seconds 30
    tools/perf_capture.py snapshot --wait-to-capture --label busy --seconds 20
    tools/perf_capture.py stop

`start` resolves the game in the target's Steam libraries, launches it through
Steam, and starts a detached 1 Hz logger on the target. `snapshot` captures a
rich window (context + debugfs/DRM dumps + logs + 1 Hz samples) while the game
is at a scene the player chose. `--wait-to-capture` makes the snapshot wait
until the player presses the controller's right-stick button (R3) before the
capture begins, so an open-world scene can be set up first and triggered later.
`stop` stops the logger, pulls the session to
`artifacts/perf-capture/<session>/` and writes `report.md` + `summary.json`.

The device-side helper is `tools/perf_capture_remote.py` (stdlib only); it is
copied to the target at session start. Nothing is written into the game depot.
"""
import argparse
import datetime
import glob
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ARTIFACTS = REPO / "artifacts" / "perf-capture"
ACTIVE_FILE = ARTIFACTS / ".active_session.json"
REMOTE_SCRIPT_LOCAL = Path(__file__).with_name("perf_capture_remote.py")
DEFAULT_HOST = os.environ.get("PERF_HOST", "armada@odin3")
SSH_OPTS = ["-o", "ConnectTimeout=10", "-o", "ControlMaster=auto",
            "-o", "ControlPath=~/.ssh/control-%r@%h:%p", "-o", "ControlPersist=120", "-T"]


def q(s):
    return shlex.quote(str(s))


def slugify(name, default="game"):
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (name or default).lower()).strip("-")
    return (s or default)[:32]


def ssh_run(host, cmd, input_bytes=None, timeout=120):
    argv = ["ssh"] + SSH_OPTS + [host, cmd]
    return subprocess.run(argv, input=input_bytes, capture_output=True, timeout=timeout)


def ssh_out(host, cmd, timeout=120):
    r = ssh_run(host, cmd, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"ssh {host} failed ({r.returncode}): {cmd}\n"
                           f"{r.stderr.decode('utf-8', 'replace')[-2000:]}")
    return r.stdout.decode("utf-8", "replace")


def parse_json_output(text):
    text = (text or "").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:
                continue
    raise ValueError(f"no JSON in output: {text[-1000:]}")


def remote_home(host):
    out = ssh_out(host, 'printf %s "$HOME"', timeout=30).strip()
    if not out:
        raise RuntimeError("could not determine remote HOME")
    return out


def remote_python(host):
    out = ssh_out(host, 'command -v python3 || true', timeout=30).strip()
    return out or "python3"


def write_remote_file(host, path, data, mode=None):
    if isinstance(data, str):
        data = data.encode()
    cmd = f"mkdir -p {q(os.path.dirname(path))} && cat > {q(path)}"
    r = ssh_run(host, cmd, input_bytes=data, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"write {path} failed: {r.stderr.decode('utf-8', 'replace')}")
    if mode:
        ssh_run(host, f"chmod {mode} {q(path)}", timeout=30)


class Remote:
    def __init__(self, host):
        self.host = host
        self.home = remote_home(host)
        self.python = remote_python(host)
        self.root = os.path.join(self.home, "nativizer", "perf")

    def deploy_script(self, path):
        write_remote_file(self.host, path, REMOTE_SCRIPT_LOCAL.read_text(), "755")
        return path

    def run_helper(self, script, args, timeout=120):
        cmd = f"{q(self.python)} {q(script)} " + " ".join(q(a) for a in args)
        r = ssh_run(self.host, cmd, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"remote helper {args[0]} failed ({r.returncode}): "
                               f"{r.stderr.decode('utf-8', 'replace')[-2000:]}")
        return parse_json_output(r.stdout.decode("utf-8", "replace"))

    def start_bg(self, script_path, log_path, unit_name):
        sh = f"mkdir -p {q(os.path.dirname(log_path))}; "
        sh += (f"if command -v systemd-run >/dev/null 2>&1 && "
               f"systemd-run --user --unit={q(unit_name)} --collect /bin/sh {q(script_path)}; "
               f"then echo systemd-run; else "
               f"(nohup setsid /bin/sh {q(script_path)} </dev/null >/dev/null 2>&1 &); "
               f"echo nohup; fi")
        r = ssh_run(self.host, sh, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"start {unit_name} failed: {r.stderr.decode('utf-8', 'replace')}")
        return r.stdout.decode("utf-8", "replace").strip()

    def status(self, session_dir):
        script = os.path.join(session_dir, "perf_capture_remote.py")
        return self.run_helper(script, ["status", "--session-dir", session_dir], timeout=90)


def load_active():
    if ACTIVE_FILE.exists():
        try:
            return json.loads(ACTIVE_FILE.read_text())
        except Exception:
            return None
    return None


def save_active(data):
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    ACTIVE_FILE.write_text(json.dumps(data, indent=1))


def get_active_or_die(args):
    active = load_active()
    if getattr(args, "session", None):
        if active and active.get("session") == args.session:
            return active
        host = (active or {}).get("host") or getattr(args, "host", None) or DEFAULT_HOST
        rem = Remote(host)
        return {"host": host, "session": args.session,
                "remote_session_dir": os.path.join(rem.root, args.session),
                "appid": None, "app_name": None}
    if not active:
        raise SystemExit("no active session; run `tools/perf_capture.py start --app <game>` first")
    return active


def resolve_app(rem, query):
    root_script = os.path.join(rem.root, "perf_capture_remote.py")
    rem.deploy_script(root_script)
    return rem.run_helper(root_script, ["resolve", "--app", query], timeout=60)


def cmd_input(args):
    host = args.host or DEFAULT_HOST
    active = load_active()
    if active and (not args.host):
        host = active["host"]
    rem = Remote(host)
    remote_script = (active or {}).get("remote_script") or os.path.join(rem.root, "perf_capture_remote.py")
    ssh_run(host, f"mkdir -p {q(os.path.dirname(remote_script))}", timeout=30)
    rem.deploy_script(remote_script)
    cli = ["input"]
    if args.script:
        cli += ["--script", args.script]
    else:
        cli += ["--button", args.button, "--count", str(args.count),
                "--interval", str(args.interval), "--hold", str(args.hold),
                "--delay", str(args.delay)]
    if args.device:
        cli += ["--device", args.device]
    timeout = max(60, int(args.delay + args.count * args.interval + 30))
    res = rem.run_helper(remote_script, cli, timeout=timeout)
    print(json.dumps(res))
    return 0 if res.get("ok") else 1


def cmd_resolve(args):
    host = args.host or DEFAULT_HOST
    rem = Remote(host)
    res = resolve_app(rem, args.app)
    print(json.dumps(res, indent=1))
    return 0 if res.get("ok") else 2


def cmd_start(args):
    host = args.host or DEFAULT_HOST
    rem = Remote(host)
    res = resolve_app(rem, args.app)
    if not res.get("ok"):
        print(json.dumps(res, indent=1))
        return 2
    app = res["app"]
    appid = str(app["appid"])
    name = app.get("name") or appid
    now = datetime.datetime.now(datetime.timezone.utc)
    sid = now.strftime("%Y%m%d-%H%M%S") + "-" + slugify(name)
    session_dir = os.path.join(rem.root, sid)
    remote_script = os.path.join(session_dir, "perf_capture_remote.py")
    logger_script = os.path.join(session_dir, "run_logger.sh")
    meta = {
        "session": sid, "appid": appid, "app_name": name,
        "install_dir": app.get("install_dir"), "steamapps_dir": app.get("steamapps_dir"),
        "buildid": app.get("buildid"), "host": host,
        "started_utc": now.isoformat(), "attach": bool(args.attach),
        "remote_session_dir": session_dir, "remote_root": rem.root,
    }
    ssh_run(host, f"mkdir -p {q(session_dir)}", timeout=30)
    rem.deploy_script(remote_script)
    extra_env = []
    if getattr(args, "gpu_profile", False):
        extra_env.append("MACHLATOR_PERF_DIAG=1")
    if getattr(args, "turnip_trace", False):
        trace_file = os.path.join(session_dir, "mesa_gpu_trace.log")
        extra_env.extend([
            "TU_DEBUG=perf",
            "MESA_GPU_TRACES=print",
            "TU_GPU_TRACEPOINT=-all,render_pass",
            f"MESA_GPU_TRACEFILE={trace_file}",
        ])
    # Apply user --env overrides AFTER built-in flags, and merge comma-separated
    # TU_DEBUG tokens so `--turnip-trace --env TU_DEBUG=sysmem` yields `perf,sysmem`.
    for kv in (getattr(args, "env", None) or []):
        if kv.startswith("TU_DEBUG=") and getattr(args, "turnip_trace", False):
            val = kv.split("=", 1)[1]
            if val:
                tokens = [t for t in val.split(",") if t]
                if "perf" not in tokens:
                    tokens.insert(0, "perf")
                kv = "TU_DEBUG=" + ",".join(tokens)
        extra_env.append(kv)
    turnip_driver = getattr(args, "turnip_driver", None)
    tweaks_applied = None
    if extra_env or turnip_driver is not None:
        tweak_args = ["tweak", "--session-dir", session_dir, "--appid", appid]
        for kv in extra_env:
            tweak_args.extend(["--env", kv])
        if turnip_driver is not None:
            tweak_args.extend(["--turnip-driver", turnip_driver])
        tweaks_applied = rem.run_helper(remote_script, tweak_args, timeout=60)
    meta["tweaks_applied"] = tweaks_applied
    write_remote_file(host, os.path.join(session_dir, "meta.json"), json.dumps(meta, indent=1))
    # initial device / steam context (fast; logs are collected at snapshot/stop)
    try:
        ctx_info = rem.run_helper(remote_script, ["context", "--session-dir", session_dir], timeout=120)
    except Exception as e:
        print(f"WARN: initial context failed: {e}", file=sys.stderr)
        ctx_info = None
    run_sh = (
        "#!/bin/sh\n"
        f"exec {q(rem.python)} {q(remote_script)} logger --session-dir {q(session_dir)} "
        f"--appid {q(appid)} --interval 1.0 >> {q(session_dir)}/logger.out 2>&1\n"
    )
    write_remote_file(host, logger_script, run_sh, "755")
    unit = "perf-cap-" + hashlib.sha1(sid.encode()).hexdigest()[:12]
    mode = rem.start_bg(logger_script, os.path.join(session_dir, "logger.out"), unit)
    time.sleep(0.8)
    launch_info = None
    if not args.attach:
        try:
            launch_info = rem.run_helper(remote_script, ["launch", "--appid", appid], timeout=60)
        except Exception as e:
            launch_info = {"ok": False, "error": str(e)}
    active = {"host": host, "session": sid, "remote_session_dir": session_dir,
              "remote_root": rem.root, "remote_script": remote_script,
              "appid": appid, "app_name": name, "started_utc": meta["started_utc"]}
    save_active(active)
    print(f"session: {sid}")
    print(f"target:  {host} ({session_dir})")
    print(f"game:    {name} (appid {appid}, build {app.get('buildid')})")
    print(f"logger:  started via {mode or 'background'}")
    if args.attach:
        print("launch:  --attach (waiting for an already running game)")
    elif launch_info is not None:
        print(f"launch:  steam -applaunch {appid} rc={launch_info.get('rc')} ok={launch_info.get('ok')}")
        if not launch_info.get("ok"):
            print("         if Steam did not start it, launch the game manually and rerun with --attach")
    if args.wait > 0:
        deadline = time.time() + args.wait
        st = None
        while time.time() < deadline:
            try:
                st = rem.status(session_dir)
            except Exception:
                st = None
            game = ((st or {}).get("live") or {}).get("game") or {}
            if game.get("main_pid"):
                break
            time.sleep(2)
        game = ((st or {}).get("live") or {}).get("game") or {}
        if game.get("main_pid"):
            print(f"game detected: pid={game.get('main_pid')} stack={(game.get('stack') or {}).get('summary')} "
                  f"pids={game.get('pids')}")
        else:
            print("game not detected yet; check `status` in a few seconds")
    print("next: play to a busy scene, then run `tools/perf_capture.py snapshot --label busy --seconds 30`")
    return 0


def fmt_num(v, nd=2):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{v:.{nd}f}"
    return "-"


def print_status(st, active):
    meta = st.get("meta") or {}
    logger = st.get("logger") or {}
    live = st.get("live") or {}
    game = live.get("game") or {}
    last = st.get("last_sample") or {}
    sid = meta.get("session") or active.get("session")
    print(f"session: {sid}")
    print(f"  game:   {meta.get('app_name')} (appid {meta.get('appid')}, build {meta.get('buildid')})")
    print(f"  target: {active.get('host')} ({st.get('session_dir')})")
    print(f"  logger: {logger.get('state', 'unknown')} samples={st.get('sample_count')} "
          f"pid={logger.get('pid')} stop={st.get('stop_requested')}")
    if live.get("error"):
        print(f"  live:   error: {live.get('error')}")
    else:
        stack = (game.get("stack") or {}).get("summary")
        print(f"  game now: main_pid={game.get('main_pid')} stack={stack} pids={game.get('pids')}")
        atoms = live.get("atoms") or {}
        print(f"  atoms:  focus={atoms.get('GAMESCOPE_FOCUSED_APP')} "
              f"fps_limit={atoms.get('GAMESCOPE_FPS_LIMIT')} "
              f"hdr={atoms.get('GAMESCOPE_DISPLAY_HDR_ENABLED')}")
    if last:
        g = last.get("game") or {}
        gs = last.get("gamescope") or {}
        ma = last.get("mangoapp") or {}
        print(f"  latest: fps={fmt_num(last.get('stats_fps'), 1)} flips/s={fmt_num(last.get('flips_per_s'), 1)} "
              f"game_gpu={fmt_num(g.get('gpu_ms_s'), 1)}ms/s game_cpu={fmt_num(g.get('cpu_cores'), 2)}c "
              f"gamescope_gpu={fmt_num(gs.get('gpu_ms_s'), 2)}ms/s mangoapp_gpu={fmt_num(ma.get('gpu_ms_s'), 2)}ms/s "
              f"gpu_clk={fmt_num(last.get('gpu_freq_mhz'), 0)}MHz")
    snaps = st.get("snapshots") or []
    if not snaps:
        print("  snapshots: none yet")
    for s in snaps:
        status = s.get("status") or {}
        summ = (status.get("summary") or {})
        state = status.get("state", "unknown")
        wait_note = " (press right-stick / R3 to capture)" if state == "waiting" else ""
        print(f"  snapshot {s.get('snapshot_id')}: state={state}{wait_note} "
              f"samples={s.get('sample_count')} fps={fmt_num(summ.get('fps_mean'), 1)} "
              f"game_gpu={fmt_num(summ.get('game_gpu_ms_s_mean'), 1)}ms/s")


def cmd_status(args):
    active = get_active_or_die(args)
    rem = Remote(active["host"])
    st = rem.status(active["remote_session_dir"])
    if args.json:
        print(json.dumps(st, indent=1))
    else:
        print_status(st, active)
    return 0


def cmd_snapshot(args):
    active = get_active_or_die(args)
    rem = Remote(active["host"])
    session_dir = active["remote_session_dir"]
    remote_script = active.get("remote_script") or os.path.join(session_dir, "perf_capture_remote.py")
    if not active.get("remote_script"):
        rem.deploy_script(remote_script)
    now = datetime.datetime.now(datetime.timezone.utc)
    label = args.label or "busy"
    snap_id = now.strftime("%Y%m%d-%H%M%S") + "-" + slugify(label, "busy")
    seconds = int(args.seconds)
    wait_to_capture = bool(getattr(args, "wait_to_capture", False))
    wait_button = getattr(args, "wait_button", None) or "r3"
    wait_timeout = float(getattr(args, "wait_timeout", 0) or 0)
    remote_args = ["snapshot", "--session-dir", session_dir,
                   "--snapshot-id", snap_id, "--seconds", str(seconds), "--label", label]
    if wait_to_capture:
        remote_args += ["--wait-button", wait_button]
        if wait_timeout > 0:
            remote_args += ["--wait-timeout", str(wait_timeout)]
    cmdline = " ".join(q(a) for a in [rem.python, remote_script] + remote_args)
    run_path = os.path.join(session_dir, f"run_snapshot_{snap_id}.sh")
    out_path = os.path.join(session_dir, f"snapshot_{snap_id}.out")
    run_sh = (
        "#!/bin/sh\n"
        f"exec {cmdline} >> {q(out_path)} 2>&1\n"
    )
    write_remote_file(active["host"], run_path, run_sh, "755")
    unit = "perf-snap-" + hashlib.sha1((session_dir + snap_id).encode()).hexdigest()[:12]
    mode = rem.start_bg(run_path, out_path, unit)
    print(f"snapshot: {snap_id} (label={label}, seconds={seconds}, via {mode or 'background'})")
    if wait_to_capture:
        print(f"wait-to-capture: waiting for the right-stick button ({wait_button}) on the controller "
              f"before capturing")
    if args.wait:
        poll_timeout = wait_timeout if wait_timeout > 0 else (900 if wait_to_capture else 0)
        deadline = time.time() + seconds + 120 + poll_timeout
        last = None
        announced_wait = False
        while time.time() < deadline:
            try:
                st = rem.status(session_dir)
            except Exception as e:
                st = {"error": str(e)}
            snaps = st.get("snapshots") or []
            mine = next((s for s in snaps if s.get("snapshot_id") == snap_id), None)
            if mine:
                state = (mine.get("status") or {}).get("state")
                if state != last:
                    if state == "waiting" and not announced_wait:
                        print("waiting for the right-stick button press on the controller...")
                        announced_wait = True
                    elif state == "running" and last == "waiting":
                        print("button pressed; capturing snapshot...")
                    last = state
                if state in ("done", "error", "cancelled"):
                    print(f"snapshot state: {state}")
                    summ = (mine.get("status") or {}).get("summary") or {}
                    print(f"  samples={mine.get('sample_count')} fps={fmt_num(summ.get('fps_mean'), 1)} "
                          f"game_gpu={fmt_num(summ.get('game_gpu_ms_s_mean'), 1)}ms/s "
                          f"gamescope_gpu={fmt_num(summ.get('gamescope_gpu_ms_s_mean'), 2)}ms/s")
                    return 0 if state == "done" else 1
            time.sleep(1.5)
        print(f"snapshot did not finish in time (last state {last})")
        return 1
    print("snapshot is running in the background; poll with `tools/perf_capture.py status`")
    return 0


def cmd_stop(args):
    active = get_active_or_die(args)
    host = active["host"]
    rem = Remote(host)
    session_dir = active["remote_session_dir"]
    sid = active["session"]
    remote_script = active.get("remote_script") or os.path.join(session_dir, "perf_capture_remote.py")
    ssh_run(host, f"touch {q(os.path.join(session_dir, 'stop'))}", timeout=30)
    print("stopping logger ...")
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            st = rem.status(session_dir)
        except Exception:
            break
        if ((st.get("logger") or {}).get("state") in ("stopped", None)):
            break
        time.sleep(0.7)
    print("waiting for snapshots ...")
    deadline = time.time() + args.wait
    while time.time() < deadline:
        try:
            st = rem.status(session_dir)
        except Exception:
            break
        pending = [s for s in (st.get("snapshots") or [])
                   if ((s.get("status") or {}).get("state") not in ("done", "error", "cancelled"))]
        if not pending:
            break
        time.sleep(1.5)
    try:
        rem.run_helper(remote_script, ["logs", "--session-dir", session_dir], timeout=90)
    except Exception as e:
        print(f"WARN: final logs capture failed: {e}", file=sys.stderr)
    try:
        restored = rem.run_helper(remote_script, ["tweak", "--session-dir", session_dir, "--restore"], timeout=60)
        if restored.get("restored"):
            print("restored /etc/armada/game-tweaks.json")
    except Exception as e:
        print(f"WARN: restore game-tweaks failed: {e}", file=sys.stderr)
    # Remove any large raw u_trace log in the session root before tarring (the bounded tail is in logs/mesa_gpu_trace.txt).
    ssh_run(host, f"rm -f {q(os.path.join(session_dir, 'mesa_gpu_trace.log'))}", timeout=30)
    print("pulling session artifacts ...")
    r = ssh_run(host, f"tar -czf - -C {q(rem.root)} {q(sid)}", timeout=240)
    if r.returncode != 0:
        raise RuntimeError(f"tar pull failed: {r.stderr.decode('utf-8', 'replace')[-1000:]}")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(r.stdout), mode="r:gz") as tf:
        try:
            tf.extractall(path=str(ARTIFACTS), filter="data")
        except TypeError:
            tf.extractall(path=str(ARTIFACTS))
    local_dir = ARTIFACTS / sid
    if not local_dir.is_dir():
        raise RuntimeError(f"pulled session dir missing: {local_dir}")
    summary = analyze_session(local_dir)
    print(f"artifacts: {local_dir}")
    print(f"report:    {local_dir / 'report.md'}")
    print_report_brief(summary, local_dir)
    if args.cleanup_remote:
        ssh_run(host, f"rm -rf {q(session_dir)}", timeout=60)
        print("remote session removed")
    else:
        print(f"remote session kept at {session_dir}")
    print("note: the game was not stopped; close it from Steam if you are done")
    return 0


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return default


def load_ndjson(path):
    out = []
    try:
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    except Exception:
        pass
    return out


def col_vals(samples, fn):
    vals = []
    for s in samples:
        try:
            v = fn(s)
        except Exception:
            v = None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            vals.append(float(v))
    return vals


def stat_block(vals):
    if not vals:
        return None
    vs = sorted(vals)
    n = len(vs)
    med = vs[n // 2] if n % 2 else (vs[n // 2 - 1] + vs[n // 2]) / 2.0
    return {"mean": sum(vs) / n, "min": vs[0], "max": vs[-1], "median": med, "n": n}


def sample_metrics(samples):
    if not samples:
        return {}

    def st(fn):
        return stat_block(col_vals(samples, fn))
    metrics = {
        "n": len(samples),
        "fps": st(lambda s: s.get("stats_fps")),
        "flips_per_s": st(lambda s: s.get("flips_per_s")),
        "extra_flips_per_s": stat_block([
            (s.get("flips_per_s") - s.get("stats_fps"))
            for s in samples
            if isinstance(s.get("flips_per_s"), (int, float)) and isinstance(s.get("stats_fps"), (int, float))]),
        "game_gpu_ms_s": st(lambda s: (s.get("game") or {}).get("gpu_ms_s")),
        "game_gpu_mcyc_s": st(lambda s: (s.get("game") or {}).get("gpu_mcyc_s")),
        "game_cpu_cores": st(lambda s: (s.get("game") or {}).get("cpu_cores")),
        "game_rss_mb": st(lambda s: ((s.get("game") or {}).get("rss_kb") / 1024.0)
                          if (s.get("game") or {}).get("rss_kb") else None),
        "gamescope_gpu_ms_s": st(lambda s: (s.get("gamescope") or {}).get("gpu_ms_s")),
        "gamescope_cpu_cores": st(lambda s: (s.get("gamescope") or {}).get("cpu_cores")),
        "mangoapp_gpu_ms_s": st(lambda s: ((s.get("mangoapp") or {}).get("gpu_ms_s")
                                           if (s.get("mangoapp") or {}).get("procs") else None)),
        "mangoapp_cpu_cores": st(lambda s: ((s.get("mangoapp") or {}).get("cpu_cores")
                                            if (s.get("mangoapp") or {}).get("procs") else None)),
        "xwayland_gpu_ms_s": st(lambda s: (s.get("xwayland") or {}).get("gpu_ms_s")),
        "xwayland_cpu_cores": st(lambda s: (s.get("xwayland") or {}).get("cpu_cores")),
        "steamwebhelper_gpu_ms_s": st(lambda s: (s.get("steamwebhelper") or {}).get("gpu_ms_s")),
        "steamwebhelper_cpu_cores": st(lambda s: (s.get("steamwebhelper") or {}).get("cpu_cores")),
        "gpu_freq_mhz": st(lambda s: s.get("gpu_freq_mhz")),
        "core_clk_rate_mhz": st(lambda s: s.get("core_clk_rate_mhz")),
        "ic_llcc_avg": st(lambda s: s.get("ic_llcc_avg")),
        "ic_disp_avg": st(lambda s: s.get("ic_disp_avg")),
        "ic_gpu_avg": st(lambda s: s.get("ic_gpu_avg")),
        "cpu_temp_c": st(lambda s: s.get("cpu_temp_c")),
        "gpu_temp_c": st(lambda s: s.get("gpu_temp_c")),
        "battery_power_w": st(lambda s: s.get("battery_power_w")),
    }
    return metrics


def top_processes_and_threads(samples):
    proc_acc = {}
    for s in samples:
        for p in (s.get("game") or {}).get("procs") or []:
            key = (p.get("pid"), p.get("comm"))
            rec = proc_acc.setdefault(key, {"pid": p.get("pid"), "comm": p.get("comm"),
                                            "gpu_ms_s": [], "cpu_ms_s": []})
            if isinstance(p.get("gpu_ms_s"), (int, float)):
                rec["gpu_ms_s"].append(p["gpu_ms_s"])
            if isinstance(p.get("cpu_ms_s"), (int, float)):
                rec["cpu_ms_s"].append(p["cpu_ms_s"])
    top_procs = []
    for rec in proc_acc.values():
        g = stat_block(rec["gpu_ms_s"])
        c = stat_block(rec["cpu_ms_s"])
        top_procs.append({"pid": rec["pid"], "comm": rec["comm"],
                          "gpu_ms_s_mean": g["mean"] if g else None,
                          "cpu_ms_s_mean": c["mean"] if c else None})
    top_procs.sort(key=lambda x: (x.get("gpu_ms_s_mean") or 0, x.get("cpu_ms_s_mean") or 0), reverse=True)
    th_acc = {"game": {}, "gamescope": {}, "mangoapp": {}}
    for s in samples:
        for grp, entries in (s.get("threads_top") or {}).items():
            if grp not in th_acc:
                continue
            for t in entries or []:
                key = (t.get("pid"), t.get("tid"), t.get("comm"))
                rec = th_acc[grp].setdefault(key, {"pid": t.get("pid"), "tid": t.get("tid"),
                                                  "comm": t.get("comm"), "vals": [],
                                                  "wchan": t.get("wchan"), "policy": t.get("policy"),
                                                  "nice": t.get("nice")})
                if isinstance(t.get("cpu_ms_s"), (int, float)):
                    rec["vals"].append(t["cpu_ms_s"])
                if t.get("wchan"):
                    rec["wchan"] = t.get("wchan")
    top_threads = {}
    for grp, acc in th_acc.items():
        rows = []
        for rec in acc.values():
            b = stat_block(rec["vals"])
            if not b:
                continue
            rows.append({"pid": rec["pid"], "tid": rec["tid"], "comm": rec["comm"],
                         "cpu_ms_s_mean": b["mean"], "wchan": rec["wchan"],
                         "policy": rec["policy"], "nice": rec["nice"]})
        rows.sort(key=lambda x: x["cpu_ms_s_mean"], reverse=True)
        top_threads[grp] = rows[:10]
    return top_procs[:10], top_threads


def extract_driver(ctx):
    gpu = (ctx or {}).get("gpu") or {}
    vi = gpu.get("vulkaninfo_summary") or ""
    glx = gpu.get("glxinfo_b") or ""
    vlines = []
    for line in vi.splitlines():
        l = line.strip()
        if any(k in l for k in ("deviceName", "driverName", "driverInfo", "driverVersion",
                                "apiVersion", "GPU", "Vulkan Instance")):
            if l not in vlines:
                vlines.append(l[:240])
    gline = []
    for line in glx.splitlines():
        l = line.strip()
        if any(k in l for k in ("OpenGL renderer", "OpenGL vendor", "OpenGL version",
                                "OpenGL core profile", "OpenGL ES")):
            if l not in gline:
                gline.append(l[:240])
    pkgs = gpu.get("rpm_packages") or []
    wanted = [p for p in pkgs if any(t in p.lower() for t in (
        "mesa", "gamescope", "mangohud", "vulkan", "libdrm", "fex", "proton", "wine"))]
    return {
        "vulkan_lines": vlines[:12],
        "glx_lines": gline[:8],
        "rpm_packages": wanted[:30],
        "driver_links": gpu.get("driver_links"),
        "devfreq": gpu.get("devfreq"),
        "drm_version": gpu.get("drm_version"),
    }


def parse_machlator_perf(logs_dir):
    """Extract the latest Machlator GPU profile / RT / barrier / LRZ / shader stats."""
    logs_dir = Path(logs_dir)
    path = logs_dir / "machlator_run.log"
    if not path.is_file():
        return None
    lines = path.read_text(errors="replace").splitlines()
    out = {"frame_pacing": None, "frame_pacing_fps": None, "frame_pacing_gpu_ms": None,
           "driver_line": None, "gpu_timing": None, "gpu_profile": None,
           "gpu_top": [], "gpu_rt": [], "driver_stats": [], "mesa_warnings": [],
           "waits_passes": None, "barriers": None, "lrz_stencil": None, "visibility": None}
    for line in lines:
        if "Driver [system]:" in line or "Driver [" in line and "driverVersion=" in line:
            out["driver_line"] = line.split("] ", 2)[-1]
        elif "Frame pacing " in line:
            fp = line.split("] ", 2)[-1]
            out["frame_pacing"] = fp
            m_fps = re.search(r"\((\d+(?:\.\d+)?) fps", fp)
            if m_fps:
                out["frame_pacing_fps"] = float(m_fps.group(1))
            m_gpu = re.search(r"GPU busy \d+% \((\d+(?:\.\d+)?) ms/frame", fp)
            if m_gpu:
                out["frame_pacing_gpu_ms"] = float(m_gpu.group(1))
        elif "Waits/passes " in line:
            out["waits_passes"] = line.split("] ", 2)[-1]
        elif "Barriers 10" in line:
            out["barriers"] = line.split("] ", 2)[-1]
        elif "LRZ stencil 10" in line:
            out["lrz_stencil"] = line.split("] ", 2)[-1]
        elif "Visibility results 10" in line:
            out["visibility"] = line.split("] ", 2)[-1]
        elif "GPU timing " in line:
            out["gpu_timing"] = line.split("] ", 2)[-1]
            out["gpu_top"] = []
            out["gpu_rt"] = []
        elif "GPU profile per frame:" in line:
            out["gpu_profile"] = line.split("] ", 2)[-1]
        elif "  GPU top " in line:
            out["gpu_top"].append(line.split("] ", 2)[-1].strip())
        elif "  GPU rt " in line:
            out["gpu_rt"].append(line.split("] ", 2)[-1].strip())
        elif ("driver stats " in line or "IR dump " in line) and "mwpc=" in line:
            if len(out["driver_stats"]) < 24:
                out["driver_stats"].append(line.split("] ", 2)[-1].strip())
        elif "[I/MLR_MESA]   " in line and " x TU:" in line:
            if len(out["mesa_warnings"]) < 12:
                out["mesa_warnings"].append(line.split("] ", 2)[-1].strip())
    if not any(out.values()):
        return None
    return out


def parse_turnip_trace(logs_dir):
    """Summarize Mesa/Turnip u_trace start_render_pass / end_render_pass records."""
    path = Path(logs_dir) / "mesa_gpu_trace.txt"
    if not path.is_file():
        return None
    lines = path.read_text(errors="replace").splitlines()
    start_ns = None
    start_key = ""
    passes = {}
    total_passes = 0
    gmem_passes = 0
    sysmem_passes = 0
    total_ns = 0
    gmem_ns = 0
    sysmem_ns = 0

    def field(s, name):
        pat = name + "="
        b = s.find(pat)
        if b < 0:
            return ""
        b += len(pat)
        e = s.find(",", b)
        return s[b:] if e < 0 else s[b:e]

    def line_ns(s):
        m = re.match(r"^\s*(\d{10,})", s)
        return int(m.group(1)) if m else None

    for line in lines:
        if ": start_render_pass " in line:
            start_ns = line_ns(line)
            start_key = (f"{field(line, 'width')}x{field(line, 'height')} att={field(line, 'attachment_count')} "
                         f"depth={field(line, 'hasDepth')} B/px={field(line, 'clearCPP')}/"
                         f"{field(line, 'loadCPP')}/{field(line, 'storeCPP')} ubwc={field(line, 'ubwc')}")
        elif ": end_render_pass " in line:
            end_ns = line_ns(line)
            tiled = field(line, "tiledRender") == "true"
            reason = field(line, "forceRenderModeReason")
            lrz = field(line, "lrz")
            lrz_off = field(line, "lrzDisableReason")
            lrz_w_off = field(line, "lrzWriteDisableReason")
            draws = int(field(line, "drawCount") or "0")
            key = (f"{start_key or '?'} | {'GMEM' if tiled else 'sysmem'}"
                   + (f" ({reason})" if reason else "")
                   + f" | LRZ={lrz}"
                   + (f" off={lrz_off}" if lrz_off else "")
                   + (f" w_off={lrz_w_off}" if lrz_w_off else ""))
            rec = passes.setdefault(key, {"count": 0, "draws": 0, "gpu_ns": 0, "tiled": tiled})
            rec["count"] += 1
            rec["draws"] += draws
            total_passes += 1
            if tiled:
                gmem_passes += 1
            else:
                sysmem_passes += 1
            if start_ns is not None and end_ns is not None and 0 < end_ns - start_ns < 1_000_000_000:
                dt = end_ns - start_ns
                rec["gpu_ns"] += dt
                total_ns += dt
                if tiled:
                    gmem_ns += dt
                else:
                    sysmem_ns += dt
            start_ns = None
            start_key = ""
    if total_passes == 0:
        return None
    top = sorted(passes.items(), key=lambda kv: kv[1]["gpu_ns"], reverse=True)[:15]
    return {
        "total_passes": total_passes, "gmem_passes": gmem_passes, "sysmem_passes": sysmem_passes,
        "total_ms": total_ns / 1e6, "gmem_ms": gmem_ns / 1e6, "sysmem_ms": sysmem_ns / 1e6,
        "top_kinds": [{"key": k, "count": v["count"], "draws": v["draws"],
                       "total_ms": v["gpu_ns"] / 1e6,
                       "avg_ms": (v["gpu_ns"] / 1e6 / v["count"]) if v["count"] else 0.0}
                      for k, v in top],
    }


def read_log_warnings(logs_dir):
    logs_dir = Path(logs_dir)
    out = {"dmesg_count": 0, "dmesg_lines": [], "journal_count": 0, "journal_lines": [], "files": []}
    if not logs_dir.is_dir():
        return out
    out["files"] = sorted(p.name for p in logs_dir.iterdir() if p.is_file())
    pat_dmesg = re.compile(r"(msm|dpu|drm|gpu|iommu|smmu|kgsl|fault|error|fail|timeout|underrun|reset|warn)", re.I)
    skip_dmesg = ("dpu_crtc_get_intf_mode", "dpu_crtc_debugfs_state_show")
    dpath = logs_dir / "dmesg.txt"
    if dpath.exists():
        seen = set()
        for line in dpath.read_text(errors="replace").splitlines():
            if any(s in line for s in skip_dmesg):
                continue
            if pat_dmesg.search(line):
                key = line.strip()
                if key and key not in seen:
                    seen.add(key)
                    out["dmesg_lines"].append(key[:300])
        out["dmesg_count"] = len(out["dmesg_lines"])
        out["dmesg_lines"] = out["dmesg_lines"][-25:]
    pat_j = re.compile(r"(error|failed|fatal|segfault|segv|fex|proton|wine|vulkan|mesa|drm|gpu|hung|timeout)", re.I)
    skip_j = ("pam_systemd", "Failed to check if /run/user/0/bus", "perf_capture", "systemd-run")
    jpath = logs_dir / "journal_user.txt"
    if jpath.exists():
        seen = set()
        for line in jpath.read_text(errors="replace").splitlines():
            if any(s in line for s in skip_j):
                continue
            if pat_j.search(line):
                key = line.strip()
                if key and key not in seen:
                    seen.add(key)
                    out["journal_lines"].append(key[:300])
        out["journal_count"] = len(out["journal_lines"])
        out["journal_lines"] = out["journal_lines"][-20:]
    return out


def trans_residency(start, end):
    if not isinstance(start, dict) or not isinstance(end, dict) or not start or not end:
        return None
    freqs = sorted({int(k) for k in list(start) + list(end) if str(k).isdigit()})
    deltas = {}
    for f in freqs:
        a = start.get(str(f), start.get(f))
        b = end.get(str(f), end.get(f))
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b >= a:
            deltas[f] = b - a
    total = sum(deltas.values())
    if total <= 0:
        return None
    maxf = max(freqs)
    top = sorted(deltas.items(), key=lambda kv: kv[1], reverse=True)
    return {
        "window_ms": total,
        "top_states": [{"freq_mhz": f / 1e6, "time_ms": d, "pct": 100.0 * d / total}
                       for f, d in top if d > 0][:5],
        "max_freq_mhz": maxf / 1e6,
        "max_freq_pct": (100.0 * deltas.get(maxf, 0) / total),
    }


def fex_summary(ctx):
    fx = (ctx or {}).get("fex") or {}
    allinfo = fx.get("all_emu_info") or ""
    config_lines = []
    for line in allinfo.splitlines():
        l = line.strip()
        if any(t in l for t in ("TSO", "Memcpy", "Vector", "Half-barrier", "split-lock",
                                "Fault Granularity", "GPR memory", "Memcpy memory", "Memory atomics")):
            config_lines.append(l)
    return {
        "getconfig": fx.get("getconfig"),
        "version": fx.get("version"),
        "tso_emulation_info": fx.get("tso_emulation_info"),
        "config_lines": config_lines[:20],
        "config_files": list((fx.get("config_files") or {}).keys()),
        "app_config_env": fx.get("app_config_env"),
    }


def metric_mean(metrics, key):
    b = (metrics or {}).get(key)
    return b.get("mean") if isinstance(b, dict) else None


def compute_hints(meta, ctx, metrics, stack, planes, crtc, residency, warnings, mach_perf=None):
    hints = []
    fps = metric_mean(metrics, "fps")
    flips = metric_mean(metrics, "flips_per_s")
    game_gpu = metric_mean(metrics, "game_gpu_ms_s")
    game_cpu = metric_mean(metrics, "game_cpu_cores")
    gs_gpu = metric_mean(metrics, "gamescope_gpu_ms_s")
    gs_cpu = metric_mean(metrics, "gamescope_cpu_cores")
    ma_gpu = metric_mean(metrics, "mangoapp_gpu_ms_s")
    ma_cpu = metric_mean(metrics, "mangoapp_cpu_cores")
    xw_gpu = metric_mean(metrics, "xwayland_gpu_ms_s")
    sw_gpu = metric_mean(metrics, "steamwebhelper_gpu_ms_s")
    cpu_count = (ctx or {}).get("cpu_count") or 8
    total_gpu = sum(v for v in (game_gpu, gs_gpu, ma_gpu, xw_gpu, sw_gpu) if isinstance(v, (int, float)))
    total_cpu = sum(v for v in (game_cpu, gs_cpu, ma_cpu,
                                metric_mean(metrics, "xwayland_cpu_cores"),
                                metric_mean(metrics, "steamwebhelper_cpu_cores"))
                    if isinstance(v, (int, float)))
    if fps is not None:
        hints.append(f"Frame rate: {fps:.1f} FPS mean (min {metrics['fps']['min']:.1f}, max {metrics['fps']['max']:.1f}); "
                     f"DRM flips/s mean {fmt_num(flips, 1)}.")
    real_fps = (mach_perf or {}).get("frame_pacing_fps")
    if isinstance(real_fps, (int, float)) and isinstance(fps, (int, float)) and fps - real_fps > 2.5:
        hints.append(f"CAVEAT: gamescope stats.pipe ({fps:.1f} FPS) over-reports true game present rate "
                     f"({real_fps:.2f} FPS in Machlator Frame pacing, +{fps - real_fps:.1f} FPS) because "
                     f"mangoapp's standalone DRM overlay commits are counted by gamescope; trust the game/runtime FPS "
                     f"counter or turn MangoHud off when comparing FPS.")
    if isinstance(game_gpu, (int, float)):
        frac = game_gpu / 10.0
        hints.append(f"Game GPU work: {game_gpu:.1f} ms/s = {frac:.1f}% of wall time "
                     f"(1000 ms/s = one fully busy GPU).")
    if isinstance(total_gpu, (int, float)) and game_gpu is not None:
        others = total_gpu - game_gpu
        hints.append(f"All tracked GPU clients: {total_gpu:.1f} ms/s "
                     f"(non-game: {others:.1f} ms/s; gamescope {fmt_num(gs_gpu, 2)}, "
                     f"Xwayland {fmt_num(xw_gpu, 2)}, mangoapp {fmt_num(ma_gpu, 2)} ms/s).")
    if isinstance(game_cpu, (int, float)):
        hints.append(f"Game CPU: {game_cpu:.2f} cores of {cpu_count} "
                     f"(all tracked clients {total_cpu:.2f} cores).")
    if stack and stack.get("fex"):
        hints.append("Stack includes FEX x86 translation (see context.json fex / game procs maps). "
                     "CPU spent in FEX/game threads is emulation + guest work.")
        if isinstance(game_cpu, (int, float)) and isinstance(game_gpu, (int, float)):
            if game_cpu >= max(2.0, cpu_count * 0.5) and game_gpu < 750:
                hints.append("Likely CPU/FEX-bound: game CPU is high while GPU time is below ~75% of wall; "
                             "inspect top game threads (wchan, comm) and FEX/TSO config.")
            elif game_gpu >= 850:
                hints.append("Likely GPU-bound even with FEX: GPU clients approach 100% of wall; "
                             "look at game render cost / Mesa-Turnip / resolution before blaming FEX.")
    elif stack and stack.get("machlator"):
        hints.append("Stack is Machlator (Metal->Vulkan); look at Machlator perf logs and Turnip/Vulkan.")
    elif stack and stack.get("native"):
        hints.append("Stack classified native (no FEX/Wine/Machlator markers in process tree).")
    if isinstance(gs_gpu, (int, float)) and gs_gpu > 1.0:
        hints.append(f"Gamescope is doing GPU work ({gs_gpu:.2f} ms/s): composition path is active; "
                     f"check planes/format/UBWC and whether direct scanout is possible.")
    elif isinstance(gs_gpu, (int, float)):
        hints.append(f"Gamescope GPU work is ~{gs_gpu:.2f} ms/s (expected for direct scanout).")
    if ma_gpu is not None or ma_cpu is not None:
        if (ma_gpu or 0) > 0.05 or (ma_cpu or 0) > 0.05:
            hints.append(f"MangoHud/mangoapp active: GPU {fmt_num(ma_gpu, 2)} ms/s, CPU {fmt_num(ma_cpu, 3)} cores; "
                         f"overlay cost is included above.")
        else:
            hints.append("MangoHud/mangoapp present but idle (near-zero GPU/CPU in this window).")
    extra = metric_mean(metrics, "extra_flips_per_s")
    if isinstance(extra, (int, float)) and abs(extra) > 2.0:
        hints.append(f"DRM commit rate differs from reported FPS by {extra:+.1f}/s: "
                     f"extra standalone flips (overlay/placeholder/compositor) may be consuming vblanks.")
    if isinstance(game_gpu, (int, float)) and isinstance(game_cpu, (int, float)) and game_gpu < 600 and game_cpu < 1.5:
        hints.append("Neither GPU nor game CPU is near saturation: suspect app pacing/sync, vsync/fps cap, "
                     "loading/shader compile, or compositor scheduling; inspect thread wchans and per-second samples.")
    if planes:
        hints.append(f"Active DRM planes: {len(planes)} — " + "; ".join(
            f"{p.get('name')}/{p.get('fmt')}/{p.get('size')}/{p.get('mod')}/rot{p.get('rot')}/{p.get('sspp')}"
            for p in planes[:4]))
    if crtc:
        hints.append(f"DPU crtc: core_clk {fmt_num((crtc.get('core_clk_rate') or 0) / 1e6, 1)} MHz, "
                     f"bw_ctl {crtc.get('bw_ctl_kb_s')} kB/s, max_per_pipe_ib {crtc.get('max_per_pipe_ib')}.")
    if residency:
        states = ", ".join(f"{s['freq_mhz']:.0f}MHz {s['pct']:.1f}%" for s in residency.get("top_states", []))
        hints.append(f"GPU frequency residency in window: {states} (max state {residency.get('max_freq_pct', 0):.1f}%).")
    if warnings and warnings.get("dmesg_count"):
        hints.append(f"dmesg has {warnings['dmesg_count']} GPU/DRM-related lines — see report log section and logs/dmesg.txt.")
    return hints


def analyze_snapshot(snap_dir, meta, session_ctx):
    snap_dir = Path(snap_dir)
    snap_id = snap_dir.name
    status = load_json(snap_dir / "status.json", {}) or {}
    ctx = load_json(snap_dir / "context.json", {}) or {}
    if not ctx:
        ctx = session_ctx or {}
    samples = load_ndjson(snap_dir / "samples.ndjson")
    start = load_json(snap_dir / "dump_start.json", {}) or {}
    end = load_json(snap_dir / "dump_end.json", {}) or {}
    metrics = sample_metrics(samples)
    top_procs, top_threads = top_processes_and_threads(samples)
    game_ctx = ctx.get("game") or {}
    stack = game_ctx.get("stack") or {}
    if (not stack or not stack.get("kinds")) and samples:
        stack = ((samples[-1].get("game") or {}).get("stack")) or stack
    main_pid = game_ctx.get("main_pid")
    main_proc = None
    if main_pid is not None:
        main_proc = (game_ctx.get("procs") or {}).get(str(main_pid))
    if not main_proc:
        for p in (game_ctx.get("procs") or {}).values():
            if p:
                main_proc = p
                break
    game_exec = {}
    if main_proc:
        maps_libs = main_proc.get("maps_libs") or []
        game_exec = {
            "pid": main_proc.get("pid"), "comm": main_proc.get("comm"),
            "exe": main_proc.get("exe"), "cmdline": main_proc.get("cmdline"),
            "env": main_proc.get("environ_filtered"),
            "maps_count": len(maps_libs),
            "vulkan_icds": [m for m in maps_libs if "vulkan" in m.lower() or "freedreno" in m.lower()][:6],
            "drm_clients": main_proc.get("drm_clients"),
        }
    driver = extract_driver(ctx)
    warnings = read_log_warnings(snap_dir / "logs")
    mach_perf = parse_machlator_perf(snap_dir / "logs")
    tu_trace = parse_turnip_trace(snap_dir / "logs")
    residency = trans_residency(start.get("trans_stat"), end.get("trans_stat"))
    planes = end.get("planes") or start.get("planes") or []
    crtc = end.get("crtc_state_parsed") or start.get("crtc_state_parsed") or {}
    ic = end.get("interconnect_parsed") or start.get("interconnect_parsed") or {}
    fex = fex_summary(ctx)
    hints = compute_hints(meta, ctx, metrics, stack, planes, crtc, residency, warnings, mach_perf=mach_perf)
    return {
        "snapshot_id": snap_id,
        "label": status.get("label") or "",
        "state": status.get("state") or ("done" if samples else "unknown"),
        "seconds": status.get("seconds") or len(samples),
        "sample_count": len(samples),
        "started": status.get("started"),
        "finished": status.get("finished"),
        "metrics": metrics,
        "top_game_procs": top_procs,
        "top_threads": top_threads,
        "stack": stack,
        "game_exec": game_exec,
        "driver": driver,
        "fex": fex,
        "residency": residency,
        "planes": planes,
        "crtc": crtc,
        "interconnect": ic,
        "warnings": warnings,
        "machlator_perf": mach_perf,
        "turnip_trace": tu_trace,
        "hints": hints,
        "atoms": (samples[-1].get("atoms") if samples else None),
        "drm_debug_dir": ctx.get("drm_debug_dir"),
        "crtc_name": ctx.get("crtc"),
        "context_pids": ctx.get("pids"),
    }


def render_snapshot_section(snap):
    m = snap.get("metrics") or {}
    lines = []
    lines.append(f"## Snapshot `{snap.get('snapshot_id')}` ({snap.get('label')}, {snap.get('seconds')} s, "
                 f"{snap.get('sample_count')} samples)")
    lines.append("")
    lines.append("### Metrics (mean / min / max)")
    rows = [
        ("FPS (gamescope stats.pipe)", "fps", 1),
        ("DRM flips/s", "flips_per_s", 1),
        ("extra flips/s (flips - fps)", "extra_flips_per_s", 2),
        ("Game GPU ms/s", "game_gpu_ms_s", 1),
        ("Game GPU Mcyc/s", "game_gpu_mcyc_s", 1),
        ("Game CPU cores", "game_cpu_cores", 2),
        ("Game RSS MB", "game_rss_mb", 0),
        ("gamescope GPU ms/s", "gamescope_gpu_ms_s", 2),
        ("gamescope CPU cores", "gamescope_cpu_cores", 3),
        ("mangoapp GPU ms/s", "mangoapp_gpu_ms_s", 2),
        ("mangoapp CPU cores", "mangoapp_cpu_cores", 3),
        ("Xwayland GPU ms/s", "xwayland_gpu_ms_s", 2),
        ("Xwayland CPU cores", "xwayland_cpu_cores", 3),
        ("steamwebhelper GPU ms/s", "steamwebhelper_gpu_ms_s", 2),
        ("steamwebhelper CPU cores", "steamwebhelper_cpu_cores", 3),
        ("GPU freq MHz", "gpu_freq_mhz", 0),
        ("DPU core clock MHz", "core_clk_rate_mhz", 1),
        ("interconnect llcc avg", "ic_llcc_avg", 0),
        ("interconnect display avg", "ic_disp_avg", 0),
        ("interconnect GPU avg", "ic_gpu_avg", 0),
        ("CPU temp C", "cpu_temp_c", 1),
        ("GPU temp C", "gpu_temp_c", 1),
        ("battery power W", "battery_power_w", 2),
    ]
    lines.append("| metric | mean | min | max |")
    lines.append("| --- | ---: | ---: | ---: |")
    for label, key, nd in rows:
        b = m.get(key)
        if not b:
            continue
        lines.append(f"| {label} | {b['mean']:.{nd}f} | {b['min']:.{nd}f} | {b['max']:.{nd}f} |")
    lines.append("")
    procs = snap.get("top_game_procs") or []
    if procs:
        lines.append("### Top game processes (by GPU time)")
        lines.append("")
        lines.append("| pid | comm | GPU ms/s | CPU ms/s |")
        lines.append("| ---: | --- | ---: | ---: |")
        for p in procs[:10]:
            lines.append(f"| {p.get('pid')} | {p.get('comm')} | "
                         f"{fmt_num(p.get('gpu_ms_s_mean'), 1)} | {fmt_num(p.get('cpu_ms_s_mean'), 1)} |")
        lines.append("")
    th = snap.get("top_threads") or {}
    if th.get("game"):
        lines.append("### Top game threads (by CPU)")
        lines.append("")
        lines.append("| pid | tid | comm | CPU ms/s | wchan | policy | nice |")
        lines.append("| ---: | ---: | --- | ---: | --- | ---: | ---: |")
        for t in th["game"][:10]:
            lines.append(f"| {t.get('pid')} | {t.get('tid')} | {t.get('comm')} | "
                         f"{fmt_num(t.get('cpu_ms_s_mean'), 1)} | {t.get('wchan') or '-'} | "
                         f"{t.get('policy')} | {t.get('nice')} |")
        lines.append("")
    for grp in ("gamescope", "mangoapp"):
        if th.get(grp):
            lines.append(f"### Top {grp} threads (by CPU)")
            lines.append("")
            lines.append("| pid | tid | comm | CPU ms/s | wchan |")
            lines.append("| ---: | ---: | --- | ---: | --- |")
            for t in th[grp][:6]:
                lines.append(f"| {t.get('pid')} | {t.get('tid')} | {t.get('comm')} | "
                             f"{fmt_num(t.get('cpu_ms_s_mean'), 1)} | {t.get('wchan') or '-'} |")
            lines.append("")
    planes = snap.get("planes") or []
    lines.append("### DRM / DPU state (snapshot dump)")
    lines.append("")
    if planes:
        lines.append("| plane | fb | fmt | size | modifier | rot | z | stage | sspp | color-pipe | pos | allocated_by |")
        lines.append("| --- | ---: | --- | --- | --- | ---: | ---: | ---: | --- | ---: | --- | --- |")
        for p in planes:
            lines.append(f"| {p.get('name')} | {p.get('fb')} | {p.get('fmt')} | {p.get('size')} | "
                         f"{p.get('mod')} | {p.get('rot')} | {p.get('zpos')} | {p.get('stage')} | "
                         f"{p.get('sspp')} | {p.get('cp')} | {p.get('crtc_pos')} | {p.get('allocated_by')} |")
    else:
        lines.append("- no DRM plane information captured")
    crtc = snap.get("crtc") or {}
    ic = snap.get("interconnect") or {}
    lines.append("")
    lines.append(f"- crtc core clock: {fmt_num((crtc.get('core_clk_rate') or 0) / 1e6, 1)} MHz; "
                 f"bw_ctl={crtc.get('bw_ctl_kb_s')} kB/s; max_per_pipe_ib={crtc.get('max_per_pipe_ib')}")
    lines.append(f"- interconnect: llcc avg/peak {ic.get('llcc_avg')}/{ic.get('llcc_peak')}; "
                 f"display {ic.get('disp_avg')}/{ic.get('disp_peak')}; GPU {ic.get('gpu_avg')}/{ic.get('gpu_peak')}")
    res = snap.get("residency")
    if res:
        lines.append("- GPU frequency residency: " + ", ".join(
            f"{s['freq_mhz']:.0f} MHz {s['pct']:.1f}%" for s in res.get("top_states", [])))
    lines.append("")
    w = snap.get("warnings") or {}
    lines.append("### Logs")
    lines.append("")
    lines.append(f"- log files: {', '.join(w.get('files') or []) or '(none)'}")
    lines.append(f"- dmesg GPU/DRM-related lines: {w.get('dmesg_count', 0)}")
    for line in (w.get("dmesg_lines") or [])[-10:]:
        lines.append(f"  - `{line}`")
    lines.append(f"- journal interesting lines: {w.get('journal_count', 0)}")
    for line in (w.get("journal_lines") or [])[-8:]:
        lines.append(f"  - `{line}`")
    lines.append("")
    lines.append("### Bottleneck hints")
    lines.append("")
    for h in snap.get("hints") or []:
        lines.append(f"- {h}")
    lines.append("")
    mp = snap.get("machlator_perf")
    if mp:
        lines.append("### Machlator GPU / runtime counters (latest 10 s window)")
        lines.append("")
        for k in ("driver_line", "frame_pacing", "gpu_timing", "gpu_profile", "waits_passes", "barriers", "lrz_stencil", "visibility"):
            if mp.get(k):
                lines.append(f"- `{mp[k]}`")
        if mp.get("mesa_warnings"):
            lines.append("- Turnip/Mesa driver warnings (`MLR_MESA`):")
            for row in mp["mesa_warnings"][-6:]:
                lines.append(f"  - `{row}`")
        if mp.get("gpu_top"):
            lines.append("- Top GPU units:")
            for row in mp["gpu_top"][:12]:
                lines.append(f"  - `{row}`")
        if mp.get("gpu_rt"):
            lines.append("- Top render targets:")
            for row in mp["gpu_rt"][:8]:
                lines.append(f"  - `{row}`")
        if mp.get("driver_stats"):
            lines.append("- Driver shader stats (`ir3`):")
            for row in mp["driver_stats"][:12]:
                lines.append(f"  - `{row}`")
        lines.append("")
    tt = snap.get("turnip_trace")
    if tt:
        lines.append("### Turnip render-pass trace (`u_trace`)")
        lines.append("")
        lines.append(f"- Passes: {tt['total_passes']} total ({tt['gmem_passes']} GMEM / {tt['sysmem_passes']} sysmem); "
                     f"timed {tt['total_ms']:.1f} ms ({tt['gmem_ms']:.1f} ms GMEM / {tt['sysmem_ms']:.1f} ms sysmem)")
        for k in tt.get("top_kinds") or []:
            lines.append(f"  - `{k['total_ms']:.1f} ms` ({k['count']}x, avg {k['avg_ms']:.2f} ms, {k['draws']} draws): `{k['key']}`")
        lines.append("")
    return lines


def render_report(summary):
    meta = summary.get("meta") or {}
    snaps = summary.get("snapshots") or []
    sess = summary.get("session") or {}
    lines = []
    lines.append(f"# Performance capture — {meta.get('app_name')} (appid {meta.get('appid')}) "
                 f"on {meta.get('host')}")
    lines.append("")
    lines.append(f"- Session: `{meta.get('session')}` (started {meta.get('started_utc')}, "
                 f"build {meta.get('buildid')}, install `{meta.get('install_dir')}`)")
    lines.append(f"- Captured: {summary.get('generated')}")
    lines.append(f"- Logger samples: {sess.get('sample_count', 0)}; snapshots: {len(snaps)}")
    lines.append("")
    env_snap = snaps[-1] if snaps else {}
    stack = env_snap.get("stack") or {}
    lines.append("## Environment & stack")
    lines.append("")
    lines.append(f"- Stack: **{stack.get('summary', 'unknown')}** (kinds: {', '.join(stack.get('kinds') or [])})")
    ge = env_snap.get("game_exec") or {}
    if ge:
        lines.append(f"- Main game process: pid {ge.get('pid')}, comm `{ge.get('comm')}`, "
                     f"exe `{ge.get('exe')}`, mapped libs {ge.get('maps_count')}")
        if ge.get("cmdline"):
            lines.append(f"- Command line: `{' '.join(ge['cmdline'])[:600]}`")
        if ge.get("vulkan_icds"):
            lines.append("- Game-mapped Vulkan/Turnip libs: " + ", ".join(f"`{m}`" for m in ge["vulkan_icds"]))
        env = ge.get("env") or {}
        picked = {k: v for k, v in env.items() if k.startswith((
            "FEX_", "MESA_", "TU_", "VK_", "DXVK_", "VKD3D_", "PROTON", "WINE", "STEAM_COMPAT",
            "MACHLATOR_", "MLR_", "LD_PRELOAD", "LD_LIBRARY_PATH", "MANGOHUD"))}
        if picked:
            lines.append("- Game env highlights:")
            for k in sorted(picked)[:20]:
                lines.append(f"  - `{k}={picked[k]}`")
    drv = env_snap.get("driver") or {}
    if drv.get("vulkan_lines"):
        lines.append("- Vulkan:")
        for l in drv["vulkan_lines"][:8]:
            lines.append(f"  - `{l}`")
    if drv.get("glx_lines"):
        lines.append("- OpenGL:")
        for l in drv["glx_lines"][:5]:
            lines.append(f"  - `{l}`")
    if drv.get("rpm_packages"):
        lines.append("- Packages: " + ", ".join(f"`{p}`" for p in drv["rpm_packages"][:15]))
    if drv.get("drm_version"):
        lines.append(f"- DRM: {drv['drm_version']}")
    fex = env_snap.get("fex") or {}
    if stack.get("fex"):
        lines.append(f"- FEX: getconfig `{fex.get('getconfig')}`, version `{fex.get('version')}`, "
                     f"config files {fex.get('config_files')}")
        for l in (fex.get("config_lines") or [])[:10]:
            lines.append(f"  - `{l}`")
    atoms = env_snap.get("atoms") or {}
    if atoms:
        lines.append("- Gamescope atoms: " + ", ".join(
            f"{k}={atoms.get(k)}" for k in ("GAMESCOPE_FOCUSED_APP", "GAMESCOPE_FPS_LIMIT",
                                           "GAMESCOPE_DISPLAY_HDR_ENABLED",
                                           "GAMESCOPE_COMPOSITE_FORCE")
            if atoms.get(k) is not None))
    lines.append("")
    for snap in snaps:
        lines.extend(render_snapshot_section(snap))
    lines.append("## How to read this")
    lines.append("")
    lines.append("- **GPU time (`drm-fdinfo`)**: `game.gpu_ms_s` / 1000 is the fraction of wall time the GPU "
                 "spent on the game; 1000 ms/s = one fully busy GPU. Sum all tracked clients to see whether "
                 "the GPU is saturated. Per-process attribution separates game vs gamescope vs mangoapp/Xwayland.")
    lines.append("- **App vs FEX vs driver**: high game CPU cores with low GPU time points at CPU/app/FEX; "
                 "GPU near 1000 ms/s points at render cost or Mesa/Turnip; low both suggests pacing/sync/vsync "
                 "or shader/loading stalls (see top thread `wchan` and per-second `samples.ndjson`).")
    lines.append("- **FEX**: stack `fex` means x86 translation is in the chain (see `context.json` `fex`, "
                 "process maps, `FEX_*` env). TSO config is in `fex.config_lines`.")
    lines.append("- **Mesa/DRM**: check `dmesg.txt`/`journal_*.txt`, `dump_end.json` planes "
                 "(fmt/modifier/rotation/sspp/allocated_by), `core_clk_rate`, `bw_ctl`, interconnect votes, "
                 "and GPU frequency residency (`trans_stat` deltas).")
    lines.append("- **Compositor/overlay**: `gamescope_gpu_ms_s`, `mangoapp_*`, extra `flips_per_s - fps`, "
                 "and whether game plane is direct scanout vs composite.")
    lines.append("")
    lines.append("## Raw files")
    lines.append("")
    lines.append("- `context.json`, `meta.json`, `samples.ndjson`, `logger.json`, `logs/`")
    lines.append("- `snapshots/<id>/{context.json,dump_start.json,dump_end.json,samples.ndjson,summary.json,logs/}`")
    lines.append("- `summary.json` (machine-readable numbers)")
    lines.append("")
    return "\n".join(lines)


def analyze_session(local_dir):
    local_dir = Path(local_dir)
    meta = load_json(local_dir / "meta.json", {}) or {}
    session_ctx = load_json(local_dir / "context.json", {}) or {}
    session_samples = load_ndjson(local_dir / "samples.ndjson")
    snaps = []
    sdir = local_dir / "snapshots"
    if sdir.is_dir():
        for d in sorted(p for p in sdir.iterdir() if p.is_dir()):
            snaps.append(analyze_snapshot(d, meta, session_ctx))
    summary = {
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "meta": meta,
        "session": {"sample_count": len(session_samples),
                    "metrics": sample_metrics(session_samples)},
        "snapshots": snaps,
        "local_dir": str(local_dir),
    }
    (local_dir / "summary.json").write_text(json.dumps(summary, indent=1))
    (local_dir / "report.md").write_text(render_report(summary))
    return summary


def print_report_brief(summary, local_dir):
    meta = summary.get("meta") or {}
    print(f"  game: {meta.get('app_name')} (appid {meta.get('appid')}, build {meta.get('buildid')})")
    snaps = summary.get("snapshots") or []
    if not snaps:
        print("  note: no snapshots were captured; only the continuous logger samples are in the session")
        return
    for snap in snaps:
        m = snap.get("metrics") or {}
        stack = (snap.get("stack") or {}).get("summary")
        print(f"  snapshot {snap.get('snapshot_id')}: stack={stack} "
              f"fps={fmt_num(metric_mean(m, 'fps'), 1)} "
              f"game_gpu={fmt_num(metric_mean(m, 'game_gpu_ms_s'), 1)}ms/s "
              f"game_cpu={fmt_num(metric_mean(m, 'game_cpu_cores'), 2)}c "
              f"gamescope_gpu={fmt_num(metric_mean(m, 'gamescope_gpu_ms_s'), 2)}ms/s")
        for h in (snap.get("hints") or [])[:6]:
            print(f"    - {h}")


def main():
    ap = argparse.ArgumentParser(description="Capture generic Steam-game performance data on a remote target")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("input", help="send scripted gamepad/key button presses on the target (e.g. skip menus to gameplay)")
    p.add_argument("--host", default=None)
    p.add_argument("--button", default="a", help="button name: a/b/x/y/lb/rb/start/select/r3/l3/up/down/left/right/enter/space/esc")
    p.add_argument("--count", type=int, default=1, help="number of presses")
    p.add_argument("--interval", type=float, default=1.0, help="seconds between press starts")
    p.add_argument("--hold", type=float, default=0.08, help="button hold duration in seconds")
    p.add_argument("--delay", type=float, default=0.0, help="initial sleep before first press")
    p.add_argument("--script", default=None, help="comma-separated sequence, e.g. 'sleep:10,press:a:15:1.0'")
    p.add_argument("--device", default=None, help="explicit /dev/input/eventN path")
    p.set_defaults(func=cmd_input)
    p = sub.add_parser("resolve", help="resolve a Steam game name/appid on the target")
    p.add_argument("--app", required=True)
    p.add_argument("--host", default=DEFAULT_HOST)
    p.set_defaults(func=cmd_resolve)
    p = sub.add_parser("start", help="launch the game and start the background logger")
    p.add_argument("--app", required=True)
    p.add_argument("--host", default=DEFAULT_HOST)
    p.add_argument("--attach", action="store_true", help="do not launch via Steam; attach to an already running game")
    p.add_argument("--wait", type=int, default=0, help="seconds to wait for the game process to appear")
    p.add_argument("--gpu-profile", action="store_true",
                   help="temporarily enable MACHLATOR_PERF_DIAG=1 (per-pass GPU timestamps + ir3 shader stats; restored on stop)")
    p.add_argument("--turnip-trace", action="store_true",
                   help="temporarily enable Turnip render-pass u_trace (GMEM vs sysmem + LRZ reasons; restored on stop)")
    p.add_argument("--env", action="append", default=[],
                   help="temporary KEY=VAL env override in /etc/armada/game-tweaks.json (KEY= removes; restored on stop)")
    p.add_argument("--turnip-driver", default=None,
                   help="temporary turnipDriver override in /etc/armada/game-tweaks.json (e.g. stable, user:armada-turnip, user:gungnir)")
    p.set_defaults(func=cmd_start)
    p = sub.add_parser("status", help="show logger/game/snapshot state")
    p.add_argument("--session")
    p.add_argument("--host")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)
    p = sub.add_parser("snapshot", help="capture a rich busy-scene window")
    p.add_argument("--session")
    p.add_argument("--host")
    p.add_argument("--label", default="busy")
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument("--wait", action="store_true")
    p.add_argument("--wait-to-capture", action="store_true",
                   help="wait until the controller's right-stick button (R3) is pressed before starting "
                        "the capture (lets the player set up a high-stress scene, then trigger it)")
    p.add_argument("--wait-button", default="r3",
                   help="evdev button name to wait for with --wait-to-capture (default: r3 / right-stick)")
    p.add_argument("--wait-timeout", type=float, default=0.0,
                   help="max seconds to wait for the trigger button with --wait-to-capture "
                        "(0 = until triggered or session stop)")
    p.set_defaults(func=cmd_snapshot)
    p = sub.add_parser("stop", help="stop the logger, pull artifacts and write the report")
    p.add_argument("--session")
    p.add_argument("--host")
    p.add_argument("--wait", type=int, default=90)
    p.add_argument("--cleanup-remote", action="store_true")
    p.set_defaults(func=cmd_stop)
    args = ap.parse_args()
    r = args.func(args)
    sys.exit(r or 0)


if __name__ == "__main__":
    main()










