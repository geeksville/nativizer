//! nativizer -- non-destructive runtime swapper for bytecode Steam games.
//!
//! This is the Phase 3 skeleton: argument handling, the pinned fingerprint
//! constants, and a dependency-free Steam-install fingerprinter. The runtime
//! resolver, save bridge and watchdog land next; see doc/plans/build-and-test.md.
//!
//! Deliberately std-only: the launcher has a <15 ms startup budget and must be
//! trivially cross-compilable for aarch64.

mod fex;
mod launch;
mod measure;
mod payload;

use std::env;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

/// Default app for bare `fingerprint` calls; wrapper launches use the Steam
/// environment / `--appid` instead.
pub(crate) const DEFAULT_APPID: u32 = 1169040;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub(crate) enum LauncherKind {
    /// The launch command is already `java -jar ...` / `java -cp ...`.
    #[default]
    JavaJar,
    /// A native Packr-style launcher plus a `config.json` (mainClass/classPath).
    Packr,
    /// A native launcher that embeds a JVM (the command must be rebuilt from
    /// the profile; there is no `java` in `%command%`).
    NativeJvm,
}

impl LauncherKind {
    fn as_str(self) -> &'static str {
        match self {
            LauncherKind::JavaJar => "java",
            LauncherKind::Packr => "packr",
            LauncherKind::NativeJvm => "native-jvm",
        }
    }
}

/// Whether a Windows-launcher game needs a writable working directory with the
/// depot exposed through symlinks (cwd-relative native lookups, logs, `.lock`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub(crate) enum RunRoot {
    #[default]
    None,
    ShadowDir,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub(crate) enum Framework {
    /// Raw LWJGL (or a game engine built directly on it).
    #[default]
    Lwjgl,
    /// LibGDX, which has its own `SharedLibraryLoader` and native names.
    LibGdx,
}

impl Framework {
    fn as_str(self) -> &'static str {
        match self {
            Framework::Lwjgl => "lwjgl",
            Framework::LibGdx => "libgdx",
        }
    }
}

#[derive(Debug, Clone, Copy)]
pub(crate) struct ProfileSpec {
    pub(crate) appid: u32,
    pub(crate) name: &'static str,
    pub(crate) verified: bool,
    pub(crate) buildid: Option<&'static str>,
    pub(crate) lwjgl: Option<&'static str>,
    pub(crate) steamworks4j: Option<&'static str>,
    /// Curated Steamworks payload version to stage when the depot bundles the
    /// JNI inside its jar and no version can be read from `lib/*.jar`.
    pub(crate) steamworks4j_payload: Option<&'static str>,
    pub(crate) main_jar: Option<&'static str>,
    pub(crate) main_class: Option<&'static str>,
    pub(crate) launcher: LauncherKind,
    pub(crate) required_java: Option<u32>,
    pub(crate) framework: Framework,
    /// LibGDX version the game was built against, when known.
    pub(crate) libgdx: Option<&'static str>,
    /// True when the game asks LWJGL for `gdx64` (Space Haven does), so the
    /// ARM64 bundle must be aliased to the unsuffixed 64-bit names.
    pub(crate) libgdx_aliases: bool,
    /// JVM arguments for a `NativeJvm` launcher (ignored otherwise; Packr
    /// launchers get theirs from `config.json`).
    pub(crate) vm_args: &'static [&'static str],
    /// Whether the launch needs a writable working directory with symlinks.
    pub(crate) run_root: RunRoot,
    /// Native/class bundles staged before the game starts (see `payload`).
    pub(crate) payloads: &'static [payload::PayloadRef],
}

