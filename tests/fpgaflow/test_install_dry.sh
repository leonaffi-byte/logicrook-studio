#!/usr/bin/env bash
# test_install_dry.sh   scripts/install_deps.sh --dry-run: it names every component at its pinned commit and every patch in the tree, changes nothing, and fails on a missing patch and
# on an unknown component. This tests the script's plan, not a build; of the real install only --only icestorm,nextpnr-ice40 has been run (results/ice40-parts.md). Prints FAIL lines and one last line.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; I="$ROOT/scripts/install_deps.sh"; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fails=0
fail() { echo "FAIL $*"; fails=$((fails + 1)); }
L0=$(stat -c %Y "$ROOT/scripts/env.local.sh" 2> /dev/null || echo none)
bash "$I" --dry-run --prefix "$T/prefix" --src "$T/src" > "$T/out" 2>&1 || fail "dry run: exit status $?: $(tail -1 "$T/out")"
[ "$(stat -c %Y "$ROOT/scripts/env.local.sh" 2> /dev/null || echo none)" = "$L0" ] || fail "dry run changed scripts/env.local.sh"
[ -e "$T/prefix" ] && fail "dry run made the prefix"
[ -e "$T/src" ] && fail "dry run made the source directory"
for w in yosys-0.33 28ba3cb926 ee340bb2cec a31ff7042e ea3fe12094 9691ce8c "ARCH=ice40" "ARCH=ecp5" "ARCH=machxo2" "ARCH=nexus" "cargo install" "yosys-config --build addsub1-033.so" "yosys-config --build shiftneg-070.so" "env.local.sh"; do
	grep -q -F -- "$w" "$T/out" || fail "dry run does not mention $w"
done
n=0
for p in "$ROOT"/patches/ul1k/*.patch "$ROOT"/patches/nextpnr/0*.patch "$ROOT"/patches/nextpnr-machxo2/0*.patch "$ROOT"/patches/nextpnr-nexus/0*.patch "$ROOT"/patches/yosys/0*.patch "$ROOT"/patches/nextpnr-ecp5/fix-*.patch "$ROOT"/patches/icestorm/0*.patch "$ROOT"/patches/trellis-db/0*.patch "$ROOT"/patches/libtrellis/0*.patch; do
	n=$((n + 1))
	grep -q -F -- "$(basename "$p")" "$T/out" || fail "dry run does not apply $(basename "$p")"
done
[ "$n" -ge 10 ] || fail "only $n patches"
# planted: a tree without its patches, and a bad option
mkdir -p "$T/nopatch"
bash "$I" --dry-run --prefix "$T/p2" --src "$T/s2" --patch-root "$T/nopatch" > /dev/null 2>&1 && fail "a missing patch was not noticed"
bash "$I" --dry-run --only nosuch > /dev/null 2>&1; [ $? = 2 ] || fail "an unknown component: exit status not 2"
bash "$I" --dry-run --bogus > /dev/null 2>&1; [ $? = 2 ] || fail "an unknown option: exit status not 2"
bash "$I" --dry-run --only trellis --prefix "$T/p3" --src "$T/s3" > "$T/one" 2>&1 || fail "--only trellis"
grep -q "ARCH=" "$T/one" && fail "--only trellis builds nextpnr too"
if [ $fails = 0 ]; then echo "install_deps --dry-run: all components, $n patches, nothing changed (of the real install only icestorm,nextpnr-ice40 has been run)"; exit 0; fi
echo "install dry run: $fails failures"; exit 1
