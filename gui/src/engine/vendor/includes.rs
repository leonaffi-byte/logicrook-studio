// SPDX-License-Identifier: MPL-2.0
//! The files that Verilog sources read: includes and memory contents.
//!
//! Each open driver copies its sources to a folder of its own, where a relative file name finds nothing. This gives
//! the driver copies in which such a name is the full path. A source without one is passed on as it is.
use std::{
    collections::HashMap,
    fs, io,
    path::{Path, PathBuf},
};

/// Returns the files to build instead of `sources`. Copies go to `folder`. A name counts from the file that contains
/// it, then from the folders of the sources. A name that finds nothing stays, so that synthesis reports it.
pub(super) fn resolve(sources: &[PathBuf], folder: &Path) -> io::Result<Vec<PathBuf>> {
    let mut files = Files { dirs: Vec::new(), folder, done: HashMap::new(), copies: 0 };
    let sources = sources.iter().map(std::path::absolute).collect::<io::Result<Vec<_>>>()?;
    for dir in sources.iter().filter_map(|s| s.parent()) {
        if !files.dirs.iter().any(|d| d == dir) {
            files.dirs.push(dir.into());
        }
    }
    sources.iter().map(|s| files.resolve(s)).collect()
}

struct Files<'a> {
    dirs: Vec<PathBuf>,
    folder: &'a Path,
    done: HashMap<PathBuf, PathBuf>,
    copies: usize,
}

impl Files<'_> {
    fn resolve(&mut self, path: &Path) -> io::Result<PathBuf> {
        if let Some(done) = self.done.get(path) {
            return Ok(done.clone());
        }
        // A file that includes itself gets the original.
        self.done.insert(path.into(), path.into());
        let Ok(text) = String::from_utf8(fs::read(path)?) else { return Ok(path.into()) };
        let near = path.parent().unwrap_or(Path::new("")).to_path_buf();
        let (mut out, mut copied) = (String::new(), 0);
        for (name, at, include) in names(&text) {
            let mut places = std::iter::once(&near).chain(&self.dirs).map(|d| d.join(name));
            let Some(found) = places.find(|p| Path::new(name).is_relative() && p.is_file()) else { continue };
            let found = if include { self.resolve(&found)? } else { found };
            out.push_str(&text[copied..at]);
            out.push_str(&found.to_string_lossy().replace('\\', "/"));
            copied = at + name.len();
        }
        if copied == 0 {
            return Ok(path.into());
        }
        out.push_str(&text[copied..]);
        fs::create_dir_all(self.folder)?;
        let extension = path.extension().unwrap_or_default().to_string_lossy();
        let copy = self.folder.join(format!("source{}.{extension}", self.copies));
        self.copies += 1;
        fs::write(&copy, out)?;
        self.done.insert(path.into(), copy.clone());
        Ok(copy)
    }
}

