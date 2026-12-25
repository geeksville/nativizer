//! FEX-Emu debug capture (`--fex-debug`).
//!
//! When a developer suspects a bug in FEX-Emu itself (unrelated to nativizer),
//! we want one reproducible run that carries FEX's own log, the game's
//! stdout/stderr and the machine metadata a FEX maintainer will ask for.
//!
//! `--fex-debug` forces observation mode (the original x86 command stays on the
//! FEX path), sets `FEX_SILENTLOG=0`, an `FEX_OUTPUTLOG` file and `PROTON_LOG=1`
//! for that child only, and optionally applies one of the isolation overrides
//! from the FEX triage list (`jit`, `tso`, `thunks`). Artifacts live under
//! `~/.local/state/nativizer/fex/<appid>-<epoch>/`:
//!
//! * `fex.log` -- FEX's own output (`FEX_OUTPUTLOG`)
//! * `game-output.log` -- tee of the game's stdout+stderr
//! * `env.txt` -- kernel, page size, FEX emulation info, RootFS, the
//!   FEX/Proton/Steam environment and Vulkan metadata
//! * `proton.log` -- `PROTON_LOG=1`'s `~/steam-<appid>.log`, when it is new
//! * `fex-app-config.json` -- Armada's per-launch `FEX_APP_CONFIG`, when present
//! * `hs_err_pid*.log` -- JVM hard-crash files written during the run
//! * `run.log` -- nativizer's own facts for the launch
//! * `README.txt` -- the triage commands and what to attach to an issue
//!
//! Nothing here may fail a launch: the caller warns and continues when a
//! capture cannot be prepared.

use std::env;
use std::ffi::OsString;
use std::fs::{self, File, OpenOptions};
use std::io;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use crate::measure::Options;

/// `NATIVIZER_FEX_DIR` overrides the capture root (useful on a device, or when
/// the FEX process cannot write to the XDG state directory).
pub(crate) const ENV_FEX_DIR: &str = "NATIVIZER_FEX_DIR";

/// Armada OS's per-launch FEX config. The wow64/arm64ec FEX inside Proton only
/// reads this channel (not `FEX_*` env vars, not the on-disk `Config.json`).
pub(crate) const ENV_APP_CONFIG: &str = "FEX_APP_CONFIG";

/// `_SC_PAGESIZE`: 4K vs 16K/64K host pages matter to FEX's memory mapping.
const SC_PAGESIZE: i32 = 30;
/// Metadata probes (`vulkaninfo`) must never hold up a launch.
const PROBE_TIMEOUT: Duration = Duration::from_secs(3);

