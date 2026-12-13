//! Native and class payload bundles.
//!
//! A *bundle* is one `(name, version, arch)` directory of native libraries
//! and/or classes that a launch needs ahead of the depot. Profiles select
//! bundles by name and version; this module resolves them, stages them into a
//! per-run directory (with name aliases such as `libgdx64.so`) and verifies
//! their architecture. Fetching is an install-time concern
//! (`bin/fetch-payloads.sh`); nothing here touches the network.
//!
//! Layout (first match wins, development overrides first):
//!
//! ```text
//! $NATIVIZER_PAYLOAD_DIR/<name>/<version>/linux-<arch>/
//! $XDG_DATA_HOME/nativizer/payloads/<name>/<version>/linux-<arch>/
//! <exe>/../../payloads/<name>/<version>/linux-<arch>/
//! <repo>/swapper/payloads/<name>/<version>/linux-<arch>/
//! <legacy native-overrides/<name>/<version>/{linux-<arch>,<arch>}>/
//! ```
//!
//! `libs` bundles are copied into `<dest>/libs`; `class-shadow` bundles into
//! `<dest>/patch` (which is prepended to the game's classpath).

use std::env;
use std::fs;
use std::io;
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};

use crate::Fingerprint;

/// How a bundle's version is chosen.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum VersionPin {
    /// A curated version (e.g. Eden ships LibGDX 1.12.1).
    Fixed(&'static str),
    /// Follow the version detected in the depot.
    FromLwjgl,
    FromLibGdx,
}

/// What the bundle contains and where it is staged.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum PayloadKind {
    /// Native libraries: `<dest>/libs`, `java.library.path`, `org.lwjgl.librarypath`.
    Libs,
    /// Java classes/resources: `<dest>/patch`, prepended to `-cp`.
    ClassShadow,
}

/// One bundle a profile needs.
#[derive(Debug, Clone, Copy)]
pub(crate) struct PayloadRef {
    pub(crate) name: &'static str,
    pub(crate) version: VersionPin,
    pub(crate) kind: PayloadKind,
    /// A missing optional bundle is skipped instead of failing the swap.
    pub(crate) optional: bool,
}

impl PayloadRef {
    pub(crate) const fn libs(name: &'static str, version: VersionPin) -> PayloadRef {
        PayloadRef {
            name,
            version,
            kind: PayloadKind::Libs,
            optional: false,
        }
    }

    pub(crate) const fn shadow(
        name: &'static str,
        version: VersionPin,
        optional: bool,
    ) -> PayloadRef {
        PayloadRef {
            name,
            version,
            kind: PayloadKind::ClassShadow,
            optional,
        }
    }
}

pub(crate) const LWJGL_3_3_3: PayloadRef = PayloadRef::libs("lwjgl", VersionPin::Fixed("3.3.3"));
pub(crate) const LWJGL_DETECTED: PayloadRef = PayloadRef::libs("lwjgl", VersionPin::FromLwjgl);
pub(crate) const LIBGDX_1_12_1: PayloadRef =
    PayloadRef::libs("libgdx", VersionPin::Fixed("1.12.1"));
pub(crate) const LIBGDX_DETECTED: PayloadRef = PayloadRef::libs("libgdx", VersionPin::FromLibGdx);
pub(crate) const LIBGDX_MATRIX4_SHADOW: PayloadRef =
    PayloadRef::shadow("libgdx-matrix4-shadow", VersionPin::Fixed("1.12.1"), false);

/// Per-bundle staging rules that are not expressible by file names alone.
struct BundleSpec {
    name: &'static str,
    /// `(source name, alias name)` pairs created while staging.
    aliases: &'static [(&'static str, &'static str)],
    /// At least one of these (after aliases) must be staged.
    required_any: &'static [&'static str],
}

const BUNDLES: &[BundleSpec] = &[
    BundleSpec {
        name: "lwjgl",
        aliases: &[],
        required_any: &["liblwjgl.so"],
    },
    BundleSpec {
        name: "libgdx",
        aliases: &[
            ("libgdxarm64.so", "libgdx64.so"),
            ("libgdx-freetypearm64.so", "libgdx-freetype64.so"),
        ],
        required_any: &["libgdxarm64.so", "libgdx64.so"],
    },
    BundleSpec {
        name: "libgdx-matrix4-shadow",
        aliases: &[],
        required_any: &["com/badlogic/gdx/math/Matrix4.class"],
    },
    BundleSpec {
        name: "lz4",
        aliases: &[],
        required_any: &[],
    },
];

