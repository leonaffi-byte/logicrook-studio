#!/usr/bin/env bash
# install.sh -- installer for LogicRook Studio (Linux, macOS, Windows MSYS2).
#
# Usage:
#   ./scripts/install.sh [OPTIONS]
#
# Options:
#   --prefix DIR          Install directory (default: ~/.local/fpgaflow). It must be new, empty, or an earlier
#                         LogicRook install (it holds the .fpgaflow-install marker): its contents are replaced.
#   --from-archive FILE   Install from a release .tar.gz or .zip. When SHA256SUMS.txt (or SHA256SUMS) is next
#                         to it, the archive must match its line there.
#   --from-source         Build backend + GUI + CLI from source for the current OS
#   --bin-dir DIR         Directory for CLI symlinks (default: ~/.local/bin)
#   --udev-hint           Print optional Linux udev setup commands for FPGA programmers / USB-UART and exit
#   -h, --help            Show this help
#   Without --from-archive or --from-source: installs from an unpacked release bundle beside this script,
#   or from a staged build in dist/<platform>/.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
OS="$(uname -s)"
ARCH="$(uname -m)"
PREFIX="${PREFIX:-$HOME/.local/fpgaflow}"
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
ARCHIVE=""
FROM_SOURCE=0
UDEV_HINT=0
MARKER=".fpgaflow-install"

while [ $# -gt 0 ]; do
    case "$1" in
        --prefix)       PREFIX="${2-}"; shift ;;
        --from-archive) ARCHIVE="${2-}"; shift ;;
        --from-source)  FROM_SOURCE=1 ;;
        --bin-dir)      BIN_DIR="${2-}"; shift ;;
        --udev-hint)    UDEV_HINT=1 ;;
        -h|--help)      sed -n '2,19p' "$0"; exit 0 ;;
        *)              echo "install.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done

print_udev_hint() {
    local rules="$1"
    echo "Optional Linux USB permissions (udev) for FPGA programmers and USB-UART boards:"
    echo "  sudo cp \"$rules\" /etc/udev/rules.d/70-logicrook-fpga.rules"
    echo "  sudo udevadm control --reload-rules && sudo udevadm trigger"
    echo "(Installed with a 70- prefix so TAG+=\"uaccess\" runs before systemd's 73-seat-late.rules; unplug and replug your board afterwards.)"
}

if [ "$UDEV_HINT" = 1 ]; then
    rules_path="$PREFIX/99-logicrook-fpga.rules"
    if [ ! -f "$rules_path" ] && [ -f "$SCRIPT_DIR/99-logicrook-fpga.rules" ]; then
        rules_path="$SCRIPT_DIR/99-logicrook-fpga.rules"
    elif [ ! -f "$rules_path" ] && [ -f "$ROOT/scripts/99-logicrook-fpga.rules" ]; then
        rules_path="$ROOT/scripts/99-logicrook-fpga.rules"
    fi
    print_udev_hint "$rules_path"
    exit 0
fi

die() { echo "install.sh: $*" >&2; exit 1; }

