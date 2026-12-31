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
use std::io::{self, Read, Write};
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::OnceLock;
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
    if share.as_os_str().is_empty() || !share.join(fam.bitstream_dir()).is_dir() {
        return false;
    }
    let np = share.join(fam.nextpnr_dir());
    dir_has_files(&np) || (bundled && !np.exists())
}

/// Resolves the trusted absolute folder for installed chip database packs: `FPGAFLOW_DB_DIR` when
/// explicitly set, otherwise a per-user data folder (`<data_home>/databases/<DB_VERSION>`).
/// Returns an error if `FPGAFLOW_DB_DIR` is relative, contains `..`/control chars, or traverses a
/// symbolic link, or if no trusted per-user data directory is available (never silently redirects
/// to the default user directory or falls back to `/tmp`).
pub fn packs_dir() -> Result<PathBuf, String> {
    if let Some(d) = std::env::var_os("FPGAFLOW_DB_DIR").filter(|d| !d.is_empty()) {
        let p = PathBuf::from(d);
        if !is_trusted_absolute_env_path(&p) {
            return Err("FPGAFLOW_DB_DIR must be an absolute path without '..' or control characters".into());
        }
        crate::packs::check_storage_dir_safe(&p, "FPGAFLOW_DB_DIR")?;
        return Ok(p);
    }
    let home = trusted_data_home().ok_or(
        "cannot determine a trusted per-user data directory for chip databases (HOME / %LOCALAPPDATA% / XDG_DATA_HOME is not set to an absolute path)",
    )?;
    let p = home.join("databases").join(DB_VERSION);
    crate::packs::check_storage_dir_safe(&p, "chip database directory")?;
    Ok(p)
}

pub(crate) fn is_trusted_absolute_env_path(p: &Path) -> bool {
    let raw = p.to_string_lossy();
    !raw.trim().is_empty()
        && !raw.contains('\0')
        && !raw.chars().any(|c| c.is_control())
        && p.is_absolute()
        && !p.components().any(|c| matches!(c, Component::ParentDir))
}

/// Per-user data folder, returning `None` if no trusted absolute user home/data env var is set.
/// Never falls back to a shared temp directory (`/tmp`).
pub(crate) fn trusted_data_home() -> Option<PathBuf> {
    let env_dir = |name: &str| {
        std::env::var_os(name)
            .filter(|d| !d.is_empty())
            .map(PathBuf::from)
            .filter(|p| is_trusted_absolute_env_path(p))
    };
    if cfg!(windows) {
        env_dir("LOCALAPPDATA")
            .or_else(|| env_dir("APPDATA"))
            .map(|p| p.join("FPGAFlow Studio"))
    } else if cfg!(target_os = "macos") {
        env_dir("HOME").map(|h| h.join("Library").join("Application Support").join("FPGAFlow Studio"))
    } else {
        env_dir("XDG_DATA_HOME")
            .or_else(|| env_dir("HOME").map(|h| h.join(".local").join("share")))
            .map(|p| p.join("fpgaflow-studio"))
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
    if let Some(b) = bundled_share {
        if present_in(b, fam, true) {
            return Some(Location::Bundled(b.to_path_buf()));
        }
    }
    let packs = packs_dir().ok()?;
    present_in(&packs, fam, false).then_some(Location::Pack(packs))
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
    let mut out = Vec::new();
    let bundled = bundled_share.join("nextpnr");
    if bundled.is_dir() {
        out.push(bundled);
    }
    if let Ok(packs) = packs_dir() {
        let p = packs.join("nextpnr");
        if p.is_dir() {
            out.push(p);
        }
    }
    out
}

// ---------------------------------------------------------------------------- install / remove

#[derive(Clone, Debug, PartialEq)]
pub enum Phase {
    /// Bytes received and expected (0 when unknown).
    Downloading(u64, u64),
    Verifying,
    Installing,
}

pub(crate) fn system_tool(name: &str) -> Command {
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

/// The error line of a curl run. After a certificate error curl also prints general advice.
pub(crate) fn short_err(stderr: &str, status: std::process::ExitStatus) -> String {
    let lines = || stderr.trim().lines();
    match lines().rev().find(|l| l.starts_with("curl:")).or_else(|| lines().last()) {
        Some(line) => line.to_string(),
        None => status.to_string(),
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

/// Maximum downloaded pack archive size (512 MiB; largest release pack is ~212 MiB).
pub(crate) const MAX_DOWNLOAD_BYTES: u64 = 512 * 1024 * 1024;
/// Maximum unpacked bytes across all entries of a single chip database pack (4 GiB).
pub(crate) const MAX_UNPACKED_BYTES: u64 = 4 * 1024 * 1024 * 1024;
/// Maximum size of any single file inside a chip database pack (1 GiB).
const MAX_ENTRY_BYTES: u64 = 1024 * 1024 * 1024;
/// Maximum number of entries in a single chip database pack.
const MAX_TAR_ENTRIES: usize = 200_000;
/// Maximum size of a PAX or GNU long-name metadata header.
const MAX_META_BYTES: u64 = 64 * 1024;

/// Deletes a file, a folder or a link, but never what a link points to.
pub(crate) fn delete(p: &Path) -> io::Result<()> {
    match fs::symlink_metadata(p) {
        // Windows deletes a folder link as a folder
        Ok(meta) if meta.file_type().is_symlink() => fs::remove_file(p).or_else(|_| fs::remove_dir(p)),
        Ok(meta) if meta.is_dir() => fs::remove_dir_all(p),
        Ok(_) => fs::remove_file(p),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(e) => Err(e),
    }
}

/// Moves `src` onto `dst`, merging folders and replacing files. A link inside the pack is refused.
/// A folder link at the destination is the user's own (a family kept on another drive): the files go
/// through it.
pub(crate) fn move_merge(src: &Path, dst: &Path) -> io::Result<()> {
    let src_meta = fs::symlink_metadata(src)?;
    if src_meta.file_type().is_symlink() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("refusing to install symbolic link {}", src.display()),
        ));
    }
    if src_meta.is_dir() {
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
    } else if src_meta.is_file() {
        delete(dst)?;
        if let Some(p) = dst.parent() {
            fs::create_dir_all(p)?;
        }
        if fs::rename(src, dst).is_err() {
            fs::copy(src, dst)?;
        }
        Ok(())
    } else {
        Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("refusing to install non-regular entry {}", src.display()),
        ))
    }
}

fn crc32_table() -> &'static [u32; 256] {
    static TABLE: OnceLock<[u32; 256]> = OnceLock::new();
    TABLE.get_or_init(|| {
        let mut t = [0u32; 256];
        for i in 0..256 {
            let mut c = i as u32;
            for _ in 0..8 {
                c = if c & 1 != 0 { (c >> 1) ^ 0xEDB8_8320 } else { c >> 1 };
            }
            t[i] = c;
        }
        t
    })
}

fn crc32_update(mut crc: u32, data: &[u8]) -> u32 {
    let t = crc32_table();
    crc = !crc;
    for &b in data {
        crc = (crc >> 8) ^ t[((crc ^ b as u32) & 0xff) as usize];
    }
    !crc
}

/// Validates a tar entry path strictly before any directory or file creation.
/// Returns `Ok(None)` for a benign root directory marker (`"."` / `"./"`) on directories.
fn validate_tar_path(raw: &str, is_dir: bool) -> Result<Option<PathBuf>, String> {
    if raw.is_empty() || raw.contains('\0') || raw.chars().any(|c| c.is_control()) {
        return Err("archive contains an invalid entry path".into());
    }
    if raw.starts_with('/') || raw.starts_with('\\') || raw.contains('\\') || raw.contains(':') {
        return Err(format!("archive entry '{}' uses an absolute, backslash, or colon path", raw));
    }
    let trimmed = raw.trim_end_matches('/');
    let mut out = PathBuf::new();
    for seg in trimmed.split('/') {
        if seg.is_empty() || seg == "." {
            continue;
        }
        if seg == ".." {
            return Err(format!("archive entry '{}' escapes the extraction directory", raw));
        }
        out.push(seg);
    }
    if out.as_os_str().is_empty() {
        if is_dir {
            return Ok(None);
        }
        return Err(format!("archive entry '{}' has an empty file path", raw));
    }
    for comp in out.components() {
        if !matches!(comp, Component::Normal(_)) {
            return Err(format!("archive entry '{}' is not a safe relative path", raw));
        }
    }
    Ok(Some(out))
}

