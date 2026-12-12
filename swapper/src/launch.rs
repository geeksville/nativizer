//! Phase 1.5: the real `nativizer` launcher.
//!
//! Invoked as a Steam launch option (`nativizer %command%`), the arguments are
//! the exact command Steam would have run. Depending on the host architecture
//! and the developer flags we either hand off to that command untouched
//! (observation mode), or replace its JVM with a resolved runtime and supervise
//! the child, falling back to the original command if it fails early.
//!
//! Responsibilities in this module:
//!
//! * command parsing (which argv entry is the JVM, where the game lives)
//! * mode selection (observe / swap / already-native / fallback)
//! * runtime resolution (ARM64 bundle, host JVM, `NATIVIZER_JAVA` override)
//! * native shadowing (`NATIVIZER_STEAMWORKS_LIB` into the LWJGL dir)
//! * supervision (failure markers, early-exit watchdog) and `exec` fallback
//!
//! Logs go to `~/.local/state/nativizer/last-run.log` (overwritten per launch)
//! and `last-fallback.log` (appended). Facts are also printed on stderr as
//! `nativizer: key=value` lines so a Steam launch log shows what happened.

use std::env;
use std::ffi::OsString;
use std::fs;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitCode, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

// Linux-specific, but so is this project: the child must not outlive the
// wrapper when the harness (or Steam) terminates it.
const PR_SET_PDEATHSIG: i32 = 1;
const SIGTERM: i32 = 15;

unsafe extern "C" {
    fn prctl(option: i32, ...) -> i32;
}

use crate::{
    classify_depot, find_default_steam_root, fingerprint_game_dir, fingerprint_steam_root, Depot,
    Fingerprint, APPID,
};

pub(crate) const ENV_FORCE_SWAP: &str = "NATIVIZER_FORCE_SWAP";
pub(crate) const ENV_JAVA: &str = "NATIVIZER_JAVA";
pub(crate) const ENV_NO_FALLBACK: &str = "NATIVIZER_NO_FALLBACK";
pub(crate) const ENV_STEAMWORKS_LIB: &str = "NATIVIZER_STEAMWORKS_LIB";
pub(crate) const ENV_EXTRACT_DIR: &str = "NATIVIZER_EXTRACT_DIR";
pub(crate) const ENV_LWJGL_VERSION: &str = "NATIVIZER_LWJGL_VERSION";

/// LWJGL's shared extraction directory uses `<version>/<arch>`; the runtime
/// reports 3.4.1+2 while the jars are named 3.4.1.
const DEFAULT_LWJGL_VERSION: &str = "3.4.1+2";
/// How long an early crash counts as "the swap is broken".
const WATCHDOG_WINDOW: Duration = Duration::from_secs(10);
/// Steamworks/JVM failures that mean "do not let this keep running".
const FAILURE_MARKERS: [&str; 6] = [
    "Could not load platform",
    "UnsatisfiedLinkError",
    "SteamAPI.init=false",
    "SIM_FAULT steam-init-fail",
    "SIM_FAULT bad-jni",
    "steamfailed",
];

#[derive(Default)]
pub(crate) struct Hints {
    pub(crate) steam_root: Option<PathBuf>,
    pub(crate) game_dir: Option<PathBuf>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Mode {
    Inspect,
    AlreadyNative,
    Swap,
    Fallback(&'static str),
}

impl Mode {
    fn as_str(self) -> &'static str {
        match self {
            Mode::Inspect => "inspect-only",
            Mode::AlreadyNative => "already-native",
            Mode::Swap => "swap",
            Mode::Fallback(_) => "fallback",
        }
    }
}

struct Report {
    facts: Vec<(String, String)>,
    log_path: PathBuf,
    fallback_log: PathBuf,
}

impl Report {
    fn new() -> Report {
        let state = crate::xdg_path("XDG_STATE_HOME", ".local/state");
        Report {
            facts: Vec::new(),
            log_path: state.join("last-run.log"),
            fallback_log: state.join("last-fallback.log"),
        }
    }

    /// Sets a fact, replacing an earlier value for the same key.
    fn set(&mut self, key: &str, value: impl Into<String>) {
        let value = value.into();
        if let Some(slot) = self.facts.iter_mut().find(|(k, _)| k == key) {
            slot.1 = value;
        } else {
            self.facts.push((key.to_string(), value));
        }
    }

    fn get(&self, key: &str) -> Option<&str> {
        self.facts
            .iter()
            .find(|(k, _)| k == key)
            .map(|(_, v)| v.as_str())
    }

    /// Prints the facts once.
    fn emit(&self) {
        for (key, value) in &self.facts {
            eprintln!("nativizer: {key}={value}");
        }
        self.sync();
    }

