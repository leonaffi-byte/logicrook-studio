#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Write lib/open_cpld_timing.tsv from the CPLD data sheets and the Project Combine speed records.

Usage: open_cpld_timing_tables.py SHEETS_DIR DATABASES_DIR [--check]

SHEETS_DIR holds the PDF files named in AMD and LATTICE. DATABASES_DIR holds xc9500.txt, xc9500xl.txt, xc9500xv.txt,
xpla3.txt and coolrunner2.txt of Project Combine at REVISION. Needs pdfplumber; the drivers do not.
Every value is a published worst case in picoseconds. Nothing is interpolated or derated.
"""
import csv
import hashlib
from multiprocessing import Pool
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_cpld_timing import derive

LIB = Path(__file__).resolve().parents[1] / "lib"
REVISION = "234343d23e737e57f2727630e19008b509d7d522"
DATABASES = {
    "xc9500.txt": "ef4de545e83bba332c76c5779f0a1b699d413b966df0994fae32084f4a768a69",
    "xc9500xl.txt": "796e03f63825150ec965c5497abb72bd01dc671773964ab22c26f9ba2c90925d",
    "xc9500xv.txt": "9f61964e77b750194f57c4e3b47d73483a343f06ab3e0264fe59f4760a0d5866",
    "xpla3.txt": "29b24ca4584f703c64ceccd682c53d5f69400806fa1ae8abb5bbfeca87d47cca",
    "coolrunner2.txt": "0689cda6447bd8ffd9c2e8903a155e4c78b1ce85e7c1eb7fd7bc31d34955710c",
}
# sheet: (revision, SHA-256, family, device, document id at https://docs.amd.com/api/khub/documents/ID/content)
AMD = {
    "ds064": ("v7.0", "1ad9617526c5c22ed2686fee0856471cc52c95dbdb317087696f4767f60b91d4", "XC9500", "XC9536", "UEu7CuVHFSH3~zrfG2ljIA"),
    "ds065": ("v5.0", "7c40107e1e9a6358b3fc20e99e9121aefd4471f90551ac6abdd2b38abfe1107e", "XC9500", "XC9572", "hWLL8~vSXAhT3mTc~H~4xA"),
    "ds066": ("v5.0", "8078eab47f7eebd43be5d4912f5b58e6a3e9398d21a603cdc906b627dc4b0118", "XC9500", "XC95108", "Syin63qZy7LJrFnPOvyzpg"),
    "ds067": ("v6.0", "d13c94af05c1ef5ab2c83faec1992308e2d814dbe45d0118f50d7632758f09cd", "XC9500", "XC95144", "7v31deTPvLpOqLmr4oi9zg"),
    "ds068": ("v5.0", "ce80d3fc4adfb4a8aa6b5bbb171cffe3f39842262fd85d5bc7059254de4bc5ba", "XC9500", "XC95216", "GxgQhxQkf2jkWOU~36xBZw"),
    "ds069": ("v5.0", "ec908f4210233674c0f19b21bacedd216206673c749577f07ebf71e3a6836c68", "XC9500", "XC95288", "qXkDGeuOYvFxW6tZJPjiWg"),
    "ds058": ("v1.9", "addb45f36da4946763bffc39b98a0552069422e761161255a1e50ad5e88cdd34", "XC9500XL", "XC9536XL", "zErlwbqjsWXW2We6pxE8rQ"),
    "ds057": ("v2.0", "658863fc1c4034b9658fa893ef9ab5515f98c8ed2baca6c1f5fe5d9cf477285a", "XC9500XL", "XC9572XL", "t9XwECB7JeEdzs_Mlet79w"),
    "ds056": ("v2.0", "25e0360b78adfdbd760453a3d949dd3c4bf5ff261131b13875be3fe0c2a4a756", "XC9500XL", "XC95144XL", "Apq5_VuQYO8FdMl_kxwWPA"),
    "ds055": ("v2.1", "0d6325619508ccddc2319c5d2bbc25ffc2c01b3c1dfa0a0e570ac3df18c162b1", "XC9500XL", "XC95288XL", "GTHnyVMVaIJYQdBwKSx6iw"),
    "ds598": ("v1.1", "81061bf8903ebef5b729b3926b006bcee6131b8a0d06d44f6403c762295b910e", "XC9500XL", "XA9536XL", "aMha7k1KY_USg6DOKq1c9A"),
    "ds599": ("v1.1", "051d8d3abea0af0cb918b51dec58914527ff12a9b6c2a6b0f1a2946622e7111e", "XC9500XL", "XA9572XL", "NCFk9iCxiep75L0GKihhCw"),
    "ds600": ("v1.1", "b7fc573363fecc75600805ec4847534fc0435f83cc1e009abbd8d6624b980b47", "XC9500XL", "XA95144XL", "MFcDF5a9xJZnxGygjODZDQ"),
    "ds053": ("v3.0", "4d48e3b418555263e2135a1f1669400d83abc02b69f5e006a6b08b94235bbe76", "XC9500XV", "XC9536XV", "JR2zHVshm_gbq7LR2sLDxQ"),
    "ds052": ("v3.0", "2373d3ccd438c2186e298b2602009e3760db73a408f9011d1436c42e4afb5630", "XC9500XV", "XC9572XV", "kj5ZMcPqdlG9UyyC0kpcLw"),
    "ds051": ("v3.0", "347d496bc27dd95d6535bdaacfe39bc9429ad3e6454965a6094dec3266b326a2", "XC9500XV", "XC95144XV", "txcZdC4aK2euk8R6k_FhiQ"),
    "ds050": ("v3.0", "118022f6ba00aac8fed843db414b571cf4f1a39d9ade1cf9d8601cdf16fad6cb", "XC9500XV", "XC95288XV", "LuSrx_iH3TbPJYzmW5yYRw"),
    "ds023": ("v2.2", "c9f148b3f2b1417b76ea2ee592a8ab06e8e512d492403c7492a0f606eec036d3", "XPLA3", "XCR3032XL", "wRmaGPTVO8JhNqEoSofVvw"),
    "ds017": ("v2.4", "ccc1235599063488a60fbc22bcba37d5958a5978306cfc57c5f641802bf07303", "XPLA3", "XCR3064XL", "kUH25xih5MH0lKBLXdr6MA"),
    "ds016": ("v2.6", "b8bffd2f7dfbcd8a9c37e8d523a96d7ed7ea15fc1629a1a0d1b6815f9837d48c", "XPLA3", "XCR3128XL", "lH2m~1k07ZGb9b5CfB_19A"),
    "ds013": ("v2.7", "daa244022f363021f9aa7ca40ad39fb1a0a4ad88200e332f10641704d1579bd2", "XPLA3", "XCR3256XL", "KdXQfQZyC7eUlZ3KzM6oWg"),
    "ds024": ("v2.1", "3241a62d84d646bcbec69d963b77eaff97a8b21040a6d773ff8bc1f5db081ff8", "XPLA3", "XCR3384XL", "YP2FmmNEMPrRF0ekY6Fd_w"),
    "ds081": ("v2.0", "dd824d86e927a7fc7aef9a70f13fc0872e269bb84a4385ba368355d178f9afcb", "XPLA3", "XCR3512XL", "ZhZgwxzXT7Ls73hot_MdtA"),
    "ds310": ("v2.1", "2ede6a0088f366408a52778c4f133ddebb10b06e9c79a188e06f24770eb91bad", "CoolRunner-II", "XC2C32A", "Jk6jWOFmqdQSpKxDkJy6Ww"),
    "ds311": ("v2.3", "98468ed27185d9a55299455c5526637eca899dc821c4369adf2571a3e4bc4b52", "CoolRunner-II", "XC2C64A", "UtKLibA3ai3f0m~JD8BVRw"),
    "ds093": ("v3.2", "ec1285df3b8c3caf2e60c443c71af587b0ef07a7304f9c028038baf6e56361d5", "CoolRunner-II", "XC2C128", "HWLBeylwxlNmZuhNmXti0Q"),
    "ds094": ("v3.2", "370a08913d5740bf56cc6ad25c88c67acc565d2cfb555966423beee7c582fbba", "CoolRunner-II", "XC2C256", "i43NS4vRrRygu5Ufqz3bBw"),
    "ds095": ("v3.2", "822b9686028bacc90abbe651f284679ae2b00c1da1e24509402ce0daa4aaba1d", "CoolRunner-II", "XC2C384", "gaRLTpr8n67sv24yzgcviA"),
    "ds096": ("v3.2", "7e1e4242532f6e3480eaf0a5aaa9adde33a6eae2f43862e2a173565679248cbb", "CoolRunner-II", "XC2C512", "aILrYok8EYN1dsuQrZU6HQ"),
    "ds552": ("v1.1", "e88aece4c946ac46e162d9c781e48f4358533010fc2669c1058357a4e2623e9f", "CoolRunner-II", "XA2C32A", "11XjCR8bz2NzX8XPyEARkQ"),
    "ds553": ("v1.1", "acbecbb2d3aeb2d662a44d2dad2da3035f3987e80d9c02a325aa6a5274ba7f3c", "CoolRunner-II", "XA2C64A", "xRhlFLdKUJM7pUFkMArWCQ"),
    "ds554": ("v1.2", "9b05321ee01b5a5786e62daaaeea6d134e5ec8730213b5e12f8d80a6b472dde8", "CoolRunner-II", "XA2C128", "kBcvHhcyvmtpZKFRxBWutg"),
    "ds555": ("v1.2", "443911cd4ccf3b5b55b568d1b26dbb5a00fc4155fc2eaa761ab516be371f4b16", "CoolRunner-II", "XA2C256", "7zem9abQhhdL1sYgseAtfQ"),
    "ds556": ("v1.1", "836167c7c5a38fedf5fdd80397c5dcbc31ab774d41385fdf136dada47b8ec9f1", "CoolRunner-II", "XA2C384", "ai7A5EJXyKgs~vyujA9Z3w"),
}
LATTICE = {
    "lc4k": ("23.6", "77e0b2f31e77075c8a2cb7964ee10c167950cea57114d926bd1dafce102e399f",
             "https://www.latticesemi.com/api/document/download?id=3646"),
    "lc4kze": ("01.7", "eb9c71b2e5422c79b97d41f72aab372d2edf674fc2f708d635983c8cb678b33d",
               "https://atta.szlcsc.com/upload/public/pdf/source/20240311/FF87867564251677765156F674738C99.pdf"),
}
# Lattice tables: (sheet, device suffixes, columns, external pages, internal pages, adder pages). A column is a
# speed grade, or DEVICE-GRADE where the sheet gives one device its own column.
LATTICE_TABLES = [
    ("lc4k", "VBC", "25 27 3 35", [25], [30, 31], [38]),
    ("lc4k", "VBC", "5 75 10", [26], [32, 33], [39]),
    ("lc4k", "ZC", "35 37 42", [27], [34, 35], [40]),
    ("lc4k", "ZC", "45 5 75", [28], [36, 37], [41]),
    ("lc4kze", "ZE", "LC4032ZE-4 LC4064ZE-4 5 7", [22], [], []),
    ("lc4kze", "ZE", "LC4032ZE-4 LC4064ZE-4", [], [24, 25, 26], [25, 26]),
    ("lc4kze", "ZE", "5 7", [], [27, 28, 29], [28, 29]),
]
INTERNAL = {
    "XC9500": "IN GCK GSR GTS OUT EN PTCK PTSR PTTS PDI SUI HI COI AOI RAI LOGI LOGILP F LF PTA PTA2 SLEW ECSU ECHO",
    "XPLA3": "IN FIN GCK OUT EN LDI SUI HI ECSU ECHO COI AOI RAI PTCK LOGI1 LOGI2 F LOGI3 UDA SLEW",
    "CoolRunner-II": "IN DIN GCK GSR GTS OUT EN CT LOGI1 LOGI2 PDI LDI SUI HI ECSU ECHO COI AOI F OEM "
                     "HYS15 OUT15 SLEW15 HYS18 OUT18 SLEW IN25 HYS25 OUT25 SLEW25 IN33 HYS33 OUT33 SLEW33",
    "ispMACH 4000": "IN GOE GCLK_IN BUF EN DIS ROUTE MCELL INREG FBK PDb PDi S S_PT H COi PTCLK BCLK PTSR BSR SRi SRR "
                    "GPTOE PTOE ORP EXP BLA LVCMOS33_in LVCMOS33_out LVCMOS18_in LVCMOS18_out SLEW",
}
EXTERNAL = {
    "XC9500": "PD SU H CO CNT SYSTEM PSU PH PCO OE POE AO PAO WLH PLH APRPW",
    "XPLA3": "PD1 PD2 CO SUF SU1 SU2 H WLH PLH APRPW SYSTEM POE PCO PAO",
    "CoolRunner-II": "PD1 PD2 SUD SU1 SU2 H CO SYSTEM1 SYSTEM2 PSUD PSU1 PSU2 PCO OE POE MOE PAO AO SUEC CW PCW APRPW",
    "ispMACH 4000": "PD PD_MC S H CO CW PTOE GOE MAX",
}
# Subscripts that the page text runs into a neighbouring word.
ALIAS = {"SLEW18": "SLEW", "Slow Slew": "SLEW", "PTOE/DIS": "PTOE", "GOE/DIS": "GOE", "OE OD": "OE", "POE POD": "POE", "MOE MOD": "MOE"}
# Project Combine name of each internal parameter. "a+b" is a sum, NAME.setup and NAME.hold are the halves of a record.
COMBINE = {
    "XC9500": dict(IN="DEL_IBUF_IMUX", GCK="DEL_IBUF_FCLK", GSR="DEL_IBUF_FSR", GTS="DEL_IBUF_FOE", OUT="DEL_OBUF_FAST",
                   PTCK="DEL_IMUX_PT_CLK", PTSR="DEL_IMUX_PT_SR", PTTS="DEL_IMUX_PT_OE", PDI="DEL_D_Q_COMB",
                   SUI="SETUPHOLD_D_CLK.setup", HI="SETUPHOLD_D_CLK.hold", COI="DEL_CLK_Q", AOI="DEL_SR_Q",
                   LOGI="DEL_IMUX_D_HP", LOGILP="DEL_IMUX_D_LP", F="DEL_UIM_IMUX", LF="DEL_FBK_IMUX", PTA="DEL_EXP_D",
                   PTA2="DEL_EXP_EXP", ECSU="SETUPHOLD_CE_CLK.setup"),
    "XPLA3": dict(IN="DEL_IBUF_IMUX", FIN="DEL_IBUF_D", GCK="DEL_IBUF_FCLK", OUT="DEL_OBUF_FAST", EN="DEL_OBUF_OE",
                  LDI="DEL_D_Q_LATCH", SUI="SETUPHOLD_D_CLK.setup", HI="SETUPHOLD_D_CLK.hold",
                  ECSU="SETUPHOLD_CE_CLK.setup", COI="DEL_CLK_Q", AOI="DEL_SR_Q", PTCK="DEL_IMUX_PT_CLK",
                  LOGI1="DEL_IMUX_PT", LOGI2="DEL_IMUX_OR", F="DEL_UIM_IMUX", LOGI3="DEL_IMUX_FBN", UDA="DEL_PT_UT"),
    "CoolRunner-II": dict(IN="DEL_IBUF_IMUX", DIN="DEL_IBUF_D", GCK="DEL_IBUF_FCLK", GSR="DEL_IBUF_FSR",
                          GTS="DEL_IBUF_FOE", OUT="DEL_OBUF_FAST.LVCMOS18", EN="DEL_OBUF_OE", CT="DEL_IMUX_CT",
                          LOGI1="DEL_IMUX_PT", HYS33="DEL_IBUF_SCHMITT.LVCMOS33",
                          IN25="DEL_IBUF_PLAIN.LVCMOS25", PDI="DEL_D_Q_COMB", LDI="DEL_D_Q_LATCH",
                          SUI="SETUPHOLD_D_CLK_PT_FCLK.setup", HI="SETUPHOLD_D_CLK_PT_FCLK.hold",
                          ECSU="SETUPHOLD_CE_CLK.setup", COI="DEL_CLK_Q", AOI="DEL_SR_Q", F="DEL_UIM_IMUX",
                          OEM="DEL_MC_FOE", IN33="DEL_IBUF_PLAIN.LVCMOS33"),
}
WIDTHS = {"XC9500": ("WLH", "PLH"), "XPLA3": ("WLH", "PLH"), "CoolRunner-II": ("CW", "PCW")}
FREQUENCIES = {"SYSTEM", "SYSTEM1", "SYSTEM2", "CNT", "MAX"}
NUMBER = re.compile(r"\d+(?:\.\d+)?|-|–|—")


def lines(args):
    """Words of each table row, left to right."""
    import pdfplumber
    path, wanted = args
    out = []
    with pdfplumber.open(path) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            if number > 9 if wanted is None else number not in wanted:
                continue
            rows = []
            for w in sorted(page.extract_words(x_tolerance=1.5, y_tolerance=2), key=lambda w: (w["top"], w["x0"])):
                if rows and abs(rows[-1][0] - w["top"]) < 2.6:
                    rows[-1][1].append((w["x0"], w["text"]))
                else:
                    rows.append((w["top"], [(w["x0"], w["text"])]))
            out.append((number, [sorted(r) for _, r in rows]))
    return path.stem, out


def values(row, count):
    """The numbers of a row, when there is exactly one per column."""
    words = [t for _, t in row]
    if words and words[-1] in ("ns", "MHz"):
        words.pop()
    tail = []
    while words and NUMBER.fullmatch(words[-1]):
        tail.insert(0, words.pop())
    numbers = [t for t in tail if t[0].isdigit()]
    return numbers if len(numbers) == count else None


def pick(rows, names, count):
    """{name: numbers}. A row's subscript is printed just below its numbers, or beside them."""
    found = {}
    for i, row in enumerate(rows):
        text = " ".join(t for _, t in row)
        for name in names:
            label = next((a for a, n in ALIAS.items() if n == name and text.startswith(a)), None)
            if name in found or not (label or row[0][1] == name or name.endswith(("_in", "_out")) and
                                     any(t == name for _, t in row)):
                continue
            near = [row, rows[i - 1]] if i else [row]
            if name.endswith(("_in", "_out")) or label == "Slow Slew":
                near = [row, *rows[i + 1:i + 2]]
            if name == "BLA" and i > 1:
                # One sheet prints this row's numbers on two baselines.
                near.append(sorted(w for w in rows[i - 2] + rows[i - 1] if NUMBER.fullmatch(w[1])))
            got = next((v for v in (values(r, count) for r in near) if v), None)
            if got:
                found[name] = got
    return found