extern "C" {
    fn sysconf(name: i32) -> i64;
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub(crate) enum FexTest {
    /// Plain capture: FEX logs enabled, no isolation override.
    #[default]
    None,
    /// Disable multiblock/IR optimisations (JIT, block linking, regalloc).
    Jit,
    /// Force strict x86 TSO memory ordering (concurrency/race triage).
    Tso,
    /// Disable host-library thunks (GL/Vulkan/ALSA forwarding).
    Thunks,
    /// Use MTrack instead of mprotect for self-modifying-code detection.
    ///
    /// JVM-generated code is rewritten constantly (HotSpot patching, inline
    /// caches), and FEX's SMC invalidation is young code: this is the first
    /// thing to A/B when a JVM guest misbehaves.
    SmcMtrack,
    /// Disable SMC detection completely (no write-protection, no notification).
    ///
    /// The workaround test for the notification path: FEX cannot invalidate
    /// stale translations, but writes to code pages can no longer fail or race.
    SmcNone,
    /// Force the mprotect-based SMC detection (the FEX default).
    SmcMprotect,
    /// Disable the shared L2 translation cache (stale blocks across cores).
    NoL2,
    /// Disable the on-disk host code cache (stale translations across runs).
    NoDiskCache,
    /// Validate disk-cache entries before use.
    ValidateCaches,
}

impl FexTest {
    pub(crate) fn parse(value: &str) -> Option<FexTest> {
        match value.trim().to_ascii_lowercase().as_str() {
            "none" | "off" | "logs" | "plain" => Some(FexTest::None),
            "jit" | "multiblock" | "o0" => Some(FexTest::Jit),
            "tso" | "memory" => Some(FexTest::Tso),
            "thunks" | "thunk" | "libs" => Some(FexTest::Thunks),
            "mtrack" | "smc" | "smc-mtrack" => Some(FexTest::SmcMtrack),
            "nosmc" | "smc-none" | "smc-off" => Some(FexTest::SmcNone),
            "mprotect" | "smc-mprotect" => Some(FexTest::SmcMprotect),
            "nol2" | "no-l2" | "l2" => Some(FexTest::NoL2),
            "nodisk" | "no-disk" | "diskcache" => Some(FexTest::NoDiskCache),
            "validate" | "validate-caches" => Some(FexTest::ValidateCaches),
            _ => None,
        }
    }

    pub(crate) fn as_str(self) -> &'static str {
        match self {
            FexTest::None => "none",
            FexTest::Jit => "jit",
            FexTest::Tso => "tso",
            FexTest::Thunks => "thunks",
            FexTest::SmcMtrack => "mtrack",
            FexTest::SmcNone => "nosmc",
            FexTest::SmcMprotect => "mprotect",
            FexTest::NoL2 => "nol2",
            FexTest::NoDiskCache => "nodisk",
            FexTest::ValidateCaches => "validate",
        }
    }

    /// The isolation overrides from the FEX triage notes. The empty
    /// `FEX_THUNKCONFIG` is deliberate: it disables thunks.
    pub(crate) fn env_vars(self) -> &'static [(&'static str, &'static str)] {
        match self {
            FexTest::None => &[],
            FexTest::Jit => &[("FEX_MULTIBLOCK", "0"), ("FEX_O0", "1")],
            FexTest::Tso => &[
                ("FEX_TSOENABLED", "1"),
                ("FEX_VECTORTSOENABLED", "1"),
                ("FEX_MEMCPYSETTSOENABLED", "1"),
            ],
            FexTest::Thunks => &[("FEX_THUNKCONFIG", "")],
            FexTest::SmcMtrack => &[("FEX_SMCCHECKS", "mtrack")],
            FexTest::SmcNone => &[("FEX_SMCCHECKS", "none")],
            FexTest::SmcMprotect => &[("FEX_SMCCHECKS", "mprotect")],
            FexTest::NoL2 => &[("FEX_DISABLEL2CACHE", "1")],
            FexTest::NoDiskCache => &[("FEX_DISKCACHE", "0")],
            FexTest::ValidateCaches => &[
                ("FEX_ENABLECODECACHEVALIDATION", "1"),
                ("FEX_DISKCACHEVALIDATION", "1"),
            ],
        }
    }

    /// The same overrides as `Config.json`/`FEX_APP_CONFIG` keys.
    ///
    /// Proton's wow64/arm64ec FEX ignores `FEX_*` (Armada's wrapper documents
    /// `FEX_APP_CONFIG` as "the only knob every compat tool's FEX reads"), so
    /// the isolation tests have to be expressed as config keys too.
    pub(crate) fn config_keys(self) -> &'static [(&'static str, &'static str)] {
        match self {
            FexTest::None | FexTest::Thunks => &[],
            FexTest::Jit => &[("Multiblock", "0"), ("O0", "1")],
            FexTest::Tso => &[
                ("TSOEnabled", "1"),
                ("VectorTSOEnabled", "1"),
                ("MemcpySetTSOEnabled", "1"),
                ("HalfBarrierTSOEnabled", "1"),
            ],
            FexTest::SmcMtrack => &[("SMCChecks", "mtrack")],
            FexTest::SmcNone => &[("SMCChecks", "none")],
            FexTest::SmcMprotect => &[("SMCChecks", "mprotect")],
            FexTest::NoL2 => &[("DisableL2Cache", "1")],
            FexTest::NoDiskCache => &[("DiskCache", "0")],
            FexTest::ValidateCaches => &[
                ("EnableCodeCacheValidation", "1"),
                ("DiskCacheValidation", "1"),
            ],
        }
    }
}

#[derive(Debug)]
pub(crate) struct Capture {
    appid: u32,
    dir: PathBuf,
    fex_log: PathBuf,
    output_log: PathBuf,
    test: FexTest,
    /// Start time: only logs newer than this belong to this run.
    created: SystemTime,
    /// Armada's per-launch FEX config, when `FEX_APP_CONFIG` pointed at one.
    app_config: Option<AppConfig>,
}

/// A `FEX_APP_CONFIG` file this capture merged its settings into, plus the
/// bytes to put back when the run is over.
#[derive(Debug)]
struct AppConfig {
    path: PathBuf,
    original: Vec<u8>,
}

impl Capture {
    pub(crate) fn prepare(appid: u32, options: &Options) -> io::Result<Capture> {
        let base = match env::var_os(ENV_FEX_DIR) {
            Some(dir) if !dir.is_empty() => PathBuf::from(dir),
            _ => crate::xdg_path("XDG_STATE_HOME", ".local/state").join("fex"),
        };
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        Capture::prepare_in(&base, appid, options.fex_test, stamp)
    }

    /// Testable form of [`Capture::prepare`].
    fn prepare_in(base: &Path, appid: u32, test: FexTest, stamp: u64) -> io::Result<Capture> {
        let dir = base.join(format!("{appid}-{stamp}"));
        fs::create_dir_all(&dir)?;
        let mut capture = Capture {
            appid,
            fex_log: dir.join("fex.log"),
            output_log: dir.join("game-output.log"),
            dir,
            test,
            created: SystemTime::now(),
            app_config: None,
        };
        capture.app_config = capture.merge_app_config();
        // FEX opens FEX_OUTPUTLOG itself; the empty file keeps the bundle
        // complete when FEX never ran (e.g. an x86_64 host).
        File::create(&capture.fex_log)?;
        capture.write_metadata()?;
        capture.write_readme()?;
        capture.link_latest(base);
        Ok(capture)
    }

    pub(crate) fn dir(&self) -> &Path {
        &self.dir
    }

    pub(crate) fn fex_log(&self) -> &Path {
        &self.fex_log
    }

    pub(crate) fn output_log(&self) -> &Path {
        &self.output_log
    }

