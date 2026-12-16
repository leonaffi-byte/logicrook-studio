#!/usr/bin/env python3
"""Compare Gowin HTML path delays with pinned Apicula tables, offline.

Read-only diagnostics. Neither infer a speed grade nor issue a clock verdict.
"""
import argparse
import hashlib
from html.parser import HTMLParser
import json
import lzma
import math
from pathlib import Path
import re

from gowin_catalog import DIGESTS

DIES = ("GW1NZ-1", "GW2A-18")
SCALES = (1.0, 1.1)
TOLERANCE_PS = 1
HEADER = ["AT", "DELAY", "TYPE", "RF", "FANOUT", "LOC", "NODE"]
LABELS = ("Part Number", "Device", "Tool Version")
ARCS = {
    "clk_q": ("dff", ("clk_qpos",)),
    "lut": ("lut", ("a_f", "b_f", "c_f", "d_f")),
    "sum": ("alu", ("a_f", "b_f", "d_f")),
    "carry": ("alu", ("a0_fco", "b0_fco", "d0_fco")),
    "cin_sum": ("alu", ("fci_f0",)),
    "cin_cout": ("alu", ("fci_fco",)),
}
for check, key in (("setup", "set"), ("hold", "hold")):
    for pin in ("di", "ce", "lsr"):
        suffix = "_syn" if pin == "lsr" else ""
        ARCS[f"{check}_{pin}"] = ("dff", (f"{pin}_clk{key}pos{suffix}",))


class Report(HTMLParser):
    """Read named path tables only. Never render HTML or load linked content."""

    def __init__(self):
        super().__init__()
        self.meta = {}
        self.tables = []
        self.section = self.kind = self.tag = None
        self.table = None
        self.row = []
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        if tag in ("h3", "p", "td", "th"):
            self.tag = tag
            self.buffer = []
        elif tag == "tr":
            self.row = []
        elif tag == "table" and self.kind:
            self.table = []

    def handle_data(self, data):
        if self.tag:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == self.tag:
            value = "".join(self.buffer).strip()
            self.tag = None
            if tag == "h3":
                self.kind = None
                if value.endswith("Analysis Report"):
                    self.section = {"Setup Analysis Report": "setup",
                                    "Hold Analysis Report": "hold"}.get(value)
            elif tag == "p":
                self.kind = {"Data Arrival Path:": "arrival",
                             "Data Required Path:": "required"}.get(value) if self.section else None
            else:
                self.row.append(value)
        elif tag == "tr":
            if self.table is not None:
                self.table.append(self.row)
            elif len(self.row) == 2 and self.row[0] in (*LABELS, "Version"):
                key, value = self.row
                if key == "Version":
                    key = "Tool Version"
                if key in self.meta or not value:
                    raise ValueError(f"Missing or duplicate {key}")
                self.meta[key] = value
        elif tag == "table" and self.table is not None:
            if not self.table or self.table[0] != HEADER or any(len(row) != 7 for row in self.table):
                raise ValueError("Unexpected path columns")
            self.tables.append((self.section, self.kind, self.table[1:]))
            self.table = self.kind = None


def logic_site(loc):
    return re.fullmatch(r"R\d+C\d+\[\d+\]\[[AB]\]", loc)


def cell_arc(prev, row):
    """Logical LUT/ALU input names may be permuted on a physical cell."""
    if not logic_site(row[5]) or row[5] != prev[5]:
        return None
    src, _, pin = prev[6].rpartition("/")
    dst, _, out = row[6].rpartition("/")
    if not src or src != dst or not re.fullmatch("[RF]{2}", row[3]):
        return None
    if row[2] == "tC2Q" and pin == "CLK" and out == "Q" and row[3][0] == "R":
        return "clk_q"
    if row[2] == "tINS":
        if re.fullmatch("I[0-3]", pin):
            return {"F": "lut", "SUM": "sum", "COUT": "carry"}.get(out)
        if pin == "CIN":
            return {"SUM": "cin_sum", "COUT": "cin_cout"}.get(out)
    return None


