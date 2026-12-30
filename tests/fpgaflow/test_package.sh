#!/usr/bin/env bash
# test_package.sh   scripts/package_release.sh with a stand-in bundle (no toolchain needed): it makes an app-only archive without chip data and a full one
# with it, one chip database pack per family holding that family's paths and a manifest of the app's version, a pack list (fpgaflow-db.json) whose sizes
# and SHA-256 match the packs, and SHA256SUMS.txt; it refuses a bundle that lacks a family's data. Prints FAIL lines and one last line; exit status 1 on
# any failure.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; PK="$ROOT/scripts/package_release.sh"; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fails=0
fail() { echo "FAIL $*"; fails=$((fails + 1)); }
sha() { if command -v sha256sum > /dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
DBV="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$ROOT/gui/Cargo.toml" | head -1)"

# a stand-in full bundle, laid out as the Linux builder stages it (plus a stale unused libtrellis.so)
S="$T/stage"; SH="$S/toolchain/share"
mkdir -p "$S/lib" "$S/toolchain/bin" "$S/toolchain/lib" "$SH/yosys"
echo tool > "$S/toolchain/bin/fpgaflow-synth"; echo x > "$S/lib/devices.tsv"; echo y > "$SH/yosys/cells.v"
echo stale > "$S/toolchain/lib/libtrellis.so"
for p in icebox/chipdb-1k.txt nextpnr/ice40/chipdb-1k.bin trellis/database/ECP5/LFE5U-25F/tilegrid.json trellis/database/devices.json \
	trellis/database/COPYING trellis/database/README.md nextpnr/ecp5/chipdb-25k.bin trellis/database/MachXO/LCMXO256/tilegrid.json \
	trellis/database/MachXO2/LCMXO2-1200/tilegrid.json trellis/database/MachXO3/LCMXO3-1300/tilegrid.json \
	trellis/database/MachXO3D/LCMXO3D-4300/tilegrid.json nextpnr/machxo2/chipdb-1200.bin oxide/LIFCL/LIFCL-40/tilegrid.json nextpnr/nexus/chipdb-LIFCL.bin; do
	mkdir -p "$SH/$(dirname "$p")"; echo "$p" > "$SH/$p"
done

O="$T/out"
bash "$PK" --platform linux-test --stage "$S" --version 9.9.9 --out-dir "$O" --db-packs > "$T/log" 2>&1 || fail "package_release.sh: exit status $?: $(tail -2 "$T/log")"
A="$O/fpgaflow-studio-9.9.9-linux-test.tar.gz"; F="$O/fpgaflow-studio-9.9.9-linux-test-full.tar.gz"
[ -f "$A" ] || fail "no app-only archive"
[ -f "$F" ] || fail "no full archive"
if [ -f "$A" ]; then
	tar -tzf "$A" > "$T/a"
	grep -q 'toolchain/share/yosys/cells.v' "$T/a" || fail "the app-only archive lost the Yosys data"
	grep -q -E 'share/(icebox|trellis|oxide|nextpnr)' "$T/a" && fail "the app-only archive holds chip data: $(grep -m1 -E 'share/(icebox|trellis|oxide|nextpnr)' "$T/a")"
	grep -q '^fpgaflow-studio-9.9.9-linux-test/install.sh$' "$T/a" || fail "the app-only Linux archive lacks install.sh"
	grep -q '^fpgaflow-studio-9.9.9-linux-test/70-logicrook-fpga.rules$' "$T/a" || fail "the app-only Linux archive lacks 70-logicrook-fpga.rules"
	grep -q 'libtrellis\.so' "$T/a" && fail "the app-only Linux archive still contains unused libtrellis.so"
fi
if [ -f "$F" ]; then
	tar -tzf "$F" > "$T/f"
	for p in icebox/chipdb-1k.txt nextpnr/machxo2/chipdb-1200.bin oxide/LIFCL/LIFCL-40/tilegrid.json; do
		grep -q "toolchain/share/$p" "$T/f" || fail "the full archive lacks $p"
	done
	grep -q '^fpgaflow-studio-9.9.9-linux-test/install.sh$' "$T/f" || fail "the full Linux archive lacks install.sh"
	grep -q '^fpgaflow-studio-9.9.9-linux-test/70-logicrook-fpga.rules$' "$T/f" || fail "the full Linux archive lacks 70-logicrook-fpga.rules"
	grep -q 'libtrellis\.so' "$T/f" && fail "the full Linux archive still contains unused libtrellis.so"