fn spec(name: &str) -> Option<&'static BundleSpec> {
    BUNDLES.iter().find(|bundle| bundle.name == name)
}

/// `aarch64` -> `arm64`, `x86_64` -> `x64` (the names used in payload paths).
pub(crate) fn payload_arch(host_arch: &str) -> &str {
    match host_arch {
        "aarch64" => "arm64",
        "x86_64" => "x64",
        other => other,
    }
}

fn elf_machine_for(host_arch: &str) -> Option<&'static str> {
    match host_arch {
        "aarch64" => Some("aarch64"),
        "x86_64" => Some("x86_64"),
        _ => None,
    }
}

fn data_root() -> PathBuf {
    crate::xdg_path("XDG_DATA_HOME", ".local/share")
}

/// Directories that can contain a `payloads/` tree, most specific first.
fn payload_roots() -> Vec<PathBuf> {
    let mut roots = Vec::new();
    if let Some(dir) = env::var_os("NATIVIZER_PAYLOAD_DIR") {
        roots.push(PathBuf::from(dir));
    }
    roots.push(data_root().join("payloads"));
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            roots.push(dir.join("payloads"));
            roots.push(dir.join("../../payloads"));
        }
    }
    roots.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("payloads"));
    roots
}

/// Legacy `native-overrides/` trees (the pre-payload layout).
fn override_roots() -> Vec<PathBuf> {
    let mut roots = Vec::new();
    roots.push(data_root().join("native-overrides"));
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            roots.push(dir.join("native-overrides"));
            roots.push(dir.join("../../native-overrides"));
        }
    }
    roots.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("native-overrides"));
    roots
}

fn version_candidates(version: &str) -> Vec<&str> {
    let mut versions = vec![version];
    if let Some((base, _)) = version.split_once('-') {
        versions.push(base);
    }
    versions
}

fn arch_dirs(host_arch: &str) -> [String; 2] {
    [
        format!("linux-{}", payload_arch(host_arch)),
        host_arch.to_string(),
    ]
}

/// Finds an installed payload directory for `(name, version, arch)`.
pub(crate) fn find(name: &str, version: &str, host_arch: &str) -> Option<PathBuf> {
    let arch_dirs = arch_dirs(host_arch);
    for root in payload_roots() {
        for version in version_candidates(version) {
            for arch in &arch_dirs {
                let dir = root.join(name).join(version).join(arch);
                if dir.is_dir() {
                    return Some(dir);
                }
            }
        }
    }
    for root in override_roots() {
        for version in version_candidates(version) {
            for arch in &arch_dirs {
                let dir = root.join(name).join(version).join(arch);
                if dir.is_dir() {
                    return Some(dir);
                }
            }
        }
    }
    None
}

/// A Steamworks pair (`libsteamworks4j*.so` + `libsteam_api*.so`).
pub(crate) fn find_steamworks_pair(version: &str, host_arch: &str) -> Option<PathBuf> {
    let dir = find("steamworks4j", version, host_arch)?;
    let has_jni =
        dir.join("libsteamworks4j.so").is_file() || dir.join("libsteamworks4j64.so").is_file();
    let has_api = dir.join("libsteam_api.so").is_file() || dir.join("libsteam_api64.so").is_file();
    (has_jni && has_api).then_some(dir)
}

fn resolve_version(pin: VersionPin, fingerprint: &Fingerprint) -> Option<String> {
    match pin {
        VersionPin::Fixed(version) => Some(version.to_string()),
        VersionPin::FromLwjgl => fingerprint.lwjgl_version.clone(),
        VersionPin::FromLibGdx => fingerprint.libgdx_version.clone(),
    }
}

/// Result of staging the bundles a launch asked for.
#[derive(Debug, Default)]
pub(crate) struct PayloadPlan {
    pub(crate) libs: Option<PathBuf>,
    pub(crate) classpath: Option<PathBuf>,
    pub(crate) facts: Vec<(String, String)>,
}

fn copy_file(from: &Path, to: &Path) -> io::Result<()> {
    if let Some(parent) = to.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::copy(from, to).map(|_| ())
}

