// SPDX-License-Identifier: MPL-2.0
//! Share OpenXC7's measured device delay matrix between independent designs.
//! The router receives a private copy per seed and never writes the shared file.
use super::*;
use crate::chipdb::sha256_hex;
use std::io::{Read, Write};

const LIMIT: u64 = 256 * 1024;

pub(super) struct Key {
    id: String,
    // Each seed gets its own copy. Only hash the large graph once per build.
    installed: std::sync::OnceLock<Option<Vec<u8>>>,
}

fn valid_table(data: &[u8]) -> bool {
    let Ok(text) = std::str::from_utf8(data) else {
        return false;
    };
    let mut words = text.split_ascii_whitespace();
    words.next() == Some("24")
        && (0..2401).all(|_| {
            words
                .next()
                .and_then(|v| v.parse::<i32>().ok())
                .is_some_and(|v| v >= 0)
        })
        && words.next().is_none()
}

// Installed tables contain no design information. Bind them to both tool
// inputs and the full part, even where multiple grades share one graph.
fn installed_table(path: &Path, part: &str, router: &Path, graph: &Path) -> Option<Vec<u8>> {
    let bytes = read_matrix(path)?;
    let payload = validated(&bytes)?;
    let header = format!(
        "xc7-delay-v1 {part} {} {}\n",
        crate::chipdb::sha256_file(router).ok()?,
        crate::chipdb::sha256_file(graph).ok()?,
    );
    let matrix = payload.strip_prefix(header.as_bytes())?;
    valid_table(matrix).then(|| matrix.to_vec())
}

pub(super) fn cache_key(part: &str, router: &Path, chipdb: &Path) -> Option<Key> {
    if std::env::var_os("FPGAFLOW_NO_CACHE").is_some() {
        return None;
    }
    let mut key = format!("xc7-delay-v1 {part}");
    for path in [router, chipdb] {
        let m = fs::metadata(path).ok()?;
        key.push_str(&format!(" {path:?} {} {:?}", m.len(), m.modified().ok()?));
    }
    Some(Key {
        id: sha256_hex(key.as_bytes()),
        installed: Default::default(),
    })
}

fn read_matrix(path: &Path) -> Option<Vec<u8>> {
    let mut bytes = Vec::new();
    fs::File::open(path)
        .ok()?
        .take(LIMIT + 1)
        .read_to_end(&mut bytes)
        .ok()?;
    if bytes.is_empty() || bytes.len() as u64 > LIMIT {
        return None;
    }
    Some(bytes)
}

fn validated(payload: &[u8]) -> Option<&[u8]> {
    let (digest, body) = payload.split_at_checked(64)?;
    if body.is_empty() || sha256_hex(body).as_bytes() != digest {
        return None;
    }
    Some(body)
}

fn local(dir: &Path, seed: u32) -> PathBuf {
    dir.join(format!("s{seed}.delay"))
}

impl Tools {
    fn shared(&self, dir: &Path) -> Option<PathBuf> {
        Some(
            dir.parent()?
                .join("xc7-delay")
                .join(&self.delay_key.as_ref()?.id),
        )
    }

    pub(super) fn delay_arg(&self, cmd: &mut Command, dir: &Path, seed: u32) {
        let Some(shared) = self.shared(dir) else {
            return;
        };
        let path = local(dir, seed);
        let shared_data = read_matrix(&shared);
        let data = shared_data
            .as_deref()
            .and_then(validated)
            .filter(|body| valid_table(body))
            .or_else(|| {
                let key = self.delay_key.as_ref()?;
                key.installed
                    .get_or_init(|| {
                        let graph = self.chipdb_override.as_ref()?;
                        let base = self.pnr.parent()?.parent()?;
                        let file = base.join("xc7-delays").join(format!("{}.delay", self.part));
                        installed_table(&file, &self.part, &self.pnr, graph)
                    })
                    .as_deref()
            });
        if let Some(body) = data {
            if fs::write(&path, body).is_err() {
                return;
            }
        }
        cmd.args(["-o", &format!("delay-matrix=s{seed}.delay")]);
    }

    // A slow or read-only temporary filesystem must not turn a successful
    // route into a failure. Publish only a complete, checksummed matrix.
    pub(in crate::engine) fn save_delay(&self, dir: &Path, seed: u32) -> Option<()> {
        let shared = self.shared(dir)?;
        let data = read_matrix(&local(dir, seed))?;
        if read_matrix(&shared).as_deref().and_then(validated) == Some(data.as_slice()) {
            return Some(());
        }
        fs::create_dir_all(shared.parent()?).ok()?;
        let temp = dir.join(format!("s{seed}.publish"));
        let mut file = fs::File::create(&temp).ok()?;
        file.write_all(sha256_hex(&data).as_bytes()).ok()?;
        file.write_all(&data).ok()?;
        drop(file);
        fs::rename(temp, shared).ok()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reject_incomplete_or_modified_table() {
        let data = b"24\n1 2 3";
        let mut envelope = sha256_hex(data).into_bytes();
        assert!(validated(&envelope).is_none());
        envelope.extend_from_slice(data);
        assert_eq!(validated(&envelope), Some(data.as_slice()));
        envelope[68] ^= 1;
        assert!(validated(&envelope).is_none());
    }

    #[test]
    fn installed_table_checks_part_router_database_and_shape() {
        let dir = new_run_dir("xc7_matrix").unwrap();
        let graph = dir.join("graph.bin");
        let router = dir.join("router");
        let path = dir.join("test.delay");
        fs::write(&graph, b"database").unwrap();
        fs::write(&router, b"router").unwrap();
        let part = "xc7k70tfbg484-1";
        let table = format!("24\r\n{}", "462 ".repeat(2401));
        let write = |body: &str| {
            let contents = format!(
                "xc7-delay-v1 {part} {} {}\n{body}",
                sha256_hex(b"router"),
                sha256_hex(b"database"),
            );
            fs::write(
                &path,
                format!("{}{contents}", sha256_hex(contents.as_bytes())),
            )
            .unwrap();
        };
        let load = |part: &str| installed_table(&path, part, &router, &graph);
        assert_eq!(load(part), None);
        write(&table);
        assert_eq!(load(part).unwrap(), table.as_bytes());
        assert_eq!(load("xc7k70tfbg484-2"), None);
        fs::write(&router, b"altered").unwrap();
        assert_eq!(load(part), None);
        fs::write(&router, b"router").unwrap();
        fs::write(&graph, b"databass").unwrap();
        assert_eq!(load(part), None);
        fs::write(&graph, b"database").unwrap();
        for invalid in [
            "24\n302 304".into(),
            format!("{table}0"),
            table.replacen("462", "-1", 1),
            table.replacen("24", "23", 1),
        ] {
            write(&invalid);
            assert_eq!(load(part), None);
        }
        fs::remove_dir_all(dir).unwrap();
    }
}