    /// Environment for the game child only. FEX reads these when it starts.
    pub(crate) fn env_vars(&self) -> Vec<(&'static str, OsString)> {
        let mut vars = vec![
            ("FEX_SILENTLOG", OsString::from("0")),
            ("FEX_OUTPUTLOG", self.fex_log.as_os_str().to_owned()),
            // Only Proton/Wine reads this; native launches ignore it. It writes
            // ~/steam-<appid>.log with the Windows-side exception/call stacks.
            ("PROTON_LOG", OsString::from("1")),
        ];
        for (key, value) in self.test.env_vars() {
            vars.push((*key, OsString::from(value)));
        }
        vars
    }

    /// The tee both stdout and stderr pumps append to.
    pub(crate) fn output_tee(&self) -> io::Result<File> {
        OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.output_log)
    }

    pub(crate) fn facts(&self) -> Vec<(String, String)> {
        let mut facts = vec![
            ("fex_debug".to_string(), "true".to_string()),
            ("fex_capture".to_string(), self.dir.display().to_string()),
            (
                "fex_output_log".to_string(),
                self.fex_log().display().to_string(),
            ),
            (
                "fex_game_log".to_string(),
                self.output_log.display().to_string(),
            ),
            ("fex_test".to_string(), self.test.as_str().to_string()),
        ];
        if let Some(app_config) = &self.app_config {
            facts.push((
                "fex_app_config".to_string(),
                app_config.path.display().to_string(),
            ));
            facts.push(("fex_app_config_patched".to_string(), self.config_key_list()));
        }
        facts
    }

    /// Collects the side logs a run leaves behind, once the child has exited.
    ///
    /// Proton writes `~/steam-<appid>.log` because `env_vars()` sets
    /// `PROTON_LOG=1`; a hard JVM crash leaves `hs_err_pid*.log` in the game's
    /// cwd; Armada's wrapper writes its `FEX_APP_CONFIG` under
    /// `~/.cache/armada-fex`. Only files newer than this capture are taken, so
    /// a stale log from an earlier run can never masquerade as this one's.
    pub(crate) fn finish(&self) -> Vec<(String, String)> {
        let home = env::var_os("HOME").map(PathBuf::from);
        let cwd = env::current_dir().unwrap_or_default();
        self.finish_into(home.as_deref(), &cwd)
    }

    /// Testable form of [`Capture::finish`].
    fn finish_into(&self, home: Option<&Path>, cwd: &Path) -> Vec<(String, String)> {
        let mut facts = Vec::new();
        if let Some(home) = home {
            let proton = home.join(format!("steam-{}.log", self.appid));
            if let Some(dest) = self.copy_if_new(&proton, "proton.log") {
                facts.push(("fex_proton_log".to_string(), dest.display().to_string()));
            }
            match &self.app_config {
                Some(app_config) => {
                    // This run's config carries our keys: keep it in the bundle
                    // and hand the launcher its own copy back.
                    if let Ok(bytes) = fs::read(&app_config.path) {
                        let dest = self.dir.join("fex-app-config.json");
                        if fs::write(&dest, bytes).is_ok() {
                            facts.push(("fex_app_config".to_string(), dest.display().to_string()));
                        }
                    }
                    let _ = fs::write(&app_config.path, &app_config.original);
                }
                None => {
                    let cache = home.join(".cache").join("armada-fex");
                    let prefix = format!("{}.", self.appid);
                    if let Some(src) = self.newest_matching(&cache, |name| {
                        name.starts_with(&prefix) && name.ends_with(".json")
                    }) {
                        if let Some(dest) = self.copy_if_new(&src, "fex-app-config.json") {
                            facts.push(("fex_app_config".to_string(), dest.display().to_string()));
                        }
                    }
                }
            }
        }
        let mut crashed = Vec::new();
        if let Ok(entries) = fs::read_dir(cwd) {
            let mut names: Vec<String> = entries
                .filter_map(Result::ok)
                .map(|entry| entry.file_name().to_string_lossy().into_owned())
                .filter(|name| name.starts_with("hs_err_pid") && name.ends_with(".log"))
                .collect();
            names.sort();
            for name in names {
                if let Some(dest) = self.copy_if_new(&cwd.join(&name), &name) {
                    crashed.push(dest.display().to_string());
                }
            }
        }
        if !crashed.is_empty() {
            facts.push(("fex_hs_err".to_string(), crashed.join(",")));
        }
        if let Ok(meta) = fs::metadata(&self.fex_log) {
            facts.push(("fex_log_bytes".to_string(), meta.len().to_string()));
            if meta.len() == 0 {
                facts.push((
                    "fex_log_note".to_string(),
                    "empty: this FEX build did not honour OutputLog (see README.txt)".to_string(),
                ));
            }
        }
        facts
    }

    /// Copies `src` into the capture directory when it is newer than the
    /// capture (and not empty), returning the destination.
    fn copy_if_new(&self, src: &Path, name: &str) -> Option<PathBuf> {
        let meta = fs::metadata(src).ok()?;
        if meta.modified().ok()? < self.created || meta.len() == 0 {
            return None;
        }
        let dest = self.dir.join(name);
        fs::copy(src, &dest).ok()?;
        Some(dest)
    }

    /// Newest file in `dir` whose name matches and that is newer than the
    /// capture.
    fn newest_matching(&self, dir: &Path, matches: impl Fn(&str) -> bool) -> Option<PathBuf> {
        fs::read_dir(dir)
            .ok()?
            .filter_map(Result::ok)
            .map(|entry| entry.path())
            .filter(|path| {
                path.file_name()
                    .and_then(|name| name.to_str())
                    .map(&matches)
                    .unwrap_or(false)
            })
            .filter(|path| {
                fs::metadata(path)
                    .and_then(|meta| meta.modified())
                    .map(|modified| modified >= self.created)
                    .unwrap_or(false)
            })
            .max_by_key(|path| fs::metadata(path).and_then(|meta| meta.modified()).ok())
    }

    /// Merges the capture's settings into Armada's `FEX_APP_CONFIG`.
    ///
    /// Proton 11 ARM64 runs x86-64 code with the wow64/arm64ec FEX *inside*
    /// Wine. That FEX reads neither `FEX_*` environment variables nor the
    /// on-disk `share/fex-emu/Config.json`; Armada's wrapper documents
    /// `FEX_APP_CONFIG` as "the only knob every compat tool's FEX reads". So
    /// when the launcher handed us one, the log path and the isolation keys go
    /// into it, and the original bytes are kept for `finish()`.
    fn merge_app_config(&self) -> Option<AppConfig> {
        let path = PathBuf::from(env::var_os(ENV_APP_CONFIG)?);
        let original = fs::read(&path).ok()?;
        let text = String::from_utf8(original.clone()).ok()?;
        let merged = merge_config_text(&text, &self.config_values())?;
        fs::write(&path, merged).ok()?;
        Some(AppConfig { path, original })
    }

    /// Keys this capture asks FEX for, in config-file form.
    fn config_values(&self) -> Vec<(&'static str, String)> {
        let mut keys = vec![
            ("SilentLog", "0".to_string()),
            ("OutputLog", self.fex_log.display().to_string()),
        ];
        for (key, value) in self.test.config_keys() {
            keys.push((key, (*value).to_string()));
        }
        keys
    }

    fn config_key_list(&self) -> String {
        self.config_values()
            .into_iter()
            .map(|(key, _)| key)
            .collect::<Vec<_>>()
            .join(",")
    }

    fn write_metadata(&self) -> io::Result<()> {
        let mut text = String::new();
        text.push_str("nativizer FEX debug capture\n");
        text.push_str(&format!("nativizer={}\n", env!("CARGO_PKG_VERSION")));
        text.push_str(&format!("appid={}\n", self.appid));
        text.push_str(&format!("host_arch={}\n", env::consts::ARCH));
        text.push_str(&format!("os={}\n", env::consts::OS));
        text.push_str(&format!(
            "kernel={}\n",
            read_trimmed("/proc/sys/kernel/osrelease").unwrap_or_else(|| "<unknown>".to_string())
        ));
        text.push_str(&format!(
            "page_size={}\n",
            page_size()
                .map(|bytes| bytes.to_string())
                .unwrap_or_else(|| "<unknown>".to_string())
        ));
        text.push_str(&format!("fex_test={}\n", self.test.as_str()));
        text.push_str(&format!("fex_output_log={}\n", self.fex_log.display()));
        text.push_str(&format!("game_output_log={}\n", self.output_log.display()));

        text.push_str("\n== uname -rm ==\n");
        text.push_str(
            &command_text("uname", &["-rm"], PROBE_TIMEOUT)
                .unwrap_or_else(|| "<uname not available>".to_string()),
        );
        text.push_str("\n\n== FEXGetConfig --version ==\n");
        text.push_str(
            &command_text("FEXGetConfig", &["--version"], PROBE_TIMEOUT)
                .unwrap_or_else(|| "<FEXGetConfig not found on PATH>".to_string()),
        );
        // --all-emu-info carries what a FEX maintainer asks for first: the
        // version, how TSO is emulated and the fault granularity.
        text.push_str("\n\n== FEXGetConfig --all-emu-info ==\n");
        text.push_str(
            &command_text("FEXGetConfig", &["--all-emu-info"], PROBE_TIMEOUT)
                .unwrap_or_else(|| "<FEXGetConfig not found on PATH>".to_string()),
        );
        text.push_str("\n\n== cwd ==\n");
        text.push_str(
            &env::current_dir()
                .map(|dir| dir.display().to_string())
                .unwrap_or_else(|_| "<unknown>".to_string()),
        );
        // Deliberately a curated list: the raw environment holds the Steam
        // persona and account id, which must not end up in a bug report.
        text.push_str("\n\n== FEX / Proton / Steam environment ==\n");
        text.push_str(&environment_listing());
        text.push_str("\n\n== ~/.fex-emu/RootFS ==\n");
        text.push_str(&rootfs_listing().unwrap_or_else(|| "<no ~/.fex-emu/RootFS>".to_string()));
        // Proton's FEX is a library inside a compat tool, so FEXGetConfig above
        // describes the *system* FEX: identify the build that actually ran.
        text.push_str("\n\n== Steam compat tool ==\n");
        text.push_str(&compat_info());
        text.push_str("\n\n== vulkaninfo --summary ==\n");
        text.push_str(
            &command_text("vulkaninfo", &["--summary"], PROBE_TIMEOUT)
                .unwrap_or_else(|| "<vulkaninfo not found on PATH>".to_string()),
        );
        text.push('\n');

        fs::write(self.dir.join("env.txt"), text)
    }

    fn write_readme(&self) -> io::Result<()> {
        let text = format!(
            "FEX-Emu debug capture
=====================
appid:     {appid}
directory: {dir}
test:      {test}

This launch forced observation mode, so the original command stayed on the
FEX path (no runtime swap). FEX runs with:
  FEX_SILENTLOG=0
  FEX_OUTPUTLOG={fex_log}
  PROTON_LOG=1   (Proton/Wine only; writes ~/steam-{appid}.log)
{test_env}
Proton note (ARM64 SteamOS / Armada OS): the wow64/arm64ec FEX that runs x86
games reads neither FEX_* environment variables nor share/fex-emu/Config.json.
When the launcher sets FEX_APP_CONFIG (Armada's per-launch file), nativizer
merges SilentLog/OutputLog and the isolation keys into it and restores the
launcher's copy afterwards (see fex-app-config.json here). An empty fex.log
means this FEX build did not honour OutputLog at all; proton.log then still
carries FEX's startup lines.
Attach these files to a FEX-Emu issue:
  fex.log  game-output.log  env.txt  run.log
Collected automatically when the run leaves them behind:
  proton.log            the ~/steam-{appid}.log PROTON_LOG=1 wrote
  fex-app-config.json   Armada's per-launch FEX_APP_CONFIG (if any)
  hs_err_pid*.log       JVM hard-crash files from the game cwd
Before publishing, redact personal data (Steam persona, account id, real name):
  tools/redact-fex-capture.py {dir} <redacted-dir>

Isolation tests (rerun the same game through the same launch route):
  nativizer --fex-debug=jit    %command%   # JIT / block linking / regalloc
  nativizer --fex-debug=tso    %command%   # strict x86 TSO memory ordering
  nativizer --fex-debug=thunks %command%   # host-library thunks (GL/Vulkan/ALSA)
If one of them makes the bug disappear, it localises the FEX subsystem.

For Proton/Windows titles also attach ~/steam-{appid}.log. Avoid enabling FEX
logging globally before Steam itself starts: it can destabilise steamwebhelper.

Keep these logs out of public commits/issues until checked for account IDs and
paths (.clinerules/privacy-rules.md).
",
            appid = self.appid,
            dir = self.dir.display(),
            test = self.test.as_str(),
            fex_log = self.fex_log.display(),
            test_env = triage_lines(self.test),
        );
        fs::write(self.dir.join("README.txt"), text)
    }

    /// `fex/last -> <newest capture>`, best effort, for "where did that go?".
    fn link_latest(&self, base: &Path) {
        let link = base.join("last");
        let _ = fs::remove_file(&link);
        let _ = std::os::unix::fs::symlink(&self.dir, &link);
    }
}