fn copy_tree_into(
    from: &Path,
    to: &Path,
    relative: &Path,
    copied: &mut Vec<String>,
) -> io::Result<()> {
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let path = entry.path();
        let name = entry.file_name();
        let dest = to.join(&name);
        let rel = relative.join(&name);
        if path.is_dir() {
            copy_tree_into(&path, &dest, &rel, copied)?;
        } else if path.is_file() {
            if name == "SHA256SUMS" {
                continue;
            }
            copy_file(&path, &dest)?;
            copied.push(rel.to_string_lossy().into_owned());
        }
    }
    Ok(())
}

fn copy_tree(from: &Path, to: &Path) -> io::Result<Vec<String>> {
    let mut copied = Vec::new();
    copy_tree_into(from, to, Path::new(""), &mut copied)?;
    copied.sort();
    copied.dedup();
    Ok(copied)
}

/// Stages `refs` into `<dest>/libs` and/or `<dest>/patch`.
pub(crate) fn stage(
    refs: &[PayloadRef],
    fingerprint: &Fingerprint,
    host_arch: &str,
    dest: &Path,
) -> Result<PayloadPlan, String> {
    let mut plan = PayloadPlan::default();
    for payload in refs {
        let Some(version) = resolve_version(payload.version, fingerprint) else {
            if payload.optional {
                continue;
            }
            return Err(format!("payload-unresolved:{}", payload.name));
        };
        let Some(source) = find(payload.name, &version, host_arch) else {
            if payload.optional {
                continue;
            }
            return Err(format!("payload-missing:{}@{}", payload.name, version));
        };
        let mut staged = Vec::new();
        match payload.kind {
            PayloadKind::Libs => {
                let target = dest.join("libs");
                fs::create_dir_all(&target)
                    .map_err(|err| format!("payload-error:{}:{err}", payload.name))?;
                for entry in fs::read_dir(&source)
                    .map_err(|err| format!("payload-error:{}:{err}", payload.name))?
                {
                    let path = entry
                        .map_err(|err| format!("payload-error:{}:{err}", payload.name))?
                        .path();
                    if path.extension().and_then(|ext| ext.to_str()) != Some("so") {
                        continue;
                    }
                    if let Some(expected) = elf_machine_for(host_arch) {
                        if crate::elf_arch(&path) != Some(expected) {
                            return Err(format!(
                                "payload-wrong-arch:{}:{}",
                                payload.name,
                                path.display()
                            ));
                        }
                    }
                    let name = path
                        .file_name()
                        .map(|name| name.to_string_lossy().into_owned())
                        .unwrap_or_default();
                    copy_file(&path, &target.join(&name))
                        .map_err(|err| format!("payload-error:{}:{err}", payload.name))?;
                    staged.push(name.clone());
                    if let Some(bundle) = spec(payload.name) {
                        for (from, to) in bundle.aliases {
                            if from == &name {
                                copy_file(&path, &target.join(to)).map_err(|err| {
                                    format!("payload-error:{}:{err}", payload.name)
                                })?;
                                staged.push((*to).to_string());
                            }
                        }
                    }
                }
                plan.libs = Some(target);
            }
            PayloadKind::ClassShadow => {
                let target = dest.join("patch");
                fs::create_dir_all(&target)
                    .map_err(|err| format!("payload-error:{}:{err}", payload.name))?;
                staged = copy_tree(&source, &target)
                    .map_err(|err| format!("payload-error:{}:{err}", payload.name))?;
                plan.classpath = Some(target);
            }
        }
        staged.sort();
        staged.dedup();
        if let Some(bundle) = spec(payload.name) {
            if !bundle.required_any.is_empty()
                && !bundle
                    .required_any
                    .iter()
                    .any(|required| staged.iter().any(|name| name == required))
            {
                return Err(format!("payload-incomplete:{}@{}", payload.name, version));
            }
        }
        let key = payload.name.replace('-', "_");
        plan.facts.push((
            format!("payload_{key}_source"),
            source.display().to_string(),
        ));
        plan.facts.push((format!("payload_{key}_version"), version));
        plan.facts
            .push((format!("payload_{key}_staged"), staged.join(",")));
    }
    Ok(plan)
}

