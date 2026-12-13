//! Phase 1.6: measure and report what a launch costs.
//!
//! Everything here is std-only and reads `/proc`, `/sys` and (optionally) a
//! MangoHud CSV at 1 Hz. The plan lives in doc/plans/measure.md; the short
//! version:
//!
//! * one sampler driven by the existing supervisor loop (no extra thread);
//! * per-process CPU/RSS/PSS/IO, system CPU/PSI, temperatures, power and FPS;
//! * a per-second CSV (`last.csv`), a short text summary on exit and the same
//!   summary as JSON with `--json`;
//! * `nativizer report` re-prints the last report.
//!
//! Nothing in here may fail a launch: missing sensors become warnings.

use std::collections::{HashMap, VecDeque};
use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const SIGTERM: i32 = 15;
const SIGINT: i32 = 2;
const SIGHUP: i32 = 1;
pub(crate) const SIGKILL: i32 = 9;
const SC_CLK_TCK: i32 = 2;
const SC_PAGESIZE: i32 = 30;
const RING_CAP: usize = 3600;
const CHECKPOINT_EVERY: Duration = Duration::from_secs(15);
const MANGOHUD_WAIT: Duration = Duration::from_secs(5);

static STOP_SIGNAL: AtomicI32 = AtomicI32::new(0);

extern "C" {
    fn signal(sig: i32, handler: extern "C" fn(i32)) -> usize;
    fn kill(pid: i32, sig: i32) -> i32;
    fn sysconf(name: i32) -> i64;
}

extern "C" fn on_stop(sig: i32) {
    STOP_SIGNAL.store(sig, Ordering::SeqCst);
}

/// Installs the stop handlers once. The supervisor polls [`stop_signal`].
pub(crate) fn install_stop_handlers() {
    unsafe {
        for sig in [SIGHUP, SIGINT, SIGTERM] {
            signal(sig, on_stop);
        }
    }
}

pub(crate) fn stop_signal() -> Option<i32> {
    match STOP_SIGNAL.load(Ordering::SeqCst) {
        0 => None,
        sig => Some(sig),
    }
}

pub(crate) fn terminate_child(pid: u32, sig: i32) {
    if pid > 0 {
        unsafe {
            kill(pid as i32, sig);
        }
    }
}

pub(crate) const ENV_MEASURE: &str = "NATIVIZER_MEASURE";
pub(crate) const ENV_JSON: &str = "NATIVIZER_JSON";
pub(crate) const ENV_OBSERVE: &str = "NATIVIZER_OBSERVE";
pub(crate) const ENV_IGNORE_START: &str = "NATIVIZER_IGNORE_START";
pub(crate) const ENV_INTERVAL: &str = "NATIVIZER_MEASURE_INTERVAL";
pub(crate) const ENV_FPS: &str = "NATIVIZER_FPS";
pub(crate) const ENV_FPS_MARKER: &str = "NATIVIZER_FPS_MARKER";
pub(crate) const ENV_REPORT_DIR: &str = "NATIVIZER_REPORT_DIR";
pub(crate) const ENV_MANGOHUD_LIB: &str = "NATIVIZER_MANGOHUD_LIB";
pub(crate) const ENV_MANGOHUD_INTERVAL: &str = "NATIVIZER_MANGOHUD_LOG_INTERVAL_MS";
pub(crate) const ENV_NO_MANGOHUD: &str = "NATIVIZER_NO_MANGOHUD";
pub(crate) const ENV_GAMESCOPE_STATS: &str = "NATIVIZER_GAMESCOPE_STATS";
pub(crate) const ENV_STEAM_STUB: &str = "NATIVIZER_STEAM_STUB";
pub(crate) const ENV_FEX_DEBUG: &str = "NATIVIZER_FEX_DEBUG";
pub(crate) const ENV_FEX_TEST: &str = "NATIVIZER_FEX_TEST";
pub(crate) const ENV_VERBOSE: &str = "NATIVIZER_MEASURE_VERBOSE";

use crate::fex::FexTest;

use std::os::unix::fs::OpenOptionsExt;

/// `O_NONBLOCK`: gamescope's stats pipe must never block the supervisor.
const O_NONBLOCK: i32 = 0o4000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum FpsMode {
    Auto,
    Gamescope,
    Mangohud,
    Marker,
    Off,
}

impl FpsMode {
    fn parse(value: &str) -> Option<FpsMode> {
        match value.trim().to_ascii_lowercase().as_str() {
            "auto" => Some(FpsMode::Auto),
            "gamescope" | "gamescope-stats" | "stats" | "stats-pipe" => Some(FpsMode::Gamescope),
            "mangohud" | "mango" => Some(FpsMode::Mangohud),
            "marker" => Some(FpsMode::Marker),
            "off" | "none" | "0" => Some(FpsMode::Off),
            _ => None,
        }
    }

    fn as_str(self) -> &'static str {
        match self {
            FpsMode::Auto => "auto",
            FpsMode::Gamescope => "gamescope",
            FpsMode::Mangohud => "mangohud",
            FpsMode::Marker => "marker",
            FpsMode::Off => "off",
        }
    }
}

fn clamp_interval(value: Duration) -> Duration {
    let secs = value.as_secs_f64().clamp(0.25, 60.0);
    Duration::from_secs_f64(secs)
}

fn env_bool(name: &str) -> Option<bool> {
    match env::var(name).ok()?.trim().to_ascii_lowercase().as_str() {
        "1" | "true" | "yes" | "on" => Some(true),
        "0" | "false" | "no" | "off" => Some(false),
        _ => None,
    }
}

fn env_secs(name: &str) -> Option<Duration> {
    let value: f64 = env::var(name).ok()?.trim().parse().ok()?;
    if value.is_finite() && value >= 0.0 {
        Some(Duration::from_secs_f64(value))
    } else {
        None
    }
}

fn invalid(message: String) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}

fn now_epoch() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

#[derive(Debug, Clone)]
pub(crate) struct Options {
    pub(crate) enabled: bool,
    pub(crate) json: bool,
    pub(crate) observe: bool,
    pub(crate) ignore_start: Duration,
    pub(crate) interval: Duration,
    pub(crate) fps: FpsMode,
    pub(crate) fps_marker: Option<String>,
    pub(crate) report_dir: Option<PathBuf>,
    pub(crate) verbose: bool,
    /// Replace the game's Steamworks JNI with the local no-op stub.
    pub(crate) steam_stub: bool,
    /// Force FEX observation and capture FEX/game logs plus metadata.
    pub(crate) fex_debug: bool,
    /// Isolation override applied to that capture (none/jit/tso/thunks).
    pub(crate) fex_test: FexTest,
}

impl Default for Options {
    fn default() -> Options {
        Options {
            enabled: true,
            json: false,
            observe: false,
            ignore_start: Duration::from_secs(10),
            interval: Duration::from_secs(1),
            fps: FpsMode::Auto,
            fps_marker: None,
            report_dir: None,
            verbose: false,
            steam_stub: false,
            fex_debug: false,
            fex_test: FexTest::None,
        }
    }
}

impl Options {
    /// Defaults, overlaid with the `NATIVIZER_*` environment.
    pub(crate) fn from_env() -> Options {
        let mut opts = Options::default();
        if let Some(value) = env_bool(ENV_MEASURE) {
            opts.enabled = value;
        }
        if let Some(value) = env_bool(ENV_JSON) {
            opts.json = value;
        }
        if let Some(value) = env_bool(ENV_OBSERVE) {
            opts.observe = value;
        }
        if let Some(value) = env_bool(ENV_VERBOSE) {
            opts.verbose = value;
        }
        if let Some(value) = env_bool(ENV_STEAM_STUB) {
            opts.steam_stub = value;
        }
        if let Some(value) = env_bool(ENV_FEX_DEBUG) {
            opts.fex_debug = value;
            if !value {
                opts.fex_test = FexTest::None;
            }
        }
        if let Ok(value) = env::var(ENV_FEX_TEST) {
            if let Some(test) = FexTest::parse(&value) {
                opts.fex_debug = true;
                opts.fex_test = test;
            }
        }
        if let Some(value) = env_secs(ENV_IGNORE_START) {
            opts.ignore_start = value;
        }
        if let Some(value) = env_secs(ENV_INTERVAL) {
            opts.interval = clamp_interval(value);
        }
        if let Ok(value) = env::var(ENV_FPS) {
            if let Some(mode) = FpsMode::parse(&value) {
                opts.fps = mode;
            }
        }
        if let Ok(value) = env::var(ENV_FPS_MARKER) {
            if !value.trim().is_empty() {
                opts.fps_marker = Some(value);
            }
        }
        if let Ok(value) = env::var(ENV_REPORT_DIR) {
            if !value.trim().is_empty() {
                opts.report_dir = Some(PathBuf::from(value));
            }
        }
        opts
    }
}

pub(crate) fn report_dir(opts: &Options) -> PathBuf {
    opts.report_dir
        .clone()
        .unwrap_or_else(|| crate::xdg_path("XDG_STATE_HOME", ".local/state").join("measure"))
}

/// Consumes recognised measurement flags at the front of `args`. The first
/// non-flag token starts the command and is returned untouched.
pub(crate) fn parse_leading(args: &[String]) -> io::Result<(Options, Vec<String>)> {
    let mut opts = Options::from_env();
    let mut index = 0;
    while index < args.len() {
        match parse_one(&mut opts, args, index)? {
            Some(next) => index = next,
            None => break,
        }
    }
    Ok((opts, args[index..].to_vec()))
}

/// Parses one measurement flag at `index`. `None` means "not ours".
pub(crate) fn parse_one(
    opts: &mut Options,
    args: &[String],
    index: usize,
) -> io::Result<Option<usize>> {
    let raw = args[index].as_str();
    let (name, inline) = match raw.split_once('=') {
        Some((name, value)) if name.starts_with("--") => (name, Some(value)),
        _ => (raw, None),
    };
    match name {
        "--measure" => {
            opts.enabled = true;
            Ok(Some(index + 1))
        }
        "--no-measure" => {
            opts.enabled = false;
            Ok(Some(index + 1))
        }
        "--json" => {
            opts.json = true;
            Ok(Some(index + 1))
        }
        "--observe" => {
            opts.observe = true;
            Ok(Some(index + 1))
        }
        "--verbose" => {
            opts.verbose = true;
            Ok(Some(index + 1))
        }
        "--steam-stub" => {
            opts.steam_stub = true;
            Ok(Some(index + 1))
        }
        "--no-steam-stub" => {
            opts.steam_stub = false;
            Ok(Some(index + 1))
        }
        "--fex-debug" => {
            opts.fex_debug = true;
            if let Some(value) = inline {
                opts.fex_test = FexTest::parse(value)
                    .ok_or_else(|| invalid(format!("{name} expects none|jit|tso|thunks")))?;
            }
            Ok(Some(index + 1))
        }
        "--no-fex-debug" => {
            opts.fex_debug = false;
            opts.fex_test = FexTest::None;
            Ok(Some(index + 1))
        }
        "--fex-test" => {
            let (value, next) = take_value(args, index, inline, name)?;
            opts.fex_test = FexTest::parse(&value)
                .ok_or_else(|| invalid(format!("{name} expects none|jit|tso|thunks")))?;
            // A triage override is pointless without the capture it narrows.
            opts.fex_debug = true;
            Ok(Some(next))
        }
        "--ignore-start" => {
            let (value, next) = take_value(args, index, inline, name)?;
            let secs = parse_float(&value, name)?;
            if secs < 0.0 {
                return Err(invalid(format!("{name} expects a non-negative number")));
            }
            opts.ignore_start = Duration::from_secs_f64(secs);
            Ok(Some(next))
        }
        "--interval" => {
            let (value, next) = take_value(args, index, inline, name)?;
            if parse_float(&value, name)? <= 0.0 {
                return Err(invalid(format!("{name} expects a positive number")));
            }
            opts.interval = clamp_interval(Duration::from_secs_f64(parse_float(&value, name)?));
            Ok(Some(next))
        }
        "--fps" => {
            let (value, next) = take_value(args, index, inline, name)?;
            opts.fps = FpsMode::parse(&value).ok_or_else(|| {
                invalid(format!("{name} expects auto|gamescope|mangohud|marker|off"))
            })?;
            Ok(Some(next))
        }
        "--fps-marker" => {
            let (value, next) = take_value(args, index, inline, name)?;
            if value.trim().is_empty() {
                return Err(invalid(format!("{name} needs a prefix")));
            }
            opts.fps_marker = Some(value);
            Ok(Some(next))
        }
        "--report" => {
            let (value, next) = take_value(args, index, inline, name)?;
            if value.trim().is_empty() {
                return Err(invalid(format!("{name} needs a directory")));
            }
            opts.report_dir = Some(PathBuf::from(value));
            Ok(Some(next))
        }
        _ => Ok(None),
    }
}

fn take_value(
    args: &[String],
    index: usize,
    inline: Option<&str>,
    name: &str,
) -> io::Result<(String, usize)> {
    if let Some(value) = inline {
        return Ok((value.to_string(), index + 1));
    }
    let value = args
        .get(index + 1)
        .ok_or_else(|| invalid(format!("{name} needs a value")))?;
    Ok((value.clone(), index + 2))
}

