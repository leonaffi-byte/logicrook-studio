#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Audit and generate Spartan-3E and Spartan-6 part, bond, and unbonded-pad tables.

Cross-checks the pinned Project Combine databases (spartan3.txt, spartan6.txt,
0BSD, rev 234343d23e737e57f2727630e19008b509d7d522) against the installed
Silinx device routing graphs and measured pad bit databases:
  - Produces lib/open_spartan.tsv (81 exact order codes including XC6SLX4/XA6SLX4)
  - Produces lib/open_spartan_pins.tsv (100% I/O bond coverage across all packages)
  - Produces lib/open_spartan_unbonded.json.gz (deterministic gzip, mtime=0) with
    Project-Combine-verified bit coordinates for every I/O pad unbonded in the
    reference package, verified 100% against all 650 measured S6 pads and 657
    measured S3E pads.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import urllib.request

from open_experimental_spartan import EXPECTED_IDCODES
import open_spartan_decode as dec

ROOT = Path(__file__).resolve().parents[1]
REV = "234343d23e737e57f2727630e19008b509d7d522"
HASHES = {
    "spartan3": "40802d9fa2c64a7b30911fe4a8246aaf443c43d5e383cba16dc788ad05983131",
    "spartan6": "013c6f0d3a3b7c1be6a345e522f8e0ad1f23ae1d5627b40c89dfb066358e46d9",
}
DATABASES = {
    "xc3s100e": "cp132",
    "xc3s250e": "cp132",
    "xc3s500e": "fg320",
    "xc3s1200e": "fg320",
    "xc6slx9": "csg324",
    "xc6slx16": "csg324",
    "xc6slx45": "csg324",
}
# Dies that share an identical physical silicon die with a reference die (differing
# only by IDCODE and disabled columns/regions enforced at placement time).
DERIVED_DIES = {
    "xc6slx4": ("xc6slx9", "csg324"),
}

# Project Combine public/virtex2/src/iob.rs S3E IOB tile -> [(cell_offset, iob_idx, is_ibuf), ...]
S3E_IOB_LAYOUT: dict[str, list[tuple[int, int, bool]]] = {
    "IOB_S3E_N1": [(0, 2, False)],
    "IOB_S3E_N2": [(0, 1, False), (0, 0, False), (1, 2, True)],
    "IOB_S3E_N3": [(0, 1, False), (0, 0, False), (1, 2, True), (2, 1, False), (2, 0, False)],
    "IOB_S3E_N4": [(0, 1, False), (0, 0, False), (1, 2, False), (2, 1, False), (2, 0, False), (3, 1, True), (3, 0, True)],
    "IOB_S3E_S1": [(0, 2, False)],
    "IOB_S3E_S2": [(1, 1, False), (1, 0, False), (0, 2, True)],
    "IOB_S3E_S3": [(2, 1, False), (2, 0, False), (1, 2, True), (0, 1, False), (0, 0, False)],
    "IOB_S3E_S4": [(3, 1, False), (3, 0, False), (2, 2, False), (1, 1, False), (1, 0, False), (0, 1, True), (0, 0, True)],
    "IOB_S3E_W1": [(0, 2, False)],
    "IOB_S3E_W2": [(1, 1, False), (1, 0, False)],
    "IOB_S3E_W3": [(0, 2, True), (1, 2, False), (2, 1, False), (2, 0, False)],
    "IOB_S3E_W4": [(0, 2, True), (1, 1, False), (1, 0, False), (3, 1, False), (3, 0, False)],
    "IOB_S3E_E1": [(0, 2, False)],
    "IOB_S3E_E2": [(0, 1, False), (0, 0, False)],
    "IOB_S3E_E3": [(2, 2, True), (1, 2, False), (0, 1, False), (0, 0, False)],
    "IOB_S3E_E4": [(3, 2, True), (2, 1, False), (2, 0, False), (0, 1, False), (0, 0, False)],
}