/// Creates (or refreshes) the writable working directory a Windows launcher
/// expects, with the depot files exposed as symlinks.
pub(crate) fn prepare_run_root(
    appid: u32,
    game_dir: &Path,
    main_jar: Option<&str>,
) -> io::Result<PathBuf> {
    let root = data_root().join("run").join(appid.to_string());
    fs::create_dir_all(&root)?;
    let mut entries: Vec<&str> = vec!["data", "gamecontrollerdb.txt", "steam_appid.txt"];
    if let Some(jar) = main_jar {
        entries.push(jar);
    }
    for name in entries {
        let source = game_dir.join(name);
        if !source.exists() {
            continue;
        }
        let link = root.join(name);
        if link.is_symlink() || link.exists() {
            let _ = fs::remove_file(&link);
        }
        symlink(&source, &link)?;
    }
    Ok(root)
}

/// Locale properties for `new Locale(language, country)`-style game code.
/// Windows-only Java games often assume Windows always sets both.
pub(crate) fn locale_properties() -> Vec<String> {
    let raw = env::var("LC_ALL")
        .ok()
        .filter(|value| !value.is_empty())
        .or_else(|| env::var("LANG").ok().filter(|value| !value.is_empty()))
        .unwrap_or_else(|| "en_US.UTF-8".to_string());
    let locale = raw.split(['.', '@']).next().unwrap_or("en_US");
    let (language, country) = match locale.split_once('_') {
        Some((language, country)) => (language, country),
        None => (locale, "US"),
    };
    if language.is_empty() || matches!(language, "C" | "POSIX") {
        return vec![
            "-Duser.language=en".to_string(),
            "-Duser.country=US".to_string(),
        ];
    }
    let country = if country.is_empty() { "US" } else { country };
    vec![
        format!("-Duser.language={language}"),
        format!("-Duser.country={country}"),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Mutex, OnceLock};

    fn env_lock() -> std::sync::MutexGuard<'static, ()> {
        static LOCK: OnceLock<Mutex<()>> = OnceLock::new();
        LOCK.get_or_init(|| Mutex::new(()))
            .lock()
            .unwrap_or_else(|err| err.into_inner())
    }

    fn unique_dir(tag: &str) -> PathBuf {
        let dir = env::temp_dir().join(format!("nativizer-payload-{tag}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn tiny_elf(path: &Path, machine: u16) {
        let mut header = vec![0u8; 20];
        header[0..4].copy_from_slice(b"\x7fELF");
        header[4] = 2;
        header[18..20].copy_from_slice(&machine.to_le_bytes());
        fs::write(path, header).unwrap();
    }

    #[test]
    fn maps_arch_names_used_by_payload_directories() {
        assert_eq!(payload_arch("aarch64"), "arm64");
        assert_eq!(payload_arch("x86_64"), "x64");
    }

    #[test]
    fn payload_versions_fall_back_to_the_base_version() {
        assert_eq!(
            version_candidates("1.10.2-FAIR"),
            vec!["1.10.2-FAIR", "1.10.2"]
        );
        assert_eq!(version_candidates("3.3.3"), vec!["3.3.3"]);
    }

    #[test]
    fn stages_libraries_with_aliases_and_checks_the_arch() {
        let _guard = env_lock();
        let root = unique_dir("stage");
        let source = root.join("libgdx/1.12.1/linux-arm64");
        fs::create_dir_all(&source).unwrap();
        tiny_elf(&source.join("libgdxarm64.so"), 0xb7);
        tiny_elf(&source.join("libgdx-freetypearm64.so"), 0xb7);
        fs::write(source.join("README.md"), b"ignored").unwrap();
        env::set_var("NATIVIZER_PAYLOAD_DIR", &root);
        let dest = root.join("dest");
        let plan = stage(&[LIBGDX_1_12_1], &Fingerprint::default(), "aarch64", &dest).unwrap();
        assert_eq!(plan.libs, Some(dest.join("libs")));
        assert!(dest.join("libs/libgdx64.so").is_file());
        assert!(dest.join("libs/libgdx-freetype64.so").is_file());
        assert!(plan
            .facts
            .iter()
            .any(|(key, _)| key == "payload_libgdx_staged"));
        env::remove_var("NATIVIZER_PAYLOAD_DIR");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn rejects_a_payload_for_the_wrong_architecture() {
        let _guard = env_lock();
        let root = unique_dir("wrongarch");
        let source = root.join("lwjgl/3.3.3/linux-arm64");
        fs::create_dir_all(&source).unwrap();
        tiny_elf(&source.join("liblwjgl.so"), 0x3e);
        env::set_var("NATIVIZER_PAYLOAD_DIR", &root);
        let dest = root.join("dest");
        let err = stage(&[LWJGL_3_3_3], &Fingerprint::default(), "aarch64", &dest).unwrap_err();
        assert!(err.starts_with("payload-wrong-arch:lwjgl"));
        env::remove_var("NATIVIZER_PAYLOAD_DIR");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn missing_payloads_are_optional_or_fatal() {
        let _guard = env_lock();
        let root = unique_dir("missing");
        env::set_var("NATIVIZER_PAYLOAD_DIR", &root);
        let dest = root.join("dest");
        let missing = PayloadRef::libs("no-such-bundle", VersionPin::Fixed("0"));
        let err = stage(&[missing], &Fingerprint::default(), "aarch64", &dest).unwrap_err();
        assert!(err.starts_with("payload-missing:no-such-bundle"));
        let optional = PayloadRef {
            optional: true,
            ..missing
        };
        let plan = stage(&[optional], &Fingerprint::default(), "aarch64", &dest).unwrap();
        assert!(plan.libs.is_none());
        env::remove_var("NATIVIZER_PAYLOAD_DIR");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn stages_class_shadows_into_the_patch_directory() {
        let _guard = env_lock();
        let root = unique_dir("shadow");
        let source = root.join("libgdx-matrix4-shadow/1.12.1/linux-arm64");
        fs::create_dir_all(source.join("com/badlogic/gdx/math")).unwrap();
        fs::write(source.join("com/badlogic/gdx/math/Matrix4.class"), b"x").unwrap();
        env::set_var("NATIVIZER_PAYLOAD_DIR", &root);
        let dest = root.join("dest");
        let plan = stage(
            &[LIBGDX_MATRIX4_SHADOW],
            &Fingerprint::default(),
            "aarch64",
            &dest,
        )
        .unwrap();
        assert_eq!(plan.classpath, Some(dest.join("patch")));
        assert!(dest
            .join("patch/com/badlogic/gdx/math/Matrix4.class")
            .is_file());
        env::remove_var("NATIVIZER_PAYLOAD_DIR");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn finds_a_steamworks_pair_only_when_both_libraries_exist() {
        let _guard = env_lock();
        let root = unique_dir("pair");
        let dir = root.join("steamworks4j/1.9.0-osaris/linux-arm64");
        fs::create_dir_all(&dir).unwrap();
        tiny_elf(&dir.join("libsteamworks4j64.so"), 0xb7);
        env::set_var("NATIVIZER_PAYLOAD_DIR", &root);
        assert!(find_steamworks_pair("1.9.0-osaris", "aarch64").is_none());
        tiny_elf(&dir.join("libsteam_api64.so"), 0xb7);
        assert_eq!(
            find_steamworks_pair("1.9.0-osaris", "aarch64"),
            Some(dir.clone())
        );
        env::remove_var("NATIVIZER_PAYLOAD_DIR");
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn creates_a_run_root_with_symlinks_to_the_depot() {
        let _guard = env_lock();
        let base = unique_dir("runroot");
        let depot = base.join("depot");
        fs::create_dir_all(depot.join("data")).unwrap();
        fs::write(depot.join("AlchemistPGjar"), b"jar").unwrap();
        fs::write(depot.join("steam_appid.txt"), b"2570210").unwrap();
        env::set_var("XDG_DATA_HOME", &base);
        let root = prepare_run_root(2570210, &depot, Some("AlchemistPGjar")).unwrap();
        assert_eq!(root, base.join("nativizer/run/2570210"));
        assert!(root.join("data").is_symlink());
        assert!(root.join("AlchemistPGjar").is_symlink());
        assert!(root.join("steam_appid.txt").is_symlink());
        assert!(!root.join("gamecontrollerdb.txt").exists());
        env::remove_var("XDG_DATA_HOME");
        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn locale_properties_cover_windows_style_locale_assumptions() {
        let _guard = env_lock();
        env::set_var("LANG", "de_AT.UTF-8");
        assert_eq!(
            locale_properties(),
            vec!["-Duser.language=de", "-Duser.country=AT"]
        );
        env::set_var("LANG", "C");
        assert_eq!(
            locale_properties(),
            vec!["-Duser.language=en", "-Duser.country=US"]
        );
        env::set_var("LANG", "en");
        assert_eq!(
            locale_properties(),
            vec!["-Duser.language=en", "-Duser.country=US"]
        );
        env::remove_var("LANG");
    }
}