/// Verified profiles. A verified profile may swap on aarch64; unknown apps are
/// inspect-only unless `NATIVIZER_FORCE_SWAP=1` is set.
pub(crate) const PROFILES: &[ProfileSpec] = &[
    ProfileSpec {
        appid: 1169040,
        name: "Necesse",
        verified: true,
        buildid: Some("27112537"),
        lwjgl: Some("3.4.1"),
        steamworks4j: Some("1.10.2-FAIR"),
        steamworks4j_payload: None,
        main_jar: Some("Necesse.jar"),
        main_class: Some("StartSteamClient"),
        launcher: LauncherKind::JavaJar,
        required_java: Some(17),
        framework: Framework::Lwjgl,
        libgdx: None,
        libgdx_aliases: false,
        vm_args: &[],
        run_root: RunRoot::None,
        payloads: &[payload::LWJGL_DETECTED],
    },
    // Songs of Syx's demo: a fat jar with per-platform LWJGL natives, launched
    // by a Packr binary + config.json. No Steamworks dependency.
    ProfileSpec {
        appid: 1279600,
        name: "Songs of Syx Demo",
        verified: true,
        buildid: Some("21240577"),
        lwjgl: None,
        steamworks4j: None,
        steamworks4j_payload: None,
        main_jar: Some("SongsOfSyx.jar"),
        main_class: Some("init.MainLaunchLauncher"),
        launcher: LauncherKind::Packr,
        required_java: Some(21),
        framework: Framework::Lwjgl,
        libgdx: None,
        libgdx_aliases: false,
        vm_args: &[],
        run_root: RunRoot::None,
        payloads: &[],
    },
    // Space Haven is LibGDX 1.12.1 on LWJGL 3. Its jar ships Linux ARM64
    // LibGDX natives, but MainClass.loadNativesExtracted() asks LWJGL for
    // `gdx64`/`gdx-freetype64` and disables LibGDX's own arch-aware loader, so
    // the ARM64 files must be aliased to those names by nativizer. The bundled
    // JRE is Zulu 8; Java 17 runs the Java-8 bytecode with a newer GC.
    //
    // Its steamworks4j is bundled (upstream 1.10.0, x86-only natives) inside
    // the fat jar, so the version cannot be read from `lib/*.jar`; the payload
    // pin below supplies the ARM64 pair from `payloads/steamworks4j/1.10.0`.
    ProfileSpec {
        appid: 979110,
        name: "Space Haven",
        verified: true,
        buildid: Some("23680735"),
        lwjgl: None,
        steamworks4j: None,
        steamworks4j_payload: Some("1.10.0"),
        main_jar: Some("spacehaven.jar"),
        main_class: Some("fi.bugbyte.spacehaven.steam.SpacehavenSteam"),
        launcher: LauncherKind::Packr,
        required_java: Some(17),
        framework: Framework::LibGdx,
        libgdx: Some("1.12.1"),
        libgdx_aliases: true,
        vm_args: &[],
        run_root: RunRoot::None,
        payloads: &[payload::LIBGDX_DETECTED],
    },
    // Eden Crafters: a Windows-only depot whose custom launcher embeds a JVM.
    // The jar is a LibGDX 1.12.1 / LWJGL 3.3.3 / steamworks4j 1.9.0 fat jar
    // with two patches: `Matrix4` gains six natives (covered by the class-shadow
    // payload) and `SteamNetworkingSockets` adds 17 natives (built as the
    // `1.9.0-osaris` Steamworks payload). Steam natives are loaded from a
    // cwd-relative `libs/`, hence the run root. See
    // doc/plans/target-eden-crafters.md.
    ProfileSpec {
        appid: 2570210,
        name: "Eden Crafters",
        verified: true,
        buildid: Some("26836948"),
        lwjgl: None,
        steamworks4j: None,
        steamworks4j_payload: Some("1.9.0-osaris"),
        main_jar: Some("AlchemistPGjar"),
        main_class: Some("com.badlogic.gdx.backends.lwjgl.DesktopLauncher"),
        launcher: LauncherKind::NativeJvm,
        required_java: Some(17),
        framework: Framework::LibGdx,
        libgdx: Some("1.12.1"),
        libgdx_aliases: true,
        vm_args: &["-Xmx8G"],
        run_root: RunRoot::ShadowDir,
        payloads: &[
            payload::LWJGL_3_3_3,
            payload::LIBGDX_1_12_1,
            payload::LIBGDX_MATRIX4_SHADOW,
        ],
    },
];

pub(crate) fn profile_for(appid: u32) -> Option<&'static ProfileSpec> {
    PROFILES.iter().find(|profile| profile.appid == appid)
}

pub(crate) fn profile_name(appid: u32) -> &'static str {
    profile_for(appid)
        .map(|profile| profile.name)
        .unwrap_or("generic-java")
}

/// The Steam launch env makes the wrapper appid-aware without hardcoding.
pub(crate) fn appid_from_env() -> Option<u32> {
    ["SteamGameId", "SteamAppId", "SteamOverlayGameId"]
        .iter()
        .find_map(|name| env::var(name).ok()?.trim().parse::<u32>().ok())
}

#[derive(Debug, Clone, Default, PartialEq)]
pub(crate) struct PackrConfig {
    pub(crate) class_path: Vec<String>,
    pub(crate) main_class: Option<String>,
    pub(crate) vm_args: Vec<String>,
}

#[derive(Debug, Clone, PartialEq)]
struct JarInfo {
    name: String,
    version: Option<String>,
    classifier: Option<String>,
}

