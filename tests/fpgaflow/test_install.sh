#!/usr/bin/env bash
# test_install.sh   scripts/install.sh with a stand-in release (no toolchain needed): it refuses prefixes it does not own (empty, /, $HOME, a non-empty directory
# without its marker), strips the archive's top-level directory, verifies the archive against SHA256SUMS.txt next to it and refuses a mismatch, and
# replaces an earlier install. Prints FAIL lines and one last line; exit status 1 on any failure.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; I="$ROOT/scripts/install.sh"; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fails=0
fail() { echo "FAIL $*"; fails=$((fails + 1)); }
export BIN_DIR="$T/bin" XDG_DATA_HOME="$T/share"
# a stand-in release laid out as scripts/package_release.sh packs it: <name>/ at the top
P="fpgaflow-studio-0.0.0-test"
mkdir -p "$T/pkg/$P/lib" "$T/rel"
printf '#!/bin/sh\necho stand-in\n' > "$T/pkg/$P/fpgaflow"; cp "$T/pkg/$P/fpgaflow" "$T/pkg/$P/fpgaflow-studio"; chmod +x "$T/pkg/$P/fpgaflow"*
echo x > "$T/pkg/$P/lib/devices.tsv"
cp "$ROOT/gui/assets/brand/app.png" "$T/pkg/$P/logicrook.png"
tar -C "$T/pkg" -czf "$T/rel/$P.tar.gz" "$P"
sums() { (cd "$T/rel" && if command -v sha256sum > /dev/null; then sha256sum "$P.tar.gz"; else shasum -a 256 "$P.tar.gz"; fi) > "$T/rel/SHA256SUMS.txt"; }
sums

# refused prefixes: nothing removed
bash "$I" --prefix "" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "an empty --prefix was accepted"
bash "$I" --prefix / --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "--prefix / was accepted"
HOME="$T/myhome"; mkdir -p "$HOME"; echo keep > "$HOME/keep"
HOME="$T/myhome" bash "$I" --prefix "$T/myhome" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "--prefix \$HOME was accepted"
HOME="$T/myhome" bash "$I" --prefix "$T/myhome/" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "--prefix \$HOME/ was accepted"
[ -f "$T/myhome/keep" ] || fail "a refused install removed a file in \$HOME"
mkdir -p "$T/other"; echo keep > "$T/other/keep"
bash "$I" --prefix "$T/other" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "a non-empty directory without the marker was accepted"
grep -q "not a LogicRook install" "$T/o" || fail "no reason given for the refused directory: $(tail -1 "$T/o")"
[ -f "$T/other/keep" ] || fail "a refused install removed a file"

# install, top directory stripped, marker written
bash "$I" --prefix "$T/inst" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 || fail "install: exit status $?: $(tail -2 "$T/o")"
[ -x "$T/inst/fpgaflow" ] && [ -f "$T/inst/lib/devices.tsv" ] || fail "install: wrong layout: $(cd "$T/inst" 2> /dev/null && find . -maxdepth 2 | tr '\n' ' ')"
[ -f "$T/inst/.fpgaflow-install" ] || fail "install: no marker"
grep -q "matches SHA256SUMS" "$T/o" || fail "install: the archive was not verified"
if [ "$(uname -s)" = Linux ]; then
    grep -Fxq "Icon=$T/inst/logicrook.png" "$XDG_DATA_HOME/applications/fpgaflow-studio.desktop" || fail "wrong desktop icon"
    cmp -s "$T/inst/logicrook.png" "$ROOT/gui/assets/brand/app.png" || fail "application icon missing"
fi
# a second install replaces the first (the marker makes the prefix ours)
echo stale > "$T/inst/stale"
bash "$I" --prefix "$T/inst" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 || fail "reinstall: exit status $?: $(tail -2 "$T/o")"
[ -e "$T/inst/stale" ] && fail "reinstall kept a file of the earlier install"

