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

RAW_SCRIPT_DIR="$(dirname "$0")"
SCRIPT_DIR="$(cd -P "$RAW_SCRIPT_DIR" && pwd -P)"
ROOT="$(cd -P "$SCRIPT_DIR/.." && pwd -P)"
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
    echo "(Uses the 70- prefix so TAG+=\"uaccess\" runs before systemd's 73-seat-late.rules; unplug and replug your board afterwards.)"
}

if [ "$UDEV_HINT" = 1 ]; then
    rules_path="$PREFIX/70-logicrook-fpga.rules"
    if [ ! -f "$rules_path" ] && [ -f "$SCRIPT_DIR/70-logicrook-fpga.rules" ]; then
        rules_path="$SCRIPT_DIR/70-logicrook-fpga.rules"
    elif [ ! -f "$rules_path" ] && [ -f "$ROOT/scripts/70-logicrook-fpga.rules" ]; then
        rules_path="$ROOT/scripts/70-logicrook-fpga.rules"
    fi
    print_udev_hint "$rules_path"
    exit 0
fi

die() { echo "install.sh: $*" >&2; exit 1; }

find_python3() {
    local cand
    for cand in python3 python; do
        if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info[0] >= 3 else 1)' >/dev/null 2>&1; then
            echo "$cand"
            return 0
        fi
    done
    return 1
}

py_path() {
    if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s\n' "$1"; fi
}