fn parse_float(value: &str, name: &str) -> io::Result<f64> {
    let parsed: f64 = value
        .trim()
        .parse()
        .map_err(|_| invalid(format!("{name} expects a number, got {value:?}")))?;
    if !parsed.is_finite() {
        return Err(invalid(format!("{name} expects a finite number")));
    }
    Ok(parsed)
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct Stats {
    pub(crate) count: u64,
    pub(crate) avg: f64,
    pub(crate) min: f64,
    pub(crate) max: f64,
    pub(crate) p50: f64,
    pub(crate) p95: f64,
    pub(crate) p99: Option<f64>,
}

#[derive(Debug, Clone, Default)]
struct Acc {
    count: u64,
    sum: f64,
    min: f64,
    max: f64,
    ring: VecDeque<f64>,
}

impl Acc {
    fn add(&mut self, value: f64) {
        if !value.is_finite() {
            return;
        }
        if self.count == 0 {
            self.min = value;
            self.max = value;
        } else {
            if value < self.min {
                self.min = value;
            }
            if value > self.max {
                self.max = value;
            }
        }
        self.count += 1;
        self.sum += value;
        self.ring.push_back(value);
        if self.ring.len() > RING_CAP {
            self.ring.pop_front();
        }
    }

    fn add_opt(&mut self, value: Option<f64>) {
        if let Some(value) = value {
            self.add(value);
        }
    }

    fn avg(&self) -> Option<f64> {
        if self.count == 0 {
            None
        } else {
            Some(self.sum / self.count as f64)
        }
    }

    fn stats(&self) -> Option<Stats> {
        if self.count == 0 || self.ring.is_empty() {
            return None;
        }
        let mut values: Vec<f64> = self.ring.iter().copied().collect();
        values.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
        let pct = |p: f64| -> f64 {
            let index = ((values.len() - 1) as f64 * p).round() as usize;
            values[index.min(values.len() - 1)]
        };
        Some(Stats {
            count: self.count,
            avg: self.sum / self.count as f64,
            min: self.min,
            max: self.max,
            p50: pct(0.50),
            p95: pct(0.95),
            p99: Some(pct(0.99)),
        })
    }
}

pub(crate) struct Metric {
    pub(crate) name: &'static str,
    pub(crate) unit: &'static str,
    pub(crate) stats: Option<Stats>,
}

#[derive(Clone)]
pub(crate) struct HostInfo {
    pub(crate) arch: String,
    pub(crate) cpus: u64,
    pub(crate) kernel: String,
    pub(crate) cpu_model: String,
    pub(crate) ram_total_mb: Option<f64>,
}

pub(crate) struct Sources {
    pub(crate) fps: Option<String>,
    pub(crate) cpu_temp: Option<String>,
    pub(crate) gpu: Option<String>,
    pub(crate) battery: Option<String>,
    pub(crate) cpu_power: Option<String>,
}

pub(crate) struct Derived {
    pub(crate) cpu_ms_per_frame: Option<f64>,
    pub(crate) joules_per_frame: Option<f64>,
    pub(crate) fps_per_watt: Option<f64>,
    pub(crate) energy_wh: Option<f64>,
    pub(crate) battery_pct_per_hour: Option<f64>,
    pub(crate) power_basis: Option<String>,
    pub(crate) power_avg_w: Option<f64>,
}

pub(crate) struct Summary {
    pub(crate) complete: bool,
    pub(crate) mode: String,
    pub(crate) started_at: u64,
    pub(crate) host: HostInfo,
    pub(crate) game_pid: u32,
    pub(crate) argv: Vec<String>,
    pub(crate) exit: Option<i32>,
    pub(crate) signal: Option<i32>,
    pub(crate) fallback: Option<String>,
    pub(crate) marker: Option<String>,
    pub(crate) elapsed_s: f64,
    pub(crate) ignored_start_s: f64,
    pub(crate) interval_s: f64,
    pub(crate) rows: u64,
    pub(crate) samples: u64,
    pub(crate) steady_state_s: f64,
    pub(crate) startup_window: bool,
    pub(crate) gaps: u64,
    pub(crate) stalled_s: u64,
    pub(crate) sources: Sources,
    /// gamescope `focus=` coverage, when the stats pipe was used.
    pub(crate) gamescope_focus: Option<u32>,
    pub(crate) gamescope_focus_pct: Option<f64>,
    pub(crate) metrics: Vec<Metric>,
    pub(crate) derived: Derived,
    pub(crate) warnings: Vec<String>,
    pub(crate) csv_path: PathBuf,
}

#[derive(Debug, Clone, Default)]
pub(crate) struct EndState {
    pub(crate) exit: Option<i32>,
    pub(crate) signal: Option<i32>,
    pub(crate) fallback: Option<String>,
    pub(crate) marker: Option<String>,
}

impl Summary {
    fn metric(&self, name: &str) -> Option<&Metric> {
        self.metrics.iter().find(|metric| metric.name == name)
    }

    fn stat(&self, name: &str) -> Option<&Stats> {
        self.metric(name).and_then(|metric| metric.stats.as_ref())
    }

    pub(crate) fn render_json(&self) -> String {
        let mut out = String::with_capacity(4096);
        out.push_str("{\n  \"schema\": \"nativizer.measure/1\",\n");
        out.push_str(&format!("  \"complete\": {},\n", self.complete));
        out.push_str("  \"tool\": {\"name\": \"nativizer\", \"version\": ");
        jstr(&mut out, env!("CARGO_PKG_VERSION"));
        out.push_str("},\n");
        out.push_str("  \"mode\": ");
        jstr(&mut out, &self.mode);
        out.push_str(",\n");
        out.push_str(&format!("  \"started_at\": {},\n", self.started_at));
        out.push_str(&format!(
            "  \"host\": {{\"arch\": {}, \"cpus\": {}, \"kernel\": {}, \"cpu_model\": {}, \"ram_total_mb\": {}}},\n",
            json_str(&self.host.arch),
            self.host.cpus,
            json_str(&self.host.kernel),
            json_str(&self.host.cpu_model),
            jnum(self.host.ram_total_mb)
        ));
        out.push_str(&format!(
            "  \"game\": {{\"pid\": {}, \"argv\": ",
            self.game_pid
        ));
        push_str_array(&mut out, &self.argv);
        out.push_str(&format!(
            ", \"exit\": {}, \"signal\": {}, \"fallback\": {}, \"marker\": {}}},\n",
            json_i32(self.exit),
            json_i32(self.signal),
            json_opt_str(self.fallback.as_deref()),
            json_opt_str(self.marker.as_deref())
        ));
        out.push_str(&format!(
            "  \"window\": {{\"duration_s\": {}, \"ignored_start_s\": {}, \"interval_s\": {}, \"rows\": {}, \"samples\": {}, \"steady_state_s\": {}, \"startup_window\": {}, \"gaps\": {}, \"stalled_s\": {}}},\n",
            n(self.elapsed_s),
            n(self.ignored_start_s),
            n(self.interval_s),
            self.rows,
            self.samples,
            n(self.steady_state_s),
            self.startup_window,
            self.gaps,
            self.stalled_s
        ));
        out.push_str(&format!(
            "  \"sources\": {{\"fps\": {}, \"cpu_temp\": {}, \"gpu\": {}, \"battery\": {}, \"cpu_power\": {}}},\n",
            json_opt_str(self.sources.fps.as_deref()),
            json_opt_str(self.sources.cpu_temp.as_deref()),
            json_opt_str(self.sources.gpu.as_deref()),
            json_opt_str(self.sources.battery.as_deref()),
            json_opt_str(self.sources.cpu_power.as_deref())
        ));
        out.push_str(&format!(
            "  \"gamescope\": {{\"focus_appid\": {}, \"focus_pct\": {}}},\n",
            json_i32(self.gamescope_focus.map(|value| value as i32)),
            jnum(self.gamescope_focus_pct)
        ));
        out.push_str("  \"metrics\": {\n");
        for (index, metric) in self.metrics.iter().enumerate() {
            out.push_str("    ");
            jstr(&mut out, metric.name);
            out.push_str(": ");
            match metric.stats {
                Some(stats) => out.push_str(&format!(
                    "{{\"unit\": {}, \"count\": {}, \"avg\": {}, \"min\": {}, \"max\": {}, \"p50\": {}, \"p95\": {}, \"p99\": {}}}",
                    json_str(metric.unit),
                    stats.count,
                    n(stats.avg),
                    n(stats.min),
                    n(stats.max),
                    n(stats.p50),
                    n(stats.p95),
                    jnum(stats.p99)
                )),
                None => out.push_str("null"),
            }
            if index + 1 < self.metrics.len() {
                out.push(',');
            }
            out.push('\n');
        }
        out.push_str("  },\n");
        out.push_str(&format!(
            "  \"derived\": {{\"cpu_ms_per_frame\": {}, \"joules_per_frame\": {}, \"fps_per_watt\": {}, \"energy_wh\": {}, \"battery_pct_per_hour\": {}, \"power_basis\": {}, \"power_avg_w\": {}}},\n",
            jnum(self.derived.cpu_ms_per_frame),
            jnum(self.derived.joules_per_frame),
            jnum(self.derived.fps_per_watt),
            jnum(self.derived.energy_wh),
            jnum(self.derived.battery_pct_per_hour),
            json_opt_str(self.derived.power_basis.as_deref()),
            jnum(self.derived.power_avg_w)
        ));
        out.push_str("  \"warnings\": ");
        push_str_array(&mut out, &self.warnings);
        out.push_str(",\n  \"csv\": ");
        jstr(&mut out, &self.csv_path.display().to_string());
        out.push_str("\n}\n");
        out
    }

    pub(crate) fn render_text(&self) -> String {
        let mut out = String::new();
        if self.startup_window {
            out.push_str(&format!(
                "== nativizer measurement: {} · startup window · {:.1} s (shorter than {:.1} s warm-up)\n",
                self.mode, self.elapsed_s, self.ignored_start_s
            ));
        } else {
            out.push_str(&format!(
                "== nativizer measurement: {} · {} samples · steady state {:.1} s (first {:.1} s ignored)\n",
                self.mode, self.samples, self.steady_state_s, self.ignored_start_s
            ));
        }
        if let Some(fps) = self.stat("fps") {
            let frame = self
                .stat("frametime_ms")
                .map(|s| s.avg)
                .unwrap_or(1000.0 / fps.avg);
            out.push_str(&format!(
                "   fps        {:.1} avg   {:.1} worst second   {:.1} ms avg frame   [{}]\n",
                fps.avg,
                fps.min,
                frame,
                self.sources.fps.as_deref().unwrap_or("?")
            ));
        }
        if let Some(pct) = self.gamescope_focus_pct {
            let appid = self
                .gamescope_focus
                .map(|value| value.to_string())
                .unwrap_or_else(|| "?".to_string());
            out.push_str(&format!(
                "   focus      gamescope focus appid {appid} for {pct:.0}% of samples\n"
            ));
        }
        if let Some(cores) = self.stat("cpu_cores") {
            let pct = self.stat("cpu_pct").map(|s| s.avg).unwrap_or(0.0);
            let ms = self
                .derived
                .cpu_ms_per_frame
                .map(|v| format!("{v:.1}"))
                .unwrap_or_else(|| "n/a".into());
            out.push_str(&format!(
                "   cpu game   {:.2} cores ({:.1}% of {})   {} CPU-ms/frame\n",
                cores.avg, pct, self.host.cpus, ms
            ));
        }
        if let Some(rss) = self.stat("game_rss_mb") {
            let ram_pct = self.stat("game_ram_pct").map(|s| s.avg).unwrap_or(0.0);
            let total = self
                .host
                .ram_total_mb
                .map(mb_human)
                .unwrap_or_else(|| "?".into());
            let pss = self
                .stat("game_pss_mb")
                .map(|s| format!("   {} PSS", mb_human(s.avg)))
                .unwrap_or_default();
            out.push_str(&format!(
                "   ram        {} RSS ({:.1}% of {}){}\n",
                mb_human(rss.avg),
                ram_pct,
                total,
                pss
            ));
        }
        if let Some(temp) = self.stat("cpu_temp_c") {
            let freq = self
                .stat("cpu_freq_mhz")
                .map(|s| format!("{:.2} GHz avg", s.avg / 1000.0))
                .unwrap_or_else(|| "n/a GHz".into());
            out.push_str(&format!(
                "   cpu        {:.1} °C avg   {:.1} °C max   {}   [{}]\n",
                temp.avg,
                temp.max,
                freq,
                self.sources.cpu_temp.as_deref().unwrap_or("?")
            ));
        }
        if let (Some(busy), Some(power), Some(temp)) = (
            self.stat("gpu_busy_pct"),
            self.stat("gpu_power_w"),
            self.stat("gpu_temp_c"),
        ) {
            out.push_str(&format!(
                "   gpu        {:.0}% busy   {:.1} W avg   {:.1} °C   [{}]\n",
                busy.avg,
                power.avg,
                temp.avg,
                self.sources.gpu.as_deref().unwrap_or("?")
            ));
        } else if let Some(busy) = self.stat("gpu_busy_pct") {
            out.push_str(&format!(
                "   gpu        {:.0}% busy   [{}]\n",
                busy.avg,
                self.sources.gpu.as_deref().unwrap_or("?")
            ));
        } else if let Some(freq) = self.stat("gpu_freq_mhz") {
            let temp = self
                .stat("gpu_temp_c")
                .map(|s| format!("   {:.1} °C", s.avg))
                .unwrap_or_default();
            out.push_str(&format!(
                "   gpu        {:.0} MHz avg{}   [{}]\n",
                freq.avg,
                temp,
                self.sources.gpu.as_deref().unwrap_or("?")
            ));
        }
        if let (Some(power), Some(basis)) = (
            self.derived.power_avg_w,
            self.derived.power_basis.as_deref(),
        ) {
            let drain = self
                .derived
                .battery_pct_per_hour
                .map(|v| format!("   {v:.1} %/h"))
                .unwrap_or_default();
            out.push_str(&format!(
                "   power      {:.1} W avg ({}){}\n",
                power, basis, drain
            ));
        }
        if self.derived.energy_wh.is_some()
            || self.derived.fps_per_watt.is_some()
            || self.derived.joules_per_frame.is_some()
        {
            out.push_str(&format!(
                "   energy     {} Wh   {} fps/W   {} J/frame\n",
                opt3(self.derived.energy_wh),
                opt2(self.derived.fps_per_watt),
                opt3(self.derived.joules_per_frame)
            ));
        }
        for warning in self.warnings.iter().take(4) {
            out.push_str(&format!("   note       {warning}\n"));
        }
        out.push_str(&format!("   report     {}\n", self.csv_path.display()));
        out.push_str("== end of measurement\n");
        out
    }
}

fn n(value: f64) -> String {
    format!("{value:.3}")
}

fn jnum(value: Option<f64>) -> String {
    match value {
        Some(value) if value.is_finite() => n(value),
        _ => "null".to_string(),
    }
}

fn json_i32(value: Option<i32>) -> String {
    value
        .map(|v| v.to_string())
        .unwrap_or_else(|| "null".to_string())
}

fn json_opt_str(value: Option<&str>) -> String {
    match value {
        Some(value) => json_str(value),
        None => "null".to_string(),
    }
}

fn json_str(value: &str) -> String {
    let mut out = String::with_capacity(value.len() + 2);
    jstr(&mut out, value);
    out
}

fn jstr(out: &mut String, value: &str) {
    out.push('"');
    for c in value.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
}

fn push_str_array(out: &mut String, values: &[String]) {
    out.push('[');
    for (index, value) in values.iter().enumerate() {
        if index > 0 {
            out.push(',');
        }
        jstr(out, value);
    }
    out.push(']');
}

fn opt2(value: Option<f64>) -> String {
    value
        .map(|v| format!("{v:.2}"))
        .unwrap_or_else(|| "n/a".into())
}

fn opt3(value: Option<f64>) -> String {
    value
        .map(|v| format!("{v:.3}"))
        .unwrap_or_else(|| "n/a".into())
}

fn mb_human(mb: f64) -> String {
    if mb >= 1024.0 {
        format!("{:.2} GB", mb / 1024.0)
    } else {
        format!("{:.0} MB", mb)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct ProcStat {
    pub(crate) ppid: u32,
    pub(crate) utime: u64,
    pub(crate) stime: u64,
    pub(crate) threads: u64,
    pub(crate) rss_pages: u64,
}

/// `/proc/<pid>/stat`; `comm` may contain spaces and parentheses.
fn parse_proc_stat(text: &str) -> Option<ProcStat> {
    let close = text.rfind(')')?;
    let fields: Vec<&str> = text[close + 1..].split_whitespace().collect();
    if fields.len() < 22 {
        return None;
    }
    Some(ProcStat {
        ppid: fields[1].parse().ok()?,
        utime: fields[11].parse().ok()?,
        stime: fields[12].parse().ok()?,
        threads: fields[17].parse().ok()?,
        rss_pages: fields[21].parse().ok()?,
    })
}

fn parse_children(text: &str) -> Vec<u32> {
    text.split_whitespace()
        .filter_map(|value| value.parse().ok())
        .collect()
}

fn parse_io(text: &str) -> Option<(u64, u64)> {
    let mut read = None;
    let mut write = None;
    for line in text.lines() {
        let (key, value) = line.split_once(':')?;
        let value: u64 = value.trim().parse().ok()?;
        match key {
            "read_bytes" => read = Some(value),
            "write_bytes" => write = Some(value),
            _ => {}
        }
    }
    Some((read?, write?))
}

/// `/proc/pressure/cpu` -> the `some` line's `total` (microseconds).
fn parse_pressure_total(text: &str) -> Option<u64> {
    for line in text.lines() {
        if !line.starts_with("some ") {
            continue;
        }
        for part in line.split_whitespace() {
            if let Some(value) = part.strip_prefix("total=") {
                return value.parse().ok();
            }
        }
    }
    None
}

/// `/proc/stat` first line -> (total, idle) jiffies.
fn parse_stat_cpu(text: &str) -> Option<(u64, u64)> {
    let line = text.lines().find(|line| line.starts_with("cpu "))?;
    let values: Vec<u64> = line
        .split_whitespace()
        .skip(1)
        .filter_map(|value| value.parse().ok())
        .collect();
    if values.len() < 4 {
        return None;
    }
    Some((
        values.iter().sum(),
        values[3] + values.get(4).copied().unwrap_or(0),
    ))
}

fn parse_loadavg(text: &str) -> Option<f64> {
    text.split_whitespace().next()?.parse().ok()
}

fn parse_temp_millideg(text: &str) -> Option<f64> {
    let value: f64 = text.trim().parse().ok()?;
    Some(value / 1000.0)
}

fn parse_meminfo(text: &str) -> (Option<f64>, Option<f64>) {
    let mut total = None;
    let mut available = None;
    for line in text.lines() {
        let mut parts = line.split_whitespace();
        let key = parts.next();
        let value = parts.next().and_then(|v| v.parse::<f64>().ok());
        match key {
            Some("MemTotal:") => total = value.map(|kb| kb / 1024.0),
            Some("MemAvailable:") => available = value.map(|kb| kb / 1024.0),
            _ => {}
        }
    }
    (total, available)
}

fn parse_pss_kb(text: &str) -> Option<f64> {
    for line in text.lines() {
        if let Some(value) = line.strip_prefix("Pss:") {
            let kb: f64 = value.trim().trim_end_matches("kB").trim().parse().ok()?;
            return Some(kb / 1024.0);
        }
    }
    None
}

fn energy_delta(previous: u64, current: u64, max: u64) -> Option<u64> {
    if current >= previous {
        Some(current - previous)
    } else if max > previous {
        Some(max - previous + current)
    } else {
        None
    }
}

/// Battery wattage from `power_now` or V×I. Only meaningful while discharging.
fn parse_power_supply_power(
    power_now: Option<&str>,
    voltage: Option<&str>,
    current: Option<&str>,
    status: Option<&str>,
) -> Option<f64> {
    if let Some(status) = status {
        if !status.trim().eq_ignore_ascii_case("Discharging") {
            return None;
        }
    }
    if let Some(power) = power_now.and_then(|value| value.trim().parse::<f64>().ok()) {
        return Some((power / 1_000_000.0).abs());
    }
    let voltage: f64 = voltage?.trim().parse().ok()?;
    let current: f64 = current?.trim().parse().ok()?;
    Some((voltage * current / 1e12).abs())
}

/// (ELF class, e_machine) for the little-endian executables we care about.
fn parse_elf_machine(bytes: &[u8]) -> Option<(u8, u16)> {
    if bytes.len() < 20 || &bytes[0..4] != b"\x7fELF" {
        return None;
    }
    Some((bytes[4], u16::from_le_bytes([bytes[18], bytes[19]])))
}

fn parse_marker_line(line: &str, prefix: &str) -> Option<f64> {
    let position = line.find(prefix)?;
    if position > 0 {
        let previous = line[..position].chars().next_back()?;
        if !previous.is_whitespace() {
            return None;
        }
    }
    let rest = &line[position + prefix.len()..];
    if !rest.starts_with(|c: char| c.is_whitespace() || c == '=') {
        return None;
    }
    let rest = rest.trim_start_matches(|c: char| c.is_whitespace() || c == '=');
    let token: String = rest
        .chars()
        .take_while(|c| c.is_ascii_digit() || *c == '.')
        .collect();
    if token.is_empty() {
        return None;
    }
    let value: f64 = token.parse().ok()?;
    if value.is_finite() && value >= 0.0 {
        Some(value)
    } else {
        None
    }
}

fn parse_mangohud_header(line: &str) -> HashMap<String, usize> {
    line.split(',')
        .enumerate()
        .map(|(index, name)| {
            (
                name.trim()
                    .trim_start_matches('\u{feff}')
                    .to_ascii_lowercase(),
                index,
            )
        })
        .collect()
}

fn parse_mangohud_row(line: &str, header: &HashMap<String, usize>) -> Option<(f64, f64)> {
    let cells: Vec<&str> = line.split(',').map(str::trim).collect();
    let fps = header
        .get("fps")
        .and_then(|&index| cells.get(index))
        .and_then(|value| value.parse::<f64>().ok());
    let frametime = header
        .get("frametime")
        .and_then(|&index| cells.get(index))
        .and_then(|value| value.parse::<f64>().ok());
    let fps = fps.or_else(|| frametime.map(|ft| if ft > 0.0 { 1000.0 / ft } else { 0.0 }))?;
    let frametime = frametime.unwrap_or(if fps > 0.0 { 1000.0 / fps } else { 0.0 });
    Some((fps, frametime))
}

const MANGOHUD_OWNED: [&str; 5] = [
    "no_display",
    "log_interval",
    "autostart_log",
    "log_duration",
    "output_folder",
];

fn merge_mangohud_config(
    existing: Option<&str>,
    injected: bool,
    out: &Path,
    interval_ms: u64,
) -> String {
    let mut parts: Vec<String> = Vec::new();
    if let Some(existing) = existing {
        for item in existing
            .split(',')
            .map(str::trim)
            .filter(|item| !item.is_empty())
        {
            let key = item.split('=').next().unwrap_or("");
            let owned = MANGOHUD_OWNED.contains(&key);
            if owned && (injected || key != "no_display") {
                continue;
            }
            parts.push(item.to_string());
        }
    }
    if injected {
        parts.push("no_display=1".to_string());
    }
    parts.push(format!("log_interval={interval_ms}"));
    parts.push("autostart_log=1".to_string());
    parts.push("log_duration=0".to_string());
    parts.push(format!("output_folder={}", out.display()));
    parts.join(",")
}

fn read_trim(path: &Path) -> Option<String> {
    fs::read_to_string(path)
        .ok()
        .map(|text| text.trim().to_string())
}

fn read_f64(path: &Path) -> Option<f64> {
    read_trim(path)?.parse().ok()
}

fn read_u64(path: &Path) -> Option<u64> {
    read_trim(path)?.parse().ok()
}

#[derive(Debug, Clone)]
struct TempSensor {
    path: PathBuf,
    label: String,
}

impl TempSensor {
    fn read_c(&self) -> Option<f64> {
        parse_temp_millideg(&read_trim(&self.path)?)
    }
}

#[derive(Debug, Clone)]
struct FreqPolicy {
    path: PathBuf,
    weight: u32,
}

#[derive(Debug)]
struct EnergySensor {
    path: PathBuf,
    max: u64,
    previous: Option<u64>,
    failures: u8,
}

impl EnergySensor {
    fn watts(&mut self, dt: f64) -> Option<f64> {
        if dt <= 0.0 {
            return None;
        }
        let current = match read_u64(&self.path) {
            Some(value) => value,
            None => {
                self.failures = self.failures.saturating_add(1);
                return None;
            }
        };
        let previous = self.previous.replace(current)?;
        let delta = energy_delta(previous, current, self.max)?;
        Some(delta as f64 / 1_000_000.0 / dt)
    }
}

#[derive(Debug)]
struct GpuSensors {
    name: String,
    busy: Option<PathBuf>,
    busy_is_ratio: bool,
    freq_hz: Option<PathBuf>,
    freq_max_hz: Option<PathBuf>,
    freq_mhz: Option<PathBuf>,
    power_uw: Option<PathBuf>,
    temp: Option<TempSensor>,
    junction: Option<TempSensor>,
}

impl GpuSensors {
    fn freq_mhz(&self) -> Option<f64> {
        if let Some(path) = &self.freq_hz {
            return read_f64(path).map(|hz| hz / 1_000_000.0);
        }
        self.freq_mhz.as_ref().and_then(|path| read_f64(path))
    }

    fn freq_max_mhz(&self) -> Option<f64> {
        self.freq_max_hz
            .as_ref()
            .and_then(|path| read_f64(path))
            .map(|hz| hz / 1_000_000.0)
    }
}

/// A temperature source: one sensor, or a group of zones where the hottest
/// one is reported (ARM SoCs expose `cpu0-thermal`..`cpu7-thermal` and
/// `cpuss0`..`cpuss3` instead of a single package sensor).
#[derive(Debug, Clone)]
enum TempSource {
    One(TempSensor),
    Max(Vec<TempSensor>),
}

impl TempSource {
    fn read_c(&self) -> Option<f64> {
        match self {
            TempSource::One(sensor) => sensor.read_c(),
            TempSource::Max(sensors) => hottest(sensors.iter().filter_map(TempSensor::read_c)),
        }
    }
}

/// The hottest of a set of readings (`None` when nothing is readable).
fn hottest(values: impl Iterator<Item = f64>) -> Option<f64> {
    values.fold(None, |best: Option<f64>, value| match best {
        Some(best) if best >= value => Some(best),
        _ => Some(value),
    })
}

/// SoC power rails exposed by a PMIC monitor (`max34417`, INA2xx, ...). Each
/// `power1_input`/`power1_average` is in microwatts; the sum is the board's
/// SoC/DRAM draw when RAPL does not exist (ARM devices).
#[derive(Debug)]
struct Rails {
    entries: Vec<(String, PathBuf)>,
}

impl Rails {
    fn watts(&self) -> Option<f64> {
        let mut total = 0.0;
        let mut seen = false;
        for (_, path) in &self.entries {
            if let Some(microwatts) = read_f64(path) {
                total += microwatts / 1_000_000.0;
                seen = true;
            }
        }
        if seen {
            Some(total)
        } else {
            None
        }
    }

    fn label(&self) -> String {
        let names: Vec<&str> = self.entries.iter().map(|(name, _)| name.as_str()).collect();
        format!("rails:{} x{}", names.join("+"), self.entries.len())
    }
}

#[derive(Debug)]
struct Battery {
    name: String,
    dir: PathBuf,
}

impl Battery {
    fn power_w(&self) -> Option<f64> {
        parse_power_supply_power(
            fs::read_to_string(self.dir.join("power_now"))
                .ok()
                .as_deref(),
            fs::read_to_string(self.dir.join("voltage_now"))
                .ok()
                .as_deref(),
            fs::read_to_string(self.dir.join("current_now"))
                .ok()
                .as_deref(),
            fs::read_to_string(self.dir.join("status")).ok().as_deref(),
        )
    }

    fn percent(&self) -> Option<f64> {
        read_f64(&self.dir.join("capacity"))
    }
}

struct Sensors {
    cpu_temp: Option<TempSource>,
    cpu_temp_source: Option<String>,
    gpu: Option<GpuSensors>,
    soc_power: Option<EnergySensor>,
    rails: Option<Rails>,
    battery: Option<Battery>,
    cpu_freq: Vec<FreqPolicy>,
    total_ram_mb: Option<f64>,
    warnings: Vec<String>,
}

impl Sensors {
    /// Human-readable name of the CPU/SoC power source actually in use.
    fn power_source(&self) -> Option<String> {
        if self.soc_power.is_some() {
            Some("rapl".to_string())
        } else {
            self.rails.as_ref().map(Rails::label)
        }
    }

    fn soc_watts(&mut self, dt: f64) -> Option<f64> {
        if let Some(sensor) = self.soc_power.as_mut() {
            if let Some(watts) = sensor.watts(dt) {
                return Some(watts);
            }
        }
        self.rails.as_ref().and_then(Rails::watts)
    }
}

impl Sensors {
    fn warn(&mut self, message: &str) {
        if !self.warnings.iter().any(|existing| existing == message) {
            self.warnings.push(message.to_string());
        }
    }

    fn cpu_freq_mhz(&self) -> Option<(f64, f64)> {
        let mut weighted = 0.0;
        let mut weight = 0.0;
        let mut max = 0.0;
        for policy in &self.cpu_freq {
            if let Some(khz) = read_f64(&policy.path) {
                let mhz = khz / 1000.0;
                weighted += mhz * policy.weight as f64;
                weight += policy.weight as f64;
                if mhz > max {
                    max = mhz;
                }
            }
        }
        if weight <= 0.0 {
            None
        } else {
            Some((weighted / weight, max))
        }
    }

    fn ram(&self) -> Option<(f64, f64)> {
        let text = fs::read_to_string("/proc/meminfo").ok()?;
        let (total, available) = parse_meminfo(&text);
        let total = total?;
        let available = available?;
        if total <= 0.0 {
            return None;
        }
        Some(((total - available) / total * 100.0, total))
    }
}

fn list_temps(dir: &Path) -> Vec<TempSensor> {
    let mut temps = Vec::new();
    if let Ok(entries) = fs::read_dir(dir) {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            let Some(stem) = name.strip_suffix("_input") else {
                continue;
            };
            if !stem.starts_with("temp") {
                continue;
            }
            let label =
                read_trim(&dir.join(format!("{stem}_label"))).unwrap_or_else(|| stem.to_string());
            temps.push(TempSensor {
                path: entry.path(),
                label,
            });
        }
    }
    temps.sort_by(|a, b| a.label.cmp(&b.label));
    temps
}

fn pick_cpu_temp(dir: &Path, hardware: &str) -> Option<TempSensor> {
    let temps = list_temps(dir);
    if temps.is_empty() {
        return None;
    }
    let preferences: &[&str] = if hardware == "coretemp" {
        &["package"]
    } else {
        &["tdie", "tctl"]
    };
    for needle in preferences {
        if let Some(sensor) = temps
            .iter()
            .find(|sensor| sensor.label.to_ascii_lowercase().contains(needle))
        {
            return Some(sensor.clone());
        }
    }
    temps.into_iter().next()
}

fn pick_labeled_temp(dir: &Path, needle: &str) -> Option<TempSensor> {
    let temps = list_temps(dir);
    temps
        .iter()
        .find(|sensor| sensor.label.to_ascii_lowercase().contains(needle))
        .cloned()
        .or_else(|| temps.into_iter().next())
}

fn thermal_zones() -> Vec<(String, PathBuf)> {
    let mut zones = Vec::new();
    if let Ok(entries) = fs::read_dir("/sys/class/thermal") {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if !name.starts_with("thermal_zone") {
                continue;
            }
            let dir = entry.path();
            let kind = read_trim(&dir.join("type")).unwrap_or_else(|| name.clone());
            zones.push((kind, dir.join("temp")));
        }
    }
    zones
}

fn discover_gpu_busy() -> (Option<PathBuf>, bool) {
    if let Ok(entries) = fs::read_dir("/sys/class/drm") {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            let digits = name.strip_prefix("card").unwrap_or("");
            if digits.is_empty() || !digits.chars().all(|c| c.is_ascii_digit()) {
                continue;
            }
            let path = entry.path().join("device/gpu_busy_percent");
            if path.is_file() {
                return (Some(path), false);
            }
        }
    }
    let kgsl = PathBuf::from("/sys/class/kgsl/kgsl-3d0/gpubusy");
    if kgsl.is_file() {
        return (Some(kgsl), true);
    }
    (None, false)
}