fi
for fam in ice40 ecp5 machxo nexus; do
	P="$O/fpgaflow-db-$fam-9.9.9.tar.gz"
	[ -f "$P" ] || { fail "no $fam pack"; continue; }
	tar -tzf "$P" > "$T/p"
	grep -q "^fpgaflow-db-$fam-9.9.9/fpgaflow-db.json$" "$T/p" || fail "the $fam pack has no manifest"
	tar -xzOf "$P" "fpgaflow-db-$fam-9.9.9/fpgaflow-db.json" | grep -q "\"family\":\"$fam\",\"version\":\"$DBV\"" || fail "the $fam manifest does not name $fam and version $DBV"
	grep -q '/yosys/' "$T/p" && fail "the $fam pack holds Yosys data"
	grep -q "\"file\":\"fpgaflow-db-$fam-9.9.9.tar.gz\",\"size\":$(wc -c < "$P" | tr -d ' '),\"sha256\":\"$(sha "$P")\"" "$O/fpgaflow-db.json" \
		|| fail "fpgaflow-db.json does not list the $fam pack with its size and SHA-256"
	grep -q " fpgaflow-db-$fam-9.9.9.tar.gz$" "$O/SHA256SUMS.txt" || fail "SHA256SUMS.txt lacks the $fam pack"
done
tar -tzf "$O/fpgaflow-db-ice40-9.9.9.tar.gz" | grep -q 'nextpnr/ecp5' && fail "the iCE40 pack holds ECP5 data"
tar -tzf "$O/fpgaflow-db-machxo-9.9.9.tar.gz" | grep -q 'trellis/database/devices.json' || fail "the MachXO pack lacks the Trellis device list"
grep -q "\"version\": \"$DBV\"" "$O/fpgaflow-db.json" || fail "fpgaflow-db.json does not give version $DBV"
python3 -c 'pass' > /dev/null 2>&1 && { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert len(d["packs"]) == 4' "$O/fpgaflow-db.json" 2> /dev/null || fail "fpgaflow-db.json is not valid JSON with 4 packs"; }

# Linux libtrellis.so retention tests (SHT_DYNAMIC in a shared library, sectionless PT_DYNAMIC-only ELF, and inconclusive ELF)
py_cmd=""
for cand in python3 python; do
	if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info[0] >= 3 else 1)' >/dev/null 2>&1; then
		py_cmd="$cand"; break
	fi
done
if [ -n "$py_cmd" ]; then
	py_t="$T"
	if command -v cygpath >/dev/null 2>&1; then py_t="$(cygpath -m "$T")"; fi
	"$py_cmd" - "$py_t" <<'PY'
import struct, sys
from pathlib import Path

out = Path(sys.argv[1])

