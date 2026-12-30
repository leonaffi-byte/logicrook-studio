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

verify_stripped_binaries() {
    local stage_dir="$1" py="" py_stage
    py="$(find_python3 || true)"
    if [ -n "$py" ]; then
        py_stage="$(py_path "$stage_dir")"
        "$py" - "$py_stage" <<'PY'
import os, struct, sys
from pathlib import Path

root = Path(sys.argv[1])
if not root.is_dir():
    sys.exit(f"package_release.sh: strip gate cannot inspect missing stage directory: {root}")

def check_pe(b):
    if len(b) < 0x40 or b[:2] != b"MZ":
        return 0
    pe_off = struct.unpack_from("<I", b, 0x3c)[0]
    if pe_off + 24 > len(b) or b[pe_off:pe_off + 4] != b"PE\0\0":
        return 0
    _, nsec, _, ptr_sym, nsym, opt_sz, _ = struct.unpack_from("<HHIIIHH", b, pe_off + 4)
    strtab = b""
    if ptr_sym and nsym:
        st_off = ptr_sym + nsym * 18
        if st_off + 4 <= len(b):
            st_sz = struct.unpack_from("<I", b, st_off)[0]
            strtab = b[st_off:st_off + st_sz]
    sec_off = pe_off + 24 + opt_sz
    total = 0
    for i in range(nsec):
        off = sec_off + i * 40
        if off + 40 > len(b):
            break
        raw = b[off:off + 8].rstrip(b"\0")
        if raw.startswith(b"/") and strtab:
            try:
                so = int(raw[1:].decode("ascii"))
                end = strtab.find(b"\0", so)
                name = strtab[so:end if end >= 0 else len(strtab)].decode("ascii", "replace")
            except ValueError:
                name = raw.decode("ascii", "replace")
        else:
            name = raw.decode("ascii", "replace")
        _, _, rsize, _ = struct.unpack_from("<IIII", b, off + 8)
        if name == ".debug_info":
            total += max(rsize, 1)
    return total

def check_elf(b):
    if len(b) < 52 or b[:4] != b"\x7fELF":
        return 0
    cls, data = b[4], b[5]
    end = "<" if data == 1 else ">" if data == 2 else None
    if end is None:
        return 0
    if cls == 2 and len(b) >= 64:
        e_shoff = struct.unpack_from(end + "Q", b, 40)[0]
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(end + "HHH", b, 58)
        ent_fmt, off_idx, sz_idx = end + "IIQQQQ", 4, 5
    elif cls == 1 and len(b) >= 52:
        e_shoff = struct.unpack_from(end + "I", b, 32)[0]
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(end + "HHH", b, 46)
        ent_fmt, off_idx, sz_idx = end + "IIIIII", 4, 5
    else:
        return 0
    if not e_shoff or not e_shnum or e_shstrndx >= e_shnum:
        return 0
    str_ent = e_shoff + e_shstrndx * e_shentsize
    if str_ent + struct.calcsize(ent_fmt) > len(b):
        return 0
    shstr_fields = struct.unpack_from(ent_fmt, b, str_ent)
    shstr = b[shstr_fields[off_idx]:shstr_fields[off_idx] + shstr_fields[sz_idx]]
    total = 0
    for i in range(e_shnum):
        ent = e_shoff + i * e_shentsize
        if ent + struct.calcsize(ent_fmt) > len(b):
            break
        fields = struct.unpack_from(ent_fmt, b, ent)
        sh_name = fields[0]
        z = shstr.find(b"\0", sh_name)
        name = shstr[sh_name:z if z >= 0 else len(shstr)].decode("ascii", "replace")
        if name == ".debug_info":
            total += max(fields[sz_idx], 1)
    return total

def check_macho_slice(b, base=0):
    if base + 28 > len(b):
        return 0
    magic = struct.unpack_from(">I", b, base)[0]
    if magic in (0xFEEDFACF, 0xCFFAEDFE):
        end = ">" if magic == 0xFEEDFACF else "<"
        is64, hdr_sz = True, 32
    elif magic in (0xFEEDFACE, 0xCEFAEDFE):
        end = ">" if magic == 0xFEEDFACE else "<"
        is64, hdr_sz = False, 28
    else:
        return 0
    if base + hdr_sz > len(b):
        return 0
    ncmds = struct.unpack_from(end + "I", b, base + 16)[0]
    pos = base + hdr_sz
    total = 0
    for _ in range(ncmds):
        if pos + 8 > len(b):
            break
        cmd, cmdsize = struct.unpack_from(end + "II", b, pos)
        if cmdsize < 8 or pos + cmdsize > len(b):
            break
        if (is64 and cmd == 0x19) or (not is64 and cmd == 0x01):
            seg_hdr = 72 if is64 else 56
            sect_sz = 80 if is64 else 68
            if pos + seg_hdr <= len(b):
                nsects = struct.unpack_from(end + "I", b, pos + (64 if is64 else 48))[0]
                spos = pos + seg_hdr
                for _ in range(nsects):
                    if spos + sect_sz > pos + cmdsize:
                        break
                    sectname = b[spos:spos + 16].rstrip(b"\0").decode("ascii", "replace")
                    segname = b[spos + 16:spos + 32].rstrip(b"\0").decode("ascii", "replace")
                    if sectname == "__debug_info" or (segname == "__DWARF" and sectname.startswith("__debug_info")):
                        sz = struct.unpack_from(end + ("Q" if is64 else "I"), b, spos + (40 if is64 else 36))[0]
                        total += max(sz, 1)
                    spos += sect_sz
        pos += cmdsize
    return total

def check_macho(b):
    if len(b) < 8:
        return 0
    magic = struct.unpack_from(">I", b, 0)[0]
    if magic == 0xCAFEBABE:
        nfat = struct.unpack_from(">I", b, 4)[0]
        if nfat > 32 or 8 + nfat * 20 > len(b):
            return 0
        total = 0
        for i in range(nfat):
            _, _, off, _, _ = struct.unpack_from(">IIIII", b, 8 + i * 20)
            total += check_macho_slice(b, off)
        return total
    return check_macho_slice(b, 0)

offenders = []
for dirpath, dirnames, filenames in os.walk(root):
    # Skip chipdb/share trees; check all executable/library locations in the staged bundle.
    rel_dir = Path(dirpath).relative_to(root)
    if "share" in rel_dir.parts:
        dirnames[:] = []
        continue
    for d in dirnames:
        if d.endswith(".dSYM"):
            offenders.append((str(rel_dir / d), "dSYM bundle"))
    for fname in filenames:
        p = Path(dirpath) / fname
        if p.is_symlink() or not p.is_file():
            continue
        try:
            with p.open("rb") as fh:
                head = fh.read(4)
            if len(head) < 4:
                continue
            if head[:2] == b"MZ":
                n = check_pe(p.read_bytes())
            elif head == b"\x7fELF":
                n = check_elf(p.read_bytes())
            elif head in (b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
                n = check_macho(p.read_bytes())
            else:
                continue
        except OSError as exc:
            sys.exit(f"package_release.sh: strip gate failed to read {p}: {exc}")
        if n > 0:
            offenders.append((str(p.relative_to(root)), f".debug_info ({n} bytes)"))

if offenders:
    sys.stderr.write("package_release.sh: ERROR: unstripped debug info detected (strip gate failed):\n")
    for rel, detail in offenders:
        sys.stderr.write(f"  - {rel}: {detail}\n")
    sys.exit(1)
PY
        return
    fi
    local bad=0 f
    while IFS= read -r f; do
        if command -v objdump >/dev/null 2>&1 && objdump -h "$f" 2>/dev/null | grep -q '\.debug_info'; then
            echo "package_release.sh: ERROR: unstripped .debug_info in $f" >&2; bad=1
        elif command -v otool >/dev/null 2>&1 && otool -l "$f" 2>/dev/null | grep -q '__debug_info'; then
            echo "package_release.sh: ERROR: unstripped __debug_info in $f" >&2; bad=1
        fi
    done < <(find "$stage_dir" -type f ! -path '*/share/*')
    [ "$bad" = 0 ] || exit 1
}

verify_stripped_binaries "$STAGE"

verify_windows_dlls() {
    local stage_dir="$1" tc_rel py="" py_tc
    tc_rel="$(dirname "$SHARE_REL")"
    py="$(find_python3 || true)"
    [ -n "$py" ] || { echo "package_release.sh: ERROR: python3 is required for Windows DLL shadowing audit" >&2; exit 1; }
    py_tc="$(py_path "$stage_dir/$tc_rel")"
    "$py" - "$py_tc" <<'PY'
import hashlib, sys
from pathlib import Path

tc = Path(sys.argv[1])
if not tc.is_dir():
    sys.exit(f"package_release.sh: missing toolchain directory: {tc}")

bin_dir = tc / "bin"
dlls = [p for p in tc.rglob("*") if p.is_file() and p.suffix.lower() == ".dll"]
dlls.sort(key=lambda p: (0 if p.parent == bin_dir else 1, p.relative_to(tc).as_posix().lower()))

seen = {}
bin_names = {p.name.lower() for p in dlls if p.parent == bin_dir}
errors = []
for p in dlls:
    rel = p.relative_to(tc).as_posix()
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    key = p.name.lower()
    prev = seen.get(key)
    if prev is not None and prev[1] != sha:
        errors.append(
            f"shadowing DLL mismatch: toolchain/{rel} ({sha[:12]}) differs from "
            f"toolchain/{prev[0]} ({prev[1][:12]})"
        )
    elif p.parent != bin_dir and rel.lower().startswith("lib/ivl/") and key in bin_names:
        errors.append(
            f"duplicate MSYS2 DLL under toolchain/{rel} shadows toolchain/bin/{p.name} "
            "(purge duplicate DLLs from toolchain/lib/ivl/ before packaging)"
        )
    seen.setdefault(key, (rel, sha))

if errors:
    sys.stderr.write("package_release.sh: ERROR: Windows DLL shadowing/hygiene check failed:\n")
    for err in errors:
        sys.stderr.write(f"  - {err}\n")
    sys.exit(1)
PY
}

drop_unused_linux_libtrellis() {
    local pkg_dir="$1" tc_rel tc_dir py="" py_tc
    tc_rel="$(dirname "$SHARE_REL")"
    tc_dir="$pkg_dir/$tc_rel"
    [ -d "$tc_dir/lib" ] || return 0
    find "$tc_dir/lib" -maxdepth 1 \( -type f -o -type l \) -name 'libtrellis.so*' -print -quit | grep -q . || return 0
    py="$(find_python3 || true)"
    if [ -z "$py" ]; then
        echo "==> Keeping toolchain/lib/libtrellis.so* (python3 unavailable for ELF dependency inspection)"
        return 0
    fi
    py_tc="$(py_path "$tc_dir")"
    "$py" - "$py_tc" <<'PY'
import os, shutil, struct, subprocess, sys
from pathlib import Path, PurePosixPath

tc = Path(sys.argv[1])
lib_dir = tc / "lib"
readelf = shutil.which("readelf")

def is_libtrellis_needed(name):
    return PurePosixPath(name.replace("\\", "/")).name.startswith("libtrellis.so")

def check_elf_bytes(b):
    """Return 'used', 'unused', or 'inconclusive' for libtrellis.so* DT_NEEDED."""
    if len(b) < 52 or b[:4] != b"\x7fELF":
        return "inconclusive"
    cls, data = b[4], b[5]
    end = "<" if data == 1 else ">" if data == 2 else None
    if end is None or cls not in (1, 2):
        return "inconclusive"
    if cls == 2:
        if len(b) < 64:
            return "inconclusive"
        e_phoff, e_shoff = struct.unpack_from(end + "QQ", b, 32)
        e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from(end + "HHHH", b, 54)
        ph_fmt, ph_min = end + "IIQQQQQQ", 56
        sh_fmt, sh_min = end + "IIQQQQIIQQ", 64
        dyn_fmt, dyn_step = end + "qQ", 16
    else:
        e_phoff, e_shoff = struct.unpack_from(end + "II", b, 28)
        e_phentsize, e_phnum, e_shentsize, e_shnum = struct.unpack_from(end + "HHHH", b, 42)
        ph_fmt, ph_min = end + "IIIIIIII", 32
        sh_fmt, sh_min = end + "IIIIIIIIII", 40
        dyn_fmt, dyn_step = end + "iI", 8

    inspected_any = False

    # 1. Program headers (PT_DYNAMIC + PT_LOAD) -- works even on sectionless ELFs.
    if e_phoff and e_phnum:
        if e_phentsize < ph_min or e_phoff + e_phentsize * e_phnum > len(b):
            return "inconclusive"
        loads = []
        dynamics = []
        for i in range(e_phnum):
            fields = struct.unpack_from(ph_fmt, b, e_phoff + i * e_phentsize)
            if cls == 2:
                p_type, _flags, p_offset, p_vaddr, _paddr, p_filesz, _memsz, _align = fields
            else:
                p_type, p_offset, p_vaddr, _paddr, p_filesz, _memsz, _flags, _align = fields
            if p_type == 1:  # PT_LOAD
                loads.append((p_vaddr, p_offset, p_filesz))
            elif p_type == 2:  # PT_DYNAMIC
                dynamics.append((p_offset, p_filesz))
        inspected_any = True

        def vaddr_to_off(va):
            for p_vaddr, p_offset, p_filesz in loads:
                if p_vaddr <= va < p_vaddr + p_filesz:
                    return p_offset + (va - p_vaddr), p_offset + p_filesz
            return None, None

        for dyn_off, dyn_sz in dynamics:
            if dyn_off + dyn_sz > len(b):
                return "inconclusive"
            needed_offs = []
            strtab_va = None
            strtab_sz = None
            for pos in range(dyn_off, dyn_off + dyn_sz - dyn_step + 1, dyn_step):
                tag, val = struct.unpack_from(dyn_fmt, b, pos)
                if tag == 0:  # DT_NULL
                    break
                if tag == 1:  # DT_NEEDED
                    needed_offs.append(val)
                elif tag == 5:  # DT_STRTAB
                    strtab_va = val
                elif tag == 10:  # DT_STRSZ
                    strtab_sz = val
            if needed_offs:
                if strtab_va is None:
                    return "inconclusive"
                str_off, seg_end = vaddr_to_off(strtab_va)
                if str_off is None:
                    return "inconclusive"
                limit = min(len(b), str_off + strtab_sz) if strtab_sz else min(len(b), seg_end)
                if str_off >= limit:
                    return "inconclusive"
                strtab = b[str_off:limit]
                for off in needed_offs:
                    if off >= len(strtab):
                        return "inconclusive"
                    end_z = strtab.find(b"\0", off)
                    if end_z < 0:
                        return "inconclusive"
                    name = strtab[off:end_z].decode("ascii", "replace")
                    if is_libtrellis_needed(name):
                        return "used"

    # 2. Section headers (SHT_DYNAMIC) -- covers regular and relocatable ELFs.
    if e_shoff and e_shnum:
        if e_shentsize < sh_min or e_shoff + e_shentsize * e_shnum > len(b):
            return "inconclusive"
        secs = [struct.unpack_from(sh_fmt, b, e_shoff + i * e_shentsize) for i in range(e_shnum)]
        inspected_any = True
        for s in secs:
            if s[1] == 6:  # SHT_DYNAMIC
                dyn_off, dyn_sz, link = s[4], s[5], s[6]
                if link >= len(secs) or dyn_off + dyn_sz > len(b):
                    return "inconclusive"
                str_off, str_sz = secs[link][4], secs[link][5]
                if str_off + str_sz > len(b):
                    return "inconclusive"
                strtab = b[str_off:str_off + str_sz]
                for pos in range(dyn_off, dyn_off + dyn_sz - dyn_step + 1, dyn_step):
                    tag, val = struct.unpack_from(dyn_fmt, b, pos)
                    if tag == 0:
                        break
                    if tag == 1:  # DT_NEEDED
                        if val >= len(strtab):
                            return "inconclusive"
                        end_z = strtab.find(b"\0", val)
                        if end_z < 0:
                            return "inconclusive"
                        name = strtab[val:end_z].decode("ascii", "replace")
                        if is_libtrellis_needed(name):
                            return "used"

    return "unused" if inspected_any else "inconclusive"

def check_elf(path):
    res = check_elf_bytes(path.read_bytes())
    if res == "used":
        return "used"
    if readelf:
        proc = subprocess.run([readelf, "-d", str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if proc.returncode != 0 or proc.stderr.strip():
            return "inconclusive"
        for line in proc.stdout.splitlines():
            if "(NEEDED)" in line and "[" in line and "]" in line:
                name = line.split("[", 1)[1].split("]", 1)[0]
                if is_libtrellis_needed(name):
                    return "used"
    return res

reason = None
for dirpath, dirnames, filenames in os.walk(tc):
    rel_dir = Path(dirpath).relative_to(tc)
    if "share" in rel_dir.parts:
        dirnames[:] = []
        continue
    for fname in sorted(filenames):
        p = Path(dirpath) / fname
        if p.is_symlink() or not p.is_file():
            continue
        if p.parent == lib_dir and p.name.startswith("libtrellis.so"):
            continue
        with p.open("rb") as fh:
            head = fh.read(4)
        if head != b"\x7fELF":
            continue
        status = check_elf(p)
        if status == "used":
            reason = f"linked by toolchain/{p.relative_to(tc).as_posix()}"
            break
        if status == "inconclusive":
            reason = f"ELF dependency inspection inconclusive for toolchain/{p.relative_to(tc).as_posix()}"
            break
    if reason:
        break

if reason:
    print(f"==> Keeping toolchain/lib/libtrellis.so* ({reason})")
else:
    for p in sorted(lib_dir.glob("libtrellis.so*")):
        if p.is_file() or p.is_symlink():
            p.unlink()
            print(f"==> Dropped unused toolchain/lib/{p.name} from Linux archive")
PY
}

case "$PLATFORM" in
    windows-*) verify_windows_dlls "$STAGE" ;;
esac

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
                local py; py="$(find_python3)" || { echo "package_release.sh: need zip or python3 for Windows archives" >&2; return 1; }
                "$py" -c "import shutil,sys; shutil.make_archive(sys.argv[1],'zip',sys.argv[2],sys.argv[3])" "$(py_path "$OUT_DIR/$base")" "$(py_path "$TMP_WRAP")" "$dir"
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

# full bundle: as staged (plus macOS Resources handbook check, standalone Linux installer/udev rules, and unused libtrellis cleanup)
cp -a "$STAGE" "$TMP_WRAP/$PKG"
# Ensure macOS .app bundles stay self-contained with the offline handbook inside
# Contents/Resources (even if staged at the top level before packaging).
if [[ "$PLATFORM" == macos-* ]] && [ -d "$TMP_WRAP/$PKG/LogicRook Studio.app/Contents/Resources" ]; then
    APP_RES="$TMP_WRAP/$PKG/LogicRook Studio.app/Contents/Resources"
    if [ ! -e "$APP_RES/handbook" ] && [ -d "$TMP_WRAP/$PKG/handbook" ] && [ ! -L "$TMP_WRAP/$PKG/handbook" ]; then
        cp -a "$TMP_WRAP/$PKG/handbook" "$APP_RES/handbook"
    fi
    if [ ! -e "$APP_RES/Guide.html" ] && [ -f "$TMP_WRAP/$PKG/Guide.html" ]; then
        cp -a "$TMP_WRAP/$PKG/Guide.html" "$APP_RES/Guide.html"
    fi
fi
case "$PLATFORM" in
    linux-*)
        cp -f "$ROOT/scripts/install.sh" "$TMP_WRAP/$PKG/install.sh"
        chmod 0755 "$TMP_WRAP/$PKG/install.sh"
        cp -f "$ROOT/scripts/70-logicrook-fpga.rules" "$TMP_WRAP/$PKG/70-logicrook-fpga.rules"
        chmod 0644 "$TMP_WRAP/$PKG/70-logicrook-fpga.rules"
        drop_unused_linux_libtrellis "$TMP_WRAP/$PKG"
        ;;
esac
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
