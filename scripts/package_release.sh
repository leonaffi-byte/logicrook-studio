#!/usr/bin/env bash
# package_release.sh -- Package a staged LogicRook Studio build into release archives + SHA256SUMS.
#
# Usage:
#   ./scripts/package_release.sh --platform <windows-x64|linux-x86_64|macos-arm64|macos-x86_64> \
#                                --stage <staged-dir> [--version 1.0.0] [--out-dir dist/releases] [--db-packs]
#
# From a staged bundle with every family's chip database (toolchain/share), it makes:
#   fpgaflow-studio-<version>-<platform>.<ext>       the app and tools without chip databases; the user
#                                                    installs the families they need (Settings > Chip
#                                                    databases, or `fpgaflow db install`)
#   fpgaflow-studio-<version>-<platform>-full.<ext>  the same with every family's chip database
# <ext> is .zip on Windows, .dmg on macOS (.tar.gz without hdiutil) and .tar.gz on Linux.
# --db-packs also makes fpgaflow-db-<family>-<version>.tar.gz for each family and the list the app
# downloads them by, fpgaflow-db.json. Packs are the same on every OS: one platform's build makes them.
# The family contents must match gui/src/chipdb.rs (Family::contents).

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PLATFORM=""
STAGE=""
VERSION="${VERSION:-}"
OUT_DIR="${OUT_DIR:-$ROOT/dist/releases}"
DB_PACKS=0

while [ $# -gt 0 ]; do
    case "$1" in
        --platform) PLATFORM="$2"; shift ;;
        --stage)    STAGE="$2"; shift ;;
        --version)  VERSION="$2"; shift ;;
        --out-dir)  OUT_DIR="$2"; shift ;;
        --db-packs) DB_PACKS=1 ;;
        -h|--help)  sed -n '2,17p' "$0"; exit 0 ;;
        *)          echo "package_release.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done

[ -n "$PLATFORM" ] && [ -n "$STAGE" ] && [ -d "$STAGE" ] || {
    echo "Usage: $0 --platform <name> --stage <dir> [--version 1.0.0] [--db-packs]" >&2
    exit 2
}

# the app checks a pack's version against its own (gui/Cargo.toml)
DB_VERSION="$(sed -n 's/^version = "\(.*\)"$/\1/p' "$ROOT/gui/Cargo.toml" | head -1)"
[ -n "$DB_VERSION" ] || { echo "package_release.sh: no version in gui/Cargo.toml" >&2; exit 1; }

VERSION="${VERSION:-$DB_VERSION}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[a-zA-Z0-9.]+)?$ ]] || { echo "Invalid version" >&2; exit 2; }
[[ "$PLATFORM" =~ ^[a-zA-Z0-9_]+-[a-zA-Z0-9_-]+$ ]] || { echo "Invalid platform" >&2; exit 2; }

FAMILIES="ice40 ecp5 machxo nexus"
fam_paths() {
    case "$1" in
        ice40)  echo "icebox nextpnr/ice40" ;;
        ecp5)   echo "trellis/database/ECP5 trellis/database/devices.json trellis/database/COPYING trellis/database/README.md nextpnr/ecp5" ;;
        machxo) echo "trellis/database/MachXO trellis/database/MachXO2 trellis/database/MachXO3 trellis/database/MachXO3D trellis/database/devices.json trellis/database/COPYING trellis/database/README.md nextpnr/machxo2" ;;
        nexus)  echo "oxide nextpnr/nexus" ;;
    esac
}
# folders that hold chip data only: an app-only bundle has none of them
DATA_DIRS="icebox trellis oxide nextpnr"

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
    else shasum -a 256 "$1" | cut -d' ' -f1; fi
}
size_of() { wc -c < "$1" | tr -d ' '; }

SHARE_REL="$(cd "$STAGE" && find . -type d -path '*toolchain/share' -prune | head -1)"
[ -n "$SHARE_REL" ] || { echo "package_release.sh: no toolchain/share in $STAGE" >&2; exit 1; }
for f in $FAMILIES; do
    for p in $(fam_paths "$f"); do
        [ -e "$STAGE/$SHARE_REL/$p" ] || { echo "package_release.sh: $STAGE/$SHARE_REL/$p is missing (a full bundle is needed; rebuild with the current builder)" >&2; exit 1; }
    done