def samples(tables):
    """Collect distinct (analysis, arc, output edge, picoseconds) observations."""
    observed = set()
    endpoint = None

    def record(section, arc, edge, delay):
        ps = float(delay) * 1000
        if not math.isfinite(ps) or ps < 0:
            raise ValueError("Invalid path delay")
        observed.add((section, arc, edge, round(ps, 6)))

    for section, kind, rows in tables:
        if kind == "arrival":
            if endpoint is not None or not rows:
                raise ValueError("Unpaired arrival path")
            for prev, row in zip(rows, rows[1:]):
                arc = cell_arc(prev, row)
                if arc:
                    record(section, arc, row[3][-1], row[1])
            endpoint = (section, rows[-1])
        else:
            if endpoint is None or section != endpoint[0] or not rows:
                raise ValueError("Unpaired required path")
            last = endpoint[1]
            endpoint = None
            name, _, pin = last[6].rpartition("/")
            key = {"D": "di", "CE": "ce", "RESET": "lsr", "SET": "lsr"}.get(pin)
            check = rows[-1]
            if (key and logic_site(last[5]) and last[5] == check[5] and name == check[6]
                    and check[2] == ("tSu" if section == "setup" else "tHld")
                    and any(r[6] == name + "/CLK" and r[3].endswith("R") for r in rows)):
                delay = float(check[1])
                record(section, section + "_" + key, "", -delay if section == "setup" else delay)
    if endpoint is not None or not observed:
        raise ValueError("Missing complete comparable logic paths")
    return sorted(observed)


def wire_samples(tables):
    """Single-sink, non-inverting data connections potentially using one wire."""
    observed = {}
    for section, kind, rows in tables:
        if kind != "arrival":
            continue
        for src, dst in zip(rows, rows[1:]):
            if not (logic_site(src[5]) and logic_site(dst[5])):
                continue
            driver, _, pin = src[6].rpartition("/")
            sink, _, tap = dst[6].rpartition("/")
            if not driver or not sink or driver == sink:
                continue
            if (src[2], pin) not in (("tINS", "F"), ("tINS", "SUM"), ("tC2Q", "Q")):
                continue
            if (src[4] != "1" or dst[2] != "tNET" or dst[3] not in ("RR", "FF")
                    or not re.fullmatch("[RF]" + dst[3][0], src[3])
                    or not re.fullmatch("I[0-3]", tap)):
                continue
            # Row/column only. Pin permutations hide the physical LUT input.
            r1, c1 = map(int, re.findall(r"\d+", src[5])[:2])
            r2, c2 = map(int, re.findall(r"\d+", dst[5])[:2])
            if r1 != r2 and c1 != c2:
                continue
            distance = abs(r1 - r2) + abs(c1 - c2)
            if distance > 2:
                continue
            ps = float(dst[1]) * 1000
            if not math.isfinite(ps) or ps < 0:
                raise ValueError("Invalid net delay")
            key = (section, "Q" if pin == "Q" else "F", distance, dst[3][0], round(ps, 6))
            observed.setdefault(key, (src[5], dst[5]))
    return sorted(observed.items())


def wire_delays(table, section, driver, distance, edge):
    """Possible short paths, in ns. No assumption that the router chose one."""
    # See Apicula doc/agent/timing.md, "Old model: routing delay".
    # One source load, one exit from the short wire and one LUT input.
    # The continuation of a wire contributes no additional load.
    index = (2 if section == "setup" else 0) + (edge == "F")
    wire, fan = table["wire"], table["fanout"]

    def load(key):
        return fan[key + "Fan"][index] / fan[key + "FanNum"]

    source = load(driver) + wire["ISB"][index]
    if distance == 0:
        return {"direct": source, "X0": source + wire["X0"][index] + load("X0")}
    if distance == 1:
        return {"X1": source + wire["FX1"][index] + load("X1")}
    return {"X2": source + wire["X2"][index] + load("X2")}