#[derive(Debug, Default)]
struct Fingerprint {
    appid: u32,
    profile: Option<&'static ProfileSpec>,
    buildid: Option<String>,
    installdir: Option<String>,
    game_dir: Option<PathBuf>,
    jre_version: Option<String>,
    jre_arch: Option<String>,
    /// `OS_NAME` from `jre/release` (a Windows depot has a JRE, but no ELF).
    jre_os: Option<String>,
    lwjgl_version: Option<String>,
    lwjgl_bundled: bool,
    lwjgl_arm64_bundled: bool,
    libgdx: bool,
    libgdx_version: Option<String>,
    libgdx_arm64_bundled: bool,
    steamworks4j: Option<String>,
    steamworks4j_bundled: bool,
    main_jar: Option<String>,
    main_class: Option<String>,
    main_class_present: Option<bool>,
    launcher: LauncherKind,
    packr: Option<PackrConfig>,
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
    println!("  fingerprint [--appid ID] [--steam-root DIR | --game-dir DIR]");
    println!("                inspect a Java/LWJGL Steam install and print facts");
    println!("  run [measurement flags] [--appid ID] -- <command> [args...]");
    println!("                launch a command through the runtime swapper");
    println!("  report [--json] [--report DIR]");
    println!("                print the last measurement report");
    println!("  env         print resolved XDG paths and known profiles");
    println!("  version     print the version");
    println!("  help        this text");
    println!();
    println!("wrapper mode (Steam launch option `nativizer %command%`):");
    println!("  nativizer [measurement flags] <command> [args...]");
    println!("    app id comes from SteamAppId/SteamGameId; profiles are matched by");
    println!("    inspection (jar/Packr config/JRE/LWJGL), not by game name.");
    println!("    x86_64 host: fingerprint, measure, and run the command untouched");
    println!("    aarch64 host: verified profiles swap; unknown apps need --force");
    println!();
    println!("measurement flags:");
    println!("  --measure / --no-measure    force / disable measurement (default: on)");
    println!("  --json                      JSON report on stdout (child stdout -> stderr)");
    println!("  --observe                   force observation mode (FEX baseline A/B)");
    println!("  --ignore-start SECS         warm-up to exclude (default 10)");
    println!("  --interval SECS             sample period (default 1)");
    println!("  --fps MODE                  auto|gamescope|mangohud|marker|off");
    println!("                              (auto prefers a gamescope stats pipe)");
    println!("  --steam-stub                use the local fake Steamworks JNI (see steam-stub/)");
    println!("  --fps-marker PREFIX         parse '<PREFIX> <fps>' lines from the child");
    println!("  --report DIR                report directory (default <state>/measure)");
    println!("  --verbose                   one measurement line per sample");
    println!();
    println!("FEX diagnostics (a suspected FEX-Emu bug, not a nativizer one):");
    println!("  --fex-debug[=none|jit|tso|thunks|mtrack|nosmc|mprotect|nol2|nodisk|validate]");
    println!("                              force observation (no swap) and capture FEX's");
    println!("                              log, the game output and machine metadata under");
    println!("                              <state>/fex/<appid>-<epoch>/ (latest: fex/last)");
    println!("  --fex-test MODE             same, with the jit|tso|thunks isolation override");
    println!();
    println!("environment:");
    println!("  NATIVIZER_FORCE_SWAP=1       x86_64 only: swap in a host JVM anyway");
    println!("  NATIVIZER_JAVA=<path>        pin the runtime's bin/java");
    println!("  NATIVIZER_STEAMWORKS_LIB=<dir>");
    println!("                               copy .so files into the LWJGL extraction dir");
    println!("  NATIVIZER_LIBGDX_LIBS=<dir>  ARM64 LibGDX override dir (aliases gdx64)");
    println!("  NATIVIZER_LWJGL_LIBS=<dir>   ARM64 LWJGL override dir (liblwjgl/libglfw/...)");
    println!(
        "  NATIVIZER_PAYLOAD_DIR=<dir>  payload tree (payloads/<name>/<version>/linux-<arch>)"
    );
    println!("  NATIVIZER_NO_FALLBACK=1      do not re-exec the original command on failure");
    println!("  NATIVIZER_EXTRACT_DIR=<dir>  override the LWJGL extraction dir");
    println!("  NATIVIZER_LWJGL_VERSION=<v>  extraction dir version (default 3.4.1+2)");
    println!("  NATIVIZER_MEASURE/JSON/OBSERVE/IGNORE_START/MEASURE_INTERVAL/FPS/");
    println!("  NATIVIZER_FPS_MARKER/REPORT_DIR/MANGOHUD_LIB/NO_MANGOHUD/VERBOSE");
    println!("                               measurement equivalents of the flags above");
    println!("  NATIVIZER_GAMESCOPE_STATS=<path>  stats pipe (default $XDG_RUNTIME_DIR/");
    println!("                               gamescope-stats/stats.pipe)");
    println!("  NATIVIZER_STEAM_STUB=1       same as --steam-stub");
    println!("  NATIVIZER_STEAM_STUB_DIR=<dir>  explicit stub payload (arch directory)");
    println!("  NATIVIZER_FEX_DEBUG=1        same as --fex-debug");
    println!("  NATIVIZER_FEX_TEST=jit|tso|thunks  isolation override (implies --fex-debug)");
    println!("  NATIVIZER_FEX_DIR=<dir>      capture root (default <state>/fex)");
    println!();
    println!("logs: ~/.local/state/nativizer/last-run.log, last-fallback.log");
    println!("FEX captures: ~/.local/state/nativizer/fex/<appid>-<epoch>/ (latest: fex/last)");
    println!("measurements: ~/.local/state/nativizer/measure/last.csv, last-report.*");
    println!();
    println!("fingerprint prints key=value lines; 'match=true' means the install");
    println!("satisfies its profile (or looks like a generic Java game).");
    println!("default_appid={DEFAULT_APPID}; known profiles: `nativizer env`.");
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
    let mut appid: Option<u32> = None;
    let mut index = 0;
    while index < args.len() {
        let raw = args[index].as_str();
        let (name, inline) = match raw.split_once('=') {
            Some((name, value)) if name.starts_with("--") => (name, Some(value)),
            _ => (raw, None),
        };
        match name {
            "--steam-root" => {
                let (value, next) = arg_value(args, index, inline, name)?;
                steam_root = Some(PathBuf::from(value));
                index = next;
            }
            "--game-dir" => {
                let (value, next) = arg_value(args, index, inline, name)?;
                game_dir = Some(PathBuf::from(value));
                index = next;
            }
            "--appid" => {
                let (value, next) = arg_value(args, index, inline, name)?;
                appid =
                    Some(value.parse().map_err(|_| {
                        invalid("--appid expects a numeric Steam app id".to_string())
                    })?);
                index = next;
            }
            other => return Err(invalid(format!("unknown option: {other}"))),
        }
    }
    let appid = appid.or_else(appid_from_env).unwrap_or(DEFAULT_APPID);