fn parse_tar_octal_or_base256(field: &[u8]) -> Result<u64, String> {
    if field.is_empty() {
        return Ok(0);
    }
    if field[0] & 0x80 != 0 {
        if field[0] & 0x40 != 0 {
            return Err("archive contains a negative tar size".into());
        }
        let mut val = (field[0] & 0x7f) as u64;
        for &b in &field[1..] {
            val = val
                .checked_shl(8)
                .and_then(|v| v.checked_add(b as u64))
                .ok_or("archive entry size overflows u64")?;
        }
        return Ok(val);
    }
    let s = std::str::from_utf8(field)
        .map_err(|_| "archive header has non-UTF8 numeric field")?
        .trim_matches(|c: char| c == '\0' || c.is_ascii_whitespace());
    if s.is_empty() {
        return Ok(0);
    }
    u64::from_str_radix(s, 8).map_err(|_| format!("invalid octal field '{s}' in tar header"))
}

fn parse_tar_str(field: &[u8]) -> Result<&str, String> {
    let end = field.iter().position(|&b| b == 0).unwrap_or(field.len());
    std::str::from_utf8(&field[..end]).map_err(|_| "archive header has non-UTF8 text".into())
}

fn verify_tar_checksum(hdr: &[u8; 512]) -> Result<(), String> {
    let expected = parse_tar_octal_or_base256(&hdr[148..156])?;
    let mut unsigned_sum = 0u64;
    let mut signed_sum = 0i64;
    for (i, &b) in hdr.iter().enumerate() {
        let v = if (148..156).contains(&i) { b' ' } else { b };
        unsigned_sum += v as u64;
        signed_sum += (v as i8) as i64;
    }
    if unsigned_sum == expected || (signed_sum >= 0 && signed_sum as u64 == expected) {
        Ok(())
    } else {
        Err("corrupted tar header checksum".into())
    }
}

#[derive(Default)]
struct PaxAttrs {
    path: Option<String>,
    size: Option<u64>,
}

fn parse_pax_records(data: &[u8], out: &mut PaxAttrs) -> Result<(), String> {
    let mut i = 0;
    while i < data.len() {
        let sp = data[i..]
            .iter()
            .position(|&b| b == b' ')
            .ok_or("malformed PAX header")?;
        let len: usize = std::str::from_utf8(&data[i..i + sp])
            .map_err(|_| "malformed PAX length")?
            .parse()
            .map_err(|_| "malformed PAX length")?;
        if len < sp + 2 || len > data.len() - i {
            return Err("malformed PAX record length".into());
        }
        let body = &data[i + sp + 1..i + len];
        let body = body.strip_suffix(b"\n").unwrap_or(body);
        if let Some(eq) = body.iter().position(|&b| b == b'=') {
            let key = std::str::from_utf8(&body[..eq]).map_err(|_| "non-UTF8 PAX key")?;
            let val = std::str::from_utf8(&body[eq + 1..]).map_err(|_| "non-UTF8 PAX value")?;
            match key {
                "path" => out.path = Some(val.to_string()),
                "size" => {
                    out.size = Some(val.parse::<u64>().map_err(|_| "invalid PAX size")?);
                }
                "linkpath" => {
                    return Err("archive contains a link entry, which is not allowed".into());
                }
                _ => {}
            }
        }
        i += len;
    }
    Ok(())
}

enum TarState {
    Header { buf: [u8; 512], filled: usize, zero_blocks: u8 },
    FileData { file: io::BufWriter<fs::File>, remaining: u64, pad: usize },
    MetaData { kind: u8, buf: Vec<u8>, remaining: usize, pad: usize },
    Pad { remaining: usize },
}

struct TarExtractor {
    dest: PathBuf,
    state: TarState,
    pax_global: PaxAttrs,
    pax_next: PaxAttrs,
    gnu_long_name: Option<String>,
    entries: usize,
    total_bytes: u64,
    max_total_bytes: u64,
}

impl TarExtractor {
    fn new(dest: PathBuf, max_total_bytes: u64) -> Self {
        Self {
            dest,
            state: TarState::Header { buf: [0u8; 512], filled: 0, zero_blocks: 0 },
            pax_global: PaxAttrs::default(),
            pax_next: PaxAttrs::default(),
            gnu_long_name: None,
            entries: 0,
            total_bytes: 0,
            max_total_bytes,
        }
    }

    fn feed(&mut self, mut chunk: &[u8]) -> Result<(), String> {
        while !chunk.is_empty() {
            match &mut self.state {
                TarState::Header { buf, filled, zero_blocks } => {
                    let take = (512 - *filled).min(chunk.len());
                    buf[*filled..*filled + take].copy_from_slice(&chunk[..take]);
                    *filled += take;
                    chunk = &chunk[take..];
                    if *filled == 512 {
                        let hdr = *buf;
                        *filled = 0;
                        if hdr.iter().all(|&b| b == 0) {
                            *zero_blocks = zero_blocks.saturating_add(1);
                            continue;
                        }
                        if *zero_blocks >= 2 {
                            // Trailing garbage after end-of-archive blocks; ignore if zero only
                            return Err("unexpected data after tar end-of-archive marker".into());
                        }
                        *zero_blocks = 0;
                        self.handle_header(&hdr)?;
                    }
                }
                TarState::FileData { file, remaining, pad } => {
                    let take = (*remaining).min(chunk.len() as u64) as usize;
                    file.write_all(&chunk[..take])
                        .map_err(|e| format!("cannot write extracted file: {e}"))?;
                    *remaining -= take as u64;
                    chunk = &chunk[take..];
                    if *remaining == 0 {
                        file.flush().map_err(|e| format!("cannot flush extracted file: {e}"))?;
                        let pad_rem = *pad;
                        self.state = if pad_rem > 0 {
                            TarState::Pad { remaining: pad_rem }
                        } else {
                            TarState::Header { buf: [0u8; 512], filled: 0, zero_blocks: 0 }
                        };
                    }
                }
                TarState::MetaData { kind, buf, remaining, pad } => {
                    let take = (*remaining).min(chunk.len());
                    buf.extend_from_slice(&chunk[..take]);
                    *remaining -= take;
                    chunk = &chunk[take..];
                    if *remaining == 0 {
                        let k = *kind;
                        let data = std::mem::take(buf);
                        let pad_rem = *pad;
                        match k {
                            b'x' => parse_pax_records(&data, &mut self.pax_next)?,
                            b'g' => parse_pax_records(&data, &mut self.pax_global)?,
                            b'L' => {
                                let trimmed = data.strip_suffix(b"\0").unwrap_or(&data);
                                let s = std::str::from_utf8(trimmed)
                                    .map_err(|_| "archive contains non-UTF8 GNU long path")?;
                                self.gnu_long_name = Some(s.to_string());
                            }
                            _ => unreachable!(),
                        }
                        self.state = if pad_rem > 0 {
                            TarState::Pad { remaining: pad_rem }
                        } else {
                            TarState::Header { buf: [0u8; 512], filled: 0, zero_blocks: 0 }
                        };
                    }
                }
                TarState::Pad { remaining } => {
                    let take = (*remaining).min(chunk.len());
                    *remaining -= take;
                    chunk = &chunk[take..];
                    if *remaining == 0 {
                        self.state = TarState::Header { buf: [0u8; 512], filled: 0, zero_blocks: 0 };
                    }
                }
            }
        }
        Ok(())
    }

