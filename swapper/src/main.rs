//! nativizer -- non-destructive runtime swapper for bytecode Steam games.
//!
//! This is the Phase 3 skeleton: argument handling, the pinned fingerprint
//! constants, and a dependency-free Steam-install fingerprinter. The runtime
//! resolver, save bridge and watchdog land next; see doc/plans/build-and-test.md.
//!
//! Deliberately std-only: the launcher has a <15 ms startup budget and must be
//! trivially cross-compilable for aarch64.

mod launch;
mod measure;

use std::env;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

/// Necesse (Steam AppID).
const APPID: u32 = 1169040;

/// Pins from doc/plans/target-spec-necesse.md. A mismatch means "fall back",
/// never "try anyway".
const EXPECTED_BUILDID: &str = "27112537";
const EXPECTED_LWJGL: &str = "3.4.1";
const EXPECTED_STEAMWORKS4J: &str = "1.10.2-FAIR";
const MAIN_CLASS: &str = "StartSteamClient.class";

#[derive(Debug, Clone, PartialEq)]
struct JarInfo {
    name: String,
    version: Option<String>,
    classifier: Option<String>,
}

#[derive(Debug, Default)]
struct Fingerprint {
    appid: u32,
    buildid: Option<String>,
    installdir: Option<String>,
    game_dir: Option<PathBuf>,
    jre_version: Option<String>,
    jre_arch: Option<String>,
    lwjgl_version: Option<String>,
    steamworks4j: Option<String>,
    main_class_present: Option<bool>,
    jars: Vec<JarInfo>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Depot {
    LinuxX86_64,
    LinuxAarch64,
    WindowsOrUnknown,
}

impl Depot {
    fn as_str(self) -> &'static str {
        match self {
            Depot::LinuxX86_64 => "linux-x86_64",
            Depot::LinuxAarch64 => "linux-aarch64",
            Depot::WindowsOrUnknown => "windows-or-unknown",
        }
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().skip(1).collect();
    let (measure_opts, rest) = match measure::parse_leading(&args) {
        Ok(parsed) => parsed,
        Err(err) => {
            eprintln!("nativizer: {err}");
            return ExitCode::from(2);
        }
    };
    match rest.first().map(String::as_str) {
        Some("version") | Some("--version") | Some("-V") => {
            println!("nativizer {}", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        Some("env") => {
            print_env();
            ExitCode::SUCCESS
        }
        Some("fingerprint") => finish(cmd_fingerprint(&rest[1..]).map(|()| ExitCode::SUCCESS)),
        Some("run") => finish(launch::cmd_run(&rest[1..], &measure_opts)),
        Some("report") => finish(measure::cmd_report(&rest[1..])),
        None | Some("help") | Some("-h") | Some("--help") => {
            usage();
            ExitCode::SUCCESS
        }
        Some(other) if other.starts_with('-') => {
            eprintln!("nativizer: unknown option: {other}");
            usage();
            ExitCode::from(2)
        }
        // Wrapper mode: the arguments are Steam's `%command%`.
        Some(_) => finish(launch::run_wrapper(&rest, &measure_opts)),
    }
}

fn finish(result: io::Result<ExitCode>) -> ExitCode {
    match result {
        Ok(code) => code,
        Err(err) => {
            eprintln!("nativizer: {err}");
            ExitCode::from(1)
        }
    }
}

fn usage() {
    println!(
        "nativizer {} -- ARM64 runtime swapper for bytecode Steam games",
        env!("CARGO_PKG_VERSION")
    );
    println!();
    println!("usage: nativizer <command> [options]");
    println!();
    println!("commands:");
    println!("  fingerprint [--steam-root DIR | --game-dir DIR]");
    println!("                inspect a Necesse install and print pinned facts");
    println!("  run [measurement flags] -- <command> [args...]");
    println!("                launch a command through the runtime swapper");
    println!("  report [--json] [--report DIR]");
    println!("                print the last measurement report");
    println!("  env         print resolved XDG paths and build facts");
    println!("  version     print the version");
    println!("  help        this text");
    println!();
    println!("wrapper mode (Steam launch option `nativizer %command%`):");
    println!("  nativizer [measurement flags] <command> [args...]");
    println!("    x86_64 host: fingerprint, measure, and run the command untouched");
    println!("    aarch64 host: swap in the ARM64 runtime, fall back on failure");
    println!();
    println!("measurement flags:");
    println!("  --measure / --no-measure    force / disable measurement (default: on)");
    println!("  --json                      JSON report on stdout (child stdout -> stderr)");
    println!("  --observe                   force observation mode (FEX baseline A/B)");
    println!("  --ignore-start SECS         warm-up to exclude (default 10)");
    println!("  --interval SECS             sample period (default 1)");
    println!("  --fps MODE                  auto|mangohud|marker|off (default auto)");
    println!("  --fps-marker PREFIX         parse '<PREFIX> <fps>' lines from the child");
    println!("  --report DIR                report directory (default <state>/measure)");
    println!("  --verbose                   one measurement line per sample");
    println!();
    println!("environment:");
    println!("  NATIVIZER_FORCE_SWAP=1       x86_64 only: swap in a host JVM anyway");
    println!("  NATIVIZER_JAVA=<path>        pin the runtime's bin/java");
    println!("  NATIVIZER_STEAMWORKS_LIB=<dir>");
    println!("                               copy .so files into the LWJGL extraction dir");
    println!("  NATIVIZER_NO_FALLBACK=1      do not re-exec the original command on failure");
    println!("  NATIVIZER_EXTRACT_DIR=<dir>  override the LWJGL extraction dir");
    println!("  NATIVIZER_LWJGL_VERSION=<v>  extraction dir version (default 3.4.1+2)");
    println!("  NATIVIZER_MEASURE/JSON/OBSERVE/IGNORE_START/MEASURE_INTERVAL/FPS/");
    println!("  NATIVIZER_FPS_MARKER/REPORT_DIR/MANGOHUD_LIB/NO_MANGOHUD/VERBOSE");
    println!("                               measurement equivalents of the flags above");
    println!();
    println!("logs: ~/.local/state/nativizer/last-run.log, last-fallback.log");
    println!("measurements: ~/.local/state/nativizer/measure/last.csv, last-report.*");
    println!();
    println!("fingerprint prints key=value lines; 'match=true' means the install");
    println!("matches the pinned (appid, buildid, lwjgl, steamworks4j) tuple.");
}

pub(crate) fn xdg_path(env_var: &str, fallback: &str) -> PathBuf {
    match env::var_os(env_var) {
        Some(value) if !value.is_empty() => PathBuf::from(value).join("nativizer"),
        _ => PathBuf::from(env::var_os("HOME").unwrap_or_default())
            .join(fallback)
            .join("nativizer"),
    }
}

fn cmd_fingerprint(args: &[String]) -> io::Result<()> {
    let mut steam_root: Option<PathBuf> = None;
    let mut game_dir: Option<PathBuf> = None;
    let mut index = 0;
    while index < args.len() {
        match args[index].as_str() {
            "--steam-root" => {
                index += 1;
                steam_root = Some(PathBuf::from(need(args, index, "--steam-root")?));
            }
            "--game-dir" => {
                index += 1;
                game_dir = Some(PathBuf::from(need(args, index, "--game-dir")?));
            }
            other => return Err(invalid(format!("unknown option: {other}"))),
        }
        index += 1;
    }

    let fingerprint = if let Some(dir) = game_dir {
        fingerprint_game_dir(&dir, None, None)?
    } else {
        let root = match steam_root.or_else(find_default_steam_root) {
            Some(root) => root,
            None => {
                return Err(invalid(
                    "no Steam root found; pass --steam-root DIR or --game-dir DIR".to_string(),
                ))
            }
        };
        fingerprint_steam_root(&root)?
    };

    print_fingerprint(&fingerprint);
    Ok(())
}

fn need<'a>(args: &'a [String], index: usize, name: &str) -> io::Result<&'a str> {
    args.get(index)
        .map(String::as_str)
        .ok_or_else(|| invalid(format!("{name} needs a value")))
}

fn invalid(message: String) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}

