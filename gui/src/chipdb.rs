// SPDX-License-Identifier: MPL-2.0
//! Chip database packs: the per-family device data (nextpnr chip databases and the IceStorm, Trellis
//! and Oxide bitstream databases) that is installed apart from the application.
//!
//! A full bundle carries every family in `toolchain/share`. An app-only install has none, and the
//! user installs the families they need into [`packs_dir`], either downloaded from the release
//! ([`install_download`]) or from a pack file ([`install_archive`]). A pack is a `.tar.gz` holding one
//! folder with `fpgaflow-db.json` (family and version) and that family's paths, laid out as in
//! `toolchain/share`. Packs are the same for every OS. The release lists them in `fpgaflow-db.json`
//! (file, size, SHA-256) next to the pack files.

use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Packs must have been made from the same release as the application.
pub const DB_VERSION: &str = env!("CARGO_PKG_VERSION");
/// File name of the release's pack list, next to the packs.
pub const INDEX_FILE: &str = "fpgaflow-db.json";
/// File name of the manifest inside a pack.
pub const MANIFEST_FILE: &str = "fpgaflow-db.json";

#[derive(Clone, Copy, PartialEq, Eq, Debug, Hash)]
pub enum Family {
    Ice40,
    Ecp5,
    MachXo,
    Nexus,
}

impl Family {
    pub const ALL: [Family; 4] = [Family::Ice40, Family::Ecp5, Family::MachXo, Family::Nexus];

    /// Short name used in pack file names and on the command line.
    pub fn id(self) -> &'static str {
        match self {
            Family::Ice40 => "ice40",
            Family::Ecp5 => "ecp5",
            Family::MachXo => "machxo",
            Family::Nexus => "nexus",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Family::Ice40 => "iCE40",
            Family::Ecp5 => "ECP5",
            Family::MachXo => "MachXO2/3/3D",
            Family::Nexus => "Nexus",
        }
    }

    /// Accepts the id, the build flow name (`machxo2`) and the label, in any case.
    pub fn parse(s: &str) -> Option<Family> {
        let s = s.trim().to_ascii_lowercase();
        Family::ALL.into_iter().find(|f| {
            s == f.id() || s == f.label().to_ascii_lowercase() || (*f == Family::MachXo && (s == "machxo2" || s == "machxo3"))
        })
    }

    /// The family a build flow (`DeviceRow::flow`) needs.
    pub fn from_flow(flow: &str) -> Option<Family> {
        match flow {
            "ice40" => Some(Family::Ice40),
            "ecp5" => Some(Family::Ecp5),
            "machxo2" => Some(Family::MachXo),
            "nexus" => Some(Family::Nexus),
            _ => None,
        }
    }

    /// nextpnr's chip database folder (`share/nextpnr/<arch>`).
    fn nextpnr_dir(self) -> &'static str {
        match self {
            Family::Ice40 => "nextpnr/ice40",
            Family::Ecp5 => "nextpnr/ecp5",
            Family::MachXo => "nextpnr/machxo2",
            Family::Nexus => "nextpnr/nexus",
        }
    }

    /// The bitstream database folder that marks the family as present.
    fn bitstream_dir(self) -> &'static str {
        match self {
            Family::Ice40 => "icebox",
            Family::Ecp5 => "trellis/database/ECP5",
            Family::MachXo => "trellis/database/MachXO2",
            Family::Nexus => "oxide",
        }
    }

    /// Paths (relative to a share folder) that make up the family's pack.
    pub fn contents(self) -> &'static [&'static str] {
        match self {
            Family::Ice40 => &["icebox", "nextpnr/ice40"],
            Family::Ecp5 => &[
                "trellis/database/ECP5",
                "trellis/database/devices.json",
                "trellis/database/COPYING",
                "trellis/database/README.md",
                "nextpnr/ecp5",
            ],
            Family::MachXo => &[
                "trellis/database/MachXO",
                "trellis/database/MachXO2",
                "trellis/database/MachXO3",
                "trellis/database/MachXO3D",
                "trellis/database/devices.json",
                "trellis/database/COPYING",
                "trellis/database/README.md",
                "nextpnr/machxo2",
            ],
            Family::Nexus => &["oxide", "nextpnr/nexus"],
        }
    }
}

