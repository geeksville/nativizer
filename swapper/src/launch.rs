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
const SIGINT: i32 = 2;

unsafe extern "C" {
    fn prctl(option: i32, ...) -> i32;
}

use crate::measure;
use crate::payload::{self, PayloadRef};
use crate::{
    classify_depot, find_default_steam_root, fingerprint_game_dir, fingerprint_steam_root, Depot,
    Fingerprint, LauncherKind, PackrConfig, RunRoot, DEFAULT_APPID,
};

pub(crate) const ENV_FORCE_SWAP: &str = "NATIVIZER_FORCE_SWAP";
pub(crate) const ENV_JAVA: &str = "NATIVIZER_JAVA";
pub(crate) const ENV_NO_FALLBACK: &str = "NATIVIZER_NO_FALLBACK";
pub(crate) const ENV_STEAMWORKS_LIB: &str = "NATIVIZER_STEAMWORKS_LIB";
pub(crate) const ENV_LIBGDX_LIBS: &str = "NATIVIZER_LIBGDX_LIBS";
pub(crate) const ENV_LWJGL_LIBS: &str = "NATIVIZER_LWJGL_LIBS";
pub(crate) const ENV_STEAM_STUB_DIR: &str = "NATIVIZER_STEAM_STUB_DIR";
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
    pub(crate) appid: Option<u32>,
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
        self.sync_to(&self.log_path);
    }

    /// Writes the same facts to an extra location (the FEX capture's `run.log`).
    fn sync_to(&self, path: &Path) {
        let Some(parent) = path.parent() else {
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
        let _ = fs::write(path, text);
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
#[cfg(test)]
fn choose_mode(
    host_arch: &str,
    force: bool,
    java_present: bool,
    scoped: bool,
    fingerprint: Option<&Fingerprint>,
) -> Mode {
    choose_mode_opts(host_arch, force, java_present, scoped, fingerprint, false)
}

fn choose_mode_opts(
    host_arch: &str,
    force: bool,
    launchable: bool,
    scoped: bool,
    fingerprint: Option<&Fingerprint>,
    observe: bool,
) -> Mode {
    if observe {
        return Mode::Inspect;
    }
    let native_jvm = fingerprint
        .and_then(|fingerprint| fingerprint.profile)
        .map(|profile| profile.launcher == LauncherKind::NativeJvm)
        .unwrap_or(false);
    let supported = matches!(host_arch, "x86_64" | "aarch64");
    // A Windows-only depot has no observable Linux command, so a verified
    // `NativeJvm` profile swaps on x86_64 too (the Intel mechanism proof).
    let should_swap = force || host_arch == "aarch64" || native_jvm;
    if !should_swap {
        return Mode::Inspect;
    }
    if !supported {
        return Mode::Fallback("unsupported-host-arch");
    }
    if !launchable {
        return Mode::Fallback("no-jvm-in-command");
    }
    if let Some(fingerprint) = fingerprint {
        let depot = classify_depot(fingerprint);
        if depot == Depot::WindowsOrUnknown {
            if native_jvm && fingerprint.verified() {
                if scoped && !fingerprint.matches_profile() {
                    return Mode::Fallback("version-mismatch");
                }
                return Mode::Swap;
            }
            return Mode::Fallback("unhandled-depot");
        }
        if depot_arch(depot) == Some(host_arch) && !force {
            return Mode::AlreadyNative;
        }
    }
    if host_arch == "aarch64" && !force {
        let Some(fingerprint) = fingerprint else {
            return if scoped {
                Mode::Fallback("fingerprint-failed")
            } else {
                Mode::Swap
            };
        };
        // Only verified profiles may swap by default; unknown apps need the
        // developer force flag until a profile pins their runtime contract.
        if !fingerprint.verified() {
            return Mode::Fallback("unverified-profile");
        }
        if scoped && !fingerprint.matches_profile() {
            return Mode::Fallback("version-mismatch");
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

/// Builds the Java argv for a Packr `config.json` launch.
fn packr_args(config: &PackrConfig, plan: Option<&NativePlan>) -> Vec<OsString> {
    let mut args: Vec<OsString> = config.vm_args.iter().map(OsString::from).collect();
    if let Some(plan) = plan {
        if let Some(libs) = &plan.libs {
            args.push(OsString::from(format!(
                "-Djava.library.path={}",
                libs.display()
            )));
            args.push(OsString::from(format!(
                "-Dorg.lwjgl.librarypath={}",
                libs.display()
            )));
        }
    }
    args.push(OsString::from("-cp"));
    let mut class_path: Vec<String> = Vec::new();
    if let Some(plan) = plan {
        if let Some(dir) = &plan.classpath {
            class_path.push(dir.display().to_string());
        }
        if let Some(dir) = &plan.libs {
            class_path.push(dir.display().to_string());
        }
    }
    class_path.extend(config.class_path.iter().cloned());
    args.push(OsString::from(class_path.join(":")));
    args.push(OsString::from(
        config.main_class.clone().unwrap_or_default(),
    ));
    args
}

/// Native files staged ahead of the game classpath.
#[derive(Debug, Clone, Default)]
struct NativePlan {
    /// Libraries: `java.library.path`, `org.lwjgl.librarypath`, classpath.
    libs: Option<PathBuf>,
    /// Class shadows/resources prepended to `-cp`.
    classpath: Option<PathBuf>,
}

/// A fully built child command (used by `NativeJvm` launches).
struct Prepared {
    program: OsString,
    args: Vec<OsString>,
    cwd: PathBuf,
}

/// LibGDX/Space Haven asks LWJGL for these unsuffixed names even on ARM64.
fn native_alias(name: &str) -> Option<&'static str> {
    match name {
        "libgdxarm64.so" | "libgdx64.so" => Some("libgdx64.so"),
        "libgdx-freetypearm64.so" | "libgdx-freetype64.so" => Some("libgdx-freetype64.so"),
        "libsteam_api.so" | "libsteam_api64.so" => Some("libsteam_api64.so"),
        "libsteamworks4j.so" | "libsteamworks4j64.so" => Some("libsteamworks4j64.so"),
        _ => None,
    }
}

/// Copies a Steamworks (or other override) directory into the staged `libs`
/// directory, creating the 64-suffixed aliases some forks ask for and
/// accepting only binaries for `host_arch`.
fn stage_native_bundle(
    source: &Path,
    dest: &Path,
    host_arch: &str,
) -> Result<Vec<String>, &'static str> {
    let expected = match host_arch {
        "aarch64" => "aarch64",
        "x86_64" => "x86_64",
        _ => return Err("unsupported-arch"),
    };
    fs::create_dir_all(dest).map_err(|_| "native-bundle-error")?;
    let mut staged = Vec::new();
    for entry in fs::read_dir(source).map_err(|_| "native-bundle-error")? {
        let path = entry.map_err(|_| "native-bundle-error")?.path();
        if path.extension().and_then(|ext| ext.to_str()) != Some("so") {
            continue;
        }
        if crate::elf_arch(&path) != Some(expected) {
            return Err("native-bundle-wrong-arch");
        }
        let Some(name) = path.file_name().and_then(|name| name.to_str()) else {
            continue;
        };
        fs::copy(&path, dest.join(name)).map_err(|_| "native-bundle-error")?;
        staged.push(name.to_string());
        if let Some(alias) = native_alias(name) {
            if alias != name {
                fs::copy(&path, dest.join(alias)).map_err(|_| "native-bundle-error")?;
                staged.push(alias.to_string());
            }
        }
    }
    staged.sort();
    staged.dedup();
    Ok(staged)
}

/// The `--steam-stub` payload for this architecture (see `steam-stub/`).
fn find_steam_stub(host_arch: &str) -> Option<PathBuf> {
    if let Some(dir) = env::var_os(ENV_STEAM_STUB_DIR) {
        let dir = PathBuf::from(dir);
        if dir.join("libsteamworks4j.so").is_file() {
            return Some(dir);
        }
    }
    let relative = PathBuf::from("native-overrides/steam-stub").join(host_arch);
    let mut candidates = vec![crate::xdg_path("XDG_DATA_HOME", ".local/share").join(&relative)];
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join("../../").join(&relative));
        }
    }
    candidates.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(relative));
    candidates
        .into_iter()
        .find(|dir| dir.join("libsteamworks4j.so").is_file())
}