fn triage_lines(test: FexTest) -> String {
    if test == FexTest::None {
        return String::new();
    }
    let mut text = String::from("  (isolation override)\n");
    for (key, value) in test.env_vars() {
        text.push_str(&format!("  {key}={value}\n"));
    }
    text
}

/// Environment keys that are safe to publish in a bug report.
///
/// Deliberately an allowlist: the raw environment also carries `SteamUser` /
/// `SteamAppUser` (the Steam persona, personal data) and the session's command
/// line. Everything here is emulation/launch plumbing.
const ENV_KEYS: [&str; 22] = [
    "DISPLAY",
    "DXVK_HUD",
    "GAMESCOPE_WAYLAND_DISPLAY",
    "LANG",
    "LC_ALL",
    "LD_LIBRARY_PATH",
    "LD_PRELOAD",
    "MANGOHUD",
    "MANGOHUD_CONFIG",
    "PROTON_LOG",
    "PROTON_LOG_DIR",
    "SDL_VIDEODRIVER",
    "SteamAppId",
    "SteamClientLaunch",
    "SteamGameId",
    "SteamOS",
    "SteamOverlayGameId",
    "WINEDEBUG",
    "WINE_CPU_TOPOLOGY",
    "XDG_RUNTIME_DIR",
    "WAYLAND_DISPLAY",
    "DXVK_LOG_LEVEL",
];