/// Paths that two packs share (the Trellis database files of ECP5 and MachXO).
fn shared_with(fam: Family, path: &str) -> Option<Family> {
    let other = match fam {
        Family::Ecp5 => Family::MachXo,
        Family::MachXo => Family::Ecp5,
        _ => return None,
    };
    other.contents().contains(&path).then_some(other)
}

fn dir_has_files(p: &Path) -> bool {
    fs::read_dir(p).map(|mut d| d.next().is_some()).unwrap_or(false)
}

/// True when `share` holds the family's data. `bundled` is the toolchain's own share folder: a
/// toolchain built before the split has its chip databases inside nextpnr, so there only the
/// bitstream database is required.
pub fn present_in(share: &Path, fam: Family, bundled: bool) -> bool {
    if !share.join(fam.bitstream_dir()).is_dir() {
        return false;
    }
    let np = share.join(fam.nextpnr_dir());
    dir_has_files(&np) || (bundled && !np.exists())
}

/// Where installed packs go: `FPGAFLOW_DB_DIR` when set, else a per-user data folder, one per
/// database version.
pub fn packs_dir() -> PathBuf {
    if let Some(d) = std::env::var_os("FPGAFLOW_DB_DIR").filter(|d| !d.is_empty()) {
        return PathBuf::from(d);
    }
    data_home().join("databases").join(DB_VERSION)
}

fn data_home() -> PathBuf {
    let home = || std::env::var_os("HOME").map(PathBuf::from).unwrap_or_else(std::env::temp_dir);
    if cfg!(windows) {
        std::env::var_os("LOCALAPPDATA")
            .or_else(|| std::env::var_os("APPDATA"))
            .map(PathBuf::from)
            .unwrap_or_else(std::env::temp_dir)
            .join("FPGAFlow Studio")
    } else if cfg!(target_os = "macos") {
        home().join("Library").join("Application Support").join("FPGAFlow Studio")
    } else {
        std::env::var_os("XDG_DATA_HOME")
            .filter(|d| !d.is_empty())
            .map(PathBuf::from)
            .unwrap_or_else(|| home().join(".local").join("share"))
            .join("fpgaflow-studio")
    }
}

/// Where a family's data is: the bundled share folder first, then the installed packs.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Location {
    Bundled(PathBuf),
    Pack(PathBuf),
}

impl Location {
    pub fn share(&self) -> &Path {
        match self {
            Location::Bundled(p) | Location::Pack(p) => p,
        }
    }
}

pub fn locate(bundled_share: Option<&Path>, fam: Family) -> Option<Location> {
    locate_in(bundled_share, &packs_dir(), fam)
}

pub fn locate_in(bundled_share: Option<&Path>, packs: &Path, fam: Family) -> Option<Location> {
    if let Some(b) = bundled_share {
        if present_in(b, fam, true) {
            return Some(Location::Bundled(b.to_path_buf()));
        }
    }
    present_in(packs, fam, false).then(|| Location::Pack(packs.to_path_buf()))
}

/// Folders nextpnr is told to look for chip databases in (`NEXTPNR_CHIPDB_PATH`).
pub fn nextpnr_search_path(bundled_share: &Path) -> Vec<PathBuf> {
    [bundled_share.join("nextpnr"), packs_dir().join("nextpnr")]
        .into_iter()
        .filter(|p| p.is_dir())
        .collect()
}

// ---------------------------------------------------------------------------- install / remove

#[derive(Clone, Debug, PartialEq)]
pub enum Phase {
    /// Bytes received and expected (0 when unknown).
    Downloading(u64, u64),
    Verifying,
    Installing,
}

fn system_tool(name: &str) -> Command {
    #[cfg(windows)]
    {
        // the tar and curl that ship with Windows, not another one first on PATH
        if let Some(root) = std::env::var_os("SystemRoot") {
            let p = PathBuf::from(root).join("System32").join(format!("{name}.exe"));
            if p.is_file() {
                let mut c = Command::new(p);
                c.creation_flags(CREATE_NO_WINDOW);
                return c;
            }
        }
        let mut c = Command::new(name);
        c.creation_flags(CREATE_NO_WINDOW);
        c
    }
    #[cfg(not(windows))]
    Command::new(name)
}