    let fingerprint = if let Some(dir) = game_dir {
        fingerprint_game_dir(appid, &dir, None, None)?
    } else {
        let root = match steam_root.or_else(find_default_steam_root) {
            Some(root) => root,
            None => {
                return Err(invalid(
                    "no Steam root found; pass --steam-root DIR or --game-dir DIR".to_string(),
                ))
            }
        };
        fingerprint_steam_root(&root, appid)?
    };

    print_fingerprint(&fingerprint);
    Ok(())
}

fn arg_value(
    args: &[String],
    index: usize,
    inline: Option<&str>,
    name: &str,
) -> io::Result<(String, usize)> {
    if let Some(value) = inline {
        return Ok((value.to_string(), index + 1));
    }
    Ok((need(args, index + 1, name)?.to_string(), index + 2))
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

fn fingerprint_steam_root(root: &Path, appid: u32) -> io::Result<Fingerprint> {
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
        let acf = library.join(format!("steamapps/appmanifest_{appid}.acf"));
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
            .unwrap_or_else(|| library.join("steamapps/common").join(appid.to_string()));
        return fingerprint_game_dir(appid, &game_dir, buildid, installdir);
    }

    Err(invalid(format!(
        "appmanifest_{appid}.acf not found under {}",
        root.display()
    )))
}

fn fingerprint_game_dir(
    appid: u32,
    game_dir: &Path,
    buildid: Option<String>,
    installdir: Option<String>,
) -> io::Result<Fingerprint> {
    if !game_dir.is_dir() {
        return Err(invalid(format!("not a directory: {}", game_dir.display())));
    }

    let profile = profile_for(appid);
    let mut fingerprint = Fingerprint {
        appid,
        profile,
        buildid,
        installdir,
        game_dir: Some(game_dir.to_path_buf()),
        launcher: profile.map(|p| p.launcher).unwrap_or_default(),
        ..Fingerprint::default()
    };

    let release_path = game_dir.join("jre/release");
    if let Ok(text) = fs::read_to_string(&release_path) {
        let release = parse_release(&text);
        fingerprint.jre_version = release
            .get("JAVA_RUNTIME_VERSION")
            .or_else(|| release.get("JAVA_VERSION"))
            .cloned();
        fingerprint.jre_arch = release
            .get("OS_ARCH")
            .cloned()
            .or_else(|| elf_arch(&game_dir.join("jre/bin/java")).map(str::to_string));
        fingerprint.jre_os = release.get("OS_NAME").cloned();
    }

    // Packr-style native launchers describe their Java invocation here.
    fingerprint.packr = read_packr_config(game_dir);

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

    fingerprint.libgdx = fingerprint
        .jars
        .iter()
        .any(|jar| jar.name.starts_with("gdx-") || jar.name.starts_with("gdx-platform-"));
    if fingerprint.libgdx {
        fingerprint.libgdx_version = fingerprint
            .jars
            .iter()
            .find(|jar| jar.name.starts_with("gdx-"))
            .and_then(|jar| jar.version.clone())
            .or_else(|| {
                profile
                    .and_then(|profile| profile.libgdx)
                    .map(str::to_string)
            });
        fingerprint.lwjgl_arm64_bundled = fingerprint
            .jars
            .iter()
            .any(|jar| jar.classifier.as_deref() == Some("natives-linux-arm64"));
    }

    let main_jar = fingerprint
        .packr
        .as_ref()
        .and_then(|config| config.class_path.first())
        .map(|value| jar_name(value))
        .or_else(|| {
            profile
                .and_then(|profile| profile.main_jar)
                .map(str::to_string)
        })
        .or_else(|| find_main_jar(game_dir));
    if let Some(name) = main_jar {
        fingerprint.main_jar = Some(name.clone());
        let path = game_dir.join(&name);
        if path.is_file() {
            let entries = zip_entry_names(&path)?;
            let main_class = fingerprint
                .packr
                .as_ref()
                .and_then(|config| config.main_class.clone())
                .or_else(|| {
                    profile
                        .and_then(|profile| profile.main_class)
                        .map(str::to_string)
                });
            fingerprint.main_class = main_class.clone();
            if let Some(class) = main_class {
                let entry = format!("{}.class", class.replace('.', "/"));
                fingerprint.main_class_present = Some(entries.iter().any(|name| name == &entry));
            }
            if fingerprint.jars.is_empty() {
                fingerprint.lwjgl_bundled =
                    entries.iter().any(|name| name.starts_with("org/lwjgl/"));
                fingerprint.steamworks4j_bundled = entries.iter().any(|name| {
                    name.starts_with("com/codedisaster/steamworks/")
                        || name.starts_with("libsteamworks4j")
                });
            }
            fingerprint.libgdx |= entries
                .iter()
                .any(|name| name.starts_with("com/badlogic/gdx/"));
            if fingerprint.libgdx {
                if fingerprint.libgdx_version.is_none() {
                    fingerprint.libgdx_version = profile
                        .and_then(|profile| profile.libgdx)
                        .map(str::to_string);
                }
                fingerprint.libgdx_arm64_bundled =
                    entries.iter().any(|name| name == "libgdxarm64.so")
                        && entries.iter().any(|name| name == "libgdx-freetypearm64.so");
            }
            fingerprint.lwjgl_arm64_bundled |= entries.iter().any(|name| {
                name.ends_with(".so")
                    && (name.starts_with("linux/arm64/")
                        || name.starts_with("META-INF/linux/arm64/"))
            });
        }
    }

    if fingerprint.packr.is_some() {
        fingerprint.launcher = LauncherKind::Packr;
    }
    Ok(fingerprint)
}