    fn handle_header(&mut self, hdr: &[u8; 512]) -> Result<(), String> {
        verify_tar_checksum(hdr)?;
        let typeflag = hdr[156];
        let hdr_size = parse_tar_octal_or_base256(&hdr[124..136])?;
        let pad = ((512 - (hdr_size % 512)) % 512) as usize;
        match typeflag {
            b'x' | b'g' | b'L' => {
                if hdr_size > MAX_META_BYTES {
                    return Err("archive metadata header exceeds size limit".into());
                }
                let size = hdr_size as usize;
                if size == 0 {
                    return Ok(());
                }
                self.state = TarState::MetaData {
                    kind: typeflag,
                    buf: Vec::with_capacity(size),
                    remaining: size,
                    pad,
                };
                return Ok(());
            }
            b'2' => return Err("archive contains a symbolic link, which is not allowed".into()),
            b'1' => return Err("archive contains a hard link, which is not allowed".into()),
            b'K' => return Err("archive contains a link entry, which is not allowed".into()),
            b'3' | b'4' | b'6' => {
                return Err("archive contains a device or FIFO entry, which is not allowed".into())
            }
            b'0' | 0 | b'5' => {}
            other => {
                return Err(format!(
                    "archive contains unsupported tar entry type 0x{other:02x}"
                ))
            }
        }

        // Also reject any linkname populated on a regular/dir header.
        if !parse_tar_str(&hdr[157..257])?.is_empty() {
            return Err("archive contains an unexpected link target".into());
        }

        let pax = std::mem::take(&mut self.pax_next);
        let gnu = self.gnu_long_name.take();
        let size = pax.size.or(self.pax_global.size).unwrap_or(hdr_size);
        let pad = ((512 - (size % 512)) % 512) as usize;

        let raw_path = if let Some(p) = pax.path {
            p
        } else if let Some(p) = gnu {
            p
        } else if let Some(p) = &self.pax_global.path {
            p.clone()
        } else {
            let name = parse_tar_str(&hdr[0..100])?;
            let is_ustar = hdr[257..262] == *b"ustar";
            let prefix = if is_ustar { parse_tar_str(&hdr[345..500])? } else { "" };
            if prefix.is_empty() {
                name.to_string()
            } else {
                format!("{prefix}/{name}")
            }
        };

        self.entries += 1;
        if self.entries > MAX_TAR_ENTRIES {
            return Err("archive exceeds maximum allowed entry count".into());
        }

        let is_dir = typeflag == b'5' || (typeflag == 0 && raw_path.ends_with('/'));
        let rel = validate_tar_path(&raw_path, is_dir)?;

        if is_dir {
            if size != 0 {
                return Err("directory tar entry has non-zero size".into());
            }
            if let Some(rel) = rel {
                fs::create_dir_all(self.dest.join(rel))
                    .map_err(|e| format!("cannot create extracted directory: {e}"))?;
            }
            return Ok(());
        }

        let Some(rel) = rel else {
            return Err("archive regular file has an empty path".into());
        };
        if size > MAX_ENTRY_BYTES {
            return Err(format!("archive file '{}' exceeds maximum file size", raw_path));
        }
        self.total_bytes = self
            .total_bytes
            .checked_add(size)
            .filter(|&n| n <= self.max_total_bytes)
            .ok_or("archive exceeds maximum unpacked size limit")?;

        let target = self.dest.join(rel);
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("cannot create parent directory: {e}"))?;
        }
        if let Ok(meta) = fs::symlink_metadata(&target) {
            if meta.file_type().is_symlink() || meta.is_dir() {
                return Err(format!("archive entry '{}' conflicts with an existing path", raw_path));
            }
        }
        let file = fs::File::create(&target)
            .map_err(|e| format!("cannot create extracted file '{}': {e}", raw_path))?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = parse_tar_octal_or_base256(&hdr[100..108])?;
            // Preserve execute bits for tool binaries while stripping setuid/setgid/sticky/world-write.
            let safe_mode = ((mode as u32) & 0o755) | 0o600;
            file.set_permissions(fs::Permissions::from_mode(safe_mode))
                .map_err(|e| format!("cannot set permissions on extracted file '{}': {e}", raw_path))?;
        }
        if size > 0 {
            self.state = TarState::FileData {
                file: io::BufWriter::with_capacity(64 * 1024, file),
                remaining: size,
                pad,
            };
        }
        Ok(())
    }

    fn finish(self) -> Result<(), String> {
        match self.state {
            // a whole archive ends with zero blocks
            TarState::Header { filled: 0, zero_blocks: 1.., .. } => Ok(()),
            _ => Err("truncated tar archive".into()),
        }
    }
}

// ---------------------------------------------------------------------------- pure-Rust RFC 1952 + RFC 1951 gzip/DEFLATE

struct BitReader<R> {
    reader: R,
    in_buf: Vec<u8>,
    pos: usize,
    end: usize,
    buf: u64,
    bits: u32,
}

impl<R: Read> BitReader<R> {
    fn new(reader: R) -> Self {
        Self {
            reader,
            in_buf: vec![0u8; 64 * 1024],
            pos: 0,
            end: 0,
            buf: 0,
            bits: 0,
        }
    }

    fn next_raw_byte(&mut self) -> Result<Option<u8>, String> {
        if self.pos == self.end {
            self.pos = 0;
            self.end = self
                .reader
                .read(&mut self.in_buf)
                .map_err(|e| format!("cannot read archive: {e}"))?;
            if self.end == 0 {
                return Ok(None);
            }
        }
        let b = self.in_buf[self.pos];
        self.pos += 1;
        Ok(Some(b))
    }

    fn fill_up_to(&mut self, n: u32) -> Result<(), String> {
        while self.bits < n {
            let Some(b) = self.next_raw_byte()? else {
                break;
            };
            self.buf |= (b as u64) << self.bits;
            self.bits += 8;
        }
        Ok(())
    }

    fn read_bits(&mut self, n: u32) -> Result<u32, String> {
        if n == 0 {
            return Ok(0);
        }
        self.fill_up_to(n)?;
        if self.bits < n {
            return Err("unexpected end of compressed archive".into());
        }
        let v = (self.buf & ((1u64 << n) - 1)) as u32;
        self.buf >>= n;
        self.bits -= n;
        Ok(v)
    }

    fn align_byte(&mut self) {
        let drop = self.bits & 7;
        self.buf >>= drop;
        self.bits -= drop;
    }

    fn read_byte_aligned(&mut self) -> Result<Option<u8>, String> {
        if self.bits >= 8 {
            let b = (self.buf & 0xff) as u8;
            self.buf >>= 8;
            self.bits -= 8;
            return Ok(Some(b));
        }
        self.next_raw_byte()
    }

    fn read_exact_aligned(&mut self, mut out: &mut [u8]) -> Result<(), String> {
        while !out.is_empty() && self.bits >= 8 {
            out[0] = (self.buf & 0xff) as u8;
            self.buf >>= 8;
            self.bits -= 8;
            out = &mut out[1..];
        }
        while !out.is_empty() {
            if self.pos == self.end {
                self.pos = 0;
                self.end = self
                    .reader
                    .read(&mut self.in_buf)
                    .map_err(|e| format!("cannot read archive: {e}"))?;
                if self.end == 0 {
                    return Err("unexpected end of compressed archive".into());
                }
            }
            let take = (self.end - self.pos).min(out.len());
            out[..take].copy_from_slice(&self.in_buf[self.pos..self.pos + take]);
            self.pos += take;
            out = &mut out[take..];
        }
        Ok(())
    }
}

const HUFF_MAX_BITS: usize = 15;
const HUFF_FAST_BITS: usize = 9;

struct HuffTable {
    fast: [(u16, u8); 1 << HUFF_FAST_BITS],
    counts: [u16; HUFF_MAX_BITS + 1],
    symbols: Vec<u16>,
}