/// An installed Steamworks pair for the game's `steamworks4j` version, resolved
/// from the payload registry (or a legacy `native-overrides` tree).
fn find_steamworks4j_pair(host_arch: &str, version: Option<&str>) -> Option<PathBuf> {
    let version = version?;
    payload::find_steamworks_pair(version, host_arch)
}

/// Native Steamworks libraries to stage before the JVM starts, in order:
/// `NATIVIZER_STEAMWORKS_LIB`, `--steam-stub`, then an installed ARM64 pair for
/// the game's `steamworks4j` version. `Err` means the requested stub payload is
/// missing.
fn steam_libs_dir(
    host_arch: &str,
    steamworks4j: Option<&str>,
    opts: &measure::Options,
    report: &mut Report,
) -> Result<Option<PathBuf>, &'static str> {
    if let Some(dir) = env::var_os(ENV_STEAMWORKS_LIB) {
        let dir = PathBuf::from(dir);
        report.set("steamworks_lib", dir.display().to_string());
        report.set("steamworks_lib_kind", "explicit");
        return Ok(Some(dir));
    }
    if opts.steam_stub {
        return match find_steam_stub(host_arch) {
            Some(dir) => {
                report.set("steam_stub", "true");
                report.set("steam_stub_dir", dir.display().to_string());
                Ok(Some(dir))
            }
            None => {
                report.set("steam_stub", "missing");
                Err("steam-stub-missing")
            }
        };
    }
    if let Some(dir) = find_steamworks4j_pair(host_arch, steamworks4j) {
        report.set("steamworks_lib", dir.display().to_string());
        report.set("steamworks_lib_kind", "override");
        return Ok(Some(dir));
    }
    Ok(None)
}

/// Stages the profile's payload bundles plus the Steamworks pair into `dest`.
///
/// The Steamworks pair is passed separately because it can come from
/// `NATIVIZER_STEAMWORKS_LIB`, `--steam-stub`, or the payload registry (see
/// `steam_libs_dir`); it is merged into the same `libs` directory so the JVM
/// finds both the game's libraries and the Steam shim on one path.
fn prepare_native_plan(
    fingerprint: &Fingerprint,
    host_arch: &str,
    steam_libs: Option<&Path>,
    dest: &Path,
    report: &mut Report,
) -> Result<Option<NativePlan>, String> {
    let native_jvm = fingerprint
        .profile
        .map(|profile| profile.launcher == LauncherKind::NativeJvm)
        .unwrap_or(false);
    if host_arch != "aarch64" && !native_jvm {
        return Ok(None);
    }
    let mut refs: Vec<PayloadRef> = Vec::new();
    if let Some(profile) = fingerprint.profile {
        for payload in profile.payloads {
            match payload.name {
                "lwjgl" if fingerprint.lwjgl_arm64_bundled => {
                    report.set("lwjgl_natives", "bundled-arm64");
                    continue;
                }
                "libgdx" if fingerprint.libgdx_arm64_bundled && !profile.libgdx_aliases => {
                    report.set("libgdx_natives", "bundled-arm64");
                    continue;
                }
                _ => {}
            }
            refs.push(*payload);
        }
    }
    let plan = payload::stage(&refs, fingerprint, host_arch, dest)?;
    for (key, value) in &plan.facts {
        report.set(key, value.clone());
    }
    let mut libs = plan.libs;
    for (env_name, label) in [(ENV_LIBGDX_LIBS, "libgdx"), (ENV_LWJGL_LIBS, "lwjgl")] {
        if let Some(dir) = env::var_os(env_name) {
            let target = dest.join("libs");
            fs::create_dir_all(&target).map_err(|err| format!("{label}-override-error:{err}"))?;
            let staged = stage_native_bundle(Path::new(&dir), &target, host_arch)
                .map_err(|reason| format!("{label}-override-{reason}"))?;
            report.set(
                &format!("{label}_override"),
                dir.to_string_lossy().to_string(),
            );
            report.set(&format!("{label}_override_staged"), staged.join(","));
            libs = Some(target);
        }
    }
    if let Some(dir) = steam_libs {
        let target = dest.join("libs");
        fs::create_dir_all(&target).map_err(|err| format!("steamworks-lib-error:{err}"))?;
        let staged =
            stage_native_bundle(dir, &target, host_arch).map_err(|reason| reason.to_string())?;
        report.set("steamworks_staged", staged.join(","));
        libs = Some(target);
    }
    if libs.is_none() && plan.classpath.is_none() {
        return Ok(None);
    }
    Ok(Some(NativePlan {
        libs,
        classpath: plan.classpath,
    }))
}

/// Rebuilds the Java command for a launcher that embeds its own JVM.
fn prepare_native_jvm(
    fingerprint: &Fingerprint,
    java: &Path,
    plan: Option<&NativePlan>,
    run_root: &Path,
    report: &mut Report,
) -> Result<Prepared, String> {
    let profile = fingerprint
        .profile
        .ok_or_else(|| "native-jvm-profile-missing".to_string())?;
    let main_jar = profile
        .main_jar
        .ok_or_else(|| "native-jvm-main-jar-missing".to_string())?;
    let main_class = profile
        .main_class
        .ok_or_else(|| "native-jvm-main-class-missing".to_string())?;
    let mut args: Vec<OsString> = profile.vm_args.iter().map(OsString::from).collect();
    for property in payload::locale_properties() {
        args.push(OsString::from(property));
    }
    let mut classpath: Vec<String> = Vec::new();
    if let Some(plan) = plan {
        if let Some(dir) = &plan.classpath {
            classpath.push(dir.display().to_string());
        }
        if let Some(libs) = &plan.libs {
            args.push(OsString::from(format!(
                "-Djava.library.path={}",
                libs.display()
            )));
            args.push(OsString::from(format!(
                "-Dorg.lwjgl.librarypath={}",
                libs.display()
            )));
            classpath.push(libs.display().to_string());
        }
    }
    classpath.push(run_root.join(main_jar).display().to_string());
    args.push(OsString::from("-cp"));
    args.push(OsString::from(classpath.join(":")));
    args.push(OsString::from(main_class));
    report.set("launcher", "native-jvm");
    report.set("main_class", main_class.to_string());
    report.set("classpath", classpath.join(":"));
    report.set("vm_args", profile.vm_args.join(" "));
    Ok(Prepared {
        program: java.as_os_str().to_owned(),
        args,
        cwd: run_root.to_path_buf(),
    })
}