fn short_err(out: &std::process::Output) -> String {
    let e = String::from_utf8_lossy(&out.stderr);
    let e = e.trim();
    if e.is_empty() {
        format!("exit status {}", out.status.code().unwrap_or(-1))
    } else {
        e.lines().last().unwrap_or(e).to_string()
    }
}

#[derive(Debug, PartialEq)]
pub struct Manifest {
    pub family: Family,
    pub version: String,
}

pub fn parse_manifest(text: &str) -> Result<Manifest, String> {
    let v: serde_json::Value = serde_json::from_str(text).map_err(|e| format!("pack manifest is not valid: {e}"))?;
    let fam = v.get("family").and_then(|f| f.as_str()).and_then(Family::parse).ok_or("pack manifest names no known family")?;
    let ver = v.get("version").and_then(|f| f.as_str()).ok_or("pack manifest has no version")?;
    Ok(Manifest { family: fam, version: ver.to_string() })
}

/// Moves `src` onto `dst`, merging folders and replacing files.
fn move_merge(src: &Path, dst: &Path) -> std::io::Result<()> {
    if src.is_dir() {
        if dst.is_file() {
            fs::remove_file(dst)?;
        }
        if !dst.exists() && fs::rename(src, dst).is_ok() {
            return Ok(());
        }
        fs::create_dir_all(dst)?;
        for e in fs::read_dir(src)? {
            let e = e?;
            move_merge(&e.path(), &dst.join(e.file_name()))?;
        }
        Ok(())
    } else {
        if dst.is_dir() {
            fs::remove_dir_all(dst)?;
        } else if dst.exists() {
            fs::remove_file(dst)?;
        }
        if let Some(p) = dst.parent() {
            fs::create_dir_all(p)?;
        }
        if fs::rename(src, dst).is_err() {
            fs::copy(src, dst)?;
        }
        Ok(())
    }
}

fn unique_tmp(parent: &Path, what: &str) -> PathBuf {
    let n = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    parent.join(format!(".{what}-{}-{n}", std::process::id()))
}

/// Installs a pack file into `dest` (normally [`packs_dir`]). `expect` rejects a pack of another family.
pub fn install_archive(archive: &Path, dest: &Path, expect: Option<Family>) -> Result<Family, String> {
    if !archive.is_file() {
        return Err(format!("{} was not found", archive.display()));
    }
    fs::create_dir_all(dest).map_err(|e| format!("cannot create {}: {e}", dest.display()))?;
    let tmp = unique_tmp(dest, "unpack");
    fs::create_dir_all(&tmp).map_err(|e| format!("cannot create {}: {e}", tmp.display()))?;
    let res = install_unpacked(archive, &tmp, dest, expect);
    let _ = fs::remove_dir_all(&tmp);
    res
}

