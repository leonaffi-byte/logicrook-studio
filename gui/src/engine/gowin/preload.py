"""Preload the selected Gowin database while LogicRook is routing.

Invoked in a fresh isolated interpreter. Do not open the selected netlist
or create any output until the parent commits the winning route.
"""
from functools import lru_cache
import gc
from importlib import resources
import re
import sys


# Plain-frame format adapted from Project Apicula bslib.py, MIT license.
# Copyright (c) 2019 Pepijn de Vos. See THIRD_PARTY_LICENSES.md.
def buffered_writer(original, np, crc):
    """Encode plain main-grid frames in batches. Apicula owns all fuse decisions."""
    import os
    newline = os.linesep.encode("ascii")
    table = tuple(format(i, "08b").encode("ascii") for i in range(256))

    def write(fname, bs, hdr, ftr, compress, extra_slots, gw5a_bsram_init_map=None,
              gw5a_bsrams=None, is_gw5a_138=False):
        if (compress or extra_slots or gw5a_bsram_init_map is not None
                or gw5a_bsrams is not None or is_gw5a_138):
            return original(fname, bs, hdr, ftr, compress, extra_slots, gw5a_bsram_init_map,
                            gw5a_bsrams, is_gw5a_138)
        # The device classes already supplied the user code and configuration checksum.
        grid = np.asarray(bs, dtype=np.uint8)
        height, width = grid.shape
        hdr[-1][2:] = height.to_bytes(2, "big")
        pad = -width % 8
        line = (width + pad) // 8
        # Only the first frame includes header commands. Skip the preamble and SPI address.
        prefix = b"".join(data for data in hdr[3:] if data[0] != 0xd2)
        fill = b"\xff" * 6
        with open(fname, "wb", buffering=1024 * 1024) as stream:
            checks = [int.from_bytes(data, "big") & 65535 for data in ftr if data[0] == 10]
            if checks:
                stream.write(f"//CheckSum: 0x{checks[-1]:04X}".encode("ascii") + newline)
                stream.write(f"//UserCode: 0x{checks[-1]:08X}".encode("ascii") + newline)
            for data in hdr:
                stream.write(b"".join(table[b] for b in data) + newline)

            # Bound temporary text storage for the largest grids.
            batch = max(1, (1024 * 1024) // (line * 8 + 64 + len(newline)))
            for start in range(0, height, batch):
                bits = grid[start:start + batch, ::-1]
                if pad:
                    bits = np.hstack((np.ones((len(bits), pad), dtype=np.uint8), bits))
                packed = np.packbits(bits, axis=1)
                frames = np.full((len(bits), line + 8), 255, dtype=np.uint8)
                frames[:, :line] = packed
                # Little-endian CRC, then the six 0xff bytes that seed the next frame.
                for i, data in enumerate(packed):
                    value = crc(prefix + data.tobytes())
                    prefix = fill
                    frames[i, line] = value & 255
                    frames[i, line + 1] = value >> 8
                text = np.empty((len(bits), (line + 8) * 8 + len(newline)), dtype=np.uint8)
                np.add(np.unpackbits(frames, axis=1), 48, out=text[:, :-len(newline)])
                text[:, -len(newline):] = np.frombuffer(newline, dtype=np.uint8)
                stream.write(text)
            for data in ftr:
                stream.write(b"".join(table[b] for b in data) + newline)
        print(f"LogicRook wrote {height} uncompressed frames in batches")

    return write


def run_packer(adapter=None):
    sys.path.insert(0, sys.argv.pop(1))
    import fastcrc, msgspec, numpy  # Require the accelerated dependencies.
    from apycula import gowin_pack as ap

    if len(sys.argv) < 3 or sys.argv[1] != "-d" or not re.fullmatch(r"GW[A-Z0-9]+-[A-Z0-9]+", sys.argv[2]):
        raise ValueError("Expected a Gowin die name")
    die = sys.argv[2]
    if (die == "GW1N-2") != (adapter is not None):
        raise ValueError("GW1N-2 requires its dedicated packing adapter")

    # Keep Apicula's own decoder and key its cache by the exact file path.
    # Avoid repeated full collections while constructing the large device
    # object. The process handles one route and exits.
    ap.load_chipdb = lru_cache(maxsize=1)(ap.load_chipdb)
    with resources.as_file(resources.files("apycula") / f"{die}.msgpack.xz") as path:
        gc.disable()
        try:
            ap.load_chipdb(path)
            # The entire loaded graph stays live for the remainder of this
            # one-shot process. Keep it out of cycle scans during packing
            # and interpreter shutdown. Newly allocated objects stay tracked.
            gc.freeze()
        finally:
            gc.enable()

    if sys.stdin.buffer.read(1) != b"1":
        return 1
    # Install only in this one-shot interpreter, after the winning route is ready.
    ap.bslib.write_bitstream = buffered_writer(ap.bslib.write_bitstream, numpy, ap.bslib.make_crc16_arc())
    return adapter() if adapter is not None else ap.main()