done

mkdir -p "$OUT_DIR"
OUT_DIR="$(cd "$OUT_DIR" && pwd)"
TMP_WRAP="$(mktemp -d)"
trap 'rm -rf "$TMP_WRAP"' EXIT

# archive <dir name under TMP_WRAP> <base name>: one release archive of that folder
archive() {
    local dir="$1" base="$2" out
    case "$PLATFORM" in
        windows-*)
            out="$OUT_DIR/$base.zip"; rm -f "$out"
            if command -v zip >/dev/null 2>&1; then
                (cd "$TMP_WRAP" && zip -q -r "$out" "$dir")
            else
                python3 -c "import shutil,sys; shutil.make_archive(sys.argv[1],'zip',sys.argv[2],sys.argv[3])" "$OUT_DIR/$base" "$TMP_WRAP" "$dir"
            fi ;;
        macos-*)
            if command -v hdiutil >/dev/null 2>&1; then
                out="$OUT_DIR/$base.dmg"; rm -f "$out"
                # On hosted runners this sometimes fails with "Resource busy" and works a moment later.
                local try=1
                until hdiutil create -volname "LogicRook Studio $VERSION" -srcfolder "$TMP_WRAP/$dir" -ov -format UDZO "$out" >/dev/null; do
                    [ "$try" -lt 5 ] || { echo "hdiutil failed $try times" >&2; return 1; }
                    try=$((try + 1)); sleep "${HDIUTIL_WAIT:-20}"
                done
            else
                out="$OUT_DIR/$base.tar.gz"; tar -C "$TMP_WRAP" -czf "$out" "$dir"
            fi ;;
        *)
            out="$OUT_DIR/$base.tar.gz"; tar -C "$TMP_WRAP" -czf "$out" "$dir" ;;
    esac
    echo "==> Packaged $out ($(( $(size_of "$out") / 1048576 )) MB)"
}

PKG="fpgaflow-studio-${VERSION}-${PLATFORM}"

# full bundle: as staged
cp -a "$STAGE" "$TMP_WRAP/$PKG"
archive "$PKG" "$PKG-full"

# app-only bundle: the same without the chip data
for d in $DATA_DIRS; do rm -rf "$TMP_WRAP/$PKG/$SHARE_REL/$d"; done
archive "$PKG" "$PKG"
rm -rf "$TMP_WRAP/$PKG"

if [ "$DB_PACKS" = 1 ]; then
    INDEX="$OUT_DIR/fpgaflow-db.json"
    entries=""
    for f in $FAMILIES; do
        name="fpgaflow-db-$f-$VERSION"
        pack="$TMP_WRAP/$name"
        mkdir -p "$pack"
        printf '{"family":"%s","version":"%s"}\n' "$f" "$DB_VERSION" > "$pack/fpgaflow-db.json"
        for p in $(fam_paths "$f"); do
            mkdir -p "$pack/$(dirname "$p")"
            cp -a "$STAGE/$SHARE_REL/$p" "$pack/$p"
        done
        out="$OUT_DIR/$name.tar.gz"
        tar -C "$TMP_WRAP" -cf - "$name" | gzip -9 > "$out"
        rm -rf "$pack"
        echo "==> Packaged $out ($(( $(size_of "$out") / 1048576 )) MB)"
        entries="$entries${entries:+,}"$'\n'"    {\"family\":\"$f\",\"file\":\"$name.tar.gz\",\"size\":$(size_of "$out"),\"sha256\":\"$(sha256_of "$out")\"}"
    done
    printf '{\n  "version": "%s",\n  "packs": [%s\n  ]\n}\n' "$DB_VERSION" "$entries" > "$INDEX"
    echo "==> Wrote $INDEX"
fi

(
    cd "$OUT_DIR"
    files=$(ls fpgaflow-studio-*.tar.gz fpgaflow-studio-*.zip fpgaflow-studio-*.dmg fpgaflow-db-*.tar.gz fpgaflow-db.json 2>/dev/null || true)
    : > SHA256SUMS.txt
    for f in $files; do echo "$(sha256_of "$f")  $f" >> SHA256SUMS.txt; done
)
cat "$OUT_DIR/SHA256SUMS.txt"