fn discover_rapl(warnings: &mut Vec<String>) -> Option<EnergySensor> {
    let entries = fs::read_dir("/sys/class/powercap").ok()?;
    let mut packages = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().into_owned();
        if !name.starts_with("intel-rapl:") || name.matches(':').count() != 1 {
            continue;
        }
        let dir = entry.path();
        let kind = read_trim(&dir.join("name")).unwrap_or_default();
        if kind.starts_with("package-") {
            packages.push(dir);
        }
    }
    packages.sort();
    let dir = packages.into_iter().next()?;
    let path = dir.join("energy_uj");
    let max = read_u64(&dir.join("max_energy_range_uj")).unwrap_or(0);
    if read_u64(&path).is_none() {
        warnings.push(format!(
            "cpu package power unavailable: {} is not readable (root-only?)",
            path.display()
        ));
        return None;
    }
    Some(EnergySensor {
        path,
        max,
        previous: None,
        failures: 0,
    })
}

fn discover_battery() -> Option<Battery> {
    let entries = fs::read_dir("/sys/class/power_supply").ok()?;
    let mut candidates: Vec<(String, PathBuf, bool)> = Vec::new();
    for entry in entries.flatten() {
        let dir = entry.path();
        let Some(kind) = read_trim(&dir.join("type")) else {
            continue;
        };
        if !kind.eq_ignore_ascii_case("Battery") {
            continue;
        }
        let name = entry.file_name().to_string_lossy().into_owned();
        let system = read_trim(&dir.join("scope"))
            .map(|scope| scope.eq_ignore_ascii_case("System"))
            .unwrap_or(false);
        candidates.push((name, dir, system));
    }
    // Prefer the system battery (BAT0/battery), never a peripheral's battery.
    candidates.sort_by_key(|(name, _, system)| {
        let preferred = name.starts_with("BAT") || name.eq_ignore_ascii_case("battery");
        (!*system, !preferred, name.clone())
    });
    candidates
        .into_iter()
        .next()
        .map(|(name, dir, _)| Battery { name, dir })
}