    /// Rewrites the per-launch log without reprinting.
    fn sync(&self) {
        let Some(parent) = self.log_path.parent() else {
            return;
        };
        if fs::create_dir_all(parent).is_err() {
            return;
        }
        let text: String = self
            .facts
            .iter()
            .map(|(key, value)| format!("{key}={value}\n"))
            .collect();
        let _ = fs::write(&self.log_path, text);
    }

    /// Records a fallback reason: prints facts, rewrites `last-run.log` and
    /// appends one timestamped line to `last-fallback.log`.
    fn record_fallback(&mut self, reason: &str) {
        self.set("reason", reason);
        self.set("decision", format!("fallback-{reason}"));
        self.emit();

        let Some(parent) = self.fallback_log.parent() else {
            return;
        };
        if fs::create_dir_all(parent).is_err() {
            return;
        }
        if let Ok(mut file) = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.fallback_log)
        {
            let command = self.get("command").unwrap_or("<unknown>").to_string();
            let _ = writeln!(file, "t={} reason={reason} command={command}", now_epoch());
        }
    }
}

fn now_epoch() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn env_flag(name: &str) -> bool {
    matches!(
        env::var(name).ok().as_deref(),
        Some("1") | Some("true") | Some("yes")
    )
}

fn depot_arch(depot: Depot) -> Option<&'static str> {
    match depot {
        Depot::LinuxX86_64 => Some("x86_64"),
        Depot::LinuxAarch64 => Some("aarch64"),
        Depot::WindowsOrUnknown => None,
    }
}

/// Selects what this launch does. Pure so the matrix stays testable.
///
/// * x86_64 hosts observe by default; a swap needs `NATIVIZER_FORCE_SWAP=1`
///   (same-architecture mechanism proof with a different JVM).
/// * aarch64 hosts swap by default and fall back on any pin mismatch.
fn choose_mode(
    host_arch: &str,
    force: bool,
    java_present: bool,
    scoped: bool,
    fingerprint: Option<&Fingerprint>,
) -> Mode {
    let supported = matches!(host_arch, "x86_64" | "aarch64");
    let should_swap = force || host_arch == "aarch64";
    if !should_swap {
        return Mode::Inspect;
    }
    if !supported {
        return Mode::Fallback("unsupported-host-arch");
    }
    if !java_present {
        return Mode::Fallback("no-jvm-in-command");
    }
    if let Some(fingerprint) = fingerprint {
        let depot = classify_depot(fingerprint);
        if depot == Depot::WindowsOrUnknown {
            return Mode::Fallback("unhandled-depot");
        }
        if depot_arch(depot) == Some(host_arch) && !force {
            return Mode::AlreadyNative;
        }
    }
    if host_arch == "aarch64" && !force {
        if scoped && fingerprint.is_none() {
            return Mode::Fallback("fingerprint-failed");
        }
        if let Some(fingerprint) = fingerprint {
            if scoped && !fingerprint.matches_pins() {
                return Mode::Fallback("version-mismatch");
            }
        }
    }
    Mode::Swap
}

fn normalize_arch(arch: &str) -> String {
    match arch.trim().to_ascii_lowercase().as_str() {
        "amd64" | "x64" | "x86-64" => "x86_64".to_string(),
        "arm64" | "armv8" | "armv8l" => "aarch64".to_string(),
        other => other.to_string(),
    }
}

/// Index of the JVM in the launch command, e.g. `<depot>/jre/bin/java` or the
/// `java` after an `env VAR=value` prefix. `None` means "not a Java launch".
fn find_java_arg(argv: &[String]) -> Option<usize> {
    argv.iter().position(|arg| {
        Path::new(arg)
            .file_name()
            .map(|name| name == "java")
            .unwrap_or(false)
    })
}

/// The directory a `-jar <file>` argument resolves to (the game install dir).
fn game_dir_from_jar(arg: &str) -> PathBuf {
    let path = Path::new(arg);
    match path.parent() {
        Some(parent) if !parent.as_os_str().is_empty() => parent.to_path_buf(),
        _ => PathBuf::from("."),
    }
}

fn jar_dir(argv: &[String]) -> Option<PathBuf> {
    argv.iter()
        .position(|arg| arg == "-jar")
        .and_then(|index| argv.get(index + 1))
        .map(|arg| game_dir_from_jar(arg))
}

