"""Render the real Studio views with a clean sample project and an isolated profile."""
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zlib

HERE = Path(__file__).resolve().parent
GUI = HERE.parents[2] / "gui"


def compile_capture():
    # Cargo compiles the normal modules. Only the entry point differs.
    source = (GUI / "src/main.rs").read_text(encoding="utf-8")
    source, separator, _ = source.partition("\nfn main()")
    assert separator
    source = "#![allow(dead_code, unused_imports)]\n" + source.split("\n", 1)[1]
    source = re.sub(r"(?m)^mod (\w+);", r'#[path = "../src/\1.rs"] mod \1;', source)
    source += (HERE / "capture.rs").read_text(encoding="utf-8")
    path = GUI / "examples/guide_capture.rs"
    with path.open("x", encoding="utf-8") as output:
        output.write(source)
    try:
        subprocess.run(["cargo", "build", "--locked", "--release", "--example", path.stem],
                       cwd=GUI, check=True)
    finally:
        if path.read_text(encoding="utf-8") == source:
            path.unlink()


def png(frame):
    # Lossless encoding of the viewport's RGB scanlines at original resolution.
    dimensions, rgb = frame.read_bytes().split(b"\n", 1)
    width, height = map(int, dimensions.split())
    stride = width * 3
    assert len(rgb) == height * stride

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = b"".join(b"\0" + rgb[i:i+stride] for i in range(0, len(rgb), stride))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
            chunk(b"IDAT", zlib.compress(rows, 7)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    release = Path(os.environ.get("CARGO_TARGET_DIR", GUI / "target")) / "release"
    tools = Path(os.environ.get("FPGAFLOW_TOOLCHAIN", release / "toolchain")).resolve()
    if not (tools / "bin").is_dir():
        raise SystemExit("Set FPGAFLOW_TOOLCHAIN to a complete native bundle with ECP5 data.")
    compile_capture()
    with tempfile.TemporaryDirectory(prefix="studio-") as tmp:
        folder = Path(tmp)
        (folder / ".guide-capture").touch()
        (folder / "Projects").mkdir()
        env = dict(os.environ, FPGAFLOW_TOOLCHAIN=str(tools))
        for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "TMP", "TEMP", "TMPDIR"):
            env[name] = tmp
        env.pop("FPGAFLOW_TABLE", None)
        exe = "guide_capture" + (".exe" if os.name == "nt" else "")
        subprocess.run([release / "examples" / exe], cwd=folder, env=env, check=True, timeout=300)
        if not (folder / "shortcuts.rgb").is_file():
            raise SystemExit("Capture interrupted. Original screenshots retained.")
        images = HERE.parent / "images"
        images.mkdir(exist_ok=True)
        for frame in sorted(folder.glob("*.rgb")):
            (images / (frame.stem + ".png")).write_bytes(png(frame))