fn discover_cpufreq() -> Vec<FreqPolicy> {
    let mut policies = Vec::new();
    if let Ok(entries) = fs::read_dir("/sys/devices/system/cpu/cpufreq") {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            if !name.starts_with("policy") {
                continue;
            }
            let dir = entry.path();
            let path = dir.join("scaling_cur_freq");
            if !path.is_file() {
                continue;
            }
            let weight = read_trim(&dir.join("affected_cpus"))
                .map(|value| value.split_whitespace().count() as u32)
                .unwrap_or(1)
                .max(1);
            policies.push(FreqPolicy { path, weight });
        }
    }
    policies.sort_by(|a, b| a.path.cmp(&b.path));
    policies
}

/// Thermal zones that can stand in for a CPU package sensor. ARM SoCs expose
/// per-core (`cpu0-top`, `cpu3-bottom`) and cluster (`cpuss0`) zones.
fn cpu_thermal_sources(zones: &[(String, PathBuf)]) -> Vec<TempSensor> {
    let mut sensors: Vec<TempSensor> = zones
        .iter()
        .filter(|(kind, _)| {
            let kind = kind.to_ascii_lowercase();
            [
                "cpu", "cpuss", "soc", "big", "little", "cluster", "package", "x86_pkg",
            ]
            .iter()
            .any(|needle| kind.contains(needle))
        })
        .map(|(kind, path)| TempSensor {
            path: path.clone(),
            label: kind.clone(),
        })
        .collect();
    sensors.sort_by(|a, b| a.label.cmp(&b.label));
    sensors.dedup_by(|a, b| a.path == b.path);
    sensors
}

/// The GPU frequency domain (`/sys/class/devfreq/<dev>`) used by ARM GPUs that
/// do not expose an `amdgpu`/`i915` hwmon. `cur_freq`/`max_freq` are in Hz.
fn discover_devfreq_gpu() -> Option<(String, PathBuf, Option<PathBuf>)> {
    let entries = fs::read_dir("/sys/class/devfreq").ok()?;
    let mut found: Vec<(String, PathBuf, Option<PathBuf>)> = Vec::new();
    for entry in entries.flatten() {
        let dir = entry.path();
        let Some(name) = read_trim(&dir.join("name")) else {
            continue;
        };
        let lower = name.to_ascii_lowercase();
        if !(lower.contains("gpu") || lower.contains("3d") || lower.contains("kgsl")) {
            continue;
        }
        let cur = dir.join("cur_freq");
        if !cur.is_file() {
            continue;
        }
        let max = Some(dir.join("max_freq")).filter(|path| path.is_file());
        found.push((name, cur, max));
    }
    found.sort_by(|a, b| a.0.cmp(&b.0));
    found.into_iter().next()
}

/// PMIC power rails (`max34417`, INA2xx, ...) as a SoC power source. Values are
/// microwatts, so the sum is the board's SoC/DRAM draw.
fn discover_power_rails() -> Option<Rails> {
    let entries = fs::read_dir("/sys/class/hwmon").ok()?;
    let mut rails: Vec<(String, PathBuf)> = Vec::new();
    for entry in entries.flatten() {
        let dir = entry.path();
        let Some(name) = read_trim(&dir.join("name")) else {
            continue;
        };
        let lower = name.to_ascii_lowercase();
        if !["max34417", "ina2", "ina3221", "pmic"]
            .iter()
            .any(|needle| lower.contains(needle))
        {
            continue;
        }
        let path = ["power1_input", "power1_average"]
            .iter()
            .map(|file| dir.join(file))
            .find(|path| path.is_file());
        if let Some(path) = path {
            rails.push((name, path));
        }
    }
    rails.sort_by(|a, b| a.0.cmp(&b.0));
    if rails.is_empty() {
        None
    } else {
        Some(Rails { entries: rails })
    }
}

fn discover_sensors() -> Sensors {
    let mut sensors = Sensors {
        cpu_temp: None,
        cpu_temp_source: None,
        gpu: None,
        soc_power: None,
        rails: None,
        battery: None,
        cpu_freq: discover_cpufreq(),
        total_ram_mb: fs::read_to_string("/proc/meminfo")
            .ok()
            .and_then(|text| parse_meminfo(&text).0),
        warnings: Vec::new(),
    };

    let mut hwmons: Vec<(String, PathBuf)> = fs::read_dir("/sys/class/hwmon")
        .ok()
        .into_iter()
        .flatten()
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let dir = entry.path();
            let name = read_trim(&dir.join("name"))?;
            Some((name, dir))
        })
        .collect();
    hwmons.sort_by(|a, b| a.0.cmp(&b.0));

    for (name, dir) in &hwmons {
        if matches!(name.as_str(), "k10temp" | "zenpower" | "coretemp") {
            if let Some(sensor) = pick_cpu_temp(dir, name) {
                sensors.cpu_temp = Some(TempSource::One(sensor));
                sensors.cpu_temp_source = Some(name.clone());
                break;
            }
        }
    }
    if sensors.cpu_temp.is_none() {
        // ARM SoCs expose one hwmon per core/cluster (`cpu0_thermal`,
        // `cpu3_bottom_thermal`, `cpuss0_thermal`): report the hottest.
        let mut candidates: Vec<TempSensor> = Vec::new();
        for (name, dir) in &hwmons {
            let lower = name.to_ascii_lowercase();
            if lower.contains("cpu") || lower.contains("soc") || lower.contains("package") {
                if let Some(sensor) = pick_cpu_temp(dir, name) {
                    candidates.push(sensor);
                }
            }
        }
        match candidates.len() {
            0 => {}
            1 => {
                let sensor = candidates.remove(0);
                sensors.cpu_temp_source = Some(sensor.label.clone());
                sensors.cpu_temp = Some(TempSource::One(sensor));
            }
            count => {
                sensors.cpu_temp_source = Some(format!("hwmon:cpu*/cpuss* ({count} sensors, max)"));
                sensors.cpu_temp = Some(TempSource::Max(candidates));
            }
        }
    }

    let (busy, busy_is_ratio) = discover_gpu_busy();
    if let Some((name, dir)) = hwmons.iter().find(|(name, _)| name == "amdgpu") {
        sensors.gpu = Some(GpuSensors {
            name: name.clone(),
            busy: busy.clone(),
            busy_is_ratio,
            freq_hz: Some(dir.join("freq1_input")).filter(|path| path.is_file()),
            freq_max_hz: Some(dir.join("freq1_max")).filter(|path| path.is_file()),
            freq_mhz: None,
            power_uw: Some(dir.join("power1_average"))
                .filter(|path| path.is_file())
                .or_else(|| Some(dir.join("power1_input")).filter(|path| path.is_file())),
            temp: pick_labeled_temp(dir, "edge"),
            junction: pick_labeled_temp(dir, "junction"),
        });
    } else if let Some((name, dir)) = hwmons
        .iter()
        .find(|(name, _)| matches!(name.as_str(), "i915" | "xe"))
    {
        sensors.gpu = Some(GpuSensors {
            name: name.clone(),
            busy,
            busy_is_ratio,
            freq_hz: None,
            freq_max_hz: None,
            freq_mhz: Some(PathBuf::from("/sys/class/drm/card0/gt_cur_freq_mhz"))
                .filter(|path| path.is_file()),
            power_uw: None,
            temp: pick_labeled_temp(dir, "temp1"),
            junction: None,
        });
    } else if let Some((dev, cur_freq, max_freq)) = discover_devfreq_gpu() {
        // ARM GPU (Adreno/Mali/...): devfreq frequency, no busy counter.
        sensors.gpu = Some(GpuSensors {
            name: format!("devfreq:{dev}"),
            busy,
            busy_is_ratio,
            freq_hz: Some(cur_freq),
            freq_max_hz: max_freq,
            freq_mhz: None,
            power_uw: None,
            temp: None,
            junction: None,
        });
        if sensors
            .gpu
            .as_ref()
            .map(|gpu| gpu.busy.is_none())
            .unwrap_or(false)
        {
            sensors.warn("gpu busy % unavailable (no gpu_busy_percent/kgsl on this kernel)");
        }
    }

    let zones = thermal_zones();
    if sensors.cpu_temp.is_none() {
        let cpu_zones = cpu_thermal_sources(&zones);
        if cpu_zones.len() > 1 {
            let label = format!("thermal:cpu*/cpuss* ({} zones, max)", cpu_zones.len());
            sensors.cpu_temp = Some(TempSource::Max(cpu_zones));
            sensors.cpu_temp_source = Some(label);
        } else if let Some(sensor) = cpu_zones.into_iter().next() {
            sensors.cpu_temp_source = Some(sensor.label.clone());
            sensors.cpu_temp = Some(TempSource::One(sensor));
        } else if let Some((kind, path)) = zones.iter().find(|(kind, _)| kind == "acpitz") {
            sensors.cpu_temp = Some(TempSource::One(TempSensor {
                path: path.clone(),
                label: kind.clone(),
            }));
            sensors.cpu_temp_source = Some("acpitz (approximate)".to_string());
            sensors.warn("cpu temperature from acpitz (approximate)");
        }
    }
    if let Some(gpu) = sensors.gpu.as_mut() {
        if gpu.temp.is_none() {
            let zone = zones
                .iter()
                .find(|(kind, _)| kind.to_ascii_lowercase().contains("gpuss"))
                .or_else(|| {
                    zones
                        .iter()
                        .find(|(kind, _)| kind.to_ascii_lowercase().contains("gpu"))
                });
            if let Some((kind, path)) = zone {
                gpu.temp = Some(TempSensor {
                    path: path.clone(),
                    label: kind.clone(),
                });
            }
        }
    }

    sensors.soc_power = discover_rapl(&mut sensors.warnings);
    sensors.rails = discover_power_rails();
    sensors.battery = discover_battery();
    sensors
}

pub(crate) struct MangoHudPlan {
    pub(crate) preload: String,
    pub(crate) config: String,
    pub(crate) run_dir: PathBuf,
    pub(crate) injected: bool,
}

pub(crate) fn mangohud_plan(
    opts: &Options,
    host_arch: &str,
    base: &Path,
    force_inject: bool,
) -> Result<Option<MangoHudPlan>, String> {
    if matches!(
        opts.fps,
        FpsMode::Off | FpsMode::Marker | FpsMode::Gamescope
    ) || env_bool(ENV_NO_MANGOHUD) == Some(true)
    {
        return Ok(None);
    }
    // Auto: the compositor's own stats are more accurate than injecting an
    // overlay into a gamescope/mangoapp session.
    if opts.fps == FpsMode::Auto && GamescopeFeed::available() {
        return Ok(None);
    }
    let preload = match find_mangohud_preload(host_arch) {
        Some(preload) => preload,
        None => {
            return if opts.fps == FpsMode::Mangohud {
                Err("no architecture-compatible libMangoHud.so found".to_string())
            } else {
                Ok(None)
            }
        }
    };
    let run_dir = base.join("mangohud").join(now_epoch().to_string());
    fs::create_dir_all(&run_dir)
        .map_err(|err| format!("cannot create {}: {err}", run_dir.display()))?;
    let existing_preload = env::var("LD_PRELOAD").unwrap_or_default();
    let injected = force_inject || !existing_preload.contains("MangoHud");
    let interval_ms = env::var(ENV_MANGOHUD_INTERVAL)
        .ok()
        .and_then(|value| value.trim().parse::<u64>().ok())
        .filter(|value| *value >= 100)
        .unwrap_or(1000);
    let config = merge_mangohud_config(
        env::var("MANGOHUD_CONFIG").ok().as_deref(),
        injected,
        &run_dir,
        interval_ms,
    );
    Ok(Some(MangoHudPlan {
        preload,
        config,
        run_dir,
        injected,
    }))
}