fn shell_join(argv: &[String]) -> String {
    argv.iter()
        .map(|arg| {
            if arg.is_empty() || arg.contains(|c: char| c.is_whitespace() || c == '\'') {
                format!("'{}'", arg.replace('\'', "'\\''"))
            } else {
                arg.clone()
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

struct Probe {
    fingerprint: Option<Fingerprint>,
    /// True when the command or the caller ties this launch to a game install,
    /// so a failed/mismatched fingerprint must block a production swap.
    scoped: bool,
    error: Option<String>,
}

fn probe_fingerprint(argv: &[String], hints: &Hints) -> Probe {
    if let Some(dir) = &hints.game_dir {
        return probe_game_dir(dir, true, hints.steam_root.as_deref());
    }
    if let Some(dir) = jar_dir(argv) {
        return probe_game_dir(&dir, true, hints.steam_root.as_deref());
    }
    match hints.steam_root.clone().or_else(find_default_steam_root) {
        Some(root) => match fingerprint_steam_root(&root) {
            Ok(fingerprint) => Probe {
                fingerprint: Some(fingerprint),
                scoped: false,
                error: None,
            },
            Err(err) => Probe {
                fingerprint: None,
                scoped: false,
                error: Some(err.to_string()),
            },
        },
        None => Probe {
            fingerprint: None,
            scoped: false,
            error: Some("no Steam root found".to_string()),
        },
    }
}

fn same_dir(left: Option<&Path>, right: &Path) -> bool {
    let Some(left) = left else {
        return false;
    };
    match (fs::canonicalize(left), fs::canonicalize(right)) {
        (Ok(left), Ok(right)) => left == right,
        _ => left == right,
    }
}

/// Fingerprints a game directory from the command. The appmanifest is the only
/// source of `buildid`, so when the directory is the installed depot we prefer
/// the Steam-root fingerprint (same files, complete pins).
fn probe_game_dir(dir: &Path, scoped: bool, steam_root: Option<&Path>) -> Probe {
    match fingerprint_game_dir(dir, None, None) {
        Ok(fingerprint) => {
            let root = steam_root
                .map(Path::to_path_buf)
                .or_else(find_default_steam_root);
            if let Some(root) = root {
                if let Ok(acf) = fingerprint_steam_root(&root) {
                    if same_dir(acf.game_dir.as_deref(), dir) {
                        return Probe {
                            fingerprint: Some(acf),
                            scoped,
                            error: None,
                        };
                    }
                }
            }
            Probe {
                fingerprint: Some(fingerprint),
                scoped,
                error: None,
            }
        }
        Err(err) => Probe {
            fingerprint: None,
            scoped,
            error: Some(err.to_string()),
        },
    }
}

fn add_fingerprint_facts(report: &mut Report, fingerprint: &Fingerprint) {
    let depot = classify_depot(fingerprint);
    let matched = fingerprint.matches_pins();
    report.set(
        "game_dir",
        fingerprint
            .game_dir
            .as_ref()
            .map(|dir| dir.display().to_string())
            .unwrap_or_else(|| "<unknown>".to_string()),
    );
    report.set(
        "buildid",
        fingerprint
            .buildid
            .clone()
            .unwrap_or_else(|| "<unknown>".into()),
    );
    report.set(
        "jre_arch",
        fingerprint
            .jre_arch
            .clone()
            .unwrap_or_else(|| "<unknown>".into()),
    );
    report.set(
        "jre_version",
        fingerprint
            .jre_version
            .clone()
            .unwrap_or_else(|| "<unknown>".into()),
    );
    report.set(
        "lwjgl_version",
        fingerprint
            .lwjgl_version
            .clone()
            .unwrap_or_else(|| "<unknown>".into()),
    );
    report.set(
        "steamworks4j",
        fingerprint
            .steamworks4j
            .clone()
            .unwrap_or_else(|| "<unknown>".into()),
    );
    report.set("depot", depot.as_str());
    report.set("match", matched.to_string());
    report.set("appid", APPID.to_string());
}

/// Reads `<java_home>/release`, following symlinks (`/usr/bin/java`).
fn java_release(java: &Path) -> Option<std::collections::HashMap<String, String>> {
    let resolved = fs::canonicalize(java).unwrap_or_else(|_| java.to_path_buf());
    let home = resolved.parent()?.parent()?;
    let text = fs::read_to_string(home.join("release")).ok()?;
    Some(crate::parse_release(&text))
}

fn find_in_path(name: &str) -> Option<PathBuf> {
    let path = env::var_os("PATH")?;
    env::split_paths(&path)
        .map(|dir| dir.join(name))
        .find(|candidate| candidate.is_file())
}

fn host_java() -> Option<PathBuf> {
    if let Some(home) = env::var_os("JAVA_HOME") {
        let candidate = PathBuf::from(home).join("bin/java");
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    find_in_path("java")
}

/// First runtime under `<runtimes>/*/bin/java` whose reported architecture
/// matches the host.
fn find_runtime(root: &Path, host_arch: &str) -> Option<PathBuf> {
    let mut entries: Vec<PathBuf> = fs::read_dir(root)
        .ok()?
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .filter(|path| path.is_dir())
        .collect();
    entries.sort();
    entries
        .into_iter()
        .map(|dir| dir.join("bin/java"))
        .find(|java| java.is_file() && arch_matches(java, host_arch))
}

fn arch_matches(java: &Path, host_arch: &str) -> bool {
    match java_release(java).and_then(|release| release.get("OS_ARCH").cloned()) {
        Some(arch) => normalize_arch(&arch) == normalize_arch(host_arch),
        // No release file: accept it; the spawn is the real test.
        None => true,
    }
}

fn check_runtime_arch(java: PathBuf, host_arch: &str) -> Result<PathBuf, &'static str> {
    match java_release(&java).and_then(|release| release.get("OS_ARCH").cloned()) {
        Some(arch) if normalize_arch(&arch) != normalize_arch(host_arch) => {
            Err("runtime-arch-mismatch")
        }
        _ => Ok(java),
    }
}

fn resolve_runtime(host_arch: &str, report: &mut Report) -> Result<PathBuf, &'static str> {
    if let Some(value) = env::var_os(ENV_JAVA) {
        let java = PathBuf::from(value);
        if !java.is_file() {
            return Err("java-override-missing");
        }
        report.set("runtime_source", "override");
        return check_runtime_arch(java, host_arch);
    }
    if host_arch == "aarch64" {
        let data = crate::xdg_path("XDG_DATA_HOME", ".local/share");
        if let Some(java) = find_runtime(&data.join("runtimes"), host_arch) {
            report.set("runtime_source", "runtimes");
            return check_runtime_arch(java, host_arch);
        }
        if let Some(java) = host_java() {
            report.set("runtime_source", "system-fallback");
            return check_runtime_arch(java, host_arch);
        }
        return Err("runtime-missing");
    }
    match host_java() {
        Some(java) => {
            report.set("runtime_source", "system");
            check_runtime_arch(java, host_arch)
        }
        None => Err("host-jvm-missing"),
    }
}

fn lwjgl_extraction_dir(tmp: &Path, user: &str, version: &str, host_arch: &str) -> PathBuf {
    let arch = match host_arch {
        "x86_64" => "x64",
        "aarch64" => "arm64",
        other => other,
    };
    tmp.join(format!("lwjgl_{user}")).join(version).join(arch)
}

fn lwjgl_extraction_dir_from_env(host_arch: &str) -> PathBuf {
    if let Some(dir) = env::var_os(ENV_EXTRACT_DIR) {
        return PathBuf::from(dir);
    }
    let tmp = env::var_os("TMPDIR")
        .filter(|value| !value.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("/tmp"));
    let user = env::var("USER")
        .or_else(|_| env::var("LOGNAME"))
        .unwrap_or_else(|_| "unknown".to_string());
    let version = env::var(ENV_LWJGL_VERSION).unwrap_or_else(|_| DEFAULT_LWJGL_VERSION.to_string());
    lwjgl_extraction_dir(&tmp, &user, &version, host_arch)
}

/// Copies the `.so` files from `NATIVIZER_STEAMWORKS_LIB` into LWJGL's shared
/// extraction directory before the JVM starts, so the loader finds them already
/// present instead of the depot copies inside the jar.
///
/// Best effort by design: a jar-aware loader may re-extract its own copy. The
/// point of the flag is to *exercise* and observe that path, not to guarantee
/// preemption (that is a Phase 2 problem).
fn shadow_natives(dir: &Path, host_arch: &str) -> io::Result<(PathBuf, Vec<String>)> {
    if !dir.is_dir() {
        return Err(io::Error::new(
            io::ErrorKind::NotFound,
            format!("not a directory: {}", dir.display()),
        ));
    }
    let target = lwjgl_extraction_dir_from_env(host_arch);
    fs::create_dir_all(&target)?;
    let mut copied = Vec::new();
    for entry in fs::read_dir(dir)? {
        let path = entry?.path();
        if path.extension().and_then(|ext| ext.to_str()) != Some("so") {
            continue;
        }
        let Some(name) = path.file_name().map(|name| name.to_os_string()) else {
            continue;
        };
        fs::copy(&path, target.join(&name))?;
        copied.push(name.to_string_lossy().into_owned());
    }
    copied.sort();
    Ok((target, copied))
}

fn failure_marker(line: &str) -> Option<&'static str> {
    FAILURE_MARKERS
        .iter()
        .copied()
        .find(|marker| line.contains(marker))
}

/// Copies a child stream to ours and watches for known failure markers.
fn pump_stream<R: Read + Send + 'static>(
    reader: R,
    to_stderr: bool,
    marker_seen: Arc<AtomicBool>,
    marker_name: Arc<Mutex<Option<String>>>,
) {
    let mut reader = BufReader::new(reader);
    let mut buffer = Vec::new();
    loop {
        buffer.clear();
        match reader.read_until(b'\n', &mut buffer) {
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
        let line = String::from_utf8_lossy(&buffer);
        if let Some(found) = failure_marker(&line) {
            if let Ok(mut slot) = marker_name.lock() {
                if slot.is_none() {
                    *slot = Some(found.to_string());
                }
            }
            marker_seen.store(true, Ordering::SeqCst);
        }
        if to_stderr {
            eprint!("{line}");
            let _ = io::stderr().flush();
        } else {
            print!("{line}");
            let _ = io::stdout().flush();
        }
    }
}

struct Outcome {
    status: Option<i32>,
    marker: Option<String>,
    elapsed: Duration,
}

fn supervise(
    child: &mut Child,
    marker_seen: Arc<AtomicBool>,
    marker_name: Arc<Mutex<Option<String>>>,
) -> io::Result<Outcome> {
    let start = Instant::now();
    let status = loop {
        if marker_seen.load(Ordering::SeqCst) {
            break None;
        }
        match child.try_wait()? {
            Some(status) => break Some(status),
            None => thread::sleep(Duration::from_millis(50)),
        }
    };
    let marker = marker_name.lock().ok().and_then(|slot| slot.clone());
    let elapsed = start.elapsed();
    if status.is_none() {
        let _ = child.kill();
        let _ = child.wait();
    }
    Ok(Outcome {
        status: status.and_then(|status| status.code()),
        marker,
        elapsed,
    })
}

fn exit_code(code: Option<i32>) -> ExitCode {
    match code {
        Some(code) if (0..=255).contains(&code) => ExitCode::from(code as u8),
        // Signalled process: report a generic failure.
        _ => ExitCode::from(1),
    }
}

fn exec_original(argv: &[String]) -> io::Result<ExitCode> {
    let Some(program) = argv.first() else {
        return Err(crate::invalid("empty command".to_string()));
    };
    let err = Command::new(program).args(&argv[1..]).exec();
    Err(io::Error::new(
        err.kind(),
        format!("cannot exec {program}: {err}"),
    ))
}

fn fallback_or_exit(
    argv: &[String],
    reason: &str,
    no_fallback: bool,
    report: &mut Report,
    code: u8,
) -> io::Result<ExitCode> {
    report.record_fallback(reason);
    if no_fallback {
        eprintln!("nativizer: {ENV_NO_FALLBACK}=1, not re-execing the original command");
        return Ok(ExitCode::from(code));
    }
    eprintln!("nativizer: falling back to the original command ({reason})");
    exec_original(argv)
}

fn launch_swapped(
    argv: &[String],
    java_index: usize,
    java: &Path,
    host_arch: &str,
    report: &mut Report,
    no_fallback: bool,
) -> io::Result<ExitCode> {
    report.set("java", java.display().to_string());
    report.set("depot_java", argv[java_index].clone());

    if let Some(dir) = env::var_os(ENV_STEAMWORKS_LIB) {
        let dir = PathBuf::from(dir);
        match shadow_natives(&dir, host_arch) {
            Ok((target, names)) => {
                report.set("steamworks_lib", dir.display().to_string());
                report.set("extraction_dir", target.display().to_string());
                report.set(
                    "steamworks_shadowed",
                    if names.is_empty() {
                        "<no .so files>".to_string()
                    } else {
                        names.join(",")
                    },
                );
            }
            Err(err) => {
                eprintln!("nativizer: steamworks shadow failed: {err}");
                return fallback_or_exit(argv, "steamworks-lib-error", no_fallback, report, 1);
            }
        }
    }
    report.emit();

    let mut args: Vec<OsString> = argv.iter().map(OsString::from).collect();
    args[java_index] = java.as_os_str().to_owned();
    let program = args.remove(0);
    let mut command = Command::new(program);
    command
        .args(args)
        .env_remove("LD_PRELOAD")
        .env_remove("LD_LIBRARY_PATH")
        .env("NATIVIZER_SWAPPED", "1")
        .env("NATIVIZER_RUNTIME", java.as_os_str())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    unsafe {
        command.pre_exec(|| {
            // If nativizer is killed (watchdog, `timeout`, Steam quit), take
            // the game with it instead of orphaning it.
            prctl(PR_SET_PDEATHSIG, SIGTERM);
            Ok(())
        });
    }

    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(err) => {
            eprintln!("nativizer: cannot start {}: {err}", java.display());
            return fallback_or_exit(argv, "spawn-error", no_fallback, report, 1);
        }
    };

    let marker_seen = Arc::new(AtomicBool::new(false));
    let marker_name = Arc::new(Mutex::new(None));
    if let Some(stdout) = child.stdout.take() {
        let seen = Arc::clone(&marker_seen);
        let name = Arc::clone(&marker_name);
        thread::spawn(move || pump_stream(stdout, false, seen, name));
    }
    if let Some(stderr) = child.stderr.take() {
        let seen = Arc::clone(&marker_seen);
        let name = Arc::clone(&marker_name);
        thread::spawn(move || pump_stream(stderr, true, seen, name));
    }

    let outcome = supervise(&mut child, Arc::clone(&marker_seen), marker_name)?;
    report.set(
        "child_exit",
        outcome
            .status
            .map(|code| code.to_string())
            .unwrap_or_else(|| "<signal>".to_string()),
    );
    report.set(
        "child_seconds",
        format!("{:.2}", outcome.elapsed.as_secs_f64()),
    );
    report.sync();

    if let Some(marker) = outcome.marker {
        let reason = format!("failure-marker:{marker}");
        return fallback_or_exit(argv, &reason, no_fallback, report, 1);
    }
    match outcome.status {
        Some(0) => Ok(ExitCode::SUCCESS),
        Some(code) if outcome.elapsed < WATCHDOG_WINDOW => {
            let reason = format!("early-exit:{code}");
            fallback_or_exit(argv, &reason, no_fallback, report, code as u8)
        }
        _ if outcome.elapsed < WATCHDOG_WINDOW => {
            // Signalled before the watchdog window: re-run the original.
            fallback_or_exit(argv, "early-signal", no_fallback, report, 1)
        }
        status => Ok(exit_code(status)),
    }
}

/// Entry point for `nativizer run` and for wrapper mode (`nativizer %command%`).
pub(crate) fn run_command(argv: &[String], hints: &Hints) -> io::Result<ExitCode> {
    let host_arch = env::consts::ARCH;
    let force = env_flag(ENV_FORCE_SWAP);
    let no_fallback = env_flag(ENV_NO_FALLBACK);

    let mut report = Report::new();
    report.set("version", env!("CARGO_PKG_VERSION"));
    report.set("host_arch", host_arch);
    report.set("force_swap", force.to_string());
    report.set("command", shell_join(argv));
    let log_path = report.log_path.display().to_string();
    report.set("log", log_path);

    let probe = probe_fingerprint(argv, hints);
    if let Some(fingerprint) = &probe.fingerprint {
        add_fingerprint_facts(&mut report, fingerprint);
        let depot = classify_depot(fingerprint);
        let matched = fingerprint.matches_pins();
        report.set(
            "would_swap",
            crate::decision(fingerprint, depot, matched).to_string(),
        );
    } else {
        report.set("fingerprint", "n/a");
    }
    if let Some(error) = &probe.error {
        report.set("fingerprint_error", error.clone());
    }
    report.set("fingerprint_scoped", probe.scoped.to_string());

    let java_index = find_java_arg(argv);
    report.set(
        "java_in_command",
        java_index
            .map(|index| argv[index].clone())
            .unwrap_or_else(|| "<none>".to_string()),
    );

    let mode = choose_mode(
        host_arch,
        force,
        java_index.is_some(),
        probe.scoped,
        probe.fingerprint.as_ref(),
    );
    match mode {
        Mode::Inspect | Mode::AlreadyNative => {
            report.set("decision", mode.as_str());
            report.emit();
            exec_original(argv)
        }
        Mode::Fallback(reason) => {
            report.set("decision", format!("fallback-{reason}"));
            fallback_or_exit(argv, reason, no_fallback, &mut report, 1)
        }
        Mode::Swap => {
            let java = match resolve_runtime(host_arch, &mut report) {
                Ok(java) => java,
                Err(reason) => {
                    report.set("decision", format!("fallback-{reason}"));
                    return fallback_or_exit(argv, reason, no_fallback, &mut report, 1);
                }
            };
            report.set("decision", "swap");
            let index = java_index.expect("choose_mode guaranteed a JVM");
            launch_swapped(argv, index, &java, host_arch, &mut report, no_fallback)
        }
    }
}

pub(crate) fn cmd_run(args: &[String]) -> io::Result<ExitCode> {
    let mut hints = Hints::default();
    let mut command: Option<Vec<String>> = None;
    let mut index = 0;
    while index < args.len() {
        match args[index].as_str() {
            "--" => {
                command = Some(args[index + 1..].to_vec());
                break;
            }
            "--steam-root" => {
                index += 1;
                hints.steam_root =
                    Some(PathBuf::from(args.get(index).ok_or_else(|| {
                        crate::invalid("--steam-root needs a value".to_string())
                    })?));
            }
            "--game-dir" => {
                index += 1;
                hints.game_dir =
                    Some(PathBuf::from(args.get(index).ok_or_else(|| {
                        crate::invalid("--game-dir needs a value".to_string())
                    })?));
            }
            other => {
                return Err(crate::invalid(format!(
                    "unknown option for run: {other} (put the command after --)"
                )))
            }
        }
        index += 1;
    }
    let command = match command {
        Some(command) if !command.is_empty() => command,
        _ => {
            return Err(crate::invalid(
                "run needs '-- <command> [args...]'".to_string(),
            ))
        }
    };
    run_command(&command, &hints)
}

/// Wrapper mode: the arguments are Steam's `%command%`.
pub(crate) fn run_wrapper(argv: &[String]) -> io::Result<ExitCode> {
    run_command(argv, &Hints::default())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(values: &[&str]) -> Vec<String> {
        values.iter().map(|value| value.to_string()).collect()
    }

    fn matched(arch: &str) -> Fingerprint {
        Fingerprint {
            buildid: Some(crate::EXPECTED_BUILDID.to_string()),
            lwjgl_version: Some(crate::EXPECTED_LWJGL.to_string()),
            steamworks4j: Some(crate::EXPECTED_STEAMWORKS4J.to_string()),
            main_class_present: Some(true),
            jre_arch: Some(arch.to_string()),
            ..Fingerprint::default()
        }
    }

    fn mismatched(arch: &str) -> Fingerprint {
        Fingerprint {
            buildid: Some("26678579".to_string()),
            ..matched(arch)
        }
    }

    #[test]
    fn finds_the_jvm_in_a_plain_launch_command() {
        let argv = args(&[
            "/games/Necesse/jre/bin/java",
            "-Xmx4G",
            "-jar",
            "Necesse.jar",
        ]);
        assert_eq!(find_java_arg(&argv), Some(0));
    }

    #[test]
    fn finds_the_jvm_after_an_env_prefix() {
        let argv = args(&["env", "SteamAppId=1169040", "java", "-jar", "Necesse.jar"]);
        assert_eq!(find_java_arg(&argv), Some(2));
    }

    #[test]
    fn rejects_commands_without_a_jvm() {
        let argv = args(&["/bin/echo", "hi"]);
        assert_eq!(find_java_arg(&argv), None);
        assert_eq!(jar_dir(&argv), None);
    }

    #[test]
    fn resolves_the_game_dir_from_a_relative_jar_argument() {
        assert_eq!(game_dir_from_jar("Necesse.jar"), PathBuf::from("."));
        assert_eq!(
            game_dir_from_jar("/games/Necesse/Necesse.jar"),
            PathBuf::from("/games/Necesse")
        );
        let argv = args(&["java", "-jar", "/games/Necesse/Necesse.jar"]);
        assert_eq!(jar_dir(&argv), Some(PathBuf::from("/games/Necesse")));
    }

    #[test]
    fn x86_host_observes_without_the_force_flag() {
        let fingerprint = matched("x86_64");
        assert_eq!(
            choose_mode("x86_64", false, true, true, Some(&fingerprint)),
            Mode::Inspect
        );
        // Same answer even when the pins do not match: observation is harmless.
        let fingerprint = mismatched("x86_64");
        assert_eq!(
            choose_mode("x86_64", false, true, true, Some(&fingerprint)),
            Mode::Inspect
        );
    }

    #[test]
    fn x86_force_swap_is_a_same_arch_mechanism_proof() {
        let fingerprint = matched("x86_64");
        assert_eq!(
            choose_mode("x86_64", true, true, true, Some(&fingerprint)),
            Mode::Swap
        );
        assert_eq!(
            choose_mode("x86_64", true, false, true, Some(&fingerprint)),
            Mode::Fallback("no-jvm-in-command")
        );
    }

    #[test]
    fn arm_swaps_a_matching_x86_depot_and_rejects_bad_pins() {
        let fingerprint = matched("x86_64");
        assert_eq!(
            choose_mode("aarch64", false, true, true, Some(&fingerprint)),
            Mode::Swap
        );

        let fingerprint = mismatched("x86_64");
        assert_eq!(
            choose_mode("aarch64", false, true, true, Some(&fingerprint)),
            Mode::Fallback("version-mismatch")
        );
        // The force flag exists for developer experiments, not production.
        assert_eq!(
            choose_mode("aarch64", true, true, true, Some(&fingerprint)),
            Mode::Swap
        );
    }

    #[test]
    fn arm_leaves_an_already_native_depot_alone() {
        let fingerprint = matched("aarch64");
        assert_eq!(
            choose_mode("aarch64", false, true, true, Some(&fingerprint)),
            Mode::AlreadyNative
        );
    }

    #[test]
    fn scoped_launches_need_a_working_fingerprint_on_arm() {
        assert_eq!(
            choose_mode("aarch64", false, true, true, None),
            Mode::Fallback("fingerprint-failed")
        );
        // An unscoped command (the sim) may swap without a game fingerprint.
        assert_eq!(choose_mode("aarch64", false, true, false, None), Mode::Swap);
    }

    #[test]
    fn windows_depots_are_out_of_scope() {
        let fingerprint = Fingerprint {
            jre_arch: None,
            ..matched("x86_64")
        };
        assert_eq!(
            choose_mode("aarch64", false, true, true, Some(&fingerprint)),
            Mode::Fallback("unhandled-depot")
        );
    }

    #[test]
    fn unsupported_hosts_and_missing_jvms_fall_back() {
        assert_eq!(
            choose_mode("riscv64", true, true, false, None),
            Mode::Fallback("unsupported-host-arch")
        );
        assert_eq!(
            choose_mode("aarch64", false, false, false, None),
            Mode::Fallback("no-jvm-in-command")
        );
    }

    #[test]
    fn recognises_the_known_failure_markers() {
        assert_eq!(
            failure_marker("[12:00:00.001] ERR Could not load platform"),
            Some("Could not load platform")
        );
        assert_eq!(
            failure_marker("java.lang.UnsatisfiedLinkError: no steamworks4j"),
            Some("UnsatisfiedLinkError")
        );
        assert_eq!(
            failure_marker("[12:00:00.002] SteamAPI.init=false"),
            Some("SteamAPI.init=false")
        );
        assert_eq!(
            failure_marker("SIM_FAULT steam-init-fail mode=hang"),
            Some("SIM_FAULT steam-init-fail")
        );
        assert_eq!(failure_marker("Started client with authentication"), None);
        assert_eq!(failure_marker(""), None);
    }

    #[test]
    fn maps_host_arch_to_the_lwjgl_extraction_directory() {
        let tmp = Path::new("/tmp");
        assert_eq!(
            lwjgl_extraction_dir(tmp, "vscode", "3.4.1+2", "x86_64"),
            PathBuf::from("/tmp/lwjgl_vscode/3.4.1+2/x64")
        );
        assert_eq!(
            lwjgl_extraction_dir(tmp, "deck", "3.4.1+2", "aarch64"),
            PathBuf::from("/tmp/lwjgl_deck/3.4.1+2/arm64")
        );
    }

    #[test]
    fn normalises_architecture_aliases() {
        assert_eq!(normalize_arch("amd64"), "x86_64");
        assert_eq!(normalize_arch("x86_64"), "x86_64");
        assert_eq!(normalize_arch("aarch64"), "aarch64");
        assert_eq!(normalize_arch("arm64"), "aarch64");
        assert_eq!(normalize_arch(" ARM64 "), "aarch64");
    }

    #[test]
    fn quotes_commands_for_the_log() {
        assert_eq!(
            shell_join(&args(&[
                "/games/Necesse/jre/bin/java",
                "-jar",
                "Necesse.jar"
            ])),
            "/games/Necesse/jre/bin/java -jar Necesse.jar"
        );
        assert_eq!(
            shell_join(&args(&["java", "-datadir", "/home/u/My Saves"])),
            "java -datadir '/home/u/My Saves'"
        );
        assert_eq!(shell_join(&args(&["java", "it's"])), "java 'it'\\''s'");
    }

    #[test]
    fn rejects_an_empty_command_at_the_cli_boundary() {
        assert!(cmd_run(&args(&["--"])).is_err());
        assert!(cmd_run(&args(&["--steam-root"])).is_err());
        assert!(cmd_run(&args(&["java", "-jar", "x.jar"])).is_err());
    }

    #[test]
    fn runtime_lookup_respects_the_release_architecture() {
        let root = env::temp_dir().join(format!("nativizer-runtime-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let x86 = root.join("a/bin");
        let arm = root.join("b/bin");
        fs::create_dir_all(&x86).unwrap();
        fs::create_dir_all(&arm).unwrap();
        fs::write(x86.join("java"), b"").unwrap();
        fs::write(arm.join("java"), b"").unwrap();
        fs::write(
            root.join("a/release"),
            "JAVA_RUNTIME_VERSION=\"17.0.21.1+2\"\nOS_ARCH=\"x86_64\"\n",
        )
        .unwrap();
        fs::write(
            root.join("b/release"),
            "JAVA_RUNTIME_VERSION=\"17.0.21.1+2\"\nOS_ARCH=\"aarch64\"\n",
        )
        .unwrap();

        assert_eq!(
            find_runtime(&root, "aarch64"),
            Some(root.join("b/bin/java"))
        );
        assert_eq!(find_runtime(&root, "x86_64"), Some(root.join("a/bin/java")));
        assert_eq!(find_runtime(&root, "riscv64"), None);
        let _ = fs::remove_dir_all(&root);
    }
}