fn find_default_steam_root() -> Option<PathBuf> {
    let home = PathBuf::from(env::var_os("HOME")?);
    let candidates = [
        home.join(".steam/steam"),
        home.join(".local/share/Steam"),
        home.join(".var/app/com.valvesoftware.Steam/.local/share/Steam"),
    ];
    candidates
        .into_iter()
        .find(|path| path.join("steamapps/libraryfolders.vdf").is_file())
}

fn fingerprint_steam_root(root: &Path) -> io::Result<Fingerprint> {
    let vdf = root.join("steamapps/libraryfolders.vdf");
    let mut libraries = vec![root.to_path_buf()];
    if let Ok(text) = fs::read_to_string(&vdf) {
        for path in vdf_library_paths(&text) {
            let path = PathBuf::from(path);
            if !libraries.contains(&path) {
                libraries.push(path);
            }
        }
    }

    for library in libraries {
        let acf = library.join(format!("steamapps/appmanifest_{APPID}.acf"));
        if !acf.is_file() {
            continue;
        }
        let text = fs::read_to_string(&acf)?;
        let fields = parse_acf(&text);
        let installdir = fields.get("installdir").cloned();
        let buildid = fields.get("buildid").cloned();
        let game_dir = installdir
            .as_deref()
            .map(|dir| library.join("steamapps/common").join(dir))
            .unwrap_or_else(|| library.join("steamapps/common/Necesse"));
        return fingerprint_game_dir(&game_dir, buildid, installdir);
    }

    Err(invalid(format!(
        "appmanifest_{APPID}.acf not found under {}",
        root.display()
    )))
}