fn jar_name(value: &str) -> String {
    Path::new(value)
        .file_name()
        .map(|name| name.to_string_lossy().into_owned())
        .unwrap_or_else(|| value.to_string())
}

/// Architecture of a 64-bit ELF binary, for JREs whose `release` file lacks
/// `OS_ARCH` (the Songs of Syx demo only records `JAVA_VERSION`).
pub(crate) fn elf_arch(path: &Path) -> Option<&'static str> {
    let mut file = File::open(path).ok()?;
    let mut header = [0u8; 20];
    file.read_exact(&mut header).ok()?;
    if &header[0..4] != b"\x7fELF" {
        return None;
    }
    match u16::from_le_bytes([header[18], header[19]]) {
        0x3e => Some("x86_64"),
        0xb7 => Some("aarch64"),
        _ => None,
    }
}

fn find_main_jar(game_dir: &Path) -> Option<String> {
    let mut jars: Vec<(u64, String)> = fs::read_dir(game_dir)
        .ok()?
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let path = entry.path();
            if path.extension().and_then(|ext| ext.to_str()) != Some("jar") {
                return None;
            }
            let size = entry.metadata().ok()?.len();
            Some((size, entry.file_name().to_string_lossy().into_owned()))
        })
        .collect();
    // Largest first: the game jar is normally much larger than Server.jar etc.
    jars.sort_by_key(|(size, _)| std::cmp::Reverse(*size));
    jars.into_iter().next().map(|(_, name)| name)
}

/// Parses a Packr/`config.json`: `mainClass`, `classPath`, `vmArgs`.
pub(crate) fn read_packr_config(game_dir: &Path) -> Option<PackrConfig> {
    let text = fs::read_to_string(game_dir.join("config.json")).ok()?;
    let class_path = json_string_array(&text, "classPath");
    let main_class = json_string_field(&text, "mainClass");
    if class_path.is_empty() || main_class.is_none() {
        return None;
    }
    Some(PackrConfig {
        class_path,
        main_class,
        vm_args: json_string_array(&text, "vmArgs"),
    })
}

fn json_string_field(text: &str, key: &str) -> Option<String> {
    let key_pos = text.find(&format!("\"{key}\""))?;
    let rest = &text[key_pos + key.len() + 2..];
    let colon = rest.find(':')?;
    parse_json_string(rest[colon + 1..].trim_start())
}

fn parse_json_string(rest: &str) -> Option<String> {
    let mut chars = rest.strip_prefix('"')?.chars();
    let mut out = String::new();
    while let Some(c) = chars.next() {
        match c {
            '"' => return Some(out),
            '\\' => match chars.next()? {
                'n' => out.push('\n'),
                'r' => out.push('\r'),
                't' => out.push('\t'),
                '"' => out.push('"'),
                '\\' => out.push('\\'),
                other => out.push(other),
            },
            c => out.push(c),
        }
    }
    None
}

fn json_string_array(text: &str, key: &str) -> Vec<String> {
    let Some(key_pos) = text.find(&format!("\"{key}\"")) else {
        return Vec::new();
    };
    let rest = &text[key_pos + key.len() + 2..];
    let Some(start) = rest.find('[') else {
        return Vec::new();
    };
    let rest = &rest[start + 1..];
    let end = rest.find(']').unwrap_or(rest.len());
    let mut values = Vec::new();
    let mut chars = rest[..end].chars();
    while let Some(c) = chars.next() {
        if c != '"' {
            continue;
        }
        let mut value = String::new();
        while let Some(c) = chars.next() {
            match c {
                '"' => break,
                '\\' => {
                    if let Some(escaped) = chars.next() {
                        value.push(match escaped {
                            'n' => '\n',
                            'r' => '\r',
                            't' => '\t',
                            '"' => '"',
                            '\\' => '\\',
                            other => other,
                        });
                    }
                }
                c => value.push(c),
            }
        }
        values.push(value);
    }
    values
}

