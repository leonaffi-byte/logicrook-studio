"""Experimental open Cyclone IV E (EP4CE22F17) flow. Measured DE0-Nano I/O groups, combinational outputs and multi-LAB routing."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate

REV = "f49270c3d4251d41f90c5db405c020984896fc01"
KIT = "66f9a0446345571f8dfa37742defd20872a740cbb2731aee91a055ced6c2ec18"
BOARD = "b3a12f994e09c41a46d04715ab40298fcd2372da7308184aea7c64fa78a544b7"
EXAMPLES = ["examples/de0nano_" + s + "_openflow.rbf" for s in ("cnt24", "cnt25_led0", "lfsr_slow")]
PARTS_TSV = Path(__file__).resolve().parent.parent / "lib" / "open_ep4.tsv"
PROVEN_COLS = range(34, 42)
PROVEN_ROWS = range(23, 34)
MAX_REGS = 192


def check(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_parts(path=PARTS_TSV):
    """Load exact supported Cyclone IV E ordering codes from lib/open_ep4.tsv."""
    parts = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        rows = (line for line in handle if line.strip() and not line.lstrip().startswith("#"))
        reader = csv.DictReader(rows, delimiter="\t")
        check(reader.fieldnames == ["device", "part"], "expected device<TAB>part header in open_ep4.tsv")
        for row in reader:
            dev = (row.get("device") or "").strip().upper()
            part = (row.get("part") or "").strip().upper()
            check(dev and part and part not in parts, f"invalid or duplicate part row {row!r}")
            parts[part] = dev
    check(bool(parts), "empty open_ep4.tsv")
    return parts


CORE_TOOLS = frozenset({
    "tools/rbf.py", "tools/rlabel.py", "tools/blinky_gen.py", "tools/routing_model.py",
    "tools/pnr/pnr.py", "tools/pnr/emit.py", "tools/pnr/alukeep.v",
})
CORE_FUZZ = frozenset({
    "fuzz/lab_grid.json", "fuzz/lut_slots.json", "fuzz/lim_codes_ll.json",
    "fuzz/li_struct.json", "fuzz/li_joint.json", "fuzz/li_or.json",
    "fuzz/feat_bits.json", "fuzz/ff_db.json", "fuzz/ff_db2.json",
    "fuzz/pins.json", "fuzz/clock.json", "fuzz/paths.json",
    "fuzz/proven_trees.json", "fuzz/io_out_invert.json",
    "fuzz/wire_codes.json", "fuzz/wire_hops.json", "fuzz/wire_chains.json",
    "fuzz/clock_tree.json", "fuzz/clock_tree2.json", "fuzz/clock_tree3.json",
    "fuzz/clock_tree_pnr.json",
    "fuzz/io_paths_all.json", "fuzz/io_paths_all_lab32.json", "fuzz/io_paths_out31.json",
    "fuzz/gpio32.json", "fuzz/gpio32n.json", "fuzz/gpioin.json", "fuzz/gpioin2.json",
    "fuzz/gpioin_D11_pinbits.json", "fuzz/gpioin_D12.json", "fuzz/gpioin_E10.json",
    "fuzz/gpioin_E11.json", "fuzz/gpioin_none_resid.json",
})


def _want_member(name):
    if name in CORE_TOOLS or name in CORE_FUZZ or name in EXAMPLES:
        return True
    if name.startswith(("fuzz/col_vert_", "fuzz/row_horiz_")) and name.endswith(".json"):
        return True
    if name.startswith("fuzz/clock_tree_L") and name.endswith(".json"):
        stem = name[len("fuzz/clock_tree_L"):]
        stem = stem[:-len(".clk.json")] if stem.endswith(".clk.json") else stem[:-len(".json")]
        try:
            labs = [tuple(map(int, tok.split("x"))) for tok in stem.split("_")]
        except ValueError:
            return False
        return all(x in PROVEN_COLS and y in PROVEN_ROWS for x, y in labs)
    return False


def unpack(archive, root):
    data = archive.read_bytes()
    check(digest(data) == KIT, "wrong EP4CE22 kit SHA-256")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar:
            name = member.name.partition("/")[2]
            if member.isfile() and _want_member(name):
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(tar.extractfile(member).read())


def prepare(root):
    # Speed up pure-Python CRC-16/MODBUS in the temp copy of tools/rbf.py with an
    # exact 256-entry lookup table (identical polynomial 0xA001, init 0xFFFF).
    rbf_py = root / "tools/rbf.py"
    rtext = rbf_py.read_text(encoding="utf-8")
    rtext = rtext.replace(
        "def crc16(data, c=0xFFFF):\n"
        "    for x in data:\n"
        "        c ^= x\n"
        "        for _ in range(8):\n"
        "            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1\n"
        "    return c",
        "_CRC16_TAB = []\n"
        "for _i in range(256):\n"
        "    _c = _i\n"
        "    for _ in range(8):\n"
        "        _c = (_c >> 1) ^ 0xA001 if _c & 1 else _c >> 1\n"
        "    _CRC16_TAB.append(_c)\n"
        "def crc16(data, c=0xFFFF):\n"
        "    tab = _CRC16_TAB\n"
        "    for x in data:\n"
        "        c = (c >> 8) ^ tab[(c ^ x) & 0xFF]\n"
        "    return c",
        1,
    )
    rbf_py.write_text(rtext, encoding="utf-8")

    # The upstream seed files are unpublished. Reconstruct the *fixed board*
    # configuration instead, removing every site and local route in column 38
    # rows 30..32. Row 20 of column 38 is unused in every reference, and all
    # other LABs in the proven region (rows 23..33) are already blank.
    sys.path.insert(0, str(root / "tools"))
    from rbf import Rbf, crc16
    from rlabel import relbyte
    grid = json.loads((root / "fuzz/lab_grid.json").read_bytes())
    for i, name in enumerate(EXAMPLES, 1):
        image = Rbf.load(root / name)
        for row in ("30", "31", "32"):
            for offset in range(-2, 68):
                b, k = relbyte(*grid["row"][row], offset)
                src = relbyte(*grid["row"]["20"], offset)
                for f in range(1858 - 22, 1858 + 18):
                    image.set_bit(f, b, k, image.get_bit(f, *src))
        # Only frames 1836..1875 were modified; recompute their CRCs directly.
        for f in range(1858 - 22, 1858 + 18):
            o = image.frame_off(f)
            image.d[o + 296:o + 298] = crc16(image.d[o + 1:o + 296]).to_bytes(2, "little")
        check(digest(image.d) == BOARD, "inconsistent DE0-Nano fixed board reconstruction")
        dest = root / "work" / f"bl_e{i}"
        dest.mkdir(parents=True)
        image.save(dest / "top.rbf")
    (root / "work/grid").mkdir()
    legal = [f"{x} {y}\n" for x in PROVEN_COLS for y in PROVEN_ROWS
             if str(x) in grid["col"] and str(y) in grid["row"]]
    (root / "work/grid/legal.txt").write_text("".join(legal), encoding="utf-8")

    # Build zero-conflict composite I/O bundles in the temporary directory from
    # the measured, board-proven tables already in fuzz/ (never modifying kit.tgz).
    # For D12/E10/E11, subtract gpioin_none_resid.json — the exact same measured
    # baseline subtraction that produces gpioin_D11_pinbits.json bit-for-bit,
    # yielding only that pin's periphery cell and CRAM input route bits.
    crc_pbytes = {1190, 1191, 1488, 1489}
    d11_bits = [e for e in json.loads((root / "fuzz/gpioin_D11_pinbits.json").read_bytes())
                if not (e[0] == "pbit" and e[1] in crc_pbytes)]
    none_resid = {tuple(e[:-1]) for e in json.loads((root / "fuzz/gpioin_none_resid.json").read_bytes())
                  if not (e[0] == "pbit" and e[1] in crc_pbytes)}
    gin_metas = {
        "D11": dict(inputs={"D11": [38, 32, 10]}, outputs={},
                    routes={"D11": {"lines": [5], "port": "datab"}}, bits=d11_bits),
    }
    for gin in ("D12", "E10", "E11"):
        raw_g = json.loads((root / f"fuzz/gpioin_{gin}.json").read_bytes())
        delta_bits = [e for e in raw_g["bits"]
                      if not (e[0] == "pbit" and e[1] in crc_pbytes) and tuple(e[:-1]) not in none_resid]
        gin_metas[gin] = dict(
            inputs={gin: raw_g["inputs"][gin]},
            outputs={},
            routes={gin: raw_g["routes"][gin]},
            bits=delta_bits,
        )

    def merge_bundles(*parts):
        ins, outs, routes, seen = {}, {}, {}, {}
        bits = []
        for part in parts:
            for p, slot in part.get("inputs", {}).items():
                check(p not in ins and tuple(slot) not in {tuple(v) for v in ins.values()} | {tuple(v) for v in outs.values()},
                      f"overlapping input slot in composite bundle: {p}")
                ins[p] = slot
            for p, slot in part.get("outputs", {}).items():
                check(p not in outs and tuple(slot) not in {tuple(v) for v in ins.values()} | {tuple(v) for v in outs.values()},
                      f"overlapping output slot in composite bundle: {p}")
                outs[p] = slot
            for p, rt in part.get("routes", {}).items():
                check(p not in routes, f"duplicate route in composite bundle: {p}")
                routes[p] = rt
            for row in part.get("bits", []):
                if row[0] == "pbit" and row[1] in crc_pbytes:
                    continue
                key = tuple(row[:-1])
                check(key not in seen or seen[key] == row[-1], f"conflicting composite bundle bit {key}")
                if key not in seen:
                    seen[key] = row[-1]
                    bits.append(row)
        return dict(inputs=ins, outputs=outs, routes=routes, bits=bits)

    b_all = json.loads((root / "fuzz/io_paths_all.json").read_bytes())
    b_out31 = json.loads((root / "fuzz/io_paths_out31.json").read_bytes())
    b_g32n = json.loads((root / "fuzz/gpio32n.json").read_bytes())
    composites = {"all_gpio.json": merge_bundles(b_all, b_g32n)}
    for gin, meta in gin_metas.items():
        tag = gin.lower()
        composites[f"{tag}_a15.json"] = merge_bundles(meta)
        composites[f"{tag}_out31.json"] = merge_bundles(b_out31, meta)
        composites[f"{tag}_gpio32n.json"] = merge_bundles(b_g32n, meta)
        composites[f"all_{tag}.json"] = merge_bundles(b_all, meta)
        composites[f"all_gpio_{tag}.json"] = merge_bundles(b_all, b_g32n, meta)
    for fname, payload in composites.items():
        (root / "fuzz" / fname).write_text(json.dumps(payload), encoding="utf-8")

    # Patch the unpacked router and emitter in the temporary directory only:
    # 1. Register the additional measured & zero-conflict composite bundles.
    # 2. Feed one pre-checked Yosys netlist to all placement attempts.
    # 3. Never insert hidden input or output pipeline registers.
    # 4. Support 8..12 LAB trees in rows 23..33 with lane-bounds checks and
    #    folded Hamiltonian initial placement (leaving 1..7 LAB builds byte-identical).
    extra_bundles = (
        '"all_lab32": "io_paths_all_lab32.json", '
        '"gpioin_D12": "gpioin_D12.json", '
        '"gpioin_E10": "gpioin_E10.json", '
        '"gpioin_E11": "gpioin_E11.json", '
        '"all_gpio": "all_gpio.json", '
    ) + "".join(
        f'"{t}_a15": "{t}_a15.json", "{t}_out31": "{t}_out31.json", '
        f'"{t}_gpio32n": "{t}_gpio32n.json", "all_{t}": "all_{t}.json", '
        f'"all_gpio_{t}": "all_gpio_{t}.json", '
        for t in ("d11", "d12", "e10", "e11")
    )
    router = root / "tools/pnr/pnr.py"
    text = router.read_text(encoding="utf-8")
    text = text.replace('"gpio32": "gpio32.json"}', extra_bundles + '"gpio32": "gpio32.json"}', 1)
    text = text.replace("ADD_IO_ABSORBED = {}", "ADD_IO_ABSORBED = {}\nCOMB_OUTPUTS = {}\nCOMB_OUT_LUTS = set()", 1)
    start = text.index("    alu =", text.index("def synth("))
    text = text[:start] + text[text.index("    m = json.load(open(out_json))", start):]

    add_io_start = text.index("def add_io(ports, luts, dffs, pins, absorb=True):")
    add_io_end = text.index("\n# ---------------------------------------------------------------- front end", add_io_start)
    custom_add_io = '''def add_io(ports, luts, dffs, pins, absorb=True):
    """Map I/O pins to measured slots with zero hidden pipeline registers."""
    fixed, ext, outs = {}, {}, []
    absorbed = ADD_IO_ABSORBED
    _meta = json.load(open(R + "/work/io_meta.json")) if os.path.exists(R + "/work/io_meta.json") else {}
    _inv_led = set(_meta.get("inv_leds", []))
    _absorb_in = set(_meta.get("absorb_in", []))
    _comb_out = set(_meta.get("comb_out", []))
    _comb_absorb = dict(_meta.get("comb_absorb", {}))
    in_remap = {}
    items = [(k, v) for k, v in pins.items() if k[0] != "clk"]
    # Process inputs first so direct input-to-output combinational outputs read the buffered wire.
    for (pname, bit), pin in items:
        if pin not in IO_SLOT:
            sys.exit(f"pnr: pin {pin} has no decoded path (run tools/pnr/io_probe.py {pin})")
        direction, bits = ports[pname]
        if direction != "input":
            continue
        net = bits[bit]
        if pin in _absorb_in:
            ff, = [f for f in dffs if f["d"] == net]
            fixed[ff["name"]] = tuple(IO_SLOT[pin])
        else:
            w = f"io_{pin}_w"
            for l in luts:
                l["ins"] = [w if n_ == net else n_ for n_ in l["ins"]]
                if l.get("arith"):
                    ar_ = l["arith"]
                    if ar_.get("a") == net:
                        ar_["a"] = w
                    if ar_.get("b") == net:
                        ar_["b"] = w
                    if ar_.get("cnet") and ar_["cnet"][0] == net:
                        ar_["cnet"][0] = w
            for f in dffs:
                if f["d"] == net:
                    f["d"] = w
            lname = f"io_{pin}_lut"
            luts.append({"name": lname, "ins": [net], "out": w, "init": [0, 1]})
            fixed[lname] = tuple(IO_SLOT[pin])
            in_remap[net] = w
        rt = IO[pin]["route"]
        ext[net] = (pin, tuple(IO_SLOT[pin]), rt["port"], rt["lines"])

    for (pname, bit), pin in items:
        direction, bits = ports[pname]
        if direction != "output":
            continue
        net = bits[bit]
        if pin in _comb_out:
            if pin in _comb_absorb:
                lname = _comb_absorb[pin]
                fixed[lname] = tuple(IO_SLOT[pin])
            elif net in ("0", "1"):
                lname = f"io_{pin}_out_lut"
                luts.append({"name": lname, "ins": [], "out": f"io_{pin}_out_w", "init": [int(net)]})
                fixed[lname] = tuple(IO_SLOT[pin])
            elif net in INV_OUT:
                lname = f"io_{pin}_out_lut"
                luts.append({"name": lname, "ins": [INV_OUT[net]], "out": f"io_{pin}_out_w", "init": [1, 0]})
                fixed[lname] = tuple(IO_SLOT[pin])
            else:
                src_net = in_remap.get(net, net)
                lname = f"io_{pin}_out_lut"
                luts.append({"name": lname, "ins": [src_net], "out": f"io_{pin}_out_w", "init": [0, 1]})
                fixed[lname] = tuple(IO_SLOT[pin])
            COMB_OUTPUTS[pin] = lname
            COMB_OUT_LUTS.add(lname)
            outs.append(pin)
            continue
        if absorb and (net in INV_OUT or pin in _inv_led) and os.path.exists(R + "/fuzz/io_out_invert.json"):
            src_net = INV_OUT.get(net, net)
            own = [f for f in dffs if f["q"] == src_net and f["name"] not in fixed and f["name"] not in USER_PLACED]
            if own:
                fixed[own[0]["name"]] = tuple(IO_SLOT[pin])
                absorbed[pin] = own[0]["name"]
                if (net in INV_OUT) ^ (pin in _inv_led):
                    INVERTED_PINS.add(pin)
                outs.append(pin)
                continue
        own = [f for f in dffs if f["q"] == net and f["name"] not in fixed and f["name"] not in USER_PLACED] if absorb else []
        if own:
            fixed[own[0]["name"]] = tuple(IO_SLOT[pin])
            absorbed[pin] = own[0]["name"]
            outs.append(pin)
        else:
            sys.exit(f"pnr: output {pin} could not absorb its register")
    return fixed, ext, outs
'''
    text = text[:add_io_start] + custom_add_io + text[add_io_end:]
    text = text.replace("for absorb in (True, False):", "for absorb in (True,):")
    text = text.replace(
        "ADD_IO_ABSORBED.clear(); EXT.clear(); INV_OUT.clear(); INVERTED_PINS.clear()",
        "ADD_IO_ABSORBED.clear(); COMB_OUTPUTS.clear(); COMB_OUT_LUTS.clear(); EXT.clear(); INV_OUT.clear(); INVERTED_PINS.clear()",
        1,
    )
    text = text.replace(
        '            labs_ff.add((x, y))\n    for (x, y) in labs_ff:',
        '            labs_ff.add((x, y))\n'
        '        elif e["lut"]["name"] in COMB_OUT_LUTS:\n'
        '            pips += [(f"LCCOMB_X{x}_Y{y}_N{n}", f"LE_BUFFER_X{x}_Y{y}_N0_I{n}"),\n'
        '                     (f"LCCOMB_X{x}_Y{y}_N{n}", f"LE_BUFFER_X{x}_Y{y}_N0_I{n+1}")]\n'
        '    for (x, y) in labs_ff:',
        1,
    )
    text = text.replace(
        '"outputs": outs, "absorbed": ADD_IO_ABSORBED,',
        '"outputs": outs, "absorbed": ADD_IO_ABSORBED, "comb_outputs": COMB_OUTPUTS,',
        1,
    )
    # Large-design (>7 LABs, rows 23..33) support without changing 1..7 LAB builds:
    # - Relax proven row floor from 25 to 23 (outside JTAG rows 18..21).
    # - Filter out chain entries whose relative byte offsets wrap outside bit lanes 0..7.
    # - For >7 LABs, initialize placement with a folded Hamiltonian loop (out on even LABs,
    #   back on odd LABs) and DFS netlist walk so feedback/ring graphs stay <=2 LABs apart,
    #   skip Stage-1 random melting on seed 1, stop polish once BAD[0]==0, and route cross-LAB LEs first.
    text = text.replace(
        'PROVEN = bool(os.environ.get("PNR_PROVEN_ONLY"))',
        'from rlabel import relbyte as _rb\n'
        '_RW = json.load(open(os.path.join(R, "fuzz", "lab_grid.json")))["row"]\n'
        'PROVEN = bool(os.environ.get("PNR_PROVEN_ONLY"))',
        1,
    )
    text = text.replace("not 25 <= _yd <= 33", "not 23 <= _yd <= 33", 1)
    text = text.replace(
        'if (_r[0][1], _r[0][2]) in _LEGAL:',
        'if (_r[0][1], _r[0][2]) in _LEGAL and all(0 <= _rb(*_RW[str(_yd)], _b[1])[1] < 8 for _b in _e["bits"]):',
        1,
    )
    bfs_block = (
        '    if len(labs) > 7 and init is None and not chains:\n'
        '        adj_le = collections.defaultdict(list)\n'
        '        for e_ in les:\n'
        '            u_ = e_["id"]\n'
        '            for net_ in e_["lut"]["ins"]:\n'
        '                if net_ in drv:\n'
        '                    v_ = drv[net_][0]\n'
        '                    if v_ != u_:\n'
        '                        adj_le[u_].append(v_); adj_le[v_].append(u_)\n'
        '        phys = sorted(labs, key=lambda t: (t[0], -t[1]))\n'
        '        lorder = phys[0::2] + list(reversed(phys[1::2]))\n'
        '        if (38, 31) in lorder:\n'
        '            k0 = lorder.index((38, 31))\n'
        '            lorder = lorder[k0:] + lorder[:k0]\n'
        '        le_order, le_seen = [], set(fixed)\n'
        '        stack_le = list(reversed(sorted(fixed)))\n'
        '        while len(le_order) < len(others):\n'
        '            if not stack_le:\n'
        '                for u_ in others:\n'
        '                    if u_ not in le_seen:\n'
        '                        stack_le.append(u_); le_seen.add(u_); le_order.append(u_); break\n'
        '            u_ = stack_le.pop()\n'
        '            for v_ in adj_le[u_]:\n'
        '                if v_ not in le_seen:\n'
        '                    le_seen.add(v_); le_order.append(v_); stack_le.append(v_)\n'
        '        by_lab = {l_: [s_ for s_ in free if s_[:2] == l_] for l_ in lorder}\n'
        '        ordered_free = []\n'
        '        per_lab_cap = max(1, (len(others) + len(lorder) - 1) // len(lorder))\n'
        '        for l_ in lorder:\n'
        '            ordered_free.extend(by_lab[l_][:per_lab_cap])\n'
        '        for l_ in lorder:\n'
        '            ordered_free.extend(by_lab[l_][per_lab_cap:])\n'
        '        others[:] = le_order\n'
        '        free[:] = ordered_free\n'
        '        if seed > 1:\n'
        '            for _ in range(max(4, len(others) // 12)):\n'
        '                i1, i2 = rnd.randrange(len(free)), rnd.randrange(len(free))\n'
        '                free[i1], free[i2] = free[i2], free[i1]\n'
        '    else:\n'
        '        rnd.shuffle(free)\n'
    )
    text = text.replace("    rnd.shuffle(free)\n", bfs_block, 1)
    text = text.replace(
        "    for it in range(int(os.environ.get('PNR_ITERS', '40000')) if (movable or mchains) and init is None else 0):",
        '    _n1 = 0 if (len(labs) > 7 and not chains and seed == 1) else int(os.environ.get("PNR_ITERS", "40000"))\n'
        '    for it in range(_n1 if (movable or mchains) and init is None else 0):',
        1,
    )
    text = text.replace(
        "while improved and (cur >= 1 if FT else cur >= 300) and rounds < 6:",
        "while improved and ((BAD[0] > 0 if len(labs) > 7 else cur >= 1) if FT else cur >= 300) and rounds < (3 if len(labs) > 7 else 6):",
        1,
    )
    text = text.replace(
        "                    if EREACH.get((s, t), set()) & {n_, n_ + 1} or (ST[0] == 1 and EREACH.get((s, t))):\n"
        "                        xcnt[(s, t)] += 1\n"
        "                        c += 20\n"
        "                        continue",
        "                    if EREACH.get((s, t), set()) & {n_, n_ + 1} or (ST[0] == 1 and EREACH.get((s, t))):\n"
        "                        xcnt[(s, t)] += 1\n"
        "                        c += 20 + (12 * max(0, abs(t[0] - s[0]) + abs(t[1] - s[1]) - 1) if not any(e_['ff'] for e_ in les) else 0)\n"
        "                        continue",
        1,
    )
    text = text.replace(
        "work.sort(key=lambda w: -len(set(w[2])))",
        "work.sort(key=(lambda w: (-sum(1 for net in set(w[2]) if net in EXT or (net in drv and pos[drv[net][0]][:2] != lab)), -len(set(w[2])))) if len(lab_les) > 7 else (lambda w: -len(set(w[2]))))",
        1,
    )
    text = text.replace(
        "        res = solve(0, [])\n",
        "        res = solve(0, [])\n"
        "        if res is None:\n"
        "            budget[0] = int(os.environ.get('PNR_SOLVE_BUDGET', '2000'))\n"
        "            def solve_bt(idx, acc):\n"
        "                if idx == len(work):\n"
        "                    return acc\n"
        "                budget[0] -= 1\n"
        "                if budget[0] < 0:\n"
        "                    return None\n"
        "                e, n, ins = work[idx]\n"
        "                uniq = list(dict.fromkeys(ins))\n"
        "                ar_ = e['lut'].get('arith')\n"
        "                pset = (['datad', 'datac'] if e['lut'].get('ft') else PORTS) if not ar_ else ['dataa', 'datab']\n"
        "                def assign_ports(pidx, perm, plan):\n"
        "                    if pidx == len(uniq):\n"
        "                        return solve_bt(idx + 1, acc + [(e, n, plan)])\n"
        "                    net, port = uniq[pidx], perm[pidx]\n"
        "                    opts = options(lab, n, port, net)\n"
        "                    opts.sort(key=lambda o: ({'pin': 0, 'own': 0, 'll': 1, 'buf': 2, 'wire': 3}[o[0]], sum(1 for k, v in o[1] if k not in owner)))\n"
        "                    tried = 0\n"
        "                    for o in opts:\n"
        "                        if not fits(o[1]):\n"
        "                            continue\n"
        "                        new_k = []\n"
        "                        for k, v in o[1]:\n"
        "                            if k not in owner:\n"
        "                                owner[k] = v\n"
        "                                new_k.append(k)\n"
        "                        r = assign_ports(pidx + 1, perm, plan + [(net, port, o)])\n"
        "                        if r is not None:\n"
        "                            return r\n"
        "                        for k in new_k:\n"
        "                            owner.pop(k, None)\n"
        "                        tried += 1\n"
        "                        if tried >= 3 or budget[0] < 0:\n"
        "                            break\n"
        "                    return None\n"
        "                for perm in itertools.permutations(pset, len(uniq)):\n"
        "                    r = assign_ports(0, perm, [])\n"
        "                    if r is not None:\n"
        "                        return r\n"
        "                    if budget[0] < 0:\n"
        "                        return None\n"
        "                return None\n"
        "            work.sort(key=lambda w: (-sum(1 for net in set(w[2]) if net in EXT or (net in drv and pos[drv[net][0]][:2] != lab)), -len(set(w[2]))))\n"
        "            res = solve_bt(0, [])\n",
        1,
    )
    router.write_text(text, encoding="utf-8")

    emitter = root / "tools/pnr/emit.py"
    etext = emitter.read_text(encoding="utf-8")
    etext = etext.replace('"m9kgpio": "m9kgpio.json"}', extra_bundles + '"m9kgpio": "m9kgpio.json"}', 1)
    emitter.write_text(etext, encoding="utf-8")

    # Upstream blinky_gen.py already lets TREE win over LAB-relative FEAT rules
    # at spine frames (e.g. col-37 FEAT (18,30) lands in spine frame 1837),
    # but prints a spurious conflict before its final TREE pass restores them.
    gen = root / "tools/blinky_gen.py"
    gtext = gen.read_text(encoding="utf-8")
    gtext = gtext.replace(
        '        present = e["feature"] in labfeat[(x, y)]\n'
        '        put(absbit(x, y, df, db), int(present) ^ int(e["inverted"]), "FEAT")',
        '        present = e["feature"] in labfeat[(x, y)]\n'
        '        _pos = absbit(x, y, df, db)\n'
        '        if _pos[0] in (1210, 1212, 1216, 1835, 1836, 1837) and model.get(_pos, (None, None))[1] == "CLOCK-tree":\n'
        '            continue\n'
        '        put(_pos, int(present) ^ int(e["inverted"]), "FEAT")',
        1,
    )
    gtext = gtext.replace(
        'if e["x"] == x and e["phase"] in (None, y % 4) and e.get("row") in (None, y) and e["chain"] == chain:',
        'if e["x"] == x and e["phase"] in (None, y % 4) and e.get("row") in (None, y) and e["chain"] == chain and all(0 <= absbit(x, y, _b[0], _b[1])[2] < 8 for _b in e["bits"]):',
        1,
    )
    gen.write_text(gtext, encoding="utf-8")
    return image


LEDS = frozenset("A15 A13 B13 A11 D1 F3 B1 L3".split())
SWITCHES = frozenset("J15 E1 M1 T8 B9 M15".split())
GPIO = frozenset("C11 B11 A12 B12".split())
GPIO_IN = frozenset("D11 D12 E10 E11".split())
ALL_INPUTS = SWITCHES | GPIO_IN
ALL_OUTPUTS = LEDS | GPIO
BUNDLES = {
    "out31": "io_paths_out31.json",
    "all": "io_paths_all.json",
    "all_lab32": "io_paths_all_lab32.json",
    "all_gpio": "all_gpio.json",
    "gpio32": "gpio32.json",
    "gpio32n": "gpio32n.json",
    "gpioin": "gpioin.json",
    "gpioin2": "gpioin2.json",
    "gpioin_D12": "gpioin_D12.json",
    "gpioin_E10": "gpioin_E10.json",
    "gpioin_E11": "gpioin_E11.json",
}
for _t in ("d11", "d12", "e10", "e11"):
    BUNDLES[f"{_t}_a15"] = f"{_t}_a15.json"
    BUNDLES[f"{_t}_out31"] = f"{_t}_out31.json"
    BUNDLES[f"{_t}_gpio32n"] = f"{_t}_gpio32n.json"
    BUNDLES[f"all_{_t}"] = f"all_{_t}.json"
    BUNDLES[f"all_gpio_{_t}"] = f"all_gpio_{_t}.json"
OFFSETS = (0, 2, 8, 10, 16, 18, 24, 26, 38, 40, 46, 48, 54, 56, 62, 64)
IDENT = r"[a-zA-Z_][a-zA-Z0-9_]*"


def validate_pins(path):
    pins = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        parts = line.split()
        check(len(parts) == 2 and parts[0] not in pins and
              re.fullmatch(IDENT + r"(?:\[\d+\])?", parts[0]),
              "expected one port and pin per line, no duplicates")
        pad = parts[1].upper().removeprefix("PIN_")
        check(pad not in pins.values(), f"duplicate pad {pad}")
        pins[parts[0]] = pad
    pads = set(pins.values())
    check("R8" in pads and "A15" in pads and pads <= ALL_OUTPUTS | ALL_INPUTS | {"R8"},
          "use the DE0-Nano clock on R8, LED0 on A15 and measured pin groups")
    data, outs = pads & ALL_INPUTS, pads & ALL_OUTPUTS
    # Each hardware bundle enables every one of its outputs as a unit.
    # Do not drive any unconstrained pad, even if another choice would fit.
    gin_used = data & GPIO_IN
    sw_used = data & SWITCHES
    if gin_used:
        check(len(gin_used) == 1, "GPIO input bundles support one measured GPIO input at a time")
        gin = next(iter(gin_used))
        tag = gin.lower()
        if sw_used:
            if outs == LEDS:
                bundle = f"all_{tag}"
            elif outs == LEDS | GPIO:
                bundle = f"all_gpio_{tag}"
            else:
                check(False, f"keys/switches + {gin} require all eight LEDs (optionally with all four GPIOs)")
        else:
            gin_groups = {
                frozenset({"A15"}): f"{tag}_a15",
                LEDS: f"{tag}_out31",
                GPIO | {"A15"}: f"{tag}_gpio32n",
                LEDS | GPIO: "gpioin" if gin == "D11" else f"gpioin_{gin}",
            }
            if gin == "D11":
                gin_groups[LEDS | {"C11"}] = "gpioin2"
            check(frozenset(outs) in gin_groups, f"incomplete {gin} group")
            bundle = gin_groups[frozenset(outs)]
    elif sw_used:
        if outs == LEDS:
            bundle = "all"
        elif outs == LEDS | GPIO:
            bundle = "all_gpio"
        else:
            check(False, "keys and switches require all eight LEDs (optionally with all four GPIOs)")
    else:
        groups = {frozenset({"A15"}): "out31", LEDS: "out31",
                  LEDS | GPIO: "gpio32", GPIO | {"A15"}: "gpio32n"}
        check(frozenset(outs) in groups, "select a complete DE0-Nano output group")
        bundle = groups[frozenset(outs)]
    return pins, bundle


def bind_ports(net, pins):
    """Translate HDL declarations into zero-based scalar nets without losing vector indices."""
    ports = {}
    in_bits = set()
    for name, p in net["ports"].items():
        check(p["direction"] in ("input", "output"), "bidirectional ports unsupported")
        width = len(p["bits"])
        for n, bit in enumerate(p["bits"]):
            i = p.get("offset", 0) + (width - n - 1 if p.get("upto") else n)
            key = name if width == 1 and not i else f"{name}[{i}]"
            check(key in pins, f"missing assignment for {key}")
            pad = pins[key]
            check((p["direction"] == "output") == (pad in ALL_OUTPUTS), f"wrong direction at {pad}")
            if p["direction"] == "input":
                check(isinstance(bit, int) and bit not in in_bits, f"constant or aliased input pad {pad}")
                in_bits.add(bit)
            else:
                check(isinstance(bit, int) or bit in ("0", "1"), f"unknown constant at output pad {pad}")
            ports[pad] = bit
    check(set(ports) == set(pins.values()), "unknown port in pin assignments")
    return ports


def ff_init(net):
    bits = set()
    for wire in net["netnames"].values():
        init = wire["attributes"].get("init", "")
        bits.update(b for b, v in zip(wire["bits"], reversed(init)) if v == "1")
    return bits


def analyze_logic(net, ports):
    """Validate mapped primitives and classify registered/combinational outputs and absorbed/combinational inputs."""
    readers = {}
    ff_drivers = {}
    lut_drivers = {}
    alu_drivers = {}
    ff_d_bits = set()
    init = ff_init(net)
    for name, cell in net["cells"].items():
        kind, conn = cell["type"], cell["connections"]
        if kind == "$_DFF_P_":
            check(conn["C"] == [ports["R8"]], "positive-edge R8 registers required")
            ff_drivers[conn["Q"][0]] = name
            ff_d_bits.add(conn["D"][0])
            inputs = [conn["D"][0]]
        else:
            check(kind in ("$lut", "ALUKEEP"), f"unsupported mapped primitive {kind}")
            if kind == "$lut":
                lut_drivers[conn["Y"][0]] = name
            else:
                for ybit in conn["Y"]:
                    alu_drivers[ybit] = name
            inputs = conn["A"] + conn.get("B", []) + conn.get("CI", []) + conn.get("BI", [])
        for bit in inputs:
            check(bit != ports["R8"], "clock input cannot be used as data")
            readers.setdefault(bit, []).append(name)

    data_in_bits = {ports[p] for p in ports if p in ALL_INPUTS}
    driven_bits = set(ff_drivers) | set(lut_drivers) | set(alu_drivers) | data_in_bits

    out_info = {}
    claimed_ffs = set()
    claimed_luts = set()
    # Deterministic order (A15 first, then sorted) so shared-register absorption is reproducible.
    out_pads = sorted((p for p in ports if p in ALL_OUTPUTS), key=lambda p: (p != "A15", p))
    for pad in out_pads:
        bit = ports[pad]
        check(bit != ports["R8"], "clock input cannot drive an output directly")
        if bit in ("0", "1"):
            out_info[pad] = dict(mode="comb", ff=None, lut=f"io_{pad}_out_lut", absorb_lut=None,
                                 src_bit=bit, explicit_inv=False, pad_inv=False, inv_cell=None)
            continue
        check(bit in driven_bits, f"undriven output net at {pad}")
        if bit in ff_drivers and ff_drivers[bit] not in claimed_ffs and (bit not in init or pad in LEDS):
            ff_name = ff_drivers[bit]
            claimed_ffs.add(ff_name)
            out_info[pad] = dict(mode="reg", ff=ff_name, lut=None, absorb_lut=None, src_bit=bit,
                                 explicit_inv=False, pad_inv=bit in init, inv_cell=None)
            continue
        if pad in LEDS and bit in lut_drivers:
            lname = lut_drivers[bit]
            cell = net["cells"][lname]
            w = int(cell["parameters"]["WIDTH"], 2)
            lut = cell["parameters"]["LUT"]
            src = cell["connections"]["A"][0] if w == 1 else None
            if w == 1 and lut == "01" and src in ff_drivers and ff_drivers[src] not in claimed_ffs:
                ff_name = ff_drivers[src]
                claimed_ffs.add(ff_name)
                out_info[pad] = dict(mode="reg", ff=ff_name, lut=None, absorb_lut=None, src_bit=src,
                                     explicit_inv=True, pad_inv=(src in init) ^ True, inv_cell=lname)
                continue
        # Zero-latency combinational output: absorb an unshared single-fanout LUT directly
        # when it does not drive any FF D-input, else place a 0-cycle comb buffer at the slot.
        if bit in lut_drivers and lut_drivers[bit] not in claimed_luts and not readers.get(bit) and bit not in ff_d_bits:
            lname = lut_drivers[bit]
            claimed_luts.add(lname)
            out_info[pad] = dict(mode="comb", ff=None, lut=lname, absorb_lut=lname, src_bit=bit,
                                 explicit_inv=False, pad_inv=False, inv_cell=None)
        else:
            out_info[pad] = dict(mode="comb", ff=None, lut=f"io_{pad}_out_lut", absorb_lut=None, src_bit=bit,
                                 explicit_inv=False, pad_inv=False, inv_cell=None)

    in_info = {}
    out_src_bits = {info["src_bit"] for info in out_info.values() if isinstance(info["src_bit"], int)}
    out_direct_bits = {ports[p] for p in out_pads if isinstance(ports[p], int)}
    for pad, bit in ports.items():
        if pad not in ALL_INPUTS:
            continue
        uses = readers.get(bit, [])
        if not uses and bit not in out_direct_bits:
            in_info[pad] = dict(mode="unused", ff=None)
            continue
        if len(uses) == 1 and bit not in out_direct_bits and net["cells"][uses[0]]["type"] == "$_DFF_P_":
            ff_name = uses[0]
            q = net["cells"][ff_name]["connections"]["Q"][0]
            if q not in init and q not in ports.values() and q not in out_src_bits:
                in_info[pad] = dict(mode="absorb", ff=ff_name)
                continue
        in_info[pad] = dict(mode="comb", ff=None)
    return out_info, in_info, readers


def check_logic(net, ports):
    return analyze_logic(net, ports)[:2]


def validate_route(net, ports, route, group, allowed_labs=None, io_info=None):
    outputs = set(ports) & ALL_OUTPUTS
    if io_info is None:
        out_info, in_info = check_logic(net, ports)
    else:
        out_info, in_info = io_info
    inputs = {p for p in (set(ports) & ALL_INPUTS) if in_info[p]["mode"] != "unused"}
    if allowed_labs is None:
        allowed_labs = {(38, 30), (38, 31), (38, 32)}
    else:
        allowed_labs = set(allowed_labs)
    reg_outs = {p for p in outputs if out_info[p]["mode"] == "reg"}
    comb_outs = {p for p in outputs if out_info[p]["mode"] == "comb"}
    route_comb = route.get("comb_outputs", {})
    check(set(route["absorbed"]) == reg_outs and set(route_comb) == comb_outs and
          not (reg_outs & comb_outs) and set(route["outputs"]) == outputs and set(route["inputs"]) == inputs,
          "unexpected I/O delay or pin")
    check(set(route["inverted_pins"]) == {p for p in outputs if out_info[p]["pad_inv"]},
          "output polarity mismatch")
    loc = {int(i): tuple(site) for i, site in route["placement"].items()}
    check(0 < len(loc) == len(route["les"]) == len(set(loc.values())) <= 16 * len(allowed_labs) and
          all((x, y) in allowed_labs and n in range(0, 32, 2) for x, y, n in loc.values()),
          "invalid placement outside selected LAB set")
    regs = {e["ff"]: loc[e["id"]] for e in route["les"] if e["ff"]}
    check(set(regs) == {k for k, v in net["cells"].items() if v["type"] == "$_DFF_P_"},
          "inserted or lost register")
    by_slot = {site: e for e in route["les"] for site in (loc[e["id"]],)}
    for pad in outputs:
        site = [38, 31, 2] if pad == "A15" else group["outputs"][pad]
        if out_info[pad]["mode"] == "reg":
            ff = route["absorbed"][pad]
            check(ff == out_info[pad]["ff"] and regs[ff] == tuple(site) and
                  net["cells"][ff]["connections"]["Q"] == [out_info[pad]["src_bit"]],
                  f"output placement mismatch at {pad}")
        else:
            le = by_slot.get(tuple(site))
            check(le is not None and le["ff"] is None and le["lut"] == out_info[pad]["lut"] and
                  route_comb[pad] == out_info[pad]["lut"],
                  f"combinational output placement mismatch at {pad}")
    for pad in inputs:
        slot = tuple(group["inputs"][pad])
        if in_info[pad]["mode"] == "absorb":
            ff = in_info[pad]["ff"]
            check(regs.get(ff) == slot, f"input placement mismatch at {pad}")
        else:
            le = by_slot.get(slot)
            check(le is not None and le["ff"] is None and le["lut"] == f"io_{pad}_lut",
                  f"combinational input buffer mismatch at {pad}")
    return loc


def read(root, path):
    return json.loads((root / path).read_bytes())


def verify_image(root, base, image, route, group, loc):
    from rlabel import relbyte
    grid = read(root, "fuzz/lab_grid.json")
    check(not image.check(), "container validation failed")
    bits = read(root, "work/prov.json")
    check(sum(src == "LUT" for _, src in bits.values()) == 16 * len(loc), "missing LUT bits")
    for key, (value, _) in bits.items():
        base.set_bit(*map(int, key.split(",")), value)

    # Replay the emitter's second pass independently. The bundle can contain
    # clock bits or a second driver on a live wire. Those bits stay untouched.
    extra, overrides = {}, {}
    li = read(root, "fuzz/li_joint.json")
    # Unused-line defaults exclude measured input routes. Overlay only
    # the lines explicitly reserved by the selected input group.
    for pin, desc in group["routes"].items():
        x, y, _ = group["inputs"][pin]
        for pair, rule in li.items():
            if set(rule["lines"]).intersection(desc["lines"]):
                df, db = map(int, pair.split(","))
                coord = (grid["col"][str(x)] + df, *relbyte(*grid["row"][str(y)], db))
                overrides[coord] = "LI"
    used_non_a15 = [p for p in route["inputs"] + route["outputs"] if p != "A15"]
    if used_non_a15:
        trees = ("clock_tree2", "clock_tree3", "clock_tree_pnr")
        clocks = {tuple(e[:4]) for tree in trees for rows in read(root, f"fuzz/{tree}.json").values()
                  for e in rows if e[0] == "cram"}
        off = root / "work/lr_wireoff.json"
        excluded = set(map(tuple, read(root, off))) if off.exists() else set()
        for row in group["bits"]:
            kind, *pos, val = row
            if tuple(row[:4]) in clocks or (val and tuple(pos) in excluded):
                continue
            key = tuple(row[:-1])
            check(extra.setdefault(key, val) == val, "conflicting pin table")
            if kind == "cram":
                base.set_bit(*pos, val)
            else:
                check(kind == "pbit", "unsupported peripheral field")
                index, k = pos
                base.set_periph(index, (base.periph()[index] & ~(1 << k)) | (val << k))
    inv_table = read(root, "fuzz/io_out_invert.json")
    for pin in route["inverted_pins"]:
        _, f, b, k, val = inv_table[pin]
        base.set_bit(f, b, k, val)
    for chain in route["chains"]:
        for prev, i in zip(chain, chain[1:]):
            x, y, n = loc[i]
            check(loc[prev] == (x, y + (n == 0), (n - 2) % 32), "noncontiguous carry placement")
            db = OFFSETS[n // 2] + (n % 4 == 0)
            pos = (grid["col"][str(x)] - 1, *relbyte(*grid["row"][str(y)], db))
            overrides[pos] = "LEUSED"
            base.set_bit(*pos, 0)
    base.fix_crcs()
    check(base.d == image.d and digest(image.d) != BOARD, "unexplained configuration changes or empty output")
    for key, (value, src) in bits.items():
        pos = tuple(map(int, key.split(",")))
        if image.get_bit(*pos) != value:
            check(overrides.get(pos) == src, f"conflicting {src} bit at {key}")

    masks = {}
    for i, (x, y, n) in loc.items():
        # The sixteen positions have alternating lane order. Read these from
        # the emitted RBF, independently of the router's generated HDL.
        mask = 0
        for k in range(16):
            df = 7 - k // 2
            db = OFFSETS[n // 2] + ((k ^ (k >> 1) ^ (n >> 1)) & 1)
            mask |= image.get_bit(grid["col"][str(x)] + df, *relbyte(*grid["row"][str(y)], db)) << k
        masks[i] = mask
    pad_inv = {}
    for pin in route["outputs"]:
        if pin in inv_table:
            _, f, b, k, val = inv_table[pin]
            pad_inv[pin] = int(image.get_bit(f, b, k) == val)
        else:
            pad_inv[pin] = 0
    # Independently read back LEUSED, both frame-+8 C2BUF bits, and FFUSED=0 for every comb output slot.
    ff_db = read(root, "fuzz/ff_db.json")["le"]
    for pin in route.get("comb_outputs", {}):
        x, y, n = [38, 31, 2] if pin == "A15" else group["outputs"][pin]
        leused_db = OFFSETS[n // 2] + (1 if (n // 2) % 2 == 0 else 0)
        check(image.get_bit(grid["col"][str(x)] - 1, *relbyte(*grid["row"][str(y)], leused_db)) == 1,
              f"missing LEUSED bit for combinational output {pin}")
        for off in (0, 1):
            check(image.get_bit(grid["col"][str(x)] + 8, *relbyte(*grid["row"][str(y)], OFFSETS[n // 2] + off)) == 1,
                  f"missing C2BUF bit for combinational output {pin}")
        for df, db, dl in ff_db[f"N{n}"]["ff_used"]:
            if df == 11:
                b, ln = relbyte(*grid["row"][str(y)], db)
                check(image.get_bit(grid["col"][str(x)] + 11, b, ln + dl) == 0,
                      f"unexpected FFUSED bit on combinational output {pin}")
    return masks, pad_inv, len(bits), len(extra)


def proof(net, ports, route, group, loc, masks, pips, clklines=None, pad_inv=None):
    """Prove equality of all D nets and output pads for every current state and input."""
    clklines = clklines or {}
    pad_inv = pad_inv or {}

    def signal(bit):
        if isinstance(bit, int):
            return f"n{bit}"
        check(bit in ("0", "1"), "unknown literal in mapped circuit")
        return "1'b" + bit

    def concat(items):
        return "{" + ",".join(reversed(items)) + "}"

    def vector(bits, width, signed):
        pad = bits[-1] if signed else "0"
        return concat([signal(b) for b in (bits + [pad] * width)[:width]])

    inputs = [signal(v) for k, v in ports.items() if k in ALL_INPUTS]
    reference, impl, differences, state = [], [], [], {}
    init = ff_init(net)
    ff_by_le = {e["id"]: e["ff"] for e in route["les"] if e["ff"]}
    le_by_ff = {ff: i for i, ff in ff_by_le.items()}
    for i, name in ff_by_le.items():
        c = net["cells"][name]["connections"]
        q = c["Q"][0]
        inputs.append(signal(q))
        state[i] = ("~" if q in init else "") + signal(q)
        differences.append(f"({signal(c['D'][0])} ^ z{i} ^ 1'b{int(q in init)})")
    for j, c in enumerate(net["cells"].values()):
        p, wires = c["parameters"], c["connections"]
        if c["type"] == "$lut":
            lut = p["LUT"]
            check(set(lut) <= {"0", "1"}, "undefined LUT")
            a = concat([signal(b) for b in wires["A"]])
            reference.append(f"wire {signal(wires['Y'][0])} = {len(lut)}'b{lut} >> {a};")
        elif c["type"] == "ALUKEEP":
            size = len(wires["Y"])
            a, b = (vector(wires[k], size, int(p[k + "_SIGNED"], 2)) for k in "AB")
            ci, bi = (signal(wires[k][0]) for k in ("CI", "BI"))
            reference.append(f"wire [{size-1}:0] sum{j} = {a} + ({bi} ? ~{b} : {b}) + {ci};")
            for k, bit in enumerate(wires["Y"]):
                reference.append(f"wire {signal(bit)} = sum{j}[{k}];")

    at = {v: i for i, v in loc.items()}
    back = {}
    for src, dst in pips:
        check(back.setdefault(dst, src) == src, f"multiple sources on {dst}")
    assigned = {}
    for pad in route["inputs"]:
        i = at[tuple(group["inputs"][pad])]
        assigned[i, group["routes"][pad]["port"]] = signal(ports[pad])
    arith = {i: prev for chain in route["chains"] for prev, i in zip([None] + chain, chain)}
    for i, (x, y, n) in loc.items():
        cell = f"LCCOMB_X{x}_Y{y}_N{n}"
        if i in state:
            ff = f"FF_X{x}_Y{y}_N{n+1}"
            line = clklines.get((x, y), 5)
            check(back.get(ff + ".d") == cell and
                  back.get(ff + ".clk") == f"BLK_CLK_BUF_X{x}_Y{y}_N0_I{line}", "incorrect register route")
        sources = []
        for port in ("dataa", "datab", "datac", "datad"):
            node = cell + "." + port
            if node not in back:
                sources.append(assigned.get((i, port), "1'b0"))
                continue
            check((i, port) not in assigned, "multiple pin sources")
            visited = set()
            while node in back:
                check(node not in visited, "routing loop")
                visited.add(node)
                node = back[node]
            m = re.fullmatch(r"(FF|LCCOMB)_X(\d+)_Y(\d+)_N(\d+)", node)
            check(m, f"missing route driver on {node}")
            reg = m[1] == "FF"
            src = at[int(m[2]), int(m[3]), int(m[4]) - reg]
            sources.append(state[src] if reg else f"z{src}")
        if i in arith:
            sources[2] = f"co{arith[i]}" if arith[i] is not None else "1'b1"
            sources[3] = "1'b1"
            impl.append(f"wire co{i} = 8'h{masks[i] & 255:02x} >> {concat(sources[:3])};")
        impl.append(f"wire z{i} = 16'h{masks[i]:04x} >> {concat(sources)};")
    for pad in route["outputs"]:
        inv = int(pad_inv.get(pad, 0))
        if pad in route["absorbed"]:
            ff_le = le_by_ff[route["absorbed"][pad]]
            differences.append(f"({signal(ports[pad])} ^ ({state[ff_le]}) ^ 1'b{inv})")
        else:
            site = tuple([38, 31, 2] if pad == "A15" else group["outputs"][pad])
            comb_le = at[site]
            differences.append(f"({signal(ports[pad])} ^ z{comb_le} ^ 1'b{inv})")
    in_decl = ("input " + ", ".join(inputs) + ", ") if inputs else ""
    return "\n".join([f"module miter({in_decl}output bad);",
                      *reference, *impl, "assign bad = " + " | ".join(differences) + ";", "endmodule", ""])


def load_clk_map(root, tree_name):
    clk_path = root / "fuzz" / tree_name.replace(".json", ".clk.json")
    if not clk_path.is_file():
        return {}
    raw = json.loads(clk_path.read_bytes())
    return {tuple(map(int, k.split(","))): int(v) for k, v in raw.items()}


def discover_candidates(root, required_labs, floor, reserved):
    """Build ordered (labs, tree_name, clklines, horiz, proven_tree) candidates from board-proven trees."""
    required = set(required_labs)
    need = floor + reserved
    cands = []
    seen = set()

    # Tier 1: Original 1..3 LAB column-38 vertical-only search (exact backwards-compatible fast path).
    for rows, tree in (
        ((31,), "clock_tree_pnr.json"),
        ((31, 32), "clock_tree2.json"),
        ((30, 31), "clock_tree3.json"),
        ((30, 31, 32), "clock_tree_pnr.json"),
    ):
        labs = [(38, r) for r in rows]
        key = frozenset(labs)
        if required.issubset(key) and 16 * len(labs) >= need:
            cands.append((labs, tree, {}, False, True))
            seen.add(key)

    # Tier 2: Board-proven multi-column clock trees from fuzz/proven_trees.json (up to 7 LABs / 112 LEs).
    # Prefer trees with routing slack (>= 8 free slots) before tight fits.
    proven = read(root, "fuzz/proven_trees.json")
    proven_cands = []
    for entry in proven:
        labs = [tuple(p) for p in entry["labs"]]
        key = frozenset(labs)
        if key in seen or not required.issubset(key) or 16 * len(labs) < need:
            continue
        if not all(x in PROVEN_COLS and y in PROVEN_ROWS for x, y in labs):
            continue
        tree = entry["tree"]
        if not (root / "fuzz" / tree).is_file():
            continue
        slack = 16 * len(labs) - need
        proven_cands.append((slack < 8, len(labs), len({x for x, _ in labs}), tree, labs))
        seen.add(key)
    for _, _, _, tree, labs in sorted(proven_cands):
        cands.append((labs, tree, load_clk_map(root, tree), True, True))
    # Tier 3: Measured 8..14 LAB clock trees in PROVEN_COLS x PROVEN_ROWS (rows 23..33,
    # outside JTAG rows 18..21) with cached .clk.json files, up to 224 LEs physical capacity.
    # Prefer pure column-38 vertical trees (zero adjacent-column overlap), then compact
    # multi-column trees with routing slack (>= 8 free slots). Keep at most 2 trees per
    # (LAB count, multi-column flag) so unroutable designs fail promptly.
    tier3 = []
    for path in sorted((root / "fuzz").glob("clock_tree_L*.json")):
        tree = path.name
        if tree.endswith(".clk.json"):
            continue
        if not (root / "fuzz" / tree.replace(".json", ".clk.json")).is_file():
            continue
        try:
            labs = [tuple(map(int, tok.split("x"))) for tok in tree[len("clock_tree_L"):-5].split("_")]
        except ValueError:
            continue
        key = frozenset(labs)
        if len(labs) <= 7 or key in seen or not required.issubset(key) or 16 * len(labs) < need:
            continue
        if not all(x in PROVEN_COLS and y in PROVEN_ROWS for x, y in labs):
            continue
        slack = 16 * len(labs) - need
        ncols = len({x for x, _ in labs})
        tier3.append((ncols > 1, slack < 8, len(labs), ncols, tree, labs))
        seen.add(key)
    bucket_count = {}
    for multi, _, nlabs, _, tree, labs in sorted(tier3):
        bucket = (nlabs, multi)
        if bucket_count.get(bucket, 0) >= 2:
            continue
        bucket_count[bucket] = bucket_count.get(bucket, 0) + 1
        cands.append((labs, tree, load_clk_map(root, tree), multi, False))
    return cands


def build(args):
    parts = load_parts()
    device = args.device.upper()
    check(device in parts and re.fullmatch(IDENT, args.top),
          f"expected one of {', '.join(sorted(parts))} and simple module name")
    check(all(p.suffix.lower() in (".v", ".sv") for p in args.source), "Verilog or SystemVerilog required")
    pins, bundle = validate_pins(args.pins)
    yosys = shutil.which(args.yosys)
    check(yosys, "Yosys not found")
    yosys = str(Path(yosys).resolve())
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    base_env = {k: v for k, v in os.environ.items() if k.upper() in
                {"SYSTEMROOT", "PATH", "PATHEXT", "HOME", "TEMP", "TMP", "USERPROFILE", "WINDIR", "COMSPEC"}}
    base_env.update(PYTHONUTF8="1", PYTHONHASHSEED="0", PNR_VALIDATED_ONLY="1", PROV_DUMP="work/prov.json",
                    PNR_ATTEMPTS="5", PNR_ITERS="7000", PNR_PROVEN_ONLY="1", PNR_SOLVE_BUDGET="2000")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # Yosys on Windows picks predictable temporary names. Builds that share TEMP can mix their logic.
        base_env.update(TEMP=tmp, TMP=tmp)
        unpack(args.toolchain / "kit.tgz", root)
        base = prepare(root)
        sources = []
        for j, path in enumerate(args.source):
            name = f"src{j}" + path.suffix.lower()
            shutil.copyfile(path, root / name)
            sources.append("read_verilog " + ("-sv " if name.endswith(".sv") else "") + name)
        sources = open_tristate.resolve(yosys, root, sources, args.top, outputs=False)
        if args.top != "top":
            sources += ["hierarchy -check -top " + args.top, f"rename {args.top} top"]

        def run(stage, params, env=base_env, timeout=60):
            proc = subprocess.run(params, cwd=root, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=timeout)
            (out / (stage + ".log")).write_bytes(proc.stdout)
            check(proc.returncode == 0, f"{stage} failed: " + proc.stdout[-700:].decode(errors="replace"))
            return proc.stdout

        work = root / "work"
        (work / "pnr").mkdir()

        def map_design(carry):
            if carry:
                steps = ["read_verilog -lib tools/pnr/alukeep.v", *sources,
                         "synth -flatten -top top -run begin:fine", "chtype -set ALUKEEP t:$alu", "synth -run fine:"]
            else:
                steps = [*sources, "synth -flatten -top top"]
            steps += ["dfflegalize -cell $_DFF_P_ 01", "abc -lut 4", "opt_clean -purge",
                      "check -assert", "write_json work/mapped.json"]
            run("carry" if carry else "synth", [yosys, "-p", "; ".join(steps)])
            net = read(work, "mapped.json")["modules"]["top"]
            ports = bind_ports(net, pins)
            out_info, in_info, readers = analyze_logic(net, ports)
            # Prepare router netlist: point explicitly inverted LED outputs at their
            # source register and drop any inverter LUT that has no other readers.
            pnr_net = json.loads(json.dumps(net))
            for pad, info in out_info.items():
                if info["explicit_inv"] and not readers.get(ports[pad]):
                    pnr_net["cells"].pop(info["inv_cell"], None)
            pnr_ports = {}
            for p, bit in ports.items():
                if p == "R8":
                    pnr_ports["clk"] = dict(direction="input", bits=[bit])
                elif p in ALL_OUTPUTS:
                    pnr_ports[p] = dict(direction="output", bits=[out_info[p]["src_bit"]])
                elif in_info[p]["mode"] != "unused":
                    pnr_ports[p] = dict(direction="input", bits=[bit])
            pnr_net["ports"] = pnr_ports
            (work / "pnr/lr.json").write_text(json.dumps({"modules": {"top": pnr_net}}), encoding="utf-8")
            (work / "pads").write_text("".join(
                f"{'clk' if p == 'R8' else p} {p}\n" for p in ports
                if p == "R8" or p in ALL_OUTPUTS or in_info[p]["mode"] != "unused"), encoding="utf-8")
            io_meta = dict(
                inv_leds=sorted(p for p, info in out_info.items() if info["explicit_inv"]),
                absorb_in=sorted(p for p, info in in_info.items() if info["mode"] == "absorb"),
                comb_out=sorted(p for p, info in out_info.items() if info["mode"] == "comb"),
                comb_absorb={p: info["absorb_lut"] for p, info in out_info.items() if info["absorb_lut"]},
            )
            (work / "io_meta.json").write_text(json.dumps(io_meta), encoding="utf-8")
            return net, ports, (out_info, in_info)

        net, ports, io_info = map_design(False)
        regs = sum(c["type"] == "$_DFF_P_" for c in net["cells"].values())
        check(regs <= MAX_REGS, f"requires at most {MAX_REGS} registers")

        bundle_choices = [bundle] + (["all_lab32"] if bundle == "all" else [])
        chosen = {}

        def required_labs_for(bname, grp):
            req = {(38, 31)}
            for p in ports:
                if p in grp["inputs"]:
                    req.add(tuple(grp["inputs"][p][:2]))
                elif p in grp["outputs"]:
                    req.add(tuple(grp["outputs"][p][:2]))
            return req

        def place(cur_net, cur_io):
            out_info, in_info = cur_io
            cells = list(cur_net["cells"].values())
            drop_invs = sum(1 for info in out_info.values() if info["explicit_inv"])
            comb_in_bufs = sum(1 for info in in_info.values() if info["mode"] == "comb")
            comb_out_bufs = sum(1 for info in out_info.values() if info["mode"] == "comb" and not info["absorb_lut"])
            comb_out_absorb = sum(1 for info in out_info.values() if info["absorb_lut"])
            lut_count = (sum(len(c["connections"]["Y"]) for c in cells if c["type"] != "$_DFF_P_")
                         - drop_invs + comb_in_bufs + comb_out_bufs)
            floor = max(lut_count, regs + comb_in_bufs + comb_out_bufs + comb_out_absorb)
            used_non_a15 = any(p not in ("R8", "A15") for p in ports)

            all_cands = []
            for bidx, bname in enumerate(bundle_choices):
                grp = read(root, "fuzz/" + BUNDLES[bname])
                req = required_labs_for(bname, grp)
                if used_non_a15:
                    all_slots = {tuple(v) for v in grp["inputs"].values()} | {tuple(v) for v in grp["outputs"].values()}
                    used_slots = {tuple(grp["inputs"][p]) for p in ports if p in grp["inputs"] and in_info[p]["mode"] != "unused"} | \
                                 {tuple(grp["outputs"][p]) for p in ports if p in grp["outputs"]}
                    reserved = len(all_slots - used_slots)
                else:
                    reserved = 0
                for idx, cand in enumerate(discover_candidates(root, req, floor, reserved)):
                    labs, tree_name, clklines, horiz, proven_tree = cand
                    tier = 0 if (not horiz and proven_tree) else (1 if proven_tree else 2)
                    all_cands.append((tier, bidx, idx, bname, grp, reserved, cand))
            all_cands.sort(key=lambda t: (t[0], t[1], t[2]))

            for _, _, idx, bname, grp, reserved, (labs, tree_name, clklines, horiz, proven_tree) in all_cands:
                    lab_arg = ":".join(f"{x},{y}" for x, y in labs)
                    label = ("pnr-" + "-".join(str(y) for _, y in labs) if (not horiz and proven_tree)
                             else f"pnr-{bname}-{len(labs)}L-{idx}")
                    penv = dict(base_env)
                    if not horiz and proven_tree:
                        penv["PNR_ROWS_ONLY"] = "1"
                        penv["PNR_ITERS"] = "40000" if len(labs) == 1 else "7000"
                        penv["PNR_FEEDTHRU"] = str(min(4, 16 * len(labs) - floor - reserved)) if len(labs) > 1 else "0"
                        tmo = 20
                    elif len(labs) > 7:
                        if horiz:
                            penv["PNR_HORIZ"] = "1"
                        penv["PNR_CHAIN_SHUFFLE"] = "1"
                        penv["PNR_ITERS"] = "2000"
                        penv["PNR_ATTEMPTS"] = "2"
                        penv["PNR_T0"] = "60"
                        penv["PNR_FEEDTHRU"] = str(min(16, max(0, 16 * len(labs) - floor - reserved)))
                        penv["TREE"] = tree_name
                        clk_str = ";".join(f"{x},{y}:{ln}" for (x, y), ln in sorted(clklines.items()) if ln != 5)
                        if clk_str:
                            penv["PNR_CLKLINE"] = clk_str
                        tmo = 35
                    else:
                        penv["PNR_HORIZ"] = "1"
                        penv["PNR_CHAIN_SHUFFLE"] = "1"
                        penv["PNR_ITERS"] = "7000" if len(labs) >= 6 else "5000"
                        penv["PNR_ATTEMPTS"] = "4" if len(labs) >= 6 else "3"
                        penv["PNR_FEEDTHRU"] = str(min(8, max(0, 16 * len(labs) - floor - reserved)))
                        penv["TREE"] = tree_name
                        clk_str = ";".join(f"{x},{y}:{ln}" for (x, y), ln in sorted(clklines.items()) if ln != 5)
                        if clk_str:
                            penv["PNR_CLKLINE"] = clk_str
                        tmo = 35 if len(labs) >= 6 else 25
                    try:
                        log = run(label, [sys.executable, "-B", "tools/pnr/pnr.py", "design.v", "lr",
                                          "--labs", lab_arg, "--pins", "work/pads", "--bundle", bname],
                                  env=penv, timeout=tmo)
                    except subprocess.TimeoutExpired:
                        (out / (label + ".log")).write_text("Placement time limit reached\n", encoding="utf-8")
                        continue
                    except ValueError as err:
                        if "$alu" in str(err):
                            return False
                        continue
                    emit_env = dict(penv)
                    if not horiz and proven_tree:
                        emit_env.pop("TREE", None)
                    try:
                        elog = run("emit", [sys.executable, "-B", "tools/pnr/emit.py", "lr"], env=emit_env)
                    except ValueError:
                        continue
                    if b"conflicts 0; container OK" not in elog:
                        continue
                    (out / "pnr.log").write_bytes(log)
                    chosen.clear()
                    chosen.update(bundle=bname, group=grp, labs=labs, tree=tree_name,
                                  clklines=clklines, horiz=horiz, proven_tree=proven_tree, env=emit_env)
                    return True
            return False

        original = len(net["cells"]) - regs
        carry = False
        if original >= 16:
            try:
                alt, alt_ports, alt_io = map_design(True)
                if any(c["type"] == "ALUKEEP" for c in alt["cells"].values()) and place(alt, alt_io):
                    net, ports, io_info, carry = alt, alt_ports, alt_io, True
            except ValueError:
                pass
            if not carry:
                net, ports, io_info = map_design(False)
        check(carry or place(net, io_info),
              "could not place and route with zero emission conflicts in board-proven LAB regions. See pnr logs")
        group = chosen["group"]
        route = read(work, "lr/pnr.json")
        loc = validate_route(net, ports, route, group, allowed_labs=chosen["labs"], io_info=io_info)
        image = type(base).load(work / "lr_open.rbf")
        masks, pad_inv, bits, extra = verify_image(root, base, image, route, group, loc)
        miter = proof(net, ports, route, group, loc, masks, read(work, "lr/pips.json"),
                      clklines=chosen["clklines"], pad_inv=pad_inv)
        (root / "miter.v").write_text(miter, encoding="utf-8")
        shutil.copy(root / "miter.v", out)
        log = run("proof", [yosys, "-p", "read_verilog miter.v; prep -top miter; check -assert; "
                            "sat -verify -prove bad 0 -show-inputs"])
        check(b"no model found: SUCCESS" in log, "incomplete one-step SAT check")
        for file in ("lr/pnr.json", "lr/pips.json", "prov.json", "mapped.json"):
            shutil.copy(work / file, out)
        used_sites = sorted({(x, y) for x, y, _ in loc.values()})
        summary = dict(
            device=device,
            baseline_device="EP4CE22F17C6",
            board="DE0-Nano",
            status="experimental-unverified",
            sha256=digest(image.d),
            revision=REV,
            bundle=chosen["bundle"],
            clock_tree=chosen["tree"],
            clock_tree_proven=chosen["proven_tree"],
            logic_elements=len(route["les"]),
            checked_bits=bits,
            pin_bits=extra,
            pins=pins,
            labs=sorted({y for _, y in used_sites}),
            lab_sites=[list(site) for site in used_sites],
            carry_chains=len(route["chains"]),
            comb_outputs=sorted(route.get("comb_outputs", {})),
            unused_inputs=sorted(p for p, info in io_info[1].items() if info["mode"] == "unused"),
            lut_only_count=original,
            register_step="SAT passed",
        )
        (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        image.save(out / "design.tmp")
        (out / "design.tmp").replace(out / "design.rbf")
        print(json.dumps(summary))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("device", "top", "out", "toolchain", "pins", "yosys"):
        p.add_argument("--" + key, required=True, type=Path if key in ("out", "toolchain", "pins") else str)
    p.add_argument("--source", action="append", required=True, type=Path)
    try:
        build(p.parse_args())
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as e:
        sys.exit(f"open-ep4: {e}")