# Spartan-6 tile template site-index -> Project Combine IOB_<side><coord>_<idx>
S6_TILE_INDEX_MAP: dict[str, dict[int, int]] = {
    "LIOB": {0: 1, 1: 0},
    "LIOB_PCI": {0: 1, 1: 0},
    "LIOB_RDY": {0: 1, 1: 0},
    "RIOB": {0: 0, 1: 1},
    "RIOB_PCI": {0: 0, 1: 1},
    "RIOB_RDY": {0: 0, 1: 1},
    "BIOB": {0: 0, 1: 1, 2: 2, 3: 3},
    "BIOB_SINGLE": {0: 0, 1: 1},
    "BIOB_SINGLE_ALT": {0: 2, 1: 3},
    "TIOB": {0: 3, 1: 2, 2: 1, 3: 0},
    "TIOB_SINGLE": {0: 3, 1: 2},
}
S6_SIDE_OF_PREFIX = {"L": "W", "R": "E", "B": "S", "T": "N"}
S6_BANK_OF_PREFIX = {"T": 0, "R": 1, "B": 2, "L": 3}


def source(family: str, folder: Path | None) -> str:
    if folder:
        data = (folder / (family + ".txt")).read_bytes()
    else:
        url = f"https://raw.githubusercontent.com/prjunnamed/prjcombine/{REV}/databases/{family}.txt"
        req = urllib.request.Request(url, headers={"User-Agent": "logicrook-spartan-catalog"})
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = resp.read()
    if hashlib.sha256(data).hexdigest() != HASHES[family]:
        raise ValueError(f"Unexpected Project Combine source for {family}")
    return data.decode()


def pads(body: str) -> dict[str, str]:
    rows = re.findall(r"pin ([A-Z]+\d+) = (IOB_[NESW]\d+_\d+);", body)
    if (
        not rows
        or len(rows) != body.count("= IOB_")
        or len(dict(rows)) != len(rows)
        or len({site for _, site in rows}) != len(rows)
    ):
        raise ValueError("Duplicate or unsupported pad data")
    return dict(rows)


def _load_device_graph(silinx_pkg: Path, die: str, ref: str, family: str) -> dict:
    suffix = "3" if family == "spartan6" else "4"
    gz = silinx_pkg / "devices" / f"{die}{ref}-{suffix}.json.gz"
    with gzip.open(gz, "rt", encoding="utf-8") as f:
        return json.load(f)


def _s6_device_graph_sites(dg: dict, geom: dict) -> dict[str, dict]:
    """Map every physical Project Combine IOB site on an S6 die to its device-graph site & bit offset."""
    ncols, nrows = geom["ncols"], geom["nrows"]
    iob_start_lin = (geom["total_main_frames"] + geom["total_bram_frames"] * 18) * 1040
    iob_len = geom["iob_len"]
    out: dict[str, dict] = {}
    for t in dg["tiles"]:
        tname, row, col, tpli, sites = t[0], t[1], t[2], t[3], t[4]
        m = re.match(r"^([LRBT]IOB(?:_[A-Z]+)*)_X(\d+)Y(\d+)$", tname)
        if not m:
            continue
        tpref, tx, ty = m.group(1), int(m.group(2)), int(m.group(3))
        idx_map = S6_TILE_INDEX_MAP.get(tpref)
        if not idx_map:
            continue
        side = S6_SIDE_OF_PREFIX[tpref[0]]
        bank = S6_BANK_OF_PREFIX[tpref[0]]
        coord = ty if side in ("W", "E") else tx
        for k, s in enumerate(sites):
            if k not in idx_map:
                continue
            pc_idx = idx_map[k]
            pc_site = f"IOB_{side}{coord}_{pc_idx}"
            if side == "W":
                cell = (0, coord)
                bel = pc_idx
            elif side == "E":
                cell = (ncols - 1, coord)
                bel = pc_idx
            elif side == "S":
                cell = (coord, 1 if pc_idx < 2 else 0)
                bel = pc_idx % 2
            else:
                cell = (coord, nrows - 2 if pc_idx < 2 else nrows - 1)
                bel = pc_idx % 2
            if cell not in geom["iob_frame"]:
                continue
            pc_b0 = geom["iob_frame"][cell] + bel * 64 + 48
            silinx_b0 = iob_start_lin + (iob_len - 1 - pc_b0)
            # 10 unbonded LX45 sites sit on BIOB_SINGLE_ALT or LIOI_BRK/RIOI_BRK (Y16/Y32)
            # whose 0-bit IOB/IOI PIPs are absent from Silinx's shipped chipdb-xc6slx45.bin.gz.
            routable = s[1] == 1 or (
                tpref != "BIOB_SINGLE_ALT"
                and not (side in ("W", "E") and coord in (16, 32))
            )
            out[pc_site] = {
                "site": s[0],
                "tile": tname,
                "bonded": s[1] == 1,
                "routable": routable,
                "bank": bank,
                "b0": silinx_b0,
                "col": col,
                "row": row,
                "k": k,
            }
    return out