/// Prefixes whose every key is emulation plumbing (never identity).
const ENV_PREFIXES: [&str; 4] = ["FEX_", "PROTON_", "STEAM_COMPAT_", "TU_"];

fn environment_listing() -> String {
    let mut lines: Vec<String> = env::vars_os()
        .filter(|(key, _)| key.to_str().map(env_allowed).unwrap_or(false))
        .map(|(key, value)| format!("{}={}", key.to_string_lossy(), value.to_string_lossy()))
        .collect();
    lines.sort();
    if lines.is_empty() {
        "<none>".to_string()
    } else {
        lines.join("\n")
    }
}

/// Whether an environment key may appear in the published `env.txt`.
fn env_allowed(key: &str) -> bool {
    ENV_KEYS.contains(&key) || ENV_PREFIXES.iter().any(|prefix| key.starts_with(prefix))
}

/// Inserts or replaces `keys` in the `"Config"` object of a FEX config
/// document.
///
/// A hand-rolled edit keeps the crate dependency-free; the input is always a
/// machine-written file (Armada's `FEX_APP_CONFIG`). Existing keys are
/// *replaced* so the document never carries duplicate keys (a JSON parser may
/// resolve those either way, and FEX's own tooling should see one value).
/// Returns `None` when the document has no `"Config"` object.
fn merge_config_text(text: &str, keys: &[(&str, String)]) -> Option<String> {
    if keys.is_empty() {
        return Some(text.to_string());
    }
    let config_at = text.find("\"Config\"")?;
    let open = config_at + text[config_at..].find('{')?;
    let close = matching_brace(text, open)?;
    let mut body = text[open + 1..close].to_string();
    let mut missing: Vec<(&str, &str)> = Vec::new();
    for (key, value) in keys {
        if !replace_config_value(&mut body, key, value)? {
            missing.push((key, value));
        }
    }
    if !missing.is_empty() {
        let trimmed = body.trim_end().to_string();
        let mut additions = String::new();
        if !trimmed.is_empty() && !trimmed.ends_with(',') {
            additions.push(',');
        }
        for (index, (key, value)) in missing.iter().enumerate() {
            if index > 0 {
                additions.push(',');
            }
            additions.push_str(&format!("\n    \"{key}\": \"{}\"", json_escape(value)));
        }
        body = format!("{trimmed}{additions}\n  ");
    }
    let mut merged = String::with_capacity(text.len() + 64);
    merged.push_str(&text[..=open]);
    merged.push_str(&body);
    merged.push_str(&text[close..]);
    Some(merged)
}

