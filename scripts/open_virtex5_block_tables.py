# SPDX-License-Identifier: MPL-2.0
"""Extract multi-row RAM and DSP pins and bit coordinates for Virtex-4 through Virtex-7."""
import re


def ram_table(text, family):
    tile = text.split("tile_class BRAM {\n", 1)[1].split("\n\t\t}", 1)[0]
    pins, attrs, data = {}, {}, {}
    if family >= 6:
        if family == 7:
            # The address cascade is a separate BEL on 7 series.
            address = tile.split("bel BRAM_ADDR {")[1].split("\n\t\t\t}")[0]
            for name, row, wire in re.findall(r"input IMUX_(ADDR\w+) = CELL\[(\d+)\]\.([^; ]+);", address):
                pins[name] = [int(row), wire]
            assert len(pins) == 62
        tile = tile.split("bel BRAM_F {")[1].split("\n\t\t\t}")[0]
        # This revision keeps Virtex-6 and Virtex-7 settings in the legacy tile database.
        legacy = "BRAM" if family == 6 else "(?:BRAM|BRAM_ADDR)"
        for key, loc, group in re.findall(r"^\t" + legacy + r":([\w.]+): (R\d.*)\n((?:\t\t[01]+: .*\n)*)", text, re.M):
            bits = [list(map(int, p)) for p in re.findall(r"R(\d+)\.F(\d+)\.B(\d+)", loc)]
            if key in ("DATA_L", "DATA_U"):
                data[key] = [320*m+b for _, m, b in reversed(bits)]
            elif bits and all(row < 5 for row, _, _ in bits):
                inv = loc.partition(" inv ")[2] or "0"*len(bits)
                opts = {k: int(v, 2) for v, k in re.findall(r"([01]+): (\w+)", group)}
                attrs[key] = [[(r, ~(64*m+b) if i == "1" else 64*m+b)
                               for (r, m, b), i in zip(bits, inv, strict=True)], opts]
    else:
        size = 80 if family == 4 else 64

        def positions(loc):
            return [(int(r), ~(size*int(m)+int(b)) if inv else size*int(m)+int(b))
                    for inv, r, m, b in re.findall(r"(!?)MAIN\[(\d+)\]\[(\d+)\]\[(\d+)\]", loc)]

        for key, loc, group in re.findall(r"attribute (\w+) @([^;\n{]+)(?:;| \{\n([^}]+)\})", tile):
            if key in ("DATA", "DATA_L", "DATA_U"):
                data[key] = [320*int(m)+int(b) for m, b in reversed(re.findall(r"DATA\[(\d+)\]\[(\d+)\]", loc))]
            elif positions(loc):
                attrs[key] = [positions(loc), {k.lstrip("_"): int(v, 2)
                                               for k, v in re.findall(r"(\w+) = 0b([01]+)", group)}]
        for pin, inv in re.findall(r"input (\S+) = \^\S+ @(\S+);", tile):
            attrs["INV."+pin] = [positions(inv), {}]
    for name, row, wire in re.findall(r"(?:input|output) (\S+) = \^?CELL\[(\d+)\]\.([^; ]+)", tile):
        pins[name] = [int(row), wire.replace("OUT_BEL", "OUT")]
    # The mapping repeats on every minor. Check the complete vector before compacting.
    for key, seq in data.items():
        step = 256 if family == 4 else 128
        assert len(seq) == 16384 and len(set(seq)) == len(seq)
        assert all(v == seq[i % step] + 320*(i//step) for i, v in enumerate(seq))
        data[key] = seq[:step]
    assert data and pins and attrs
    return dict(pins=pins, attrs=attrs, data=data, family=family)


def dsp_tables(text, family):
    tile = text.split("tile_class DSP {\n", 1)[1].split("\n\t\t}", 1)[0]
    height = 80 if family == 4 else 64

    def positions(loc):
        return [(int(row), ~(height*int(m)+int(b)) if inv else height*int(m)+int(b))
                for inv, row, m, b in re.findall(r"(!?)MAIN\[(\d+)\]\[(\d+)\]\[(\d+)\]", loc)]

    def choices(group):
        return {k: int(v, 2) for k, v in re.findall(r"(\w+) = 0b([01]+)", group)}

    # Some Virtex-6 control pins have a secondary mux with local ties.
    ties = {(int(row), name): [positions(loc), choices(group)] for row, name, loc, group in
            re.findall(r"mux CELL\[(\d+)\]\.(\S+) @(.*) \{\n([^}]+)\}", tile)}
    sites = []
    for i in range(2):
        body = tile.split(f"bel DSP[{i}] {{")[1].split("\n\t\t\t}")[0]
        attrs = {key: [positions(loc), choices(group)] for key, loc, group in
                 re.findall(r"attribute (\w+) @([^;\n{]+)(?:;| \{\n([^}]+)\})", body)}
        pins = {}
        for key, row, wire in re.findall(r"(?:input|output) (\S+) = \^?CELL\[(\d+)\]\.([^;, ]+)", body):
            if not key.startswith(("A[", "B[", "P[", "OPMODE", "ALUMODE", "INMODE", "SUBTRACT", "CARRYIN")):
                continue
            pins[key] = [int(row), wire.replace("_BEL", "").replace("_TMIN", "")]
            if (int(row), wire) in ties:
                attrs["TIE."+key] = ties[int(row), wire]
        for key, loc in re.findall(r"input (\S+) = \^\S+ @(\S+);", body):
            if key in pins:
                attrs["INV."+key] = [positions(loc), {}]
        assert all(bits for bits, _ in attrs.values())
        assert all(f"P[{j}]" in pins for j in range(48))
        sites.append(dict(pins=pins, attrs=attrs, family=family))
    return sites