impl HuffTable {
    fn build(lengths: &[u8]) -> Result<Self, String> {
        let mut counts = [0u16; HUFF_MAX_BITS + 1];
        for &l in lengths {
            if l as usize > HUFF_MAX_BITS {
                return Err("invalid Huffman code length".into());
            }
            if l > 0 {
                counts[l as usize] += 1;
            }
        }
        let mut left = 1i32;
        for len in 1..=HUFF_MAX_BITS {
            left = (left << 1) - counts[len] as i32;
            if left < 0 {
                return Err("over-subscribed Huffman tree".into());
            }
        }
        let mut offsets = [0u16; HUFF_MAX_BITS + 1];
        let mut total = 0u16;
        for len in 1..=HUFF_MAX_BITS {
            offsets[len] = total;
            total += counts[len];
        }
        let mut symbols = vec![0u16; total as usize];
        let mut next = offsets;
        for (sym, &l) in lengths.iter().enumerate() {
            if l > 0 {
                let idx = next[l as usize] as usize;
                symbols[idx] = sym as u16;
                next[l as usize] += 1;
            }
        }
        let mut fast = [(0u16, 0u8); 1 << HUFF_FAST_BITS];
        let mut code = 0u32;
        let mut idx = 0usize;
        for len in 1..=HUFF_FAST_BITS {
            let count = counts[len] as usize;
            for _ in 0..count {
                let sym = symbols[idx];
                idx += 1;
                let rev = (code.reverse_bits() >> (32 - len)) as usize;
                let step = 1usize << len;
                let mut slot = rev;
                while slot < fast.len() {
                    fast[slot] = (sym, len as u8);
                    slot += step;
                }
                code += 1;
            }
            code <<= 1;
        }
        Ok(Self { fast, counts, symbols })
    }

    fn decode<R: Read>(&self, br: &mut BitReader<R>) -> Result<u16, String> {
        br.fill_up_to(HUFF_FAST_BITS as u32)?;
        let (sym, len) = self.fast[(br.buf & ((1 << HUFF_FAST_BITS) - 1)) as usize];
        if len != 0 && br.bits >= len as u32 {
            br.buf >>= len;
            br.bits -= len as u32;
            return Ok(sym);
        }
        let mut code = 0i32;
        let mut first = 0i32;
        let mut index = 0usize;
        for l in 1..=HUFF_MAX_BITS {
            code |= br.read_bits(1)? as i32;
            let count = self.counts[l] as i32;
            if code - count < first {
                return Ok(self.symbols[index + (code - first) as usize]);
            }
            index += count as usize;
            first = (first + count) << 1;
            code <<= 1;
        }
        Err("invalid Huffman code in gzip stream".into())
    }
}

fn fixed_huffman() -> (&'static HuffTable, &'static HuffTable) {
    static TABLES: OnceLock<(HuffTable, HuffTable)> = OnceLock::new();
    let (lit, dist) = TABLES.get_or_init(|| {
        let mut lit_len = [0u8; 288];
        lit_len[..144].fill(8);
        lit_len[144..256].fill(9);
        lit_len[256..280].fill(7);
        lit_len[280..288].fill(8);
        let dist_len = [5u8; 32];
        (
            HuffTable::build(&lit_len).expect("valid fixed literal table"),
            HuffTable::build(&dist_len).expect("valid fixed distance table"),
        )
    });
    (lit, dist)
}

fn read_dynamic_huffman<R: Read>(br: &mut BitReader<R>) -> Result<(HuffTable, HuffTable), String> {
    const ORDER: [usize; 19] = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15];
    let hlit = br.read_bits(5)? as usize + 257;
    let hdist = br.read_bits(5)? as usize + 1;
    let hclen = br.read_bits(4)? as usize + 4;
    if hlit > 286 || hdist > 30 {
        return Err("invalid dynamic Huffman header".into());
    }
    let mut cl_lens = [0u8; 19];
    for i in 0..hclen {
        cl_lens[ORDER[i]] = br.read_bits(3)? as u8;
    }
    let cl_table = HuffTable::build(&cl_lens)?;
    let total = hlit + hdist;
    let mut lens = Vec::with_capacity(total);
    while lens.len() < total {
        let sym = cl_table.decode(br)?;
        match sym {
            0..=15 => lens.push(sym as u8),
            16 => {
                let prev = *lens.last().ok_or("invalid Huffman repeat code")?;
                let rep = br.read_bits(2)? as usize + 3;
                if lens.len() + rep > total {
                    return Err("Huffman code lengths overflow header".into());
                }
                lens.resize(lens.len() + rep, prev);
            }
            17 => {
                let rep = br.read_bits(3)? as usize + 3;
                if lens.len() + rep > total {
                    return Err("Huffman code lengths overflow header".into());
                }
                lens.resize(lens.len() + rep, 0);
            }
            18 => {
                let rep = br.read_bits(7)? as usize + 11;
                if lens.len() + rep > total {
                    return Err("Huffman code lengths overflow header".into());
                }
                lens.resize(lens.len() + rep, 0);
            }
            _ => return Err("invalid code-length symbol".into()),
        }
    }
    Ok((HuffTable::build(&lens[..hlit])?, HuffTable::build(&lens[hlit..])?))
}