/// Replaces the string value of `key` inside a JSON object body.
///
/// `Some(true)` replaced, `Some(false)` key absent, `None` malformed.
fn replace_config_value(body: &mut String, key: &str, value: &str) -> Option<bool> {
    let needle = format!("\"{key}\"");
    let Some(at) = body.find(&needle) else {
        return Some(false);
    };
    let after = at + needle.len();
    let colon = after + body.get(after..)?.find(':')?;
    let quote = colon + body.get(colon..)?.find('"')?;
    let end = quote + 1 + body.get(quote + 1..)?.find('"')?;
    body.replace_range(quote + 1..end, &json_escape(value));
    Some(true)
}

/// Index of the `}` that closes the `{` at `open`.
fn matching_brace(text: &str, open: usize) -> Option<usize> {
    let mut depth = 0usize;
    for (offset, byte) in text.as_bytes().iter().enumerate().skip(open) {
        match byte {
            b'{' => depth += 1,
            b'}' => {
                depth = depth.checked_sub(1)?;
                if depth == 0 {
                    return Some(offset);
                }
            }
            _ => {}
        }
    }
    None
}

fn json_escape(value: &str) -> String {
    let mut out = String::with_capacity(value.len());
    for ch in value.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            other => out.push(other),
        }
    }
    out
}

fn read_trimmed(path: &str) -> Option<String> {
    fs::read_to_string(path)
        .ok()
        .map(|text| text.trim().to_string())
}

fn page_size() -> Option<i64> {
    let bytes = unsafe { sysconf(SC_PAGESIZE) };
    (bytes > 0).then_some(bytes)
}

/// Which compat tool ran this launch, its version, and the hashes of its FEX
/// libraries.
///
/// On ARM64 SteamOS the x86 emulator is not `/usr/bin/FEX` but
/// `libarm64ecfex.dll`/`libwow64fex.dll` inside the Proton build, so the
/// version a FEX maintainer needs does not appear in `FEXGetConfig`.
fn compat_info() -> String {
    let mut text = String::new();
    if let Some(data) = env::var_os("STEAM_COMPAT_DATA_PATH") {
        let path = PathBuf::from(data).join("config_info");
        match fs::read_to_string(&path) {
            Ok(contents) => text.push_str(&format!(
                "-- {} --\n{}\n",
                path.display(),
                contents.trim_end()
            )),
            Err(err) => text.push_str(&format!("{}: {err}\n", path.display())),
        }
    }
    let Some(home) = env::var_os("HOME") else {
        return text;
    };
    let tools = PathBuf::from(home).join(".local/share/Steam/compatibilitytools.d");
    let Ok(entries) = fs::read_dir(&tools) else {
        return text;
    };
    let mut dirs: Vec<PathBuf> = entries
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .filter(|path| path.is_dir())
        .collect();
    dirs.sort();
    for dir in dirs {
        let name = dir
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_default();
        let version = fs::read_to_string(dir.join("version"))
            .map(|text| text.trim().to_string())
            .unwrap_or_else(|_| "<no version file>".to_string());
        text.push_str(&format!("{name}: {version}\n"));
        for library in ["libarm64ecfex.dll", "libwow64fex.dll"] {
            let path = dir.join("files/lib/wine/aarch64-windows").join(library);
            if !path.is_file() {
                continue;
            }
            let arg = path.display().to_string();
            let digest = command_text("sha256sum", &[arg.as_str()], PROBE_TIMEOUT)
                .and_then(|out| out.split_whitespace().next().map(str::to_string))
                .unwrap_or_else(|| "<sha256sum unavailable>".to_string());
            text.push_str(&format!("  {library}: {digest}\n"));
        }
    }
    text
}