# ---- the prefix is replaced wholesale, so it must be one this installer owns
abs_path() {	# an absolute, normalised path; the directory need not exist
    local p="$1" d b
    case "$p" in /*) ;; [A-Za-z]:[\\/]*) ;; *) p="$PWD/$p" ;; esac
    if [ -d "$p" ]; then (cd "$p" && pwd -P); return; fi
    d="$(dirname "$p")"; b="$(basename "$p")"
    if [ -d "$d" ]; then echo "$(cd "$d" && pwd -P)/$b"; else echo "$p"; fi
}
[ -n "$PREFIX" ] || die "--prefix is empty"
PREFIX="$(abs_path "$PREFIX")"
BAD_PREFIXES=(/ "$HOME" "$SCRIPT_DIR" /usr /usr/local /opt /bin /etc /tmp /c /c/Windows "/c/Program Files")
if [ -f "$ROOT/gui/Cargo.toml" ]; then BAD_PREFIXES+=("$ROOT"); fi
for bad in "${BAD_PREFIXES[@]}"; do
    [ -d "$bad" ] || continue
    [ "$PREFIX" != "$(cd "$bad" && pwd -P)" ] || die "refusing --prefix $PREFIX: it is $bad itself, not a directory of its own"
done
if [ -e "$PREFIX" ]; then
    [ -d "$PREFIX" ] || die "--prefix $PREFIX exists and is not a directory"
    if [ -n "$(ls -A "$PREFIX" 2> /dev/null)" ] && [ ! -f "$PREFIX/$MARKER" ]; then
        die "refusing --prefix $PREFIX: it is not empty and is not a LogicRook install (no $MARKER in it). Choose a new or empty directory."
    fi
fi
clear_prefix() {	# only after the checks above
    if [ -d "$PREFIX" ] && [ -n "$(ls -A "$PREFIX" 2> /dev/null)" ]; then
        [ -f "$PREFIX/$MARKER" ] || die "internal: $PREFIX lost its marker"
        rm -rf "$PREFIX"
    fi
    mkdir -p "$PREFIX"
    write_marker
}
write_marker() { mkdir -p "$PREFIX" && printf 'LogicRook Studio install (scripts/install.sh); this directory is replaced by the next install\n' > "$PREFIX/$MARKER"; }

sha256_of() {
    if command -v sha256sum > /dev/null 2>&1; then sha256sum "$1" | awk '{print $1}'
    elif command -v shasum > /dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}'
    else return 1; fi
}

# install_tree <dir>: the contents of <dir> become the prefix; a single top-level directory (the release archives' <name>/) is stripped
install_tree() {
    local src="$1" entries
    entries=("$src"/* "$src"/.[!.]*)
    local real=()
    for e in "${entries[@]}"; do [ -e "$e" ] && real+=("$e"); done
    [ ${#real[@]} -gt 0 ] || die "nothing to install in $src"
    if [ ${#real[@]} = 1 ] && [ -d "${real[0]}" ]; then src="${real[0]}"; fi
    clear_prefix
    cp -a "$src/." "$PREFIX/"
    write_marker
}

echo "==> LogicRook Studio installer ($OS / $ARCH) into $PREFIX"

if [ "$FROM_SOURCE" = 1 ]; then
    clear_prefix
    case "$OS" in
        Linux)
            "$ROOT/scripts/build_linux_backend.sh" --out "$PREFIX"
            ;;
        Darwin)
            "$ROOT/scripts/build_macos_backend.sh" --out "$PREFIX"
            ;;
        MINGW*|MSYS*|CYGWIN*)
            OUT_DIR="$PREFIX/toolchain" "$ROOT/scripts/build_win64_backend.sh"
            (cd "$ROOT/gui" && cargo build --locked --release --bins)
            cp -f "$ROOT/gui/target/release/fpgaflow-studio.exe" "$PREFIX/"
            cp -f "$ROOT/gui/target/release/fpgaflow.exe" "$PREFIX/"
            cp -f "$ROOT/gui/target/release/fpgaflow.exe" "$PREFIX/toolchain/bin/"
            mkdir -p "$PREFIX/lib" && cp -f "$ROOT/lib/devices.tsv" "$PREFIX/lib/"
            cp -f "$ROOT/LICENSE" "$ROOT/THIRD_PARTY_LICENSES.md" "$PREFIX/"
            ;;
        *)
            die "unsupported OS: $OS"
            ;;
    esac
    write_marker
elif [ -n "$ARCHIVE" ]; then
    [ -f "$ARCHIVE" ] || die "archive not found: $ARCHIVE"
    ARCHIVE="$(abs_path "$ARCHIVE")"
    name="$(basename "$ARCHIVE")"
    for sums in "$(dirname "$ARCHIVE")/SHA256SUMS.txt" "$(dirname "$ARCHIVE")/SHA256SUMS"; do
        [ -f "$sums" ] || continue
        want="$(awk -v n="$name" '{f = $2; sub(/^\*/, "", f); if (f == n) print $1}' "$sums" | head -1)"
        [ -n "$want" ] || die "$sums does not list $name: cannot verify the archive"
        got="$(sha256_of "$ARCHIVE")" || die "no sha256sum or shasum to verify $name against $sums"
        [ "$got" = "$want" ] || die "$name does not match $sums (sha256 $got, expected $want): not installed"
        echo "==> $name matches $(basename "$sums")"
        break
    done
    X="$(mktemp -d)"; trap 'rm -rf "$X"' EXIT
    case "$ARCHIVE" in
        *.tar.gz|*.tgz) tar -xzf "$ARCHIVE" -C "$X" ;;
        *.zip)          command -v unzip > /dev/null 2>&1 || die "unzip is not installed"; unzip -q "$ARCHIVE" -d "$X" ;;
        *)              die "unsupported archive format: $ARCHIVE" ;;
    esac
    install_tree "$X"