/// Safely unpacks a `.tar.gz` archive in pure Rust, validating every entry before extraction. Also
/// takes the plain `.tar` that some browsers and archive programs leave after a download.
pub(crate) fn extract_tar_gz(archive: &Path, dest: &Path, max_total_bytes: u64) -> Result<(), String> {
    const LEN_BASE: [usize; 29] = [
        3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115,
        131, 163, 195, 227, 258,
    ];
    const LEN_EXTRA: [u32; 29] = [
        0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0,
    ];
    const DIST_BASE: [usize; 30] = [
        1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537,
        2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577,
    ];
    const DIST_EXTRA: [u32; 30] = [
        0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12,
        13, 13,
    ];

    let mut file = fs::File::open(archive).map_err(|e| format!("cannot open {}: {e}", archive.display()))?;
    let mut tar = TarExtractor::new(dest.to_path_buf(), max_total_bytes);
    let mut head = Vec::new();
    Read::by_ref(&mut file).take(512).read_to_end(&mut head).map_err(|e| format!("cannot read archive: {e}"))?;
    if !head.starts_with(&[0x1f, 0x8b]) && head.get(257..262) == Some(b"ustar") {
        let mut buf = vec![0u8; 64 * 1024];
        tar.feed(&head)?;
        loop {
            match file.read(&mut buf).map_err(|e| format!("cannot read archive: {e}"))? {
                0 => return tar.finish(),
                n => tar.feed(&buf[..n])?,
            }
        }
    }
    let mut br = BitReader::new(io::Cursor::new(head).chain(file));
    let mut win = vec![0u8; 32768];
    let mut out_chunk = Vec::with_capacity(32768);
    let mut members = 0usize;
    let mut total_inflated = 0u64;
    let max_stream_bytes = max_total_bytes.saturating_add(16 * 1024 * 1024);

    loop {
        let Some(id1) = br.read_byte_aligned()? else {
            if members == 0 {
                return Err("archive is empty".into());
            }
            break;
        };
        let mut hdr = [0u8; 9];
        br.read_exact_aligned(&mut hdr)?;
        if id1 != 0x1f || hdr[0] != 0x8b || hdr[1] != 8 || (hdr[2] & 0xe0) != 0 {
            return Err("not a valid gzip (.tar.gz) archive".into());
        }
        let flg = hdr[2];
        if flg & 0x04 != 0 {
            let mut xlen = [0u8; 2];
            br.read_exact_aligned(&mut xlen)?;
            let mut skip = vec![0u8; u16::from_le_bytes(xlen) as usize];
            br.read_exact_aligned(&mut skip)?;
        }
        if flg & 0x08 != 0 {
            loop {
                match br.read_byte_aligned()? {
                    Some(0) => break,
                    Some(_) => {}
                    None => return Err("truncated gzip header filename".into()),
                }
            }
        }
        if flg & 0x10 != 0 {
            loop {
                match br.read_byte_aligned()? {
                    Some(0) => break,
                    Some(_) => {}
                    None => return Err("truncated gzip header comment".into()),
                }
            }
        }
        if flg & 0x02 != 0 {
            let mut hcrc = [0u8; 2];
            br.read_exact_aligned(&mut hcrc)?;
        }

        let mut wpos = 0usize;
        let mut produced = 0u64;
        let mut member_crc = 0u32;
        let mut member_isize = 0u32;
        out_chunk.clear();

        let flush = |chunk: &mut Vec<u8>,
                     crc: &mut u32,
                     isize_mod: &mut u32,
                     inflated: &mut u64,
                     tar: &mut TarExtractor|
         -> Result<(), String> {
            if !chunk.is_empty() {
                *inflated = inflated
                    .checked_add(chunk.len() as u64)
                    .filter(|&n| n <= max_stream_bytes)
                    .ok_or("compressed archive expands beyond maximum allowed stream size")?;
                *crc = crc32_update(*crc, chunk);
                *isize_mod = isize_mod.wrapping_add(chunk.len() as u32);
                tar.feed(chunk)?;
                chunk.clear();
            }
            Ok(())
        };

        loop {
            let bfinal = br.read_bits(1)?;
            let btype = br.read_bits(2)?;
            match btype {
                0 => {
                    br.align_byte();
                    let mut ln = [0u8; 4];
                    br.read_exact_aligned(&mut ln)?;
                    let len = u16::from_le_bytes([ln[0], ln[1]]);
                    let nlen = u16::from_le_bytes([ln[2], ln[3]]);
                    if len != !nlen {
                        return Err("corrupted stored deflate block".into());
                    }
                    let mut rem = len as usize;
                    let mut tmp = [0u8; 4096];
                    while rem > 0 {
                        let take = rem.min(tmp.len());
                        br.read_exact_aligned(&mut tmp[..take])?;
                        for &b in &tmp[..take] {
                            win[wpos] = b;
                            wpos = (wpos + 1) & 0x7fff;
                            out_chunk.push(b);
                        }
                        produced += take as u64;
                        rem -= take;
                        if out_chunk.len() >= 32768 {
                            flush(&mut out_chunk, &mut member_crc, &mut member_isize, &mut total_inflated, &mut tar)?;
                        }
                    }
                }
                1 | 2 => {
                    let dyn_tables;
                    let (lit_table, dist_table) = if btype == 1 {
                        fixed_huffman()
                    } else {
                        dyn_tables = read_dynamic_huffman(&mut br)?;
                        (&dyn_tables.0, &dyn_tables.1)
                    };
                    loop {
                        let sym = lit_table.decode(&mut br)? as usize;
                        if sym < 256 {
                            let b = sym as u8;
                            win[wpos] = b;
                            wpos = (wpos + 1) & 0x7fff;
                            out_chunk.push(b);
                            produced += 1;
                        } else if sym == 256 {
                            break;
                        } else if sym <= 285 {
                            let li = sym - 257;
                            let length = LEN_BASE[li] + br.read_bits(LEN_EXTRA[li])? as usize;
                            let dsym = dist_table.decode(&mut br)? as usize;
                            if dsym >= 30 {
                                return Err("invalid deflate distance symbol".into());
                            }
                            let dist = DIST_BASE[dsym] + br.read_bits(DIST_EXTRA[dsym])? as usize;
                            if dist == 0 || dist as u64 > produced || dist > 32768 {
                                return Err("invalid deflate back-reference distance".into());
                            }
                            for _ in 0..length {
                                let b = win[(wpos.wrapping_sub(dist)) & 0x7fff];
                                win[wpos] = b;
                                wpos = (wpos + 1) & 0x7fff;
                                out_chunk.push(b);
                            }
                            produced += length as u64;
                        } else {
                            return Err("invalid deflate literal/length symbol".into());
                        }
                        if out_chunk.len() >= 32768 {
                            flush(&mut out_chunk, &mut member_crc, &mut member_isize, &mut total_inflated, &mut tar)?;
                        }
                    }
                }
                _ => return Err("invalid deflate block type".into()),
            }
            if bfinal != 0 {
                break;
            }
        }
        flush(&mut out_chunk, &mut member_crc, &mut member_isize, &mut total_inflated, &mut tar)?;
        br.align_byte();
        let mut trailer = [0u8; 8];
        br.read_exact_aligned(&mut trailer)?;
        let want_crc = u32::from_le_bytes([trailer[0], trailer[1], trailer[2], trailer[3]]);
        let want_isize = u32::from_le_bytes([trailer[4], trailer[5], trailer[6], trailer[7]]);
        if member_crc != want_crc || member_isize != want_isize {
            return Err("gzip checksum or size mismatch (corrupted archive)".into());
        }
        members += 1;
    }

    tar.finish()
}

/// Internal ownership marker placed inside exclusively created LogicRook staging directories so
/// stale leftover cleanup never deletes arbitrary user files or folders named `.download-*`/`.unpack-*`.
pub(crate) const STAGING_MARKER: &str = ".fpgaflow-staging";
const STAGING_MARKER_CONTENT: &str = "fpgaflow-staging\n";

pub(crate) fn unique_tmp(parent: &Path, what: &str) -> PathBuf {
    static SEQ: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let n = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let seq = SEQ.fetch_add(1, Ordering::Relaxed);
    parent.join(format!(".{what}-{}-{n}-{seq}", std::process::id()))
}

/// Atomically creates a brand-new staging directory under `parent` and marks it as installer-owned.
/// Uses `fs::create_dir` + `create_new(true)` so pre-existing directories or symlinks are never reused.
pub(crate) fn create_staging_dir(parent: &Path, what: &str) -> io::Result<PathBuf> {
    for _ in 0..100 {
        let dir = unique_tmp(parent, what);
        match fs::create_dir(&dir) {
            Ok(()) => {
                let marker = dir.join(STAGING_MARKER);
                let mut f = fs::OpenOptions::new().write(true).create_new(true).open(&marker)?;
                f.write_all(STAGING_MARKER_CONTENT.as_bytes())?;
                return Ok(dir);
            }
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e),
        }
    }
    Err(io::Error::new(
        io::ErrorKind::AlreadyExists,
        format!("could not allocate unique staging directory in {}", parent.display()),
    ))
}

/// Deletes what a killed install left in `dest`. Only exclusively-marked LogicRook `.download-*`
/// and `.unpack-*` staging directories older than 24 hours are removed; preserved `.recovery-*` /
/// `.backup-*` directories, arbitrary user entries, and symbolic links are never touched.
pub(crate) fn remove_leftovers(dest: &Path) {
    const OLD: Duration = Duration::from_secs(24 * 60 * 60);
    for e in fs::read_dir(dest).into_iter().flatten().flatten() {
        let name = e.file_name();
        let name = name.to_string_lossy();
        if !name.starts_with(".download-") && !name.starts_with(".unpack-") {
            continue;
        }
        let path = e.path();
        let Ok(meta) = fs::symlink_metadata(&path) else {
            continue;
        };
        if !meta.is_dir() || meta.file_type().is_symlink() {
            continue;
        }
        let marker = path.join(STAGING_MARKER);
        let Ok(mmeta) = fs::symlink_metadata(&marker) else {
            continue;
        };
        if !mmeta.is_file() || mmeta.file_type().is_symlink() {
            continue;
        }
        if fs::read_to_string(&marker).ok().as_deref() != Some(STAGING_MARKER_CONTENT) {
            continue;
        }
        if mmeta.modified().ok().and_then(|t| t.elapsed().ok()).is_some_and(|age| age > OLD)
            && meta.modified().ok().and_then(|t| t.elapsed().ok()).is_some_and(|age| age > OLD)
        {
            let _ = delete(&path);
        }
    }
}