def ps(text):
    return round(float(text) * 1000)


def amd(sheet, pages):
    revision, digest, family, device, ident = AMD[sheet]
    base = "XC9500" if family.startswith("XC9500") else family
    result, where = {}, {}
    state = None
    for number, rows in pages:
        # A table may run on to the next page under a repeated grade header and no title.
        spans = [[state, 0, None]] if state else []
        for i, row in enumerate(rows):
            text = " ".join(t for _, t in row)
            if re.search(r"Internal Timing Parameters", text):
                state = "internal"
                spans.append([state, i, None])
            elif re.match(r"AC (Electrical )?Characteristics", text):
                state = "external"
                spans.append([state, i, None])
            head = re.fullmatch(r"(?:(?:%s)?-(\d+)\s*)+" % device, text)
            if head and spans and not spans[-1][2]:
                spans[-1][2] = re.findall(r"-(\d+)", text)
        found = False
        for n, (kind, start, grades) in enumerate(spans):
            if not grades:
                continue
            stop = spans[n + 1][1] if n + 1 < len(spans) else len(rows)
            found = True
            table = (INTERNAL if kind == "internal" else EXTERNAL)[base].split()
            for name, got in pick(rows[start:stop], table, len(grades)).items():
                for grade, value in zip(grades, got):
                    entry = result.setdefault(grade, {"internal": {}, "external": {}})[kind]
                    entry.setdefault(name, round(float(value) * 1000))
                where.setdefault(kind, set()).add(number)
        if not found:
            state = None
    url = f"https://docs.amd.com/api/khub/documents/{ident}/content"
    return {(device, g): dict(family=family, document=sheet.upper(), revision=revision, sha256=digest, url=url,
                              pages=where, **v) for g, v in result.items()}