# 1. Valid ELF64 with SHT_DYNAMIC referencing libtrellis.so (e.g. a shared library under toolchain/lib/)
dyn = struct.pack("<qQqQ", 1, 1, 0, 0)  # DT_NEEDED=1 -> offset 1, DT_NULL
dynstr = b"\0libtrellis.so\0"
shstrtab = b"\0.dynamic\0.dynstr\0.shstrtab\0"
body = dyn + dynstr + shstrtab
pad = (-len(body)) % 8
shoff = 64 + len(body) + pad
ehdr = struct.pack(
    "<16sHHIQQQIHHHHHH",
    b"\x7fELF\x02\x01\x01" + b"\0" * 9,
    3, 62, 1, 0, 0, shoff, 0, 64, 0, 0, 64, 4, 3,
)
sh_null = struct.pack("<IIQQQQIIQQ", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
sh_dyn = struct.pack("<IIQQQQIIQQ", 1, 6, 0, 0, 64, len(dyn), 2, 0, 8, 16)
sh_str = struct.pack("<IIQQQQIIQQ", 10, 3, 0, 0, 64 + len(dyn), len(dynstr), 0, 0, 1, 0)
sh_shstr = struct.pack("<IIQQQQIIQQ", 18, 3, 0, 0, 64 + len(dyn) + len(dynstr), len(shstrtab), 0, 0, 1, 0)
(out / "elf_sht_dynamic.so").write_bytes(ehdr + body + b"\0" * pad + sh_null + sh_dyn + sh_str + sh_shstr)

# 2. Valid sectionless (e_shoff=0, e_shnum=0) ELF64 with PT_LOAD + PT_DYNAMIC referencing libtrellis.so
base_va = 0x400000
dyn_off = 64 + 2 * 56  # 176
str_off = dyn_off + 4 * 16  # 240
dyn2 = struct.pack("<qQqQqQqQ", 1, 1, 5, base_va + str_off, 10, len(dynstr), 0, 0)
total = str_off + len(dynstr)
ehdr2 = struct.pack(
    "<16sHHIQQQIHHHHHH",
    b"\x7fELF\x02\x01\x01" + b"\0" * 9,
    3, 62, 1, 0, 64, 0, 0, 64, 56, 2, 0, 0, 0,
)
ph_load = struct.pack("<IIQQQQQQ", 1, 5, 0, base_va, base_va, total, total, 0x1000)
ph_dyn = struct.pack("<IIQQQQQQ", 2, 6, dyn_off, base_va + dyn_off, base_va + dyn_off, len(dyn2), len(dyn2), 8)
(out / "elf_pt_dynamic_only").write_bytes(ehdr2 + ph_load + ph_dyn + dyn2 + dynstr)

# 3. Valid ELF64 with path-qualified DT_NEEDED ($ORIGIN/../lib/libtrellis.so) via PT_DYNAMIC + SHT_DYNAMIC
dynstr_pq = b"\0$ORIGIN/../lib/libtrellis.so\0"
dyn_pq = struct.pack("<qQqQqQqQ", 1, 1, 5, base_va + str_off, 10, len(dynstr_pq), 0, 0)
total_pq = str_off + len(dynstr_pq)
ph_load_pq = struct.pack("<IIQQQQQQ", 1, 5, 0, base_va, base_va, total_pq, total_pq, 0x1000)
ph_dyn_pq = struct.pack("<IIQQQQQQ", 2, 6, dyn_off, base_va + dyn_off, base_va + dyn_off, len(dyn_pq), len(dyn_pq), 8)
(out / "elf_path_qualified").write_bytes(ehdr2 + ph_load_pq + ph_dyn_pq + dyn_pq + dynstr_pq)

# 4. Malformed/header-only ELF64 with neither program headers nor section headers (inconclusive)
(out / "elf_inconclusive").write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 57)
PY

	SL1="$T/linux_keep_sht"; cp -a "$S" "$SL1"
	cp "$T/elf_sht_dynamic.so" "$SL1/toolchain/lib/libhelper.so"
	bash "$PK" --platform linux-test --stage "$SL1" --version 9.9.6 --out-dir "$T/out_l1" > "$T/log" 2>&1 || fail "linux SHT_DYNAMIC stage refused: $(tail -3 "$T/log")"
	tar -tzf "$T/out_l1/fpgaflow-studio-9.9.6-linux-test.tar.gz" > "$T/l1"
	grep -q 'toolchain/lib/libtrellis\.so$' "$T/l1" || fail "libtrellis.so was dropped despite SHT_DYNAMIC DT_NEEDED in toolchain/lib/libhelper.so"

	SL2="$T/linux_keep_pt"; cp -a "$S" "$SL2"
	cp "$T/elf_pt_dynamic_only" "$SL2/toolchain/bin/fpgaflow-pack-ecp5"
	bash "$PK" --platform linux-test --stage "$SL2" --version 9.9.5 --out-dir "$T/out_l2" > "$T/log" 2>&1 || fail "linux PT_DYNAMIC-only stage refused: $(tail -3 "$T/log")"
	tar -tzf "$T/out_l2/fpgaflow-studio-9.9.5-linux-test.tar.gz" > "$T/l2"
	grep -q 'toolchain/lib/libtrellis\.so$' "$T/l2" || fail "libtrellis.so was dropped despite sectionless PT_DYNAMIC DT_NEEDED"

	SL_PQ="$T/linux_keep_pq"; cp -a "$S" "$SL_PQ"
	cp "$T/elf_path_qualified" "$SL_PQ/toolchain/bin/fpgaflow-pack-ecp5"
	bash "$PK" --platform linux-test --stage "$SL_PQ" --version 9.9.3 --out-dir "$T/out_lpq" > "$T/log" 2>&1 || fail "linux path-qualified DT_NEEDED stage refused: $(tail -3 "$T/log")"
	tar -tzf "$T/out_lpq/fpgaflow-studio-9.9.3-linux-test.tar.gz" > "$T/lpq_app"
	tar -tzf "$T/out_lpq/fpgaflow-studio-9.9.3-linux-test-full.tar.gz" > "$T/lpq_full"
	grep -q 'toolchain/lib/libtrellis\.so$' "$T/lpq_app" || fail "libtrellis.so was dropped from app-only archive despite path-qualified DT_NEEDED"
	grep -q 'toolchain/lib/libtrellis\.so$' "$T/lpq_full" || fail "libtrellis.so was dropped from full archive despite path-qualified DT_NEEDED"

	SL3="$T/linux_keep_inc"; cp -a "$S" "$SL3"
	cp "$T/elf_inconclusive" "$SL3/toolchain/bin/bad-elf"
	bash "$PK" --platform linux-test --stage "$SL3" --version 9.9.4 --out-dir "$T/out_l3" > "$T/log" 2>&1 || fail "linux inconclusive ELF stage refused: $(tail -3 "$T/log")"
	tar -tzf "$T/out_l3/fpgaflow-studio-9.9.4-linux-test.tar.gz" > "$T/l3"
	grep -q 'toolchain/lib/libtrellis\.so$' "$T/l3" || fail "libtrellis.so was dropped despite inconclusive ELF inspection"