/// MangoHud's preload chain. Newer builds ship a single `libMangoHud_shim.so`;
/// older ones (0.6.x, notably Ubuntu noble) need `libMangoHud_dlsym.so`
/// preloaded before `libMangoHud.so`, otherwise the overlay never hooks GL.
fn find_mangohud_preload(host_arch: &str) -> Option<String> {
    if let Some(value) = env::var_os(ENV_MANGOHUD_LIB) {
        let path = PathBuf::from(value);
        if path.is_file() && elf_matches_host(&path, host_arch) {
            return Some(path.display().to_string());
        }
    }
    for dir in mangohud_candidate_dirs(host_arch) {
        let shim = dir.join("libMangoHud_shim.so");
        if shim.is_file() && elf_matches_host(&shim, host_arch) {
            return Some(shim.display().to_string());
        }
        let main = dir.join("libMangoHud.so");
        if !main.is_file() || !elf_matches_host(&main, host_arch) {
            continue;
        }
        let dlsym = dir.join("libMangoHud_dlsym.so");
        if dlsym.is_file() && elf_matches_host(&dlsym, host_arch) {
            return Some(format!("{}:{}", dlsym.display(), main.display()));
        }
        return Some(main.display().to_string());
    }
    None
}

/// Where MangoHud's preload libraries live, in probe order. Debian/Ubuntu use
/// `.../<triplet>/mangohud`, Arch/SteamOS install flat `/usr/lib` (or
/// `/usr/lib64`), and users can drop a build under `~/.local/lib/mangohud`.
fn mangohud_candidate_dirs(host_arch: &str) -> Vec<PathBuf> {
    let triplet = match host_arch {
        "aarch64" => "aarch64-linux-gnu",
        _ => "x86_64-linux-gnu",
    };
    let mut dirs = vec![
        PathBuf::from(format!("/usr/lib/{triplet}/mangohud")),
        PathBuf::from(format!("/usr/lib/{triplet}")),
        PathBuf::from("/usr/lib/mangohud"),
        PathBuf::from("/usr/lib64/mangohud"),
        PathBuf::from("/usr/lib64"),
        PathBuf::from("/usr/local/lib/mangohud"),
        // SteamOS/Arch: flat library directory.
        PathBuf::from("/usr/lib"),
        PathBuf::from("/usr/local/lib"),
    ];
    if let Some(home) = env::var_os("HOME") {
        dirs.push(PathBuf::from(home).join(".local/lib/mangohud"));
    }
    dirs
}

fn elf_matches_host(path: &Path, host_arch: &str) -> bool {
    let mut file = match File::open(path) {
        Ok(file) => file,
        Err(_) => return false,
    };
    let mut header = [0u8; 20];
    if file.read_exact(&mut header).is_err() {
        return false;
    }
    match parse_elf_machine(&header) {
        Some((2, 0x3e)) => host_arch == "x86_64",
        Some((2, 0xb7)) => host_arch == "aarch64",
        _ => false,
    }
}

pub(crate) struct MangohudFeed {
    dir: PathBuf,
    file: Option<File>,
    offset: u64,
    header: Option<HashMap<String, usize>>,
    created: Instant,
    warned: bool,
    latest: Option<(f64, f64)>,
}

impl MangohudFeed {
    pub(crate) fn new(dir: PathBuf) -> MangohudFeed {
        MangohudFeed {
            dir,
            file: None,
            offset: 0,
            header: None,
            created: Instant::now(),
            warned: false,
            latest: None,
        }
    }

    fn open(&mut self) -> Option<()> {
        let entries = fs::read_dir(&self.dir).ok()?;
        let mut candidate: Option<PathBuf> = None;
        for entry in entries.flatten() {
            let path = entry.path();
            if path.extension().and_then(|ext| ext.to_str()) == Some("csv") {
                candidate = Some(path);
            }
        }
        let path = candidate?;
        self.file = File::open(path).ok();
        self.offset = 0;
        Some(())
    }

    pub(crate) fn poll(&mut self) -> Option<(f64, f64)> {
        if self.file.is_none() {
            self.open()?;
        }
        let file = self.file.as_mut()?;
        file.seek(SeekFrom::Start(self.offset)).ok()?;
        let mut text = String::new();
        file.read_to_string(&mut text).ok()?;
        if text.is_empty() {
            return self.latest;
        }
        let end = text.rfind('\n')? + 1;
        let complete = &text[..end];
        self.offset += complete.len() as u64;
        for line in complete.lines() {
            let line = line.trim_end_matches('\r');
            if line.is_empty() {
                continue;
            }
            if self.header.is_none() {
                if line
                    .split(',')
                    .any(|cell| cell.trim().eq_ignore_ascii_case("fps"))
                {
                    self.header = Some(parse_mangohud_header(line));
                }
                continue;
            }
            if let Some(row) = self
                .header
                .as_ref()
                .and_then(|header| parse_mangohud_row(line, header))
            {
                self.latest = Some(row);
            }
        }
        self.latest
    }

    pub(crate) fn take_warning(&mut self) -> Option<String> {
        if self.file.is_none() && !self.warned && self.created.elapsed() >= MANGOHUD_WAIT {
            self.warned = true;
            return Some("mangohud: no log file appeared (driver/version?)".to_string());
        }
        None
    }
}

pub(crate) struct MarkerFeed {
    prefix: String,
    latest: Option<f64>,
}

impl MarkerFeed {
    pub(crate) fn new(prefix: Option<String>) -> MarkerFeed {
        MarkerFeed {
            prefix: prefix.unwrap_or_default(),
            latest: None,
        }
    }

    pub(crate) fn enabled(&self) -> bool {
        !self.prefix.is_empty()
    }

    pub(crate) fn observe(&mut self, line: &str) {
        if self.prefix.is_empty() {
            return;
        }
        if let Some(value) = parse_marker_line(line, &self.prefix) {
            self.latest = Some(value);
        }
    }

    pub(crate) fn latest(&self) -> Option<f64> {
        self.latest
    }
}

/// gamescope's passive stats pipe (`$XDG_RUNTIME_DIR/gamescope-stats/stats.pipe`
/// on SteamOS). It publishes `fps=<value>` and `focus=<appid>` about once per
/// second, so a supervisor can read the compositor's own frame rate without
/// injecting MangoHud into a gamescope/mangoapp session.
///
/// The pipe is opened `O_NONBLOCK`, and `fps` is only trusted while the focused
/// app id matches the expected Steam app (otherwise the value belongs to the
/// Steam UI or another window). Without an expected app id every value is kept.
pub(crate) struct GamescopeFeed {
    path: PathBuf,
    file: Option<File>,
    buffer: String,
    latest: Option<(f64, Instant)>,
    focus: Option<u32>,
    expected: Option<u32>,
    focus_seen: u64,
    focus_matched: u64,
    warning: Option<String>,
}

impl GamescopeFeed {
    pub(crate) fn path() -> Option<PathBuf> {
        if let Some(path) = env::var_os(ENV_GAMESCOPE_STATS) {
            return Some(PathBuf::from(path));
        }
        let runtime = env::var_os("XDG_RUNTIME_DIR")?;
        let path = PathBuf::from(runtime).join("gamescope-stats/stats.pipe");
        Some(path)
    }

    pub(crate) fn available() -> bool {
        Self::path().map(|path| path.exists()).unwrap_or(false)
    }

    pub(crate) fn new(expected: Option<u32>) -> GamescopeFeed {
        let mut feed = GamescopeFeed {
            path: Self::path().unwrap_or_default(),
            file: None,
            buffer: String::new(),
            latest: None,
            focus: None,
            expected,
            focus_seen: 0,
            focus_matched: 0,
            warning: None,
        };
        feed.open();
        feed
    }

    fn open(&mut self) -> Option<()> {
        if self.file.is_some() {
            return Some(());
        }
        if self.path.as_os_str().is_empty() {
            return None;
        }
        match OpenOptions::new()
            .read(true)
            .custom_flags(O_NONBLOCK)
            .open(&self.path)
        {
            Ok(file) => {
                self.file = Some(file);
                Some(())
            }
            Err(err) => {
                self.warning.get_or_insert_with(|| {
                    format!(
                        "gamescope stats: cannot open {}: {err}",
                        self.path.display()
                    )
                });
                None
            }
        }
    }

    /// Drains the pipe and returns the newest trusted fps value.
    pub(crate) fn poll(&mut self) -> Option<f64> {
        self.open();
        self.file.as_ref()?;
        let mut chunk = [0u8; 4096];
        // The fd is non-blocking: EAGAIN just means "no new stats this tick".
        while let Some(file) = self.file.as_mut() {
            let read = match file.read(&mut chunk) {
                Ok(0) | Err(_) => break,
                Ok(read) => read,
            };
            self.buffer
                .push_str(&String::from_utf8_lossy(&chunk[..read]));
            let mut lines = Vec::new();
            while let Some(position) = self.buffer.find('\n') {
                lines.push(self.buffer.drain(..=position).collect::<String>());
            }
            for line in lines {
                self.observe(line.trim_end());
            }
        }
        self.latest().map(|(fps, _)| fps)
    }

    fn observe(&mut self, line: &str) {
        if let Some(value) = line.strip_prefix("fps=") {
            if let Ok(fps) = value.trim().parse::<f64>() {
                if fps.is_finite() && fps >= 0.0 {
                    self.latest = Some((fps, Instant::now()));
                }
            }
        } else if let Some(value) = line.strip_prefix("focus=") {
            if let Ok(appid) = value.trim().parse::<u32>() {
                self.focus = Some(appid);
                self.focus_seen += 1;
                if self
                    .expected
                    .map(|expected| expected == appid)
                    .unwrap_or(true)
                {
                    self.focus_matched += 1;
                }
            }
        }
    }

    fn latest(&self) -> Option<(f64, Instant)> {
        let (fps, at) = self.latest?;
        // Stats are per second: anything older than two intervals is stale.
        if at.elapsed() > Duration::from_secs(3) {
            return None;
        }
        if let Some(expected) = self.expected {
            if self.focus.is_some() && self.focus != Some(expected) {
                return None;
            }
        }
        Some((fps, at))
    }

    pub(crate) fn focus(&self) -> Option<u32> {
        self.focus
    }

    /// Percentage of stats updates whose `focus=` matched the expected app id.
    pub(crate) fn focus_pct(&self) -> Option<f64> {
        if self.focus_seen == 0 {
            return None;
        }
        Some(self.focus_matched as f64 / self.focus_seen as f64 * 100.0)
    }

    pub(crate) fn take_warning(&mut self) -> Option<String> {
        self.warning.take()
    }
}

/// The expected Steam app id from the environment (Steam sets these when it
/// launches a game; `run-game.sh` sets them for ssh runs).
pub(crate) fn expected_appid() -> Option<u32> {
    ["SteamAppId", "SteamGameId"]
        .iter()
        .find_map(|name| env::var(name).ok())
        .and_then(|value| value.trim().parse::<u32>().ok())
}

fn read_proc_stat(pid: u32) -> Option<ProcStat> {
    let text = fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    parse_proc_stat(&text)
}

fn children_of(pid: u32) -> Option<Vec<u32>> {
    let path = format!("/proc/{pid}/task/{pid}/children");
    read_trim(Path::new(&path)).map(|text| parse_children(&text))
}

fn children_via_scan(pid: u32) -> Vec<u32> {
    let mut children = Vec::new();
    if let Ok(entries) = fs::read_dir("/proc") {
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().into_owned();
            let Ok(candidate) = name.parse::<u32>() else {
                continue;
            };
            if let Some(stat) = read_proc_stat(candidate) {
                if stat.ppid == pid {
                    children.push(candidate);
                }
            }
        }
    }
    children
}

fn process_tree(root: u32) -> Vec<u32> {
    let mut seen = vec![root];
    let mut queue = vec![root];
    while let Some(pid) = queue.pop() {
        if seen.len() >= 64 {
            break;
        }
        let children = children_of(pid).unwrap_or_else(|| children_via_scan(pid));
        for child in children {
            if !seen.contains(&child) && seen.len() < 64 {
                seen.push(child);
                queue.push(child);
            }
        }
    }
    seen
}

fn clock_ticks() -> u64 {
    unsafe {
        let value = sysconf(SC_CLK_TCK);
        if value > 0 {
            value as u64
        } else {
            100
        }
    }
}

fn page_size() -> u64 {
    unsafe {
        let value = sysconf(SC_PAGESIZE);
        if value > 0 {
            value as u64
        } else {
            4096
        }
    }
}

const CSV_HEADER: &str = "t_s,wall_s,game_pid,game_threads,game_cpu_cores,game_cpu_user_cores,game_cpu_sys_cores,game_cpu_pct,sys_cpu_pct,load1,psi_cpu_some_pct,game_rss_mb,game_pss_mb,game_ram_pct,sys_ram_used_pct,game_read_mb_s,game_write_mb_s,cpu_freq_mhz,cpu_temp_c,soc_power_w,gpu_busy_pct,gpu_freq_mhz,gpu_power_w,gpu_temp_c,gpu_junction_c,bat_power_w,bat_pct,bat_status,fps,frametime_ms";

pub(crate) struct Sampler {
    opts: Options,
    pid: u32,
    mode: String,
    argv: Vec<String>,
    started_at: u64,
    start: Instant,
    last_tick: Instant,
    next_tick: Instant,
    last_checkpoint: Instant,
    elapsed: f64,
    samples: u64,
    gaps: u64,
    report_dir: PathBuf,
    csv_path: PathBuf,
    csv: Option<File>,
    sensors: Sensors,
    host: HostInfo,
    prev_cpu: HashMap<u32, (u64, u64)>,
    prev_io: Option<(u64, u64)>,
    prev_stat: Option<(u64, u64)>,
    prev_psi: Option<u64>,
    all: AccSet,
    steady: AccSet,
    last_fps_source: Option<&'static str>,
    gamescope_focus: Option<u32>,
    gamescope_focus_pct: Option<f64>,
}

impl Sampler {
    pub(crate) fn new(
        opts: &Options,
        pid: u32,
        report_dir: &Path,
        mode: &str,
        argv: &[String],
    ) -> Sampler {
        let _ = fs::create_dir_all(report_dir);
        let csv_path = report_dir.join("last.csv");
        let csv = OpenOptions::new()
            .create(true)
            .truncate(true)
            .write(true)
            .open(&csv_path)
            .ok()
            .and_then(|mut file| {
                writeln!(file, "{CSV_HEADER}").ok()?;
                file.flush().ok()?;
                Some(file)
            });
        let sensors = discover_sensors();
        let host = host_info(sensors.total_ram_mb);
        let now = Instant::now();
        Sampler {
            opts: opts.clone(),
            pid,
            mode: mode.to_string(),
            argv: argv.to_vec(),
            started_at: now_epoch(),
            start: now,
            last_tick: now,
            next_tick: now,
            last_checkpoint: now,
            elapsed: 0.0,
            samples: 0,
            gaps: 0,
            report_dir: report_dir.to_path_buf(),
            csv_path,
            csv,
            sensors,
            host,
            prev_cpu: HashMap::new(),
            prev_io: None,
            prev_stat: None,
            prev_psi: None,
            all: AccSet::default(),
            steady: AccSet::default(),
            last_fps_source: None,
            gamescope_focus: None,
            gamescope_focus_pct: None,
        }
    }

