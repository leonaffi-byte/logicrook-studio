"""C programs on the simulated CPU, built the way a user builds them: with the fpgaflow command."""
import json
from pathlib import Path
import random
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
PROGRAMS = HERE / "programs"
PARTS = 16
MASK = 2**64 - 1
BLOCKS = [dict(slot=1, name="gp", type="gpio", width=8), dict(slot=3, name="ser", type="uart"), dict(slot=4, name="mem", type="spi"),
          dict(slot=9, name="bus", type="i2c"), dict(slot=15, name="fan", type="pwm", channels=3, bits=12)]


def project(args, name, source, board="ice40hx8k", memory=8, blocks=(), **cpu):
    """Create, generate and compile a project."""
    folder = args.work / "c" / name
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "firmware").mkdir(parents=True)
    (folder / "design.cfg").write_text("TOP=demo\n")
    (folder / "system.json").write_text(json.dumps(dict(
        version=1, board=board, clock_hz=12000000 if board == "ice40hx8k" else 25000000, memory_kb=memory,
        cpu=dict(dict(mul_div=False, fast_shift=False), **cpu), peripherals=list(blocks))))
    shutil.copy(PROGRAMS / f"{source}.c", folder / "firmware/main.c")
    if source == "arithmetic":
        (folder / "firmware/vectors.h").write_text(
            f"#define PARTS {PARTS}\n#define COUNT {len(vectors())}\nstatic const uint64_t vectors[][2] = {{\n"
            + "".join(f"{{{a}ull,{b}ull}},\n" for a, b in vectors()) + "};\n")
    for command in (["generate"], ["compile", "--cc", args.cc]):
        done = subprocess.run([args.cli, "system", command[0], folder, *command[1:]], capture_output=True, text=True)
        assert done.returncode == 0 and "warning" not in done.stderr, done.stdout + done.stderr
    return folder


def vectors():
    """All pairs of the edge values, then 2,000 random ones of every length."""
    small = [0, 1, 2, 3, 0x7FFFFFFF, 0x80000000, 0x80000001, 0xFFFFFFFE, 0xFFFFFFFF]
    edges = small + [2**32, 2**63 - 1, 2**63, 2**63 + 1, 2**64 - 2, 2**64 - 1]
    pick = random.Random(6)

    def value():
        v = pick.getrandbits(pick.randint(1, 64))
        return v if pick.random() < 0.5 else -v & MASK
    return [(a, b) for a in edges for b in edges] + [(value(), value()) for _ in range(2000)]


def expected(part):
    """The checksums of arithmetic.c. Division by 0 and overflow follow the RISC-V M extension."""
    def signed(v, bits):
        return v - (1 << bits) if v >> (bits - 1) & 1 else v

    def divide(a, b, bits):
        if b == 0:
            return -1, a
        q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
        return q, a - q * b
    sums = [0] * 13

    def turn(s):
        return (s << 5 | s >> 27) & 0xFFFFFFFF
    for a, b in vectors()[part::PARTS]:
        x, y, by = a & 0xFFFFFFFF, b & 0xFFFFFFFF, b & 63
        results = [v & 0xFFFFFFFF for v in (x * y, *divide(x, y, 32), *divide(signed(x, 32), signed(y, 32), 32))]
        results += [a * b, *divide(a, b, 64), *divide(signed(a, 64), signed(b, 64), 64), a << by, a >> by, signed(a, 64) >> by]
        for i, value in enumerate(v & MASK for v in results):
            sums[i] = turn((turn(sums[i]) + (value & 0xFFFFFFFF)) & 0xFFFFFFFF)
            sums[i] = (sums[i] + (value >> 32)) & 0xFFFFFFFF
    return " ".join(f"{s:08x}" for s in sums).encode() + b"\r\n"


def loaded(folder):
    """The bytes of firmware.hex that Studio sends to the board, zeros at the end included."""
    lines = (folder / "firmware.hex").read_text().splitlines()
    size = int(next(line.split()[2] for line in lines if line.startswith("// bytes ")))
    words = b"".join(int(line, 16).to_bytes(4, "little") for line in lines if not line.startswith("//"))
    return words[:size]