fn fingerprint_game_dir(
    game_dir: &Path,
    buildid: Option<String>,
    installdir: Option<String>,
) -> io::Result<Fingerprint> {
    if !game_dir.is_dir() {
        return Err(invalid(format!("not a directory: {}", game_dir.display())));
    }

    let mut fingerprint = Fingerprint {
        appid: APPID,
        buildid,
        installdir,
        game_dir: Some(game_dir.to_path_buf()),
        ..Fingerprint::default()
    };

    let release_path = game_dir.join("jre/release");
    if let Ok(text) = fs::read_to_string(&release_path) {
        let release = parse_release(&text);
        fingerprint.jre_version = release.get("JAVA_RUNTIME_VERSION").cloned();
        fingerprint.jre_arch = release.get("OS_ARCH").cloned();
    }

    let lib_dir = game_dir.join("lib");
    if let Ok(entries) = fs::read_dir(&lib_dir) {
        let mut jars: Vec<JarInfo> = entries
            .filter_map(Result::ok)
            .map(|entry| entry.file_name().to_string_lossy().into_owned())
            .filter(|name| name.ends_with(".jar"))
            .filter_map(|name| parse_jar_name(&name))
            .collect();
        jars.sort_by(|a, b| a.name.cmp(&b.name));
        fingerprint.lwjgl_version = jars
            .iter()
            .find(|jar| jar.name.starts_with("lwjgl-") && jar.classifier.is_none())
            .and_then(|jar| jar.version.clone());
        fingerprint.steamworks4j = jars
            .iter()
            .find(|jar| jar.name.starts_with("steamworks4j-"))
            .map(|jar| {
                // Keep the classifier: the pin is "1.10.2-FAIR", not "1.10.2".
                jar.name["steamworks4j-".len()..jar.name.len() - ".jar".len()].to_string()
            });
        fingerprint.jars = jars;
    }

    let game_jar = game_dir.join("Necesse.jar");
    if game_jar.is_file() {
        fingerprint.main_class_present = Some(
            zip_entry_names(&game_jar)?
                .iter()
                .any(|name| name == MAIN_CLASS),
        );
    }

    Ok(fingerprint)
}

fn print_env() {
    println!("version={}", env!("CARGO_PKG_VERSION"));
    println!("target={}", std::env::consts::ARCH);
    println!("appid={APPID}");
    println!("expected_buildid={EXPECTED_BUILDID}");
    println!("expected_lwjgl={EXPECTED_LWJGL}");
    println!("expected_steamworks4j={EXPECTED_STEAMWORKS4J}");
    println!(
        "config_dir={}",
        xdg_path("XDG_CONFIG_HOME", ".config").display()
    );
    println!(
        "data_dir={}",
        xdg_path("XDG_DATA_HOME", ".local/share").display()
    );
    println!(
        "state_dir={}",
        xdg_path("XDG_STATE_HOME", ".local/state").display()
    );
}

fn print_fingerprint(fingerprint: &Fingerprint) {
    let depot = classify_depot(fingerprint);
    let matched = fingerprint.matches_pins();
    println!("appid={}", fingerprint.appid);
    println!(
        "buildid={}",
        fingerprint.buildid.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "installdir={}",
        fingerprint.installdir.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "game_dir={}",
        fingerprint
            .game_dir
            .as_ref()
            .map(|p| p.display().to_string())
            .unwrap_or_default()
    );
    println!(
        "jre_version={}",
        fingerprint.jre_version.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "jre_arch={}",
        fingerprint.jre_arch.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "lwjgl_version={}",
        fingerprint.lwjgl_version.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "steamworks4j={}",
        fingerprint.steamworks4j.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "main_class_present={}",
        fingerprint
            .main_class_present
            .map(|v| v.to_string())
            .unwrap_or_else(|| "<unknown>".to_string())
    );
    println!("depot={}", depot.as_str());
    for jar in &fingerprint.jars {
        println!(
            "jar={} version={} classifier={}",
            jar.name,
            jar.version.as_deref().unwrap_or("-"),
            jar.classifier.as_deref().unwrap_or("-")
        );
    }
    println!("match={matched}");
    println!("decision={}", decision(fingerprint, depot, matched));
}

