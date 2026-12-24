"""Populate OpenFPGA CoolRunner-II input multiplexers from Project Combine."""
import hashlib
from pathlib import Path
import re

COMBINE = "234343d23e737e57f2727630e19008b509d7d522"
DIGEST = "0689cda6447bd8ffd9c2e8903a155e4c78b1ce85e7c1eb7fd7bc31d34955710c"
# Device/package bonds and named speed records are read from the pinned database.
# This order keeps existing rows stable within each device.
PARTS = {
    "XC2C32": "PC44 VQ44 CP56 DI44",
    "XC2C32A": "PC44 VQ44 CP56 QFG32 CV64 DI44",
    "XC2C64": "PC44 VQ44 CP56 VQ100 DI81",
    "XC2C64A": "PC44 VQ44 CP56 VQ100 QFG48 CV64 DI81",
    "XC2C128": "VQ100 CP132 TQ144 CV100 DI126",
    "XC2C256": "VQ100 CP132 TQ144 PQ208 FT256 DI222",
    "XC2C384": "TQ144 PQ208 FT256 FG324 DI288",
    "XC2C512": "PQ208 FT256 FG324 DI324",
    "XA2C32A": "VQ44",
    "XA2C64A": "VQ44 VQ100",
    "XA2C128": "CP132 VQ100",
    "XA2C256": "TQ144 VQ100",
    "XA2C384": "TQ144",
}
PARTS_DIGEST = "582faad9730fa88f21dc5e1c883a93c2503bdc3368f23b5cc1d9082866a6616a"


def require(test, error):
    if not test:
        raise ValueError(error)


def database(path):
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha256(raw).hexdigest() == DIGEST, "Wrong CoolRunner-II database revision")
    return raw.decode("ascii")


def pin_table(db):
    rows = ["model\tpackage\tspeeds\tpins"]
    records = dict((key, labels) for labels, key in
                   re.findall(r"(?m)^// (.+)\nspeed (SPEED\d+) \{", db))
    for model, packages in PARTS.items():
        data = db.split(f"device {model.lower()} {{\n")[1].split("\n}")[0]
        bonds = dict(re.findall(r"bond (\w+) = (BOND\d+);", data))
        require(set(bonds) == set(packages.lower().split()), f"Missing package entry for {model}")
        grades = []
        for record in re.findall(r"speed (SPEED\d+);", data):
            label = re.search(rf"\b{model.lower()}--(\d+)\b", records[record])
            require(label, f"Missing speed record for {model}")
            # The XC2C32 -3 speed record has no confirmed commercial grade.
            if (model, label[1]) != ("XC2C32", "3"):
                grades.append(label[1])
        require(len(set(grades)) == 2, f"Expected two speed grades for {model}")
        grades.sort(key=int)
        if model.startswith("XA"):
            other = db.split(f"device xc{model[2:].lower()} {{\n")[1].split("\n}")[0]
            require(re.search(r"chip CHIP\d+;", data)[0] in other, f"Unknown XA die for {model}")
            for pkg, bond in bonds.items():
                require(f"bond {pkg} = {bond};" in other, f"Unknown XA bond for {model} {pkg}")
        for package in packages.split():
            bond = bonds[package.lower()]
            block = db.split(f"bond {bond} {{\n")[1].split("\n}")[0]
            pads = re.findall(r"pin (\w+) = IOB_C0B(\d+)MC(\d+);", block)
            require(pads and len(pads) == block.count("= IOB_"), f"Invalid package {model} {package}")
            pins = [f"{pin}=FB{int(fb)+1}_{int(mc)+1}" for pin, fb, mc in pads]
            require(len({p for p, _, _ in pads}) == len({(b, m) for _, b, m in pads}) == len(pads),
                    f"Duplicate bonding for {model} {package}")
            special = re.findall(r"pin (\w+) = IPAD0;", block)
            require(len(special) == int(model[4:] in ("32", "32A")), f"IPAD mismatch for {model} {package}")
            pins.extend(f"{p}=IPAD0" for p in special)
            rows.append("\t".join([model, package, ",".join(grades), ",".join(pins)]))
    return "\n".join(rows) + "\n"