# --udev-hint prints udev instructions without requiring sudo or touching --prefix
bash "$I" --udev-hint --prefix "$T/udev_unused" > "$T/udev" 2>&1 || fail "--udev-hint failed: $(tail -2 "$T/udev")"
grep -q "/etc/udev/rules.d/70-logicrook-fpga.rules" "$T/udev" || fail "--udev-hint missing rules destination"
grep -q "udevadm control --reload-rules" "$T/udev" || fail "--udev-hint missing udevadm reload"
[ ! -e "$T/udev_unused" ] || fail "--udev-hint created --prefix"

# running a bundled install.sh directly inside an unpacked release directory (without --from-archive)
U="$T/unpacked"
mkdir -p "$U/lib"
printf '#!/bin/sh\necho stand-in\n' > "$U/fpgaflow"; cp "$U/fpgaflow" "$U/fpgaflow-studio"; chmod +x "$U/fpgaflow"*
echo x > "$U/lib/devices.tsv"
cp "$ROOT/scripts/install.sh" "$U/install.sh"; chmod +x "$U/install.sh"
cp "$ROOT/scripts/70-logicrook-fpga.rules" "$U/70-logicrook-fpga.rules"
bash "$U/install.sh" --prefix "$U" > "$T/o" 2>&1 && fail "bundled install.sh accepted installing into itself"
[ -f "$U/fpgaflow" ] || fail "refused self-install removed files"
bash "$U/install.sh" --prefix "$U/nested_prefix" > "$T/o" 2>&1 && fail "bundled install.sh accepted --prefix inside unpacked source"
[ -f "$U/fpgaflow" ] && [ ! -e "$U/nested_prefix" ] || fail "refused nested-prefix install altered files"
bash "$U/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 || fail "bundled install.sh failed: $(tail -2 "$T/o")"
[ -x "$T/inst_unpacked/fpgaflow" ] && [ -f "$T/inst_unpacked/70-logicrook-fpga.rules" ] && [ -f "$T/inst_unpacked/.fpgaflow-install" ] || fail "bundled install.sh wrong layout"
if [ "$(uname -s)" = Linux ]; then
    grep -q "70-logicrook-fpga.rules" "$T/o" || fail "Linux install did not print udev hint"
fi

# unpacked bundle placed INSIDE an existing marked prefix must be rejected BEFORE clear_prefix
echo keep_existing > "$T/inst_unpacked/keep_existing"
mkdir -p "$T/inst_unpacked/inside_bundle/lib"
cp "$U/fpgaflow" "$U/fpgaflow-studio" "$U/install.sh" "$T/inst_unpacked/inside_bundle/"
cp "$U/lib/devices.tsv" "$T/inst_unpacked/inside_bundle/lib/"
bash "$T/inst_unpacked/inside_bundle/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "install.sh accepted unpacked bundle inside existing prefix"
[ -f "$T/inst_unpacked/keep_existing" ] || fail "rejected overlapping install wiped existing prefix"
[ -f "$T/inst_unpacked/inside_bundle/fpgaflow" ] || fail "rejected overlapping install wiped source bundle"

# --from-source run from an unpacked release (missing gui/Cargo.toml) must fail BEFORE clear_prefix
bash "$U/install.sh" --from-source --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "--from-source from unpacked bundle succeeded"
[ -f "$T/inst_unpacked/keep_existing" ] || fail "failed --from-source wiped existing prefix"

# Build an isolated temp bin/ directory excluding cargo, python, and python3 for deterministic preflight/no-Python tests
ISO_BIN="$T/iso_bin"; mkdir -p "$ISO_BIN"
for tool in bash sh tar gzip awk sed grep find mkdir rm cp mv mktemp dirname basename ls cat head tail tr wc cut chmod ln uname sha256sum shasum env readlink; do
	p="$(command -v "$tool" 2>/dev/null || true)"
	if [ -n "$p" ]; then
		cat > "$ISO_BIN/$tool" <<EOF
#!/bin/sh
exec "$p" "\$@"
EOF
		chmod +x "$ISO_BIN/$tool"
	fi
done

# --from-source with missing cargo (isolated PATH) must fail BEFORE clear_prefix
PATH="$ISO_BIN" "$ISO_BIN/bash" "$I" --from-source --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "--from-source without cargo succeeded"
[ -f "$T/inst_unpacked/keep_existing" ] || fail "failed --from-source (missing cargo) wiped existing prefix"