impl Fingerprint {
    fn matches_pins(&self) -> bool {
        self.buildid.as_deref() == Some(EXPECTED_BUILDID)
            && self.lwjgl_version.as_deref() == Some(EXPECTED_LWJGL)
            && self.steamworks4j.as_deref() == Some(EXPECTED_STEAMWORKS4J)
            && self.main_class_present == Some(true)
    }
}

fn classify_depot(fingerprint: &Fingerprint) -> Depot {
    match fingerprint.jre_arch.as_deref() {
        Some("x86_64") => Depot::LinuxX86_64,
        Some("aarch64") | Some("arm64") => Depot::LinuxAarch64,
        _ => Depot::WindowsOrUnknown,
    }
}

fn decision(fingerprint: &Fingerprint, depot: Depot, matched: bool) -> &'static str {
    match depot {
        Depot::LinuxX86_64 if matched => "swap",
        Depot::LinuxX86_64 => "fallback-version-mismatch",
        Depot::LinuxAarch64 => "already-native",
        Depot::WindowsOrUnknown => {
            if fingerprint.jre_arch.is_none() {
                "fallback-unhandled-depot"
            } else {
                "fallback-unknown-arch"
            }
        }
    }
}

/// Parses the top-level `"key" "value"` pairs of a Steam `.acf` file.
fn parse_acf(text: &str) -> std::collections::HashMap<String, String> {
    let mut fields = std::collections::HashMap::new();
    for line in text.lines() {
        let parts: Vec<&str> = line.split('"').collect();
        if parts.len() >= 4 {
            let key = parts[1].trim();
            let value = parts[3].trim();
            if !key.is_empty() && !value.is_empty() {
                fields
                    .entry(key.to_string())
                    .or_insert_with(|| value.to_string());
            }
        }
    }
    fields
}

/// Parses a `jre/release` file (`KEY="value"`, sometimes `KEY=value`).
fn parse_release(text: &str) -> std::collections::HashMap<String, String> {
    let mut release = std::collections::HashMap::new();
    for line in text.lines() {
        if let Some((key, rest)) = line.split_once('=') {
            let value = rest.trim().trim_matches('"');
            let key = key.trim();
            if !key.is_empty() {
                release.insert(key.to_string(), value.to_string());
            }
        }
    }
    release
}

/// `lwjgl-3.4.1-natives-linux-arm64.jar` -> version 3.4.1, classifier
/// natives-linux-arm64. Returns None for jars with no numeric segment.
fn parse_jar_name(name: &str) -> Option<JarInfo> {
    let stem = name.strip_suffix(".jar")?;
    let segments: Vec<&str> = stem.split('-').collect();
    let version_index = segments.iter().position(|segment| {
        segment
            .chars()
            .next()
            .map(|c| c.is_ascii_digit())
            .unwrap_or(false)
    })?;
    if version_index == 0 {
        return None;
    }
    let classifier = if version_index + 1 < segments.len() {
        Some(segments[version_index + 1..].join("-"))
    } else {
        None
    };
    Some(JarInfo {
        name: name.to_string(),
        version: Some(segments[version_index].to_string()),
        classifier,
    })
}

fn vdf_library_paths(text: &str) -> Vec<String> {
    let mut paths = Vec::new();
    for line in text.lines() {
        let parts: Vec<&str> = line.split('"').collect();
        if parts.len() >= 4 && parts[1].eq_ignore_ascii_case("path") {
            paths.push(parts[3].to_string());
        }
    }
    paths
}

fn read_u16(buffer: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([buffer[at], buffer[at + 1]])
}

fn read_u32(buffer: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([buffer[at], buffer[at + 1], buffer[at + 2], buffer[at + 3]])
}