fi

# Windows DLL shadowing/hygiene gate
SW="$T/win_stage"
cp -a "$S" "$SW"
rm -f "$SW/toolchain/lib/libtrellis.so"
mkdir -p "$SW/toolchain/lib/ivl"
echo v2 > "$SW/toolchain/bin/libstdc++-6.dll"
echo ivl > "$SW/toolchain/lib/ivl/ivl.exe"
bash "$PK" --platform windows-test --stage "$SW" --version 9.9.7 --out-dir "$T/out_win_ok" > "$T/log" 2>&1 || fail "clean windows bundle refused: $(tail -3 "$T/log")"
[ -f "$T/out_win_ok/fpgaflow-studio-9.9.7-windows-test.zip" ] || fail "no windows app-only zip"

echo v1-stale > "$SW/toolchain/lib/ivl/libstdc++-6.dll"
bash "$PK" --platform windows-test --stage "$SW" --version 9.9.7 --out-dir "$T/out_win_bad1" > "$T/log" 2>&1 && fail "mismatched shadowing DLL in lib/ivl was packaged"
grep -q "shadowing DLL mismatch" "$T/log" || fail "no shadowing diagnostic for mismatched DLL: $(tail -3 "$T/log")"

echo v2 > "$SW/toolchain/lib/ivl/libstdc++-6.dll"
bash "$PK" --platform windows-test --stage "$SW" --version 9.9.7 --out-dir "$T/out_win_bad2" > "$T/log" 2>&1 && fail "duplicate MSYS2 DLL in lib/ivl was packaged"
grep -q "duplicate MSYS2 DLL" "$T/log" || fail "no duplicate diagnostic for lib/ivl DLL: $(tail -3 "$T/log")"