else
    # Install from an unpacked release bundle beside this script, or from a staged dist/ directory
    if [ -f "$SCRIPT_DIR/fpgaflow" ] && [ -f "$SCRIPT_DIR/lib/devices.tsv" ]; then
        STAGE="$SCRIPT_DIR"
    else
        case "$OS" in
            Linux)  STAGE="$ROOT/dist/linux-$ARCH" ;;
            Darwin) STAGE="$ROOT/dist/macos-$ARCH" ;;
            *)      STAGE="$ROOT/dist/windows-x64" ;;
        esac
    fi
    if [ ! -d "$STAGE" ]; then
        echo "No staged build found at $STAGE."
        echo "Run with --from-source to build locally, or --from-archive <release archive>."
        exit 1
    fi
    [ "$(abs_path "$STAGE")" != "$PREFIX" ] || die "refusing to install $STAGE into itself ($PREFIX); choose another --prefix"
    clear_prefix
    cp -a "$STAGE/." "$PREFIX/"
    write_marker
fi

# CLI symlinks & desktop integration
mkdir -p "$BIN_DIR"
case "$OS" in
    Linux)
        ln -sfn "$PREFIX/fpgaflow"        "$BIN_DIR/fpgaflow"
        ln -sfn "$PREFIX/fpgaflow-studio" "$BIN_DIR/fpgaflow-studio"
        DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
        mkdir -p "$DESKTOP_DIR"
        # Exec: the path quoted as the Desktop Entry spec says ("..." with \ " ` $ escaped, then \ doubled for the string value)
        q="$(printf '%s' "$PREFIX/fpgaflow-studio" | sed -e 's/[\\"`$]/\\&/g' -e 's/\\/\\\\/g')"
        icon=""
        if [ -f "$PREFIX/logicrook.png" ]; then
            icon="Icon=$(printf '%s' "$PREFIX/logicrook.png" | sed 's/\\/\\\\/g')"
        fi
        cat > "$DESKTOP_DIR/fpgaflow-studio.desktop" << EOF
[Desktop Entry]
Name=LogicRook Studio
Comment=Open-source FPGA flow for Lattice iCE40, ECP5, MachXO2/3/3D and Nexus
Exec="$q"
$icon
Type=Application
Categories=Development;Electronics;IDE;
Terminal=false
EOF
        echo "==> Installed to $PREFIX"
        echo "    CLI : $BIN_DIR/fpgaflow"
        echo "    IDE : $BIN_DIR/fpgaflow-studio (and desktop application entry)"
        if [ -f "$PREFIX/99-logicrook-fpga.rules" ]; then
            echo "    USB : optional udev rules for FPGA boards (run without sudo during install):"
            echo "          sudo cp \"$PREFIX/99-logicrook-fpga.rules\" /etc/udev/rules.d/70-logicrook-fpga.rules"
            echo "          sudo udevadm control --reload-rules && sudo udevadm trigger"
        fi
        ;;
    Darwin)
        ln -sfn "$PREFIX/LogicRook Studio.app/Contents/Resources/toolchain/bin/fpgaflow" "$BIN_DIR/fpgaflow"
        ln -sfn "$PREFIX/LogicRook Studio.app/Contents/MacOS/fpgaflow-studio"            "$BIN_DIR/fpgaflow-studio"
        echo "==> Installed to $PREFIX"
        echo "    App : $PREFIX/LogicRook Studio.app (drag to /Applications if desired)"
        echo "    CLI : $BIN_DIR/fpgaflow"
        ;;
    MINGW*|MSYS*|CYGWIN*)
        echo "==> Installed to $PREFIX"
        echo "    IDE : $PREFIX/fpgaflow-studio.exe"
        echo "    CLI : $PREFIX/fpgaflow.exe"
        ;;
esac

echo "==> Run 'fpgaflow doctor' to check the installed tools, chip databases and simulators."