/// Installs a pack file into `dest` (normally [`packs_dir`]). `expect` rejects a pack of another family.
pub fn install_archive(archive: &Path, dest: &Path, expect: Option<Family>) -> Result<Family, String> {
    if !archive.is_file() {
        return Err(format!("{} was not found", archive.display()));
    }
    crate::packs::check_no_symlinks_on_existing_prefixes(dest)?;
    fs::create_dir_all(dest).map_err(|e| format!("cannot create {}: {e}", dest.display()))?;
    crate::packs::check_no_symlinks_on_existing_prefixes(dest)?;
    remove_leftovers(dest);
    let stage = create_staging_dir(dest, "unpack")
        .map_err(|e| format!("cannot create staging directory in {}: {e}", dest.display()))?;
    let content = stage.join("content");
    let res = fs::create_dir(&content)
        .map_err(|e| format!("cannot create {}: {e}", content.display()))
        .and_then(|()| install_unpacked(archive, &content, dest, expect));
    let _ = fs::remove_dir_all(&stage);
    res
}

fn install_unpacked(archive: &Path, tmp: &Path, dest: &Path, expect: Option<Family>) -> Result<Family, String> {
    extract_tar_gz(archive, tmp, MAX_UNPACKED_BYTES)
        .map_err(|e| format!("{} could not be unpacked: {e}", archive.display()))?;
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
        if fs::symlink_metadata(&src).is_ok() {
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
        delete(&p).map_err(|e| format!("cannot remove {}: {e}", p.display()))?;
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

pub(crate) fn safe_filename(file: &str) -> bool {
    !file.is_empty()
        && !file.starts_with('.')
        && !file.starts_with('-')
        && !file.contains("..")
        && file.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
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
        if !safe_filename(file) {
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

/// The protocol curl may use for a download address. The list with the SHA-256 sums comes from the
/// same address, so it must come over https, from a local file or from this computer.
pub(crate) fn protocol(base: &str) -> Result<&'static str, String> {
    let refused = |why: &str| Err(format!("FPGAFLOW_DB_URL is {base}. {why}"));
    if base.chars().any(|c| c.is_whitespace() || c.is_control()) {
        return refused("Write a space in the address as %20.");
    }
    let (scheme, rest) = base.split_once("://").unwrap_or(("", base));
    match scheme.to_ascii_lowercase().as_str() {
        "https" => Ok("=https"),
        "file" => Ok("=file"),
        "http" => {
            let host = rest.split('/').next().unwrap_or("").to_ascii_lowercase();
            let here = ["localhost", "127.0.0.1", "[::1]"].iter().filter_map(|h| host.strip_prefix(h)).any(|port| {
                port.is_empty() || port.strip_prefix(':').is_some_and(|p| p.bytes().all(|b| b.is_ascii_digit()))
            });
            if here {
                Ok("=http")
            } else {
                refused("Someone on the network could change files sent over http. Use an https:// address, a file:// folder or a server on this computer.")
            }
        }
        _ => refused("Use an https:// address, a file:// folder or an http:// server on this computer."),
    }
}

pub(crate) fn curl_with_limit(base: &str, max_download_bytes: u64) -> Result<Command, String> {
    let protocol = protocol(base)?;
    let mut c = system_tool("curl");
    c.args(["-fsSL", "--proto", protocol, "--proto-redir", "=https", "--retry", "3", "--connect-timeout", "20", "--max-filesize"])
        .arg(max_download_bytes.to_string())
        .stdin(Stdio::null());
    if protocol == "=http" {
        // a proxy would look for the server on its own computer
        c.args(["--noproxy", "*"]);
    }
    Ok(c)
}

pub(crate) fn curl(base: &str) -> Result<Command, String> {
    curl_with_limit(base, MAX_DOWNLOAD_BYTES)
}

pub(crate) fn curl_missing(e: std::io::Error) -> String {
    if e.kind() == std::io::ErrorKind::NotFound {
        "curl is not installed; download the pack from the release page and install it from the file".into()
    } else {
        format!("cannot run curl: {e}")
    }
}

/// Downloads the release's pack list.
pub fn fetch_index(base: &str) -> Result<Vec<PackInfo>, String> {
    let out = curl(base)?.arg("--").arg(format!("{base}/{INDEX_FILE}")).output().map_err(curl_missing)?;
    if !out.status.success() {
        return Err(format!("could not get the pack list from {base}: {}", short_err(&String::from_utf8_lossy(&out.stderr), out.status)));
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
    crate::packs::check_no_symlinks_on_existing_prefixes(dest)?;
    fs::create_dir_all(dest).map_err(|e| format!("cannot create {}: {e}", dest.display()))?;
    crate::packs::check_no_symlinks_on_existing_prefixes(dest)?;
    remove_leftovers(dest);
    let dl_stage = create_staging_dir(dest, "download")
        .map_err(|e| format!("cannot create download staging directory in {}: {e}", dest.display()))?;
    let part = dl_stage.join("archive.part");
    let res = download_verified(&base, &info, &part, cancel, progress).and_then(|_| {
        progress(Phase::Installing);
        install_archive(&part, dest, Some(fam)).map(|_| ())
    });
    let _ = fs::remove_dir_all(&dl_stage);
    res
}

fn download_verified(base: &str, info: &PackInfo, part: &Path, cancel: &AtomicBool, progress: &mut dyn FnMut(Phase)) -> Result<(), String> {
    let url = format!("{base}/{}", info.file);
    download_url_verified(&url, &info.file, info.size, &info.sha256, MAX_DOWNLOAD_BYTES, part, cancel, progress)
}

#[allow(clippy::too_many_arguments)]
pub(crate) fn download_url_verified(
    url: &str,
    display_name: &str,
    expected_size: u64,
    expected_sha256: &str,
    max_download_bytes: u64,
    part: &Path,
    cancel: &AtomicBool,
    progress: &mut dyn FnMut(Phase),
) -> Result<(), String> {
    let mut child = curl_with_limit(url, max_download_bytes)?
        .arg("-o")
        .arg(part)
        .arg("--")
        .arg(url)
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(curl_missing)?;
    // Drain stderr asynchronously so verbose TLS/retry errors cannot fill the OS pipe and deadlock curl.
    let stderr_handle = child.stderr.take().map(|mut s| {
        std::thread::spawn(move || {
            let mut captured = Vec::new();
            let mut buf = [0u8; 4096];
            loop {
                match s.read(&mut buf) {
                    Ok(0) | Err(_) => break,
                    Ok(n) => {
                        if captured.len() < 64 * 1024 {
                            let take = (64 * 1024 - captured.len()).min(n);
                            captured.extend_from_slice(&buf[..take]);
                        }
                    }
                }
            }
            String::from_utf8_lossy(&captured).into_owned()
        })
    });
    loop {
        if cancel.load(Ordering::Relaxed) {
            crate::engine::kill_process_tree(&mut child);
            let _ = child.wait();
            if let Some(h) = stderr_handle {
                let _ = h.join();
            }
            return Err("cancelled".into());
        }
        let done = fs::metadata(part).map(|m| m.len()).unwrap_or(0);
        progress(Phase::Downloading(done, expected_size));
        match child.try_wait() {
            Ok(Some(st)) => {
                let err_txt = stderr_handle.and_then(|h| h.join().ok()).unwrap_or_default();
                if !st.success() {
                    return Err(format!("download of {display_name} failed: {}", short_err(&err_txt, st)));
                }
                break;
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(150)),
            Err(e) => {
                crate::engine::kill_process_tree(&mut child);
                let _ = child.wait();
                if let Some(h) = stderr_handle {
                    let _ = h.join();
                }
                return Err(e.to_string());
            }
        }
    }
    progress(Phase::Verifying);
    let got = sha256_file(part).map_err(|e| e.to_string())?;
    if got != expected_sha256 {
        return Err(format!("{display_name} is damaged (SHA-256 does not match); try again"));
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

        // the same pack, unzipped by a browser on the way
        let plain = d.join("nexus.tar");
        assert!(system_tool("tar").arg("-cf").arg(&plain).arg("-C").arg(d.join("src")).arg("fpgaflow-db-nexus").status().unwrap().success());
        let dest = d.join("dest_plain");
        assert_eq!(install_archive(&plain, &dest, None).unwrap(), Family::Nexus);
        assert!(present_in(&dest, Family::Nexus, false));
        // cut off after a whole entry: nothing but the missing end tells
        let whole = fs::read(&plain).unwrap();
        let end = whole.chunks(512).rposition(|block| block.iter().any(|b| *b != 0)).unwrap() + 1;
        fs::write(&plain, &whole[..end * 512]).unwrap();
        assert!(install_archive(&plain, &dest, None).unwrap_err().contains("truncated"));
        fs::write(&plain, "<html>not found</html>").unwrap();
        assert!(install_archive(&plain, &dest, None).unwrap_err().contains("not a valid gzip"));
        let _ = fs::remove_dir_all(&d);
    }

    /// A folder link as a user makes one: a junction on Windows, which needs no special rights.
    fn link_folder(target: &Path, link: &Path) {
        #[cfg(windows)]
        assert!(Command::new("cmd").args(["/c", "mklink", "/J"]).arg(link).arg(target).stdout(Stdio::null()).status().unwrap().success());
        #[cfg(unix)]
        std::os::unix::fs::symlink(target, link).unwrap();
    }

    #[test]
    fn a_family_folder_that_the_user_linked_is_installed_through_and_removed() {
        let d = std::env::temp_dir().join(format!("fpgaflow_chipdb_link_{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        let (dest, other_drive) = (d.join("dest"), d.join("other drive"));
        fs::create_dir_all(&dest).unwrap();
        touch(&other_drive.join("LIFCL/old.json"));
        link_folder(&other_drive, &dest.join("oxide"));
        let src = d.join("src");
        touch(&src.join("oxide/LIFCL/tiles.json"));
        touch(&src.join("nextpnr/nexus/chipdb-LIFCL.bin"));
        fs::write(src.join(MANIFEST_FILE), format!(r#"{{"family":"nexus","version":"{DB_VERSION}"}}"#)).unwrap();
        let archive = d.join("nexus.tar.gz");
        assert!(system_tool("tar").arg("-czf").arg(&archive).arg("-C").arg(&src).arg(".").status().unwrap().success());
        for _ in 0..2 {
            assert_eq!(install_archive(&archive, &dest, None).unwrap(), Family::Nexus);
        }
        assert!(present_in(&dest, Family::Nexus, false));
        assert!(other_drive.join("LIFCL/tiles.json").is_file() && other_drive.join("LIFCL/old.json").is_file());
        assert!(fs::symlink_metadata(dest.join("oxide")).unwrap().file_type().is_symlink());

        // only the link goes, its folder is the user's
        remove(&dest, Family::Nexus).unwrap();
        assert!(fs::symlink_metadata(dest.join("oxide")).is_err());
        assert!(other_drive.join("LIFCL/tiles.json").is_file());

        // a link inside of a pack stays refused
        link_folder(&other_drive, &d.join("inner"));
        assert!(move_merge(&d.join("inner"), &dest.join("oxide")).unwrap_err().to_string().contains("refusing"));
        delete(&d.join("inner")).unwrap();
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn an_install_deletes_old_leftovers_only() {
        let d = std::env::temp_dir().join(format!("fpgaflow_chipdb_left_{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        // Old installer-owned staging directory (marked with STAGING_MARKER) -> MUST be removed.
        let owned_old = d.join(".download-owned-old");
        fs::create_dir_all(&owned_old).unwrap();
        fs::write(owned_old.join(STAGING_MARKER), STAGING_MARKER_CONTENT).unwrap();
        // Recent installer-owned staging directory -> MUST stay.
        let owned_recent = d.join(".unpack-owned-recent");
        fs::create_dir_all(&owned_recent).unwrap();
        fs::write(owned_recent.join(STAGING_MARKER), STAGING_MARKER_CONTENT).unwrap();
        // Old arbitrary user file and folder with `.download-` / `.unpack-` prefix (NO marker) -> MUST stay!
        let user_old_file = d.join(".download-user-file");
        touch(&user_old_file);
        let user_old_dir = d.join(".unpack-user-dir");
        touch(&user_old_dir.join("keep.txt"));
        touch(&d.join("download-3"));
        // External target behind a symlinked `.download-sym` -> MUST NEVER be followed or removed!
        let outside = std::env::temp_dir().join(format!("fpgaflow_chipdb_left_out_{}", std::process::id()));
        let _ = fs::remove_dir_all(&outside);
        fs::create_dir_all(&outside).unwrap();
        fs::write(outside.join(STAGING_MARKER), STAGING_MARKER_CONTENT).unwrap();
        let sym_left = d.join(".download-sym");
        link_folder(&outside, &sym_left);

        let set_age = |path: &Path, hours: u64| {
            let time = std::time::SystemTime::now() - Duration::from_secs(hours * 3600);
            if path.is_file() {
                fs::File::options().write(true).open(path).unwrap().set_modified(time).unwrap();
            } else {
                // On Windows & Unix, update the marker and directory mtime.
                let marker = path.join(STAGING_MARKER);
                if marker.is_file() {
                    fs::File::options().write(true).open(&marker).unwrap().set_modified(time).unwrap();
                }
                #[cfg(unix)]
                {
                    let _ = fs::File::open(path).and_then(|f| f.set_modified(time));
                }
                #[cfg(windows)]
                {
                    use std::os::windows::fs::OpenOptionsExt;
                    const FILE_FLAG_BACKUP_SEMANTICS: u32 = 0x0200_0000;
                    let _ = fs::OpenOptions::new()
                        .write(true)
                        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS)
                        .open(path)
                        .and_then(|f| f.set_modified(time));
                }
            }
        };
        set_age(&owned_old, 25);
        set_age(&owned_recent, 1);
        set_age(&user_old_file, 1000);
        set_age(&user_old_dir, 1000);
        set_age(&outside, 1000);

        // the pack is no good, but the install has started
        let archive = d.join("bad.tar.gz");
        fs::write(&archive, "x").unwrap();
        assert!(install_archive(&archive, &d, None).is_err());

        assert!(!owned_old.exists(), "old marked staging dir should be removed");
        assert!(owned_recent.is_dir(), "recent marked staging dir must remain");
        assert!(user_old_file.is_file(), "unowned user .download-* file must never be deleted");
        assert!(user_old_dir.join("keep.txt").is_file(), "unowned user .unpack-* dir must never be deleted");
        assert!(outside.join(STAGING_MARKER).is_file(), "symlink target must never be deleted");
        assert!(fs::symlink_metadata(&sym_left).is_ok(), "symlinked .download-* must not be deleted");
        let _ = delete(&sym_left);
        let _ = fs::remove_dir_all(&outside);
        let _ = fs::remove_dir_all(&d);
    }

    #[test]
    fn download_addresses_are_https_files_or_this_computer() {
        for (base, want) in [
            ("https://example.com/releases", "=https"),
            ("HTTPS://Example.com/releases", "=https"),
            ("file:///D:/packs", "=file"),
            ("File:///srv/packs", "=file"),
            ("http://localhost:8000/packs", "=http"),
            ("HTTP://LocalHost", "=http"),
            ("http://127.0.0.1/packs", "=http"),
            ("http://[::1]:8000", "=http"),
        ] {
            assert_eq!(protocol(base).as_deref(), Ok(want), "{base}");
        }
        for base in [
            "http://example.com/releases",
            "http://localhost.example.com",
            "http://localhost@example.com/",
            "http://localhost?@example.com/",
            concat!("http://localhost:80", "@example.com/"),
            "http://127.0.0.10.example.com/",
            "ftp://example.com",
            "example.com/packs",
            "-o/tmp/x",
            "https://example.com/a b",
        ] {
            let e = protocol(base).unwrap_err();
            assert!(e.starts_with("FPGAFLOW_DB_URL is ") && curl(base).is_err(), "{e}");
        }
        assert!(protocol("http://example.com").unwrap_err().contains("could change files sent over http"));
        // A redirect must stay encrypted, wherever it starts.
        for base in ["https://example.com", "http://localhost"] {
            let c = curl(base).unwrap();
            let args: Vec<_> = c.get_args().map(|a| a.to_str().unwrap()).collect();
            assert!(args.windows(2).any(|a| a == ["--proto-redir", "=https"]), "{args:?}");
        }
    }

    #[test]
    fn a_curl_failure_shows_the_error_line() {
        let status = std::process::ExitStatus::default();
        let certificate = "curl: (60) SSL certificate problem\nMore details here: https://curl.se/docs/sslcerts.html\n\nhow to fix it, please visit the webpage mentioned above.\n";
        assert_eq!(short_err(certificate, status), "curl: (60) SSL certificate problem");
        assert_eq!(short_err("something else\n", status), "something else");
        assert_eq!(short_err("", status), status.to_string());
    }

    #[test]
    fn a_pack_installs_from_a_file_address() {
        let d = std::env::temp_dir().join(format!("fpgaflow_chipdb_url_{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        fs::write(d.join(INDEX_FILE), format!(
            r#"{{"version":"{DB_VERSION}","packs":[{{"family":"nexus","file":"n.tar.gz","size":4,"sha256":"{}"}}]}}"#, sha256_hex(b"pack"))).unwrap();
        fs::write(d.join("n.tar.gz"), "pack").unwrap();
        let path = d.to_str().unwrap().replace('\\', "/").replace(' ', "%20");
        let base = format!("file:///{}", path.trim_start_matches('/'));
        let info = fetch_index(&base).unwrap().remove(0);
        let part = d.join("part");
        download_verified(&base, &info, &part, &AtomicBool::new(false), &mut |_| {}).unwrap();
        assert_eq!(fs::read(&part).unwrap(), b"pack");
        let _ = fs::remove_dir_all(&d);
    }

    fn make_tar_entry(name: &str, typeflag: u8, linkname: &str, payload: &[u8]) -> Vec<u8> {
        let mut hdr = [0u8; 512];
        let nb = name.as_bytes();
        hdr[..nb.len().min(100)].copy_from_slice(&nb[..nb.len().min(100)]);
        hdr[100..107].copy_from_slice(b"0000644");
        hdr[108..115].copy_from_slice(b"0000000");
        hdr[116..123].copy_from_slice(b"0000000");
        let sz = format!("{:011o}", payload.len());
        hdr[124..135].copy_from_slice(sz.as_bytes());
        hdr[136..147].copy_from_slice(b"00000000000");
        hdr[148..156].fill(b' ');
        hdr[156] = typeflag;
        let lb = linkname.as_bytes();
        hdr[157..157 + lb.len().min(100)].copy_from_slice(&lb[..lb.len().min(100)]);
        hdr[257..263].copy_from_slice(b"ustar\0");
        hdr[263..265].copy_from_slice(b"00");
        let sum: u32 = hdr.iter().map(|&b| b as u32).sum();
        let chk = format!("{sum:06o}\0 ");
        hdr[148..156].copy_from_slice(chk.as_bytes());

        let mut out = hdr.to_vec();
        out.extend_from_slice(payload);
        let pad = (512 - (payload.len() % 512)) % 512;
        out.resize(out.len() + pad, 0);
        out
    }

    fn wrap_gzip_stored(raw: &[u8]) -> Vec<u8> {
        let mut gz = vec![0x1f, 0x8b, 0x08, 0x00, 0, 0, 0, 0, 0, 0xff];
        let mut off = 0;
        while off < raw.len() || (raw.is_empty() && off == 0) {
            let take = (raw.len() - off).min(65535);
            let last = off + take >= raw.len();
            gz.push(u8::from(last));
            let len = take as u16;
            gz.extend_from_slice(&len.to_le_bytes());
            gz.extend_from_slice(&(!len).to_le_bytes());
            gz.extend_from_slice(&raw[off..off + take]);
            off += take;
            if raw.is_empty() {
                break;
            }
        }
        let crc = crc32_update(0, raw);
        gz.extend_from_slice(&crc.to_le_bytes());
        gz.extend_from_slice(&(raw.len() as u32).to_le_bytes());
        gz
    }

    #[test]
    fn tar_extractor_rejects_symlinks_hardlinks_traversal_and_bombs() {
        let d = std::env::temp_dir().join(format!("fpgaflow_chipdb_sec_{}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        let write_tar = |name: &str, entries: &[Vec<u8>]| -> PathBuf {
            let mut tar = Vec::new();
            for e in entries {
                tar.extend_from_slice(e);
            }
            tar.resize(tar.len() + 1024, 0);
            let p = d.join(name);
            fs::write(&p, wrap_gzip_stored(&tar)).unwrap();
            p
        };

        let cases = [
            ("symlink.tar.gz", make_tar_entry("icebox", b'2', "/etc/passwd", b""), "symbolic link"),
            ("hardlink.tar.gz", make_tar_entry("icebox/a", b'1', "other", b""), "hard link"),
            ("traversal.tar.gz", make_tar_entry("../escape.txt", b'0', "", b"pwn"), "escapes the extraction directory"),
            ("abs_unix.tar.gz", make_tar_entry("/tmp/pwn.txt", b'0', "", b"pwn"), "uses an absolute"),
            ("abs_win.tar.gz", make_tar_entry("C:/Windows/pwn.txt", b'0', "", b"pwn"), "uses an absolute"),
            ("backslash.tar.gz", make_tar_entry("a\\..\\..\\pwn.txt", b'0', "", b"pwn"), "uses an absolute"),
            ("fifo.tar.gz", make_tar_entry("pipe", b'6', "", b""), "device or FIFO"),
            ("pax_link.tar.gz", make_tar_entry("PaxHeader/x", b'x', "", b"19 linkpath=/etc/a\n"), "link entry"),
            // a length that overflows when added to the position
            ("pax_len.tar.gz", make_tar_entry("PaxHeader/x", b'x', "", b"10 a=bcde\n18446744073709551615 path=x\n"), "PAX record length"),
        ];
        for (fname, mut entry, why) in cases {
            entry.extend_from_slice(&make_tar_entry("x", b'0', "", b"hi"));
            let arch = write_tar(fname, &[entry]);
            let dest = d.join(format!("out_{fname}"));
            fs::create_dir_all(&dest).unwrap();
            let e = extract_tar_gz(&arch, &dest, MAX_UNPACKED_BYTES).unwrap_err();
            assert!(e.contains(why), "{fname}: {e}");
            assert!(!d.join("escape.txt").exists());
        }

        // Unpacked byte-budget cap rejects oversized payloads before filling disk.
        let big = write_tar("bomb.tar.gz", &[make_tar_entry("data.bin", b'0', "", &vec![0u8; 4096])]);
        let dest = d.join("out_bomb");
        fs::create_dir_all(&dest).unwrap();
        assert!(extract_tar_gz(&big, &dest, 1024).is_err());

        let bad_idx = format!(
            r#"{{"version":"{DB_VERSION}","packs":[
                {{"family":"ice40","file":"pack.tar.gz?x=1","sha256":"ab"}},
                {{"family":"ecp5","file":"pack.tar.gz#frag","sha256":"ab"}},
                {{"family":"machxo","file":"pack%2f..tar.gz","sha256":"ab"}},
                {{"family":"nexus","file":"-o.tar.gz","sha256":"ab"}}
            ]}}"#
        );
        assert!(parse_index(&bad_idx).unwrap().is_empty());

        let _ = fs::remove_dir_all(&d);
    }
}
