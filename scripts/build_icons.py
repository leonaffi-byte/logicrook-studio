"""Build Clock Edge icon resources. Run with resvg-py==0.5.0 only when artwork changes."""
import argparse
from pathlib import Path
import struct

import resvg_py

BRAND = Path(__file__).resolve().parents[1] / "gui/assets/brand"


def render(svg, pixels):
    return resvg_py.svg_to_bytes(svg_string=svg, width=pixels, skip_system_fonts=True)


def tile(mark, mac=False):
    # The navy surround keeps the same contrast over light and dark desktop surfaces.
    content = mark.split("</title>", 1)[1].split("</svg>", 1)[0]
    inset = "translate(12 12) scale(.8125)" if mac else "scale(1)"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">\n'
        '<title>LogicRook Studio</title>\n'
        f'<g transform="{inset}"><rect width="128" height="128" rx="27" fill="#0D1628"/>\n'
        f'<g transform="translate(12 12) scale(.8125)">{content}</g></g>\n</svg>\n'
    )


def ico(svg):
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    directory = struct.pack("<HHH", 0, 1, len(sizes))
    payload = bytearray()
    for size in sizes:
        png = render(svg, size)
        offset = 6 + 16 * len(sizes) + len(payload)
        directory += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
        payload.extend(png)
    return directory + payload


def icns(svg):
    chunks = bytearray()
    for code, size in (("icp4", 16), ("icp5", 32), ("icp6", 64), ("ic07", 128),
                       ("ic08", 256), ("ic09", 512), ("ic10", 1024), ("ic11", 32),
                       ("ic12", 64), ("ic13", 256), ("ic14", 512)):
        png = render(svg, size)
        chunks.extend(struct.pack(">4sI", code.encode(), len(png) + 8))
        chunks.extend(png)
    return struct.pack(">4sI", b"icns", len(chunks) + 8) + chunks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Compare with committed exports")
    args = parser.parse_args()
    light, dark = [(BRAND / f"mark-{mode}.svg").read_text(encoding="utf-8")
                   for mode in ("light", "dark")]
    app = tile(dark)
    exports = {
        "mark-light.png": render(light, 128),
        "mark-dark.png": render(dark, 128),
        "app.svg": app.encode(),
        "app.png": render(app, 256),
        "app.ico": ico(app),
        "app.icns": icns(tile(dark, mac=True)),
    }
    for name, data in exports.items():
        output = BRAND / name
        if args.check:
            if not output.exists() or output.read_bytes() != data:
                raise SystemExit(f"Regenerate {output}")
        else:
            output.write_bytes(data)
    print(f"Checked {len(exports)} Clock Edge exports" if args.check else "Clock Edge icons exported")


if __name__ == "__main__":
    main()