fn apply_native_plan(
    argv: &[String],
    java_index: Option<usize>,
    plan: &NativePlan,
) -> Vec<OsString> {
    let mut args: Vec<OsString> = argv.iter().map(OsString::from).collect();
    let insert_at = java_index.map(|index| index + 1).unwrap_or(0);
    let mut prelude: Vec<OsString> = Vec::new();
    if let Some(libs) = &plan.libs {
        prelude.push(OsString::from(format!(
            "-Djava.library.path={}",
            libs.display()
        )));
        prelude.push(OsString::from(format!(
            "-Dorg.lwjgl.librarypath={}",
            libs.display()
        )));
    }
    for (offset, flag) in prelude.into_iter().enumerate() {
        args.insert(insert_at + offset, flag);
    }
    let prefix = classpath_prefix(plan);
    if !prefix.is_empty() {
        let search_from = java_index.unwrap_or(0);
        if let Some(index) = args
            .iter()
            .enumerate()
            .skip(search_from)
            .find(|(_, arg)| *arg == "-cp" || *arg == "-classpath")
            .map(|(index, _)| index)
        {
            if let Some(value) = args.get(index + 1) {
                args[index + 1] = OsString::from(format!("{prefix}:{}", value.to_string_lossy()));
            }
        }
    }
    args
}

/// Classpath entries a native plan contributes, in precedence order.
fn classpath_prefix(plan: &NativePlan) -> String {
    let mut parts: Vec<String> = Vec::new();
    if let Some(dir) = &plan.classpath {
        parts.push(dir.display().to_string());
    }
    if let Some(dir) = &plan.libs {
        parts.push(dir.display().to_string());
    }
    parts.join(":")
}

struct Probe {
    fingerprint: Option<Fingerprint>,
    /// True when the command or the caller ties this launch to a game install,
    /// so a failed/mismatched fingerprint must block a production swap.
    scoped: bool,
    error: Option<String>,
}