# --from-source with --prefix INSIDE the source checkout must fail BEFORE clear_prefix (bidirectional overlap)
FR="$T/fake_repo"
mkdir -p "$FR/gui" "$FR/scripts" "$FR/lib" "$FR/existing_inst"
echo '[package]' > "$FR/gui/Cargo.toml"
echo x > "$FR/lib/devices.tsv"
cp "$ROOT/scripts/install.sh" "$FR/scripts/install.sh"; chmod +x "$FR/scripts/install.sh"
for b in build_linux_backend.sh build_macos_backend.sh build_win64_backend.sh; do
	printf '#!/bin/sh\nexit 0\n' > "$FR/scripts/$b"; chmod +x "$FR/scripts/$b"
done
echo marker > "$FR/existing_inst/.fpgaflow-install"
echo keep_in_repo > "$FR/existing_inst/keep_in_repo"
bash "$FR/scripts/install.sh" --from-source --prefix "$FR/existing_inst" > "$T/o" 2>&1 && fail "--from-source accepted --prefix inside source checkout"
[ -f "$FR/existing_inst/keep_in_repo" ] || fail "rejected --from-source overlap wiped existing prefix"
[ -f "$FR/gui/Cargo.toml" ] || fail "rejected --from-source overlap damaged source checkout"

# --from-source with non-executable builder must fail BEFORE clear_prefix
FR2="$T/fake_repo_nox"
mkdir -p "$FR2/gui" "$FR2/scripts" "$FR2/lib"
echo '[package]' > "$FR2/gui/Cargo.toml"
echo x > "$FR2/lib/devices.tsv"
cp "$ROOT/scripts/install.sh" "$FR2/scripts/install.sh"; chmod +x "$FR2/scripts/install.sh"
for b in build_linux_backend.sh build_macos_backend.sh build_win64_backend.sh; do
	# No #! header and mode 0644 so [ -x ] is false on both POSIX and Windows Git Bash
	echo "not executable" > "$FR2/scripts/$b"; chmod 0644 "$FR2/scripts/$b"
done
bash "$FR2/scripts/install.sh" --from-source --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "--from-source accepted non-executable builder"
[ -f "$T/inst_unpacked/keep_existing" ] || fail "failed --from-source (non-executable builder) wiped existing prefix"

# --from-source with an executable directory at the builder path must fail BEFORE clear_prefix
FR3="$T/fake_repo_dirbuilder"
mkdir -p "$FR3/gui" "$FR3/scripts" "$FR3/lib"
echo '[package]' > "$FR3/gui/Cargo.toml"
echo x > "$FR3/lib/devices.tsv"
cp "$ROOT/scripts/install.sh" "$FR3/scripts/install.sh"; chmod +x "$FR3/scripts/install.sh"
for b in build_linux_backend.sh build_macos_backend.sh build_win64_backend.sh; do
	mkdir -p "$FR3/scripts/$b"
done
bash "$FR3/scripts/install.sh" --from-source --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "--from-source accepted directory at builder path"
[ -f "$T/inst_unpacked/keep_existing" ] || fail "failed --from-source (directory builder) wiped existing prefix"

# archive security: escaping symlinks, absolute symlinks, symlinked top-level dir, and incoming .fpgaflow-install markers
py_cmd=""
for cand in python3 python; do
	if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info[0] >= 3 else 1)' >/dev/null 2>&1; then
		py_cmd="$cand"; break
	fi
done
if [ -n "$py_cmd" ]; then
	py_t="$T"
	if command -v cygpath >/dev/null 2>&1; then py_t="$(cygpath -m "$T")"; fi
	echo untouched > "$T/victim"
	"$py_cmd" - "$py_t" <<'PY'
import io, sys, tarfile
from pathlib import Path

t = Path(sys.argv[1])

def make_tar(name, items):
    with tarfile.open(t / name, "w:gz") as tf:
        for path, kind, payload in items:
            ti = tarfile.TarInfo(path)
            if kind == "file":
                data = payload.encode("utf-8")
                ti.size = len(data)
                ti.mode = 0o755
                tf.addfile(ti, io.BytesIO(data))
            elif kind == "dir":
                ti.type = tarfile.DIRTYPE
                ti.mode = 0o755
                tf.addfile(ti)
            elif kind == "sym":
                ti.type = tarfile.SYMTYPE
                ti.linkname = payload
                tf.addfile(ti)
            elif kind == "lnk":
                ti.type = tarfile.LNKTYPE
                ti.linkname = payload
                tf.addfile(ti)