fn rootfs_listing() -> Option<String> {
    let home = env::var_os("HOME")?;
    let dir = PathBuf::from(home).join(".fex-emu/RootFS");
    let mut names: Vec<String> = fs::read_dir(dir)
        .ok()?
        .filter_map(Result::ok)
        .map(|entry| entry.file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    if names.is_empty() {
        return None;
    }
    Some(names.join("\n"))
}

/// Runs a metadata probe with a hard time bound and merges stdout+stderr.
fn command_text(program: &str, args: &[&str], timeout: Duration) -> Option<String> {
    let mut child = Command::new(program)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .ok()?;
    let deadline = Instant::now() + timeout;
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) if Instant::now() < deadline => thread::sleep(Duration::from_millis(50)),
            Ok(None) => {
                let _ = child.kill();
                let _ = child.wait();
                return Some(format!("<timed out after {} s>", timeout.as_secs()));
            }
            Err(_) => return None,
        }
    }
    let output = child.wait_with_output().ok()?;
    let mut text = String::from_utf8_lossy(&output.stdout).into_owned();
    let stderr = String::from_utf8_lossy(&output.stderr);
    if !stderr.trim().is_empty() {
        if !text.is_empty() && !text.ends_with('\n') {
            text.push('\n');
        }
        text.push_str(&stderr);
    }
    let text = text.trim();
    if text.is_empty() {
        return Some(format!("<no output, exit {:?}>", output.status.code()));
    }
    Some(text.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_the_triage_names() {
        assert_eq!(FexTest::parse("jit"), Some(FexTest::Jit));
        assert_eq!(FexTest::parse("TSO"), Some(FexTest::Tso));
        assert_eq!(FexTest::parse("thunks"), Some(FexTest::Thunks));
        assert_eq!(FexTest::parse("none"), Some(FexTest::None));
        assert_eq!(FexTest::parse("nope"), None);
        assert_eq!(FexTest::Jit.as_str(), "jit");
        // JVM/SMC triage (Proton/arm64ec): see armada-tools docs/plans/eden-fex-crash.md.
        assert_eq!(FexTest::parse("mtrack"), Some(FexTest::SmcMtrack));
        assert_eq!(FexTest::parse("smc"), Some(FexTest::SmcMtrack));
        assert_eq!(FexTest::parse("mprotect"), Some(FexTest::SmcMprotect));
        assert_eq!(FexTest::parse("nosmc"), Some(FexTest::SmcNone));
        assert_eq!(FexTest::parse("smc-off"), Some(FexTest::SmcNone));
        assert_eq!(FexTest::parse("nol2"), Some(FexTest::NoL2));
        assert_eq!(FexTest::parse("nodisk"), Some(FexTest::NoDiskCache));
        assert_eq!(FexTest::parse("validate"), Some(FexTest::ValidateCaches));
        assert_eq!(FexTest::SmcMtrack.as_str(), "mtrack");
    }

    #[test]
    fn triage_overrides_match_the_fex_recipe() {
        let jit = FexTest::Jit.env_vars();
        assert!(jit.contains(&("FEX_MULTIBLOCK", "0")));
        assert!(jit.contains(&("FEX_O0", "1")));
        let tso = FexTest::Tso.env_vars();
        assert!(tso.contains(&("FEX_TSOENABLED", "1")));
        assert!(tso.contains(&("FEX_VECTORTSOENABLED", "1")));
        assert!(tso.contains(&("FEX_MEMCPYSETTSOENABLED", "1")));
        assert_eq!(FexTest::Thunks.env_vars(), &[("FEX_THUNKCONFIG", "")]);
        assert!(FexTest::None.env_vars().is_empty());
    }

    #[test]
    fn prepares_a_capture_directory_with_metadata_and_readme() {
        let base = env::temp_dir().join(format!("nativizer-fex-{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let capture = Capture::prepare_in(&base, 1169040, FexTest::Jit, 42).unwrap();
        assert_eq!(capture.dir(), base.join("1169040-42"));

        let env_text = fs::read_to_string(capture.dir().join("env.txt")).unwrap();
        assert!(env_text.contains("appid=1169040"));
        assert!(env_text.contains("fex_test=jit"));
        assert!(env_text.contains("page_size="));
        assert!(env_text.contains("== uname -rm =="));
        assert!(env_text.contains(&capture.fex_log().display().to_string()));

        let readme = fs::read_to_string(capture.dir().join("README.txt")).unwrap();
        assert!(readme.contains("--fex-debug=jit"));
        assert!(readme.contains("FEX_MULTIBLOCK=0"));

        // The environment targets this run only.
        let vars = capture.env_vars();
        assert!(vars
            .iter()
            .any(|(key, value)| *key == "FEX_SILENTLOG" && value == "0"));
        assert!(vars.iter().any(|(key, value)| {
            *key == "FEX_OUTPUTLOG" && value.to_string_lossy().ends_with("fex.log")
        }));
        assert!(vars.iter().any(|(key, _)| *key == "FEX_MULTIBLOCK"));
        assert!(vars
            .iter()
            .any(|(key, value)| *key == "PROTON_LOG" && value == "1"));

        // The latest-capture symlink makes the directory discoverable.
        assert!(base.join("last").is_symlink());
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn finish_collects_only_logs_from_this_run() {
        let base = env::temp_dir().join(format!("nativizer-fex-finish-{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let home = base.join("home");
        let cwd = base.join("game");
        fs::create_dir_all(home.join(".cache/armada-fex")).unwrap();
        fs::create_dir_all(&cwd).unwrap();
        let capture = Capture::prepare_in(&base.join("fex"), 2570210, FexTest::None, 7).unwrap();

        // A previous run's Proton log and JVM crash file: older than the capture.
        let stale = SystemTime::now() - Duration::from_secs(600);
        for path in [home.join("steam-2570210.log"), cwd.join("hs_err_pid1.log")] {
            fs::write(&path, "stale").unwrap();
            OpenOptions::new()
                .write(true)
                .open(&path)
                .unwrap()
                .set_modified(stale)
                .unwrap();
        }
        // This run's files.
        fs::write(home.join("steam-2570210.log"), "this run").unwrap();
        fs::write(home.join(".cache/armada-fex/2570210.4242.json"), "{}").unwrap();
        fs::write(cwd.join("hs_err_pid2.log"), "boom").unwrap();

        let facts = capture.finish_into(Some(&home), &cwd);
        assert!(facts
            .iter()
            .any(|(key, value)| key == "fex_proton_log" && value.ends_with("proton.log")));
        assert!(facts
            .iter()
            .any(|(key, value)| key == "fex_app_config" && value.ends_with("fex-app-config.json")));
        assert!(facts.iter().any(|(key, value)| {
            key == "fex_hs_err"
                && value.contains("hs_err_pid2.log")
                && !value.contains("hs_err_pid1")
        }));
        assert_eq!(
            fs::read_to_string(capture.dir().join("proton.log")).unwrap(),
            "this run"
        );
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn environment_allowlist_keeps_identity_out() {
        assert!(env_allowed("FEX_TSOENABLED"));
        assert!(env_allowed("FEX_OUTPUTLOG"));
        assert!(env_allowed("STEAM_COMPAT_DATA_PATH"));
        assert!(env_allowed("PROTON_LOG"));
        assert!(env_allowed("SteamAppId"));
        // The Steam persona and account identity must never be published.
        assert!(!env_allowed("SteamUser"));
        assert!(!env_allowed("SteamAppUser"));
        assert!(!env_allowed("HOME"));
    }

    #[test]
    fn merges_capture_keys_into_an_armada_app_config() {
        let text = "{\n  \"Config\": {\n    \"TSOEnabled\": \"1\"\n  },\n  \"ThunksDB\": {\n    \"GL\": 1\n  }\n}\n";
        let keys = vec![
            ("SilentLog", "0".to_string()),
            ("OutputLog", "/tmp/a b.log".to_string()),
        ];
        let merged = merge_config_text(text, &keys).unwrap();
        assert!(merged.contains("\"SilentLog\": \"0\""));
        assert!(merged.contains("\"OutputLog\": \"/tmp/a b.log\""));
        assert!(merged.contains("\"TSOEnabled\": \"1\""));
        assert!(merged.trim_end().ends_with('}'));
        assert!(merged.contains("\"ThunksDB\""));
    }

    #[test]
    fn existing_keys_are_replaced_not_duplicated() {
        let text =
            "{\n  \"Config\": {\n    \"Multiblock\": \"1\",\n    \"TSOEnabled\": \"0\"\n  }\n}\n";
        let merged = merge_config_text(
            text,
            &[("Multiblock", "0".to_string()), ("O0", "1".to_string())],
        )
        .unwrap();
        assert_eq!(merged.matches("\"Multiblock\"").count(), 1);
        assert!(merged.contains("\"Multiblock\": \"0\""));
        assert!(merged.contains("\"TSOEnabled\": \"0\""));
        assert!(merged.contains("\"O0\": \"1\""));
        assert_eq!(merged.matches('{').count(), merged.matches('}').count());
    }

    #[test]
    fn merging_into_an_empty_config_object_stays_valid_json() {
        let merged = merge_config_text("{\"Config\": {}}", &[("SilentLog", "0".into())]).unwrap();
        assert!(merged.contains("\"SilentLog\": \"0\""));
        assert!(!merged.contains(",}"));
        // No Config object at all: refuse rather than corrupt the file.
        assert!(merge_config_text("{\"Other\": 1}", &[("SilentLog", "0".into())]).is_none());
    }

    #[test]
    fn isolation_overrides_have_config_forms() {
        assert!(FexTest::Jit.config_keys().contains(&("Multiblock", "0")));
        assert!(FexTest::Tso
            .config_keys()
            .contains(&("VectorTSOEnabled", "1")));
        assert!(FexTest::None.config_keys().is_empty());
        assert!(FexTest::Thunks.config_keys().is_empty());
        assert!(FexTest::SmcMtrack
            .config_keys()
            .contains(&("SMCChecks", "mtrack")));
        assert!(FexTest::SmcNone
            .config_keys()
            .contains(&("SMCChecks", "none")));
        assert!(FexTest::NoL2
            .config_keys()
            .contains(&("DisableL2Cache", "1")));
        assert!(FexTest::NoDiskCache
            .config_keys()
            .contains(&("DiskCache", "0")));
        assert!(FexTest::ValidateCaches
            .config_keys()
            .contains(&("DiskCacheValidation", "1")));
    }
}