# ---- the prefix is replaced wholesale, so it must be one this installer owns
abs_path() {	# physical absolute path; resolves symlinks on existing ancestors even if the leaf does not exist
    local p="$1" tail="" base dir
    case "$p" in /*) ;; [A-Za-z]:[\\/]*) ;; *) p="$PWD/$p" ;; esac
    while [ "$p" != "/" ] && [ "${p%/}" != "$p" ]; do p="${p%/}"; done
    while [ ! -d "$p" ]; do
        base="$(basename "$p")"
        dir="$(dirname "$p")"
        [ "$dir" != "$p" ] || break
        case "$base" in
            ""|".") ;;
            "..")   die "refusing unresolvable parent segment '..' in path: $1" ;;
            *)      tail="$base${tail:+/$tail}" ;;
        esac
        p="$dir"
    done
    if [ -d "$p" ]; then
        p="$(cd -P "$p" && pwd -P)"
    fi
    if [ -n "$tail" ]; then
        case "$p" in
            /) echo "/$tail" ;;
            *) echo "$p/$tail" ;;
        esac
    else
        echo "$p"
    fi
}

is_same_or_inside() {	# true if physical path $1 equals $2 or is inside $2
    local child="${1%/}" parent="${2%/}"
    [ -n "$child" ] || child="/"
    [ -n "$parent" ] || parent="/"
    [ "$child" = "$parent" ] && return 0
    [ "$parent" = "/" ] && return 0
    case "$child" in "$parent"/*) return 0 ;; esac
    return 1
}

paths_overlap() {	# true if physical paths $1 and $2 are equal, or either contains the other
    is_same_or_inside "$1" "$2" || is_same_or_inside "$2" "$1"
}

[ -n "$PREFIX" ] || die "--prefix is empty"
RAW_PREFIX="$PREFIX"
while [ "$RAW_PREFIX" != "/" ] && [ "${RAW_PREFIX%/}" != "$RAW_PREFIX" ]; do RAW_PREFIX="${RAW_PREFIX%/}"; done
[ ! -L "$RAW_PREFIX" ] || die "refusing --prefix $PREFIX: prefix cannot be a symlink"
PREFIX="$(abs_path "$PREFIX")"
[ ! -L "$PREFIX" ] || die "refusing --prefix $PREFIX: prefix cannot be a symlink"
BAD_PREFIXES=(/ "$HOME" "$SCRIPT_DIR" /usr /usr/local /opt /bin /etc /tmp /c /c/Windows "/c/Program Files")
if [ -f "$ROOT/gui/Cargo.toml" ]; then BAD_PREFIXES+=("$ROOT"); fi
for bad in "${BAD_PREFIXES[@]}"; do
    [ -d "$bad" ] || continue
    [ "$PREFIX" != "$(cd -P "$bad" && pwd -P)" ] || die "refusing --prefix $PREFIX: it is $bad itself, not a directory of its own"
done
if [ -e "$PREFIX" ]; then
    [ -d "$PREFIX" ] || die "--prefix $PREFIX exists and is not a directory"
    if [ -n "$(ls -A "$PREFIX" 2> /dev/null)" ]; then
        [ ! -L "$PREFIX/$MARKER" ] || die "refusing --prefix $PREFIX: $MARKER is a symlink"
        [ -f "$PREFIX/$MARKER" ] || die "refusing --prefix $PREFIX: it is not empty and is not a LogicRook install (no $MARKER in it). Choose a new or empty directory."
    fi
fi

write_marker() {
    local tmp
    mkdir -p "$PREFIX"
    [ ! -L "$PREFIX" ] || die "refusing symlinked prefix $PREFIX"
    [ ! -L "$PREFIX/$MARKER" ] || die "refusing symlinked marker $PREFIX/$MARKER"
    tmp="$(mktemp "$PREFIX/.fpgaflow-install.tmp.XXXXXX")"
    printf 'LogicRook Studio install (scripts/install.sh); this directory is replaced by the next install\n' > "$tmp"
    mv -f "$tmp" "$PREFIX/$MARKER"
}

clear_prefix() {	# only after all input/source/containment checks succeed
    [ ! -L "$PREFIX" ] || die "internal: $PREFIX is a symlink"
    if [ -d "$PREFIX" ] && [ -n "$(ls -A "$PREFIX" 2> /dev/null)" ]; then
        [ ! -L "$PREFIX/$MARKER" ] || die "internal: $PREFIX/$MARKER is a symlink"
        [ -f "$PREFIX/$MARKER" ] || die "internal: $PREFIX lost its marker"
        rm -rf "$PREFIX"
    fi
    mkdir -p "$PREFIX"
    write_marker
}

sha256_of() {
    if command -v sha256sum > /dev/null 2>&1; then sha256sum "$1" | awk '{print $1}'
    elif command -v shasum > /dev/null 2>&1; then shasum -a 256 "$1" | awk '{print $1}'
    else return 1; fi
}

validate_archive() {
    local archive="$1" py=""
    py="$(find_python3 || true)"
    if [ -n "$py" ]; then
        "$py" - "$(py_path "$archive")" "$MARKER" <<'PY'
import posixpath, sys, tarfile, zipfile

archive, marker = sys.argv[1], sys.argv[2]

def clean_parts(raw):
    if not raw:
        return []
    if raw.startswith(("/", "\\")) or "\\" in raw or (len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha()):
        sys.exit(f"install.sh: refusing unsafe archive member path: {raw}")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if ".." in parts:
        sys.exit(f"install.sh: refusing parent traversal in archive member: {raw}")
    return parts

def check_link(member_parts, target, is_hardlink, root_prefix):
    if not target or target.startswith(("/", "\\")) or "\\" in target or (len(target) >= 2 and target[1] == ":" and target[0].isalpha()):
        sys.exit(f"install.sh: refusing unsafe link target {target!r} in {'/'.join(member_parts)}")
    if is_hardlink:
        rel_parts = clean_parts(target)
        joined = posixpath.normpath("/".join(rel_parts))
    else:
        parent = "/".join(member_parts[:-1])
        joined = posixpath.normpath(posixpath.join(parent, target) if parent else target)
    if joined == ".." or joined.startswith("../"):
        sys.exit(f"install.sh: refusing escaping link {'/'.join(member_parts)} -> {target}")
    if root_prefix is not None:
        if joined != root_prefix and not joined.startswith(root_prefix + "/"):
            sys.exit(f"install.sh: refusing link escaping bundle root {'/'.join(member_parts)} -> {target}")

low = archive.lower()
if low.endswith((".tar.gz", ".tgz")):
    with tarfile.open(archive, "r:*") as tf:
        members = tf.getmembers()
        parsed = []
        for m in members:
            parts = clean_parts(m.name)
            if not parts:
                continue
            if m.ischr() or m.isblk() or m.isfifo():
                sys.exit(f"install.sh: refusing special device/FIFO in archive: {m.name}")
            if parts[-1] == marker:
                sys.exit(f"install.sh: refusing incoming {marker} marker in archive: {m.name}")
            parsed.append((m, parts))
        if not parsed:
            sys.exit("install.sh: archive is empty")
        tops = {parts[0] for _, parts in parsed}
        root_prefix = None
        if len(tops) == 1:
            top_name = next(iter(tops))
            for m, parts in parsed:
                if parts == [top_name] and (m.issym() or m.islnk()):
                    sys.exit(f"install.sh: refusing symlinked top-level directory in archive: {m.name}")
            if any(len(parts) > 1 or m.isdir() for m, parts in parsed):
                root_prefix = top_name
        for m, parts in parsed:
            if m.issym():
                check_link(parts, m.linkname, False, root_prefix)
            elif m.islnk():
                check_link(parts, m.linkname, True, root_prefix)
elif low.endswith(".zip"):
    with zipfile.ZipFile(archive, "r") as zf:
        infos = zf.infolist()
        parsed = []
        for info in infos:
            parts = clean_parts(info.filename)
            if not parts:
                continue
            if parts[-1] == marker:
                sys.exit(f"install.sh: refusing incoming {marker} marker in archive: {info.filename}")
            parsed.append((info, parts))
        if not parsed:
            sys.exit("install.sh: archive is empty")
        tops = {parts[0] for _, parts in parsed}
        root_prefix = None
        if len(tops) == 1:
            top_name = next(iter(tops))
            for info, parts in parsed:
                mode = (info.external_attr >> 16) & 0o170000
                if parts == [top_name] and mode == 0o120000:
                    sys.exit(f"install.sh: refusing symlinked top-level directory in archive: {info.filename}")
            if any(len(parts) > 1 or info.is_dir() for info, parts in parsed):
                root_prefix = top_name
        for info, parts in parsed:
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                target = zf.read(info).decode("utf-8", "replace")
                check_link(parts, target, False, root_prefix)
else:
    sys.exit(f"install.sh: unsupported archive format: {archive}")
PY
        return
    fi
    # Fallback without Python 3: fail closed on traversal, absolute paths, incoming markers, and any symlink/hardlink/special node.
    # Redirect to temp files instead of piping into grep -qE so large listings never trigger SIGPIPE under pipefail.
    local tmp_list tmp_detail
    tmp_list="$(mktemp)"
    tmp_detail="$(mktemp)"
    case "$archive" in
        *.tar.gz|*.tgz)
            if ! tar -tzf "$archive" > "$tmp_list"; then
                rm -f "$tmp_list" "$tmp_detail"; die "could not list archive: $archive"
            fi
            if ! tar -tvzf "$archive" > "$tmp_detail"; then
                rm -f "$tmp_list" "$tmp_detail"; die "could not inspect archive entries: $archive"
            fi
            if grep -qE '^[lhcbp]' "$tmp_detail"; then
                rm -f "$tmp_list" "$tmp_detail"
                die "python3 is required to validate symlinks, hardlinks, or special entries in archive: $archive"
            fi
            ;;
        *.zip)
            if ! command -v unzip >/dev/null 2>&1; then
                rm -f "$tmp_list" "$tmp_detail"; die "unzip is not installed"
            fi
            if ! unzip -Z1 "$archive" > "$tmp_list"; then
                rm -f "$tmp_list" "$tmp_detail"; die "could not list archive: $archive"
            fi
            if ! unzip -Zl "$archive" > "$tmp_detail"; then
                rm -f "$tmp_list" "$tmp_detail"; die "could not inspect archive entries: $archive"
            fi
            if grep -qE '^l' "$tmp_detail"; then
                rm -f "$tmp_list" "$tmp_detail"
                die "python3 is required to validate symlinks in archive: $archive"
            fi
            ;;
        *)
            rm -f "$tmp_list" "$tmp_detail"
            die "unsupported archive format: $archive"
            ;;
    esac
    if grep -qE '(^/|\\|^[A-Za-z]:|^\.\./|/\.\./|/\.\.$|^\.\.$|(^|/)\.fpgaflow-install$)' "$tmp_list"; then
        rm -f "$tmp_list" "$tmp_detail"
        die "refusing unsafe path or incoming $MARKER in archive: $archive"
    fi
    rm -f "$tmp_list" "$tmp_detail"
}

validate_install_tree() {
    local src="$1" py=""
    [ ! -L "$src" ] || die "refusing symlinked bundle root: $src"
    [ -d "$src" ] || die "bundle root is not a directory: $src"
    py="$(find_python3 || true)"
    if [ -n "$py" ]; then
        "$py" - "$(py_path "$src")" "$MARKER" <<'PY'
import os, sys

src, marker = sys.argv[1], sys.argv[2]
if os.path.islink(src):
    sys.exit(f"install.sh: refusing symlinked bundle root: {src}")
src_phys = os.path.realpath(src)
src_norm = os.path.normpath(src)

for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
    for name in list(dirnames) + list(filenames):
        full = os.path.join(dirpath, name)
        rel = os.path.relpath(full, src)
        if name == marker:
            sys.exit(f"install.sh: refusing incoming {marker} marker in bundle: {rel}")
        if os.path.islink(full):
            target = os.readlink(full)
            if os.path.isabs(target) or target.startswith("\\") or (len(target) >= 2 and target[1] == ":" and target[0].isalpha()):
                sys.exit(f"install.sh: refusing absolute symlink in bundle: {rel} -> {target}")
            lexical = os.path.normpath(os.path.join(dirpath, target))
            if lexical != src_norm and not lexical.startswith(src_norm + os.sep):
                sys.exit(f"install.sh: refusing escaping symlink in bundle: {rel} -> {target}")
            resolved = os.path.realpath(full)
            if resolved != src_phys and not resolved.startswith(src_phys + os.sep):
                sys.exit(f"install.sh: refusing symlink resolving outside bundle: {rel} -> {target}")
PY
        return
    fi
    if [ -n "$(find "$src" -name "$MARKER" -print -quit)" ]; then
        die "refusing incoming $MARKER marker in bundle: $src"
    fi
    # Without Python 3, fail closed on any symlink (regular-file, directory, or dangling) rather than guessing resolution.
    if [ -n "$(find "$src" -type l -print -quit)" ]; then
        die "python3 is required to validate symlinks in bundle: $src"
    fi
}

# install_tree <dir>: the contents of <dir> become the prefix; a single top-level directory (the release archives' <name>/) is stripped
install_tree() {
    local src="$1" entries
    entries=("$src"/* "$src"/.[!.]*)
    local real=()
    for e in "${entries[@]}"; do
        if [ -e "$e" ] || [ -L "$e" ]; then real+=("$e"); fi
    done
    [ ${#real[@]} -gt 0 ] || die "nothing to install in $src"
    if [ ${#real[@]} = 1 ]; then
        [ ! -L "${real[0]}" ] || die "refusing symlinked top-level directory: ${real[0]}"
        if [ -d "${real[0]}" ]; then src="${real[0]}"; fi
    fi
    validate_install_tree "$src"
    local src_phys
    src_phys="$(cd -P "$src" && pwd -P)"
    if paths_overlap "$src_phys" "$PREFIX"; then
        die "refusing overlapping source ($src_phys) and --prefix ($PREFIX)"
    fi
    clear_prefix
    cp -a "$src/." "$PREFIX/"
    write_marker
}

echo "==> LogicRook Studio installer ($OS / $ARCH) into $PREFIX"

if [ "$FROM_SOURCE" = 1 ]; then
    [ -f "$ROOT/gui/Cargo.toml" ] || die "--from-source requires a LogicRook Studio source checkout (missing $ROOT/gui/Cargo.toml)"
    if paths_overlap "$ROOT" "$PREFIX"; then
        die "refusing --prefix $PREFIX: it overlaps the source checkout $ROOT"
    fi
    case "$OS" in
        Linux)
            BUILDER="$ROOT/scripts/build_linux_backend.sh"
            [ -f "$BUILDER" ] && [ -x "$BUILDER" ] || die "missing or non-executable Linux builder script: $BUILDER"
            ;;
        Darwin)
            BUILDER="$ROOT/scripts/build_macos_backend.sh"
            [ -f "$BUILDER" ] && [ -x "$BUILDER" ] || die "missing or non-executable macOS builder script: $BUILDER"
            ;;
        MINGW*|MSYS*|CYGWIN*)
            BUILDER="$ROOT/scripts/build_win64_backend.sh"
            [ -f "$BUILDER" ] && [ -x "$BUILDER" ] || die "missing or non-executable Windows builder script: $BUILDER"
            [ -f "$ROOT/lib/devices.tsv" ] || die "missing $ROOT/lib/devices.tsv"
            ;;
        *)
            die "unsupported OS: $OS"
            ;;
    esac
    command -v cargo >/dev/null 2>&1 || die "cargo is required for --from-source (install Rust from https://rustup.rs)"
    clear_prefix
    case "$OS" in
        Linux)
            "$BUILDER" --out "$PREFIX"
            ;;
        Darwin)
            "$BUILDER" --out "$PREFIX"
            ;;
        MINGW*|MSYS*|CYGWIN*)
            OUT_DIR="$PREFIX/toolchain" "$BUILDER"
            (cd "$ROOT/gui" && cargo build --locked --release --bins)
            cp -f "$ROOT/gui/target/release/fpgaflow-studio.exe" "$PREFIX/"
            cp -f "$ROOT/gui/target/release/fpgaflow.exe" "$PREFIX/"
            cp -f "$ROOT/gui/target/release/fpgaflow.exe" "$PREFIX/toolchain/bin/"
            mkdir -p "$PREFIX/lib" && cp -f "$ROOT/lib/devices.tsv" "$PREFIX/lib/"
            cp -f "$ROOT/LICENSE" "$ROOT/THIRD_PARTY_LICENSES.md" "$PREFIX/"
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
    validate_archive "$ARCHIVE"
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
        LOGICAL_STAGE="$(cd -L "$RAW_SCRIPT_DIR" && pwd -L)"
        [ ! -L "$LOGICAL_STAGE" ] || die "refusing symlinked unpacked bundle root: $LOGICAL_STAGE"
        [ ! -L "$0" ] || die "refusing symlinked installer in unpacked bundle: $0"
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
    [ ! -L "$STAGE" ] || die "refusing symlinked staged bundle root: $STAGE"
    STAGE_PHYS="$(cd -P "$STAGE" && pwd -P)"
    if paths_overlap "$STAGE_PHYS" "$PREFIX"; then
        die "refusing overlapping source ($STAGE_PHYS) and --prefix ($PREFIX); choose another --prefix"
    fi
    validate_install_tree "$STAGE_PHYS"
    clear_prefix
    cp -a "$STAGE_PHYS/." "$PREFIX/"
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
        if [ -f "$PREFIX/70-logicrook-fpga.rules" ]; then
            echo "    USB : optional udev rules for FPGA boards (run without sudo during install):"
            echo "          sudo cp \"$PREFIX/70-logicrook-fpga.rules\" /etc/udev/rules.d/70-logicrook-fpga.rules"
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
