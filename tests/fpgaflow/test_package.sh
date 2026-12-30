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

# a stand-in full bundle, laid out as the Linux builder stages it
S="$T/stage"; SH="$S/toolchain/share"
mkdir -p "$S/lib" "$S/toolchain/bin" "$SH/yosys"
echo tool > "$S/toolchain/bin/fpgaflow-synth"; echo x > "$S/lib/devices.tsv"; echo y > "$SH/yosys/cells.v"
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
fi
if [ -f "$F" ]; then
	tar -tzf "$F" > "$T/f"
	for p in icebox/chipdb-1k.txt nextpnr/machxo2/chipdb-1200.bin oxide/LIFCL/LIFCL-40/tilegrid.json; do
		grep -q "toolchain/share/$p" "$T/f" || fail "the full archive lacks $p"
	done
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

# a bundle without a family's data is refused
rm -rf "$SH/oxide"
bash "$PK" --platform linux-test --stage "$S" --version 9.9.8 --out-dir "$T/out2" > "$T/log" 2>&1 && fail "a bundle without the Nexus data was packaged"
grep -q "oxide is missing" "$T/log" || fail "no reason given for the refused bundle: $(tail -1 "$T/log")"

# a macOS .app stage keeps Guide.html and handbook/ inside LogicRook Studio.app/Contents/Resources
MS="$T/macos-stage"; MRES="$MS/LogicRook Studio.app/Contents/Resources"; MSH="$MRES/toolchain/share"
mkdir -p "$MS/LogicRook Studio.app/Contents/MacOS" "$MRES/toolchain/bin" "$MSH/yosys" "$MS/handbook/docs/guide"
echo app > "$MS/LogicRook Studio.app/Contents/MacOS/fpgaflow-studio"
echo tool > "$MRES/toolchain/bin/fpgaflow-synth"; echo y > "$MSH/yosys/cells.v"
echo guide > "$MS/Guide.html"; echo index > "$MS/handbook/docs/guide/index.html"
for p in icebox/chipdb-1k.txt nextpnr/ice40/chipdb-1k.bin trellis/database/ECP5/LFE5U-25F/tilegrid.json trellis/database/devices.json \
	trellis/database/COPYING trellis/database/README.md nextpnr/ecp5/chipdb-25k.bin trellis/database/MachXO/LCMXO256/tilegrid.json \
	trellis/database/MachXO2/LCMXO2-1200/tilegrid.json trellis/database/MachXO3/LCMXO3-1300/tilegrid.json \
	trellis/database/MachXO3D/LCMXO3D-4300/tilegrid.json nextpnr/machxo2/chipdb-1200.bin oxide/LIFCL/LIFCL-40/tilegrid.json nextpnr/nexus/chipdb-LIFCL.bin; do
	mkdir -p "$MSH/$(dirname "$p")"; echo "$p" > "$MSH/$p"
done
MO="$T/macos-out"
bash "$PK" --platform macos-test --stage "$MS" --version 9.9.9 --out-dir "$MO" > "$T/mlog" 2>&1 || fail "package_release.sh (macos): exit status $?: $(tail -2 "$T/mlog")"
MA="$MO/fpgaflow-studio-9.9.9-macos-test.tar.gz"; MF="$MO/fpgaflow-studio-9.9.9-macos-test-full.tar.gz"
if [ -f "$MA" ] && [ -f "$MF" ]; then
	for arc in "$MA" "$MF"; do
		tar -tzf "$arc" > "$T/m"
		grep -q 'LogicRook Studio.app/Contents/Resources/Guide.html$' "$T/m" || fail "$(basename "$arc") lacks .app Resources Guide.html"
		grep -q 'LogicRook Studio.app/Contents/Resources/handbook/docs/guide/index.html$' "$T/m" || fail "$(basename "$arc") lacks .app Resources handbook"
	done
elif ! command -v hdiutil > /dev/null 2>&1; then
	fail "missing macOS archives in $MO"
fi

if [ $fails = 0 ]; then echo "package_release: all checks passed"; exit 0; fi
echo "package_release: $fails failed"; exit 1