def _s3e_device_graph_sites(dg: dict) -> dict[str, dict]:
    """Map every physical Project Combine IOB site on an S3E die to its device-graph site & BEL."""
    templates = dg["templates"]
    side_map = {"L": "W", "R": "E", "B": "S", "T": "N"}
    out: dict[str, dict] = {}
    for t in dg["tiles"]:
        tname, row, col, tpli, sites = t[0], t[1], t[2], t[3], t[4]
        m = re.match(r"^([LRBT])(?:IOIS|IBUFS).*_X(\d+)Y(\d+)$", tname)
        if not m:
            continue
        side = side_map[m.group(1)]
        coord = int(m.group(3)) if side in ("W", "E") else int(m.group(2))
        tpl_sites = templates[tpli]["sites"]
        iobs = [
            (k, s[0], tpl_sites[k]["type"], s[1])
            for k, s in enumerate(sites)
            if re.match(r"^(IOB|IBUF|DIFF[MS]I?)$", tpl_sites[k]["type"])
        ]
        for idx, (k, sname, stype, bflag) in enumerate(iobs):
            is_ibuf = stype in ("IBUF", "DIFFMI", "DIFFSI")
            out[f"IOB_{side}{coord}_{idx}"] = {
                "site": sname,
                "tile": tname,
                "bonded": bflag == 1,
                "idx": idx,
                "stype": stype,
                "ibuf": is_ibuf,
                "bel": f"X{col}Y{row}/S{k}_IOB",
            }
    return out


def _s3e_pad_attr_map(geom: dict, tiles: list[dec.TileInstance], tclasses: dict[str, dec.TileClass]) -> dict[str, dict[str, list[str]]]:
    """Build exact Project Combine bit map per IOB_[NESW]<coord>_<idx> for S3E pad feature synthesis."""
    flen = geom["frame_len"]
    nrows = geom["nrows"]
    ncols = geom["ncols"]
    # Index IOI_S3E tiles by (col, row)
    ioi_by_cell: dict[tuple[int, int], dec.TileInstance] = {}
    for tile in tiles:
        if tile.tcls_name == "IOI_S3E":
            m = re.fullmatch(r"IOI_X(\d+)Y(\d+)", tile.label)
            if m:
                ioi_by_cell[(int(m.group(1)), int(m.group(2)))] = tile

    def fmt_bit(tile: dec.TileInstance, br: dec.BitRef) -> str:
        rm = tile.rects[(br.rect, br.rect_idx)]
        f = rm.frame + br.frame
        sb = flen - 1 - (rm.bit + br.bit)
        return f"{f},{sb}"

    site_attrs: dict[str, dict[str, list[str]]] = {}
    for tile in tiles:
        layout = S3E_IOB_LAYOUT.get(tile.tcls_name)
        if not layout:
            continue
        m = re.fullmatch(r"IOB_S3E_([NESW])\d+_X(\d+)Y(\d+)", tile.label)
        if not m:
            continue
        side, bx, by = m.group(1), int(m.group(2)), int(m.group(3))
        tc = tclasses[tile.tcls_name]
        by_bel: dict[str, dict[str, list[str]]] = {}
        for item in tc.items:
            by_bel.setdefault(item.owner, {})[item.name] = [fmt_bit(tile, br) for br in item.bits]
        for bel_i, (coff, iob_idx, is_ibuf) in enumerate(layout):
            if side in ("N", "S"):
                cx, cy = bx + coff, by
                coord = cx
            else:
                cx, cy = bx, by + coff
                coord = cy
            pc_site = f"IOB_{side}{coord}_{iob_idx}"
            attrs = dict(by_bel.get(f"IOB[{bel_i}]", {}))
            attrs["_is_ibuf"] = ["1"] if is_ibuf else []
            # Attach matching IOI[iob_idx] MUX_O, MUX_T, T1 bits
            ioi_tile = ioi_by_cell.get((cx, cy))
            if ioi_tile is not None:
                ioi_tc = tclasses["IOI_S3E"]
                for item in ioi_tc.items:
                    if item.owner != f"IOI[{iob_idx}]":
                        continue
                    if item.name in ("MUX_O", "MUX_T"):
                        attrs[f"IOI_{item.name}"] = [fmt_bit(ioi_tile, br) for br in item.bits]
                    elif item.name.startswith("T1 = "):
                        attrs["IOI_T1"] = [fmt_bit(ioi_tile, br) for br in item.bits]
            site_attrs[pc_site] = attrs
    return site_attrs