def lattice(sheets):
    out = {}
    for sheet, suffixes, columns, external, internal, adders in LATTICE_TABLES:
        revision, digest, url = LATTICE[sheet]
        columns = columns.split()
        pages = dict(sheets[sheet])
        for kind, numbers in (("external", external), ("internal", internal + adders)):
            names = (EXTERNAL if kind == "external" else INTERNAL)["ispMACH 4000"].split()
            for number in dict.fromkeys(numbers):
                wanted = names
                if number in adders and number not in internal:
                    wanted = [n for n in names if n in ("ORP", "EXP", "BLA", "SLEW") or n.startswith("LVCMOS")]
                for name, got in pick(pages[number], wanted, len(columns)).items():
                    for column, value in zip(columns, got):
                        key = tuple(column.split("-")) if "-" in column else (f"LC4000{suffixes}", column)
                        entry = out.setdefault(key, dict(family="ispMACH 4000", document={"lc4k": "FPGA-DS-02091", "lc4kze": "DS1022"}[sheet], revision=revision,
                                                         sha256=digest, url=url, pages={}, internal={}, external={}))
                        entry[kind].setdefault(name, round(float(value) * 1000))
                        entry["pages"].setdefault(kind, set()).add(number)
    return out


def combine(root):
    """{DEVICE-GRADE: {record: ps}} from the Project Combine text databases."""
    out = {}
    for name, digest in DATABASES.items():
        raw = (root / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            sys.exit(f"{name}: not Project Combine {REVISION}")
        for parts, body in re.findall(r"^// ([^\n]*--[^\n]*)\nspeed \w+ \{\n(.*?)^\}", raw.decode(), re.M | re.S):
            table = {}
            for key, text in re.findall(r"^\t(\S+)\s*: (.*?);?$", body, re.M):
                for word, value in re.findall(r"(delay|setup|hold|recovery|pulsewidth) (-?\d+)ps", text):
                    table[key if word in ("delay", "recovery", "pulsewidth") else f"{key}.{word}"] = int(value)
            for part in parts.split():
                out[part.replace("--", "-").upper()] = table
    return out


def listed():
    """The grades the drivers accept, as {(family, device, speed)}."""
    def read(name):
        with (LIB / name).open() as f:
            return list(csv.DictReader(f, delimiter="\t"))

    out = {(r["family"], r["device"], s) for r in read("open_pld.tsv") + read("open_xpla.tsv") for s in r["speeds"].split(",")}
    out |= {("CoolRunner-II", r["model"], s) for r in read("coolrunner2.tsv") for s in r["speeds"].split(",")}
    for row in read("open_lc4k.tsv"):
        device, speed = re.match(r"(LC4\d{3}[A-Z]+)-(\d+)", row["part"]).groups()
        series = "LC4000" + ("VBC" if device[6:] in ("V", "B", "C") else device[6:])
        out.add(("ispMACH 4000", device if (device[6:], speed) == ("ZE", "4") else series, speed))
    return out


def optimism(name, derived, published):
    """How far a derived value is better than the published one, in ps or in tenths of a MHz."""
    if name in FREQUENCIES:
        return (derived - published / 1000) * 100
    return published - derived


def settle(family, device, speed, entry, other):
    """Fill gaps from Project Combine, and take its value where the sheet contradicts its own external table."""
    base = "XC9500" if family.startswith("XC9500") else family
    internal, external, notes = entry["internal"], entry["external"], []
    if base in COMBINE and other:
        names = {n: r for n, r in COMBINE[base].items()}
        known = {n: other[r] for n, r in names.items() if r in other}
        if base == "CoolRunner-II":
            known["LOGI2"] = other["DEL_IMUX_OR"] - other["DEL_IMUX_PT"]
            known["SUI_PT"] = max(known["SUI"], other["SETUPHOLD_D_CLK_PT_PT.setup"])
            known["SUI_DPT"] = max(known["SUI"], other["SETUPHOLD_D_CLK_IBUF_PT.setup"])
            for level in ("15", "25", "33"):
                known["OUT" + level] = other["DEL_OBUF_FAST.LVCMOS" + level] - other["DEL_OBUF_FAST.LVCMOS18"]
        known["SLEW"] = other[{"CoolRunner-II": "DEL_OBUF_SLOW.LVCMOS18"}.get(base, "DEL_OBUF_SLOW")] - known["OUT"]
        if base != "CoolRunner-II":
            known["RAI"] = other["RECREM_SR_CLK"]
        if base == "XC9500":
            known.setdefault("EN", 0)
        for name, record in zip(WIDTHS[base], ("WIDTH_CLK", "WIDTH_CLK_PT")):
            if name not in external and entry["document"] != "Project Combine":
                external[name] = other[record]
        filled = [n for n in sorted(known) if n not in internal]
        for name in filled:
            internal[name] = known[name]
        if filled and entry["document"] != "Project Combine":
            notes.append("not in the sheet, from Project Combine: " + " ".join(filled))
        for name, published in sorted(external.items()):
            start = derive(family, internal).get(name)
            if start is None or optimism(name, start, published) <= 100:
                continue
            for key in sorted(set(known) & set(internal)):
                if known[key] == internal[key]:
                    continue
                trial = {**internal, key: known[key]}
                if optimism(name, derive(family, trial)[name], published) <= 100:
                    notes.append(f"the sheet's {key} {internal[key]} contradicts its external {name}, Project Combine's "
                                 f"{known[key]} is used")
                    internal[key] = known[key]
                    break
    if base == "CoolRunner-II" and "PSU1" in external:
        # Neither source may have a set-up time that explains the sheet's product-term clock figures.
        t = internal
        need = dict(SUI_PT=max(external["PSU1"], external["PSU2"] - t["LOGI2"]) + t["CT"] - t["LOGI1"],
                    SUI_DPT=external["PSUD"] + t["IN"] + t["CT"] - t["DIN"])
        for key, value in need.items():
            if value > t.get(key, t["SUI"]):
                internal[key] = value
                notes.append(f"{key} raised to {value} to match the sheet's external table")
    for name, value in derive(family, internal).items():
        if name in external and optimism(name, value, external[name]) > 100:
            notes.append(f"external {name} is {external[name]}, the internal values give {value:.0f}")
            print(f"{device}-{speed}: {notes[-1]}")
    return notes


def main():
    check = "--check" in sys.argv
    sheets, databases = (Path(a) for a in sys.argv[1:] if not a.startswith("--"))
    jobs = []
    for sheet, entry in [*AMD.items(), *LATTICE.items()]:
        path = sheets / f"{sheet}.pdf"
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry[1]:
            sys.exit(f"{path.name}: not the recorded document")
        jobs.append((path, None if sheet in AMD else
                     {n for t in LATTICE_TABLES if t[0] == sheet for g in t[3:] for n in g}))
    with Pool(4) as pool:
        pages = dict(pool.map(lines, jobs, chunksize=1))
    rows = lattice(pages)
    for sheet in AMD:
        rows.update(amd(sheet, pages[sheet]))
    other = combine(databases)
    out, missing = [], []
    for family, device, speed in sorted(listed(), key=lambda k: (k[0], len(k[1]), k[1], int(k[2]))):
        entry, extra = rows.get((device, speed)), other.get(f"{device}-{speed}")
        if entry is None and extra:
            name = {"XC9500": "xc9500", "XC9500XL": "xc9500xl", "XC9500XV": "xc9500xv", "XPLA3": "xpla3"}.get(family, "coolrunner2")
            digest = DATABASES[name + ".txt"]
            entry = dict(document="Project Combine", revision=REVISION[:12], sha256=digest, pages={}, internal={}, external={},
                         url=f"https://github.com/prjunnamed/prjcombine/blob/{REVISION}/databases/{name}.txt")
        if entry is None:
            missing.append(f"{device}-{speed}")
            continue
        notes = settle(family, device, speed, entry, extra)
        pages_text = " ".join(f"{k}:{','.join(map(str, sorted(v)))}" for k, v in sorted(entry["pages"].items()))
        out.append([family, device, speed, entry["document"], entry["revision"], pages_text, entry["sha256"], entry["url"],
                    " ".join(f"{k}={v}" for k, v in sorted(entry["internal"].items())),
                    " ".join(f"{k}={v}" for k, v in sorted(entry["external"].items())), "; ".join(notes)])
    head = "family device speed document revision pages sha256 url internal external notes".split()
    text = "\n".join("\t".join(r) for r in [head, *out]) + "\n"
    path = LIB / "open_cpld_timing.tsv"
    if check:
        same = path.read_text(encoding="ascii") == text
        print("identical" if same else "DIFFERENT")
        return not same
    path.write_text(text, encoding="ascii", newline="\n")
    print(len(out), "grades written; no source for", " ".join(missing) or "none")


if __name__ == "__main__":
    sys.exit(main())