# Nested-vs-nested mismatched DLL conflict must also fail
rm -f "$SW/toolchain/lib/ivl/libstdc++-6.dll"
mkdir -p "$SW/toolchain/lib/sub_a" "$SW/toolchain/lib/sub_b"
echo a > "$SW/toolchain/lib/sub_a/nested_dup.dll"
echo b > "$SW/toolchain/lib/sub_b/nested_dup.dll"
bash "$PK" --platform windows-test --stage "$SW" --version 9.9.7 --out-dir "$T/out_win_bad3" > "$T/log" 2>&1 && fail "nested-vs-nested mismatched DLL was packaged"
grep -q "shadowing DLL mismatch" "$T/log" || fail "no shadowing diagnostic for nested-vs-nested mismatch: $(tail -3 "$T/log")"

# a bundle without a family's data is refused
rm -rf "$SH/oxide"
bash "$PK" --platform linux-test --stage "$S" --version 9.9.8 --out-dir "$T/out2" > "$T/log" 2>&1 && fail "a bundle without the Nexus data was packaged"
grep -q "oxide is missing" "$T/log" || fail "no reason given for the refused bundle: $(tail -1 "$T/log")"

# helper to verify a packaged macOS archive (both .tar.gz and .dmg when hdiutil is present)
check_macos_archive() {
	local out_dir="$1" base="$2" label="$3" pkg="${2%-full}"
	if [ -f "$out_dir/$base.tar.gz" ]; then
		tar -tzf "$out_dir/$base.tar.gz" > "$T/m"
		grep -q "^${pkg}/LogicRook Studio.app/Contents/Resources/Guide.html$" "$T/m" || fail "$label ($base.tar.gz) lacks .app Resources Guide.html"
		grep -q "^${pkg}/LogicRook Studio.app/Contents/Resources/handbook/docs/guide/index.html$" "$T/m" || fail "$label ($base.tar.gz) lacks .app Resources handbook"
		grep -q "^${pkg}/Guide.html$" "$T/m" || fail "$label ($base.tar.gz) lacks top-level Guide.html"
	elif [ -f "$out_dir/$base.dmg" ] && command -v hdiutil > /dev/null 2>&1; then
		local mnt="$T/mnt-$base"
		mkdir -p "$mnt"
		if hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$out_dir/$base.dmg" > /dev/null 2>&1; then
			[ -f "$mnt/LogicRook Studio.app/Contents/Resources/Guide.html" ] || fail "$label ($base.dmg) lacks .app Resources Guide.html"
			[ -f "$mnt/LogicRook Studio.app/Contents/Resources/handbook/docs/guide/index.html" ] || fail "$label ($base.dmg) lacks .app Resources handbook"
			[ -f "$mnt/Guide.html" ] || fail "$label ($base.dmg) lacks top-level Guide.html"
			hdiutil detach "$mnt" > /dev/null 2>&1 || true
		else
			fail "$label: failed to mount $base.dmg with hdiutil"
		fi
	else
		fail "$label: missing packaged macOS archive $base (.tar.gz or .dmg)"
	fi
}

make_macos_stage() {
	local ms="$1" mres="$1/LogicRook Studio.app/Contents/Resources" msh="$1/LogicRook Studio.app/Contents/Resources/toolchain/share"
	mkdir -p "$ms/LogicRook Studio.app/Contents/MacOS" "$mres/toolchain/bin" "$msh/yosys"
	echo app > "$ms/LogicRook Studio.app/Contents/MacOS/fpgaflow-studio"
	echo tool > "$mres/toolchain/bin/fpgaflow-synth"; echo y > "$msh/yosys/cells.v"
	for p in icebox/chipdb-1k.txt nextpnr/ice40/chipdb-1k.bin trellis/database/ECP5/LFE5U-25F/tilegrid.json trellis/database/devices.json \
		trellis/database/COPYING trellis/database/README.md nextpnr/ecp5/chipdb-25k.bin trellis/database/MachXO/LCMXO256/tilegrid.json \
		trellis/database/MachXO2/LCMXO2-1200/tilegrid.json trellis/database/MachXO3/LCMXO3-1300/tilegrid.json \
		trellis/database/MachXO3D/LCMXO3D-4300/tilegrid.json nextpnr/machxo2/chipdb-1200.bin oxide/LIFCL/LIFCL-40/tilegrid.json nextpnr/nexus/chipdb-LIFCL.bin; do
		mkdir -p "$msh/$(dirname "$p")"; echo "$p" > "$msh/$p"
	done
}

