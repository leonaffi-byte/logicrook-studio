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
cp "$ROOT/scripts/99-logicrook-fpga.rules" "$U/99-logicrook-fpga.rules"
bash "$U/install.sh" --prefix "$U" > "$T/o" 2>&1 && fail "bundled install.sh accepted installing into itself"
[ -f "$U/fpgaflow" ] || fail "refused self-install removed files"
bash "$U/install.sh" --prefix "$T/inst_unpacked" > "$T/o" 2>&1 || fail "bundled install.sh failed: $(tail -2 "$T/o")"
[ -x "$T/inst_unpacked/fpgaflow" ] && [ -f "$T/inst_unpacked/99-logicrook-fpga.rules" ] && [ -f "$T/inst_unpacked/.fpgaflow-install" ] || fail "bundled install.sh wrong layout"
if [ "$(uname -s)" = Linux ]; then
    grep -q "70-logicrook-fpga.rules" "$T/o" || fail "Linux install did not print udev hint"
fi

# a changed archive is refused
echo junk >> "$T/rel/$P.tar.gz"
bash "$I" --prefix "$T/inst2" --from-archive "$T/rel/$P.tar.gz" > "$T/o" 2>&1 && fail "an archive that does not match SHA256SUMS.txt was installed"
grep -q "does not match" "$T/o" || fail "no reason given for the mismatch: $(tail -1 "$T/o")"
[ -e "$T/inst2/fpgaflow" ] && fail "the mismatching archive was unpacked"

if [ $fails = 0 ]; then echo "install.sh: refuses foreign prefixes, strips the top directory, verifies SHA256SUMS.txt, replaces its own install"; exit 0; fi
echo "install tests: $fails failures"; exit 1