def populate(db, path):
    """Match the database bit pattern to the actual Rust decoder, never table order."""
    text = path.read_text()
    for size in ("32", "64", "128", "256", "384", "512"):
        chip = re.search(rf"(?m)^// xc2c{size}\b[^\n]*\nchip [^{{]+\{{(.*?)\n\}}", db, re.S)[1]
        pads = sorted((int(a), int(b)) for a, b in re.findall(r"io IOB_C0B(\d+)MC(\d+) =", chip))
        indices = {pad: i for i, pad in enumerate(pads)}
        # The physical bits are enumerated in reverse JEDEC order (xc2bit/fb.rs).
        keys = {s.replace(", ", "")[::-1].replace("F", "0").replace("T", "1"): int(i)
                for s, i in re.findall(rf"\[([TF, ]+)\] => ZIA_MAP_{size}\[row\]\[(\d+)\]", text)}
        rows = [None] * 40
        for row, entries in re.findall(r"IM\[(\d+)\]\.MUX:[^\n]*\n((?:\t\t[01]+: \w+\n)+)", chip):
            cells = [None] * len(keys)
            for bits, name in re.findall(r"([01]+): (\w+)", entries):
                if name == "VCC":
                    require(set(bits) == {"1"}, name)
                    continue
                if name == "IPAD0":
                    cell = "DedicatedInput"
                else:
                    kind, fb, mc = re.fullmatch(r"(IOB|MC)_C0B(\d+)MC(\d+)", name).groups()
                    if kind == "IOB":
                        cell = "IBuf{ibuf: %d}" % indices[int(fb), int(mc)]
                    else:
                        cell = f"Macrocell{{fb: {fb}, mc: {mc}}}"
                cells[keys[bits]] = "XC2ZIAInput::" + cell
            require(None not in cells and len(set(cells)) == len(keys), f"Bad row {size} {row}")
            rows[int(row)] = cells
        start = text.index("= [", text.index(f"pub static ZIA_MAP_{size}:")) + 3
        end = text.index("\n];", start)
        generated = "".join("\n    [" + ", ".join(row) + "]," for row in rows)
        if size in ("32", "64"):
            # Cross-check every connection against the populated small-device tables.
            pattern = r"XC2ZIAInput::\w+(?:\{[^}]+\})?"
            old = re.findall(pattern, text[start:end])
            new = re.findall(pattern, generated)
            require(old == new, f"Unexpected {size} routing discrepancy: {len(old)} vs {len(new)}")
        else:
            text = text[:start] + generated + text[end:]
    path.write_text(text)


def populate_parts(db, src):
    """Extend the pinned xc2bit reader, writer and xc2par with exact part triples.

    Each automotive variant has the XC die and bond verified by pin_table.
    Keep the XA grade distinct so JEDEC/CRBIT serialization preserves its name.
    """
    parser = src / "partdb.rs"
    bitstream = src / "bitstream.rs"
    text, writer = parser.read_text(), bitstream.read_text()
    packages, auto, arms = set(), set(), []
    for line in pin_table(db).splitlines()[1:]:
        model, package, grades, _ = line.split("\t")
        packages.add(package)
        for grade in grades.split(","):
            if model.startswith("XA"):
                auto.add(grade)
                speed = "Auto" + grade
            else:
                speed = "Speed" + grade
            arms.append(f'            "{model}-{grade}-{package}" => Some(Self {{ dev: XC2Device::XC{model[2:]}, '
                        f'spd: XC2Speed::{speed}, pkg: XC2Package::{package} }}),')
    # Replace the upstream hand-written list with the generated combinations.
    text = text[:text.index("/// Determine if the given")] + text[text.index("/// Device type, speed grade"):]
    text = text[:text.index("        let dev;")] + (
        "        match part_name.to_ascii_uppercase().as_str() {\n" + "\n".join(arms) +
        "\n            _ => None,\n        }\n    }\n}\n\n") + text[text.index("#[cfg(test)]"):]
    for pkg in sorted(packages):
        if f"    {pkg},\n" not in text:
            text = text.replace("    FG324,\n", f"    FG324,\n    {pkg},\n")
    grades = sorted(auto, key=int)
    text = text.replace("    Speed10,\n", "    Speed10,\n" + "".join(f"    Auto{g},\n" for g in grades))
    text = text.replace('            XC2Speed::Speed10 => "10",',
                        '            XC2Speed::Speed10 => "10",' +
                        "".join(f'\n            XC2Speed::Auto{g} => "{g}",' for g in grades))
    text += """
impl XC2Speed {
    pub fn model(self, device: XC2Device) -> String {
        match self {
            """ + " | ".join(f"XC2Speed::Auto{g}" for g in grades) + """ =>
                device.to_string().replacen("XC", "XA", 1),
            _ => device.to_string(),
        }
    }
}
"""
    writer = writer.replace('self.bits.device_type(), self.speed_grade, self.package',
                            'self.speed_grade.model(self.bits.device_type()), self.speed_grade, self.package')
    writer = writer.replace('        self.bits.dump_human_readable(&mut writer)?;',
                            '        writeln!(writer, "target model: {}", self.speed_grade.model(self.bits.device_type()))?;\n'
                            '        self.bits.dump_human_readable(&mut writer)?;')
    digest = hashlib.sha256((text + writer).encode()).hexdigest()
    require(digest == PARTS_DIGEST, f"Generated part database source mismatch: {digest}")
    parser.write_text(text)
    bitstream.write_text(writer)