/// Lists the entry names in a zip/jar through the central directory. No
/// decompression, no dependencies: enough to check for a main class.
fn zip_entry_names(path: &Path) -> io::Result<Vec<String>> {
    let mut file = File::open(path)?;
    let length = file.metadata()?.len();
    if length < 22 {
        return Err(invalid(format!("not a zip file: {}", path.display())));
    }
    let tail_length = std::cmp::min(length, 66_000) as usize;
    let mut tail = vec![0u8; tail_length];
    file.seek(SeekFrom::Start(length - tail_length as u64))?;
    file.read_exact(&mut tail)?;

    let eocd = tail
        .windows(4)
        .rposition(|window| window == b"PK\x05\x06".as_slice())
        .ok_or_else(|| invalid(format!("zip directory not found in {}", path.display())))?;
    if eocd + 22 > tail.len() {
        return Err(invalid(format!("truncated zip: {}", path.display())));
    }
    let entry_count = read_u16(&tail, eocd + 10) as usize;
    let directory_size = read_u32(&tail, eocd + 12) as usize;
    let directory_offset = read_u32(&tail, eocd + 16) as u64;

    file.seek(SeekFrom::Start(directory_offset))?;
    let mut directory = vec![0u8; directory_size];
    file.read_exact(&mut directory)?;

    let mut names = Vec::with_capacity(entry_count);
    let mut position = 0usize;
    while position + 46 <= directory.len() {
        if &directory[position..position + 4] != b"PK\x01\x02".as_slice() {
            break;
        }
        let name_length = read_u16(&directory, position + 28) as usize;
        let extra_length = read_u16(&directory, position + 30) as usize;
        let comment_length = read_u16(&directory, position + 32) as usize;
        let name_start = position + 46;
        let name_end = name_start + name_length;
        if name_end > directory.len() {
            break;
        }
        names.push(String::from_utf8_lossy(&directory[name_start..name_end]).into_owned());
        position = name_end + extra_length + comment_length;
    }
    Ok(names)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_acf_top_level_fields() {
        let text = "\"AppState\"\n{\n\t\"appid\"\t\t\"1169040\"\n\t\"name\"\t\t\"Necesse\"\n\t\"installdir\"\t\t\"Necesse\"\n\t\"buildid\"\t\t\"27112537\"\n\t\"InstalledDepots\"\n\t{\n\t\t\"1169045\"\n\t\t{\n\t\t\t\"manifest\"\t\t\"3082056123139017673\"\n\t\t}\n\t}\n}\n";
        let fields = parse_acf(text);
        assert_eq!(fields.get("appid").map(String::as_str), Some("1169040"));
        assert_eq!(
            fields.get("installdir").map(String::as_str),
            Some("Necesse")
        );
        assert_eq!(fields.get("buildid").map(String::as_str), Some("27112537"));
    }

    #[test]
    fn parses_release_file() {
        let text = "IMPLEMENTOR=\"Eclipse Adoptium\"\nJAVA_RUNTIME_VERSION=\"17.0.21.1+2\"\nOS_ARCH=\"x86_64\"\n";
        let release = parse_release(text);
        assert_eq!(
            release.get("JAVA_RUNTIME_VERSION").map(String::as_str),
            Some("17.0.21.1+2")
        );
        assert_eq!(release.get("OS_ARCH").map(String::as_str), Some("x86_64"));
    }

    #[test]
    fn parses_jar_versions_and_classifiers() {
        let lwjgl = parse_jar_name("lwjgl-3.4.1.jar").unwrap();
        assert_eq!(lwjgl.version.as_deref(), Some("3.4.1"));
        assert_eq!(lwjgl.classifier, None);

        let natives = parse_jar_name("lwjgl-3.4.1-natives-linux-arm64.jar").unwrap();
        assert_eq!(natives.version.as_deref(), Some("3.4.1"));
        assert_eq!(natives.classifier.as_deref(), Some("natives-linux-arm64"));

        let fair = parse_jar_name("steamworks4j-1.10.2-FAIR.jar").unwrap();
        assert_eq!(fair.version.as_deref(), Some("1.10.2"));
        assert_eq!(fair.classifier.as_deref(), Some("FAIR"));

        let jna = parse_jar_name("jna-platform-5.10.0.jar").unwrap();
        assert_eq!(jna.version.as_deref(), Some("5.10.0"));

        assert_eq!(parse_jar_name("not-a-jar.txt"), None);
    }

    #[test]
    fn extracts_library_paths_from_vdf() {
        let text = "\"libraryfolders\"\n{\n\t\"0\"\n\t{\n\t\t\"path\"\t\t\"/home/u/.local/share/Steam\"\n\t}\n\t\"1\"\n\t{\n\t\t\"path\"\t\t\"/run/media/u/sdcard/SteamLibrary\"\n\t}\n}\n";
        assert_eq!(
            vdf_library_paths(text),
            vec![
                "/home/u/.local/share/Steam",
                "/run/media/u/sdcard/SteamLibrary"
            ]
        );
    }

    #[test]
    fn classifies_depots_by_jre_architecture() {
        let fingerprint = Fingerprint {
            jre_arch: Some("x86_64".into()),
            ..Fingerprint::default()
        };
        assert_eq!(classify_depot(&fingerprint), Depot::LinuxX86_64);
        let fingerprint = Fingerprint {
            jre_arch: Some("aarch64".into()),
            ..Fingerprint::default()
        };
        assert_eq!(classify_depot(&fingerprint), Depot::LinuxAarch64);
        let fingerprint = Fingerprint::default();
        assert_eq!(classify_depot(&fingerprint), Depot::WindowsOrUnknown);
    }

    #[test]
    fn match_requires_every_pin() {
        let mut fingerprint = Fingerprint {
            buildid: Some(EXPECTED_BUILDID.into()),
            lwjgl_version: Some(EXPECTED_LWJGL.into()),
            steamworks4j: Some(EXPECTED_STEAMWORKS4J.into()),
            main_class_present: Some(true),
            ..Fingerprint::default()
        };
        assert!(fingerprint.matches_pins());
        assert_eq!(decision(&fingerprint, Depot::LinuxX86_64, true), "swap");

        fingerprint.buildid = Some("26678579".into());
        assert!(!fingerprint.matches_pins());
        assert_eq!(
            decision(&fingerprint, Depot::LinuxX86_64, false),
            "fallback-version-mismatch"
        );
    }

    /// Minimal stored-only zip writer, so the reader is tested without deps.
    fn tiny_zip(path: &Path, entries: &[(&str, &[u8])]) {
        use std::io::Write;
        let mut out: Vec<u8> = Vec::new();
        let mut central: Vec<u8> = Vec::new();
        for (name, data) in entries {
            let offset = out.len() as u32;
            let name_bytes = name.as_bytes();
            let size = data.len() as u32;

            out.extend_from_slice(&0x0403_4b50u32.to_le_bytes());
            out.extend_from_slice(&20u16.to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(&0u32.to_le_bytes());
            out.extend_from_slice(&size.to_le_bytes());
            out.extend_from_slice(&size.to_le_bytes());
            out.extend_from_slice(&(name_bytes.len() as u16).to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(name_bytes);
            out.extend_from_slice(data);

            central.extend_from_slice(&0x0201_4b50u32.to_le_bytes());
            central.extend_from_slice(&20u16.to_le_bytes());
            central.extend_from_slice(&20u16.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u32.to_le_bytes());
            central.extend_from_slice(&size.to_le_bytes());
            central.extend_from_slice(&size.to_le_bytes());
            central.extend_from_slice(&(name_bytes.len() as u16).to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u16.to_le_bytes());
            central.extend_from_slice(&0u32.to_le_bytes());
            central.extend_from_slice(&offset.to_le_bytes());
            central.extend_from_slice(name_bytes);
        }

        let central_offset = out.len() as u32;
        let central_size = central.len() as u32;
        out.extend_from_slice(&central);
        out.extend_from_slice(&0x0605_4b50u32.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());
        out.extend_from_slice(&(entries.len() as u16).to_le_bytes());
        out.extend_from_slice(&(entries.len() as u16).to_le_bytes());
        out.extend_from_slice(&central_size.to_le_bytes());
        out.extend_from_slice(&central_offset.to_le_bytes());
        out.extend_from_slice(&0u16.to_le_bytes());

        let mut file = File::create(path).unwrap();
        file.write_all(&out).unwrap();
    }

    #[test]
    fn reads_zip_entry_names_from_central_directory() {
        let path = std::env::temp_dir().join(format!("nativizer-test-{}.jar", std::process::id()));
        tiny_zip(
            &path,
            &[
                ("META-INF/MANIFEST.MF", b"Main-Class: StartSteamClient\n"),
                ("StartSteamClient.class", b"\xca\xfe\xba\xbe"),
            ],
        );
        let names = zip_entry_names(&path).unwrap();
        let _ = fs::remove_file(&path);
        assert_eq!(names.len(), 2);
        assert!(names.contains(&"StartSteamClient.class".to_string()));
        assert!(names.contains(&"META-INF/MANIFEST.MF".to_string()));
    }
}