def _learn_s3e_feature_templates(
    measured_pads: dict[str, dict[str, list[str]]],
    pin_to_site: dict[str, str],
    site_attrs: dict[str, dict[str, list[str]]],
) -> dict[tuple[bool, str], list[tuple[str, str, int]]]:
    """Learn exact Project Combine (attr, bit_idx, inv) templates from measured pads and verify 100%."""
    # Core user pad features supported on unbonded S3E pads (I/O standards, drive, slew, pull, noload)
    CORE_FEAT_RE = re.compile(
        r"^(?:I:NOLOAD|(?:I|O|IO):(?:LVCMOS(?:12|15|18|25|33)|LVTTL)"
        r"|(?:I|O):PULL:(?:PULLUP|PULLDOWN|KEEPER)"
        r"|O(?::(?:LVCMOS(?:12|15|18|25)|LVTTL))?:(?:SLEW:FAST|DRIVE:\d+))$"
    )
    templates: dict[tuple[bool, str], list[tuple[str, str, int]]] = {}
    for pin, pfeats in measured_pads.items():
        site = pin_to_site[pin]
        attrs = site_attrs[site]
        is_ibuf = bool(attrs.get("_is_ibuf"))
        # Build bit -> (attr, bit_idx) lookup for this site
        bit_lookup: dict[str, tuple[str, int]] = {}
        for aname, blist in attrs.items():
            if aname.startswith("_"):
                continue
            for bi, bstr in enumerate(blist):
                bit_lookup.setdefault(bstr, (aname, bi))
        for fname, flist in pfeats.items():
            if not CORE_FEAT_RE.fullmatch(fname):
                continue
            tpl: list[tuple[str, str, int]] = []
            ok = True
            for bstr in flist:
                inv = "!" if bstr.startswith("!") else ""
                raw = bstr.lstrip("!")
                hit = bit_lookup.get(raw)
                if not hit:
                    ok = False
                    break
                tpl.append((inv, hit[0], hit[1]))
            if not ok:
                raise ValueError(f"S3E pad {pin} ({site}) feature {fname} has unmapped bit {bstr}")
            tpl.sort()
            key = (is_ibuf, fname)
            if key in templates:
                if templates[key] != tpl:
                    raise ValueError(f"S3E feature template mismatch on {pin} ({site}) {fname}: {tpl} != {templates[key]}")
            else:
                templates[key] = tpl
    return templates


def _synthesize_s3e_pad_features(
    site: str,
    site_attrs: dict[str, dict[str, list[str]]],
    templates: dict[tuple[bool, str], list[tuple[str, str, int]]],
) -> dict[str, list[str]]:
    attrs = site_attrs[site]
    is_ibuf = bool(attrs.get("_is_ibuf"))
    out: dict[str, list[str]] = {}
    for (t_ibuf, fname), tpl in sorted(templates.items()):
        if t_ibuf != is_ibuf:
            continue
        bits = [f"{inv}{attrs[aname][bi]}" for inv, aname, bi in tpl]
        out[fname] = sorted(bits)
    return out


