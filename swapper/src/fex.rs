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
//! * `env.txt` -- kernel, page size, FEX version, RootFS and Vulkan metadata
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
}

impl FexTest {
    pub(crate) fn parse(value: &str) -> Option<FexTest> {
        match value.trim().to_ascii_lowercase().as_str() {
            "none" | "off" | "logs" | "plain" => Some(FexTest::None),
            "jit" | "multiblock" | "o0" => Some(FexTest::Jit),
            "tso" | "memory" => Some(FexTest::Tso),
            "thunks" | "thunk" | "libs" => Some(FexTest::Thunks),
            _ => None,
        }
    }

    pub(crate) fn as_str(self) -> &'static str {
        match self {
            FexTest::None => "none",
            FexTest::Jit => "jit",
            FexTest::Tso => "tso",
            FexTest::Thunks => "thunks",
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
        let capture = Capture {
            appid,
            fex_log: dir.join("fex.log"),
            output_log: dir.join("game-output.log"),
            dir,
            test,
        };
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
        vec![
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
        ]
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
        text.push_str("\n\n== ~/.fex-emu/RootFS ==\n");
        text.push_str(&rootfs_listing().unwrap_or_else(|| "<no ~/.fex-emu/RootFS>".to_string()));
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
Attach these files to a FEX-Emu issue:
  fex.log  game-output.log  env.txt  run.log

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

fn read_trimmed(path: &str) -> Option<String> {
    fs::read_to_string(path)
        .ok()
        .map(|text| text.trim().to_string())
}

fn page_size() -> Option<i64> {
    let bytes = unsafe { sysconf(SC_PAGESIZE) };
    (bytes > 0).then_some(bytes)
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
}
