# SPDX-License-Identifier: MPL-2.0
"""LogicRook's experimental GW1N-1P5C adapter for pinned Project Apicula.

Invoked by preload.py after the verified die and route are ready. Use the
GW1N base class against GW1N-2's own tables. No other device is substituted.
"""
import json
from pathlib import Path
import re


def check_gw1n2_constants(top, db):
    """Reject legacy routes that rely on a Q6/Q7 alias for a constant."""
    # Check the actual PIP, even when the router has given the net a
    # different name. The same wire names can occur outside logic tiles.
    suspect = re.compile(r"(?:^|;)X(\d+)Y(\d+)/(A7|C6|X0[3478]|[NSEW](?:26|27|82|83)0)/VCC(?=;|$)")
    for name, net in top["netnames"].items():
        for match in suspect.finditer(net["attributes"].get("ROUTING", "")):
            x, y, wire = match.groups()
            if db[int(y), int(x)].ttyp in (17, 18, 19):
                raise ValueError(
                    f"Unreliable GW1N-2 VCC connection on {name} at X{x}Y{y}/{wire}. "
                    "Rebuild the GW1N-2 routing database and reroute."
                )


def pack_gw1n2():
    import numpy as np
    from apycula import bslib, gowin_pack as ap

    args = ap.CliArgs()
    if args.get_device() != "GW1N-2" or args.get_compress():
        raise ValueError("Only uncompressed GW1N-2 output is supported")
    top = json.loads(Path(args.get_netlist_filename()).read_bytes())["modules"]["top"]
    settings = top["settings"]
    part = settings["packer.partno"]
    allowed = r"GOWIN_(VCC|GND)|GSR|IBUF|OBUF|ALU|LUT[1-4]|DFF[A-Z]*|MUX2_LUT[5-8]"
    for name, cell in top["cells"].items():
        if not re.fullmatch(allowed, cell["type"]):
            raise ValueError(f"Unqualified GW1N-2 primitive {cell['type']} on {name}")
    route = ap.Netlist(args)
    device = ap.GW1N(args, route)
    check_gw1n2_constants(top, device.chipdb.db)
    print("GW1N-2 routing check passed for Q6/Q7 constant aliases")
    packages = device.chipdb.db.packages
    if (part not in packages or packages[part][1] != "GW1N-1P5C"
            or settings["packer.speed"] != packages[part][2]):
        raise ValueError(f"Unexpected GW1N-2 order code or grade {part}")
    image = ap.Bitstream_GW1_2(args, device)
    pack = ap.Pack(args, route, device)
    pack.route()
    pack.set_const_fuses()
    pack.place()
    image.set_fuses(pack.get_fuses())
    expected = np.asarray(device.fuse_bitmap(image.main_tilemap)).copy()
    if expected.shape != (466, 1216) or device.has_bsram_init_data():
        raise ValueError(f"Unqualified GW1N-2 geometry {expected.shape}")
    image.write()
    # bslib checks the frame CRCs while reading. The returned bitmap
    # excludes header, footer, CRC and padding bits.
    actual, header, footer, extra = bslib.read_bitstream(image.output_name)
    if (bytes(header[3]) != bytes.fromhex("060000000120681b") or extra
            or not np.array_equal(expected, actual)):
        raise ValueError("GW1N-2 configuration readback, geometry or device ID mismatch")
    print(f"GW1N-2 readback matched {expected.size} configuration bits and IDCODE for {part}")