    /// Facts for `last-run.log` / stderr, discovered once at launch.
    pub(crate) fn facts(&self) -> Vec<(String, String)> {
        let mut facts = vec![
            (
                "measure_csv".to_string(),
                self.csv_path.display().to_string(),
            ),
            (
                "measure_interval_s".to_string(),
                format!("{:.2}", self.opts.interval.as_secs_f64()),
            ),
            (
                "measure_fps_mode".to_string(),
                self.opts.fps.as_str().to_string(),
            ),
        ];
        if let Some(source) = &self.sensors.cpu_temp_source {
            facts.push(("measure_cpu_temp_source".to_string(), source.clone()));
        }
        if let Some(gpu) = &self.sensors.gpu {
            facts.push(("measure_gpu_source".to_string(), gpu.name.clone()));
            if let Some(max_mhz) = gpu.freq_max_mhz() {
                facts.push((
                    "measure_gpu_freq_max_mhz".to_string(),
                    format!("{max_mhz:.0}"),
                ));
            }
        }
        if let Some(battery) = &self.sensors.battery {
            facts.push(("measure_battery".to_string(), battery.name.clone()));
        }
        if let Some(source) = self.sensors.power_source() {
            facts.push(("measure_cpu_power".to_string(), source));
        }
        if let Some(path) = GamescopeFeed::path() {
            if path.exists() {
                facts.push((
                    "measure_gamescope_stats".to_string(),
                    path.display().to_string(),
                ));
            }
        }
        if let Some(status) = self
            .sensors
            .battery
            .as_ref()
            .and_then(|battery| read_trim(&battery.dir.join("status")))
        {
            facts.push(("measure_battery_status".to_string(), status));
        }
        if let Some(total) = self.sensors.total_ram_mb {
            facts.push(("measure_ram_total_mb".to_string(), format!("{total:.0}")));
        }
        if !self.sensors.warnings.is_empty() {
            facts.push((
                "measure_warnings".to_string(),
                self.sensors.warnings.join("; "),
            ));
        }
        facts
    }

    pub(crate) fn due(&self, now: Instant) -> bool {
        now >= self.next_tick
    }
}

fn host_info(ram_total_mb: Option<f64>) -> HostInfo {
    let kernel = read_trim(Path::new("/proc/sys/kernel/osrelease")).unwrap_or_default();
    let cpu_model = fs::read_to_string("/proc/cpuinfo")
        .ok()
        .and_then(|text| {
            text.lines().find_map(|line| {
                let (key, value) = line.split_once(':')?;
                match key.trim() {
                    "model name" | "Hardware" | "Processor" => Some(value.trim().to_string()),
                    _ => None,
                }
            })
        })
        .unwrap_or_else(|| "unknown".to_string());
    HostInfo {
        arch: env::consts::ARCH.to_string(),
        cpus: std::thread::available_parallelism()
            .map(|value| value.get() as u64)
            .unwrap_or(1),
        kernel,
        cpu_model,
        ram_total_mb,
    }
}

#[derive(Debug, Default)]
struct Sample {
    t_s: f64,
    wall_s: u64,
    pid: u32,
    threads: Option<u64>,
    cpu_cores: Option<f64>,
    cpu_user: Option<f64>,
    cpu_sys: Option<f64>,
    cpu_pct: Option<f64>,
    sys_cpu_pct: Option<f64>,
    load1: Option<f64>,
    psi: Option<f64>,
    rss_mb: Option<f64>,
    pss_mb: Option<f64>,
    ram_pct: Option<f64>,
    sys_ram_pct: Option<f64>,
    read_mb_s: Option<f64>,
    write_mb_s: Option<f64>,
    cpu_freq: Option<f64>,
    cpu_temp: Option<f64>,
    soc_power: Option<f64>,
    gpu_busy: Option<f64>,
    gpu_freq: Option<f64>,
    gpu_power: Option<f64>,
    gpu_temp: Option<f64>,
    gpu_junction: Option<f64>,
    bat_power: Option<f64>,
    bat_pct: Option<f64>,
    bat_status: Option<String>,
    fps: Option<f64>,
    frametime: Option<f64>,
}

#[derive(Debug, Default, Clone)]
struct AccSet {
    rows: u64,
    first_t: Option<f64>,
    last_t: Option<f64>,
    fps: Acc,
    frametime: Acc,
    cpu_cores: Acc,
    cpu_pct: Acc,
    sys_cpu_pct: Acc,
    psi: Acc,
    rss: Acc,
    pss: Acc,
    ram_pct: Acc,
    sys_ram_pct: Acc,
    cpu_freq: Acc,
    cpu_temp: Acc,
    soc_power: Acc,
    gpu_busy: Acc,
    gpu_freq: Acc,
    gpu_power: Acc,
    gpu_temp: Acc,
    bat_power: Acc,
    power_w: Acc,
    energy_wh: f64,
    power_basis: Option<String>,
    stalled: u64,
    bat_first: Option<(f64, f64)>,
    bat_last: Option<(f64, f64)>,
}

fn power_basis(sample: &Sample) -> Option<(&'static str, f64)> {
    if let Some(power) = sample.bat_power {
        return Some(("battery", power));
    }
    match (sample.soc_power, sample.gpu_power) {
        (Some(soc), Some(gpu)) => Some(("soc+gpu", soc + gpu)),
        (Some(soc), None) => Some(("soc", soc)),
        (None, Some(gpu)) => Some(("gpu", gpu)),
        (None, None) => None,
    }
}

impl AccSet {
    fn record(&mut self, sample: &Sample, dt: f64) {
        self.rows += 1;
        self.first_t.get_or_insert(sample.t_s);
        self.last_t = Some(sample.t_s);
        if let Some(fps) = sample.fps {
            if fps > 0.0 {
                self.fps.add(fps);
            } else {
                self.stalled += 1;
            }
        }
        self.frametime.add_opt(sample.frametime);
        self.cpu_cores.add_opt(sample.cpu_cores);
        self.cpu_pct.add_opt(sample.cpu_pct);
        self.sys_cpu_pct.add_opt(sample.sys_cpu_pct);
        self.psi.add_opt(sample.psi);
        self.rss.add_opt(sample.rss_mb);
        self.pss.add_opt(sample.pss_mb);
        self.ram_pct.add_opt(sample.ram_pct);
        self.sys_ram_pct.add_opt(sample.sys_ram_pct);
        self.cpu_freq.add_opt(sample.cpu_freq);
        self.cpu_temp.add_opt(sample.cpu_temp);
        self.soc_power.add_opt(sample.soc_power);
        self.gpu_busy.add_opt(sample.gpu_busy);
        self.gpu_freq.add_opt(sample.gpu_freq);
        self.gpu_power.add_opt(sample.gpu_power);
        self.gpu_temp.add_opt(sample.gpu_temp);
        self.bat_power.add_opt(sample.bat_power);
        if let Some((basis, watts)) = power_basis(sample) {
            self.power_w.add(watts);
            self.energy_wh += watts * dt / 3600.0;
            if self.power_basis.is_none() {
                self.power_basis = Some(basis.to_string());
            }
        }
        if let (Some(power), Some(pct)) = (sample.bat_power, sample.bat_pct) {
            if power > 0.0 {
                self.bat_first.get_or_insert((sample.t_s, pct));
                self.bat_last = Some((sample.t_s, pct));
            }
        }
    }

    fn metrics(&self) -> Vec<Metric> {
        vec![
            Metric {
                name: "fps",
                unit: "fps",
                stats: self.fps.stats(),
            },
            Metric {
                name: "frametime_ms",
                unit: "ms",
                stats: self.frametime.stats(),
            },
            Metric {
                name: "cpu_cores",
                unit: "cores",
                stats: self.cpu_cores.stats(),
            },
            Metric {
                name: "cpu_pct",
                unit: "%",
                stats: self.cpu_pct.stats(),
            },
            Metric {
                name: "sys_cpu_pct",
                unit: "%",
                stats: self.sys_cpu_pct.stats(),
            },
            Metric {
                name: "psi_cpu_some_pct",
                unit: "%",
                stats: self.psi.stats(),
            },
            Metric {
                name: "game_rss_mb",
                unit: "MB",
                stats: self.rss.stats(),
            },
            Metric {
                name: "game_pss_mb",
                unit: "MB",
                stats: self.pss.stats(),
            },
            Metric {
                name: "game_ram_pct",
                unit: "%",
                stats: self.ram_pct.stats(),
            },
            Metric {
                name: "sys_ram_used_pct",
                unit: "%",
                stats: self.sys_ram_pct.stats(),
            },
            Metric {
                name: "cpu_freq_mhz",
                unit: "MHz",
                stats: self.cpu_freq.stats(),
            },
            Metric {
                name: "cpu_temp_c",
                unit: "C",
                stats: self.cpu_temp.stats(),
            },
            Metric {
                name: "soc_power_w",
                unit: "W",
                stats: self.soc_power.stats(),
            },
            Metric {
                name: "gpu_busy_pct",
                unit: "%",
                stats: self.gpu_busy.stats(),
            },
            Metric {
                name: "gpu_freq_mhz",
                unit: "MHz",
                stats: self.gpu_freq.stats(),
            },
            Metric {
                name: "gpu_power_w",
                unit: "W",
                stats: self.gpu_power.stats(),
            },
            Metric {
                name: "gpu_temp_c",
                unit: "C",
                stats: self.gpu_temp.stats(),
            },
            Metric {
                name: "battery_power_w",
                unit: "W",
                stats: self.bat_power.stats(),
            },
        ]
    }

    fn derived(&self) -> Derived {
        let fps = self.fps.avg();
        let cores = self.cpu_cores.avg();
        let power = self.power_w.avg();
        let cpu_ms_per_frame = match (cores, fps) {
            (Some(cores), Some(fps)) if fps > 0.0 => Some(1000.0 * cores / fps),
            _ => None,
        };
        let joules_per_frame = match (power, fps) {
            (Some(power), Some(fps)) if fps > 0.0 => Some(power / fps),
            _ => None,
        };
        let fps_per_watt = match (fps, power) {
            (Some(fps), Some(power)) if power > 0.0 => Some(fps / power),
            _ => None,
        };
        let energy_wh = if self.energy_wh > 0.0 {
            Some(self.energy_wh)
        } else {
            None
        };
        let battery_pct_per_hour = match (self.bat_first, self.bat_last) {
            (Some((t0, p0)), Some((t1, p1))) if t1 > t0 && p1 < p0 => {
                Some((p0 - p1) / (t1 - t0) * 3600.0)
            }
            _ => None,
        };
        Derived {
            cpu_ms_per_frame,
            joules_per_frame,
            fps_per_watt,
            energy_wh,
            battery_pct_per_hour,
            power_basis: self.power_basis.clone(),
            power_avg_w: power,
        }
    }
}

#[derive(Debug, Default)]
struct ProcessMetrics {
    main_pid: u32,
    threads: u64,
    rss_mb: Option<f64>,
    pss_mb: Option<f64>,
    cpu_user: Option<f64>,
    cpu_sys: Option<f64>,
    cpu_cores: Option<f64>,
    cpu_pct: Option<f64>,
    sys_cpu_pct: Option<f64>,
    load1: Option<f64>,
    psi: Option<f64>,
    read_mb_s: Option<f64>,
    write_mb_s: Option<f64>,
}

impl Sampler {
    fn process_metrics(&mut self, dt: f64, gap: bool) -> ProcessMetrics {
        let hz = clock_ticks() as f64;
        let page = page_size() as f64;
        let tree = process_tree(self.pid);
        let mut user_ticks = 0u64;
        let mut sys_ticks = 0u64;
        let mut rss_pages = 0u64;
        let mut threads = 0u64;
        let mut main_pid = self.pid;
        let mut main_rss = 0u64;
        let mut next_prev = HashMap::new();
        for pid in &tree {
            let Some(stat) = read_proc_stat(*pid) else {
                continue;
            };
            rss_pages += stat.rss_pages;
            if stat.rss_pages > main_rss {
                main_rss = stat.rss_pages;
                main_pid = *pid;
            }
            threads = threads.max(stat.threads);
            if let Some((prev_user, prev_sys)) = self.prev_cpu.get(pid) {
                user_ticks += stat.utime.saturating_sub(*prev_user);
                sys_ticks += stat.stime.saturating_sub(*prev_sys);
            }
            next_prev.insert(*pid, (stat.utime, stat.stime));
        }
        self.prev_cpu = next_prev;

        let (cpu_user, cpu_sys) = if gap {
            (None, None)
        } else {
            (
                Some(user_ticks as f64 / hz / dt),
                Some(sys_ticks as f64 / hz / dt),
            )
        };
        let cpu_cores = match (cpu_user, cpu_sys) {
            (Some(user), Some(sys)) => Some(user + sys),
            _ => None,
        };
        let cpus = self.host.cpus.max(1) as f64;
        let cpu_pct = cpu_cores.map(|cores| cores / cpus * 100.0);

        let io = fs::read_to_string(format!("/proc/{main_pid}/io"))
            .ok()
            .and_then(|text| parse_io(&text));
        let (read_mb_s, write_mb_s) = match (io, self.prev_io) {
            (Some((read, write)), Some((prev_read, prev_write))) if !gap => (
                Some(read.saturating_sub(prev_read) as f64 / 1_000_000.0 / dt),
                Some(write.saturating_sub(prev_write) as f64 / 1_000_000.0 / dt),
            ),
            _ => (None, None),
        };
        self.prev_io = io;

        let pss_mb = if self.samples % 10 == 0 {
            fs::read_to_string(format!("/proc/{main_pid}/smaps_rollup"))
                .ok()
                .and_then(|text| parse_pss_kb(&text))
        } else {
            None
        };

        let stat_cpu = fs::read_to_string("/proc/stat")
            .ok()
            .and_then(|text| parse_stat_cpu(&text));
        let sys_cpu_pct = match (stat_cpu, self.prev_stat) {
            (Some((total, idle)), Some((prev_total, prev_idle))) if !gap && total > prev_total => {
                let busy = (total - prev_total).saturating_sub(idle.saturating_sub(prev_idle));
                Some(busy as f64 / (total - prev_total) as f64 * 100.0)
            }
            _ => None,
        };
        self.prev_stat = stat_cpu;

        let load1 = fs::read_to_string("/proc/loadavg")
            .ok()
            .and_then(|text| parse_loadavg(&text));
        let psi_total = fs::read_to_string("/proc/pressure/cpu")
            .ok()
            .and_then(|text| parse_pressure_total(&text));
        let psi = match (psi_total, self.prev_psi) {
            (Some(total), Some(prev)) if !gap && total >= prev => {
                Some((total - prev) as f64 / 1_000_000.0 / dt * 100.0)
            }
            _ => None,
        };
        self.prev_psi = psi_total;

        ProcessMetrics {
            main_pid,
            threads,
            rss_mb: if page > 0.0 {
                Some(rss_pages as f64 * page / 1024.0 / 1024.0)
            } else {
                None
            },
            pss_mb,
            cpu_user,
            cpu_sys,
            cpu_cores,
            cpu_pct,
            sys_cpu_pct,
            load1,
            psi,
            read_mb_s,
            write_mb_s,
        }
    }
}

