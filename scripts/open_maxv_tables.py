#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Build lib/open_maxv*.tsv from the emtenet MAX V and MAX II fuse maps.

  open_maxv_tables.py --data CLONE --data2 CLONE [--out DIR]

The clones are https://github.com/emtenet/max-v-fuse-map and max-ii-fuse-map
at the revisions below. The tables are only a compact copy, so a rebuild must
give the same bytes. Fuse positions repeat, so each block stores a template
and a base. MAX II has the MAX V fuse positions and baseline, which is checked
here. Its own routing files are not used: they disagree with Quartus images,
and the MAX V files agree. See results/open-maxv/README.md.
"""
import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
REVISION = "162c6a72b1be12fcdf7d6bf4621f495b3c45b0cb"
REVISION2 = "7110ec91f4fd1e7eee70f94d078a73a56464cc7e"
DIES = ("240z", "570z", "1270z", "2210z")
NOTICE = (f"# From https://github.com/emtenet/max-v-fuse-map {REVISION[:7]}. "
          "Copyright (C) 2022 Michael Taylor. ISC license, see "
          "results/open-maxv/README.md.\n")
NOTICE2 = NOTICE.replace("max-v-", "max-ii-").replace(REVISION[:7],
                                                      REVISION2[:7])
# MAX II names for the same fuses.
RENAMED = (("local_line", "output_local,lut"), ("clr,", "a_clr,"),
           ("clr}", "a_clr1}"), ("clk}", "clk2}"), ("clr1", "a_clr1"),
           ("clr2", "a_clr2"), ("lut_out,left", "output_left,lut"),
           ("lut_out,right", "output_right,lut"), ("output}", "input_off}"),
           ("current_strength", "low_current"), ("enable}", "fast_slew_rate}"))
# Grades besides C5, each with a public source. The speed grade is a timing
# class: Quartus images of all grades share one baseline and one fuse map.
# MAX V handbook, May 2011: chapter 3 gives C4 and "C5, I5" timing for every
# density. MAX II handbook, August 2009: table 1-2 gives grades 3, 4 and 5 for
# every density without the G or Z suffix.
GRADES = {"MAX V": ("C4", "I5"), "MAX II": ("C3", "C4")}
# Software part numbers from Altera TB-088 table 3, ASSET's Flash FPGA support
# matrix (MAX V entries) and Altera PCN1705 (MAX II A5 entries). Keep these explicit, see parts.tsv for URLs.
EXTRA = ("EPM240T100I5", "EPM240F100I5", "EPM240M100I5", "EPM570T100I5",
         "EPM570T144I5", "EPM570F100I5", "EPM570M100I5", "EPM570F256I5",
         "EPM570M256I5", "EPM1270T144I5", "EPM1270F256I5", "EPM1270M256I5",
         "EPM2210F256I5", "EPM2210F324I5",
         "EPM570F100A5", "EPM1270F256A5", "EPM2210F256A5", "EPM2210F324A5",
         "5M40ZE64A5", "5M80ZE64A5", "5M80ZT100A5", "5M160ZE64A5",
         "5M160ZT100A5", "5M240ZT100A5", "5M570ZT100A5", "5M1270ZT144A5",
         "5M1270ZF256A5")
BLOCK = re.compile(r"\{\{(lc|lab|ioc|iob|c4|r4|global|ufm|jtag),([\d,]+)\},(.*)\}$")


def key(text):
    """Shorten one fuse name inside its block."""
    text = re.sub(r"\{(interconnect|mux),(\d+)\},", r"i\2.", text)
    text = re.sub(r"\{control,(\d+)\},", r"k\1.", text)
    text = re.sub(r"\{column,(\d+)\},", r"column\1.", text)
    text = re.sub(r"from(\d),(?:mux|(g)clk)?", r"\1.\2", text)
    text = re.sub(r"data_([abcd])(\d),mux", r"\1\2.", text)
    text = re.sub(r"(output|enable)(\d),mux", r"\1\2.", text)
    text = re.sub(r"lut,a(\d)b(\d)c(\d)d(\d)", lambda m: "lut.%d" % sum(
        int(m[i + 1]) << i for i in range(4)), text)
    return text.replace("io_data_in", "io").replace("direct_link", "d") \
        .replace(",", ".")


def source(text):
    for pattern, form in ((r"\{([cr])4,(\d+),(\d+),mux,(\d+)\}", r"\1\2.\3.\4"),
                          (r"\{io_data_in,(\d+),(\d+),(\d+),0\}", r"p\1.\2.\3"),
                          (r"\{le_buffer,(\d+),(\d+),0,(\d+)\}", r"b\1.\2.\3"),
                          (r"\{local_line,(\d+),(\d+),0,(\d+)\}", r"l\1.\2.\3"),
                          (r"\{lab_clk,\d+,\d+,0,(\d)\}", r"g\1")):
        if re.fullmatch(pattern, text):
            return re.sub(pattern, form, text)
    return None


def mux_key(name):
    name = re.sub(r"\{(?:mux(\d)|gclk),mux(\d)\}",
                  lambda m: (m[1] or "g") + m[2], name)
    return name.replace("io_data_in", "io").replace("direct_link", "d")


def table(data, die):
    blocks = {}
    for line in (data / f"database/max_v_{die}.fuses").read_text().splitlines():
        fuse, name = line.split("=", 1)
        match = BLOCK.match(name)
        if match:
            block = match[1] + " " + match[2].replace(",", ".")
            blocks.setdefault(block, {})[key(match[3])] = int(fuse)
        else:
            blocks.setdefault("chip 0", {})[
                name.strip("{}").replace(",", ".")] = int(fuse)
    text = (data / f"experiments/src/max_v_{die}_minimal.erl").read_text()
    base = [int(item) for item in
            re.findall(r"\d+", text.split("fuses() ->")[-1])]
    lines = ["base\t" + " ".join(map(str, base))]
    schemas = {}
    for block, fuses in blocks.items():
        schemas.setdefault(block.split()[0], set()).update(fuses)
    schemas = {kind: sorted(keys) for kind, keys in schemas.items()}
    lines += [f"keys\t{kind}\t{' '.join(keys)}"
              for kind, keys in sorted(schemas.items())]
    templates, rows = {}, []
    for block, fuses in sorted(blocks.items()):
        first = min(fuses.values())
        shape = " ".join(str(fuses[name] - first) if name in fuses else "-"
                         for name in schemas[block.split()[0]])
        if shape not in templates:
            templates[shape] = len(templates)
            lines.append(f"shape\t{templates[shape]}\t{shape}")
        rows.append(f"block\t{block}\t{templates[shape]}\t{first}")
    lines += rows
    for kind in ("lab", "iob", "c4", "r4"):
        row = None
        path = data / f"database/max_v_{die}.{kind}-interconnect"
        for line in path.read_text().splitlines():
            match = re.match(r"\{\{(\w+),(\d+),(\d+)\},\{\w+,(\d+)\}\}\.$", line)
            if match:
                row = [f"mux\t{match[1]} {match[2]}.{match[3]}\t{match[4]}\t"]
                lines.append(row)
                continue
            name, start = re.match(r"\{(\w+|\{\w+,mux\d\}),(.*)\}\.$",
                                   line).groups()
            start = source(start)
            if start:
                row.append(f"{mux_key(name)}>{start}")
    return NOTICE + "".join(
        (line if isinstance(line, str) else line[0] + " ".join(line[1:]))
        + "\n" for line in lines)


def check_max2(data, data5, die):
    """Every named MAX II fuse must be the same MAX V fuse."""
    names = dict(line.split("=", 1) for line in
                 (data5 / f"database/max_v_{die}z.fuses").read_text().splitlines())
    names = {int(fuse): name for fuse, name in names.items()}
    for line in (data / f"database/epm{die}.fuses").read_text().splitlines():
        fuse, name = line.split(": ", 1)
        block, _, rest = name.partition("},")
        for old, new in RENAMED:
            if rest.startswith(old) and "a_clr" not in rest:
                rest = new + rest[len(old):]
                break
        if names.get(int(fuse)) not in (name, f"{block}}},{rest}"):
            raise SystemExit(f"epm{die} fuse {fuse}: {name} is not "
                             f"{names.get(int(fuse))}")
    base = [{int(item) for item in re.findall(r"\d+", (
        folder / f"experiments/src/{name}_minimal.erl").read_text()
        .split("fuses() ->")[-1])} for folder, name in (
            (data, f"epm{die}"), (data5, f"max_v_{die}z"))]
    word, second = (64, 33) if die in ("240", "570") else (128, 65)
    if {fuse for fuse in base[0] if fuse % word not in (0, second)} != base[1]:
        raise SystemExit(f"epm{die} has another baseline")


def packages(data, data2):
    """Pin tables, and the die behind each part."""
    lines, parts = [], []
    for folder, family in ((data, "MAX V"), (data2, "MAX II")):
        folder = folder / "experiments/src"
        device = (folder / "device.erl").read_text()
        dies = dict(re.findall(r"^density\((\w+)\) -> (?:max_v_)?(\w+)[;.]",
                               device, re.M))
        names = dict(re.findall(r'^name\((\w+)\) -> <<"(\w+)">>', device, re.M))
        clocks = dict(re.findall(r"^gclk_pins\((\w+)\) -> \[(.*)\]",
                                 (folder / "package.erl").read_text(), re.M))
        for name, code in names.items():
            text = (folder / f"{name}.erl").read_text()
            text = text[text.index("\niocs() ->"):]
            text = text[:text.index("].")]
            pins = [(place.replace(",", "."), pin) for place, pin in
                    re.findall(r"\{\{ioc,([\d,]+)\},(\w+)\}", text)]
            pins += [(place.replace(",", "."), pin) for pin, place in
                     re.findall(r"\{(\w+),\{ioc,([\d,]+)\}\}", text)]
            fix = lambda pin: pin.removeprefix("pin").upper()
            clock = [fix(pin.strip()) for pin in
                     clocks[name.rsplit("_", 1)[1]].split(",")]
            die = dies[name].replace("epm", "")
            die += "" if die.endswith("z") else "z"
            lines.append("\t".join((code[:-2], die, ",".join(clock),
                                    " ".join(f"{fix(pin)}={place}"
                                             for place, pin in pins))))
            chip = re.match(r"5M\d+Z|EPM\d+", code)[0]
            parts += [(family, chip, part) for part in
                      (code, *(code[:-2] + grade for grade in GRADES[family]),
                       *(x for x in EXTRA if x[:-2] == code[:-2]))]
    return (NOTICE + NOTICE2 + "package\tdie\tclocks\tpins\n"
            + "\n".join(lines) + "\n",
            "family\tdevice\tpart\n"
            + "".join("\t".join(part) + "\n" for part in parts))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--data2", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "lib")
    args = parser.parse_args()
    files = {f"open_maxv_{die}.tsv": table(args.data, die) for die in DIES}
    for die in DIES:
        check_max2(args.data2, args.data, die[:-1])
    files["open_maxv_pins.tsv"], files["open_maxv.tsv"] = packages(
        args.data, args.data2)
    for name, text in files.items():
        (args.out / name).write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