def cases(args, core):
    """`core` is check_system, for its scripted host and the loader's frames."""
    class Program(core.Session):
        def __init__(self, name, folder, limit=3000000, devices=False):
            super().__init__(name, limit=limit)
            self.folder, self.devices = folder, devices

        def prepare(self, args, work):
            shutil.copy(self.folder / "firmware.hex", work)
            sources = [p for p in self.folder.glob("*.v") if not p.name.startswith("tb_")]
            return ["-DTOP=c_top", *(["-DDEVICES"] if self.devices else []), *sources, PROGRAMS / "c_top.v", HERE / "devices.v"]

    out = []

    def case(session):
        def add(check):
            out.append((session, check))
            return check
        return add

    folder = project(args, "blocks", "blocks", blocks=BLOCKS)
    ended = [core.status(core.STATUS, core.EXITED, 7)]
    s = Program("c_blocks", folder, devices=True)
    text = (b"gpio: 00000077 00002050\r\nuart: rOOK\r\nspi: 0000003c 000000ed 000000cb\r\n"
            b"i2c: ok ok ok ok ok ok 00000099 000000d2 none\r\npwm: period ")
    rest = b"\r\ntimer: spaced 00000003 delayed\r\nconsole: ?"
    s.wait(len(text) + 8 + len(rest)).send(b"k").wait(len(text) + 8 + len(rest) + 3).idle(3000).send(core.frame(core.STATUS), 13)

    @case(s)
    def check(s, frames, got, text=text, rest=rest):
        edges = got[len(text):len(text) + 8]
        # Eight periods have seven or eight rising edges, and the variable holds the last four.
        assert (got[:len(text)], edges, got[len(text) + 8:]) == (text, b"80808080", rest + b"k\r\n"), got
        assert frames == ended, frames

    folder = project(args, "data", "data")
    first = b"1142;-1;2;-300;32767;second;0;7;-7;10;99;100;1000000000;2147483647;-2147483648;4096;-100200300;\r\n"
    memory = bytearray(b"0123456789abcdef" + bytes(8))
    shown = b""
    for to, value in ((3, memory[0:10]), (0, None), (2, b"x" * 5), (16, b"tail\0"), (0, b"")):
        value = memory[5:15] if value is None else value
        memory[to:to + len(value)] = value
        shown += bytes(memory[to:memory.index(0, to)]) + b";"
    text = first + shown + b"111deadbeef\r\n"
    # Loading again gives every variable its first value back.
    s = Program("c_data", folder).wait(len(text)).idle(3000)
    s.load(loaded(folder)).wait(2 * len(text) + 35).idle(3000).send(core.frame(core.STATUS), 13)

    @case(s)
    def check(s, frames, got):
        assert got == text * 2, (got, text)
        assert frames[-1] == core.status(core.STATUS, core.EXITED), frames

    for name, cpu in (("registers", {}), ("registers_fast", dict(mul_div=True, fast_shift=True))):
        s = Program(f"c_{name}", project(args, name, "registers", **cpu)).wait(32).idle(3000).send(core.frame(core.STATUS), 13)

        @case(s)
        def check(s, frames, got):
            assert got == b"enough interrupts off 00000000\r\n", got
            assert frames == [core.status(core.STATUS, core.EXITED)], frames

    for name, cpu, parts in (("software", {}, PARTS), ("hardware", dict(mul_div=True, fast_shift=True), 2)):
        folder = project(args, name, "arithmetic", board="ulx3s", memory=64, **cpu)
        for part in range(parts):
            s = Program(f"c_{name}_{part}", folder, limit=20000000).wait(1).send(bytes([97 + part])).wait(1 + 13 * 9 + 1)

            @case(s)
            def check(s, frames, got, part=part):
                assert got == b"?" + expected(part), (got, expected(part))
    return out