#[derive(Debug, Default)]
struct DeviceMetrics {
    cpu_freq: Option<f64>,
    cpu_temp: Option<f64>,
    soc_power: Option<f64>,
    gpu_busy: Option<f64>,
    gpu_freq: Option<f64>,
    gpu_power: Option<f64>,
    gpu_temp: Option<f64>,
    gpu_junction: Option<f64>,
    bat_power: Option<f64>,
    bat_pct: Option<f64>,
    bat_status: Option<String>,
    sys_ram_pct: Option<f64>,
    total_ram_mb: Option<f64>,
}

impl Sampler {
    fn device_metrics(&mut self, dt: f64) -> DeviceMetrics {
        let mut metrics = DeviceMetrics {
            cpu_freq: self.sensors.cpu_freq_mhz().map(|(avg, _max)| avg),
            cpu_temp: self.sensors.cpu_temp.as_ref().and_then(TempSource::read_c),
            soc_power: self.sensors.soc_watts(dt),
            ..DeviceMetrics::default()
        };
        if let Some(gpu) = self.sensors.gpu.as_ref() {
            if let Some(path) = gpu.busy.as_ref() {
                if let Some(text) = read_trim(path) {
                    if gpu.busy_is_ratio {
                        let mut parts = text.split_whitespace();
                        let busy = parts.next().and_then(|value| value.parse::<f64>().ok());
                        let total = parts.next().and_then(|value| value.parse::<f64>().ok());
                        if let (Some(busy), Some(total)) = (busy, total) {
                            metrics.gpu_busy = Some(if total > 0.0 {
                                busy / total * 100.0
                            } else {
                                0.0
                            });
                        }
                    } else {
                        metrics.gpu_busy = text.parse::<f64>().ok();
                    }
                }
            }
            metrics.gpu_freq = gpu.freq_mhz();
            metrics.gpu_power = gpu
                .power_uw
                .as_ref()
                .and_then(|path| read_f64(path))
                .map(|microwatts| microwatts / 1_000_000.0);
            metrics.gpu_temp = gpu.temp.as_ref().and_then(TempSensor::read_c);
            metrics.gpu_junction = gpu.junction.as_ref().and_then(TempSensor::read_c);
        }
        if let Some(battery) = self.sensors.battery.as_ref() {
            metrics.bat_power = battery.power_w();
            metrics.bat_pct = battery.percent();
            metrics.bat_status = read_trim(&battery.dir.join("status"));
        }
        if let Some((used, total)) = self.sensors.ram() {
            metrics.sys_ram_pct = Some(used);
            metrics.total_ram_mb = Some(total);
        }
        metrics.total_ram_mb = metrics.total_ram_mb.or(self.host.ram_total_mb);
        metrics
    }
}

impl Sampler {
    fn sample(
        &mut self,
        now: Instant,
        marker: Option<&Arc<Mutex<MarkerFeed>>>,
        mangohud: &mut Option<MangohudFeed>,
        gamescope: &mut Option<GamescopeFeed>,
        dt: f64,
        gap: bool,
    ) -> Sample {
        let process = self.process_metrics(dt, gap);
        let device = self.device_metrics(dt);
        let ram_pct = match (process.rss_mb, device.total_ram_mb) {
            (Some(rss), Some(total)) if total > 0.0 => Some(rss / total * 100.0),
            _ => None,
        };
        let mut fps = None;
        let mut frametime = None;
        if let Some(feed) = gamescope.as_mut() {
            if let Some(value) = feed.poll() {
                fps = Some(value);
                frametime = Some(if value > 0.0 { 1000.0 / value } else { 0.0 });
                self.last_fps_source = Some("gamescope");
            }
            if let Some(warning) = feed.take_warning() {
                self.sensors.warn(&warning);
            }
        }
        if fps.is_none() {
            if let Some(feed) = mangohud.as_mut() {
                if let Some((value, frame)) = feed.poll() {
                    fps = Some(value);
                    frametime = Some(frame);
                    self.last_fps_source = Some("mangohud");
                }
                if let Some(warning) = feed.take_warning() {
                    self.sensors.warn(&warning);
                }
            }
        }
        if fps.is_none() {
            if let Some(feed) = marker {
                if let Ok(feed) = feed.lock() {
                    if feed.enabled() {
                        if let Some(value) = feed.latest() {
                            fps = Some(value);
                            frametime = Some(if value > 0.0 { 1000.0 / value } else { 0.0 });
                            self.last_fps_source = Some("marker");
                        }
                    }
                }
            }
        }
        Sample {
            t_s: now.duration_since(self.start).as_secs_f64(),
            wall_s: now_epoch(),
            pid: process.main_pid,
            threads: Some(process.threads),
            cpu_cores: process.cpu_cores,
            cpu_user: process.cpu_user,
            cpu_sys: process.cpu_sys,
            cpu_pct: process.cpu_pct,
            sys_cpu_pct: process.sys_cpu_pct,
            load1: process.load1,
            psi: process.psi,
            rss_mb: process.rss_mb,
            pss_mb: process.pss_mb,
            ram_pct,
            sys_ram_pct: device.sys_ram_pct,
            read_mb_s: process.read_mb_s,
            write_mb_s: process.write_mb_s,
            cpu_freq: device.cpu_freq,
            cpu_temp: device.cpu_temp,
            soc_power: device.soc_power,
            gpu_busy: device.gpu_busy,
            gpu_freq: device.gpu_freq,
            gpu_power: device.gpu_power,
            gpu_temp: device.gpu_temp,
            gpu_junction: device.gpu_junction,
            bat_power: device.bat_power,
            bat_pct: device.bat_pct,
            bat_status: device.bat_status,
            fps,
            frametime,
        }
    }
}

impl Sampler {
    pub(crate) fn tick(
        &mut self,
        now: Instant,
        marker: Option<&Arc<Mutex<MarkerFeed>>>,
        mangohud: &mut Option<MangohudFeed>,
        gamescope: &mut Option<GamescopeFeed>,
    ) {
        let dt = now.duration_since(self.last_tick).as_secs_f64();
        if dt <= 0.0 {
            self.next_tick = now + self.opts.interval;
            return;
        }
        let gap = dt > self.opts.interval.as_secs_f64() * 5.0;
        let warmup = self.samples == 0;
        let sample = self.sample(now, marker, mangohud, gamescope, dt, gap || warmup);
        if let Some(feed) = gamescope.as_ref() {
            self.gamescope_focus = feed.focus();
            self.gamescope_focus_pct = feed.focus_pct();
        }
        self.write_csv(&sample);
        self.all.record(&sample, dt);
        if sample.t_s >= self.opts.ignore_start.as_secs_f64() {
            self.steady.record(&sample, dt);
        }
        self.samples += 1;
        self.elapsed = sample.t_s;
        if gap {
            self.gaps += 1;
        }
        if now.duration_since(self.last_checkpoint) >= CHECKPOINT_EVERY {
            self.last_checkpoint = now;
            self.write_checkpoint();
        }
        if self.opts.verbose {
            eprintln!(
                "nativizer: measure t={:.1}s cpu={} ram={} temp={} fps={}",
                sample.t_s,
                opt3(sample.cpu_cores),
                opt1_mb(sample.rss_mb),
                opt2(sample.cpu_temp),
                opt2(sample.fps)
            );
        }
        self.last_tick = now;
        self.next_tick = now + self.opts.interval;
    }

    fn write_csv(&mut self, sample: &Sample) {
        let Some(file) = self.csv.as_mut() else {
            return;
        };
        let threads = sample
            .threads
            .map(|value| value.to_string())
            .unwrap_or_default();
        let status = sample.bat_status.clone().unwrap_or_default();
        let row = format!(
            "{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{},{}",
            fmt(sample.t_s, 3),
            sample.wall_s,
            sample.pid,
            threads,
            fmt_opt(sample.cpu_cores, 3),
            fmt_opt(sample.cpu_user, 3),
            fmt_opt(sample.cpu_sys, 3),
            fmt_opt(sample.cpu_pct, 2),
            fmt_opt(sample.sys_cpu_pct, 2),
            fmt_opt(sample.load1, 2),
            fmt_opt(sample.psi, 2),
            fmt_opt(sample.rss_mb, 1),
            fmt_opt(sample.pss_mb, 1),
            fmt_opt(sample.ram_pct, 2),
            fmt_opt(sample.sys_ram_pct, 2),
            fmt_opt(sample.read_mb_s, 3),
            fmt_opt(sample.write_mb_s, 3),
            fmt_opt(sample.cpu_freq, 1),
            fmt_opt(sample.cpu_temp, 1),
            fmt_opt(sample.soc_power, 2),
            fmt_opt(sample.gpu_busy, 1),
            fmt_opt(sample.gpu_freq, 1),
            fmt_opt(sample.gpu_power, 2),
            fmt_opt(sample.gpu_temp, 1),
            fmt_opt(sample.gpu_junction, 1),
            fmt_opt(sample.bat_power, 2),
            fmt_opt(sample.bat_pct, 1),
            status,
            fmt_opt(sample.fps, 2),
            fmt_opt(sample.frametime, 2)
        );
        if writeln!(file, "{row}").is_ok() {
            let _ = file.flush();
        }
    }
}

fn fmt(value: f64, digits: usize) -> String {
    format!("{value:.digits$}")
}

fn fmt_opt(value: Option<f64>, digits: usize) -> String {
    value.map(|value| fmt(value, digits)).unwrap_or_default()
}

fn opt1_mb(value: Option<f64>) -> String {
    value.map(mb_human).unwrap_or_else(|| "n/a".to_string())
}

impl Sampler {
    pub(crate) fn snapshot(&self, complete: bool, end: Option<EndState>) -> Summary {
        let startup_window = self.steady.rows == 0;
        let set = if startup_window {
            &self.all
        } else {
            &self.steady
        };
        let mut warnings = self.sensors.warnings.clone();
        if startup_window {
            warnings.push(format!(
                "run shorter than --ignore-start ({:.1} s); reporting startup window",
                self.opts.ignore_start.as_secs_f64()
            ));
        }
        if self.last_fps_source.is_none() && self.opts.fps != FpsMode::Off {
            warnings
                .push("fps unavailable: no gamescope stats, MangoHud log or marker".to_string());
        }
        if let Some(pct) = self.gamescope_focus_pct {
            if expected_appid().is_some() && pct < 50.0 {
                warnings.push(format!(
                    "gamescope focused the expected app for only {pct:.0}% of samples (window not presented?)"
                ));
            }
        }
        if self.last_fps_source == Some("gamescope") && expected_appid().is_none() {
            warnings.push(
                "gamescope fps is the compositor rate when no SteamAppId is set for attribution"
                    .to_string(),
            );
        }
        warnings.dedup();
        let end = end.unwrap_or_default();
        let steady_state_s = if startup_window {
            set.last_t.unwrap_or(0.0)
        } else {
            match (set.first_t, set.last_t) {
                (Some(first), Some(last)) => last - first,
                _ => 0.0,
            }
        };
        Summary {
            complete,
            mode: self.mode.clone(),
            started_at: self.started_at,
            host: self.host.clone(),
            game_pid: self.pid,
            argv: self.argv.clone(),
            exit: end.exit,
            signal: end.signal,
            fallback: end.fallback,
            marker: end.marker,
            elapsed_s: self.elapsed,
            ignored_start_s: self.opts.ignore_start.as_secs_f64(),
            interval_s: self.opts.interval.as_secs_f64(),
            rows: self.samples,
            samples: set.rows,
            steady_state_s,
            startup_window,
            gaps: self.gaps,
            stalled_s: set.stalled,
            sources: Sources {
                fps: self.last_fps_source.map(str::to_string),
                cpu_temp: self.sensors.cpu_temp_source.clone(),
                gpu: self.sensors.gpu.as_ref().map(|gpu| gpu.name.clone()),
                battery: self
                    .sensors
                    .battery
                    .as_ref()
                    .map(|battery| battery.name.clone()),
                cpu_power: self.sensors.power_source(),
            },
            gamescope_focus: self.gamescope_focus,
            gamescope_focus_pct: self.gamescope_focus_pct,
            metrics: set.metrics(),
            derived: set.derived(),
            warnings,
            csv_path: self.csv_path.clone(),
        }
    }

    fn write_checkpoint(&self) {
        let summary = self.snapshot(false, None);
        let _ = fs::write(
            self.report_dir.join("last-report.json"),
            summary.render_json(),
        );
    }
}

pub(crate) fn emit(summary: &Summary, opts: &Options) {
    let dir = summary
        .csv_path
        .parent()
        .map(Path::to_path_buf)
        .unwrap_or_else(|| PathBuf::from("."));
    let _ = fs::create_dir_all(&dir);
    let text = summary.render_text();
    let json = summary.render_json();
    let _ = fs::write(dir.join("last-report.txt"), &text);
    let _ = fs::write(dir.join("last-report.json"), &json);
    if opts.json {
        print!("{json}");
        let _ = io::stdout().flush();
    } else {
        eprint!("{text}");
        let _ = io::stderr().flush();
    }
}

pub(crate) fn facts(summary: &Summary) -> Vec<(String, String)> {
    let mut facts = vec![
        (
            "measure_report".to_string(),
            summary
                .csv_path
                .parent()
                .map(|dir| dir.join("last-report.txt").display().to_string())
                .unwrap_or_default(),
        ),
        (
            "measure_window_s".to_string(),
            format!("{:.1}", summary.steady_state_s),
        ),
        ("measure_samples".to_string(), summary.samples.to_string()),
    ];
    if let Some(stat) = summary.stat("fps") {
        facts.push(("measure_fps_avg".to_string(), format!("{:.1}", stat.avg)));
        facts.push(("measure_fps_worst".to_string(), format!("{:.1}", stat.min)));
    }
    if let Some(stat) = summary.stat("cpu_cores") {
        facts.push((
            "measure_cpu_cores_avg".to_string(),
            format!("{:.2}", stat.avg),
        ));
    }
    if let Some(stat) = summary.stat("game_rss_mb") {
        facts.push(("measure_ram_mb_avg".to_string(), format!("{:.0}", stat.avg)));
    }
    if let Some(stat) = summary.stat("game_ram_pct") {
        facts.push((
            "measure_ram_pct_avg".to_string(),
            format!("{:.1}", stat.avg),
        ));
    }
    if let Some(stat) = summary.stat("cpu_temp_c") {
        facts.push((
            "measure_cpu_temp_max_c".to_string(),
            format!("{:.1}", stat.max),
        ));
    }
    if let Some(stat) = summary.stat("gpu_power_w") {
        facts.push((
            "measure_gpu_power_avg_w".to_string(),
            format!("{:.1}", stat.avg),
        ));
    }
    if let Some(stat) = summary.stat("battery_power_w") {
        facts.push((
            "measure_battery_power_avg_w".to_string(),
            format!("{:.1}", stat.avg),
        ));
    }
    if let Some(value) = summary.derived.joules_per_frame {
        facts.push((
            "measure_joules_per_frame".to_string(),
            format!("{value:.3}"),
        ));
    }
    if !summary.warnings.is_empty() {
        facts.push(("measure_warnings".to_string(), summary.warnings.join("; ")));
    }
    facts
}