fn install_unpacked(archive: &Path, tmp: &Path, dest: &Path, expect: Option<Family>) -> Result<Family, String> {
    let out = system_tool("tar")
        .arg("-xzf")
        .arg(archive)
        .arg("-C")
        .arg(tmp)
        .stdin(Stdio::null())
        .output()
        .map_err(|e| format!("cannot run tar: {e}"))?;
    if !out.status.success() {
        return Err(format!("{} could not be unpacked: {}", archive.display(), short_err(&out)));
    }
    // the pack's folder: the one holding the manifest (or the archive root)
    let mut top = tmp.to_path_buf();
    if !top.join(MANIFEST_FILE).is_file() {
        let dirs: Vec<PathBuf> = fs::read_dir(tmp).map_err(|e| e.to_string())?.flatten().map(|e| e.path()).filter(|p| p.is_dir()).collect();
        match dirs.as_slice() {
            [d] if d.join(MANIFEST_FILE).is_file() => top = d.clone(),
            _ => return Err(format!("{} is not a LogicRook chip database pack", archive.display())),
        }
    }
    let text = fs::read_to_string(top.join(MANIFEST_FILE)).map_err(|e| e.to_string())?;
    let m = parse_manifest(&text)?;
    if let Some(want) = expect {
        if m.family != want {
            return Err(format!("this is the {} pack, not the {} pack", m.family.label(), want.label()));
        }
    }
    if m.version != DB_VERSION {
        return Err(format!(
            "this pack is for LogicRook Studio {}; this is version {}. Use the pack from the same release.",
            m.version, DB_VERSION
        ));
    }
    if !present_in(&top, m.family, false) {
        return Err(format!("the {} pack is incomplete", m.family.label()));
    }
    for rel in m.family.contents() {
        let src = top.join(rel);
        if src.exists() {
            move_merge(&src, &dest.join(rel)).map_err(|e| format!("cannot install {rel}: {e}"))?;
        }
    }
    let marks = dest.join(".installed");
    let _ = fs::create_dir_all(&marks);
    let _ = fs::write(marks.join(format!("{}.json", m.family.id())), text);
    Ok(m.family)
}

/// Removes an installed pack from `dest`, keeping files another installed pack still uses.
pub fn remove(dest: &Path, fam: Family) -> Result<(), String> {
    for rel in fam.contents() {
        if let Some(other) = shared_with(fam, rel) {
            if present_in(dest, other, false) {
                continue;
            }
        }
        let p = dest.join(rel);
        let r = if p.is_dir() {
            fs::remove_dir_all(&p)
        } else if p.exists() {
            fs::remove_file(&p)
        } else {
            Ok(())
        };
        r.map_err(|e| format!("cannot remove {}: {e}", p.display()))?;
    }
    let _ = fs::remove_file(dest.join(".installed").join(format!("{}.json", fam.id())));
    Ok(())
}

// ---------------------------------------------------------------------------- download

/// One entry of the release's pack list.
#[derive(Clone, Debug, PartialEq)]
pub struct PackInfo {
    pub family: Family,
    pub file: String,
    pub size: u64,
    pub sha256: String,
}

/// Where the release's packs are downloaded from: `FPGAFLOW_DB_URL` at run time, else the address
/// the release build was made with. `None` when neither is set (packs then install from a file).
pub fn download_base() -> Option<String> {
    std::env::var("FPGAFLOW_DB_URL")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .or_else(|| option_env!("FPGAFLOW_DB_URL").map(str::to_string).filter(|s| !s.trim().is_empty()))
        .map(|s| s.trim().trim_end_matches('/').to_string())
}

pub fn parse_index(text: &str) -> Result<Vec<PackInfo>, String> {
    let v: serde_json::Value = serde_json::from_str(text).map_err(|e| format!("the pack list is not valid: {e}"))?;
    let ver = v.get("version").and_then(|x| x.as_str()).unwrap_or("");
    if ver != DB_VERSION {
        return Err(format!("the pack list is for version {ver}, not {DB_VERSION}"));
    }
    let packs = v.get("packs").and_then(|x| x.as_array()).ok_or("the pack list has no packs")?;
    let mut out = Vec::new();
    for p in packs {
        let (Some(fam), Some(file), Some(sha)) = (
            p.get("family").and_then(|x| x.as_str()).and_then(Family::parse),
            p.get("file").and_then(|x| x.as_str()),
            p.get("sha256").and_then(|x| x.as_str()),
        ) else {
            continue;
        };
        if file.contains('/') || file.contains('\\') || file.starts_with('.') {
            continue;
        }
        out.push(PackInfo {
            family: fam,
            file: file.to_string(),
            size: p.get("size").and_then(|x| x.as_u64()).unwrap_or(0),
            sha256: sha.to_ascii_lowercase(),
        });
    }
    Ok(out)
}

fn curl() -> Command {
    let mut c = system_tool("curl");
    c.args(["-fsSL", "--retry", "3", "--connect-timeout", "20"]).stdin(Stdio::null());
    c
}