fn print_env() {
    println!("version={}", env!("CARGO_PKG_VERSION"));
    println!("target={}", std::env::consts::ARCH);
    println!("default_appid={DEFAULT_APPID}");
    println!("default_profile={}", profile_name(DEFAULT_APPID));
    for profile in PROFILES {
        println!(
            "profile={} appid={} verified={} launcher={} framework={}",
            profile.name,
            profile.appid,
            profile.verified,
            profile.launcher.as_str(),
            profile.framework.as_str()
        );
    }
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
    let matched = fingerprint.matches_profile();
    println!("appid={}", fingerprint.appid);
    println!(
        "profile={}",
        fingerprint
            .profile
            .map(|profile| profile.name)
            .unwrap_or("generic-java")
    );
    println!("verified={}", fingerprint.verified());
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
        "jre_os={}",
        fingerprint.jre_os.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "lwjgl_version={}",
        fingerprint.lwjgl_version.as_deref().unwrap_or("<unknown>")
    );
    println!("lwjgl_bundled={}", fingerprint.lwjgl_bundled);
    println!("lwjgl_arm64_bundled={}", fingerprint.lwjgl_arm64_bundled);
    println!("framework={}", fingerprint.framework().as_str());
    println!("libgdx={}", fingerprint.libgdx);
    println!(
        "libgdx_version={}",
        fingerprint.libgdx_version.as_deref().unwrap_or("<unknown>")
    );
    println!("libgdx_arm64_bundled={}", fingerprint.libgdx_arm64_bundled);
    println!(
        "steamworks4j={}",
        fingerprint.steamworks4j.as_deref().unwrap_or("<unknown>")
    );
    println!("steamworks4j_bundled={}", fingerprint.steamworks4j_bundled);
    println!("launcher={}", fingerprint.launcher.as_str());
    println!(
        "main_jar={}",
        fingerprint.main_jar.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "main_class={}",
        fingerprint.main_class.as_deref().unwrap_or("<unknown>")
    );
    println!(
        "main_class_present={}",
        fingerprint
            .main_class_present
            .map(|v| v.to_string())
            .unwrap_or_else(|| "<unknown>".to_string())
    );
    if let Some(packr) = &fingerprint.packr {
        println!("packr_classpath={}", packr.class_path.join(":"));
        println!("packr_vmargs={}", packr.vm_args.join(" "));
    }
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
    /// Framework inferred from the install, falling back to the profile pin.
    fn framework(&self) -> Framework {
        if self.libgdx {
            Framework::LibGdx
        } else {
            self.profile
                .map(|profile| profile.framework)
                .unwrap_or_default()
        }
    }

    /// Whether this install satisfies its profile (or, for unknown apps, looks
    /// like a substitutable Java/LWJGL game).
    fn matches_profile(&self) -> bool {
        let Some(spec) = self.profile else {
            return self.jre_arch.is_some() && self.main_jar.is_some();
        };
        if let Some(buildid) = spec.buildid {
            if self.buildid.as_deref() != Some(buildid) {
                return false;
            }
        }
        if let Some(lwjgl) = spec.lwjgl {
            if self.lwjgl_version.as_deref() != Some(lwjgl) {
                return false;
            }
        }
        if let Some(steamworks4j) = spec.steamworks4j {
            if self.steamworks4j.as_deref() != Some(steamworks4j) {
                return false;
            }
        }
        if let Some(main_jar) = spec.main_jar {
            if self.main_jar.as_deref() != Some(main_jar) {
                return false;
            }
        }
        if spec.main_class.is_some() && self.main_class_present != Some(true) {
            return false;
        }
        if spec.framework == Framework::LibGdx && !self.libgdx {
            return false;
        }
        self.jre_arch.is_some()
    }

    fn verified(&self) -> bool {
        self.profile
            .map(|profile| profile.verified)
            .unwrap_or(false)
    }

    pub(crate) fn required_java(&self) -> Option<u32> {
        self.profile.and_then(|profile| profile.required_java)
    }
}

fn classify_depot(fingerprint: &Fingerprint) -> Depot {
    if fingerprint
        .jre_os
        .as_deref()
        .map(|os| os.to_ascii_lowercase().contains("windows"))
        .unwrap_or(false)
    {
        return Depot::WindowsOrUnknown;
    }
    match fingerprint.jre_arch.as_deref().map(str::trim) {
        Some("x86_64") | Some("amd64") | Some("x64") | Some("x86-64") => Depot::LinuxX86_64,
        Some("aarch64") | Some("arm64") | Some("armv8") => Depot::LinuxAarch64,
        _ => Depot::WindowsOrUnknown,
    }
}