/// The file names in a Verilog text, with their position: (name, start, whether it is an include). A string counts
/// after `$readmemh` or `$readmemb`, and elsewhere if it ends like a memory file, because cores often take the name
/// as a parameter.
fn names(text: &str) -> Vec<(&str, usize, bool)> {
    let bytes = text.as_bytes();
    let word = |b: u8| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'$' | b'`');
    let end = |from: usize, mark: &str| text.get(from..).and_then(|t| t.find(mark)).map_or(text.len(), |n| from + n);
    let (mut found, mut last, mut i) = (Vec::new(), "", 0);
    while i < bytes.len() {
        match bytes[i] {
            b'/' if bytes.get(i + 1) == Some(&b'/') => i = end(i, "\n"),
            b'/' if bytes.get(i + 1) == Some(&b'*') => i = (end(i + 2, "*/") + 2).min(text.len()),
            b'"' => {
                let start = i + 1;
                i = start;
                while i < bytes.len() && bytes[i] != b'"' {
                    i += if bytes[i] == b'\\' { 2 } else { 1 };
                }
                let include = last == "`include";
                if let Some(name) = text.get(start..i) {
                    if include || matches!(last, "$readmemh" | "$readmemb") || super::super::is_data_file(name) {
                        found.push((name, start, include));
                    }
                }
                (last, i) = ("", i + 1);
            }
            b if word(b) => {
                let start = i;
                while i < bytes.len() && word(bytes[i]) {
                    i += 1;
                }
                last = &text[start..i];
            }
            b => {
                if !b.is_ascii_whitespace() && b != b'(' {
                    last = "";
                }
                i += 1;
            }
        }
    }
    found
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn relative_names_become_full_paths_and_other_sources_stay() {
        let dir = crate::engine::create_run_dir(&std::env::temp_dir(), "vendor_includes").unwrap();
        let (one, two) = (dir.join("a b"), dir.join("two"));
        fs::create_dir_all(one.join("data")).unwrap();
        fs::create_dir_all(&two).unwrap();
        let write = |path: PathBuf, text: &str| {
            fs::write(&path, text).unwrap();
            path
        };
        write(one.join("data/rom.txt"), "1");
        write(two.join("boot.hex"), "1");
        write(one.join("defs.vh"), "`include \"more.vh\"\n");
        write(two.join("more.vh"), "`define W 8\n");
        write(one.join("loop.vh"), "`include \"loop.vh\"\n`include \"defs.vh\"\n");
        let top = write(one.join("top.sv"), "`include \"defs.vh\"\r\n`include \"loop.vh\"\n// \"boot.hex\" \u{e4}\n/* \"boot.hex\" */
            initial $readmemh ( \"data/rom.txt\", m); core #(.FILE(\"boot.hex\")) c(); initial $display(\"data/rom.txt\");
            initial $readmemb(\"missing.mem\", n); parameter X = \"a\\\"boot.hex\";\n");
        let plain = write(two.join("plain.v"), "module plain; endmodule\n");
        let out = dir.join("out");
        let files = resolve(&[top, plain.clone()], &out).unwrap();
        assert_eq!(files[1], plain);
        let full = |p: PathBuf| p.to_string_lossy().replace('\\', "/");
        let text = fs::read_to_string(&files[0]).unwrap();
        let defs = text.split('"').nth(1).unwrap();
        assert!(defs.starts_with(&full(out.clone())) && files[0].extension().unwrap() == "sv");
        assert_eq!(fs::read_to_string(defs).unwrap(), format!("`include \"{}\"\n", full(two.join("more.vh"))));
        let again = text.split('"').nth(3).unwrap();
        assert_eq!(fs::read_to_string(again).unwrap(), format!("`include \"{}\"\n`include \"{defs}\"\n", full(one.join("loop.vh"))));
        assert_eq!(text, format!("`include \"{defs}\"\r\n`include \"{again}\"\n// \"boot.hex\" \u{e4}\n/* \"boot.hex\" */
            initial $readmemh ( \"{}\", m); core #(.FILE(\"{}\")) c(); initial $display(\"data/rom.txt\");
            initial $readmemb(\"missing.mem\", n); parameter X = \"a\\\"boot.hex\";\n",
            full(one.join("data/rom.txt")), full(two.join("boot.hex"))));
        // Text that ends in the middle of a comment or a string.
        for text in ["/*", "/* *", "\"", "\"\\", "//", "`include \"", "$readmemh(\"a.hex"] {
            names(text);
        }
        let _ = fs::remove_dir_all(dir);
    }

    /// Every open driver first asks open_tristate.py whether a source can hold a z. Without one in the files below, the
    /// answer is False only if it could read them all.
    #[test]
    fn a_driver_reads_files_beside_and_outside_the_source_folder() {
        let Some(python) = crate::engine::vendor::python() else { return };
        let dir = crate::engine::create_run_dir(&std::env::temp_dir(), "vendor_driver").unwrap();
        for folder in ["rtl", "inc", "data", "out"] {
            fs::create_dir(dir.join(folder)).unwrap();
        }
        for file in ["rtl/beside.vh", "inc/defs.vh", "inc/full.vh", "data/small.hex"] {
            fs::write(dir.join(file), "\n").unwrap();
        }
        let top = dir.join("rtl/top.v");
        fs::write(&top, format!(
            "`include \"beside.vh\"\n`include \"../inc/defs.vh\"\n`include \"{}/inc/full.vh\"\ninitial $readmemh(\"../data/small.hex\", m);\n",
            dir.to_string_lossy().replace('\\', "/"),
        )).unwrap();
        let copies = resolve(&[top], &dir.join("out")).unwrap();
        assert!(fs::read_to_string(&copies[0]).unwrap().contains("rtl/../data/small.hex"));
        let scripts = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scripts");
        let run = std::process::Command::new(python)
            .args(["-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import open_tristate as t; print(t.floats(sys.argv[2], sys.argv[3:]))"])
            .arg(scripts).arg(&dir).arg(format!("read_verilog -sv \"{}\"", copies[0].display()))
            .output().unwrap();
        assert_eq!(String::from_utf8_lossy(&run.stdout).trim(), "False", "{}", String::from_utf8_lossy(&run.stderr));
        let _ = fs::remove_dir_all(dir);
    }
}