pub(crate) fn cmd_report(args: &[String]) -> io::Result<ExitCode> {
    let mut json = false;
    let mut dir = report_dir(&Options::from_env());
    let mut index = 0;
    while index < args.len() {
        match args[index].as_str() {
            "--json" => {
                json = true;
                index += 1;
            }
            "--report" => {
                let value = args
                    .get(index + 1)
                    .ok_or_else(|| invalid("--report needs a directory".to_string()))?;
                dir = PathBuf::from(value);
                index += 2;
            }
            other => {
                return Err(invalid(format!(
                    "unknown option for report: {other} (use --json or --report DIR)"
                )))
            }
        }
    }
    let path = dir.join(if json {
        "last-report.json"
    } else {
        "last-report.txt"
    });
    let text = fs::read_to_string(&path).map_err(|err| {
        io::Error::new(
            err.kind(),
            format!(
                "no measurement report at {}: {err}; run a measured launch first",
                path.display()
            ),
        )
    })?;
    print!("{text}");
    if !text.ends_with('\n') {
        println!();
    }
    let _ = io::stdout().flush();
    Ok(ExitCode::SUCCESS)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(values: &[&str]) -> Vec<String> {
        values.iter().map(|value| value.to_string()).collect()
    }

    #[test]
    fn parses_proc_stat_with_spaces_in_comm() {
        let text = "1234 (java (minecraft) server) S 1 1234 1234 0 -1 4194560 100 0 0 0 250 75 0 0 20 0 24 0 123456 1000000 500 0 0 0 0";
        let stat = parse_proc_stat(text).unwrap();
        assert_eq!(stat.ppid, 1);
        assert_eq!(stat.utime, 250);
        assert_eq!(stat.stime, 75);
        assert_eq!(stat.threads, 24);
        assert_eq!(stat.rss_pages, 500);
        assert!(parse_proc_stat("garbage").is_none());
    }

    #[test]
    fn parses_the_small_proc_files() {
        assert_eq!(parse_children("12 34 56\n"), vec![12, 34, 56]);
        let io = "rchar: 1\nread_bytes: 4096\nwrite_bytes: 8192\n";
        assert_eq!(parse_io(io), Some((4096, 8192)));
        let psi = "some avg10=1.00 avg60=2.00 avg300=3.00 total=123456\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n";
        assert_eq!(parse_pressure_total(psi), Some(123456));
        let stat = "cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 2 3 4\n";
        assert_eq!(parse_stat_cpu(stat), Some((1000, 850)));
        assert_eq!(parse_loadavg("0.75 0.50 0.25 2/100 1234\n"), Some(0.75));
        assert_eq!(parse_temp_millideg("48875\n"), Some(48.875));
        let mem = "MemTotal:       32768 kB\nMemAvailable:   16384 kB\n";
        assert_eq!(parse_meminfo(mem), (Some(32.0), Some(16.0)));
        assert_eq!(parse_pss_kb("Rss: 100 kB\nPss: 2048 kB\n"), Some(2.0));
    }

    #[test]
    fn handles_energy_counter_wrap() {
        assert_eq!(energy_delta(100, 250, 1000), Some(150));
        assert_eq!(energy_delta(900, 50, 1000), Some(150));
        assert_eq!(energy_delta(900, 50, 0), None);
    }

    #[test]
    fn parses_battery_power_in_the_expected_units() {
        assert_eq!(
            parse_power_supply_power(Some("12500000"), None, None, Some("Discharging")),
            Some(12.5)
        );
        assert_eq!(
            parse_power_supply_power(None, Some("16800000"), Some("2000000"), Some("Discharging")),
            Some(33.6)
        );
        assert_eq!(
            parse_power_supply_power(Some("12500000"), None, None, Some("Charging")),
            None
        );
        assert_eq!(parse_power_supply_power(None, None, None, None), None);
    }

    #[test]
    fn recognises_elf_architectures() {
        let mut x86 = vec![0u8; 20];
        x86[0..4].copy_from_slice(b"\x7fELF");
        x86[4] = 2;
        x86[18..20].copy_from_slice(&0x3eu16.to_le_bytes());
        assert_eq!(parse_elf_machine(&x86), Some((2, 0x3e)));

        let mut arm = x86.clone();
        arm[18..20].copy_from_slice(&0xb7u16.to_le_bytes());
        assert_eq!(parse_elf_machine(&arm), Some((2, 0xb7)));
        assert_eq!(parse_elf_machine(b"not an elf"), None);
        assert_eq!(parse_elf_machine(&x86[..10]), None);
    }

    #[test]
    fn parses_fps_markers() {
        assert_eq!(parse_marker_line("SIM_FPS 59.8", "SIM_FPS"), Some(59.8));
        assert_eq!(parse_marker_line("  SIM_FPS=60", "SIM_FPS"), Some(60.0));
        assert_eq!(
            parse_marker_line("[20:18:21.839] SIM_FPS 31.0", "SIM_FPS"),
            Some(31.0)
        );
        assert_eq!(parse_marker_line("SIM_FPSX 60", "SIM_FPS"), None);
        assert_eq!(parse_marker_line("XSIM_FPS 60", "SIM_FPS"), None);
        assert_eq!(parse_marker_line("SIM_FPS nope", "SIM_FPS"), None);
    }

    #[test]
    fn parses_mangohud_csv_headers_by_name() {
        let new_header = "fps,frametime,cpu_load,cpu_power,gpu_load,cpu_temp,gpu_temp,elapsed";
        let header = parse_mangohud_header(new_header);
        assert_eq!(header.get("fps"), Some(&0));
        assert_eq!(header.get("frametime"), Some(&1));
        assert_eq!(
            parse_mangohud_row("59.8,16.7,10.0,5.0,50.0,67.0,49.0,1000000000", &header),
            Some((59.8, 16.7))
        );

        let old_header = "fps,frametime,cpu_load,gpu_load,cpu_temp,gpu_temp,elapsed";
        let header = parse_mangohud_header(old_header);
        assert_eq!(
            parse_mangohud_row("30,33.3,20,80,60,50,1000", &header),
            Some((30.0, 33.3))
        );
        assert_eq!(parse_mangohud_row("", &header), None);
    }

    #[test]
    fn merges_mangohud_config_without_clobbering_user_keys() {
        let out = Path::new("/tmp/mh");
        let merged = merge_mangohud_config(
            Some("gpu_temp,fps_only=1,no_display=0,output_folder=/old"),
            true,
            out,
            500,
        );
        assert!(merged.contains("gpu_temp"));
        assert!(merged.contains("fps_only=1"));
        assert!(merged.contains("no_display=1"));
        assert!(merged.contains("log_interval=500"));
        assert!(merged.contains("output_folder=/tmp/mh"));
        assert!(!merged.contains("/old"));

        // Already-loaded MangoHud: keep the user's display choice.
        let merged = merge_mangohud_config(Some("no_display=0"), false, out, 1000);
        assert!(merged.contains("no_display=0"));
        assert!(!merged.contains("no_display=1"));
    }

    #[test]
    fn accumulator_stats_and_percentiles() {
        let mut acc = Acc::default();
        for value in 1..=10 {
            acc.add(value as f64);
        }
        let stats = acc.stats().unwrap();
        assert_eq!(stats.count, 10);
        assert_eq!(stats.avg, 5.5);
        assert_eq!(stats.min, 1.0);
        assert_eq!(stats.max, 10.0);
        assert_eq!(stats.p50, 6.0);
        assert_eq!(stats.p99, Some(10.0));
        assert!(Acc::default().stats().is_none());
    }

    #[test]
    fn parses_measurement_flags_and_leaves_the_command_alone() {
        let mut opts = Options::default();
        let argv = args(&[
            "--json",
            "--ignore-start=2",
            "--interval",
            "0.5",
            "--fps=marker",
            "--fps-marker=SIM_FPS",
            "--report",
            "/tmp/report",
            "java",
            "-jar",
            "Necesse.jar",
        ]);
        let mut index = 0;
        while let Some(next) = parse_one(&mut opts, &argv, index).unwrap() {
            index = next;
        }
        assert!(opts.json);
        assert_eq!(opts.ignore_start, Duration::from_secs(2));
        assert_eq!(opts.interval, Duration::from_millis(500));
        assert_eq!(opts.fps, FpsMode::Marker);
        assert_eq!(opts.fps_marker.as_deref(), Some("SIM_FPS"));
        assert_eq!(opts.report_dir.as_deref(), Some(Path::new("/tmp/report")));
        assert_eq!(argv[index], "java");

        // --steam-stub is a nativizer launch flag, not a measurement one, but
        // it shares the leading-flag parser so both wrapper and `run` modes
        // accept it.
        let mut opts = Options::default();
        assert_eq!(
            parse_one(&mut opts, &args(&["--steam-stub"]), 0).unwrap(),
            Some(1)
        );
        assert!(opts.steam_stub);
        assert_eq!(
            parse_one(&mut opts, &args(&["--no-steam-stub"]), 0).unwrap(),
            Some(1)
        );
        assert!(!opts.steam_stub);

        let mut opts = Options::default();
        assert!(parse_one(&mut opts, &args(&["--fps=nope"]), 0).is_err());
        assert!(parse_one(&mut opts, &args(&["--ignore-start"]), 0).is_err());
        assert_eq!(
            parse_one(&mut opts, &args(&["--no-measure"]), 0).unwrap(),
            Some(1)
        );
        assert!(!opts.enabled);
    }

    #[test]
    fn parses_fex_debug_and_triage_flags() {
        let mut opts = Options::default();
        assert_eq!(
            parse_one(&mut opts, &args(&["--fex-debug"]), 0).unwrap(),
            Some(1)
        );
        assert!(opts.fex_debug);
        assert_eq!(opts.fex_test, FexTest::None);

        assert_eq!(
            parse_one(&mut opts, &args(&["--fex-debug=tso"]), 0).unwrap(),
            Some(1)
        );
        assert!(opts.fex_debug);
        assert_eq!(opts.fex_test, FexTest::Tso);

        let mut opts = Options::default();
        assert_eq!(
            parse_one(&mut opts, &args(&["--fex-test", "jit"]), 0).unwrap(),
            Some(2)
        );
        assert!(opts.fex_debug);
        assert_eq!(opts.fex_test, FexTest::Jit);

        assert!(parse_one(&mut opts, &args(&["--fex-debug=wat"]), 0).is_err());
        assert!(parse_one(&mut opts, &args(&["--fex-test"]), 0).is_err());

        assert_eq!(
            parse_one(&mut opts, &args(&["--no-fex-debug"]), 0).unwrap(),
            Some(1)
        );
        assert!(!opts.fex_debug);
        assert_eq!(opts.fex_test, FexTest::None);
    }

    #[test]
    fn csv_header_has_all_columns() {
        assert_eq!(CSV_HEADER.split(',').count(), 30);
        for column in [
            "game_rss_mb",
            "game_pss_mb",
            "game_ram_pct",
            "sys_ram_used_pct",
        ] {
            assert!(CSV_HEADER.split(',').any(|name| name == column));
        }
    }

    #[test]
    fn parses_gamescope_fps_mode_and_stats_lines() {
        assert_eq!(FpsMode::parse("gamescope"), Some(FpsMode::Gamescope));
        assert_eq!(FpsMode::parse("stats-pipe"), Some(FpsMode::Gamescope));
        assert_eq!(FpsMode::Gamescope.as_str(), "gamescope");
        assert_eq!(FpsMode::parse("mangohud"), Some(FpsMode::Mangohud));

        let mut feed = GamescopeFeed {
            path: PathBuf::new(),
            file: None,
            buffer: String::new(),
            latest: None,
            focus: None,
            expected: Some(1169040),
            focus_seen: 0,
            focus_matched: 0,
            warning: None,
        };
        feed.observe("fps=119.9935");
        feed.observe("focus=1169040");
        assert_eq!(feed.latest().map(|(fps, _)| fps), Some(119.9935));
        assert_eq!(feed.focus(), Some(1169040));
        assert_eq!(feed.focus_pct(), Some(100.0));

        // The Steam UI's fps must not be attributed to the game.
        feed.observe("fps=180.0");
        feed.observe("focus=0");
        assert_eq!(feed.latest(), None);
        assert_eq!(feed.focus_pct(), Some(50.0));

        // Without an expected app id every value is used.
        feed.expected = None;
        assert_eq!(feed.latest().map(|(fps, _)| fps), Some(180.0));

        // Garbage lines are ignored.
        feed.observe("fps=not-a-number");
        feed.observe("temperature=44.6");
        assert_eq!(feed.latest().map(|(fps, _)| fps), Some(180.0));
    }

    #[test]
    fn picks_the_hottest_temperature_and_sums_power_rails() {
        assert_eq!(hottest(std::iter::empty()), None);
        assert_eq!(hottest([44.6, 50.9, 47.0].into_iter()), Some(50.9));

        let dir = std::env::temp_dir().join(format!("nativizer-rails-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let rail_a = dir.join("a");
        let rail_b = dir.join("b");
        fs::write(&rail_a, "280458\n").unwrap();
        fs::write(&rail_b, "5885052\n").unwrap();
        let rails = Rails {
            entries: vec![
                ("max34417_9_12".to_string(), rail_a),
                ("max34417_9_10".to_string(), rail_b),
            ],
        };
        let watts = rails.watts().unwrap();
        assert!((watts - 6.165_51).abs() < 1e-6, "{watts}");
        assert_eq!(rails.label(), "rails:max34417_9_12+max34417_9_10 x2");
        let _ = fs::remove_dir_all(&dir);

        // No readable rail: no value rather than 0 W.
        let empty = Rails { entries: vec![] };
        assert_eq!(empty.watts(), None);
    }

    #[test]
    fn mangohud_dirs_include_steamos_flat_lib_dir() {
        let dirs = mangohud_candidate_dirs("aarch64");
        assert!(dirs.contains(&PathBuf::from("/usr/lib")));
        assert!(dirs.contains(&PathBuf::from("/usr/local/lib")));
        assert!(dirs.contains(&PathBuf::from("/usr/lib/aarch64-linux-gnu/mangohud")));
        // The flat dir comes after the dedicated mangohud directories.
        let flat = dirs
            .iter()
            .position(|d| d == Path::new("/usr/lib"))
            .unwrap();
        let dedicated = dirs
            .iter()
            .position(|d| d == Path::new("/usr/lib/mangohud"))
            .unwrap();
        assert!(flat > dedicated);
    }
}