fn curl_missing(e: std::io::Error) -> String {
    if e.kind() == std::io::ErrorKind::NotFound {
        "curl is not installed; download the pack from the release page and install it from the file".into()
    } else {
        format!("cannot run curl: {e}")
    }
}

/// Downloads the release's pack list.
pub fn fetch_index(base: &str) -> Result<Vec<PackInfo>, String> {
    let out = curl().arg(format!("{base}/{INDEX_FILE}")).output().map_err(curl_missing)?;
    if !out.status.success() {
        return Err(format!("could not get the pack list from {base}: {}", short_err(&out)));
    }
    parse_index(&String::from_utf8_lossy(&out.stdout))
}

/// Downloads, verifies and installs a family's pack into `dest`.
pub fn install_download(fam: Family, dest: &Path, cancel: &AtomicBool, progress: &mut dyn FnMut(Phase)) -> Result<(), String> {
    let base = download_base().ok_or(
        "this build has no download address for chip databases; download the pack from the release page and use Install from file",
    )?;
    let info = fetch_index(&base)?
        .into_iter()
        .find(|p| p.family == fam)
        .ok_or_else(|| format!("the release has no {} pack", fam.label()))?;
    fs::create_dir_all(dest).map_err(|e| format!("cannot create {}: {e}", dest.display()))?;
    let part = unique_tmp(dest, "download");
    let res = download_verified(&base, &info, &part, cancel, progress).and_then(|_| {
        progress(Phase::Installing);
        install_archive(&part, dest, Some(fam)).map(|_| ())
    });
    let _ = fs::remove_file(&part);
    res
}

fn download_verified(base: &str, info: &PackInfo, part: &Path, cancel: &AtomicBool, progress: &mut dyn FnMut(Phase)) -> Result<(), String> {
    let mut child = curl()
        .arg("-o")
        .arg(part)
        .arg(format!("{base}/{}", info.file))
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(curl_missing)?;
    loop {
        if cancel.load(Ordering::Relaxed) {
            let _ = child.kill();
            let _ = child.wait();
            return Err("cancelled".into());
        }
        let done = fs::metadata(part).map(|m| m.len()).unwrap_or(0);
        progress(Phase::Downloading(done, info.size));
        match child.try_wait() {
            Ok(Some(st)) => {
                if !st.success() {
                    let mut e = String::new();
                    if let Some(mut s) = child.stderr.take() {
                        let _ = s.read_to_string(&mut e);
                    }
                    let e = e.trim().lines().last().unwrap_or("").to_string();
                    return Err(format!("download of {} failed: {}", info.file, if e.is_empty() { st.to_string() } else { e }));
                }
                break;
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(150)),
            Err(e) => return Err(e.to_string()),
        }
    }
    progress(Phase::Verifying);
    let got = sha256_file(part).map_err(|e| e.to_string())?;
    if got != info.sha256 {
        return Err(format!("{} is damaged (SHA-256 does not match); try again", info.file));
    }
    Ok(())
}

// ---------------------------------------------------------------------------- SHA-256

use sha2::{Digest, Sha256};

pub fn sha256_hex(data: &[u8]) -> String {
    format!("{:x}", Sha256::digest(data))
}

pub fn sha256_file(path: &Path) -> std::io::Result<String> {
    let mut file = fs::File::open(path)?;
    let mut digest = Sha256::new();
    let mut buf = vec![0u8; 64 * 1024];
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 { break; }
        digest.update(&buf[..n]);
    }
    Ok(format!("{:x}", digest.finalize()))
}