make_tar("bad_escape.tar.gz", [
    ("pkg", "dir", ""),
    ("pkg/fpgaflow", "file", "#!/bin/sh\necho x\n"),
    ("pkg/escape", "sym", "../victim"),
])
make_tar("bad_abs.tar.gz", [
    ("pkg", "dir", ""),
    ("pkg/fpgaflow", "file", "#!/bin/sh\necho x\n"),
    ("pkg/abslink", "sym", "/etc/passwd"),
])
make_tar("bad_marker_sym.tar.gz", [
    ("pkg", "dir", ""),
    ("pkg/fpgaflow", "file", "#!/bin/sh\necho x\n"),
    ("pkg/.fpgaflow-install", "sym", "../victim"),
])
make_tar("bad_top_sym.tar.gz", [
    ("pkg", "sym", "/tmp"),
])
make_tar("good_internal_sym.tar.gz", [
    ("pkg", "dir", ""),
    ("pkg/bin", "dir", ""),
    ("pkg/bin/fpgaflow", "file", "#!/bin/sh\necho ok\n"),
    ("pkg/fpgaflow", "sym", "bin/fpgaflow"),
    ("pkg/fpgaflow-studio", "file", "#!/bin/sh\necho ok\n"),
])
# Large archives (~4,000 entries + early symlink / early hardlink) to catch SIGPIPE in no-Python grep fallback
large_pad = [(f"pkg/pad/file_{idx:04d}.txt", "file", "x") for idx in range(4000)]
make_tar("bad_large_escape.tar.gz", [
    ("pkg", "dir", ""),
    ("pkg/early_escape", "sym", "../victim"),
    ("pkg/fpgaflow", "file", "#!/bin/sh\necho x\n"),
    *large_pad,
])
make_tar("bad_large_hardlink.tar.gz", [
    ("pkg", "dir", ""),
    ("pkg/fpgaflow", "file", "#!/bin/sh\necho x\n"),
    ("pkg/early_hardlink", "lnk", "pkg/fpgaflow"),
    *large_pad,
])
PY
	for bad_arc in bad_escape.tar.gz bad_abs.tar.gz bad_marker_sym.tar.gz bad_top_sym.tar.gz; do
		bash "$I" --prefix "$T/inst_unpacked" --from-archive "$T/$bad_arc" > "$T/o" 2>&1 && fail "malicious archive $bad_arc was accepted"
		[ -f "$T/inst_unpacked/keep_existing" ] || fail "rejected archive $bad_arc wiped existing prefix"
		[ "$(cat "$T/victim")" = "untouched" ] || fail "rejected archive $bad_arc modified file outside prefix"
	done
	# No-Python fallback: clean archive succeeds, while small and 4,000-entry symlink/hardlink archives fail closed without wiping existing prefix
	PATH="$ISO_BIN" "$ISO_BIN/bash" "$I" --prefix "$T/inst_nopy_ok" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 || fail "no-Python clean archive install failed: $(tail -2 "$T/o")"
	[ -x "$T/inst_nopy_ok/fpgaflow" ] || fail "no-Python clean archive install missing binary"
	for bad_arc in bad_escape.tar.gz bad_marker_sym.tar.gz bad_large_escape.tar.gz bad_large_hardlink.tar.gz; do
		PATH="$ISO_BIN" "$ISO_BIN/bash" "$I" --prefix "$T/inst_unpacked" --from-archive "$T/$bad_arc" > "$T/o" 2>&1 && fail "no-Python fallback accepted symlink/hardlink archive $bad_arc"
		[ -f "$T/inst_unpacked/keep_existing" ] || fail "no-Python fallback rejected $bad_arc but wiped existing prefix"
		[ "$(cat "$T/victim")" = "untouched" ] || fail "no-Python fallback modified file outside prefix"
	done
	# Incoming regular .fpgaflow-install inside an unpacked bundle must also be rejected
	UB="$T/unpacked_marker"; cp -a "$U" "$UB"
	echo spoof > "$UB/.fpgaflow-install"
	bash "$UB/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "unpacked bundle with incoming .fpgaflow-install was accepted"
	[ -f "$T/inst_unpacked/keep_existing" ] || fail "rejected incoming-marker bundle wiped existing prefix"
	# Valid internal relative symlink inside archive must succeed when OS extraction allows symlinks
	if ln -s "$T/victim" "$T/sym_probe" 2>/dev/null && [ -L "$T/sym_probe" ]; then
		rm -f "$T/sym_probe"
		bash "$I" --prefix "$T/inst_good_sym" --from-archive "$T/good_internal_sym.tar.gz" > "$T/o" 2>&1 || fail "archive with valid internal symlink was refused: $(tail -2 "$T/o")"
		# Invoking bundled install.sh through a symlinked unpacked bundle root (including ./ spelling) must be refused
		ln -s "$U" "$T/unpacked_root_link"
		bash "$T/unpacked_root_link/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "symlinked unpacked bundle root was accepted"
		[ -f "$T/inst_unpacked/keep_existing" ] || fail "rejected symlinked unpacked root wiped existing prefix"
		bash "$T/unpacked_root_link/./install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "symlinked unpacked bundle root (./ spelling) was accepted"
		[ -f "$T/inst_unpacked/keep_existing" ] || fail "rejected symlinked unpacked root (./ spelling) wiped existing prefix"
		# Symlinked .fpgaflow-install inside an existing prefix must be refused without touching target
		mkdir -p "$T/sym_marker_prefix"
		ln -s "$T/victim" "$T/sym_marker_prefix/.fpgaflow-install"
		bash "$I" --prefix "$T/sym_marker_prefix" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "prefix with symlinked .fpgaflow-install was accepted"
		[ "$(cat "$T/victim")" = "untouched" ] || fail "symlinked .fpgaflow-install target was modified"
		# Symlinked --prefix itself must be refused
		ln -s "$T/inst_unpacked" "$T/sym_prefix"
		bash "$I" --prefix "$T/sym_prefix" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "symlinked --prefix was accepted"
		# Unpacked bundle containing an escaping symlink (and dangling symlink under no-Python fallback) must be refused
		UE="$T/unpacked_escape"; cp -a "$U" "$UE"
		ln -s "../victim" "$UE/escape_link"
		bash "$UE/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "unpacked bundle with escaping symlink was accepted"
		[ -f "$T/inst_unpacked/keep_existing" ] || fail "rejected escaping-symlink bundle wiped existing prefix"
		UD="$T/unpacked_dangling"; cp -a "$U" "$UD"
		ln -s "../nonexistent_outside" "$UD/dangling_link"
		PATH="$ISO_BIN" "$ISO_BIN/bash" "$UD/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "no-Python fallback accepted dangling symlink in unpacked bundle"
		[ -f "$T/inst_unpacked/keep_existing" ] || fail "no-Python fallback rejected dangling symlink but wiped existing prefix"
		UR="$T/unpacked_regsym"; cp -a "$U" "$UR"
		ln -s "../victim" "$UR/reg_sym"
		PATH="$ISO_BIN" "$ISO_BIN/bash" "$UR/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 && fail "no-Python fallback accepted regular-file symlink in unpacked bundle"
		[ -f "$T/inst_unpacked/keep_existing" ] || fail "no-Python fallback rejected regular-file symlink but wiped existing prefix"
	fi
fi

# a changed archive is refused
echo junk >> "$T/rel/$P.tar.gz"
bash "$I" --prefix "$T/inst2" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "an archive that does not match SHA256SUMS.txt was installed"
grep -q "does not match" "$T/o" || fail "no reason given for the mismatch: $(tail -1 "$T/o")"
[ -e "$T/inst2/fpgaflow" ] && fail "the mismatching archive was unpacked"

if [ $fails = 0 ]; then echo "install.sh: refuses foreign prefixes, strips the top directory, verifies SHA256SUMS.txt, replaces its own install"; exit 0; fi
echo "install tests: $fails failures"; exit 1