# 1) Fallback macOS stage where Guide.html and handbook/ start at the stage root
MS="$T/macos-stage"
make_macos_stage "$MS"
mkdir -p "$MS/handbook/docs/guide"
echo guide > "$MS/Guide.html"; echo index > "$MS/handbook/docs/guide/index.html"
MO="$T/macos-out"
bash "$PK" --platform macos-test --stage "$MS" --version 9.9.9 --out-dir "$MO" > "$T/mlog" 2>&1 || fail "package_release.sh (macos fallback): exit status $?: $(tail -2 "$T/mlog")"
check_macos_archive "$MO" "fpgaflow-studio-9.9.9-macos-test" "macos fallback app-only"
check_macos_archive "$MO" "fpgaflow-studio-9.9.9-macos-test-full" "macos fallback full"

# 2) Real release_files.py-staged macOS .app layout + offline link verification
PY=""
for cand in python3 python; do
	if command -v "$cand" > /dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info[0] >= 3 else 1)' > /dev/null 2>&1; then
		PY="$cand"; break
	fi
done
if [ -n "$PY" ]; then
	MS2="$T/macos-release-stage"
	make_macos_stage "$MS2"
	PY_ROOT="$ROOT"; PY_MS2="$MS2"
	if command -v cygpath > /dev/null 2>&1; then PY_ROOT="$(cygpath -m "$ROOT")"; PY_MS2="$(cygpath -m "$MS2")"; fi
	"$PY" -B - "$PY_ROOT" "$PY_MS2" <<'PY' || fail "release_files.py macOS handbook staging/link check failed"
import os, re, sys
from pathlib import Path
from urllib.parse import unquote

root, stage = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(root / "scripts"))
import release_files

release_files.include_handbook(stage)
res = stage / "LogicRook Studio.app" / "Contents" / "Resources"
assert (res / "Guide.html").is_file(), "Missing Resources/Guide.html"
assert "location.hash" in (res / "Guide.html").read_text(encoding="utf-8")
assert (res / "handbook/docs/guide/index.html").is_file(), "Missing Resources/handbook/docs/guide/index.html"
top_guide = (stage / "Guide.html").read_text(encoding="utf-8")
assert "LogicRook%20Studio.app/Contents/Resources/handbook/docs/guide/index.html" in top_guide
assert "location.hash" in top_guide
if os.name != "nt":
    assert (stage / "handbook").is_symlink(), "Expected POSIX symlink stage/handbook -> .app Resources/handbook"
    assert os.readlink(stage / "handbook") == "LogicRook Studio.app/Contents/Resources/handbook"
else:
    assert not (stage / "handbook").exists(), "Should not duplicate handbook dir outside .app"

hb = res / "handbook"
for rel_md in ("docs/performance.md", "results/build-performance/log.md", "results/build-performance/README.md"):
    md = hb / rel_md
    assert md.is_file(), f"Missing staged {rel_md}"
    for m in re.finditer(r"\]\(([^()\s]+)\)", md.read_text(encoding="utf-8")):
        href = m.group(1)
        if re.match(r"^(https?://|mailto:|data:)", href):
            continue
        rel = unquote(href.partition("#")[0])
        if rel:
            assert (md.parent / rel).resolve().exists(), f"Broken offline link {href} in staged {rel_md}"
PY
	MO2="$T/macos-release-out"
	bash "$PK" --platform macos-test --stage "$MS2" --version 9.9.9 --out-dir "$MO2" > "$T/mlog2" 2>&1 || fail "package_release.sh (macos release_files): exit status $?: $(tail -2 "$T/mlog2")"
	check_macos_archive "$MO2" "fpgaflow-studio-9.9.9-macos-test" "macos release_files app-only"
	check_macos_archive "$MO2" "fpgaflow-studio-9.9.9-macos-test-full" "macos release_files full"
fi

if [ $fails = 0 ]; then echo "package_release: all checks passed"; exit 0; fi
echo "package_release: $fails failed"; exit 1