fn probe_fingerprint(argv: &[String], hints: &Hints, appid: u32, steam_scoped: bool) -> Probe {
    if let Some(dir) = &hints.game_dir {
        return probe_game_dir(dir, true, hints.steam_root.as_deref(), appid);
    }
    if let Some(dir) = jar_dir(argv) {
        return probe_game_dir(&dir, true, hints.steam_root.as_deref(), appid);
    }
    match hints.steam_root.clone().or_else(find_default_steam_root) {
        Some(root) => match fingerprint_steam_root(&root, appid) {
            Ok(fingerprint) => Probe {
                fingerprint: Some(fingerprint),
                scoped: steam_scoped,
                error: None,
            },
            Err(err) => Probe {
                fingerprint: None,
                scoped: steam_scoped,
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
fn probe_game_dir(dir: &Path, scoped: bool, steam_root: Option<&Path>, appid: u32) -> Probe {
    match fingerprint_game_dir(appid, dir, None, None) {
        Ok(fingerprint) => {
            let root = steam_root
                .map(Path::to_path_buf)
                .or_else(find_default_steam_root);
            if let Some(root) = root {
                if let Ok(acf) = fingerprint_steam_root(&root, appid) {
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
    let matched = fingerprint.matches_profile();
    report.set(
        "game_dir",
        fingerprint
            .game_dir
            .as_ref()
            .map(|dir| dir.display().to_string())
            .unwrap_or_else(|| "<unknown>".to_string()),
    );
    report.set("appid", fingerprint.appid.to_string());
    report.set(
        "profile",
        fingerprint
            .profile
            .map(|profile| profile.name)
            .unwrap_or("generic-java"),
    );
    report.set("verified", fingerprint.verified().to_string());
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
        "jre_os",
        fingerprint
            .jre_os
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
        fingerprint.lwjgl_version.clone().unwrap_or_else(|| {
            if fingerprint.lwjgl_bundled {
                "bundled".to_string()
            } else {
                "<unknown>".to_string()
            }
        }),
    );
    report.set("framework", fingerprint.framework().as_str());
    report.set("libgdx", fingerprint.libgdx.to_string());
    report.set(
        "libgdx_version",
        fingerprint.libgdx_version.as_deref().unwrap_or("<unknown>"),
    );
    report.set(
        "libgdx_arm64_bundled",
        fingerprint.libgdx_arm64_bundled.to_string(),
    );
    report.set(
        "lwjgl_arm64_bundled",
        fingerprint.lwjgl_arm64_bundled.to_string(),
    );
    report.set(
        "steamworks4j",
        fingerprint.steamworks4j.clone().unwrap_or_else(|| {
            if fingerprint.steamworks4j_bundled {
                "bundled".to_string()
            } else {
                "<unknown>".to_string()
            }
        }),
    );
    report.set("launcher", fingerprint.launcher.as_str());
    if let Some(jar) = &fingerprint.main_jar {
        report.set("main_jar", jar.clone());
    }
    if let Some(class) = &fingerprint.main_class {
        report.set("main_class", class.clone());
    }
    if let Some(packr) = &fingerprint.packr {
        report.set("packr_classpath", packr.class_path.join(":"));
        report.set("packr_vmargs", packr.vm_args.join(" "));
    }
    if let Some(required) = fingerprint.required_java() {
        report.set("required_java", required.to_string());
    }
    report.set("depot", depot.as_str());
    report.set("match", matched.to_string());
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
/// (and Java major, when the profile needs one) matches.
fn find_runtime(root: &Path, host_arch: &str, required_java: Option<u32>) -> Option<PathBuf> {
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
        .find(|java| {
            java.is_file() && arch_matches(java, host_arch) && java_satisfies(java, required_java)
        })
}

fn arch_matches(java: &Path, host_arch: &str) -> bool {
    match java_release(java).and_then(|release| release.get("OS_ARCH").cloned()) {
        Some(arch) => normalize_arch(&arch) == normalize_arch(host_arch),
        // No release file: accept it; the spawn is the real test.
        None => true,
    }
}

fn java_major(java: &Path) -> Option<u32> {
    let release = java_release(java)?;
    let version = release
        .get("JAVA_VERSION")
        .or_else(|| release.get("JAVA_RUNTIME_VERSION"))?;
    let major = if let Some(rest) = version.strip_prefix("1.") {
        rest.split('.').next()?
    } else {
        version.split('.').next()?
    };
    major.parse().ok()
}

fn java_satisfies(java: &Path, required_java: Option<u32>) -> bool {
    match (required_java, java_major(java)) {
        (Some(required), Some(major)) => major >= required,
        _ => true,
    }
}

fn check_runtime(
    java: PathBuf,
    host_arch: &str,
    required_java: Option<u32>,
) -> Result<PathBuf, &'static str> {
    match java_release(&java).and_then(|release| release.get("OS_ARCH").cloned()) {
        Some(arch) if normalize_arch(&arch) != normalize_arch(host_arch) => {
            return Err("runtime-arch-mismatch");
        }
        _ => {}
    }
    if !java_satisfies(&java, required_java) {
        return Err("runtime-too-old");
    }
    Ok(java)
}

fn resolve_runtime(
    host_arch: &str,
    required_java: Option<u32>,
    report: &mut Report,
) -> Result<PathBuf, &'static str> {
    if let Some(required) = required_java {
        report.set("required_java", required.to_string());
    }
    if let Some(value) = env::var_os(ENV_JAVA) {
        let java = PathBuf::from(value);
        if !java.is_file() {
            return Err("java-override-missing");
        }
        report.set("runtime_source", "override");
        if let Some(major) = java_major(&java) {
            report.set("java_major", major.to_string());
        }
        return check_runtime(java, host_arch, required_java);
    }
    if host_arch == "aarch64" {
        let data = crate::xdg_path("XDG_DATA_HOME", ".local/share");
        if let Some(java) = find_runtime(&data.join("runtimes"), host_arch, required_java) {
            report.set("runtime_source", "runtimes");
            if let Some(major) = java_major(&java) {
                report.set("java_major", major.to_string());
            }
            return check_runtime(java, host_arch, required_java);
        }
        if let Some(java) = host_java() {
            report.set("runtime_source", "system-fallback");
            if let Some(major) = java_major(&java) {
                report.set("java_major", major.to_string());
            }
            return check_runtime(java, host_arch, required_java);
        }
        return Err("runtime-missing");
    }
    match host_java() {
        Some(java) => {
            report.set("runtime_source", "system");
            if let Some(major) = java_major(&java) {
                report.set("java_major", major.to_string());
            }
            check_runtime(java, host_arch, required_java)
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
    fps_feed: Option<Arc<Mutex<measure::MarkerFeed>>>,
    tee: Option<Arc<Mutex<fs::File>>>,
) {
    let mut reader = BufReader::new(reader);
    let mut buffer = Vec::new();
    loop {
        buffer.clear();
        match reader.read_until(b'\n', &mut buffer) {
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
        if let Some(tee) = &tee {
            if let Ok(mut file) = tee.lock() {
                let _ = file.write_all(&buffer);
            }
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
        if let Some(feed) = &fps_feed {
            if let Ok(mut feed) = feed.lock() {
                feed.observe(&line);
            }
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
    stopped: Option<i32>,
}

fn supervise(
    child: &mut Child,
    marker_seen: Arc<AtomicBool>,
    marker_name: Arc<Mutex<Option<String>>>,
    mut sampler: Option<&mut measure::Sampler>,
    fps_feed: Option<&Arc<Mutex<measure::MarkerFeed>>>,
    mangohud: &mut Option<measure::MangohudFeed>,
    gamescope: &mut Option<measure::GamescopeFeed>,
) -> io::Result<Outcome> {
    let start = Instant::now();
    let mut stopped = None;
    let status = loop {
        if let Some(signal) = measure::stop_signal() {
            stopped = Some(signal);
            break None;
        }
        if marker_seen.load(Ordering::SeqCst) {
            break None;
        }
        match child.try_wait()? {
            Some(status) => break Some(status),
            None => {
                if let Some(sampler) = sampler.as_deref_mut() {
                    let now = Instant::now();
                    if sampler.due(now) {
                        sampler.tick(now, fps_feed, mangohud, gamescope);
                    }
                }
                thread::sleep(Duration::from_millis(50));
            }
        }
    };
    if stopped.is_some() {
        measure::terminate_child(child.id(), SIGTERM);
        let deadline = Instant::now() + Duration::from_secs(5);
        while Instant::now() < deadline {
            if child.try_wait()?.is_some() {
                break;
            }
            thread::sleep(Duration::from_millis(50));
        }
        if child.try_wait()?.is_none() {
            measure::terminate_child(child.id(), measure::SIGKILL);
        }
        let _ = child.wait();
    } else if status.is_none() {
        let _ = child.kill();
        let _ = child.wait();
    }
    let marker = marker_name.lock().ok().and_then(|slot| slot.clone());
    Ok(Outcome {
        status: status.and_then(|status| status.code()),
        marker,
        elapsed: start.elapsed(),
        stopped,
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

#[allow(clippy::too_many_arguments)]
fn spawn_supervised(
    argv: &[String],
    java_index: Option<usize>,
    java: Option<&Path>,
    packr: Option<&PackrConfig>,
    native_plan: Option<&NativePlan>,
    prepared: Option<&Prepared>,
    steam_libs: Option<&Path>,
    fex_capture: Option<&crate::fex::Capture>,
    sanitise_env: bool,
    mode: &str,
    measure_opts: &measure::Options,
    report: &mut Report,
    allow_fallback: bool,
    no_fallback: bool,
) -> io::Result<ExitCode> {
    let host_arch = env::consts::ARCH;
    let report_dir = measure::report_dir(measure_opts);
    if let Some(java) = java {
        report.set("java", java.display().to_string());
        if let Some(index) = java_index {
            report.set("depot_java", argv[index].clone());
        } else if packr.is_some() {
            report.set("packr_launcher", argv[0].clone());
        }
    }
    if let Some(config) = packr {
        report.set("main_class", config.main_class.clone().unwrap_or_default());
        report.set("classpath", config.class_path.join(":"));
        report.set("vm_args", config.vm_args.join(" "));
        report.set("launcher", "packr");
    }
    if let Some(plan) = native_plan {
        if let Some(libs) = &plan.libs {
            report.set("native_libs", libs.display().to_string());
        }
        if let Some(classpath) = &plan.classpath {
            report.set("native_classpath", classpath.display().to_string());
        }
    }
    if let Some(prepared) = prepared {
        report.set("launch_kind", "native-jvm");
        report.set("cwd", prepared.cwd.display().to_string());
    }

    if sanitise_env && prepared.is_none() {
        if let Some(dir) = steam_libs {
            match shadow_natives(dir, host_arch) {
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
    }

    // A FEX repro should be clean: do not inject MangoHud unless the caller
    // explicitly asked for it. Gamescope's stats pipe stays (it is passive).
    let fex_clean = fex_capture.is_some() && measure_opts.fps == measure::FpsMode::Auto;
    let mh_plan = if measure_opts.enabled && !fex_clean {
        match measure::mangohud_plan(measure_opts, host_arch, &report_dir, sanitise_env) {
            Ok(plan) => plan,
            Err(err) => {
                eprintln!("nativizer: mangohud: {err}");
                None
            }
        }
    } else {
        None
    };
    if fex_clean && measure_opts.enabled {
        report.set("mangohud_skipped", "fex-debug (--fps=mangohud injects it)");
    }
    let gamescope_feed = if measure_opts.enabled
        && matches!(
            measure_opts.fps,
            measure::FpsMode::Auto | measure::FpsMode::Gamescope
        )
        && measure::GamescopeFeed::available()
    {
        let expected = measure::expected_appid();
        report.set(
            "gamescope_stats",
            measure::GamescopeFeed::path()
                .map(|path| path.display().to_string())
                .unwrap_or_default(),
        );
        report.set(
            "gamescope_expected",
            expected
                .map(|appid| appid.to_string())
                .unwrap_or_else(|| "<unset>".to_string()),
        );
        Some(measure::GamescopeFeed::new(expected))
    } else {
        None
    };
    if gamescope_feed.is_some() {
        report.set("fps_source", "gamescope");
    } else {
        match (&mh_plan, measure_opts.fps_marker.as_deref()) {
            (Some(plan), _) => {
                report.set(
                    "fps_source",
                    if plan.injected {
                        "mangohud"
                    } else {
                        "mangohud-existing"
                    },
                );
                report.set("mangohud_lib", plan.preload.clone());
                report.set("mangohud_dir", plan.run_dir.display().to_string());
            }
            (None, Some(prefix)) => {
                report.set("fps_source", "marker");
                report.set("fps_marker", prefix);
            }
            (None, None) => {
                report.set("fps_source", "none");
            }
        }
    }
    report.set("measure", measure_opts.enabled.to_string());
    report.set("measure_mode", mode);
    report.emit();
    if let Some(capture) = fex_capture {
        report.sync_to(&capture.dir().join("run.log"));
    }

    let (program, args): (OsString, Vec<OsString>) = if let Some(prepared) = prepared {
        (prepared.program.clone(), prepared.args.clone())
    } else if let (Some(java), Some(config)) = (java, packr) {
        (java.as_os_str().to_owned(), packr_args(config, native_plan))
    } else {
        let mut args: Vec<OsString> = argv.iter().map(OsString::from).collect();
        if let (Some(index), Some(java)) = (java_index, java) {
            args[index] = java.as_os_str().to_owned();
        }
        if let Some(plan) = native_plan {
            args = apply_native_plan(argv, java_index, plan);
            if let (Some(index), Some(java)) = (java_index, java) {
                args[index] = java.as_os_str().to_owned();
            }
        }
        (args.remove(0), args)
    };
    let mut command = Command::new(program);
    command
        .args(args)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    if let Some(prepared) = prepared {
        command.current_dir(&prepared.cwd);
    }
    if sanitise_env {
        command
            .env_remove("LD_PRELOAD")
            .env_remove("LD_LIBRARY_PATH")
            .env("NATIVIZER_SWAPPED", "1");
        if let Some(java) = java {
            command.env("NATIVIZER_RUNTIME", java.as_os_str());
        }
    }
    if let Some(capture) = fex_capture {
        // FEX reads FEX_SILENTLOG/FEX_OUTPUTLOG when it starts; the isolation
        // override travels with the same child only.
        for (key, value) in capture.env_vars() {
            command.env(key, value);
        }
    }
    if let Some(plan) = &mh_plan {
        let mut preload = if sanitise_env {
            String::new()
        } else {
            env::var("LD_PRELOAD").unwrap_or_default()
        };
        if plan.injected {
            if !preload.is_empty() {
                preload.push(':');
            }
            preload.push_str(&plan.preload);
        }
        if !preload.is_empty() {
            command.env("LD_PRELOAD", preload);
        }
        command.env("MANGOHUD", "1");
        command.env("MANGOHUD_CONFIG", &plan.config);
    }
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
            eprintln!("nativizer: cannot start {}: {err}", argv[0]);
            return if allow_fallback {
                fallback_or_exit(argv, "spawn-error", no_fallback, report, 1)
            } else {
                Ok(ExitCode::from(1))
            };
        }
    };

    let marker_seen = Arc::new(AtomicBool::new(false));
    let marker_name = Arc::new(Mutex::new(None));
    let fps_feed = if measure_opts.enabled {
        measure_opts
            .fps_marker
            .clone()
            .map(|prefix| Arc::new(Mutex::new(measure::MarkerFeed::new(Some(prefix)))))
    } else {
        None
    };
    let mut mangohud_feed = mh_plan.map(|plan| measure::MangohudFeed::new(plan.run_dir));
    let mut gamescope_feed = gamescope_feed;
    let mut sampler = if measure_opts.enabled {
        let sampler = measure::Sampler::new(measure_opts, child.id(), &report_dir, mode, argv);
        for (key, value) in sampler.facts() {
            eprintln!("nativizer: {key}={value}");
            report.set(&key, value);
        }
        report.sync();
        if let Some(capture) = fex_capture {
            report.sync_to(&capture.dir().join("run.log"));
        }
        Some(sampler)
    } else {
        None
    };

    let to_stderr = measure_opts.json;
    let fex_tee = match fex_capture {
        Some(capture) => match capture.output_tee() {
            Ok(file) => Some(Arc::new(Mutex::new(file))),
            Err(err) => {
                eprintln!(
                    "nativizer: fex-debug: cannot open {}: {err}",
                    capture.output_log().display()
                );
                None
            }
        },
        None => None,
    };
    if let Some(stdout) = child.stdout.take() {
        let seen = Arc::clone(&marker_seen);
        let name = Arc::clone(&marker_name);
        let feed = fps_feed.clone();
        let tee = fex_tee.clone();
        thread::spawn(move || pump_stream(stdout, to_stderr, seen, name, feed, tee));
    }
    if let Some(stderr) = child.stderr.take() {
        let seen = Arc::clone(&marker_seen);
        let name = Arc::clone(&marker_name);
        let feed = fps_feed.clone();
        let tee = fex_tee.clone();
        thread::spawn(move || pump_stream(stderr, true, seen, name, feed, tee));
    }

    let outcome = supervise(
        &mut child,
        Arc::clone(&marker_seen),
        marker_name,
        sampler.as_mut(),
        fps_feed.as_ref(),
        &mut mangohud_feed,
        &mut gamescope_feed,
    )?;
    report.set(
        "child_exit",
        match outcome.status {
            Some(code) => code.to_string(),
            None => outcome
                .stopped
                .map(|signal| format!("signal:{signal}"))
                .unwrap_or_else(|| "<signal>".to_string()),
        },
    );
    report.set(
        "child_seconds",
        format!("{:.2}", outcome.elapsed.as_secs_f64()),
    );
    if let Some(feed) = gamescope_feed.as_ref() {
        if let Some(focus) = feed.focus() {
            report.set("gamescope_focus", focus.to_string());
        }
        if let Some(pct) = feed.focus_pct() {
            report.set("gamescope_focus_pct", format!("{pct:.0}"));
        }
    }
    report.sync();

    // The side logs (Proton's, a JVM hs_err, Armada's FEX config) can only be
    // collected once the child has stopped writing them.
    if let Some(capture) = fex_capture {
        for (key, value) in capture.finish() {
            report.set(&key, value);
        }
        report.sync_to(&capture.dir().join("run.log"));
    }

    let fallback_reason = if allow_fallback {
        if let Some(marker) = &outcome.marker {
            Some(format!("failure-marker:{marker}"))
        } else if outcome.stopped.is_some() {
            None
        } else if let Some(code) = outcome.status {
            if code != 0 && outcome.elapsed < WATCHDOG_WINDOW {
                Some(format!("early-exit:{code}"))
            } else {
                None
            }
        } else if outcome.elapsed < WATCHDOG_WINDOW {
            Some("early-signal".to_string())
        } else {
            None
        }
    } else {
        None
    };

    if let Some(sampler) = sampler.as_ref() {
        let end = measure::EndState {
            exit: outcome.status,
            signal: outcome.stopped,
            fallback: fallback_reason.clone(),
            marker: outcome.marker.clone(),
        };
        let summary = sampler.snapshot(true, Some(end));
        measure::emit(&summary, measure_opts);
        for (key, value) in measure::facts(&summary) {
            eprintln!("nativizer: {key}={value}");
            report.set(&key, value);
        }
        report.sync();
    }
    if let Some(capture) = fex_capture {
        report.sync_to(&capture.dir().join("run.log"));
    }

    if let Some(reason) = fallback_reason {
        let code = outcome.status.unwrap_or(1).clamp(1, 255) as u8;
        return fallback_or_exit(argv, &reason, no_fallback, report, code);
    }
    if let Some(signal) = outcome.stopped {
        return Ok(ExitCode::from(if signal == SIGINT { 130 } else { 143 }));
    }
    Ok(exit_code(outcome.status))
}

/// Entry point for `nativizer run` and for wrapper mode (`nativizer %command%`).
pub(crate) fn run_command(
    argv: &[String],
    hints: &Hints,
    measure_opts: &measure::Options,
) -> io::Result<ExitCode> {
    let host_arch = env::consts::ARCH;
    let force = env_flag(ENV_FORCE_SWAP);
    let no_fallback = env_flag(ENV_NO_FALLBACK);
    measure::install_stop_handlers();

    let env_appid = crate::appid_from_env();
    let appid = hints.appid.or(env_appid).unwrap_or(DEFAULT_APPID);
    let steam_scoped = hints.appid.is_some() || env_appid.is_some();

    let mut report = Report::new();
    report.set("version", env!("CARGO_PKG_VERSION"));
    report.set("host_arch", host_arch);
    report.set("appid", appid.to_string());
    report.set("force_swap", force.to_string());
    report.set("observe", measure_opts.observe.to_string());
    report.set("fex_debug", measure_opts.fex_debug.to_string());
    if measure_opts.fex_debug {
        report.set("fex_test", measure_opts.fex_test.as_str());
    }
    report.set("measure", measure_opts.enabled.to_string());
    report.set("command", shell_join(argv));
    let log_path = report.log_path.display().to_string();
    report.set("log", log_path);

    let probe = probe_fingerprint(argv, hints, appid, steam_scoped);
    if let Some(fingerprint) = &probe.fingerprint {
        add_fingerprint_facts(&mut report, fingerprint);
        let depot = classify_depot(fingerprint);
        let matched = fingerprint.matches_profile();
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
    let game_dir = probe
        .fingerprint
        .as_ref()
        .and_then(|fingerprint| fingerprint.game_dir.clone())
        .or_else(|| hints.game_dir.clone())
        .or_else(|| env::current_dir().ok());
    let packr = if java_index.is_none() {
        probe
            .fingerprint
            .as_ref()
            .and_then(|fingerprint| fingerprint.packr.clone())
            .or_else(|| game_dir.as_deref().and_then(crate::read_packr_config))
    } else {
        None
    };
    let native_jvm = probe
        .fingerprint
        .as_ref()
        .and_then(|fingerprint| fingerprint.profile)
        .map(|profile| profile.launcher == LauncherKind::NativeJvm)
        .unwrap_or(false);
    let shadow_root = probe
        .fingerprint
        .as_ref()
        .and_then(|fingerprint| fingerprint.profile)
        .map(|profile| profile.run_root == RunRoot::ShadowDir)
        .unwrap_or(false);
    let launchable = java_index.is_some() || packr.is_some() || native_jvm;
    let required_java = probe
        .fingerprint
        .as_ref()
        .and_then(|fingerprint| fingerprint.required_java());
    if let Some(config) = &packr {
        report.set("launcher", "packr");
        report.set("main_class", config.main_class.clone().unwrap_or_default());
        report.set("classpath", config.class_path.join(":"));
        report.set("vm_args", config.vm_args.join(" "));
    }

    let mode = choose_mode_opts(
        host_arch,
        force,
        launchable,
        probe.scoped,
        probe.fingerprint.as_ref(),
        // A FEX bug only exists on the FEX path: never swap while debugging it.
        measure_opts.observe || measure_opts.fex_debug,
    );
    match mode {
        Mode::Inspect | Mode::AlreadyNative => {
            let fex_capture = if measure_opts.fex_debug {
                match crate::fex::Capture::prepare(appid, measure_opts) {
                    Ok(capture) => {
                        for (key, value) in capture.facts() {
                            report.set(&key, value);
                        }
                        Some(capture)
                    }
                    Err(err) => {
                        eprintln!("nativizer: fex-debug: cannot prepare capture: {err}");
                        None
                    }
                }
            } else {
                None
            };
            let label = if measure_opts.fex_debug {
                "fex-debug"
            } else if measure_opts.observe {
                "observe"
            } else {
                mode.as_str()
            };
            report.set("decision", label);
            if measure_opts.enabled || fex_capture.is_some() {
                spawn_supervised(
                    argv,
                    None,
                    None,
                    packr.as_ref(),
                    None,
                    None,
                    None,
                    fex_capture.as_ref(),
                    false,
                    label,
                    measure_opts,
                    &mut report,
                    false,
                    no_fallback,
                )
            } else {
                report.emit();
                exec_original(argv)
            }
        }
        Mode::Fallback(reason) => {
            report.set("decision", format!("fallback-{reason}"));
            fallback_or_exit(argv, reason, no_fallback, &mut report, 1)
        }
        Mode::Swap => {
            let java = match resolve_runtime(host_arch, required_java, &mut report) {
                Ok(java) => java,
                Err(reason) => {
                    report.set("decision", format!("fallback-{reason}"));
                    return fallback_or_exit(argv, reason, no_fallback, &mut report, 1);
                }
            };
            // Explicit NATIVIZER_STEAMWORKS_LIB pair, the local no-op stub
            // (--steam-stub), or an installed pair matching the game's
            // steamworks4j version (detected or curated in the profile).
            let steamworks4j = probe.fingerprint.as_ref().and_then(|fingerprint| {
                fingerprint.steamworks4j.as_deref().or_else(|| {
                    fingerprint
                        .profile
                        .and_then(|profile| profile.steamworks4j_payload)
                })
            });
            let steam_libs =
                match steam_libs_dir(host_arch, steamworks4j, measure_opts, &mut report) {
                    Ok(dir) => dir,
                    Err(reason) => {
                        report.set("decision", format!("fallback-{reason}"));
                        return fallback_or_exit(argv, reason, no_fallback, &mut report, 1);
                    }
                };
            // A Windows launcher needs a writable working directory whose
            // `libs/` is real; everything else stages outside the depot.
            let dest = if shadow_root {
                let Some(fingerprint) = probe.fingerprint.as_ref() else {
                    report.set("decision", "fallback-fingerprint-failed");
                    return fallback_or_exit(
                        argv,
                        "fingerprint-failed",
                        no_fallback,
                        &mut report,
                        1,
                    );
                };
                let Some(dir) = game_dir.as_deref() else {
                    report.set("decision", "fallback-game-dir-missing");
                    return fallback_or_exit(argv, "game-dir-missing", no_fallback, &mut report, 1);
                };
                let main_jar = fingerprint.profile.and_then(|profile| profile.main_jar);
                match payload::prepare_run_root(appid, dir, main_jar) {
                    Ok(root) => {
                        report.set("run_root", root.display().to_string());
                        root
                    }
                    Err(err) => {
                        let reason = format!("run-root-error:{err}");
                        report.set("decision", format!("fallback-{reason}"));
                        return fallback_or_exit(
                            argv,
                            reason.as_str(),
                            no_fallback,
                            &mut report,
                            1,
                        );
                    }
                }
            } else {
                crate::xdg_path("XDG_DATA_HOME", ".local/share")
                    .join("native-overrides/staged")
                    .join(appid.to_string())
            };
            let native_plan = match probe.fingerprint.as_ref() {
                Some(fingerprint) => {
                    match prepare_native_plan(
                        fingerprint,
                        host_arch,
                        steam_libs.as_deref(),
                        &dest,
                        &mut report,
                    ) {
                        Ok(plan) => plan,
                        Err(reason) => {
                            report.set("decision", format!("fallback-{reason}"));
                            return fallback_or_exit(
                                argv,
                                reason.as_str(),
                                no_fallback,
                                &mut report,
                                1,
                            );
                        }
                    }
                }
                None => None,
            };
            let prepared = if native_jvm {
                let Some(fingerprint) = probe.fingerprint.as_ref() else {
                    report.set("decision", "fallback-fingerprint-failed");
                    return fallback_or_exit(
                        argv,
                        "fingerprint-failed",
                        no_fallback,
                        &mut report,
                        1,
                    );
                };
                match prepare_native_jvm(
                    fingerprint,
                    &java,
                    native_plan.as_ref(),
                    &dest,
                    &mut report,
                ) {
                    Ok(prepared) => Some(prepared),
                    Err(reason) => {
                        report.set("decision", format!("fallback-{reason}"));
                        return fallback_or_exit(
                            argv,
                            reason.as_str(),
                            no_fallback,
                            &mut report,
                            1,
                        );
                    }
                }
            } else {
                None
            };
            report.set("decision", "swap");
            spawn_supervised(
                argv,
                java_index,
                Some(&java),
                packr.as_ref(),
                native_plan.as_ref(),
                prepared.as_ref(),
                steam_libs.as_deref(),
                None,
                true,
                "swap",
                measure_opts,
                &mut report,
                true,
                no_fallback,
            )
        }
    }
}

pub(crate) fn cmd_run(args: &[String], measure_opts: &measure::Options) -> io::Result<ExitCode> {
    let mut opts = measure_opts.clone();
    let mut hints = Hints::default();
    let mut command: Option<Vec<String>> = None;
    let mut index = 0;
    while index < args.len() {
        if args[index] == "--" {
            command = Some(args[index + 1..].to_vec());
            break;
        }
        if let Some(next) = measure::parse_one(&mut opts, args, index)? {
            index = next;
            continue;
        }
        match args[index].as_str() {
            "--appid" => {
                index += 1;
                hints.appid = Some(
                    args.get(index)
                        .ok_or_else(|| crate::invalid("--appid needs a value".to_string()))?
                        .parse()
                        .map_err(|_| crate::invalid("--appid expects a number".to_string()))?,
                );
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
    run_command(&command, &hints, &opts)
}

/// Wrapper mode: the arguments are Steam's `%command%`.
pub(crate) fn run_wrapper(
    argv: &[String],
    measure_opts: &measure::Options,
) -> io::Result<ExitCode> {
    run_command(argv, &Hints::default(), measure_opts)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(values: &[&str]) -> Vec<String> {
        values.iter().map(|value| value.to_string()).collect()
    }

    fn matched(arch: &str) -> Fingerprint {
        Fingerprint {
            appid: 1169040,
            profile: crate::profile_for(1169040),
            buildid: Some("27112537".to_string()),
            lwjgl_version: Some("3.4.1".to_string()),
            steamworks4j: Some("1.10.2-FAIR".to_string()),
            main_class_present: Some(true),
            main_jar: Some("Necesse.jar".to_string()),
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

    fn eden() -> Fingerprint {
        Fingerprint {
            appid: 2570210,
            profile: crate::profile_for(2570210),
            buildid: Some("26836948".to_string()),
            jre_arch: Some("x86_64".to_string()),
            jre_os: Some("Windows".to_string()),
            main_jar: Some("AlchemistPGjar".to_string()),
            main_class_present: Some(true),
            libgdx: true,
            libgdx_version: Some("1.12.1".to_string()),
            steamworks4j_bundled: true,
            ..Fingerprint::default()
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
        let opts = measure::Options::default();
        assert!(cmd_run(&args(&["--"]), &opts).is_err());
        assert!(cmd_run(&args(&["--steam-root"]), &opts).is_err());
        assert!(cmd_run(&args(&["java", "-jar", "x.jar"]), &opts).is_err());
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
            find_runtime(&root, "aarch64", None),
            Some(root.join("b/bin/java"))
        );
        assert_eq!(
            find_runtime(&root, "x86_64", None),
            Some(root.join("a/bin/java"))
        );
        assert_eq!(find_runtime(&root, "riscv64", None), None);
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn builds_packr_java_args() {
        let config = PackrConfig {
            class_path: vec!["SongsOfSyx.jar".to_string()],
            main_class: Some("init.MainLaunchLauncher".to_string()),
            vm_args: vec!["-Xmx1G".to_string()],
        };
        let args: Vec<String> = packr_args(&config, None)
            .into_iter()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect();
        assert_eq!(
            args,
            vec!["-Xmx1G", "-cp", "SongsOfSyx.jar", "init.MainLaunchLauncher"]
        );
    }

    #[test]
    fn native_plan_prepends_the_classpath_and_library_path() {
        let config = PackrConfig {
            class_path: vec!["spacehaven.jar".to_string()],
            main_class: Some("fi.bugbyte.spacehaven.steam.SpacehavenSteam".to_string()),
            vm_args: vec!["-Xmx4G".to_string()],
        };
        let plan = NativePlan {
            libs: Some(PathBuf::from("/tmp/gdx-arm64")),
            classpath: None,
        };
        let args: Vec<String> = packr_args(&config, Some(&plan))
            .into_iter()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect();
        assert_eq!(
            args,
            vec![
                "-Xmx4G",
                "-Djava.library.path=/tmp/gdx-arm64",
                "-Dorg.lwjgl.librarypath=/tmp/gdx-arm64",
                "-cp",
                "/tmp/gdx-arm64:spacehaven.jar",
                "fi.bugbyte.spacehaven.steam.SpacehavenSteam"
            ]
        );
    }

    #[test]
    fn libgdx_aliases_match_the_names_space_haven_asks_for() {
        assert_eq!(native_alias("libgdxarm64.so"), Some("libgdx64.so"));
        assert_eq!(
            native_alias("libgdx-freetypearm64.so"),
            Some("libgdx-freetype64.so")
        );
        assert_eq!(native_alias("libsteam_api.so"), Some("libsteam_api64.so"));
        assert_eq!(
            native_alias("libsteamworks4j.so"),
            Some("libsteamworks4j64.so")
        );
        assert_eq!(native_alias("libopenal.so"), None);
    }

    #[test]
    fn stages_lwjgl_arm64_natives_for_a_depot_with_x64_only_jars() {
        // A fake payload: only the arm64 ELF header matters to the stager.
        let source = env::temp_dir().join(format!("nativizer-lwjgl-src-{}", std::process::id()));
        let _ = fs::remove_dir_all(&source);
        fs::create_dir_all(&source).unwrap();
        let mut elf = vec![0u8; 20];
        elf[0..4].copy_from_slice(b"\x7fELF");
        elf[4] = 2;
        elf[18..20].copy_from_slice(&0xb7u16.to_le_bytes());
        fs::write(source.join("liblwjgl.so"), &elf).unwrap();
        fs::write(source.join("libglfw.so"), &elf).unwrap();
        // A non-ELF file is ignored by the stager.
        fs::write(source.join("README.md"), b"not a library").unwrap();

        let dest = env::temp_dir().join(format!("nativizer-lwjgl-dst-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dest);
        let staged = stage_native_bundle(&source, &dest, "aarch64").unwrap();
        assert_eq!(staged, vec!["libglfw.so", "liblwjgl.so"]);
        assert_eq!(crate::elf_arch(&dest.join("liblwjgl.so")), Some("aarch64"));
        let _ = fs::remove_dir_all(&source);
        let _ = fs::remove_dir_all(&dest);
    }

    #[test]
    fn stages_the_bundled_libgdx_arm64_payload_with_aliases() {
        let source = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("native-overrides/libgdx/1.12.1/linux-arm64");
        if !source.is_dir() {
            return;
        }
        let dest = env::temp_dir().join(format!("nativizer-gdx-stage-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dest);
        let staged = stage_native_bundle(&source, &dest, "aarch64").unwrap();
        assert!(staged.contains(&"libgdxarm64.so".to_string()));
        assert!(staged.contains(&"libgdx64.so".to_string()));
        assert!(staged.contains(&"libgdx-freetypearm64.so".to_string()));
        assert!(staged.contains(&"libgdx-freetype64.so".to_string()));
        assert_eq!(crate::elf_arch(&dest.join("libgdx64.so")), Some("aarch64"));
        let _ = fs::remove_dir_all(&dest);
    }

    #[test]
    fn unverified_profiles_do_not_swap_on_arm_by_default() {
        let generic = Fingerprint {
            appid: 999,
            profile: None,
            jre_arch: Some("x86_64".to_string()),
            main_jar: Some("Game.jar".to_string()),
            ..Fingerprint::default()
        };
        assert_eq!(
            choose_mode_opts("aarch64", false, true, true, Some(&generic), false),
            Mode::Fallback("unverified-profile")
        );
        assert_eq!(
            choose_mode_opts("aarch64", true, true, true, Some(&generic), false),
            Mode::Swap
        );
    }

    #[test]
    fn verified_packr_profile_swaps_on_arm() {
        let syx = Fingerprint {
            appid: 1279600,
            profile: crate::profile_for(1279600),
            buildid: Some("21240577".to_string()),
            jre_arch: Some("x86_64".to_string()),
            main_jar: Some("SongsOfSyx.jar".to_string()),
            main_class_present: Some(true),
            ..Fingerprint::default()
        };
        assert!(syx.matches_profile());
        assert_eq!(
            choose_mode_opts("aarch64", false, true, true, Some(&syx), false),
            Mode::Swap
        );
    }

    #[test]
    fn windows_native_jvm_swaps_without_force_on_both_arches() {
        let fingerprint = eden();
        assert_eq!(
            choose_mode("x86_64", false, true, true, Some(&fingerprint)),
            Mode::Swap
        );
        assert_eq!(
            choose_mode("aarch64", false, true, true, Some(&fingerprint)),
            Mode::Swap
        );
        let mut broken = eden();
        broken.buildid = Some("1".to_string());
        assert_eq!(
            choose_mode("aarch64", false, true, true, Some(&broken)),
            Mode::Fallback("version-mismatch")
        );
    }

    #[test]
    fn native_jvm_command_contains_runtime_locale_and_payload_paths() {
        let root = env::temp_dir().join(format!("nativizer-native-jvm-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(&root).unwrap();
        let plan = NativePlan {
            libs: Some(PathBuf::from("/tmp/payload/libs")),
            classpath: Some(PathBuf::from("/tmp/payload/patch")),
        };
        let java = PathBuf::from("/opt/java/bin/java");
        let mut report = Report::new();
        let prepared = prepare_native_jvm(&eden(), &java, Some(&plan), &root, &mut report).unwrap();
        let args: Vec<String> = prepared
            .args
            .iter()
            .map(|arg| arg.to_string_lossy().into_owned())
            .collect();
        assert!(args.contains(&"-Xmx8G".to_string()));
        assert!(args.iter().any(|arg| arg.starts_with("-Duser.language=")));
        assert!(args.iter().any(|arg| arg.starts_with("-Duser.country=")));
        assert!(args
            .iter()
            .any(|arg| arg == "-Djava.library.path=/tmp/payload/libs"));
        assert!(args
            .iter()
            .any(|arg| arg == "-Dorg.lwjgl.librarypath=/tmp/payload/libs"));
        let cp = args.iter().position(|arg| arg == "-cp").unwrap();
        assert_eq!(
            args[cp + 1],
            format!(
                "/tmp/payload/patch:/tmp/payload/libs:{}",
                root.join("AlchemistPGjar").display()
            )
        );
        assert_eq!(
            args.last().unwrap(),
            "com.badlogic.gdx.backends.lwjgl.DesktopLauncher"
        );
        assert_eq!(prepared.program, java.as_os_str());
        assert_eq!(prepared.cwd, root);
        let _ = fs::remove_dir_all(&root);
    }
}