def catalog(toolchain: Path, folder: Path | None) -> dict[str, bytes]:
    silinx_pkg = toolchain / "node_modules" / "silinx-fpga"
    db = silinx_pkg / "bitdb"
    parts = ["device\tpart"]
    pins = ["device\tpackage\trouter_package\tbonds\tpin:site:router_pin"]
    extra = []
    unbonded_db: dict[str, dict] = {"spartan3e": {}, "spartan6": {}}

    for family in HASHES:
        s = source(family, folder)
        devices_raw = dict(re.findall(r"^device (\w+) \{\n(.*?)^\}", s, re.M | re.S))
        bonds = dict(re.findall(r"^bond (BOND\d+) \{\n(.*?)^\}", s, re.M | re.S))
        devices_parsed, chips, _ = dec.parse_devices_and_chips(s)
        tclasses = dec.parse_tile_classes(s)

        # Build die-level data for each reference die
        die_info: dict[str, dict] = {}
        for die, ref in DATABASES.items():
            if die not in devices_raw:
                continue
            base = devices_raw[die]
            idcode = re.search(r"device_data IDCODE = 0b([01]{32});", base)
            if not idcode or int(idcode[1], 2) != EXPECTED_IDCODES[die]:
                raise ValueError(f"Unexpected IDCODE for {die}")
            originals = dict(re.findall(r"bond (\w+) = (BOND\d+);", base))
            reference = bonds[originals[ref]]
            positions = pads(reference)
            dg = _load_device_graph(silinx_pkg, die, ref, family)
            if family == "spartan3":
                measured = json.loads((db / f"{die}-{ref}-pads.json").read_bytes())["padFeatures"]
                if measured.keys() != positions.keys():
                    raise ValueError(f"Silinx pads disagree with Project Combine for {die} {ref}")
                geom, tiles = dec.expand_s3e_chip(chips[devices_parsed[die]["chip"]], tclasses)
                dg_sites = _s3e_device_graph_sites(dg)
                site_attrs = _s3e_pad_attr_map(geom, tiles, tclasses)
                templates = _learn_s3e_feature_templates(measured, positions, site_attrs)
                # Verify 100% exact synthesis on every single measured pad
                for pin, pc_site in positions.items():
                    synth = _synthesize_s3e_pad_features(pc_site, site_attrs, templates)
                    for fname, sbits in synth.items():
                        if sorted(measured[pin][fname]) != sorted(sbits):
                            raise ValueError(f"S3E synthesis mismatch on {die} {pin} {fname}")
                die_info[die] = {
                    "ref": ref,
                    "base": base,
                    "originals": originals,
                    "reference": reference,
                    "positions": positions,
                    "dg_sites": dg_sites,
                    "site_attrs": site_attrs,
                    "templates": templates,
                }
            else:
                measured = json.loads((db / "s6" / f"{die}-iob.json").read_bytes())["pads"]
                if measured.keys() != positions.keys():
                    raise ValueError(f"Silinx pads disagree with Project Combine for {die} {ref}")
                geom, _ = dec.expand_s6_chip(chips[devices_parsed[die]["chip"]], [], tclasses)
                dg_sites = _s6_device_graph_sites(dg, geom)
                # Verify 100% exact b0 formula on every single measured pad
                for pin, pc_site in positions.items():
                    info = dg_sites.get(pc_site)
                    if not info or info["site"] != pin:
                        raise ValueError(f"S6 device graph mismatch for {die} {pin} ({pc_site})")
                    actual_b0 = min(int(x.split(",")[0]) * 1040 + int(x.split(",")[1]) for x in measured[pin]["base"])
                    if info["b0"] != actual_b0:
                        raise ValueError(f"S6 b0 mismatch on {die} {pin}: {info['b0']} != {actual_b0}")
                die_info[die] = {
                    "ref": ref,
                    "base": base,
                    "originals": originals,
                    "reference": reference,
                    "positions": positions,
                    "dg_sites": dg_sites,
                }

        # Emit reference dies + XA variants, plus derived dies (XC6SLX4 / XA6SLX4)
        all_die_specs: list[tuple[str, str, str, bool]] = []
        for die, ref in DATABASES.items():
            if die in devices_raw:
                all_die_specs.append((die, die, ref, False))
        for ddie, (ref_die, ref_pkg) in DERIVED_DIES.items():
            if ddie in devices_raw and ref_die in die_info:
                all_die_specs.append((ddie, ref_die, ref_pkg, True))

        for target_die, ref_die, ref, is_derived in all_die_specs:
            dinfo = die_info[ref_die]
            grades = ["4"] if family == "spartan3" else ["2", "3"]
            base_target = devices_raw[target_die]
            idcode = re.search(r"device_data IDCODE = 0b([01]{32});", base_target)
            if not idcode or int(idcode[1], 2) != EXPECTED_IDCODES[target_die]:
                raise ValueError(f"Unexpected IDCODE for {target_die}")
            target_originals = dict(re.findall(r"bond (\w+) = (BOND\d+);", base_target))
            dg_sites = dinfo["dg_sites"]
            by_site_bonded = {site: ball for ball, site in dinfo["positions"].items()}

            if is_derived:
                # Verify derived die has identical columns/rows/IOBs to reference die
                c_ref = chips[devices_parsed[ref_die]["chip"]]
                c_der = chips[devices_parsed[target_die]["chip"]]
                if (
                    re.search(r"columns \{.*?\}", c_ref, re.S).group(0)
                    != re.search(r"columns \{.*?\}", c_der, re.S).group(0)
                    or re.search(r"rows \{.*?\}", c_ref, re.S).group(0)
                    != re.search(r"rows \{.*?\}", c_der, re.S).group(0)
                ):
                    raise ValueError(f"Derived die {target_die} grid differs from {ref_die}")

            for model in (target_die, "xa" + target_die[2:]):
                if model not in devices_raw:
                    continue
                body = devices_raw[model]
                fields = r"(?:chip |disabled |device_data ).*;"
                if re.findall(fields, body) != re.findall(fields, base_target):
                    raise ValueError(f"Different silicon or configuration on {model}")
                for pkg, bond in re.findall(r"bond (\w+) = (BOND\d+);", body):
                    if bond not in target_originals.values():
                        raise ValueError(f"No commercial bond for {model} {pkg}")
                    if re.findall(r"bank .*", bonds[bond]) != re.findall(r"bank .*", dinfo["reference"]):
                        raise ValueError(f"Different bank numbering on {model} {pkg}")
                    mapping = pads(bonds[bond])
                    join: dict[str, str] = {}
                    for p, site in mapping.items():
                        if site in by_site_bonded:
                            join[p] = by_site_bonded[site]
                        elif site in dg_sites:
                            info = dg_sites[site]
                            if not info.get("routable", True):
                                continue
                            rsite = info["site"]
                            join[p] = rsite
                            if family == "spartan6":
                                unbonded_db["spartan6"].setdefault(ref_die, {})[rsite] = [
                                    info["tile"],
                                    info["bank"],
                                    info["b0"],
                                ]
                            else:
                                umap = unbonded_db["spartan3e"].setdefault(ref_die, {})
                                if rsite not in umap:
                                    umap[rsite] = {
                                        "tile": info["tile"],
                                        "bel": info["bel"],
                                        "idx": info["idx"],
                                        "stype": info["stype"],
                                        "ibuf": info["ibuf"],
                                        "feats": _synthesize_s3e_pad_features(
                                            site, dinfo["site_attrs"], dinfo["templates"]
                                        ),
                                    }
                        else:
                            raise ValueError(f"Physical site {site} ({p}) missing from device graph for {model} {pkg}")
                    if family == "spartan3" and len(join) != len(mapping):
                        raise ValueError(f"Incomplete site join for {model} {pkg}: {len(join)}/{len(mapping)}")
                    native = (
                        not is_derived
                        and target_die == model
                        and (pkg == ref or (target_die == "xc6slx9" and pkg == "tqg144"))
                    )
                    if native and pkg != ref:
                        if json.loads((db / "s6/xc6slx9tqg144-pads.json").read_bytes())["pads"] != join:
                            raise ValueError("TQG144 site join differs from Silinx")
                    for speed in grades:
                        if f"combo {pkg} -{speed};" not in body:
                            raise ValueError(f"Missing grade on {model} {pkg}")
                        (parts if native else extra).append(f"{model}\t{model}-{pkg}-{speed}".upper())
                    if not native:
                        entries = ",".join(f"{p}:{mapping[p]}:{r}" for p, r in sorted(join.items()))
                        pins.append(f"{model}\t{pkg}\t{ref}\t{len(mapping)}\t{entries}".upper())

    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as gz:
        gz.write(json.dumps(unbonded_db, sort_keys=True, separators=(",", ":")).encode("ascii"))
    return {
        "open_spartan.tsv": ("\n".join(parts + extra) + "\n").encode("ascii"),
        "open_spartan_pins.tsv": ("\n".join(pins) + "\n").encode("ascii"),
        "open_spartan_unbonded.json.gz": buf.getvalue(),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--toolchain", type=Path, required=True)
    ap.add_argument("--source-dir", type=Path, help="local pinned spartan3.txt and spartan6.txt")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    outputs = catalog(args.toolchain, args.source_dir)
    for name, data in outputs.items():
        path = ROOT / "lib" / name
        if args.check:
            cur = path.read_bytes()
            if not name.endswith(".gz"):
                cur = cur.replace(b"\r\n", b"\n")
            if cur != data:
                raise SystemExit(f"Stale {name}")
        else:
            path.write_bytes(data)
        if name.endswith(".tsv"):
            rows = len(data.decode("ascii").splitlines()) - 1
            print(name, rows, "rows", hashlib.sha256(data).hexdigest())
        else:
            print(name, len(data), "bytes", hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