def compare_wires(observed, table, scale):
    """Test a cell hypothesis separately, without giving it any routing votes."""
    details = []
    matches = 0
    for (section, driver, distance, edge, ps), sites in observed:
        predicted = wire_delays(table, section, driver, distance, edge)
        choices = {k: v * 1000 * scale for k, v in predicted.items()}
        compatible = [k for k, v in choices.items() if abs(v - ps) <= TOLERANCE_PS]
        matches += bool(compatible)
        details.append(dict(analysis=section, driver=driver, distance=distance,
                            edge=edge, observed_ps=ps, compatible=compatible, example_sites=sites,
                            predicted_ps={k: round(v, 3) for k, v in choices.items()}))
    return dict(compatible=matches, unexplained=len(details) - matches, samples=details)


def compare(observed, timing):
    result = []
    for model, table in timing.items():
        for scale in SCALES:
            errors = []
            for section, arc, edge, ps in observed:
                group, keys = ARCS[arc]
                start = 2 if section == "setup" else 0
                choices = [start + (edge == "F")] if edge else [start, start + 1]
                candidates = [table[group][k][i] * 1000 * scale for k in keys for i in choices]
                errors.append(min(abs(value - ps) for value in candidates))
            result.append(dict(model=model, scale=scale,
                               matches=sum(err <= TOLERANCE_PS for err in errors),
                               worst_error_ps=round(max(errors), 3)))
    return sorted(result, key=lambda item: (-item["matches"], item["worst_error_ps"]))


def diagnose(raw, part, apycula):
    report = Report()
    report.feed(raw.decode("utf-8-sig", errors="replace"))
    report.close()
    meta = report.meta
    if report.table is not None:
        raise ValueError("Truncated path table")
    if set(meta) != set(LABELS) or meta["Part Number"] != part or meta["Device"] not in DIES:
        raise ValueError("Missing report metadata, wrong part or unsupported device")
    die = meta["Device"]
    if not part.startswith(die.split("-")[0] + "-"):
        raise ValueError("Order code and device family differ")
    data = (apycula / (die + ".msgpack.xz")).read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGESTS[die]:
        raise ValueError(f"Expected Apicula 924a00aff for {die}")
    import msgpack
    db = msgpack.unpackb(lzma.decompress(data), raw=False, strict_map_key=False, use_list=False)
    if part not in db["packages"] or db["packages"][part][1] != die:
        raise ValueError("Order code does not belong to the reported device")
    grade = db["packages"][part][2]
    observed = samples(report.tables)
    ranking = compare(observed, db["timing"])
    # HTML reports identify endpoints, not the actual wires. Compare only
    # after ranking the cells. Keep detours and disagreements visible.
    wires = wire_samples(report.tables)
    for row in ranking:
        result = compare_wires(wires, db["timing"][row["model"]], row["scale"])
        if row is not ranking[0]:
            del result["samples"]
        row["short_routes"] = result
    complete = [r for r in ranking if r["matches"] == len(observed)]
    # Require both timing corners and more than a repeated register delay.
    covered = {(section, arc) for section, arc, _, _ in observed}
    sufficient = {("setup", "clk_q"), ("setup", "lut"), ("hold", "clk_q")} <= covered
    return dict(part=part, device=die, version=meta["Tool Version"],
                sha256=hashlib.sha256(raw).hexdigest(), printed_grade=grade,
                named_table=grade in db["timing"], tolerance_ps=TOLERANCE_PS,
                setup_paths=sum(a == "setup" and b == "arrival" for a, b, _ in report.tables),
                hold_paths=sum(a == "hold" and b == "arrival" for a, b, _ in report.tables),
                distinct_samples=len(observed), samples=observed, comparisons=ranking,
                diagnostic="unique cell match" if sufficient and len(complete) == 1 else "inconclusive")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apycula", required=True, type=Path, help="Directory of pinned .msgpack.xz files")
    parser.add_argument("--part", required=True, help="Exact printed order code, including the grade")
    parser.add_argument("report", type=Path, help="Gowin *_tr_content.html with detailed setup and hold paths")
    args = parser.parse_args()
    try:
        result = diagnose(args.report.read_bytes(), args.part, args.apycula)
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