/// "123 MB" style size.
pub fn fmt_size(bytes: u64) -> String {
    let mb = bytes as f64 / 1_048_576.0;
    if mb >= 1024.0 {
        format!("{:.1} GB", mb / 1024.0)
    } else if mb >= 10.0 {
        format!("{mb:.0} MB")
    } else {
        format!("{mb:.1} MB")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha256_known_vectors() {
        assert_eq!(sha256_hex(b""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
        assert_eq!(sha256_hex(b"abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
        assert_eq!(
            sha256_hex(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"),
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"
        );
        let mut s = Sha256::new();
        for _ in 0..1000 {
            s.update(&[b'a'; 1000]);
        }
        assert_eq!(format!("{:x}", s.finalize()), "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
    }

    #[test]
    fn family_names() {
        assert_eq!(Family::parse("MachXO2"), Some(Family::MachXo));
        assert_eq!(Family::parse("ice40"), Some(Family::Ice40));
        assert_eq!(Family::parse("machxo2/3/3d"), Some(Family::MachXo));
        assert_eq!(Family::parse("xc7"), None);
        assert_eq!(Family::from_flow("machxo2"), Some(Family::MachXo));
    }

    #[test]
    fn index_parsing_rejects_other_versions_and_paths() {
        let ok = format!(
            r#"{{"version":"{DB_VERSION}","packs":[{{"family":"ice40","file":"fpgaflow-db-ice40.tar.gz","size":5,"sha256":"AB"}},{{"family":"nexus","file":"../x","sha256":"cd"}}]}}"#
        );
        let v = parse_index(&ok).unwrap();
        assert_eq!(v.len(), 1);
        assert_eq!(v[0].family, Family::Ice40);
        assert_eq!(v[0].sha256, "ab");
        assert!(parse_index(r#"{"version":"0.0.1","packs":[]}"#).is_err());
    }

    fn touch(p: &Path) {
        fs::create_dir_all(p.parent().unwrap()).unwrap();
        fs::write(p, b"x").unwrap();
    }

    #[test]
    fn presence_and_shared_removal() {
        let d = std::env::temp_dir().join(format!("fpgaflow_chipdb_test_{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        // a bundle from before the split: bitstream database only, chip databases inside nextpnr
        fs::create_dir_all(d.join("old/icebox")).unwrap();
        assert!(present_in(&d.join("old"), Family::Ice40, true));
        assert!(!present_in(&d.join("old"), Family::Ice40, false));
        // installed packs: ECP5 and MachXO share the Trellis top-level files
        let p = d.join("packs");
        for f in [Family::Ecp5, Family::MachXo] {
            touch(&p.join(f.bitstream_dir()).join("tile.json"));
            touch(&p.join(f.nextpnr_dir()).join("chipdb-x.bin"));
        }
        touch(&p.join("trellis/database/devices.json"));
        assert!(present_in(&p, Family::Ecp5, false) && present_in(&p, Family::MachXo, false));
        assert_eq!(locate_in(None, &p, Family::Ecp5), Some(Location::Pack(p.clone())));
        remove(&p, Family::Ecp5).unwrap();
        assert!(!present_in(&p, Family::Ecp5, false));
        assert!(present_in(&p, Family::MachXo, false));
        assert!(p.join("trellis/database/devices.json").is_file(), "MachXO still needs devices.json");
        remove(&p, Family::MachXo).unwrap();
        assert!(!p.join("trellis/database/devices.json").exists());
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn install_from_a_pack_file() {
        let d = std::env::temp_dir().join(format!("fpgaflow_chipdb_pack_{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        let src = d.join("src").join("fpgaflow-db-nexus");
        touch(&src.join("oxide/LIFCL/tiles.json"));
        touch(&src.join("nextpnr/nexus/chipdb-LIFCL.bin"));
        fs::write(src.join(MANIFEST_FILE), format!(r#"{{"family":"nexus","version":"{DB_VERSION}"}}"#)).unwrap();
        let archive = d.join("nexus.tar.gz");
        let st = system_tool("tar").arg("-czf").arg(&archive).arg("-C").arg(d.join("src")).arg("fpgaflow-db-nexus").status().unwrap();
        assert!(st.success());
        let dest = d.join("dest");
        assert!(install_archive(&archive, &dest, Some(Family::Ice40)).unwrap_err().contains("Nexus pack"));
        assert_eq!(install_archive(&archive, &dest, None).unwrap(), Family::Nexus);
        assert!(present_in(&dest, Family::Nexus, false));
        // installing again replaces what is there
        assert_eq!(install_archive(&archive, &dest, Some(Family::Nexus)).unwrap(), Family::Nexus);
        let _ = fs::remove_dir_all(&d);
    }
}