fn decision(fingerprint: &Fingerprint, depot: Depot, matched: bool) -> &'static str {
    match depot {
        Depot::LinuxX86_64 if matched && fingerprint.verified() => "swap",
        Depot::LinuxX86_64 if matched => "inspect-only",
        Depot::LinuxX86_64 => "fallback-version-mismatch",
        Depot::LinuxAarch64 => "already-native",
        Depot::WindowsOrUnknown => {
            let native_jvm = fingerprint
                .profile
                .map(|profile| profile.launcher == LauncherKind::NativeJvm)
                .unwrap_or(false);
            if native_jvm && matched && fingerprint.verified() {
                "swap"
            } else if fingerprint.jre_os.is_none() && fingerprint.jre_arch.is_none() {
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
        let fingerprint = Fingerprint {
            jre_arch: Some("amd64".into()),
            ..Fingerprint::default()
        };
        assert_eq!(classify_depot(&fingerprint), Depot::LinuxX86_64);
        // A Windows JRE reports an x86_64 OS_ARCH but is not a Linux depot.
        let fingerprint = Fingerprint {
            jre_os: Some("Windows".into()),
            jre_arch: Some("x86_64".into()),
            ..Fingerprint::default()
        };
        assert_eq!(classify_depot(&fingerprint), Depot::WindowsOrUnknown);
        let fingerprint = Fingerprint::default();
        assert_eq!(classify_depot(&fingerprint), Depot::WindowsOrUnknown);
    }

    #[test]
    fn match_requires_every_pin() {
        let mut fingerprint = Fingerprint {
            appid: 1169040,
            profile: profile_for(1169040),
            buildid: Some("27112537".into()),
            lwjgl_version: Some("3.4.1".into()),
            steamworks4j: Some("1.10.2-FAIR".into()),
            main_class_present: Some(true),
            main_jar: Some("Necesse.jar".into()),
            jre_arch: Some("x86_64".into()),
            ..Fingerprint::default()
        };
        assert!(fingerprint.matches_profile());
        assert!(fingerprint.verified());
        assert_eq!(decision(&fingerprint, Depot::LinuxX86_64, true), "swap");

        fingerprint.buildid = Some("26678579".into());
        assert!(!fingerprint.matches_profile());
        assert_eq!(
            decision(&fingerprint, Depot::LinuxX86_64, false),
            "fallback-version-mismatch"
        );
    }

    #[test]
    fn eden_is_a_verified_native_jvm_windows_target() {
        let fingerprint = Fingerprint {
            appid: 2570210,
            profile: profile_for(2570210),
            buildid: Some("26836948".into()),
            jre_arch: Some("x86_64".into()),
            jre_os: Some("Windows".into()),
            main_jar: Some("AlchemistPGjar".into()),
            main_class_present: Some(true),
            libgdx: true,
            libgdx_version: Some("1.12.1".into()),
            steamworks4j_bundled: true,
            ..Fingerprint::default()
        };
        assert!(fingerprint.matches_profile());
        assert!(fingerprint.verified());
        let depot = classify_depot(&fingerprint);
        assert_eq!(depot, Depot::WindowsOrUnknown);
        assert_eq!(decision(&fingerprint, depot, true), "swap");
        let profile = profile_for(2570210).unwrap();
        assert_eq!(profile.launcher, LauncherKind::NativeJvm);
        assert_eq!(profile.run_root, RunRoot::ShadowDir);
        assert_eq!(profile.vm_args, &["-Xmx8G"]);
        assert_eq!(profile.steamworks4j_payload, Some("1.9.0-osaris"));
        assert_eq!(profile.payloads.len(), 3);
    }

    #[test]
    fn space_haven_pins_a_steamworks_payload_for_bundled_natives() {
        let profile = profile_for(979110).unwrap();
        assert_eq!(profile.steamworks4j_payload, Some("1.10.0"));
        assert!(profile
            .payloads
            .iter()
            .any(|payload| payload.name == "libgdx"
                && payload.version == payload::VersionPin::FromLibGdx));
    }

    #[test]
    fn profiles_are_inspection_driven() {
        let necesse = profile_for(1169040).unwrap();
        assert_eq!(necesse.name, "Necesse");
        assert!(necesse.verified);
        assert_eq!(necesse.launcher, LauncherKind::JavaJar);

        let syx = profile_for(1279600).unwrap();
        assert_eq!(syx.name, "Songs of Syx Demo");
        assert!(syx.verified);
        assert_eq!(syx.main_class, Some("init.MainLaunchLauncher"));
        assert_eq!(syx.launcher, LauncherKind::Packr);
        assert_eq!(syx.required_java, Some(21));

        let spacehaven = profile_for(979110).unwrap();
        assert_eq!(spacehaven.name, "Space Haven");
        assert!(spacehaven.verified);
        assert_eq!(spacehaven.buildid, Some("23680735"));
        assert_eq!(spacehaven.launcher, LauncherKind::Packr);
        assert_eq!(spacehaven.framework, Framework::LibGdx);
        assert_eq!(spacehaven.libgdx, Some("1.12.1"));
        assert!(spacehaven.libgdx_aliases);
        assert_eq!(spacehaven.required_java, Some(17));

        let fingerprint = Fingerprint {
            appid: 979110,
            profile: Some(spacehaven),
            buildid: Some("23680735".into()),
            main_jar: Some("spacehaven.jar".into()),
            main_class_present: Some(true),
            jre_arch: Some("x86_64".into()),
            libgdx: true,
            ..Fingerprint::default()
        };
        assert!(fingerprint.matches_profile());
        let without_libgdx = Fingerprint {
            libgdx: false,
            ..fingerprint
        };
        assert!(!without_libgdx.matches_profile());

        assert!(profile_for(999).is_none());
        assert_eq!(profile_name(999), "generic-java");
    }

    #[test]
    fn parses_packr_config_json() {
        let dir = std::env::temp_dir().join(format!("nativizer-packr-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(
            dir.join("config.json"),
            r#"{
  "classPath": ["SongsOfSyx.jar"],
  "mainClass": "init.MainLaunchLauncher",
  "useZgcIfSupportedOs": false,
  "vmArgs": ["-Xmx1G"]
}"#,
        )
        .unwrap();
        let config = read_packr_config(&dir).unwrap();
        assert_eq!(config.class_path, vec!["SongsOfSyx.jar"]);
        assert_eq!(
            config.main_class.as_deref(),
            Some("init.MainLaunchLauncher")
        );
        assert_eq!(config.vm_args, vec!["-Xmx1G"]);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn fingerprints_necesse_and_packr_games_without_hardcoding() {
        let root = std::env::temp_dir().join(format!("nativizer-fp-{}", std::process::id()));
        let necesse = root.join("necesse");
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(necesse.join("jre")).unwrap();
        fs::create_dir_all(necesse.join("lib")).unwrap();
        fs::write(
            necesse.join("jre/release"),
            "JAVA_RUNTIME_VERSION=\"17.0.21.1+2\"\nOS_ARCH=\"x86_64\"\n",
        )
        .unwrap();
        fs::write(necesse.join("lib/lwjgl-3.4.1.jar"), []).unwrap();
        fs::write(necesse.join("lib/steamworks4j-1.10.2-FAIR.jar"), []).unwrap();
        tiny_zip(
            &necesse.join("Necesse.jar"),
            &[("StartSteamClient.class", b"class")],
        );
        let fingerprint = fingerprint_game_dir(
            1169040,
            &necesse,
            Some("27112537".into()),
            Some("Necesse".into()),
        )
        .unwrap();
        assert_eq!(fingerprint.launcher, LauncherKind::JavaJar);
        assert_eq!(fingerprint.main_jar.as_deref(), Some("Necesse.jar"));
        assert_eq!(fingerprint.main_class.as_deref(), Some("StartSteamClient"));
        assert!(fingerprint.matches_profile());
        assert!(fingerprint.verified());

        let syx = root.join("syx");
        fs::create_dir_all(syx.join("jre/bin")).unwrap();
        fs::write(syx.join("jre/release"), "JAVA_VERSION=\"21.0.9\"\n").unwrap();
        tiny_elf(&syx.join("jre/bin/java"), 0x3e);
        fs::write(
            syx.join("config.json"),
            r#"{"classPath":["SongsOfSyx.jar"],"mainClass":"init.MainLaunchLauncher","vmArgs":["-Xmx1G"]}"#,
        )
        .unwrap();
        tiny_zip(
            &syx.join("SongsOfSyx.jar"),
            &[
                ("init/MainLaunchLauncher.class", b"class"),
                ("org/lwjgl/opengl/GL.class", b"class"),
            ],
        );
        let fingerprint =
            fingerprint_game_dir(1279600, &syx, Some("21240577".into()), None).unwrap();
        assert_eq!(fingerprint.launcher, LauncherKind::Packr);
        assert_eq!(fingerprint.main_jar.as_deref(), Some("SongsOfSyx.jar"));
        assert_eq!(
            fingerprint.main_class.as_deref(),
            Some("init.MainLaunchLauncher")
        );
        assert!(fingerprint.lwjgl_bundled);
        assert!(fingerprint.matches_profile());
        assert!(fingerprint.packr.is_some());
        assert_eq!(fingerprint.required_java(), Some(21));

        // Unknown app: still inspectable, but never verified.
        let generic = fingerprint_game_dir(999, &syx, Some("1".into()), None).unwrap();
        assert!(generic.profile.is_none());
        assert!(generic.matches_profile());
        assert!(!generic.verified());
        assert_eq!(decision(&generic, Depot::LinuxX86_64, true), "inspect-only");

        let _ = fs::remove_dir_all(&root);
    }

    fn tiny_elf(path: &Path, machine: u16) {
        let mut header = vec![0u8; 20];
        header[0..4].copy_from_slice(b"\x7fELF");
        header[4] = 2;
        header[18..20].copy_from_slice(&machine.to_le_bytes());
        fs::write(path, header).unwrap();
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
